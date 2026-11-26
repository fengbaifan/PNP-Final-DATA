"""37 段金标窗口子图确定性投影器与路线 2 双视图分源裁剪器（spec 2026-11-24 §3.2 + 2026-11-26 双源闭环）。

解决两类评测失真：
1. 全章产出对 37 段窗口金标算精确率被窗口外正确产出压低；
2. 完整管线（Ours-*）在 S5/S6 产出的外部补充知识（origin='external'）混入纯书内金标分母导致
   Precision / F1 / 证据定位率失真，或泄漏至 Track B 邻域。

双视图分源规则（默认 include_external=False）：
- 主评测视图 G_win^book = (entities_in_window, relations_in_window)：
  * 自动排除 origin == 'external' 的纯外部扩展实体与外部扩展关系（四基线 origin 为空或
    'framework'/'oneshot'/'twostage'/'book' 均属非外部书内派生，零改动兼容）；
  * 段级溯源系统（Ours-*）：与分块系统同一逻辑——source_units.jsonl 登记每个段的原文，
    段 ID 与金标窗口段 ID 不重合（金标窗口取自分节文件、Ours-* 沙箱只有整章文件），
    归属只按段原文是否落在窗口文本里判定，不按 ID 相等；实体需有落在窗口内的段
    （或跨界且名称见于窗口文本），书内关系需 relation_meta.source_units 所指的段
    落在窗口内或跨界（阻断窗口外的书内边因两端实体在窗口内共现而漏入窗口）；
  * 块级溯源系统（Twostage / GraphRAG / LightRAG）：in_window 块直留、straddle 跨界块要求
    窗口文本接地、out_of_window 块滤除；
  * 无分块单发系统（Oneshot）：按窗口原文词边界子串接地投影。
- 有界扩展增量视图 external_expansion（随 window_membership.json 与评分器同报）：
  * 定量统计纯外部新增实体数、外部正式关系数、触达窗口书内实体的外部扩展边数、
    external_provenance.jsonl 快照绑定率与外部端点未声明率，直接支撑论文贡献三。
"""
from __future__ import annotations

import json
import unicodedata
from pathlib import Path

from experiments.expkit.freeze import inputs


def is_external(val: object) -> bool:
    return str(val or "").strip().lower() == "external"


def _split_semi(val: object) -> list[str]:
    return [x.strip() for x in str(val or "").split(";") if x.strip()]


def _norm_space(s: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", str(s or "")).casefold().split())


def _appears_in_window(names: list[str], win_norm_text: str) -> bool:
    for nm in names:
        q = _norm_space(nm)
        if not q or len(q) < 2:
            continue
        pos = 0
        while True:
            idx = win_norm_text.find(q, pos)
            if idx < 0:
                break
            left_ok = idx == 0 or not (q[0].isalnum() and win_norm_text[idx - 1].isalnum())
            end_i = idx + len(q)
            right_ok = end_i == len(win_norm_text) or not (
                q[-1].isalnum() and win_norm_text[end_i].isalnum()
            )
            if left_ok and right_ok:
                return True
            pos = idx + 1
    return False


def load_window_context(windows_dir: Path | str, chapters: tuple[int, ...] = (7, 15)) -> dict:
    """加载窗口 segment_id 集合、窗口拼接归一化文本与非窗口剩余段归一化文本。"""
    wdir = Path(windows_dir)
    win_seg_ids: set[str] = set()
    win_texts: list[str] = []
    outside_texts: list[str] = []

    for ch in chapters:
        w_csv = wdir / f"windows-ch{ch}.csv"
        if not w_csv.exists():
            continue
        w_rows = inputs.read_csv_rows(w_csv)
        ch_seg_texts = [r.get("text", "") for r in w_rows if r.get("text", "")]
        for r in w_rows:
            win_seg_ids.add(r["segment_id"])
        anchored = False
        try:
            ch_md = inputs.chapter_markdown(ch)
            if ch_md.exists() and ch_seg_texts:
                full_ch = ch_md.read_text(encoding="utf-8-sig")
                last_seg = ch_seg_texts[-1].strip()
                idx = full_ch.find(last_seg)
                if idx >= 0:
                    cut = idx + len(last_seg)
                    win_texts.append(full_ch[:cut])
                    if cut < len(full_ch):
                        outside_texts.append(full_ch[cut:])
                    anchored = True
        except FileNotFoundError:
            pass
        if not anchored:
            win_texts.extend(ch_seg_texts)

    return {
        "segment_ids": win_seg_ids,
        "win_norm_text": _norm_space("\n".join(win_texts)),
        "outside_norm_text": _norm_space("\n".join(outside_texts)),
    }


def _classify_unit(unit_text: str, win_norm: str, out_norm: str) -> str:
    """判定一个 chunk / text_unit 属于 'in'（纯窗口内）、'out'（纯窗口外）还是 'straddle'（跨界）。"""
    u = _norm_space(unit_text)
    if not u:
        return "out"
    probe_len = min(120, max(25, len(u) // 4))
    head = u[:probe_len]
    tail = u[-probe_len:]
    head_in_win = head in win_norm
    tail_in_win = tail in win_norm
    if head_in_win and tail_in_win:
        return "in"
    head_in_out = bool(out_norm) and (head in out_norm)
    tail_in_out = bool(out_norm) and (tail in out_norm)
    if not head_in_win and not tail_in_win and (head_in_out or tail_in_out):
        return "out"
    if head_in_win or tail_in_win:
        return "straddle"
    probes = [u[int(len(u) * k / 5): int(len(u) * k / 5) + 40] for k in range(5) if len(u) >= 50]
    win_hits = sum(1 for p in probes if p and p in win_norm)
    out_hits = sum(1 for p in probes if p and out_norm and p in out_norm)
    if win_hits > 0 and out_hits == 0:
        return "in"
    if win_hits > 0 and out_hits > 0:
        return "straddle"
    return "out"


def _load_run_bundle(run_dir: Path) -> tuple[dict, list[dict], dict, dict, list[dict], list[dict], list[dict]]:
    entities = {r["entity_id"]: r for r in inputs.read_csv_rows(run_dir / "entities.csv")}
    relations = inputs.read_csv_rows(run_dir / "relations.csv")
    ent_meta = (
        {r["entity_id"]: r for r in inputs.read_csv_rows(run_dir / "entity_meta.csv")}
        if (run_dir / "entity_meta.csv").exists() else {}
    )
    rel_meta = (
        {r["relation_id"]: r for r in inputs.read_csv_rows(run_dir / "relation_meta.csv")}
        if (run_dir / "relation_meta.csv").exists() else {}
    )
    mentions = (
        inputs.read_csv_rows(run_dir / "mentions.csv")
        if (run_dir / "mentions.csv").exists() else []
    )
    source_units = (
        inputs.read_jsonl(run_dir / "source_units.jsonl")
        if (run_dir / "source_units.jsonl").exists() else []
    )
    ext_prov = (
        inputs.read_jsonl(run_dir / "external_provenance.jsonl")
        if (run_dir / "external_provenance.jsonl").exists() else []
    )
    return entities, relations, ent_meta, rel_meta, mentions, source_units, ext_prov


def summarize_external_expansion(
    entities: dict[str, dict],
    relations: list[dict],
    ent_meta: dict[str, dict],
    rel_meta: dict[str, dict],
    ext_prov: list[dict],
    scope_book_eids: set[str],
) -> dict:
    """汇总有界外部扩展增量与可复现快照闭合度（支撑论文贡献三，不混入书内金标 FP）。"""
    ext_eids = {
        eid for eid, row in entities.items()
        if is_external(row.get("origin")) or is_external(ent_meta.get(eid, {}).get("origin"))
    }
    ext_rels = [
        r for r in relations
        if is_external(r.get("origin")) or is_external(rel_meta.get(r["relation_id"], {}).get("origin"))
    ]
    prov_ids = {str(p.get("prov_id", "")).strip() for p in ext_prov if str(p.get("prov_id", "")).strip()}
    prov_targets = {str(p.get("target_id", "")).strip() for p in ext_prov if str(p.get("target_id", "")).strip()}

    touching = 0
    backed = 0
    ungrounded = 0
    all_declared = set(entities)
    for r in ext_rels:
        rid = r["relation_id"]
        s_id, o_id = r["subject_id"], r["object_id"]
        if s_id in scope_book_eids or o_id in scope_book_eids:
            touching += 1
        if s_id not in all_declared or o_id not in all_declared:
            ungrounded += 1
        pids = _split_semi(rel_meta.get(rid, {}).get("prov_ids"))
        if rid in prov_targets or (pids and all(p in prov_ids for p in pids)):
            backed += 1

    ext_rel_n = len(ext_rels)
    return {
        "external_entities_total": len(ext_eids),
        "external_relations_total": ext_rel_n,
        "external_relations_touching_window": touching,
        "external_provenance_records": len(ext_prov),
        "external_backed_relations": backed,
        "external_provenance_rate": (backed / ext_rel_n) if ext_rel_n else None,
        "external_ungrounded_endpoints": ungrounded,
        "external_ungrounded_endpoint_rate": (ungrounded / ext_rel_n) if ext_rel_n else None,
    }


def filter_book_run(run_dir: Path | str, *, include_external: bool = False) -> dict:
    """全章（未启用窗口裁剪）模式下的双视图分源过滤器。"""
    run_dir = Path(run_dir)
    entities, relations, ent_meta, rel_meta, mentions, _, ext_prov = _load_run_bundle(run_dir)
    if include_external:
        kept_eids = set(entities)
        kept_rels = list(relations)
    else:
        kept_eids = {
            eid for eid, row in entities.items()
            if not (is_external(row.get("origin")) or is_external(ent_meta.get(eid, {}).get("origin")))
        }
        kept_rels = [
            r for r in relations
            if not (is_external(r.get("origin")) or is_external(rel_meta.get(r["relation_id"], {}).get("origin")))
        ]
    ext_summary = summarize_external_expansion(
        entities, relations, ent_meta, rel_meta, ext_prov, scope_book_eids=kept_eids
    )
    return {
        "entities": {eid: entities[eid] for eid in sorted(kept_eids)},
        "relations": kept_rels,
        "entity_meta": {eid: ent_meta[eid] for eid in kept_eids if eid in ent_meta},
        "relation_meta": {r["relation_id"]: rel_meta[r["relation_id"]]
                          for r in kept_rels if r["relation_id"] in rel_meta},
        "mentions": [m for m in mentions if m.get("entity_id") in kept_eids],
        "external_expansion": ext_summary,
    }


def _ours_provenance_problems(entities: dict, relations: list[dict], ent_meta: dict, rel_meta: dict,
                               ext_eids: set[str], ext_rids: set[str]) -> list[str]:
    """Ours-* 产物里缺段落锚点的书内对象清单（协议规定每个书内实体与关系都登记出自哪一段）。"""
    problems: list[str] = []
    for eid in entities:
        if eid in ext_eids:
            continue
        meta = ent_meta.get(eid)
        if meta is None:
            problems.append(f"实体 {eid} 在 entity_meta.csv 没有行")
        elif not _split_semi(meta.get("source_units")):
            problems.append(f"实体 {eid} 的 source_units 为空")
    for r in relations:
        rid = r["relation_id"]
        if rid in ext_rids:
            continue
        meta = rel_meta.get(rid)
        if meta is None:
            problems.append(f"关系 {rid} 在 relation_meta.csv 没有行")
        elif not _split_semi(meta.get("source_units")):
            problems.append(f"关系 {rid} 的 source_units 为空")
    return problems


def _refuse_ours_without_provenance(run_dir: Path, entities: dict, relations: list[dict], ent_meta: dict,
                                    rel_meta: dict, ext_eids: set[str], ext_rids: set[str]) -> None:
    """Ours-* 缺段落锚点即拒评。

    窗口归属按段原文判定，缺锚点的书内对象只能被整体丢弃，评分会静默偏低——“无证据”消融
    尤其容易被读成“段落也不用标”而把关系全部丢光，得出假的消融结论。与其静默算成 0，
    不如在这里报错并指向验收门禁。
    """
    problems = _ours_provenance_problems(entities, relations, ent_meta, rel_meta, ext_eids, ext_rids)
    if problems:
        raise ValueError(
            f"{run_dir}: Ours-* 产物有 {len(problems)} 处书内对象缺段级溯源"
            f"（示例：{'；'.join(problems[:5])}）。窗口归属按段原文判定，这些对象会被整体丢弃、"
            "评分静默偏低，故拒绝评分；请先执行 "
            "python -m experiments.expkit.gate.runpack <run_dir> --strict-ours 并补齐产物"
        )


def project_run_to_window(
    run_dir: Path | str,
    windows_dir: Path | str,
    chapters: tuple[int, ...] = (7, 15),
    write_membership: bool = True,
    *,
    include_external: bool = False,
) -> dict:
    """将单个 run_dir 投影到 37 段金标窗口，默认剔除 origin=='external' 并单列扩展统计。

    Ours-* 运行目录名以 "Ours-" 开头：书内实体或关系缺段落锚点时直接 raise ValueError（见
    _refuse_ours_without_provenance）；四基线不受此约束。被丢弃的书内关系按原因计数写入
    membership（relations_dropped_*）。
    """
    run_dir = Path(run_dir)
    ctx = load_window_context(windows_dir, chapters=chapters)
    win_segs = ctx["segment_ids"]
    win_norm = ctx["win_norm_text"]
    out_norm = ctx["outside_norm_text"]

    entities, relations, ent_meta, rel_meta, mentions, source_units, ext_prov = _load_run_bundle(run_dir)

    ext_eids = {
        eid for eid, row in entities.items()
        if is_external(row.get("origin")) or is_external(ent_meta.get(eid, {}).get("origin"))
    }
    ext_rids = {
        r["relation_id"] for r in relations
        if is_external(r.get("origin")) or is_external(rel_meta.get(r["relation_id"], {}).get("origin"))
    }
    cand_eids = set(entities) if include_external else (set(entities) - ext_eids)

    if run_dir.parent.name.startswith("Ours-"):
        _refuse_ours_without_provenance(
            run_dir, entities, relations, ent_meta, rel_meta, ext_eids, ext_rids)

    unit_status: dict[str, str] = {}
    for u in source_units:
        uid = str(u.get("unit_id", ""))
        if uid in win_segs:
            unit_status[uid] = "in"
        else:
            unit_status[uid] = _classify_unit(u.get("text", ""), win_norm, out_norm)

    mention_win_eids = {
        m["entity_id"] for m in mentions
        if m.get("segment_id") in win_segs and m.get("entity_id") in cand_eids
    }

    def _ent_names(eid: str) -> list[str]:
        base_row = entities[eid]
        meta_row = ent_meta.get(eid, {})
        cand = [base_row.get("name", ""), meta_row.get("name_en", ""), meta_row.get("name_zh", "")]
        cand.extend(_split_semi(meta_row.get("aliases", "")))
        return [x for x in cand if x]

    has_provenance = bool(source_units or mentions or any(
        str(m.get("source_units", "")).strip() for m in ent_meta.values()
    ))

    kept_eids: set[str] = set()
    mode = "text_grounded"
    if has_provenance:
        mode = "unit_provenance"
        for eid in cand_eids:
            if eid in mention_win_eids:
                kept_eids.add(eid)
                continue
            su_raw = str(ent_meta.get(eid, {}).get("source_units", "")).strip()
            uids = _split_semi(su_raw)
            if any(u in win_segs or unit_status.get(u) == "in" for u in uids):
                kept_eids.add(eid)
            elif any(unit_status.get(u) == "straddle" for u in uids):
                if _appears_in_window(_ent_names(eid), win_norm):
                    kept_eids.add(eid)
            elif not uids and not source_units:
                if _appears_in_window(_ent_names(eid), win_norm):
                    kept_eids.add(eid)
    else:
        for eid in cand_eids:
            if _appears_in_window(_ent_names(eid), win_norm):
                kept_eids.add(eid)

    kept_relations: list[dict] = []
    dropped = {"endpoint_outside": 0, "outside_window": 0, "no_provenance": 0}
    for r in relations:
        rid = r["relation_id"]
        if not include_external and rid in ext_rids:
            continue
        s_id, o_id = r["subject_id"], r["object_id"]
        if s_id not in kept_eids or o_id not in kept_eids:
            dropped["endpoint_outside"] += 1
            continue
        if has_provenance and rel_meta:
            rm = rel_meta.get(rid)
            if rm is not None:
                uids = _split_semi(rm.get("source_units", ""))
                if uids and any(u in win_segs or unit_status.get(u) in ("in", "straddle") for u in uids):
                    kept_relations.append(r)
                else:
                    dropped["outside_window" if uids else "no_provenance"] += 1
                continue
        kept_relations.append(r)

    ext_summary = summarize_external_expansion(
        entities, relations, ent_meta, rel_meta, ext_prov, scope_book_eids=kept_eids
    )

    membership = {
        "mode": mode,
        "book_only": not include_external,
        "entities_total": len(entities),
        "entities_book_total": len(entities) - len(ext_eids),
        "entities_in_window": len(kept_eids),
        "relations_total": len(relations),
        "relations_book_total": len(relations) - len(ext_rids),
        "relations_in_window": len(kept_relations),
        # 丢弃报数：两端实体至少一个不在窗口 / 支持段在窗口外 / 登记了关系级溯源却没有段级溯源
        "relations_dropped_endpoint_outside": dropped["endpoint_outside"],
        "relations_dropped_outside_window": dropped["outside_window"],
        "relations_dropped_no_provenance": dropped["no_provenance"],
        "units_summary": {
            "in": sum(1 for v in unit_status.values() if v == "in"),
            "straddle": sum(1 for v in unit_status.values() if v == "straddle"),
            "out": sum(1 for v in unit_status.values() if v == "out"),
        },
        "external_expansion": ext_summary,
        "entity_ids": sorted(kept_eids),
        "relation_ids": [r["relation_id"] for r in kept_relations],
    }
    if write_membership:
        (run_dir / "window_membership.json").write_text(
            json.dumps(membership, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return {
        "entities": {eid: entities[eid] for eid in sorted(kept_eids)},
        "relations": kept_relations,
        "entity_meta": {eid: ent_meta[eid] for eid in kept_eids if eid in ent_meta},
        "relation_meta": {r["relation_id"]: rel_meta[r["relation_id"]]
                          for r in kept_relations if r["relation_id"] in rel_meta},
        "mentions": [m for m in mentions if m.get("segment_id") in win_segs and m.get("entity_id") in kept_eids],
        "membership": membership,
        "external_expansion": ext_summary,
    }
