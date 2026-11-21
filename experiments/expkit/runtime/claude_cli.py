"""claude CLI 无头（print 模式）执行通道的 LLM 客户端：draft_b 专用
（2026-11-21 用户决定，记要见 models.json comment）。与 llm.ChatClient 同接口
（chat/cost_row），经 client_for_role 在 provider=="claude-cli" 时换装——
draft_a 单发 API、draft_b 本机 claude -p，构成方法异构双草稿（金标一致项
免人工，方法异构降低两侧相关错误）。

输入对齐（agent 侧与单发调用看到的信息完全相同）：--bare 跳过 CLAUDE.md/
自动记忆/技能/MCP；--tools "" 零内建工具；--strict-mcp-config 断掉环境 MCP；
--no-session-persistence 不落会话；--max-turns 1 封顶轮次；cwd 用空临时目录
杜绝项目级配置加载。提示词单轮原样走 stdin（不调整提示词；Windows argv 有
~32K 上限故不走参数），多轮（_chat_until_ok 重试反馈）摊平为 [用户]/[助手]
转录、内容逐字不改。usage 映射：prompt_tokens = input + cache_creation +
cache_read（cache 读写在 Anthropic 计费口径里都属输入侧）。成本行价格取
models.json 角色 prices，不采信 CLI 自带 total_cost_usd（GLM 等第三方后端
无价表，值为 0/垃圾）。temperature/max_tokens 无 CLI 控制手段，收下忽略。
"""
from __future__ import annotations

import json
import os
import shutil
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


class ClaudeCliClient:
    def __init__(self, model_cfg: dict, max_retries: int = 3,
                 timeout: int = 600, retry_delay: float = 2.0):
        self.cfg = model_cfg
        self.model = model_cfg["model"]
        self.cli = model_cfg.get("cli", "claude")
        self.prices = model_cfg.get("prices", {"in_per_1m": 0.0, "out_per_1m": 0.0})
        self.max_retries = max_retries
        self.timeout = timeout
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
             max_tokens: int | None = None) -> tuple[str, dict]:
        prompt = _flatten(messages)
        cmd = [*self._launch, *_FIXED_ARGS, "--model", self.model]
        last = None
        for attempt in range(self.max_retries + 1):
            try:
                with tempfile.TemporaryDirectory() as td:
                    cp = subprocess.run(cmd, input=prompt, capture_output=True,
                                        text=True, encoding="utf-8",
                                        errors="replace", cwd=td,
                                        timeout=self.timeout)
            except subprocess.TimeoutExpired:
                last = f"timeout {self.timeout}s"
            else:
                data, problem = self._parse(cp)
                if data is not None:
                    if data.get("is_error"):
                        raise LLMError(
                            f"claude -p is_error model={self.model}: "
                            f"{data.get('result') or data.get('errors')}")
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
        return {"system": system, "run_id": run_id, "stage": stage,
                "tokens_in": usage["prompt_tokens"],
                "tokens_out": usage["completion_tokens"], "calls": 1,
                "usd": round(usd, 8), "seconds": round(seconds, 3)}
