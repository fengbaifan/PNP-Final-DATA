"""LLM 输出 JSON 数组提取 + 计时小工具（自 runners/common.py 上移，依赖反转）。

层级方向必须是 runners→expkit 单向：expkit/matching.py 需要数组提取与计时，
故两者自 runners/common.py 移入 expkit（对象版三件套 parse_object/
require_list/json_object_snippet 仍留 runners/common.py——仅运行器使用）。
runners 侧（b0-b3）改从本模块 import Timer。
"""
from __future__ import annotations

import json
import re
import time


def extract_json_array(text: str) -> list:
    """从模型输出提取 JSON 数组：优先 ```json 围栏，其次首个平衡 [ ... ] 段。

    局限：括号扫描不感知字符串内的 [ ]；围栏/数组 JSON 损坏时抛
    json.JSONDecodeError（ValueError 子类）；多个围栏时取首个。
    """
    m = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", text, re.S)
    if m:
        return json.loads(m.group(1))
    start = text.find("[")
    if start >= 0:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "[":
                depth += 1
            elif text[i] == "]":
                depth -= 1
                if depth == 0:
                    return json.loads(text[start:i + 1])
    raise ValueError(f"输出中无 JSON 数组：{text[:200]!r}")


def extract_json_object(text: str) -> dict:
    """从模型输出提取首个 JSON 对象：优先 ```json 围栏内容，其次首个平衡 { } 段。

    算法与 scoring/judges.extract_json 相同（围栏整体取用后做 brace 深度扫描，
    非贪婪围栏不会在嵌套内层 } 截断）；expkit 不得 import scoring/runners，
    故此处独立实现。括号扫描不感知字符串内的 { }；JSON 损坏抛
    json.JSONDecodeError（ValueError 子类）。
    """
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


class Timer:
    """墙钟计时上下文（with Timer() as t: ... t.seconds）；无 runner 依赖。"""

    def __enter__(self):
        self.t0 = time.monotonic(); return self

    def __exit__(self, *a):
        self.seconds = time.monotonic() - self.t0
