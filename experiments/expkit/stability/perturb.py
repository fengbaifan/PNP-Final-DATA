"""中性扰动（spec §9）：不改语义的输入变换 ×2 版本。确定性（同输入同输出）；
语义保持由测试约束（词序列/标记集合不变）。用于 E4 扰动不变性。

三变换（参数见 _PARAMS，(name, version) → 参数）：
- reflow(text, width)：段落=空行分隔；段内空白归一后按 width 字符重排行
  （break_long_words=False，词元逐字不动——CJK 长串不被截断）。
- inject_headers(text, every, n_pages)：按 every 行/页模拟页眉，页首插入
  f"{HEADER_MARK} Patrons and Painters · p.<i>"，至多 n_pages 页。
- shift_footnote_markers(text, offset)：段内脚注标记移至其后第 offset 个句号/换行之前（把标记
  挪到句或行的边界处；只挪标记，不增删别的字符，标记清单不变）。标记写法见 MARKER_RE。
"""
from __future__ import annotations

import re
import textwrap

HEADER_MARK = "〔page-header〕"

# 脚注引用标记。方括号式 [n]/[^n] 之外，冻结原书（OCR 文本）是把编号直接贴在句末标点、逗号、
# 引号或词尾：“Europe’.1”“Rome,1”“Amsterdam1;”，全书没有方括号式。三种形似而非的东西要排除：
# 行首的 OCR 页码（i78、I88）、千分位（30,000）、缩写加编号（MS. B.344）。
MARKER_RE = re.compile(
    r"\[\^?\d+\]"                                   # 方括号式 [n] / [^n]
    r"|(?<!\n[iIl])(?<=[A-Za-z])\d{1,2}(?!\d)"      # 词尾：Amsterdam1;
    r"|(?<!\s[A-Z].)(?<=[.;:!?])\d{1,3}(?!\d)"      # 句末标点后：terms.4、1679.1
    r"|(?<=[’‘\"”'])\d{1,3}(?!\d)"                  # 引号后：délices. . . .’2
    r"|(?<!\d,)(?<=,)\d{1,3}(?!\d)"                 # 逗号后：Rome,1
)

_PARAMS = {("reflow", "p1"): 100, ("reflow", "p2"): 72,
           ("headers", "p1"): (25, 1), ("headers", "p2"): (12, 2),
           ("footnotes", "p1"): 1, ("footnotes", "p2"): 2}


def variants() -> tuple[tuple[str, str], ...]:
    """有参数的全部 (变换, 版本)。实验矩阵声明的扰动变体须在此列。"""
    return tuple(_PARAMS)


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
    # “行首的 OCR 页码不算标记”这条排除规则跨行，必须按整篇文本判定哪些匹配有效：
    # 切成段以后，段首的 i78 看不见上一行的换行，会被误认成标记。
    valid = {(m.start(), m.end()) for m in MARKER_RE.finditer(text)}
    out_paras: list[str] = []
    pos = 0
    for para in text.split("\n\n"):
        out_paras.append(_shift_para(para, offset, valid, pos))
        pos += len(para) + 2
    return "\n\n".join(out_paras)


def _can_take_bare(para: str, target: int, inserts: dict[int, list[str]], tok: str) -> bool:
    """裸数字标记 tok 能否落到 target（原串下标，插在该字符之前）。

    带上落点前的上下文实匹配一次，tok 必须仍然作为一个完整标记被认出：否则它会与正文数字
    粘连（1679 加 1 变成 16791）、落进千分位或缩写加编号的形状，或与已落在同处的标记并成
    一个（1、2 变成 12）——那就不再是“只挪标记”。不满足时该标记原地不动。
    """
    if inserts.get(target):
        return False
    probe = para[max(0, target - 3):target] + tok     # 3 = 最长的回看长度
    start, end = len(probe) - len(tok), len(probe)
    return any(m.start() == start and m.end() == end for m in MARKER_RE.finditer(probe))


def _shift_para(para: str, offset: int, valid: set[tuple[int, int]] | None = None, base: int = 0) -> str:
    markers = [m for m in MARKER_RE.finditer(para)
               if valid is None or (base + m.start(), base + m.end()) in valid]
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
        if not m.group(0).startswith("[") and not _can_take_bare(para, target, inserts, m.group(0)):
            continue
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
    moved = "".join(out)
    # 事后核对：本段必须仍然“只挪了标记”——去掉标记后与原段逐字相同，标记清单也相同。
    # 任何一条不满足就整段保持原样，不冒险改动正文。
    if (MARKER_RE.sub("", moved) != MARKER_RE.sub("", para)
            or sorted(MARKER_RE.findall(moved)) != sorted(MARKER_RE.findall(para))):
        return para
    return moved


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
