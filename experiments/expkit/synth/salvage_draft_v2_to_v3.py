"""离线确定性抢救工具：将既有 Schema v2 抽取草稿（如已耗费 ¥35.62 完成的 37 段 draft_b）
无损升级为 Schema v3（字符偏移反锚 + v12 单向规范谓词翻转/分流 + 双层受控限定），
并精确识别极少数含改写提及而无法接地的段落清单供增量补跑。
"""
from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

from experiments.expkit.synth import grounding, preannotate as pa
from scripts._relation_schema import MIGRATION_FLIP_MAP
from scripts.migrate_tables_v12 import _route_located_at

_GROUP_RE = re.compile(r"^E\d+$")


def salvage_window_dir(
    windows_csv: Path,
    draft_dir: Path,
    out_dir: Path | None = None,
) -> dict:
    """将单个章窗口草稿目录原地或异地升级为 Schema v3，返回可审计统计报告。"""
    windows_csv = Path(windows_csv)
    draft_dir = Path(draft_dir)
    out_dir = Path(out_dir) if out_dir is not None else draft_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    with open(windows_csv, encoding="utf-8-sig", newline="") as fh:
        win_by_seg = {r["segment_id"]: r for r in csv.DictReader(fh)}
    with open(draft_dir / "mentions.csv", encoding="utf-8-sig", newline="") as fh:
        old_mentions = list(csv.DictReader(fh))
    with open(draft_dir / "statements.csv", encoding="utf-8-sig", newline="") as fh:
        old_statements = list(csv.DictReader(fh))

    # 记录每段内每个 entity_group 的主类型（供 located_at 按类型确定性分流）
    group_types: dict[tuple[str, str], str] = {}
    for m in old_mentions:
        key = (m["segment_id"], str(m.get("entity_group", "")))
        if key not in group_types and m.get("mention_type"):
            group_types[key] = m["mention_type"]

    new_mentions: list[dict] = []
    seen_per_seg: dict[tuple[str, str], int] = {}
    ungrounded_m_by_seg: Counter[str] = Counter()
    grounded_m = 0

    for m in old_mentions:
        seg_id = m["segment_id"]
        win = win_by_seg[seg_id]
        seg_text = win["text"]
        base_line = int(win.get("line_start") or 1)
        raw_text = str(m.get("mention_text", ""))
        occ_key = (seg_id, raw_text)
        seen_per_seg[occ_key] = seen_per_seg.get(occ_key, 0) + 1
        hit = grounding.resolve_substring_offset(seg_text, raw_text, occurrence=seen_per_seg[occ_key])
        if hit is not None:
            s_char, e_char, exact_slice = hit
            span = grounding.char_span_to_line_span(seg_text, s_char, e_char, base_line=base_line)
            m_text_out = exact_slice
            sc_str, ec_str = str(s_char), str(e_char)
            grounded_m += 1
        else:
            ungrounded_m_by_seg[seg_id] += 1
            m_text_out = raw_text
            sc_str = ec_str = ""
            span = str(m.get("span", ""))

        new_mentions.append({
            "segment_id": seg_id,
            "mention_text": m_text_out,
            "mention_type": str(m.get("mention_type", "")),
            "entity_group": str(m.get("entity_group", "")),
            "start_char": sc_str,
            "end_char": ec_str,
            "span": span,
        })

    new_statements: list[dict] = []
    ungrounded_s_by_seg: Counter[str] = Counter()
    grounded_s = 0
    flipped_preds = 0
    routed_located = 0

    for st in old_statements:
        seg_id = st["segment_id"]
        win = win_by_seg[seg_id]
        seg_text = win["text"]
        base_line = int(win.get("line_start") or 1)
        quote = str(st.get("text", ""))
        s = str(st.get("subj", ""))
        o = str(st.get("obj", ""))
        p = str(st.get("pred", ""))
        pf = str(st.get("pred_free", ""))

        is_rel = bool(_GROUP_RE.fullmatch(o))
        if is_rel and p in MIGRATION_FLIP_MAP:
            s, o = o, s
            p = MIGRATION_FLIP_MAP[p]
            flipped_preds += 1
        if is_rel and p == "located_at":
            st_type = group_types.get((seg_id, s), "")
            ot_type = group_types.get((seg_id, o), "")
            routed = _route_located_at(st_type, ot_type)
            if routed != "located_at":
                routed_located += 1
                p = routed

        st_kind = "relational" if is_rel else "attribute"
        try:
            q_raw = json.loads(st.get("qualifiers") or "{}")
        except json.JSONDecodeError:
            q_raw = {}
        q_dict, pol, mod, attr, t_val, r_val, sc_val = pa._extract_qualifiers(q_raw)

        hit = grounding.resolve_substring_offset(seg_text, quote, occurrence=1)
        if hit is not None:
            s_char, e_char, _ = hit
            span = grounding.char_span_to_line_span(seg_text, s_char, e_char, base_line=base_line)
            sc_str, ec_str = str(s_char), str(e_char)
            grounded_s += 1
        else:
            ungrounded_s_by_seg[seg_id] += 1
            sc_str = ec_str = ""
            span = str(st.get("span", ""))

        new_statements.append({
            "segment_id": seg_id,
            "statement_kind": st_kind,
            "text": quote,
            "subj": s,
            "obj": o,
            "pred": p,
            "pred_free": pf,
            "polarity": pol,
            "modality": mod,
            "attribution": attr,
            "time": t_val,
            "role": r_val,
            "scope": sc_val,
            "qualifiers": json.dumps(q_dict, ensure_ascii=False),
            "start_char": sc_str,
            "end_char": ec_str,
            "span": span,
        })

    for layer, rows in (("mentions", new_mentions), ("statements", new_statements)):
        with open(out_dir / f"{layer}.csv", "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=pa.EXTRACT_COLUMNS[layer])
            w.writeheader()
            w.writerows(rows)

    report = {
        "schema_version": "v3-salvaged",
        "segments_total": len(win_by_seg),
        "mentions_total": len(new_mentions),
        "mentions_grounded": grounded_m,
        "mentions_grounding_rate": round(grounded_m / len(new_mentions), 4) if new_mentions else 1.0,
        "statements_total": len(new_statements),
        "statements_grounded": grounded_s,
        "statements_grounding_rate": round(grounded_s / len(new_statements), 4) if new_statements else 1.0,
        "predicates_flipped_v12": flipped_preds,
        "located_at_routed_v12": routed_located,
        "segments_Fully_grounded": sum(
            1 for sid in win_by_seg
            if sid not in ungrounded_m_by_seg and sid not in ungrounded_s_by_seg
        ),
        "ungrounded_mentions_by_segment": dict(sorted(ungrounded_m_by_seg.items())),
        "ungrounded_statements_by_segment": dict(sorted(ungrounded_s_by_seg.items())),
    }
    (out_dir / "salvage_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description="将既有 Schema v2 窗口草稿离线升级并反锚为 Schema v3")
    ap.add_argument("--windows-dir", default="experiments/data/drafting/windows")
    ap.add_argument("--draft-role-dir", default="experiments/data/drafting/drafts/draft_b")
    ap.add_argument("--chapters", default="7,15")
    args = ap.parse_args()

    summary = {}
    for ch in [int(x) for x in args.chapters.split(",") if x.strip()]:
        w_csv = Path(args.windows_dir) / f"windows-ch{ch}.csv"
        d_dir = Path(args.draft_role_dir) / f"windows-ch{ch}"
        if w_csv.exists() and (d_dir / "mentions.csv").exists():
            summary[f"ch{ch}"] = salvage_window_dir(w_csv, d_dir)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
