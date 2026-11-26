"""关系与跨段实体金标派生器（Schema v3，2026-11-24）：
1. derive_relations：保持向后兼容（从单章或合并窗口目录的 mentions.csv + statements.csv
   按段内组引用或全局 gold_id 派生关系边并输出损耗计数 derive-meta.json）；
2. derive_gold_v3：消费审定后的窗口 mentions.csv（带跨段 gold_id 或结合 cluster-draft.csv）
   与 statements.csv，一次性构建 `gold/adjudicated/` 所需的四张标准答案表：
   - entities.csv（跨段/跨章共指簇，带 canonical_name、type、aliases_in_window、segment_ids）
   - mentions.csv（逐字字符偏移接地提及，绑定 gold_id）
   - statements.csv（绑定 subj_gold_id / obj_gold_id 的原子历史主张，驱动 Track B）
   - relations.csv（按全局 gold_id 簇去重聚合的正式关系答案键，携带双层受控限定与 symmetric 标记）
"""
from __future__ import annotations

import csv
import json
import re
from collections import defaultdict
from pathlib import Path

from experiments.expkit.match.predicates import symmetric_predicates

CONFIGS = Path(__file__).resolve().parents[2] / "configs"

RELATION_COLUMNS = [
    "segment_id", "subj_group", "subj_text", "pred",
    "pred_free", "obj_group", "obj_text", "qualifiers", "span",
]

GOLD_ENTITY_COLUMNS = [
    "gold_id", "canonical_name", "type", "aliases_in_window", "segment_ids",
]

GOLD_RELATION_COLUMNS = [
    "id", "subj", "obj", "pred", "dir", "symmetric",
    "polarity", "modality", "attribution", "time", "role", "scope",
    "qualifiers", "segment_ids",
]

_GROUP_OR_GOLD_RE = re.compile(r"^(?:(?:B_)?E\d+|G\d+|[A-Za-z0-9_-]+:G\d+)$")


def derive_relations(in_dir, out_csv) -> dict:
    """从窗口抽取目录派生段级关系视图 CSV；返回披露计数 dict。"""
    in_dir, out_csv = Path(in_dir), Path(out_csv)
    with open(in_dir / "mentions.csv", encoding="utf-8-sig", newline="") as fh:
        mentions = list(csv.DictReader(fh))
    with open(in_dir / "statements.csv", encoding="utf-8-sig", newline="") as fh:
        statements = list(csv.DictReader(fh))

    # 支持多段目录：优先按 (segment_id, entity_group) 精确取首提及，同时兜底单段键
    first_text_seg: dict[tuple[str, str], str] = {}
    first_text_any: dict[str, str] = {}
    for m in mentions:
        seg = str(m.get("segment_id", ""))
        g = str(m.get("gold_id") or m.get("entity_group") or "")
        txt = str(m.get("mention_text", ""))
        if g:
            first_text_seg.setdefault((seg, g), txt)
            first_text_any.setdefault(g, txt)

    rows: list[dict] = []
    counts = {
        "statements": len(statements),
        "relation_edges": 0,
        "attribute_claims": 0,
        "invalid_endpoint": 0,
        "unmapped_relations": 0,
    }
    for st in statements:
        seg = str(st.get("segment_id", ""))
        s = str(st.get("subj", ""))
        o = str(st.get("obj", ""))
        s_txt = first_text_seg.get((seg, s)) or first_text_any.get(s)
        o_txt = first_text_seg.get((seg, o)) or first_text_any.get(o)

        if not (_GROUP_OR_GOLD_RE.fullmatch(s) and s_txt is not None):
            counts["invalid_endpoint"] += 1
            continue
        if _GROUP_OR_GOLD_RE.fullmatch(o) and o_txt is not None:
            pred, pf = str(st.get("pred", "")), str(st.get("pred_free", ""))
            if pred == "unmapped":
                pred = ""
                counts["unmapped_relations"] += 1
            rows.append({
                "segment_id": seg,
                "subj_group": s,
                "subj_text": s_txt,
                "pred": pred,
                "pred_free": pf,
                "obj_group": o,
                "obj_text": o_txt,
                "qualifiers": st.get("qualifiers", ""),
                "span": st.get("span", ""),
            })
            counts["relation_edges"] += 1
        elif o.strip():
            counts["attribute_claims"] += 1
        else:
            counts["invalid_endpoint"] += 1

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with open(out_csv, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=RELATION_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    (out_csv.parent / "derive-meta.json").write_text(
        json.dumps(counts, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"derive: {counts}")
    return counts


def derive_gold_v3(
    window_dirs: list[Path | str],
    out_gold_dir: Path | str,
    cluster_csvs: list[Path | str] | None = None,
    *,
    mode: str = "auto",
) -> dict:
    """将一章或多章窗口目录聚合派生为 Schema v3 四张标准答案表（entities/mentions/statements/relations）。

    mode 取值：
    - 'synth-draft'（Stage1-Dryrun 空跑草稿适配）：强制只读各章 `merged-windows-{mentions,statements}.csv`
      一致项（排除 disagree_fields 非空行），不混入并集分歧项；若未显式指定 cluster_csvs，则直接在一致提及集上
      逐章独立预聚类，杜绝并集表面名污染。
    - 'adjudicated'（Stage2-Gold 正式审定金标）：强制读取人工审定后的 `review-windows-{mentions,statements}.csv`
      与 `cluster-draft.csv`（绝不被同目录 merged-windows-* 截胡）；若存在 `human_action` 未填（非 keep/drop）
      的待审行，立即报错阻断。
    - 'auto'（单目录测试兼容默认）：按 mentions.csv → merged-windows-* → review-windows-* 顺序回退读取。
    """
    if mode not in ("auto", "synth-draft", "adjudicated"):
        raise ValueError(f"未知 mode={mode!r}，须为 'synth-draft' / 'adjudicated' / 'auto'")
    out_dir = Path(out_gold_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pred_json = CONFIGS / "predicates.json"
    sym_preds = symmetric_predicates(pred_json) if pred_json.exists() else set()

    if mode == "adjudicated" and cluster_csvs is None:
        default_clusters = [Path(wd) / "cluster-draft.csv" for wd in window_dirs if (Path(wd) / "cluster-draft.csv").exists()]
        if default_clusters:
            cluster_csvs = default_clusters

    # 读取可选跨段聚类表建立 (segment_id, local_group) -> gold_id 映射
    local_to_gold: dict[tuple[str, str], str] = {}
    cluster_meta: dict[str, dict] = {}
    multi_cluster = len(cluster_csvs or []) > 1
    for idx_c, cpath in enumerate(cluster_csvs or [], 1):
        p = Path(cpath)
        if not p.exists():
            continue
        prefix = f"{p.parent.name}:" if multi_cluster else ""
        with open(p, encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                raw_merge = str(r.get("human_merge_into") or "").strip()
                raw_gid = str(r.get("gold_id") or "").strip()
                if not raw_merge and not raw_gid:
                    continue
                # 跨章人工显式指定合并目标时不加前缀，否则多章草稿各自 G0001 加目录前缀防碰撞
                gid = raw_merge if raw_merge else f"{prefix}{raw_gid}"
                cluster_meta.setdefault(gid, {
                    "canonical_name": r.get("canonical_name", ""),
                    "type": r.get("human_type_override") or r.get("type", ""),
                })
                for ref in str(r.get("local_group_refs", "")).split(";"):
                    if ":" in ref:
                        seg_part, grp_part = ref.rsplit(":", 1)
                        local_to_gold[(seg_part.strip(), grp_part.strip())] = gid

    all_mentions: list[dict] = []
    all_statements: list[dict] = []
    mentions_by_wdir: list[tuple[Path, list[dict]]] = []
    for wd in window_dirs:
        wd = Path(wd)
        if mode == "synth-draft":
            m_file = wd / "merged-windows-mentions.csv"
            s_file = wd / "merged-windows-statements.csv"
            if not m_file.exists() or not s_file.exists():
                raise FileNotFoundError(
                    f"synth-draft 模式要求存在一致项文件：{m_file} 与 {s_file}"
                )
        elif mode == "adjudicated":
            m_file = wd / "review-windows-mentions.csv"
            s_file = wd / "review-windows-statements.csv"
            if not m_file.exists() or not s_file.exists():
                raise FileNotFoundError(
                    f"adjudicated 模式要求存在人工审定表：{m_file} 与 {s_file}"
                )
        else:
            m_file = next(
                (wd / fn for fn in ("mentions.csv", "merged-windows-mentions.csv", "review-windows-mentions.csv")
                 if (wd / fn).exists()),
                wd / "mentions.csv",
            )
            s_file = next(
                (wd / fn for fn in ("statements.csv", "merged-windows-statements.csv", "review-windows-statements.csv")
                 if (wd / fn).exists()),
                wd / "statements.csv",
            )

        wd_mentions: list[dict] = []
        with open(m_file, encoding="utf-8-sig", newline="") as fh:
            for row_i, m in enumerate(csv.DictReader(fh), start=2):
                if mode == "synth-draft" and str(m.get("disagree_fields") or "").strip():
                    continue
                if mode == "adjudicated" and "human_action" in m:
                    act = str(m.get("human_action") or "").strip().lower()
                    if act not in ("keep", "drop"):
                        raise ValueError(
                            f"审定表存在未裁决行（human_action={act!r}）：{m_file} 第 {row_i} 行 "
                            f"segment={m.get('segment_id')!r}，请填 keep 或 drop"
                        )
                    if act == "drop":
                        continue
                elif m.get("human_action") == "drop":
                    continue
                all_mentions.append(m)
                wd_mentions.append(m)
        mentions_by_wdir.append((wd, wd_mentions))

        with open(s_file, encoding="utf-8-sig", newline="") as fh:
            for row_i, s in enumerate(csv.DictReader(fh), start=2):
                if mode == "synth-draft" and str(s.get("disagree_fields") or "").strip():
                    continue
                if mode == "adjudicated" and "human_action" in s:
                    act = str(s.get("human_action") or "").strip().lower()
                    if act not in ("keep", "drop"):
                        raise ValueError(
                            f"审定表存在未裁决行（human_action={act!r}）：{s_file} 第 {row_i} 行 "
                            f"segment={s.get('segment_id')!r}，请填 keep 或 drop"
                        )
                    if act == "drop":
                        continue
                elif s.get("human_action") == "drop":
                    continue
                all_statements.append(s)

    # 若未提供外部 cluster_csv 且 mention 尚无 gold_id，则按章（或多目录加章前缀）在留存提及集上自动成簇
    if not local_to_gold and any(not m.get("gold_id") for m in all_mentions):
        from experiments.expkit.synth.diff import _build_cluster_draft
        multi_wd = len(mentions_by_wdir) > 1
        for wd, wd_m in mentions_by_wdir:
            if not wd_m:
                continue
            prefix = f"{wd.name}:" if multi_wd else ""
            auto_clusters = _build_cluster_draft(wd_m)
            for r in auto_clusters:
                gid = f"{prefix}{r['gold_id']}"
                cluster_meta[gid] = {"canonical_name": r["canonical_name"], "type": r["type"]}
                for ref in r["local_group_refs"].split(";"):
                    if ":" in ref:
                        seg_part, grp_part = ref.rsplit(":", 1)
                        local_to_gold[(seg_part.strip(), grp_part.strip())] = gid

    # 构建全局实体簇表与规范化 mentions
    ent_surfaces: dict[str, list[str]] = defaultdict(list)
    ent_segs: dict[str, list[str]] = defaultdict(list)
    ent_types: dict[str, str] = {}
    gold_mentions: list[dict] = []

    for idx, m in enumerate(all_mentions, 1):
        seg = str(m.get("segment_id", ""))
        lgrp = str(m.get("entity_group", ""))
        gid = str(m.get("gold_id") or local_to_gold.get((seg, lgrp)) or f"{seg}:{lgrp}")
        local_to_gold.setdefault((seg, lgrp), gid)
        sf = str(m.get("mention_text", "")).strip()
        mtype = str(m.get("mention_type", "")).strip()
        if sf and sf not in ent_surfaces[gid]:
            ent_surfaces[gid].append(sf)
        if seg and seg not in ent_segs[gid]:
            ent_segs[gid].append(seg)
        if gid not in ent_types and mtype:
            ent_types[gid] = mtype
        gold_mentions.append({
            "mention_id": f"gm-{idx:05d}",
            "segment_id": seg,
            "gold_id": gid,
            "surface_form": sf,
            "start_char": str(m.get("start_char", "")),
            "end_char": str(m.get("end_char", "")),
            "mention_type": mtype,
        })

    gold_entities: list[dict] = []
    for gid in sorted(ent_surfaces):
        meta = cluster_meta.get(gid, {})
        surfaces = ent_surfaces[gid]
        clean_names = [s[:-2] if s.endswith(("'s", "\u2019s")) else s for s in surfaces]
        meta_canon = str(meta.get("canonical_name") or "").strip()
        clean_norm_set = {c.casefold() for c in clean_names} | {s.casefold() for s in surfaces}
        # 仅当聚类表中的 canonical_name 确实属于留存提及表面集时采用，防止被 drop 或并集外表面名污染
        if meta_canon and meta_canon.casefold() in clean_norm_set:
            canon = meta_canon
        else:
            canon = max(clean_names, key=lambda x: (len(x.split()), len(x))) if clean_names else gid
        etype = meta.get("type") or ent_types.get(gid, "other")
        gold_entities.append({
            "gold_id": gid,
            "canonical_name": canon,
            "type": etype,
            "aliases_in_window": "; ".join(surfaces),
            "segment_ids": ";".join(ent_segs[gid]),
        })
    valid_gids = {e["gold_id"] for e in gold_entities}

    # 构建绑定全局 gold_id 的 statements 与去重派生 relations
    gold_statements: list[dict] = []
    rel_by_key: dict[tuple, dict] = {}
    merged_dup_rels = 0
    unmapped_rels = 0

    for idx, st in enumerate(all_statements, 1):
        seg = str(st.get("segment_id", ""))
        raw_s = str(st.get("subj", ""))
        raw_o = str(st.get("obj", ""))
        s_gid = raw_s if raw_s in valid_gids else local_to_gold.get((seg, raw_s), "")
        if not s_gid:
            continue
        is_obj_ref = bool(_GROUP_OR_GOLD_RE.fullmatch(raw_o))
        o_gid = (raw_o if raw_o in valid_gids else local_to_gold.get((seg, raw_o), "")) if is_obj_ref else ""
        if is_obj_ref and not o_gid:
            continue

        st_kind = "relational" if o_gid else "attribute"
        pred = str(st.get("pred", ""))
        pf = str(st.get("pred_free", ""))
        pol = str(st.get("polarity") or "affirmed")
        mod = str(st.get("modality") or "stated")
        attr = str(st.get("attribution") or "")
        t_val = str(st.get("time") or "")
        r_val = str(st.get("role") or "")
        sc_val = str(st.get("scope") or "")
        q_json = str(st.get("qualifiers") or "{}")
        if q_json in ("", "{}") and any((pol != "affirmed", mod != "stated", attr, t_val, r_val, sc_val)):
            q_obj = {k: v for k, v in (
                ("polarity", pol if pol != "affirmed" else ""),
                ("modality", mod if mod != "stated" else ""),
                ("attribution", attr), ("time", t_val), ("role", r_val), ("scope", sc_val),
            ) if v}
            q_json = json.dumps(q_obj, ensure_ascii=False)

        sid_out = f"gs-{idx:05d}"
        gold_statements.append({
            "statement_id": sid_out,
            "segment_id": seg,
            "statement_kind": st_kind,
            "subj_gold_id": s_gid,
            "pred": pred,
            "pred_free": pf,
            "obj_gold_id": o_gid,
            "obj_literal": "" if o_gid else raw_o,
            "polarity": pol,
            "modality": mod,
            "attribution": attr,
            "time": t_val,
            "role": r_val,
            "scope": sc_val,
            "evidence_quote": str(st.get("text", "")),
            "start_char": str(st.get("start_char", "")),
            "end_char": str(st.get("end_char", "")),
        })

        if st_kind == "relational":
            if pred in ("", "unmapped"):
                unmapped_rels += 1
                continue
            is_sym = pred in sym_preds
            ep_pair = tuple(sorted((s_gid, o_gid))) if is_sym else (s_gid, o_gid)
            rkey = (*ep_pair, pred, pol, t_val, r_val, sc_val, attr)
            if rkey in rel_by_key:
                merged_dup_rels += 1
                if seg and seg not in rel_by_key[rkey]["_segs"]:
                    rel_by_key[rkey]["_segs"].append(seg)
            else:
                rel_by_key[rkey] = {
                    "id": f"gr-{len(rel_by_key) + 1:05d}",
                    "subj": ep_pair[0],
                    "obj": ep_pair[1],
                    "pred": pred,
                    "dir": "<->" if is_sym else "->",
                    "symmetric": "true" if is_sym else "false",
                    "polarity": pol,
                    "modality": mod,
                    "attribution": attr,
                    "time": t_val,
                    "role": r_val,
                    "scope": sc_val,
                    "qualifiers": q_json,
                    "_segs": [seg] if seg else [],
                }

    gold_relations = []
    for item in rel_by_key.values():
        segs = item.pop("_segs")
        item["segment_ids"] = ";".join(segs)
        gold_relations.append(item)

    def _dump_csv(fname: str, cols: list[str], data_rows: list[dict]) -> None:
        with open(out_dir / fname, "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            w.writerows(data_rows)

    _dump_csv("entities.csv", GOLD_ENTITY_COLUMNS, gold_entities)
    _dump_csv(
        "mentions.csv",
        ["mention_id", "segment_id", "gold_id", "surface_form", "start_char", "end_char", "mention_type"],
        gold_mentions,
    )
    _dump_csv(
        "statements.csv",
        [
            "statement_id", "segment_id", "statement_kind", "subj_gold_id", "pred", "pred_free",
            "obj_gold_id", "obj_literal", "polarity", "modality", "attribution",
            "time", "role", "scope", "evidence_quote", "start_char", "end_char",
        ],
        gold_statements,
    )
    _dump_csv("relations.csv", GOLD_RELATION_COLUMNS, gold_relations)

    meta_out = {
        "schema_version": "v3",
        "mode": mode,
        "entities": len(gold_entities),
        "mentions": len(gold_mentions),
        "statements": len(gold_statements),
        "relations": len(gold_relations),
        "cross_segment_relations_merged": merged_dup_rels,
        "unmapped_relations_excluded_from_track_a": unmapped_rels,
    }
    (out_dir / "derive-meta.json").write_text(
        json.dumps(meta_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return meta_out
