"""原文逐字子串的确定性定位（Quote-First Grounding，对标 LangExtract 范式）。

原则：生成式模型只输出原文的逐字子串（提及文字、证据引文），绝不让它自数行号或字符偏移；
由本模块在页块正文里确定性找出 0-based 左闭右开字符区间 [start, end)，保证切片可审计。
"""
from __future__ import annotations

import re
import unicodedata

# 常见印刷引号/撇号/破折号等价映射（单字符对单字符，保持索引映射清晰）
_CHAR_EQUIV = str.maketrans({
    "\u2018": "'",
    "\u2019": "'",
    "\u201c": '"',
    "\u201d": '"',
    "\u2013": "-",
    "\u2014": "-",
    "\u00ad": "",   # soft hyphen
})


def _build_normalized_index(text: str) -> tuple[str, list[int], list[int]]:
    """将源段文本归一化为紧凑可搜串，同时维护每个归一化字符在原串中的 (orig_start, orig_end)。

    处理三类常见印刷/OCR 差异而不改变词汇本身：
    1. Unicode NFKC + 弯直引号/破折号归一；
    2. OCR 行尾连字符断词（如 `altar-\\npieces` 或 `altar\\u00ad\\npieces` → `altarpieces`）；
    3. 连续空白（含换行）折叠为单个空格。
    """
    n = len(text)
    norm_chars: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    i = 0
    while i < n:
        ch = text[i]
        # 行尾连字符断词：<字母> + '-'/'\xad' + 可选水平空白 + '\n' + 可选水平空白 + <字母>
        if ch in ("-", "\u00ad") and norm_chars and norm_chars[-1].isalpha():
            j = i + 1
            while j < n and text[j] in (" ", "\t", "\r"):
                j += 1
            if j < n and text[j] == "\n":
                k = j + 1
                while k < n and text[k] in (" ", "\t"):
                    k += 1
                if k < n and text[k].isalpha():
                    i = k
                    continue
        if ch == "\u00ad":
            i += 1
            continue
        if ch.isspace():
            j = i + 1
            while j < n and text[j].isspace():
                j += 1
            if norm_chars and norm_chars[-1] != " ":
                norm_chars.append(" ")
                starts.append(i)
                ends.append(j)
            i = j
            continue
        mapped = unicodedata.normalize("NFKC", ch).translate(_CHAR_EQUIV)
        if not mapped:
            i += 1
            continue
        for mc in mapped:
            norm_chars.append(mc)
            starts.append(i)
            ends.append(i + 1)
        i += 1

    # 去除首尾空白
    while norm_chars and norm_chars[0] == " ":
        norm_chars.pop(0)
        starts.pop(0)
        ends.pop(0)
    while norm_chars and norm_chars[-1] == " ":
        norm_chars.pop()
        starts.pop()
        ends.pop()
    return "".join(norm_chars), starts, ends


def _normalize_query(query: str) -> str:
    norm, _, _ = _build_normalized_index(query)
    return norm


def _exact_hits(seg_text: str, query: str) -> list[tuple[int, int]]:
    """第 1 级：逐字精确子串的全部出现位置（含更长词内部的命中），按起点升序。"""
    hits: list[tuple[int, int]] = []
    pos = 0
    while True:
        found = seg_text.find(query, pos)
        if found < 0:
            return hits
        hits.append((found, found + len(query)))
        pos = found + 1


def _normalized_hits(seg_text: str, query: str) -> list[tuple[int, int]]:
    """第 2 级：按印刷标点 / 空白 / OCR 行尾断词归一化之后的全部出现位置；先分大小写，一处都没有再不分大小写。"""
    norm_seg, starts, ends = _build_normalized_index(seg_text)
    norm_q = _normalize_query(query)
    if not norm_q or not norm_seg:
        return []

    for target_seg, target_q in ((norm_seg, norm_q), (norm_seg.casefold(), norm_q.casefold())):
        if len(target_seg) != len(norm_seg) or len(target_q) != len(norm_q):
            continue
        norm_hits: list[tuple[int, int]] = []
        pos = 0
        while True:
            found = target_seg.find(target_q, pos)
            if found < 0:
                break
            # 防止极短词在单词内部误命中：两端若是字母数字须在词边界
            left_ok = found == 0 or not (target_q[0].isalnum() and target_seg[found - 1].isalnum())
            end_idx = found + len(target_q)
            right_ok = end_idx == len(target_seg) or not (
                target_q[-1].isalnum() and target_seg[end_idx].isalnum()
            )
            if left_ok and right_ok:
                norm_hits.append((starts[found], ends[end_idx - 1]))
            pos = found + 1
        if norm_hits:
            return norm_hits
    return []


def find_all_offsets(seg_text: str, query: str) -> list[tuple[int, int]]:
    """query 在 seg_text 里的全部出现位置 [start_char, end_char)，按起点升序；找不到返回空列表。

    先按逐字精确找；一处都没有再按印刷差异归一化找（弯直引号、破折号、软连字符、行尾断词、空白折叠）。
    候选生成靠它给提及与证据定位，建库、池化、审定记录转换也用它核对原文。
    """
    q_raw = str(query or "").strip()
    if not q_raw or not seg_text:
        return []
    return _exact_hits(seg_text, q_raw) or _normalized_hits(seg_text, q_raw)


_ELLIPSIS_RE = re.compile(r"\.{3,}|…")
#: 省略号两侧的片段至少这么长，才算「跳过了中间文字」而不是省略号本身写错了。
_ELLIPSIS_PART_MIN = 8
#: 省略号连接后的证据范围上限（字符）。
_ELLIPSIS_SPAN_MAX = 1200
#: 忽略空白去找时，引文至少这么长，免得极短的片段在正文里乱命中。
_WHITESPACE_FREE_MIN = 12


def _whitespace_free_hit(seg_text: str, query: str) -> tuple[int, int] | None:
    """去掉全部空白之后查找，再把位置换算回原文：容许原文缺空格、多空格、跨行。"""
    chars: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    run = ""
    for i, ch in enumerate(seg_text):
        if ch.isspace():
            continue
        chars.append(ch)
        starts.append(i)
        ends.append(i + 1)
    compact = "".join(chars)
    q_compact = "".join(query.split())
    if len(q_compact) < _WHITESPACE_FREE_MIN:
        return None
    for target, target_q in ((compact, q_compact), (compact.casefold(), q_compact.casefold())):
        found = target.find(target_q)
        if found >= 0:
            return starts[found], ends[found + len(target_q) - 1]
    return None


def _locate_evidence_part(seg_text: str, part: str) -> tuple[int, int] | None:
    hits = find_all_offsets(seg_text, part)
    return hits[0] if hits else _whitespace_free_hit(seg_text, part)


def find_evidence_span(seg_text: str, quote: str) -> tuple[int, int] | None:
    """给一条断言的证据引文定位，返回它在 seg_text 里的第一处 [start, end)；找不到返回 None。

    在 `find_all_offsets` 的两级之上再容许两种常见的引文写法：
    - 用省略号跳过了中间文字（`A ... B`）：取从 A 的开头到 B 的结尾的原文范围；
    - 原文缺空格、多空格或跨行（扫描文本里 `ofhis` 被写成 `of his`）：去掉全部空白后再找，位置换算回原文。
    范围一律是正文里真实连续的一段，存下来的引文就是这段的切片。
    """
    q_raw = str(quote or "").strip()
    if not q_raw or not seg_text:
        return None
    hits = find_all_offsets(seg_text, q_raw)
    if hits:
        return hits[0]
    parts = [p.strip() for p in _ELLIPSIS_RE.split(q_raw) if len(p.strip()) >= _ELLIPSIS_PART_MIN]
    if len(parts) >= 2:
        first = _locate_evidence_part(seg_text, parts[0])
        last = _locate_evidence_part(seg_text, parts[-1])
        if first and last and first[0] < last[1] and last[1] - first[0] <= _ELLIPSIS_SPAN_MAX:
            return first[0], last[1]
    return _whitespace_free_hit(seg_text, q_raw)
