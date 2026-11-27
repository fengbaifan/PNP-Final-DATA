"""37 段金标窗口子图确定性投影器与路线 2 双视图分源裁剪器（spec 2026-11-24 §3.2 + 2026-11-26 双源闭环）。

解决两类评测失真：
1. 全章产出对 37 段窗口金标算精确率被窗口外正确产出压低；
2. 完整管线（Ours-*）在 S5/S6 产出的外部补充知识（origin='external'）混入纯书内金标分母导致
   Precision / F1 / 证据定位率失真，或泄漏至事实保留评分的邻域。

双视图分源规则（默认 include_external=False）：
- 主评测视图 G_win^book = (entities_in_window, relations_in_window)：
  * 自动排除 origin == 'external' 的纯外部扩展实体与外部扩展关系（四基线 origin 为空或
    'framework'/'onestep'/'twostage'/'book' 均属非外部书内派生，零改动兼容）；
  * 段级溯源系统（Ours-*）：与分块系统同一逻辑——source_units.jsonl 登记每个段的原文，
    段 ID 与金标窗口段 ID 不重合（金标窗口取自分节文件、Ours-* 沙箱只有整章文件），
    归属只按段原文是否落在窗口文本里判定，不按 ID 相等；实体需有落在窗口内的段
    （或跨界且名称见于窗口文本），书内关系需 relation_meta.source_units 所指的段
    落在窗口内或跨界（阻断窗口外的书内边因两端实体在窗口内共现而漏入窗口）；
  * 块级溯源系统（Twostage / GraphRAG / LightRAG）：in_window 块直留、straddle 跨界块要求
    窗口文本接地、out_of_window 块滤除；
  * 无分块单发系统（Onestep）：按窗口原文词边界子串接地投影。
- 有界扩展增量视图 external_expansion（随 window_membership.json 与评分器同报）：
  * 定量统计纯外部新增实体数、外部正式关系数、触达窗口书内实体的外部扩展边数、
    external_provenance.jsonl 快照绑定率与外部端点未声明率，直接支撑论文贡献三。

run 目录里的文件、什么算外部、快照背书、段级溯源这些事实都取自 expkit/run_bundle（打开一次
运行产物），本模块只负责“某段落不落在 37 段窗口里”这一件窗口归属的事。
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from experiments.expkit import run_bundle
from experiments.expkit.freeze import inputs

_SOFT_HYPHEN_RE = re.compile(r"\u00ad\s*")
_PAGE_MARKER_RE = re.compile(r"\[Page\s+[^\]]+\]", flags=re.IGNORECASE)
# 分节转录稿与整章 OCR 稿之间的已知拼写异文归一（M13 核验台账）
_EDITION_VARIANTS: tuple[tuple[str, str], ...] = (
    ("prà della valle", "prato della valle"),
    ("pri della valle", "prato della valle"),
)


def _norm_space(s: str) -> str:
    txt = unicodedata.normalize("NFKC", str(s or ""))
    txt = _SOFT_HYPHEN_RE.sub("", txt)
    txt = _PAGE_MARKER_RE.sub(" ", txt)
    txt = " ".join(txt.casefold().split())
    for src_v, dst_v in _EDITION_VARIANTS:
        if src_v in txt:
            txt = txt.replace(src_v, dst_v)
    return txt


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


def _extract_outside_clauses(full_raw: str, ch_win_norm: str) -> list[str]:
    """从整章原文中提取所有不属于窗口归一化文本的段落/分句（M13/M21）。

    窗口段来自按词典序抽样的分节文件（如第 7 章含 l11–29 与 l102–266，中间 l31–100 及
    第 ii–v 节均属窗口外），不能假定窗口是整章的单一前缀 `[0, cut)`。先清除整章中的
    软连字符断行，再按换行与句界切分，凡不在 `ch_win_norm` 内的实词片段即归入窗口外文本。
    """
    cleaned = _SOFT_HYPHEN_RE.sub("", unicodedata.normalize("NFKC", full_raw))
    cleaned = _PAGE_MARKER_RE.sub(" ", cleaned)
    outside: list[str] = []
    for para in cleaned.splitlines():
        p_norm = _norm_space(para)
        if len(p_norm) < 25:
            continue
        if p_norm in ch_win_norm:
            continue
        # 段落可能局部跨界：进一步按句号切分保留纯窗口外句子
        for sent in re.split(r"(?<=[.!?])\s+", para):
            s_norm = _norm_space(sent)
            if len(s_norm) >= 25 and s_norm not in ch_win_norm:
                outside.append(s_norm)
    return outside


def load_window_context(windows_dir: Path | str, chapters: tuple[int, ...] = (7, 15)) -> dict:
    """加载窗口 segment_id 集合、窗口拼接归一化文本与非窗口剩余段归一化文本。"""
    wdir = Path(windows_dir)
    win_seg_ids: set[str] = set()
    win_texts: list[str] = []
    outside_texts: list[str] = []
    chapter_stats: dict[str, dict] = {}

    for ch in chapters:
        w_csv = wdir / f"windows-ch{ch}.csv"
        if not w_csv.exists():
            continue
        w_rows = inputs.read_csv_rows(w_csv)
        for r in w_rows:
            win_seg_ids.add(r["segment_id"])
        # 按源文件与起始行号升序拼接，恢复原文自然阅读顺序（消除 s2-coverage 词典序跳行）
        ordered_rows = sorted(
            w_rows,
            key=lambda r: (
                str(r.get("source_file") or ""),
                int(r["line_start"]) if str(r.get("line_start") or "").isdigit() else 0,
            ),
        )
        ch_seg_norms = [_norm_space(r.get("text", "")) for r in ordered_rows if r.get("text", "")]
        ch_win_norm = " ".join(x for x in ch_seg_norms if x)
        win_texts.append(ch_win_norm)

        ch_out_clauses: list[str] = []
        anchored = False
        try:
            ch_md = inputs.chapter_markdown(ch)
            if ch_md.exists() and ch_win_norm:
                full_ch = ch_md.read_text(encoding="utf-8-sig")
                full_norm = _norm_space(full_ch)
                # 仅当窗口文本确与该整章文件同源时才提取补集（防止污染 tmp_path 假数据单测）
                probes = [s[:min(60, len(s))] for s in ch_seg_norms if len(s) >= 25]
                if any(p in full_norm for p in probes):
                    ch_out_clauses = _extract_outside_clauses(full_ch, ch_win_norm)
                    outside_texts.extend(ch_out_clauses)
                    anchored = True
        except FileNotFoundError:
            pass
        chapter_stats[str(ch)] = {
            "segments": len(w_rows),
            "anchored_to_full_chapter": anchored,
            "win_norm_chars": len(ch_win_norm),
            "outside_norm_chars": sum(len(x) for x in ch_out_clauses),
        }

    return {
        "segment_ids": win_seg_ids,
        "win_norm_text": " ".join(x for x in win_texts if x),
        "outside_norm_text": " ".join(x for x in outside_texts if x),
        "chapter_stats": chapter_stats,
    }


def verify_window_quotes_reachable(
    quotes: list[str],
    chapters: tuple[int, ...] = (7, 15),
) -> dict:
    """核验金标引文在系统实际读取的整章文件（归一化软连字符与版次异文后）中是否 100% 可达（M13）。"""
    corpus = " ".join(
        _norm_space(inputs.chapter_markdown(ch).read_text(encoding="utf-8-sig"))
        for ch in chapters
    )
    unreachable: list[str] = []
    checked = 0
    for q in quotes:
        qn = _norm_space(q)
        if not qn:
            continue
        checked += 1
        if qn not in corpus:
            unreachable.append(q)
    return {
        "checked": checked,
        "reachable": checked - len(unreachable),
        "unreachable_count": len(unreachable),
        "unreachable_quotes": unreachable,
    }


def _classify_unit(unit_text: str, win_norm: str, out_norm: str) -> str:
    """判定一个 chunk / text_unit 属于 'in'（纯窗口内）、'out'（纯窗口外）还是 'straddle'（跨界）。"""
    u = _norm_space(unit_text)
    if not u:
        return "out"
    if len(u) < 50:
        in_w = u in win_norm
        in_o = bool(out_norm) and (u in out_norm)
        if in_w and not in_o:
            return "in"
        if in_w and in_o:
            return "straddle"
        return "out"

    probe_len = min(80, max(25, len(u) // 6))
    n_interior = 6
    positions = [0, len(u) - probe_len]
    if len(u) > probe_len * 2:
        step = (len(u) - probe_len) / (n_interior + 1)
        for k in range(1, n_interior + 1):
            positions.append(int(round(k * step)))
    probes = [u[pos: pos + probe_len] for pos in sorted(set(positions)) if u[pos: pos + probe_len]]

    in_flags = [p in win_norm for p in probes]
    out_flags = [bool(out_norm) and (p in out_norm) for p in probes]
    if all(in_flags) and not any(out_flags):
        return "in"
    if any(in_flags):
        return "straddle"
    return "out"


def _open_run(run_dir: Path) -> run_bundle.RunBundle:
    """打开一轮的运行产物。连 entities.csv 都没有的目录不是一轮：报错并点名，不静默当成空产物。"""
    b = run_bundle.load_run_bundle(run_dir)
    if b is None:
        raise run_bundle.RunBundleError(f"{run_dir}：不是一轮 run 目录（没有 {run_bundle.ROUND_MARKER}）")
    return b


def summarize_external_expansion(b: run_bundle.RunBundle, scope_book_eids: set[str]) -> dict:
    """汇总有界外部扩展增量与可复现快照闭合度（支撑论文贡献三，不混入书内金标 FP）。"""
    ext_rels = [r for r in b.relations if r["relation_id"] in b.external_relation_ids]

    touching = 0
    backed = 0
    ungrounded = 0
    all_declared = set(b.entities)
    for r in ext_rels:
        rid = r["relation_id"]
        s_id, o_id = r["subject_id"], r["object_id"]
        if s_id in scope_book_eids or o_id in scope_book_eids:
            touching += 1
        if s_id not in all_declared or o_id not in all_declared:
            ungrounded += 1
        pids = run_bundle.split_ids(b.relation_meta.get(rid, {}).get("prov_ids"))
        if b.is_provenance_backed(rid, pids):
            backed += 1

    ext_rel_n = len(ext_rels)
    return {
        "external_entities_total": len(b.external_entity_ids),
        "external_relations_total": ext_rel_n,
        "external_relations_touching_window": touching,
        "external_provenance_records": len(b.provenance),
        "external_backed_relations": backed,
        "external_provenance_rate": (backed / ext_rel_n) if ext_rel_n else None,
        "external_ungrounded_endpoints": ungrounded,
        "external_ungrounded_endpoint_rate": (ungrounded / ext_rel_n) if ext_rel_n else None,
    }


def filter_book_run(run_dir: Path | str, *, include_external: bool = False) -> dict:
    """全章（未启用窗口裁剪）模式下的双视图分源过滤器。"""
    b = _open_run(Path(run_dir))
    if include_external:
        kept_eids = set(b.entities)
        kept_rels = list(b.relations)
    else:
        kept_eids = set(b.entities) - b.external_entity_ids
        kept_rels = [r for r in b.relations if r["relation_id"] not in b.external_relation_ids]
    ext_summary = summarize_external_expansion(b, scope_book_eids=kept_eids)
    return {
        "entities": {eid: b.entities[eid] for eid in sorted(kept_eids)},
        "relations": kept_rels,
        "entity_meta": {eid: b.entity_meta[eid] for eid in kept_eids if eid in b.entity_meta},
        "relation_meta": {r["relation_id"]: b.relation_meta[r["relation_id"]]
                          for r in kept_rels if r["relation_id"] in b.relation_meta},
        "mentions": [m for m in b.mentions if m.get("entity_id") in kept_eids],
        "external_expansion": ext_summary,
    }


def _provenance_problem_text(kind: str, obj_id: str, reason: str) -> str:
    label, table = ("实体", "entity_meta.csv") if kind == "entity" else ("关系", "relation_meta.csv")
    if reason == "no_meta_row":
        return f"{label} {obj_id} 在 {table} 没有行"
    return f"{label} {obj_id} 的 source_units 为空"


def _refuse_ours_without_provenance(run_dir: Path, b: run_bundle.RunBundle) -> None:
    """Ours-* 缺段落锚点即拒评。

    窗口归属按段原文判定，缺锚点的书内对象只能被整体丢弃，评分会静默偏低——“无证据”消融
    尤其容易被读成“段落也不用标”而把关系全部丢光，得出假的消融结论。与其静默算成 0，
    不如在这里报错并指向验收门禁。
    """
    found = b.missing_segment_provenance()
    if found:
        problems = [_provenance_problem_text(kind, obj_id, reason) for kind, obj_id, reason in found]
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
    straddle_policy: str = "grounded",
) -> dict:
    """将单个 run_dir 投影到 37 段金标窗口，默认剔除 origin=='external' 并单列扩展统计。

    `straddle_policy`（M21 显式跨界归属规则）：
    - `'grounded'`（默认主口径）：跨界来源单元（`straddle`）中的实体须名称/别名见于窗口文本才入窗，
      关系须两端实体入窗且支持单元在 `in` 或 `straddle` 内；
    - `'strict_in'`（保守下界）：跨界单元一律不计入，仅保留纯窗口内（`in`）来源单元支持的实体与关系；
    - `'inclusive'`（宽松上界）：跨界单元视同窗口内（`in`）整段计入。
    `membership["straddle_sensitivity"]` 自动记录三种规则下的窗口实体数与关系数供敏感性披露。
    """
    if straddle_policy not in ("grounded", "strict_in", "inclusive"):
        raise ValueError(
            f"未知 straddle_policy={straddle_policy!r}，须为 'grounded' / 'strict_in' / 'inclusive'"
        )
    run_dir = Path(run_dir)
    ctx = load_window_context(windows_dir, chapters=chapters)
    win_segs = ctx["segment_ids"]
    win_norm = ctx["win_norm_text"]
    out_norm = ctx["outside_norm_text"]

    b = _open_run(run_dir)
    entities, relations = b.entities, b.relations
    ent_meta, rel_meta = b.entity_meta, b.relation_meta
    mentions, source_units = b.mentions, b.source_units
    ext_eids, ext_rids = b.external_entity_ids, b.external_relation_ids
    cand_eids = set(entities) if include_external else (set(entities) - ext_eids)

    if run_bundle.is_ours_run(run_dir):
        _refuse_ours_without_provenance(run_dir, b)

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
        cand.extend(run_bundle.split_ids(meta_row.get("aliases", "")))
        return [x for x in cand if x]

    has_provenance = bool(source_units or mentions or any(
        str(m.get("source_units", "")).strip() for m in ent_meta.values()
    ))

    def _eval_under_policy(policy: str) -> tuple[set[str], list[dict], dict[str, int], str]:
        p_eids: set[str] = set()
        p_mode = "text_grounded"
        if has_provenance:
            p_mode = "unit_provenance"
            for eid in cand_eids:
                if eid in mention_win_eids:
                    p_eids.add(eid)
                    continue
                uids = run_bundle.split_ids(ent_meta.get(eid, {}).get("source_units", ""))
                if any(u in win_segs or unit_status.get(u) == "in" for u in uids):
                    p_eids.add(eid)
                elif any(unit_status.get(u) == "straddle" for u in uids):
                    if policy == "inclusive":
                        p_eids.add(eid)
                    elif policy == "grounded" and _appears_in_window(_ent_names(eid), win_norm):
                        p_eids.add(eid)
                elif not uids and not source_units:
                    if _appears_in_window(_ent_names(eid), win_norm):
                        p_eids.add(eid)
        else:
            for eid in cand_eids:
                if _appears_in_window(_ent_names(eid), win_norm):
                    p_eids.add(eid)

        allowed_rel_statuses = ("in",) if policy == "strict_in" else ("in", "straddle")
        p_rels: list[dict] = []
        p_drop = {"endpoint_outside": 0, "outside_window": 0, "no_provenance": 0}
        for r in relations:
            rid = r["relation_id"]
            if not include_external and rid in ext_rids:
                continue
            s_id, o_id = r["subject_id"], r["object_id"]
            if s_id not in p_eids or o_id not in p_eids:
                p_drop["endpoint_outside"] += 1
                continue
            if has_provenance and rel_meta:
                rm = rel_meta.get(rid)
                if rm is not None:
                    uids = run_bundle.split_ids(rm.get("source_units", ""))
                    if uids and any(u in win_segs or unit_status.get(u) in allowed_rel_statuses for u in uids):
                        p_rels.append(r)
                    else:
                        p_drop["outside_window" if uids else "no_provenance"] += 1
                    continue
            p_rels.append(r)
        return p_eids, p_rels, p_drop, p_mode

    kept_eids, kept_relations, dropped, mode = _eval_under_policy(straddle_policy)
    sensitivity: dict[str, dict[str, int]] = {}
    for pol in ("grounded", "strict_in", "inclusive"):
        if pol == straddle_policy:
            s_eids, s_rels = kept_eids, kept_relations
        else:
            s_eids, s_rels, _, _ = _eval_under_policy(pol)
        sensitivity[pol] = {
            "entities_in_window": len(s_eids),
            "relations_in_window": len(s_rels),
        }

    ext_summary = summarize_external_expansion(b, scope_book_eids=kept_eids)

    membership = {
        "mode": mode,
        "straddle_policy": straddle_policy,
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
        "straddle_sensitivity": sensitivity,
        "chapter_context": ctx.get("chapter_stats", {}),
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
