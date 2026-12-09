"""原文窗口（spec §3，穷尽标注评测地盘）：切窗口、读页块、页块编号与原书行号换算。

严格仅读取 `02-sources/02-Markdown/{07_CHP-7,15_CHP-15}.md` 标准整章原书文本，
**零依赖 `04-knowledge/` 任何知识表或覆盖台账**：
1. 按原书物理页分隔符 `--- [Page N] ---` 顺序切分自然页块，自动滤除半标题隔页与纯图版插页（Plate）；
2. 每章按阅读顺序连续取前 `n` 个正文页块（或 `"all"` 取整章全部正文页块），保证 `text` 与源文件
   `[line_start, line_end]`（1-based 闭区间）逐字节严格一致；
3. 写出 `windows-ch<章>.csv` 与 `_meta.json`（含 `texts_sha256` 内容哈希冻结）。

页块编号（如 `c7-10`）、窗口表读取（`read_pages` / `load_pages`）与页块内偏移换算原书行号（`line_numbers`）
也集中在这里，供金标构建、问答派生、评分与门禁共用。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections.abc import Sequence
from pathlib import Path

from experiments.expkit import inputs

GUIDE = "01-domain/taxonomy-registry.md"   # mentions 层类型边界指南（spec §4.1 裁决依据）
DEFAULT_SOURCES_DIR = "02-sources/02-Markdown"
# 原文窗口表的固定位置：从两章原文切出的连续正文页块，是冻结的评测范围，金标推导与各版本的评分共用。
# 它不是草稿，所以不放在 drafting/ 下；各命令的 --windows 缺省值都从这里取。
DEFAULT_WINDOWS_DIR = "experiments/data/windows"

_PAGE_DIVIDER_RE = re.compile(r"^---\s*\[Page\s+(\d+)\]\s*---\s*$", re.IGNORECASE)
_PLATE_HEADER_RE = re.compile(r"^(?:plate\s+\d+|part\s+[ivxlcdm]+\b)", re.IGNORECASE)
_WINDOWS_FILE_RE = re.compile(r"^windows-ch(\d+)\.csv$")


# ---------- 页块读取与编号 ----------

def page_index(page: str) -> str:
    """页块编号里章内的序号两位数字（c7-10 → 10）。"""
    return page.split("-", 1)[1]


def page_order(page: str) -> tuple[int, int]:
    """页块的先后：章、页序（c7-10 → (7, 10)）。"""
    chapter, _, index = page[1:].partition("-")
    return (int(chapter), int(index))


def chapter_of(page: str) -> int:
    """页块所在的章。"""
    return page_order(page)[0]


def read_pages(windows_csv: Path, chapter: int) -> list[dict]:
    """窗口表的行，每行加 `page`（页块编号，序号就是行序）；chapter、line_start、line_end 转成整数。"""
    with open(windows_csv, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    return [
        {
            "page": f"c{chapter}-{index:02d}",
            "segment_id": row["segment_id"],
            "chapter": chapter,
            "source_file": row["source_file"],
            "line_start": int(row["line_start"]),
            "line_end": int(row["line_end"]),
            "text": row["text"],
        }
        for index, row in enumerate(rows, start=1)
    ]


def load_pages(windows_dir: Path | str, chapters: Sequence[int] | None = None) -> dict[str, dict]:
    """窗口表里的全部页块，键是页块编号、按先后排；`chapters` 给了就只读这几章。"""
    windows_dir = Path(windows_dir)
    found = sorted(
        (int(_WINDOWS_FILE_RE.match(p.name).group(1)), p)
        for p in windows_dir.glob("windows-ch*.csv")
        if _WINDOWS_FILE_RE.match(p.name)
    )
    wanted = [p for chapter, p in found if chapters is None or chapter in set(chapters)]
    if not wanted:
        raise FileNotFoundError(f"{windows_dir} 里没有窗口表（windows-ch<章>.csv）")
    return {
        page["page"]: page
        for path in wanted
        for page in read_pages(path, int(_WINDOWS_FILE_RE.match(path.name).group(1)))
    }


def line_numbers(page: dict, start: int, end: int) -> tuple[int, int]:
    """页块内 `[start, end)` 这段文字在原书里的起止行号：页块首行的行号加上到该位置为止的换行数。"""
    text = page["text"]
    first = page["line_start"] + text[:start].count("\n")
    last = page["line_start"] + text[:max(start, end - 1)].count("\n")
    return (first, last)


# ---------- 窗口生成 ----------

def window_is_contiguous(positions: list[int]) -> bool:
    """段位序列是否连续：逐对相邻差为 1（空序列与单元素视为连续）。"""
    return all(b - a == 1 for a, b in zip(positions, positions[1:]))


def _trim_blank_bounds(lines: list[str], start_idx: int, end_idx_excl: int) -> tuple[int, int] | None:
    """在 0-based `[start_idx, end_idx_excl)` 内剥去首尾空行，返回 1-based 闭区间 `(line_start, line_end)`。"""
    s = start_idx
    e = end_idx_excl - 1
    while s <= e and not lines[s].strip():
        s += 1
    while e >= s and not lines[e].strip():
        e -= 1
    if s > e:
        return None
    return (s + 1, e + 1)


def _is_non_prose_insert(non_empty_lines: list[str], min_prose_chars: int) -> bool:
    """客观识别半标题隔页（Part II DISPERSAL）与纯图版插页（Plate 25..32），不依赖任何外部台账。"""
    char_count = sum(len(ln) for ln in non_empty_lines)
    if char_count < min_prose_chars:
        return True
    first = non_empty_lines[0] if non_empty_lines else ""
    if char_count < 600 and _PLATE_HEADER_RE.match(first):
        return True
    return False


def _resolve_chapter_markdown(sources_dir: Path, chapter: str | int) -> Path:
    ch_int = int(str(chapter).strip())
    cands = [
        sources_dir / f"{ch_int:02d}_CHP-{ch_int}.md",
        sources_dir / f"ch{ch_int}.md",
        sources_dir / f"CHP-{ch_int}.md",
    ]
    for p in cands:
        if p.is_file():
            return p
    raise FileNotFoundError(
        f"在 {sources_dir} 下找不到第 {ch_int} 章原书 Markdown（已查找 {[c.name for c in cands]}）"
    )


def parse_chapter_prose_blocks(
    md_path: Path | str,
    chapter: str | int,
    *,
    repo_root: Path | str | None = None,
    min_prose_chars: int = 300,
) -> list[dict]:
    """将单章原书 Markdown 按自然页顺序切分为连续正文块列表。"""
    mp = Path(md_path)
    rroot = Path(repo_root) if repo_root is not None else inputs.REPO_ROOT
    try:
        rel_src = mp.resolve().relative_to(rroot.resolve()).as_posix()
    except ValueError:
        rel_src = mp.as_posix()

    raw_lines = mp.read_text(encoding="utf-8-sig").splitlines()
    marker_indices = [i for i, ln in enumerate(raw_lines) if _PAGE_DIVIDER_RE.match(ln.strip())]

    blocks: list[dict] = []
    ch_str = str(int(str(chapter).strip()))

    if marker_indices:
        for idx, m_idx in enumerate(marker_indices):
            end_excl = marker_indices[idx + 1] if (idx + 1 < len(marker_indices)) else len(raw_lines)
            bounds = _trim_blank_bounds(raw_lines, m_idx + 1, end_excl)
            if bounds is None:
                continue
            l_start, l_end = bounds
            slice_lines = raw_lines[l_start - 1 : l_end]
            non_empty = [ln.strip() for ln in slice_lines if ln.strip()]
            if _is_non_prose_insert(non_empty, min_prose_chars=min_prose_chars):
                continue
            text = "\n".join(slice_lines)
            blocks.append({
                "segment_id": f"chp-{ch_str}:{mp.stem}:l{l_start}-{l_end}",
                "chapter": ch_str,
                "source_file": rel_src,
                "line_start": l_start,
                "line_end": l_end,
                "text": text,
            })
        return blocks

    # 无 --- [Page N] --- 标记的测试夹具回退：按空行分隔的自然段切分（若无空行则逐行成段供小夹具单测）
    para_ranges: list[tuple[int, int]] = []
    cur_start: int | None = None
    for i, ln in enumerate(raw_lines):
        if ln.strip():
            if cur_start is None:
                cur_start = i
        elif cur_start is not None:
            para_ranges.append((cur_start + 1, i))
            cur_start = None
    if cur_start is not None:
        para_ranges.append((cur_start + 1, len(raw_lines)))

    if len(para_ranges) == 1 and para_ranges[0][1] > para_ranges[0][0]:
        # 单连续块小测试文件：允许按非空行切分
        para_ranges = [(i + 1, i + 1) for i, ln in enumerate(raw_lines) if ln.strip()]

    for l_start, l_end in para_ranges:
        text = "\n".join(raw_lines[l_start - 1 : l_end])
        blocks.append({
            "segment_id": f"chp-{ch_str}:{mp.stem}:l{l_start}-{l_end}",
            "chapter": ch_str,
            "source_file": rel_src,
            "line_start": l_start,
            "line_end": l_end,
            "text": text,
        })
    return blocks


def _normalize_n_spec(n_segments, n_chapters: int) -> list[int | None]:
    """将单值、列表或逗号字符串解析为每章目标段数（`None` 表示取该章全部正文块）。"""
    if isinstance(n_segments, str) and "," in n_segments:
        raw_items = [x.strip() for x in n_segments.split(",") if x.strip()]
    elif isinstance(n_segments, (list, tuple)):
        raw_items = list(n_segments)
    else:
        raw_items = [n_segments] * n_chapters

    if len(raw_items) != n_chapters:
        raise ValueError(
            f"n_segments 数（{len(raw_items)}）须与章数（{n_chapters}）一致或为单个值"
        )

    parsed: list[int | None] = []
    for item in raw_items:
        s = str(item).strip().lower()
        if s in ("all", "0", "*"):
            parsed.append(None)
        else:
            val = int(s)
            if val < 1:
                raise ValueError(f"n_segments 须为正整数或 'all'，收到 {item!r}")
            parsed.append(val)
    return parsed


def build_text_windows(
    sources_dir: Path | str = DEFAULT_SOURCES_DIR,
    chapters: list[str | int] | tuple[str | int, ...] = ("7", "15"),
    out_dir: Path | str = DEFAULT_WINDOWS_DIR,
    n_segments: int | str | list[int | str] = "20,all",
    *,
    min_prose_chars: int = 300,
    repo_root: Path | str | None = None,
) -> Path:
    """从 `02-sources/02-Markdown` 直接按自然阅读顺序构建各章窗口 `windows-ch<章>.csv` 与 `_meta.json`。"""
    sdir = Path(sources_dir)
    odir = Path(out_dir)
    odir.mkdir(parents=True, exist_ok=True)
    ch_list = [str(int(str(c).strip())) for c in chapters]
    n_specs = _normalize_n_spec(n_segments, len(ch_list))

    meta_windows: dict[str, dict] = {}
    texts_all: list[str] = []
    header = ["segment_id", "chapter", "source_file", "line_start", "line_end", "text"]

    for ch, target_n in zip(ch_list, n_specs):
        md_path = _resolve_chapter_markdown(sdir, ch)
        all_blocks = parse_chapter_prose_blocks(
            md_path, ch, repo_root=repo_root, min_prose_chars=min_prose_chars
        )
        if target_n is None:
            chosen = all_blocks
        else:
            if len(all_blocks) < target_n:
                raise ValueError(
                    f"第 {ch} 章正文页块不足 {target_n} 个（可用 {len(all_blocks)}；file={md_path.name}）"
                )
            chosen = all_blocks[:target_n]

        out_csv = odir / f"windows-ch{ch}.csv"
        with open(out_csv, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=header)
            w.writeheader()
            w.writerows(chosen)

        for r in chosen:
            texts_all.append(r["text"])
        meta_windows[str(ch)] = {
            "segments": len(chosen),
            "total_prose_blocks_in_chapter": len(all_blocks),
            "source_file": chosen[0]["source_file"] if chosen else md_path.as_posix(),
            "line_range": (
                f"L{chosen[0]['line_start']}-L{chosen[-1]['line_end']}" if chosen else ""
            ),
        }

    digest = hashlib.sha256("\n".join(texts_all).encode("utf-8")).hexdigest()
    (odir / "_meta.json").write_text(
        json.dumps(
            {
                "source_mode": "canonical_markdown_pages_only",
                "windows": meta_windows,
                "texts_sha256": digest,
                "guide": GUIDE,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return odir


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="python -m experiments.expkit.text_windows",
        description="直接从 02-sources/02-Markdown 切出各章连续正文窗口 CSV（离线，零依赖 04-knowledge）",
    )
    ap.add_argument("--markdown-dir", "--sources", dest="markdown_dir", default=DEFAULT_SOURCES_DIR,
                    help="原书 Markdown 目录（默认 02-sources/02-Markdown）")
    ap.add_argument("--chapters", default="7,15", help="章号逗号分隔，如 7,15")
    ap.add_argument("--out", default=DEFAULT_WINDOWS_DIR, help=f"输出目录（默认 {DEFAULT_WINDOWS_DIR}）")
    ap.add_argument("--n-segments", default="20,all",
                    help="每章连续正文页块数：单值或与 --chapters 等长的逗号列表，支持 'all' 取整章（默认 20,all）")
    ap.add_argument("--min-prose-chars", type=int, default=300,
                    help="过滤半标题隔页与短图版插页的最小非空白字符数（默认 300）")
    args = ap.parse_args(argv)
    chapters = [x.strip() for x in args.chapters.split(",") if x.strip()]
    try:
        out = build_text_windows(
            sources_dir=args.markdown_dir,
            chapters=chapters,
            out_dir=args.out,
            n_segments=args.n_segments,
            min_prose_chars=args.min_prose_chars,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    meta = json.loads((Path(out) / "_meta.json").read_text(encoding="utf-8"))
    for ch, m in meta["windows"].items():
        print(
            f"OK windows-ch{ch}.csv：{m['segments']}/{m['total_prose_blocks_in_chapter']} 个连续正文页块 "
            f"({m['source_file']} {m['line_range']})"
        )
    print(f"自查：{out}/_meta.json（texts_sha256={meta['texts_sha256'][:16]}… 零依赖 04-knowledge）")


if __name__ == "__main__":
    main()
