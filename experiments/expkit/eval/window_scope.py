"""37 段金标窗口子图确定性投影器（spec 2026-11-24 §3.2）。

解决症状②（全章产出对 37 段窗口金标算精确率被系统性压低）：
在保留「两整章冻结输入运行」不变的前提下，依据各系统产物的块/段溯源旁路表
（entity_meta.csv / relation_meta.csv / source_units.jsonl / mentions.csv）
确定性切出落入 37 段金标窗口的子图 (entities_in_window, relations_in_window)：
1. 精确段级溯源系统（Ours-*）：source_units 含窗口 segment_id 即保留；
2. 块级溯源系统（Twostage / GraphRAG / LightRAG）：将每个 chunk / text_unit 原文与各章整章原文及窗口段定位比对：
   - 纯窗口内块（in_window）：其产出的实体与关系直接保留；
   - 跨窗口边界块（straddling，每章至多 1–2 个重叠块）：要求实体名称/别名见于窗口文本，
     且关系两端实体均见于窗口文本才保留（滤除块后半段外溢内容）；
   - 纯窗口外块（out_of_window）：全部过滤；
3. 无分块全章单发系统（Oneshot，无 source_units.jsonl）：按实体名称/别名在 37 段窗口原文中的
   词边界/大小写不敏感子串出现投影出窗口活跃实体与内部边。
"""
from __future__ import annotations

import json
import unicodedata
from pathlib import Path

from experiments.expkit.freeze import inputs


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
        # 在冻结整章 Markdown 中精确定位最后一个窗口段的结尾位置：
        # 窗口前缀（含段间小节标题）整体入 win_texts，其后整章后缀入 outside_texts。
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
    # 兜底：切 5 个锚点看命中比例
    probes = [u[int(len(u) * k / 5): int(len(u) * k / 5) + 40] for k in range(5) if len(u) >= 50]
    win_hits = sum(1 for p in probes if p and p in win_norm)
    out_hits = sum(1 for p in probes if p and out_norm and p in out_norm)
    if win_hits > 0 and out_hits == 0:
        return "in"
    if win_hits > 0 and out_hits > 0:
        return "straddle"
    return "out"


def project_run_to_window(
    run_dir: Path | str,
    windows_dir: Path | str,
    chapters: tuple[int, ...] = (7, 15),
    write_membership: bool = True,
) -> dict:
    """将单个 run_dir 投影到 37 段金标窗口，返回过滤后的 entities/relations 及统计。"""
    run_dir = Path(run_dir)
    ctx = load_window_context(windows_dir, chapters=chapters)
    win_segs = ctx["segment_ids"]
    win_norm = ctx["win_norm_text"]
    out_norm = ctx["outside_norm_text"]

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

    unit_status: dict[str, str] = {}
    for u in source_units:
        uid = str(u.get("unit_id", ""))
        if uid in win_segs:
            unit_status[uid] = "in"
        else:
            unit_status[uid] = _classify_unit(u.get("text", ""), win_norm, out_norm)

    mention_win_eids = {
        m["entity_id"] for m in mentions if m.get("segment_id") in win_segs
    }

    def _ent_names(eid: str) -> list[str]:
        base_row = entities[eid]
        meta_row = ent_meta.get(eid, {})
        cand = [base_row.get("name", ""), meta_row.get("name_en", ""), meta_row.get("name_zh", "")]
        cand.extend(x.strip() for x in str(meta_row.get("aliases", "")).split(";") if x.strip())
        return [x for x in cand if x]

    has_provenance = bool(source_units or mentions or any(
        str(m.get("source_units", "")).strip() for m in ent_meta.values()
    ))

    kept_eids: set[str] = set()
    mode = "text_grounded"
    if has_provenance:
        mode = "unit_provenance"
        for eid in entities:
            if eid in mention_win_eids:
                kept_eids.add(eid)
                continue
            su_raw = str(ent_meta.get(eid, {}).get("source_units", "")).strip()
            uids = [x.strip() for x in su_raw.split(";") if x.strip()]
            if any(u in win_segs or unit_status.get(u) == "in" for u in uids):
                kept_eids.add(eid)
            elif any(unit_status.get(u) == "straddle" for u in uids):
                if _appears_in_window(_ent_names(eid), win_norm):
                    kept_eids.add(eid)
            elif not uids and not source_units:
                # 部分实体未带单元标记时退回窗口文本核查
                if _appears_in_window(_ent_names(eid), win_norm):
                    kept_eids.add(eid)
    else:
        for eid in entities:
            if _appears_in_window(_ent_names(eid), win_norm):
                kept_eids.add(eid)

    kept_relations: list[dict] = []
    for r in relations:
        rid = r["relation_id"]
        s_id, o_id = r["subject_id"], r["object_id"]
        if s_id not in kept_eids or o_id not in kept_eids:
            continue
        if has_provenance and rel_meta:
            su_raw = str(rel_meta.get(rid, {}).get("source_units", "")).strip()
            uids = [x.strip() for x in su_raw.split(";") if x.strip()]
            if uids:
                if any(u in win_segs or unit_status.get(u) in ("in", "straddle") for u in uids):
                    kept_relations.append(r)
                continue
        kept_relations.append(r)

    membership = {
        "mode": mode,
        "entities_total": len(entities),
        "entities_in_window": len(kept_eids),
        "relations_total": len(relations),
        "relations_in_window": len(kept_relations),
        "units_summary": {
            "in": sum(1 for v in unit_status.values() if v == "in"),
            "straddle": sum(1 for v in unit_status.values() if v == "straddle"),
            "out": sum(1 for v in unit_status.values() if v == "out"),
        },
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
    }
