#!/usr/bin/env python3
"""v12 主库表确定性迁移工具（幂等，支持 --dry-run / --apply）。

功能：
1. relations.csv：
   - 按 MIGRATION_FLIP_MAP 将逆向谓词翻转为主客体对调的单向规范谓词；
   - 将过载的 located_at 按主客体 KU 类型确定性分流至 active_at / located_in / housed_at，
     保留未消歧的 work->place 为空间超类 located_at（零盲猜）；
   - 补齐认识论限定三列 polarity（默认 affirmed）、modality（默认 stated）、attribution（默认 ""）；
   - 若翻转后产生相同自然键 (subj, pred, obj, polarity, time, role, scope, attribution) 的重复行，
     保留 formal 优先且信息更完整的一行，并在报告中完整披露被合并的冗余 relation_id。
2. book-statements.jsonl：
   - 确定性补齐顶层枚举字段 statement_kind ∈ {relational, attribute, generalization}。
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

try:
    from scripts._relation_schema import MIGRATION_FLIP_MAP
except ModuleNotFoundError:
    from _relation_schema import MIGRATION_FLIP_MAP

BASE = Path(__file__).resolve().parents[1]
TABLES = BASE / "04-knowledge" / "tables"

RELATION_FIELDNAMES_V12 = [
    "relation_id",
    "subject_ku_id",
    "object_ku_id",
    "predicate",
    "polarity",
    "modality",
    "attribution",
    "time",
    "role",
    "scope",
    "origin",
    "status",
    "source_id",
    "source_span",
    "source_file",
    "note",
]

VALID_POLARITIES = {"affirmed", "negated"}
VALID_MODALITIES = {"stated", "uncertain", "attributed_claim", "hypothetical"}
VALID_STATEMENT_KINDS = {"relational", "attribute", "generalization"}

_STATUS_RANK = {"formal": 3, "pending": 2, "rejected": 1}


def _route_located_at(subj_type: str, obj_type: str) -> str:
    """按端点 KU 类型确定性分流 located_at，work->place 保留空间超类 located_at 不盲猜。"""
    if subj_type == "person" and obj_type in {"place", "institution"}:
        return "active_at"
    if subj_type in {"place", "institution"} and obj_type in {"place", "institution"}:
        return "located_in"
    if subj_type == "archive" and obj_type in {"institution", "place", "person", "family"}:
        return "housed_at"
    if subj_type == "work" and obj_type in {"institution", "person", "family"}:
        return "housed_at"
    return "located_at"


def _natural_key(row: dict) -> tuple[str, ...]:
    return tuple(
        str(row.get(k, "") or "").strip()
        for k in (
            "subject_ku_id",
            "predicate",
            "object_ku_id",
            "polarity",
            "time",
            "role",
            "scope",
            "attribution",
        )
    )


def _row_richness(row: dict) -> tuple[int, int, int]:
    status_score = _STATUS_RANK.get(row.get("status", ""), 0)
    non_empty = sum(1 for v in row.values() if str(v or "").strip())
    note_len = len(str(row.get("note", "") or ""))
    return (status_score, non_empty, note_len)


def migrate_relation_rows(
    rows: list[dict], ku_types: dict[str, str]
) -> tuple[list[dict], dict]:
    """纯函数：输入 relations 行与 {ku_id: type}，返回 (v12_rows, stats)。"""
    flipped_counts: Counter[str] = Counter()
    located_routed: Counter[str] = Counter()
    transformed: list[dict] = []

    for orig in rows:
        r = dict(orig)
        pred = str(r.get("predicate", "") or "").strip()
        subj = str(r.get("subject_ku_id", "") or "").strip()
        obj = str(r.get("object_ku_id", "") or "").strip()

        if pred in MIGRATION_FLIP_MAP:
            canon = MIGRATION_FLIP_MAP[pred]
            flipped_counts[f"{pred}->{canon}"] += 1
            subj, obj = obj, subj
            pred = canon

        if pred == "located_at":
            st = ku_types.get(subj, "")
            ot = ku_types.get(obj, "")
            new_pred = _route_located_at(st, ot)
            located_routed[f"{st}->{ot}:{new_pred}"] += 1
            pred = new_pred

        polarity = str(r.get("polarity", "") or "").strip() or "affirmed"
        modality = str(r.get("modality", "") or "").strip() or "stated"
        attribution = str(r.get("attribution", "") or "").strip()
        if polarity not in VALID_POLARITIES:
            raise ValueError(f"{r.get('relation_id')}: 非法 polarity={polarity!r}")
        if modality not in VALID_MODALITIES:
            raise ValueError(f"{r.get('relation_id')}: 非法 modality={modality!r}")

        out_row = {
            "relation_id": str(r.get("relation_id", "") or "").strip(),
            "subject_ku_id": subj,
            "object_ku_id": obj,
            "predicate": pred,
            "polarity": polarity,
            "modality": modality,
            "attribution": attribution,
            "time": str(r.get("time", "") or ""),
            "role": str(r.get("role", "") or ""),
            "scope": str(r.get("scope", "") or ""),
            "origin": str(r.get("origin", "") or ""),
            "status": str(r.get("status", "") or ""),
            "source_id": str(r.get("source_id", "") or ""),
            "source_span": str(r.get("source_span", "") or ""),
            "source_file": str(r.get("source_file", "") or ""),
            "note": str(r.get("note", "") or ""),
        }
        transformed.append(out_row)

    # 自然键去重（翻转逆谓词后可能与原本已存在的正向边完全同键）
    by_key: dict[tuple[str, ...], int] = {}
    deduped: list[dict] = []
    dedup_merged: list[dict] = []
    for row in transformed:
        nk = _natural_key(row)
        if nk not in by_key:
            by_key[nk] = len(deduped)
            deduped.append(row)
        else:
            existing_idx = by_key[nk]
            existing = deduped[existing_idx]
            if _row_richness(row) > _row_richness(existing):
                dedup_merged.append(
                    {"dropped_id": existing["relation_id"], "kept_id": row["relation_id"], "key": list(nk[:3])}
                )
                deduped[existing_idx] = row
            else:
                dedup_merged.append(
                    {"dropped_id": row["relation_id"], "kept_id": existing["relation_id"], "key": list(nk[:3])}
                )

    stats = {
        "input_rows": len(rows),
        "output_rows": len(deduped),
        "flipped_total": sum(flipped_counts.values()),
        "flipped_by_pair": dict(sorted(flipped_counts.items())),
        "located_routed": dict(sorted(located_routed.items())),
        "dedup_merged_count": len(dedup_merged),
        "dedup_merged": dedup_merged,
    }
    return deduped, stats


def infer_statement_kind(record: dict) -> str:
    """确定性推断 S2 book-statements 的 statement_kind。"""
    existing = str(record.get("statement_kind", "") or "").strip()
    if existing in VALID_STATEMENT_KINDS:
        return existing

    qual = record.get("qualifiers") if isinstance(record.get("qualifiers"), dict) else {}
    text_layer = str(qual.get("text_layer", "") or "").strip().casefold()
    subj = record.get("subject_candidate_id")
    obj = record.get("object_candidate_id")
    has_subj = bool(subj and str(subj).strip())
    has_obj = bool(obj and str(obj).strip())

    if "generalization" in text_layer or "historiographical_summary" in text_layer:
        if not (has_subj and has_obj):
            return "generalization"
    if has_subj and has_obj:
        return "relational"
    if qual.get("relation_candidate") is True and (has_subj or has_obj):
        # 单侧具名但明确因另一侧未登记入 backlog 的关系候选；若明确说明无特定个体则归 generalization
        reason = str(qual.get("open_endpoint_reason", "") or "").casefold()
        if any(kw in reason for kw in ("typical", "unnamed", "not individually identified", "general account")):
            return "generalization"
        return "relational"
    if has_subj and not has_obj:
        return "attribute"
    return "generalization"


def migrate_statement_records(records: list[dict]) -> tuple[list[dict], dict]:
    counts: Counter[str] = Counter()
    out: list[dict] = []
    for rec in records:
        kind = infer_statement_kind(rec)
        counts[kind] += 1
        # 保持字段稳定顺序，statement_kind 紧随 segment_id
        updated: dict = {}
        inserted = False
        for k, v in rec.items():
            if k == "statement_kind":
                continue
            updated[k] = v
            if k == "segment_id":
                updated["statement_kind"] = kind
                inserted = True
        if not inserted:
            updated["statement_kind"] = kind
        out.append(updated)
    return out, {"total": len(out), "by_kind": dict(sorted(counts.items()))}


def run_migration(tables_dir: Path = TABLES, apply: bool = False) -> dict:
    with (tables_dir / "ku-manifest.csv").open(encoding="utf-8-sig", newline="") as fh:
        ku_types = {r["ku_id"]: r["type"] for r in csv.DictReader(fh)}
    with (tables_dir / "relations.csv").open(encoding="utf-8-sig", newline="") as fh:
        rel_rows = list(csv.DictReader(fh))

    stm_path = tables_dir / "book-statements.jsonl"
    stm_records = [
        json.loads(line)
        for line in stm_path.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]

    new_rels, rel_stats = migrate_relation_rows(rel_rows, ku_types)
    new_stms, stm_stats = migrate_statement_records(stm_records)

    if apply:
        with (tables_dir / "relations.csv").open("w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=RELATION_FIELDNAMES_V12)
            w.writeheader()
            w.writerows(new_rels)
        stm_text = "\n".join(json.dumps(r, ensure_ascii=False) for r in new_stms) + "\n"
        stm_path.write_text(stm_text, encoding="utf-8")

    return {"applied": apply, "relations": rel_stats, "statements": stm_stats}


def main() -> None:
    ap = argparse.ArgumentParser(description="v12 主库 relations.csv 与 book-statements.jsonl 确定性迁移")
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="只统计与校验，不写文件")
    mode.add_argument("--apply", action="store_true", help="原地写回迁移后的表")
    args = ap.parse_args()
    report = run_migration(TABLES, apply=args.apply)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
