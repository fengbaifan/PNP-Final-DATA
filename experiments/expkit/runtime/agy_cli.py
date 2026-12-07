"""Antigravity CLI（`agy`）无头（print 模式）执行通道的 LLM 客户端：judge_b 专用
（2026-11-24 用户决定：judge_b 经 Antigravity CLI 执行 Gemini 4 Hydrogen）。

与 `llm.ChatClient` 及 `claude_cli.ClaudeCliClient` 同接口（`chat` / `cost_row` / `model` / `prices`），
经 `llm.client_for_role` 在 `provider == "agy-cli"` 时换装。

契约与隔离设计（依据 Antigravity CLI 官方参考文档）：
1. 无头单次调用：`agy --output-format json --model <model>`；
   - 常规提示词（≤ 16,000 字符且非 `.cmd` 垫片）走官方推荐 `-p <prompt>` 且显式设
     `stdin=subprocess.DEVNULL`（防子进程误等标准输入悬挂）；
   - 超长提示词（> 16,000 字符，规避 Windows CreateProcess 32K 命令行上限）、`.cmd/.bat`
     垫片或显式配置 `input_mode="stdin"` 时，改为无内联参数的 `-p` 并经 `stdin` 管道送入全文。
2. 环境隔离：子进程 `cwd` 指向空临时目录，避免加载当前仓库 `AGENTS.md`、项目级 Skills 或会话历史；
   支持角色级 `cli_args`（如 `["--effort", "medium"]`）、`cli_env` 与 `cli_timeout_s`。
3. 进程树清理：超时走与 `claude_cli` 同构的 `_kill_tree`（Windows `taskkill /F /T`，POSIX `killpg`）
   后再退避重试，杜绝残留子进程占管道。
4. 用量与计费映射：解析 `--output-format json` 返回包（`status` / `response` / `usage`）：
   - `prompt_tokens = input_tokens + cache_read_tokens + cache_creation_input_tokens`
   - `completion_tokens = output_tokens + thinking_tokens`（思考 token 归入输出侧计费）
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from experiments.expkit.runtime import envload, jsonio
from experiments.expkit.runtime.llm import LLMError

#: Windows CreateProcess 命令行上限约 32,767 字符；超过安全阈值自动切 stdin 管道
_INLINE_PROMPT_MAX_CHARS = 16000

#: 树杀后收尸排空的短超时
_DRAIN_TIMEOUT_S = 30


def _resolve_cli(name: str) -> tuple[list[str], bool]:
    """解析 `agy` 可执行路径，返回 `(启动前缀列表, 是否批处理垫片)`。
    若 PATH 未命中，在 Windows 上额外检查官方安装器默认落点 `%LOCALAPPDATA%\\agy\\bin\\agy.exe`。"""
    resolved = shutil.which(name)
    if resolved is None and os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            candidate = Path(local_app) / "agy" / "bin" / "agy.exe"
            try:
                if candidate.is_file():
                    resolved = str(candidate)
            except PermissionError:
                pass
    if resolved is None:
        raise LLMError(
            f"Antigravity CLI 不在 PATH：{name}（Windows 安装命令："
            "irm https://antigravity.google/cli/install.ps1 | iex）"
        )
    if resolved.lower().endswith((".cmd", ".bat")):
        return [os.environ.get("ComSpec", "cmd.exe"), "/d", "/s", "/c", resolved], True
    return [resolved], False


def _flatten(messages: list[dict]) -> str:
    """messages → 提示词：单轮原样；多轮摊平为 [用户]/[助手] 转录。"""
    if len(messages) == 1:
        return str(messages[0]["content"])
    parts = []
    for m in messages:
        who = "用户" if m.get("role") == "user" else "助手"
        parts.append(f"[{who}]\n{m.get('content', '')}")
    return "\n\n".join(parts)


def _usage(data: dict) -> dict:
    """将 agy JSON 返回包的 usage 映射为 ChatClient 标准字典。"""
    u = data.get("usage") or {}
    p_tok = (
        int(u.get("input_tokens", 0) or 0)
        + int(u.get("cache_read_tokens", 0) or 0)
        + int(u.get("cache_read_input_tokens", 0) or 0)
        + int(u.get("cache_creation_input_tokens", 0) or 0)
    )
    c_tok = (
        int(u.get("output_tokens", 0) or 0)
        + int(u.get("thinking_tokens", 0) or 0)
    )
    return {"prompt_tokens": p_tok, "completion_tokens": c_tok}


def _kill_tree(proc) -> None:
    """杀整进程树（Windows taskkill /F /T，POSIX killpg）。"""
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
        )
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    proc.kill()


class AgyCliClient:
    #: 本客户端走的采样通道，运行记录据此写（见 runners.common.sampling_record）
    SAMPLING_CHANNEL = "agy-cli"

    def __init__(
        self,
        model_cfg: dict,
        max_retries: int = 3,
        timeout: int | None = None,
        retry_delay: float = 2.0,
    ):
        self.cfg = model_cfg
        self.model = model_cfg["model"]
        self.cli = model_cfg.get("cli", "agy")
        self.prices = model_cfg.get("prices", {"in_per_1m": 0.0, "out_per_1m": 0.0})
        self.cli_env = {
            str(k): str(v) for k, v in (model_cfg.get("cli_env") or {}).items()
        }
        self.cli_args = [str(x) for x in (model_cfg.get("cli_args") or [])]
        self.input_mode = str(model_cfg.get("input_mode", "auto"))
        self.timeout = int(
            timeout if timeout is not None else (model_cfg.get("cli_timeout_s") or 600)
        )
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        envload.load_local_env()
        self._launch, self._is_shim = _resolve_cli(self.cli)

    def _parse(self, cp: subprocess.CompletedProcess) -> tuple[dict | None, str | None]:
        """解析 agy `--output-format json` 输出包，兼容前后杂讯行。"""
        raw = (cp.stdout or "").strip()
        data = None
        if raw:
            try:
                cand = json.loads(raw)
                if isinstance(cand, dict):
                    data = cand
            except (json.JSONDecodeError, ValueError):
                for line in reversed(raw.splitlines()):
                    line = line.strip()
                    if line.startswith("{") and line.endswith("}"):
                        try:
                            cand = json.loads(line)
                            if isinstance(cand, dict):
                                data = cand
                                break
                        except (json.JSONDecodeError, ValueError):
                            continue
                if data is None:
                    data = jsonio.loads(raw)          # json_repair 修复解析，不抛错
                    if not isinstance(data, dict):
                        data = None

        if isinstance(data, dict) and (
            "response" in data or "status" in data or "structured_output" in data or data.get("type") == "result"
        ):
            return data, None
        if cp.returncode != 0:
            return None, f"exit {cp.returncode}: {(cp.stderr or cp.stdout or '')[:200]}"
        return None, f"stdout 非 agy JSON 包: {(cp.stdout or '')[:200]}"

    def chat(
        self,
        messages: list[dict],
        temperature: float = 0.0,
        max_tokens: int | None = None,
        json_schema: dict | None = None,
    ) -> tuple[str, dict]:
        # temperature 不参与 cmd 构造（同 claude_cli：CLI 通道无采样参数），
        # 传进来的值不会被下发，run _meta.json 记 null 而非 0.0。
        prompt = _flatten(messages)
        use_stdin = (
            self.input_mode == "stdin"
            or self._is_shim
            or len(prompt) > _INLINE_PROMPT_MAX_CHARS
        )
        cmd = [
            *self._launch,
            "--output-format", "json",
            "--model", self.model,
            *self.cli_args,
        ]
        if json_schema is not None and self.cfg.get("use_json_schema"):
            cmd.extend(["--json-schema", json.dumps(json_schema, ensure_ascii=False)])
        if use_stdin:
            cmd.append("-p")
        else:
            cmd.extend(["-p", prompt])

        env = {**os.environ, **self.cli_env} if self.cli_env else None
        last = None
        for attempt in range(self.max_retries + 1):
            try:
                with tempfile.TemporaryDirectory() as td:
                    kw: dict = {
                        "stdin": subprocess.PIPE if use_stdin else subprocess.DEVNULL,
                        "stdout": subprocess.PIPE,
                        "stderr": subprocess.PIPE,
                        "text": True,
                        "encoding": "utf-8",
                        "errors": "replace",
                        "cwd": td,
                    }
                    if env is not None:
                        kw["env"] = env
                    if os.name != "nt":
                        kw["start_new_session"] = True
                    proc = subprocess.Popen(cmd, **kw)
                    try:
                        out, err = proc.communicate(
                            prompt if use_stdin else None,
                            timeout=self.timeout,
                        )
                    except subprocess.TimeoutExpired:
                        _kill_tree(proc)
                        try:
                            proc.communicate(timeout=_DRAIN_TIMEOUT_S)
                        except subprocess.TimeoutExpired:
                            pass
                        raise
            except subprocess.TimeoutExpired:
                last = f"timeout {self.timeout}s"
            else:
                cp = subprocess.CompletedProcess(cmd, proc.returncode, stdout=out, stderr=err)
                data, problem = self._parse(cp)
                if data is not None:
                    status = str(data.get("status") or "SUCCESS").upper()
                    if data.get("is_error") or status not in ("SUCCESS", "OK", "COMPLETED"):
                        raise LLMError(
                            f"agy -p status={status} model={self.model}: "
                            f"{data.get('error') or data.get('response') or data.get('result') or (err or '')[:200]}"
                        )
                    if data.get("response") is not None:
                        reply = str(data["response"])
                    elif data.get("structured_output") is not None:
                        so = data["structured_output"]
                        reply = so if isinstance(so, str) else json.dumps(so, ensure_ascii=False)
                    elif data.get("result") is not None:
                        reply = str(data["result"])
                    else:
                        raise LLMError(f"agy 输出缺 response 字段 model={self.model}: {str(data)[:200]}")
                    return reply, _usage(data)
                last = problem
            if attempt < self.max_retries:
                time.sleep(self.retry_delay * (2 ** attempt))
        raise LLMError(f"重试耗尽（{self.max_retries} 次）：{last}")

    def cost_row(
        self,
        usage: dict,
        system: str,
        run_id: str,
        stage: str,
        seconds: float,
    ) -> dict:
        usd = (
            usage["prompt_tokens"] / 1e6 * self.prices["in_per_1m"]
            + usage["completion_tokens"] / 1e6 * self.prices["out_per_1m"]
        )
        amt = round(usd, 8)
        return {
            "system": system,
            "run_id": run_id,
            "stage": stage,
            "tokens_in": usage["prompt_tokens"],
            "tokens_out": usage["completion_tokens"],
            "calls": 1,
            "usd": amt,
            "cny": amt,
            "currency": "CNY",
            "seconds": round(seconds, 3),
        }
