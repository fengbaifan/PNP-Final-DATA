"""panels 穷尽层包（spec §3/§4.1）：每章 n 个连续 reviewed 段的原文 + 标注指南引用。
仅含原文与指南（packets.py 盲裁边界）；逐项标注行由 preannotate.extract_panels 产出。
段文本按 segments.jsonl 的 line_start/line_end 从 source_file 读（1-based 闭区间）。
"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

from experiments.expkit.freeze import inputs
from experiments.expkit.synth import panels
GUIDE = "01-domain/taxonomy-registry.md"   # G-ENT 类型边界指南（spec §4.1 裁决依据）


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


def build_panel_packets(tables_dir, coverage_csv, chapters, out_dir, n_segments=20) -> Path:
    tables_dir = Path(tables_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    segs = _load_segments(tables_dir)

    meta_panels: dict[str, dict] = {}
    texts_all: list[str] = []
    header = ["segment_id", "chapter", "source_file", "line_start", "line_end", "text"]
    for ch in chapters:
        window = panels.select_panel(Path(coverage_csv), n_segments=n_segments, chapter=ch)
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
        out_csv = out_dir / f"panels-ch{ch}.csv"
        with open(out_csv, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=header)
            w.writeheader()
            w.writerows(rows)
        meta_panels[str(ch)] = {"segments": len(rows)}

    digest = hashlib.sha256("\n".join(texts_all).encode("utf-8")).hexdigest()
    (out_dir / "_meta.json").write_text(json.dumps(
        {"panels": meta_panels, "texts_sha256": digest, "guide": GUIDE},
        ensure_ascii=False, indent=1), encoding="utf-8")
    return out_dir
