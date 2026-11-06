"""中性扰动（spec §9）：不改语义的输入变换 ×2 版本。确定性（同输入同输出）；
语义保持由测试约束（词序列/标记集合不变）。用于 E4 扰动不变性。

三变换（参数见 _PARAMS，(name, version) → 参数）：
- reflow(text, width)：段落=空行分隔；段内空白归一后按 width 字符重排行
  （break_long_words=False，词元逐字不动——CJK 长串不被截断）。
- inject_headers(text, every, n_pages)：按 every 行/页模拟页眉，页首插入
  f"{HEADER_MARK} Patrons and Painters · p.<i>"，至多 n_pages 页。
- shift_footnote_markers(text, offset)：段内 [n]/[^n] 标记移至其后第 offset
  个句号/换行之前（把句中标记挪到句边界处，标记集合不变）。
"""
from __future__ import annotations

import re
import textwrap

HEADER_MARK = "〔page-header〕"
MARKER_RE = re.compile(r"\[\^?\d+\]")

_PARAMS = {("reflow", "v1"): 100, ("reflow", "v2"): 72,
           ("headers", "v1"): (25, 1), ("headers", "v2"): (12, 2),
           ("footnotes", "v1"): 1, ("footnotes", "v2"): 2}


def reflow(text: str, width: int) -> str:
    out_paras = []
    for para in text.split("\n\n"):
        flat = " ".join(para.split())
        if not flat:
            out_paras.append(para)
            continue
        out_paras.append("\n".join(textwrap.wrap(
            flat, width=width, break_long_words=False, break_on_hyphens=False)))
    return "\n\n".join(out_paras)


def inject_headers(text: str, every: int, n_pages: int) -> str:
    lines = text.splitlines()
    out: list[str] = []
    for i, ln in enumerate(lines):
        page = i // every
        if i % every == 0 and page < n_pages:
            out.append(f"{HEADER_MARK} Patrons and Painters · p.{page + 1}")
        out.append(ln)
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def shift_footnote_markers(text: str, offset: int) -> str:
    out_paras = []
    for para in text.split("\n\n"):
        out_paras.append(_shift_para(para, offset))
    return "\n\n".join(out_paras)


def _shift_para(para: str, offset: int) -> str:
    markers = list(MARKER_RE.finditer(para))
    inserts: dict[int, list[str]] = {}      # 目标下标（原串坐标）→ 插入的标记
    skip: set[int] = set()                  # 原串上要删除的标记字符下标
    for m in markers:
        boundaries = 0
        target = None
        for j in range(m.end(), len(para)):
            if para[j] in ".\n":
                boundaries += 1
                if boundaries == offset:
                    target = j
                    break
        if target is None or target == m.end():
            continue                        # 其后边界不足 offset 个，或已在位：不动
        skip.update(range(m.start(), m.end()))
        inserts.setdefault(target, []).append(m.group(0))
    if not skip:
        return para
    out: list[str] = []
    for i in range(len(para)):
        if i in inserts:
            out.append("".join(inserts[i]))   # 同一边界多标记按原文顺序
        if i in skip:
            continue
        out.append(para[i])
    if len(para) in inserts:
        out.append("".join(inserts[len(para)]))
    return "".join(out)


def transform(name: str, version: str, text: str) -> str:
    """查表分发；未知名字/版本 raise ValueError。"""
    if (name, version) not in _PARAMS:
        raise ValueError(f"未知扰动变换：{name}/{version}")
    param = _PARAMS[(name, version)]
    if name == "reflow":
        return reflow(text, param)
    if name == "headers":
        every, n_pages = param
        return inject_headers(text, every, n_pages)
    if name == "footnotes":
        return shift_footnote_markers(text, param)
    raise ValueError(f"未知扰动变换：{name}")


def is_header_line(ln: str) -> bool:
    return ln.startswith(HEADER_MARK)


def marker_set(text: str) -> set[str]:
    return set(MARKER_RE.findall(text))
