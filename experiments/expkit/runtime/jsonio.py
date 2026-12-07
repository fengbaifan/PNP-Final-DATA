"""模型输出 JSON 的解析与计时小件。

解析分三步：先严格解析，通过就说明输出完整；不通过再看是不是被截断（最外层的括号到最后没有闭合），是就报错；
其余情况（代码围栏、前后的杂讯文字、尾逗号、单引号）交给 json_repair 修复。修复几乎不会失败，所以截断的输出也会被
修成一份更短却合法的结果——那等于悄悄丢了后半截，必须在这里挡下来。
修出来的东西合不合用，仍由调用方的结构校验说话。运行器、匹配、裁判与金标候选生成都经这里取 JSON。

- loads：只管修复，修出来什么就是什么，不抛错；没有 JSON 时是空字符串。
- load_object、load_array：被截断、或修出来的不是对象 / 数组，就抛 ValueError。
"""
from __future__ import annotations

import json
import re
import time

from json_repair import loads as _repair_loads

_FENCE_RE = re.compile(r"```(?:json)?\s*(.+?)\s*```", re.S)


def loads(text: str) -> object:
    """只做修复的解析，不抛错；没有 JSON 时返回空字符串。"""
    return _repair_loads(text if isinstance(text, str) else str(text or ""))


def _strip_fence(text: str) -> str:
    """去掉模型常加的代码围栏。"""
    match = _FENCE_RE.search(text.strip())
    return match.group(1).strip() if match else text.strip()


def _is_truncated(text: str) -> bool:
    """从第一处 { 或 [ 起，字符串之外的括号到最后都没有回到零层：输出被截断了。"""
    body = _strip_fence(text)
    starts = [i for i in (body.find("{"), body.find("[")) if i >= 0]
    if not starts:
        return False
    depth = 0
    in_string = False
    escaped = False
    for ch in body[min(starts):]:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
            continue
        if ch == '"':
            in_string = True
        elif ch in "{[":
            depth += 1
        elif ch in "}]":
            depth -= 1
            if depth <= 0:
                return False
    return True


def _parse(text: str):
    raw = text if isinstance(text, str) else str(text or "")
    try:
        return json.loads(_strip_fence(raw))      # 严格解析通过，输出一定完整
    except ValueError:
        if _is_truncated(raw):
            raise ValueError(f"输出被截断，JSON 没有闭合：{raw[-120:]!r}") from None
        return _repair_loads(raw)


def _load(text: str, want: type, label: str):
    out = _parse(text)
    if not isinstance(out, want):
        raise ValueError(f"输出里的 JSON 不是{label}，而是 {type(out).__name__}：{str(text)[:200]!r}")
    return out


def load_object(text: str) -> dict:
    """解析出一个 JSON 对象；被截断、或修出来的不是对象，就抛 ValueError。"""
    return _load(text, dict, "对象")


def load_array(text: str) -> list:
    """解析出一个 JSON 数组；被截断、或修出来的不是数组，就抛 ValueError。"""
    return _load(text, list, "数组")


class Timer:
    """墙钟计时上下文（with Timer() as t: ... t.seconds）；无 runner 依赖。"""

    def __enter__(self):
        self.t0 = time.monotonic()
        return self

    def __exit__(self, *a):
        self.seconds = time.monotonic() - self.t0
