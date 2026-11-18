"""审计抽样表生成（E2 五层金标，spec §4.1、§6.1）：分层抽样 → 原行 +
空白裁决列 → gold/audit/G-*.csv。

每张表 = 从 04-knowledge/tables 某张知识表按层规格（configs/layers.json）
分层抽出的一批 KB 事实行，行尾追加空的裁决列（如 type_ok、verdict），
交给预标注模型与人工逐行填。盲裁边界：审计层裁决对象即 KB 事实本身
（含系统产出列是审计任务）；原文窗口穷尽标注由 synth/text_windows.py
另行生成，只含原文与标注指南。
"""
from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path

from experiments.expkit.freeze import inputs
from experiments.expkit.audit.sampling import stratified_sample

_ALLOWED_SPEC_KEYS = {"file", "id", "format", "filter", "strata", "n",
                      "fixed_quotas", "report_columns", "adjudication_fields",
                      "derive_chapter_from"}


def _validate_spec(name: str, spec: dict) -> None:
    if spec.get("format") not in {"csv", "jsonl"}:
        raise ValueError(f"层 {name} format 须为 csv/jsonl，得 {spec.get('format')!r}")
    unknown = sorted(set(spec) - _ALLOWED_SPEC_KEYS)
    if unknown:
        raise ValueError(f"层 {name} 含未知配置键：{unknown}")


def _load(spec: dict, tables_dir: Path) -> list[dict]:
    p = tables_dir / spec["file"]
    rows = (inputs.read_jsonl(p) if spec.get("format") == "jsonl"
            else inputs.read_csv_rows(p))
    if spec.get("derive_chapter_from"):
        col = spec["derive_chapter_from"]
        for r in rows:
            m = re.match(r"^chp-(\d+)", str(r.get(col, "")))
            r["chapter"] = str(int(m.group(1))) if m else "?"
    return rows


def _field_order(rows_by_id: dict, picked: list[str]) -> list[str]:
    """被抽中行键的保序并集：先首行键序，后按出现顺序补新键。"""
    fields: list[str] = []
    for i in picked:
        for k in rows_by_id[i]:
            if k not in fields:
                fields.append(k)
    return fields


def _strata_key(row: dict, strata: list[str]) -> str:
    return "|".join(str(row.get(c, "?")) for c in strata)


def build_sheets(tables_dir: Path, layers: dict, seed: int, out_dir: Path) -> Path:
    """按 layers.json 层规格生成 G-<层>.csv + _meta.json（抽样元数据）。"""
    out_dir.mkdir(parents=True, exist_ok=True)
    meta: dict = {"seed": seed, "layers": {}}
    for name, spec in layers.items():
        _validate_spec(name, spec)
        rows = _load(spec, tables_dir)
        for col, allowed in (spec.get("filter") or {}).items():
            rows = [r for r in rows if str(r.get(col)) in allowed]
        picked = stratified_sample(rows, strata=spec["strata"], total=spec["n"],
                                   seed=seed, id_key=spec["id"],
                                   fixed_quotas=spec.get("fixed_quotas"))
        by_id = {r[spec["id"]]: r for r in rows}
        source_fields = _field_order(by_id, picked)
        clash = sorted(set(source_fields) & set(spec["adjudication_fields"]))
        if clash:
            raise ValueError(f"层 {name} 裁决列与源列冲突：{clash}")
        fields = source_fields + spec["adjudication_fields"]
        out_file = out_dir / f"{name}.csv"
        with open(out_file, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, restval="",
                               extrasaction="ignore")
            w.writeheader()
            for i in picked:
                row = dict(by_id[i])
                row.update({c: "" for c in spec["adjudication_fields"]})
                w.writerow(row)
        strata_population = dict(Counter(_strata_key(r, spec["strata"]) for r in rows))
        strata_sampled = dict(Counter(_strata_key(by_id[i], spec["strata"])
                                      for i in picked))
        report = {c: dict(Counter(str(by_id[i].get(c, "")) for i in picked))
                  for c in spec.get("report_columns", [])}
        meta["layers"][name] = {
            "file": spec["file"],
            "sha256": inputs.sha256_file(tables_dir / spec["file"]),
            "requested": spec["n"], "sampled": len(picked),
            "population": len(rows),
            "strata_population": strata_population,
            "strata_sampled": strata_sampled, "report": report}
    (out_dir / "_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_dir
