"""确定性分句：把一个页块的正文切成互不重叠的句子区间（左闭右开的字符偏移）。

规则（全部确定，同一个正文永远切出同一组句子）：
- 句末是一串句末标点，可跟闭引号或闭括号与至多两位脚注序号；其后须是空白或正文末尾。
- 标点前的词若是常见缩写或单个字母（人名缩写），不切；所有格（Peter's、Peter’s）先去掉再判断。
- 标点后第一个非空白字符若是小写字母、数字，或是逗号、分号等，或又一个句点（间隔开的省略号 . . .），不切。
- 每个句段去掉开头的空白；句段覆盖全部非空白字符、互不重叠；没有句末标点的正文是一句。
宁可少切，不可切碎：脚注插进正文这类排印情况会留下长句，不强行切开。
"""
from __future__ import annotations

import re

ABBREVIATIONS: frozenset[str] = frozenset(
    "st mt no pp p vol cf ca c d b fl fig col cols ser ed edn trans doc docs ms mss lib bibl op cit cap "
    "sir dr mr mrs jr sr".split()
)

_END_RE = re.compile(r"[.!?]+[\"”’)\]]*\d{0,2}")
_LAST_WORD_RE = re.compile(r"([A-Za-z]+)(?:['’]s)?$")
_NEXT_CHAR_RE = re.compile(r"\s*(.)", re.S)
_NO_BREAK_AFTER = ",;:)]…."


def split_sentences(text: str) -> list[tuple[int, int]]:
    """返回每个句子的 [start, end) 字符区间，按正文顺序。"""
    bounds: list[int] = []
    for m in _END_RE.finditer(text):
        end = m.end()
        if end < len(text) and not text[end].isspace():
            continue
        word = _LAST_WORD_RE.search(text[:m.start()])
        if word and (word.group(1).lower() in ABBREVIATIONS or len(word.group(1)) == 1):
            continue
        nxt = _NEXT_CHAR_RE.match(text, end)
        if nxt and (nxt.group(1).islower() or nxt.group(1).isdigit() or nxt.group(1) in _NO_BREAK_AFTER):
            continue
        bounds.append(end)

    spans: list[tuple[int, int]] = []
    start = 0
    for end in bounds:
        while start < end and text[start].isspace():
            start += 1
        if text[start:end].strip():
            spans.append((start, end))
        start = end
    while start < len(text) and text[start].isspace():
        start += 1
    if text[start:].strip():
        spans.append((start, len(text)))
    return spans
