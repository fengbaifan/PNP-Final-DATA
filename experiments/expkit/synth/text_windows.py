"""原文窗口（spec §3，穷尽标注的地盘）：每章取 n 个连续
已复核段的**原文** + 标注指南引用，写成 windows-ch<章>.csv。

只放原文与指南、不放任何系统产出（盲裁边界：审计抽样表 sheets.py 裁的
是 KB 事实行本身，这里只给原文）；逐条标注由 preannotate.extract_windows
产出。段文本按 segments.jsonl 的 line_start/line_end 从 source_file 读
（1-based 闭区间）。

为什么需要原文窗口：抽查只能发现"系统写出的东西对不对"，发现不了
"系统漏了什么"；只有在一小块把该有的东西全部列出的地盘上，才能对照
出系统漏了几条（召回率）。
"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from experiments.expkit.freeze import inputs

GUIDE = "01-domain/taxonomy-registry.md"   # mentions 层类型边界指南（spec §4.1 裁决依据）


def _load_segments(tables_dir: Path) -> dict[str, dict]:
    segs: dict[str, dict] = {}
    path = Path(tables_dir) / "segments.jsonl"
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                row = json.loads(line)
                segs[row["segment_id"]] = row
    return segs


def _resolve_source(source_file: str) -> Path:
    p = Path(source_file)
    return p if p.is_absolute() else inputs.REPO_ROOT / p


def _segment_text(seg: dict) -> str:
    src = _resolve_source(seg["source_file"])
    lines = src.read_text(encoding="utf-8").splitlines()
    return "\n".join(lines[seg["line_start"] - 1: seg["line_end"]])


def select_window(coverage_csv: Path, n_segments: int = 20,
                  chapter: str | None = None) -> list[dict]:
    """取（可限章）出现顺序最早、长度为 n 的连续已复核段窗口。

    连续 = reviewed 子序列中文件顺序相邻；excluded 段被跳过，
    不保证原文档行号连续。正式使用时应传 chapter，不限章可能跨章拼接。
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
        f"已复核段不足 {n_segments} 个（可用 {len(rows)}；chapter={chapter}）")


def load_coverage(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


COL_SEG = "segment_id"
COL_STATUS = "disposition"
STATUS_OK = "reviewed"


def window_is_contiguous(positions: list[int]) -> bool:
    """段位序列是否连续：逐对相邻差为 1（空序列与单元素视为连续）。"""
    return all(b - a == 1 for a, b in zip(positions, positions[1:]))


def build_text_windows(tables_dir, coverage_csv, chapters, out_dir,
                       n_segments=20) -> Path:
    """每章一个 windows-ch<章>.csv（segment_id/章/源文件/行号/原文）。

    n_segments 为 int 时各章同值；也可传与 chapters 等长的 list 逐章指定
    （如某章整章已复核段不足缺省值时，显式取该章全部段，仍不允许静默缩样）。
    全部窗口文本拼接后取 sha256 写 _meta.json（冻结窗口内容，重跑可比对）。
    段不在 segments.jsonl 时 raise，不静默跳段。
    """
    tables_dir = Path(tables_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    segs = _load_segments(tables_dir)
    if not isinstance(n_segments, (list, tuple)):
        n_segments = [n_segments] * len(chapters)
    if len(n_segments) != len(chapters):
        raise ValueError(f"n_segments 数（{len(n_segments)}）须与章数"
                         f"（{len(chapters)}）一致或为单个整数")

    meta_windows: dict[str, dict] = {}
    texts_all: list[str] = []
    header = ["segment_id", "chapter", "source_file", "line_start", "line_end", "text"]
    for ch, n_seg in zip(chapters, n_segments):
        window = select_window(Path(coverage_csv), n_segments=n_seg, chapter=ch)
        rows = []
        for cov in window:
            seg_id = cov["segment_id"]
            if seg_id not in segs:
                raise ValueError(f"段 {seg_id} 不在 segments.jsonl（不静默跳段）")
            seg = segs[seg_id]
            text = _segment_text(seg)
            rows.append({"segment_id": seg_id, "chapter": ch,
                         "source_file": seg["source_file"],
                         "line_start": seg["line_start"], "line_end": seg["line_end"],
                         "text": text})
            texts_all.append(text)
        out_csv = out_dir / f"windows-ch{ch}.csv"
        with open(out_csv, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=header)
            w.writeheader()
            w.writerows(rows)
        meta_windows[str(ch)] = {"segments": len(rows)}

    digest = hashlib.sha256("\n".join(texts_all).encode("utf-8")).hexdigest()
    (out_dir / "_meta.json").write_text(json.dumps(
        {"windows": meta_windows, "texts_sha256": digest, "guide": GUIDE},
        ensure_ascii=False, indent=1), encoding="utf-8")
    return out_dir
