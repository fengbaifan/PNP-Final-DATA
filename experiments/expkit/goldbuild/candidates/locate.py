"""给一批提及在页块正文里定位（设计说明 4.2 第 1 步的定位规则）。

模型给每处提及写了原文子串 `text` 和必填的上下文 `context`（带上这处提及、前后各 1–3 个词的连续片段）。
- `text` 在页内只出现一次，或 `context` 只对得上其中一处：直接定位；同一处被原样列了几遍也都落到这里。
- `context` 对得上不止一处：按列出顺序依次对上还没被占用的位置；都被占用了就返回一句说明，反馈给模型重试。
- `context` 一处都对不上：返回一句带每一处前后文的说明，反馈给模型重试。
定位一律容许引号、破折号、行尾连字符之类的印刷差异。
"""
from __future__ import annotations

import re
from collections.abc import Sequence

from experiments.expkit.goldbuild.grounding import find_all_offsets

_TOKEN_RE = re.compile(r"\S+")


def _surrounding(page_text: str, start: int, end: int, words: int = 5) -> str:
    """一处出现位置连同它前后各若干个词的原文片段（换行折成空格）。"""
    before = list(_TOKEN_RE.finditer(page_text[:start]))[-words:]
    after = list(_TOKEN_RE.finditer(page_text[end:]))[:words]
    left = before[0].start() if before else start
    right = end + after[-1].end() if after else end
    return page_text[left:right].replace("\n", " ")


def locate_mentions(page_text: str, mentions: Sequence[dict]) -> list[tuple[int, int] | str]:
    """给一批提及定位，返回与 `mentions` 等长的列表：定位成功是 (start, end)，失败是一句给模型看的说明。"""
    results: list[tuple[int, int] | str] = [None] * len(mentions)  # type: ignore[list-item]
    by_text: dict[str, list[int]] = {}
    for i, m in enumerate(mentions):
        by_text.setdefault(m["text"], []).append(i)

    for text, indexes in by_text.items():
        hits = find_all_offsets(page_text, text)
        if not hits:
            for i in indexes:
                results[i] = f"提及「{text}」未逐字出现在页块正文中，请原样复制原文子串"
            continue
        if len(hits) == 1:
            # 写法在页内只出现一次：直接定位，context 有细微出入也不打回
            for i in indexes:
                results[i] = hits[0]
            continue
        used: set[tuple[int, int]] = set()
        for i in indexes:
            context = mentions[i].get("context") or ""
            context_hits = find_all_offsets(page_text, context) if context else []
            compatible = [
                h for h in hits
                if any(cs <= h[0] and h[1] <= ce for cs, ce in context_hits)
            ]
            if not compatible:
                shown = "；".join(_surrounding(page_text, b, e) for b, e in hits)
                results[i] = (
                    f"提及「{text}」在页内出现 {len(hits)} 处，context「{context}」对不上任何一处；"
                    f"各处前后文：{shown}"
                )
                continue
            if len(compatible) == 1:
                # 只有一处对得上：直接定位；同一处被原样列了几遍也都落到这里，是不是重复由上游合并
                results[i] = compatible[0]
                continue
            free = next((h for h in compatible if h not in used), None)
            if free is None:
                results[i] = f"提及「{text}」与另一条提及落到了正文同一处"
                continue
            used.add(free)
            results[i] = free
    return results
