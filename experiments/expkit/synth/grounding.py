"""金标 Schema v3 确定性字符偏移反锚（Quote-First Grounding，对标 LangExtract 范式）。

原则：生成式 LLM 只输出原文逐字子串（surface_form / evidence_quote）及同段重名消歧线索
（occurrence 或 left_context），绝不让 LLM 自数行号或字符偏移；由本模块确定性反算出
源段 0-based 左闭右开字符区间 [start_char, end_char) 及物理行号区间，保证切片可审计。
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


def _pick_candidate(
    candidates: list[tuple[int, int]],
    seg_text: str,
    occurrence: int = 1,
    left_context: str = "",
) -> tuple[int, int]:
    """在多个同形候选区间中依据 left_context（优先）或 1-based occurrence 唯一定位。"""
    if len(candidates) == 1:
        return candidates[0]
    ctx_norm = _normalize_query(left_context).casefold() if left_context else ""
    if ctx_norm:
        scored: list[tuple[int, int, tuple[int, int]]] = []
        for idx, (s, e) in enumerate(candidates):
            prefix = _normalize_query(seg_text[max(0, s - max(80, len(ctx_norm) * 3)):s]).casefold()
            if prefix.endswith(ctx_norm):
                scored.append((2, -idx, (s, e)))
            elif ctx_norm in prefix:
                scored.append((1, -idx, (s, e)))
        if scored:
            scored.sort(reverse=True)
            return scored[0][2]
    occ = max(1, int(occurrence or 1))
    chosen_idx = min(occ - 1, len(candidates) - 1)
    return candidates[chosen_idx]


def resolve_substring_offset(
    seg_text: str,
    query: str,
    occurrence: int = 1,
    left_context: str = "",
) -> tuple[int, int, str] | None:
    """在源段 seg_text 中确定性定位 query，返回 (start_char, end_char, exact_slice)；失败返 None。"""
    q_raw = str(query or "").strip()
    if not q_raw or not seg_text:
        return None

    # 第 1 级：逐字精确子串查找
    exact_hits: list[tuple[int, int]] = []
    pos = 0
    while True:
        found = seg_text.find(q_raw, pos)
        if found < 0:
            break
        exact_hits.append((found, found + len(q_raw)))
        pos = found + 1
    if exact_hits:
        s, e = _pick_candidate(exact_hits, seg_text, occurrence=occurrence, left_context=left_context)
        return s, e, seg_text[s:e]

    # 第 2 级：印刷标点 / 空白 / OCR 行尾断词归一化精确对齐（包含大小写完全一致优先，次选 casefold）
    norm_seg, starts, ends = _build_normalized_index(seg_text)
    norm_q = _normalize_query(q_raw)
    if not norm_q or not norm_seg:
        return None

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
                orig_s = starts[found]
                orig_e = ends[end_idx - 1]
                norm_hits.append((orig_s, orig_e))
            pos = found + 1
        if norm_hits:
            s, e = _pick_candidate(norm_hits, seg_text, occurrence=occurrence, left_context=left_context)
            return s, e, seg_text[s:e]

    # 第 3 级：处理模型去掉了段首尾标点/引号或以省略号 `...`/`…` 拼接同句首尾（仅限长句 evidence_quote）
    ellipsis_parts = [p.strip() for p in re.split(r"\.{3,}|…", q_raw) if len(p.strip()) >= 8]
    if len(ellipsis_parts) >= 2:
        first_hit = resolve_substring_offset(seg_text, ellipsis_parts[0], occurrence=1, left_context=left_context)
        last_hit = resolve_substring_offset(seg_text, ellipsis_parts[-1], occurrence=1)
        if first_hit and last_hit and first_hit[0] < last_hit[1] and (last_hit[1] - first_hit[0]) <= 1200:
            s, e = first_hit[0], last_hit[1]
            return s, e, seg_text[s:e]

    return None


def char_span_to_line_span(seg_text: str, start_char: int, end_char: int, base_line: int = 1) -> str:
    """把段内 [start_char, end_char) 确定性换算为 L<start>-L<end>（base_line=1 为段内行号，传 S0 line_start 为章物理行号）。"""
    if start_char < 0 or end_char <= start_char or end_char > len(seg_text):
        raise ValueError(f"非法字符偏移 [{start_char}, {end_char})，段长 {len(seg_text)}")
    line_a = base_line + seg_text.count("\n", 0, start_char)
    line_b = base_line + seg_text.count("\n", 0, max(start_char, end_char - 1))
    return f"L{line_a}-L{line_b}"
