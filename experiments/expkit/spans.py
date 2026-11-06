"""行号跨度解析器：仓库内 Markdown + 行号区间 → 原文文本。

口径：仅解析相对 base_dir 的 .md 文件中带显式行号标记的区间（1-based 闭区间）——
L 前缀（第二端 L 可省）或 lines 关键字；裸数字区间（印刷页码、年份）不算行号。
URL、纯文字描述、越界一律 None（定位率=可解析书内引证占比）。
"""
from __future__ import annotations

import re
from pathlib import Path

L_RANGE_RE = re.compile(r"L(\d+)\s*[–—-]\s*L?(\d+)")
LINES_RANGE_RE = re.compile(r"lines?\s+(\d+)\s*[–—-]\s*(\d+)")
SINGLE_RE = re.compile(r"(?:^|[^0-9])L(\d+)(?![0-9])")


def normalize_span(span: str) -> tuple[int, int] | None:
    """取字符串中首个行号区间（先 L 前缀后 lines 关键字，约定：主引证在前）；单行 L<n> 视为 (n,n)。

    裸数字区间（如 pp.147-148、2026–2027）无显式行号标记，一律 None；
    起点/终点非正或倒序（a<=0、b<=0、a>b）同样 None。
    行号标记仅认大写 L 与小写 lines 关键字；小写 l\\d+-\\d+ 出现在 statement id
    片段中，不算行号（勿加 IGNORECASE，会改分母并激活错标失败模式）。
    """
    s = str(span or "")
    m = L_RANGE_RE.search(s) or LINES_RANGE_RE.search(s)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        if a <= 0 or b <= 0 or a > b:
            return None
        return (a, b)
    m = SINGLE_RE.search(s)
    if m:
        n = int(m.group(1))
        return (n, n) if n > 0 else None
    return None


def resolve_span(source_path: Path, span: str) -> str | None:
    rng = normalize_span(span)
    if rng is None or not source_path.is_file() or source_path.suffix != ".md":
        return None
    lines = source_path.read_text(encoding="utf-8-sig").splitlines()
    a, b = rng
    if a <= 0 or b > len(lines):
        return None
    return "\n".join(lines[a - 1:b])


def make_resolver(base_dir: Path):
    """resolver(source_file, span) -> str|None：供 rule_layer evidence_localization 注入。

    source_file 为 URL、绝对路径、越出 base_dir 的相对路径或非 .md 时返回 None。
    """
    base = Path(base_dir).resolve()

    def resolver(source_file: str, span: str):
        s = str(source_file or "")
        if not s or s.startswith(("http://", "https://")) or ":" in s:
            return None
        p = (base / s).resolve()
        try:
            p.relative_to(base)
        except ValueError:
            return None
        return resolve_span(p, span)

    return resolver
