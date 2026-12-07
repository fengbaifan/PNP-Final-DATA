"""claude CLI 无头（print 模式）执行通道的 LLM 客户端：annot_b 专用
（2026-11-21 用户决定，记要见 models.json comment）。与 llm.ChatClient 同接口
（chat/cost_row），经 client_for_role 在 provider=="claude-cli" 时换装——
annot_a 单发 API、annot_b 本机 claude -p：两个模型方法异构，抽取金标的候选生成与
E2 审计的预裁决都让它们各出一遍（方法异构降低两侧的相关错误）。

输入对齐（agent 侧与单发调用看到的信息完全相同）：--bare 跳过 CLAUDE.md/
自动记忆/技能/MCP；--tools "" 零内建工具；--strict-mcp-config 断掉环境 MCP；
--no-session-persistence 不落会话；--max-turns 1 封顶轮次；cwd 用空临时目录
杜绝项目级配置加载。提示词单轮原样走 stdin（不调整提示词；Windows argv 有
~32K 上限故不走参数），多轮（expkit/runtime/batch.py 的 chat_until_ok
重试反馈）摊平为 [用户]/[助手]
转录、内容逐字不改。usage 映射：prompt_tokens = input + cache_creation +
cache_read（cache 读写在 Anthropic 计费口径里都属输入侧）。成本行价格取
models.json 角色 prices，不采信 CLI 自带 total_cost_usd（GLM 等第三方后端
无价表，值为 0/垃圾）。

2026-11-22 通道修复（实跑坐实缺陷，用户裁决 thinking 保持开启——agent
通道需要；不换模型、不回归单发 API）：
- 超时树杀：subprocess.run 的 Windows 超时只杀直接子进程（.cmd 垫片），
  真正干活的 claude.exe 孙进程残留持有管道，排空永久悬挂、重试永不发生
  （实跑：744s+ 无重试进程产生）。改手动 Popen + communicate(timeout)，
  超时先杀整树（Windows taskkill /F /T，POSIX killpg）再短超时收尸排空，
  随后走既有退避重试。
- 角色级执行参数（models.json 唯一切换点原则）：cli_env 注入子进程环境
  （如 CLAUDE_CODE_MAX_OUTPUT_TOKENS——官方对 Claude Code 认不出的模型 ID
  默认 32000、上限 128000；glm-5.3 即认不出的模型，thinking 保留口径下
  大段思考需求 6–12 万 tokens，不抬上限必截断）；cli_timeout_s 覆盖缺省
  600s（大段 thinking 下生成 10–25 分钟，600s 必超）。
- MAX_THINKING_TOKENS=0 经 GLM 代理层不生效（900s 探针证）；CLAUDE_CODE_
  EXTRA_BODY 直塞请求体可关思考（49s/4,619 tokens 实测）但用户裁决保留
  thinking 开启，故 cli_env 不配禁用项。
采样参数（2026-11-28 核实，S6）：claude CLI 无温度开关——本机 2.1.331
`claude --help` 无 --temperature/--top-p/--top-k/--seed；且 Anthropic Messages
API 2026-10-21 起，带 temperature/top_p/top_k 的请求一律 400（即使传默认值），
SDK 与 CLI 均已移除这三个参数，缺省按 temperature=1.0 采样
（platform.claude.com/docs/en/api/migration-2026-10-21）。故 chat() 的
temperature 形参只为与 ChatClient 同接口而存在，收下不转发、不放环境变量；
run 的 _meta.json 记 null（未下发）而非 0.0（见 runners.common.sampling_record）。
max output tokens 仍经 cli_env 控制。
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time

from experiments.expkit.runtime import envload
from experiments.expkit.runtime.llm import LLMError


def _resolve_cli(name: str) -> list[str]:
    """claude 可执行名 → 实际拉起命令前缀。解析到真实路径后返回；
    Windows npm 安装是 .cmd/.bat 垫片，CreateProcess 不能直接执行，
    须经 cmd.exe（ComSpec）/d /s /c 转发（提示词走 stdin 不进命令行，
    无批处理转义注入面）。"""
    resolved = shutil.which(name)
    if resolved is None:
        raise LLMError(f"claude CLI 不在 PATH：{name}")
    if resolved.lower().endswith((".cmd", ".bat")):
        return [os.environ.get("ComSpec", "cmd.exe"), "/d", "/s", "/c", resolved]
    return [resolved]


#: 零工具无头调用的固定 flags（顺序无关；--model 由角色配置追加）
_FIXED_ARGS = ("--bare", "-p", "--output-format", "json", "--tools", "",
               "--strict-mcp-config", "--no-session-persistence",
               "--max-turns", "1")

#: 树杀后收尸排空的短超时（树已死管道应即刻关闭；防极端残端二次悬挂）
_DRAIN_TIMEOUT_S = 30


def _flatten(messages: list[dict]) -> str:
    """messages → 提示词：单轮原样；多轮摊平为转录（内容逐字不改）。"""
    if len(messages) == 1:
        return str(messages[0]["content"])
    parts = []
    for m in messages:
        who = "用户" if m.get("role") == "user" else "助手"
        parts.append(f"[{who}]\n{m.get('content', '')}")
    return "\n\n".join(parts)


def _usage(data: dict) -> dict:
    """result 对象的 usage → ChatClient 同形（cache 计入输入侧）。"""
    u = data.get("usage") or {}
    return {"prompt_tokens": (u.get("input_tokens", 0)
                              + u.get("cache_creation_input_tokens", 0)
                              + u.get("cache_read_input_tokens", 0)),
            "completion_tokens": u.get("output_tokens", 0)}


def _kill_tree(proc) -> None:
    """杀整进程树。Windows：垫片链 python→cmd.exe→claude.exe，直接
    proc.kill() 只杀 cmd.exe（2026-11-21 实跑坐实孙进程残留悬挂管道），
    taskkill /T 连树杀；POSIX：start_new_session 建组后 killpg。
    末尾 proc.kill() 兜底直杀直接子进程。"""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                       capture_output=True)
    else:
        try:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    proc.kill()


class ClaudeCliClient:
    #: 本客户端走的采样通道，运行记录据此写（见 runners.common.sampling_record）
    SAMPLING_CHANNEL = "claude-cli"

    def __init__(self, model_cfg: dict, max_retries: int = 3,
                 timeout: int | None = None, retry_delay: float = 2.0):
        self.cfg = model_cfg
        self.model = model_cfg["model"]
        self.cli = model_cfg.get("cli", "claude")
        self.prices = model_cfg.get("prices", {"in_per_1m": 0.0, "out_per_1m": 0.0})
        #: 角色级子进程环境覆盖（继承 os.environ 后叠加；缺省不传 env）
        self.cli_env = {str(k): str(v)
                        for k, v in (model_cfg.get("cli_env") or {}).items()}
        #: 超时：显式形参 > 角色 cli_timeout_s > 缺省 600s
        self.timeout = int(timeout if timeout is not None
                           else (model_cfg.get("cli_timeout_s") or 600))
        self.max_retries = max_retries
        self.retry_delay = retry_delay
        envload.load_local_env()   # 物化本地 .env（ANTHROPIC_* 覆盖，setdefault）
        self._launch = _resolve_cli(self.cli)   # 真实路径（.cmd 垫片经 cmd.exe）

    def _parse(self, cp) -> tuple[dict | None, str | None]:
        """stdout → (result 对象, 失败原因)。非 result JSON 返回原因供重试/报错。"""
        try:
            data = json.loads(cp.stdout)
        except (json.JSONDecodeError, ValueError):
            data = None
        if isinstance(data, dict) and data.get("type") == "result":
            return data, None
        if cp.returncode != 0:
            return None, (f"exit {cp.returncode}: "
                          f"{(cp.stderr or cp.stdout or '')[:200]}")
        return None, f"stdout 非 result JSON: {(cp.stdout or '')[:200]}"

    def chat(self, messages: list[dict], temperature: float = 0.0,
             max_tokens: int | None = None,
             json_schema: dict | None = None) -> tuple[str, dict]:
        # temperature 不参与 cmd 构造：CLI 无此开关（见模块 docstring），
        # 传进来的值不会被下发，_meta.json 亦记 null。
        prompt = _flatten(messages)
        cmd = [*self._launch, *_FIXED_ARGS, "--model", self.model]
        if json_schema is not None and self.cfg.get("use_json_schema"):
            cmd.extend(["--json-schema", json.dumps(json_schema, ensure_ascii=False)])
        env = {**os.environ, **self.cli_env} if self.cli_env else None
        last = None
        for attempt in range(self.max_retries + 1):
            try:
                with tempfile.TemporaryDirectory() as td:
                    kw: dict = {"stdin": subprocess.PIPE,
                                "stdout": subprocess.PIPE,
                                "stderr": subprocess.PIPE, "text": True,
                                "encoding": "utf-8", "errors": "replace",
                                "cwd": td}
                    if env is not None:
                        kw["env"] = env
                    if os.name != "nt":
                        kw["start_new_session"] = True   # 供 killpg 树杀
                    proc = subprocess.Popen(cmd, **kw)
                    try:
                        out, err = proc.communicate(prompt, timeout=self.timeout)
                    except subprocess.TimeoutExpired:
                        _kill_tree(proc)
                        try:                      # 树死后收尸排空（短超时兜底）
                            proc.communicate(timeout=_DRAIN_TIMEOUT_S)
                        except subprocess.TimeoutExpired:
                            pass                   # 极端残端：放弃排空直接重试
                        raise
            except subprocess.TimeoutExpired:
                last = f"timeout {self.timeout}s"
            else:
                cp = subprocess.CompletedProcess(cmd, proc.returncode,
                                                 stdout=out, stderr=err)
                data, problem = self._parse(cp)
                if data is not None:
                    if data.get("is_error"):
                        raise LLMError(
                            f"claude -p is_error model={self.model}: "
                            f"{data.get('result') or data.get('errors')}")
                    if data.get("structured_output") is not None and not data.get("result"):
                        return json.dumps(data["structured_output"], ensure_ascii=False), _usage(data)
                    if data.get("result") is None:
                        raise LLMError(f"result 字段缺失 model={self.model}: "
                                       f"{str(data)[:200]}")
                    return str(data["result"]), _usage(data)
                last = problem                # 瞬时失败：退避后重试
            if attempt < self.max_retries:
                time.sleep(self.retry_delay * (2 ** attempt))
        raise LLMError(f"重试耗尽（{self.max_retries} 次）：{last}")

    def cost_row(self, usage: dict, system: str, run_id: str, stage: str,
                 seconds: float) -> dict:
        usd = (usage["prompt_tokens"] / 1e6 * self.prices["in_per_1m"]
               + usage["completion_tokens"] / 1e6 * self.prices["out_per_1m"])
        amt = round(usd, 8)
        return {"system": system, "run_id": run_id, "stage": stage,
                "tokens_in": usage["prompt_tokens"],
                "tokens_out": usage["completion_tokens"], "calls": 1,
                "usd": amt, "cny": amt, "currency": "CNY",
                "seconds": round(seconds, 3)}
