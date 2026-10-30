"""gold panels：每章取 n 个连续 reviewed 段（spec §3 gold panels）。

注意：「每章」指正式使用时应传 chapter；不限章调用可能跨章拼接。
"""
from __future__ import annotations

import csv
from pathlib import Path

COL_SEG = "segment_id"
COL_STATUS = "disposition"
STATUS_OK = "reviewed"


def load_coverage(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def select_panel(coverage_csv: Path, n_segments: int = 20,
                 chapter: str | None = None) -> list[dict]:
    """取（可限章）出现顺序最早、长度为 n 的连续 reviewed 段窗口。

    连续 = reviewed 子序列中文件顺序相邻；excluded 段被跳过，不保证原文档行号连续。
    """
    rows = [r for r in load_coverage(coverage_csv) if r[COL_STATUS] == STATUS_OK]
    if chapter is not None:
        prefix = f"chp-{chapter}:"
        rows = [r for r in rows if r[COL_SEG].startswith(prefix)]
    window: list[dict] = []
    for r in rows:
        window.append(r)
        if len(window) == n_segments:
            return window
    raise ValueError(
        f"reviewed 段不足 {n_segments} 个（可用 {len(rows)}；chapter={chapter}）")


def panel_is_contiguous(positions: list[int]) -> bool:
    """段位序列是否连续：逐对相邻差为 1（空序列与单元素视为连续）。"""
    return all(b - a == 1 for a, b in zip(positions, positions[1:]))
