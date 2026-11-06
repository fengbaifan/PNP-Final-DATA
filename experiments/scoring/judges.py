"""裁判层 LLM 适配：把 ChatClient 包成 DeepEval 自定义模型。

- generate 支持 schema（pydantic）：JSON 指令注入 + 解析 + 校验，
  失败带错误反馈重试一次，两次失败抛错（不静默降级）；
- 成本行写入 cost_sink（调用方落盘 scores/<v>/judge-cost.jsonl）；
- DEEPEVAL_TELEMETRY_OPT_OUT 在 import deepeval 前置位（禁止遥测外呼）。

接口契约（2026-11-06 对照 deepeval 4.3.3 实测核实）：基类为 ABC 非 pydantic
（普通属性赋值可用）；DeepEval 内部调用点以 .generate(prompt, schema=Model)
形式传 pydantic 类（26 处，models/scorer/synthesizer），本适配器签名与之匹配。
"""
from __future__ import annotations

import json
import os
import re
import time

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")

from deepeval.models import DeepEvalBaseLLM  # noqa: E402


def extract_json(text: str) -> dict:
    """从裁判输出提取首个 JSON 对象（容忍 ```json 围栏与前后缀文字）。"""
    s = str(text).strip()
    m = re.search(r"```(?:json)?\s*(.+?)\s*```", s, re.S)
    if m:
        s = m.group(1)
    start = s.find("{")
    if start < 0:
        raise ValueError("输出无 JSON 对象")
    depth = 0
    for i in range(start, len(s)):
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                return json.loads(s[start:i + 1])
    raise ValueError("JSON 对象未闭合")


class JudgeLLM(DeepEvalBaseLLM):
    def __init__(self, chat_client, cost_sink: list | None = None,
                 name: str | None = None):
        self._client = chat_client
        self._name = name or chat_client.model
        self.cost_sink = cost_sink if cost_sink is not None else []
        self._last_prompt = ""

    def load_model(self):
        return self._client

    def get_model_name(self) -> str:
        return self._name

    def _one(self, prompt: str) -> str:
        self._last_prompt = prompt
        t0 = time.monotonic()
        text, usage = self._client.chat([{"role": "user", "content": prompt}])
        self.cost_sink.append({
            "judge": self._name, "tokens_in": usage["prompt_tokens"],
            "tokens_out": usage["completion_tokens"], "calls": 1,
            "usd": round(usage["prompt_tokens"] / 1e6 * self._client.prices["in_per_1m"]
                         + usage["completion_tokens"] / 1e6 * self._client.prices["out_per_1m"], 8),
            "seconds": round(time.monotonic() - t0, 3)})
        return text

    def chat(self, messages, temperature: float = 0.0, max_tokens=None):
        """ChatClient 风格入口（judge_metrics 的自定义指标走此约定）。

        成本行经 _one 计入 cost_sink；usage 返回空（真实用量已在 sink）。
        """
        prompt = (messages[0]["content"] if isinstance(messages, list)
                  else str(messages))
        return self._one(prompt), {"prompt_tokens": 0, "completion_tokens": 0}

    def _generate(self, prompt: str, schema=None):
        if schema is None:
            return self._one(prompt)
        fields = getattr(schema, "model_fields", {})
        instr = ("\n\n只输出一个 JSON 对象，字段："
                 + ", ".join(f'"{n}"' for n in fields) + "。不要输出其他文字。")
        last_err = None
        for attempt in range(2):
            p = prompt + instr if attempt == 0 else (
                prompt + instr
                + f"\n你上次的输出未通过校验：{last_err}\n请修正后重新只输出该 JSON 对象。")
            try:
                return schema.model_validate(extract_json(self._one(p)))
            except Exception as exc:
                last_err = str(exc)[:200]
        raise ValueError(f"裁判结构化输出两次未通过校验：{last_err}")

    def generate(self, prompt: str, schema=None, stop=None):
        return self._generate(prompt, schema)

    async def a_generate(self, prompt: str, schema=None, stop=None):
        return self._generate(prompt, schema)
