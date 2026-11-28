"""双通道预标注对齐、段落并集审定表与跨段共指预聚类（Schema v3，2026-11-24）：
- diff_audit：审计抽样表按行键逐字段比对；
- diff_windows：修复旧版按全局 mention_text 字典去重吞掉跨段/同段重复提及的缺陷：
  1. 严格限定在同一 segment_id 内比对：有 start_char/end_char 时按字符区间 IoU >= 0.5
     贪婪一对一最大重叠配对；无偏移时按同段归一化表面词逐次一对一配对；
  2. statements 在同一 segment_id 内经两侧已对齐组号/首提及归一后比对，对称谓词忽略主宾顺序；
  3. 同步产出：
     - disputes-windows-{mentions,statements}.csv（单侧独有或类型冲突队列）
     - review-windows-{mentions,statements}.csv（按段序+偏移排序的完整双通道并集审定底表）
     - cluster-draft.csv（跨段同指实体簇预合并草案 G0001…，消解子串简称膨胀）
     - review-windows.md（若传入 windows_csv，生成顺读式段落对照审定稿）
"""
from __future__ import annotations

import csv
import re
import unicodedata
from collections import defaultdict
from pathlib import Path

from experiments.expkit.match.predicates import symmetric_predicates

CONFIGS = Path(__file__).resolve().parents[2] / "configs"
WINDOW_LAYERS = ("mentions", "statements")
_HONORIFICS_RE = re.compile(
    r"^(?:the|a|an|don|donna|cardinal|pope|saint|st\.?|san|santa|monsignor|marchese|count|conte|prince|duke|signor|abate|padre|fra)\s+",
    re.IGNORECASE,
)


def _norm(s) -> str:
    return " ".join(unicodedata.normalize("NFKC", str(s or "")).casefold().split())


def _possessive_clean(s: str) -> str:
    s = _norm(s)
    for suf in ("'s", "\u2019s"):
        if s.endswith(suf):
            s = s[:-len(suf)].strip()
    return s


def _core_entity_key(s: str) -> str:
    s = _possessive_clean(s)
    prev = None
    while s and s != prev:
        prev = s
        s = _HONORIFICS_RE.sub("", s).strip()
    return s


def _read(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _write(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def diff_audit(a_csv, b_csv, key, fields, layer, out_dir) -> dict:
    """审计抽样表双模型对齐：merged 一致项草稿 + 带原文上下文与人工裁决列的分歧优先队列。"""
    a_csv, b_csv, out_dir = Path(a_csv), Path(b_csv), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    a_rows = _read(a_csv)
    b_rows = _read(b_csv)
    b_by_key = {r[key]: r for r in b_rows}
    base_cols = list((a_rows or b_rows)[0].keys()) if (a_rows or b_rows) else [key]
    ctx_cols = [c for c in base_cols if c != key and c not in fields]

    merged_rows, dispute_rows = [], []
    agreed = disputed = 0
    seen_b = set()
    for row in a_rows:
        k = row[key]
        seen_b.add(k)
        other = b_by_key.get(k)
        if other is None:
            differing = ["missing_side_b"]
        else:
            differing = [f for f in fields if (row.get(f) or "") != (other.get(f) or "")]
        out = dict(row)
        if not differing:
            out["disagree_fields"] = ""
            agreed += 1
        else:
            for f in differing:
                if f in out:
                    out[f] = ""
            out["disagree_fields"] = ",".join(differing)
            disputed += 1
            diff_set = set(differing)
            dispute_rows.append({
                key: k,
                "differing_fields": ",".join(differing),
                **{c: row.get(c, "") for c in ctx_cols},
                **{f"a_{f}": row.get(f, "") for f in fields},
                **{f"b_{f}": (other or {}).get(f, "") for f in fields},
                # 双侧已一致的字段自动预填进 human_<f>，人工只需补填分歧字段
                **{
                    f"human_{f}": ("" if (f in diff_set or "missing_side_b" in diff_set) else row.get(f, ""))
                    for f in fields
                },
            })
        merged_rows.append(out)
    for k, other in b_by_key.items():
        if k not in seen_b:
            disputed += 1
            dispute_rows.append({
                key: k,
                "differing_fields": "missing_side_a",
                **{c: other.get(c, "") for c in ctx_cols},
                **{f"a_{f}": "" for f in fields},
                **{f"b_{f}": other.get(f, "") for f in fields},
                **{f"human_{f}": "" for f in fields},
            })

    _write(out_dir / f"merged-{layer}.csv", base_cols + ["disagree_fields"], merged_rows)
    _write(
        out_dir / f"disputes-{layer}.csv",
        [key, "differing_fields"]
        + ctx_cols
        + [f"a_{f}" for f in fields]
        + [f"b_{f}" for f in fields]
        + [f"human_{f}" for f in fields],
        dispute_rows,
    )
    total = agreed + disputed
    return {"agreed": agreed, "disputed": disputed,
            "disagreement_rate": round(disputed / total, 6) if total else None}


def apply_audit_adjudication(
    audit_dir: Path | str,
    synth_dir: Path | str,
    out_dir: Path | str,
    *,
    layers_cfg_path: Path | str | None = None,
    strict: bool = True,
) -> dict[str, dict]:
    """将 E2 五层审计的双模型一致项（merged-<layer>.csv）与人工分歧裁决（disputes-<layer>.csv）
    合并回写为可供 `scoring.audit_score` 直接读取的标准审计表目录。
    """
    import json
    import shutil
    from experiments.expkit.synth import preannotate

    adir, sdir, odir = Path(audit_dir), Path(synth_dir), Path(out_dir)
    odir.mkdir(parents=True, exist_ok=True)
    lcfg_file = Path(layers_cfg_path) if layers_cfg_path else (CONFIGS / "layers.json")
    layers_cfg = json.loads(lcfg_file.read_text(encoding="utf-8"))["layers"]
    enums_all = preannotate._enums()

    # 若输出到独立目录，同步拷贝 _meta.json 保证 audit_score 母体同源校验通过
    meta_src = adir / "_meta.json"
    meta_dst = odir / "_meta.json"
    if meta_src.is_file() and meta_src.resolve() != meta_dst.resolve():
        shutil.copy2(meta_src, meta_dst)

    summary: dict[str, dict] = {}
    for layer in ("entities", "statements", "relations", "decisions", "fields"):
        src_csv = adir / f"{layer}.csv"
        merged_csv = sdir / f"merged-{layer}.csv"
        disputes_csv = sdir / f"disputes-{layer}.csv"
        if not src_csv.is_file() or not merged_csv.is_file():
            continue
        key = layers_cfg[layer]["id"]
        layer_enums = enums_all[layer]
        controlled_fields = preannotate.diff_fields(layer)

        orig_rows = _read(src_csv)
        orig_cols = list(orig_rows[0].keys()) if orig_rows else [key]
        out_cols = orig_cols + [f for f in layer_enums if f not in orig_cols]

        merged_by_k = {r[key]: r for r in _read(merged_csv)}
        disputes_by_k = {r[key]: r for r in _read(disputes_csv)} if disputes_csv.is_file() else {}

        out_rows: list[dict] = []
        n_agreed = 0
        n_adjudicated = 0
        n_pending = 0
        for row_idx, r in enumerate(orig_rows, start=2):
            k = r[key]
            mrow = merged_by_k.get(k)
            if mrow is None:
                raise ValueError(f"{merged_csv}: 缺少原审计表主键 {key}={k!r}")
            out_r = dict(r)
            disagree_raw = str(mrow.get("disagree_fields") or "").strip()
            if not disagree_raw and k not in disputes_by_k:
                for f in layer_enums:
                    if f in mrow:
                        out_r[f] = mrow[f]
                n_agreed += 1
            else:
                drow = disputes_by_k.get(k, {})
                row_complete = True
                for f, allowed in layer_enums.items():
                    h_val = str(
                        drow.get(f"human_{f}")
                        if f"human_{f}" in drow
                        else drow.get(f, "")
                    ).strip()
                    val = h_val if h_val != "" else str(mrow.get(f, "") or "").strip()
                    if f in controlled_fields:
                        if val not in allowed:
                            row_complete = False
                            if strict:
                                raise ValueError(
                                    f"E2 审计分歧表存在未裁决或取值非法行：{disputes_csv} "
                                    f"主键 {key}={k!r} 字段 human_{f}={val!r}（合法值：{allowed}）"
                                )
                    out_r[f] = val
                if row_complete:
                    n_adjudicated += 1
                else:
                    n_pending += 1
            out_rows.append(out_r)

        _write(odir / f"{layer}.csv", out_cols, out_rows)
        summary[layer] = {
            "total": len(out_rows),
            "agreed_auto": n_agreed,
            "disputes_adjudicated": n_adjudicated,
            "disputes_pending": n_pending,
        }
    return summary


def _parse_offsets(row: dict) -> tuple[int, int] | None:
    try:
        s = int(row.get("start_char", ""))
        e = int(row.get("end_char", ""))
        if 0 <= s < e:
            return (s, e)
    except (TypeError, ValueError):
        pass
    return None


def _span_iou(a: tuple[int, int], b: tuple[int, int]) -> float:
    inter = max(0, min(a[1], b[1]) - max(a[0], b[0]))
    if inter == 0:
        return 0.0
    union = (a[1] - a[0]) + (b[1] - b[0]) - inter
    return inter / union if union > 0 else 0.0


def _pair_segment_mentions(a_seg: list[dict], b_seg: list[dict]) -> tuple[list[tuple[dict, dict]], list[dict], list[dict]]:
    """在同一 segment_id 内一对一配对两侧 mentions（决不跨段覆盖，也不吞同段重复词）。"""
    used_a: set[int] = set()
    used_b: set[int] = set()
    pairs: list[tuple[dict, dict]] = []

    # 1. 双侧均有字符偏移时：按 IoU >= 0.5 贪婪高分优先配对
    candidates: list[tuple[float, int, int]] = []
    for ia, ra in enumerate(a_seg):
        oa = _parse_offsets(ra)
        if oa is None:
            continue
        for ib, rb in enumerate(b_seg):
            ob = _parse_offsets(rb)
            if ob is None:
                continue
            iou = _span_iou(oa, ob)
            if iou >= 0.5:
                candidates.append((iou, -ia, -ib))
    candidates.sort(reverse=True)
    for _, neg_ia, neg_ib in candidates:
        ia, ib = -neg_ia, -neg_ib
        if ia not in used_a and ib not in used_b:
            used_a.add(ia)
            used_b.add(ib)
            pairs.append((a_seg[ia], b_seg[ib]))

    # 2. 未带偏移（或一侧未接地）的剩余项：在同段内按归一化表面形式逐次一对一配对
    b_by_text: dict[str, list[int]] = defaultdict(list)
    for ib, rb in enumerate(b_seg):
        if ib not in used_b:
            b_by_text[_norm(rb.get("mention_text", ""))].append(ib)
    for ia, ra in enumerate(a_seg):
        if ia in used_a:
            continue
        # 若双侧都有合法偏移但上一步 IoU < 0.5（说明指向同段不同位置），严禁合并成一条！
        oa = _parse_offsets(ra)
        norm_t = _norm(ra.get("mention_text", ""))
        for ib in list(b_by_text.get(norm_t, [])):
            if ib in used_b:
                continue
            ob = _parse_offsets(b_seg[ib])
            if oa is not None and ob is not None:
                continue
            used_a.add(ia)
            used_b.add(ib)
            pairs.append((ra, b_seg[ib]))
            break

    only_a = [r for i, r in enumerate(a_seg) if i not in used_a]
    only_b = [r for i, r in enumerate(b_seg) if i not in used_b]
    return pairs, only_a, only_b


def _seg_group_canon(mentions_rows: list[dict]) -> dict[tuple[str, str], str]:
    """(segment_id, entity_group) → 该段该组首个 mention 的规范化表面形式。"""
    canon: dict[tuple[str, str], str] = {}
    for r in mentions_rows:
        seg = str(r.get("segment_id", ""))
        g = str(r.get("entity_group", ""))
        if seg and g and (seg, g) not in canon:
            canon[(seg, g)] = _possessive_clean(r.get("mention_text", ""))
    return canon


def _build_cluster_draft(union_mentions: list[dict]) -> list[dict]:
    """将窗口内各段局部组预聚类为跨段候选实体簇 G0001…（供 Stage2-Gold 人工快速确认）。"""
    # 先聚合每个段内局部组 (segment_id, side_group_key)
    local_groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for m in union_mentions:
        seg = str(m.get("segment_id", ""))
        grp = str(m.get("entity_group") or m.get("a_group") or m.get("b_group") or m.get("mention_text", ""))
        local_groups[(seg, grp)].append(m)

    clusters: list[dict] = []
    for (seg, grp), items in local_groups.items():
        mtypes = [str(it.get("mention_type", "")).strip() for it in items if str(it.get("mention_type", "")).strip()]
        mtype = mtypes[0] if mtypes else "other"
        surfaces = []
        for it in items:
            sf = str(it.get("mention_text", "")).strip()
            if sf and sf not in surfaces:
                surfaces.append(sf)
        core_forms = {_core_entity_key(sf) for sf in surfaces if _core_entity_key(sf)}

        # 寻找可合并的既有全局簇：同类型（或一侧为空/other）且核心词完全重合，或同为 person 且单姓精确匹配唯一全名尾词
        matched_cluster = None
        for cl in clusters:
            if cl["type"] != mtype and "other" not in (cl["type"], mtype):
                continue
            if core_forms & cl["core_forms"]:
                matched_cluster = cl
                break
            if mtype == "person":
                # 如 "Ruffo" 合并入已出现的 "Don Antonio Ruffo"（尾姓一致）
                surnames_cl = {cf.split()[-1] for cf in cl["core_forms"] if len(cf.split()) >= 2}
                surnames_new = {cf.split()[-1] for cf in core_forms if len(cf.split()) >= 2}
                single_new = {cf for cf in core_forms if len(cf.split()) == 1 and len(cf) >= 4}
                single_cl = {cf for cf in cl["core_forms"] if len(cf.split()) == 1 and len(cf) >= 4}
                if (single_new & surnames_cl) or (single_cl & surnames_new):
                    matched_cluster = cl
                    break

        if matched_cluster is None:
            clusters.append({
                "gold_id": f"G{len(clusters) + 1:04d}",
                "type": mtype,
                "surfaces": list(surfaces),
                "core_forms": set(core_forms),
                "segments": [seg],
                "local_refs": [f"{seg}:{grp}"],
            })
        else:
            for sf in surfaces:
                if sf not in matched_cluster["surfaces"]:
                    matched_cluster["surfaces"].append(sf)
            matched_cluster["core_forms"].update(core_forms)
            if seg not in matched_cluster["segments"]:
                matched_cluster["segments"].append(seg)
            ref = f"{seg}:{grp}"
            if ref not in matched_cluster["local_refs"]:
                matched_cluster["local_refs"].append(ref)

    out_rows = []
    for cl in clusters:
        # 选最长且非所有格的表述作为默认规范名
        clean_candidates = [
            sf[:-2] if sf.endswith(("'s", "\u2019s")) else sf
            for sf in cl["surfaces"]
        ]
        canonical = max(clean_candidates, key=lambda x: (len(x.split()), len(x))) if clean_candidates else ""
        out_rows.append({
            "gold_id": cl["gold_id"],
            "canonical_name": canonical,
            "type": cl["type"],
            "aliases_in_window": "; ".join(cl["surfaces"]),
            "segment_ids": ";".join(cl["segments"]),
            "local_group_refs": ";".join(cl["local_refs"]),
            "human_merge_into": "",
            "human_type_override": "",
        })
    return out_rows


def _statement_sig(row: dict, seg_canon: dict[tuple[str, str], str], sym_preds: set[str]) -> tuple:
    seg = str(row.get("segment_id", ""))

    def resolve_ep(v: str) -> str:
        v = str(v or "")
        return seg_canon.get((seg, v), _possessive_clean(v))

    s_val = resolve_ep(row.get("subj", ""))
    o_val = resolve_ep(row.get("obj", ""))
    p = str(row.get("pred", "") or "")
    pred_part = p if (p and p != "unmapped") else "free:" + _norm(row.get("pred_free", ""))
    pol = str(row.get("polarity", "affirmed") or "affirmed")
    if p in sym_preds:
        ep_a, ep_b = sorted((s_val, o_val))
        return (seg, ep_a, pred_part, ep_b, pol)
    return (seg, s_val, pred_part, o_val, pol)


def diff_windows(a_dir, b_dir, out_dir, windows_csv: Path | str | None = None) -> dict[str, dict]:
    """原文窗口双通道同段对齐 + 段落并集审定表 + 跨段共指草案生成。"""
    a_dir, b_dir, out_dir = Path(a_dir), Path(b_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pred_json = CONFIGS / "predicates.json"
    sym_preds = symmetric_predicates(pred_json) if pred_json.exists() else set()

    a_m = _read(a_dir / "mentions.csv") if (a_dir / "mentions.csv").exists() else []
    b_m = _read(b_dir / "mentions.csv") if (b_dir / "mentions.csv").exists() else []
    a_s = _read(a_dir / "statements.csv") if (a_dir / "statements.csv").exists() else []
    b_s = _read(b_dir / "statements.csv") if (b_dir / "statements.csv").exists() else []

    res: dict[str, dict] = {}

    # --- 1. Mentions 层同段一对一配对 ---
    if not a_m and not b_m:
        res["mentions"] = {"agreed": 0, "only_a": 0, "only_b": 0, "disagreement_rate": None}
        review_mentions: list[dict] = []
    else:
        segs_m: list[str] = []
        a_by_seg: dict[str, list[dict]] = defaultdict(list)
        b_by_seg: dict[str, list[dict]] = defaultdict(list)
        for r in a_m:
            s = r.get("segment_id", "")
            if s not in segs_m:
                segs_m.append(s)
            a_by_seg[s].append(r)
        for r in b_m:
            s = r.get("segment_id", "")
            if s not in segs_m:
                segs_m.append(s)
            b_by_seg[s].append(r)

        m_agreed = 0
        m_disputes: list[dict] = []
        review_mentions = []
        base_m_cols = list((a_m or b_m)[0].keys())

        # 建立同段组号桥接：若 b 的 E_k 与 a 的 E_j 配对，供 statements 对齐及并集组号消歧使用
        b_to_a_group_text: dict[tuple[str, str], str] = {}
        b_to_a_group_id: dict[tuple[str, str], str] = {}

        for seg in segs_m:
            pairs, oa_list, ob_list = _pair_segment_mentions(a_by_seg[seg], b_by_seg[seg])
            seg_items: list[tuple[int, dict]] = []
            for ra, rb in pairs:
                m_agreed += 1
                ag = str(ra.get("entity_group", ""))
                bg = str(rb.get("entity_group", ""))
                if bg and (seg, bg) not in b_to_a_group_text:
                    b_to_a_group_text[(seg, bg)] = _possessive_clean(ra.get("mention_text", ""))
                if bg and ag and (seg, bg) not in b_to_a_group_id:
                    b_to_a_group_id[(seg, bg)] = ag
                t_same = (ra.get("mention_type", "") == rb.get("mention_type", ""))
                status = "agreed" if t_same else "type_mismatch"
                merged_item = {
                    **ra,
                    "consensus_status": status,
                    "b_mention_text": rb.get("mention_text", ""),
                    "b_mention_type": rb.get("mention_type", ""),
                    "human_action": "keep" if t_same else "",
                }
                pos = int(ra["start_char"]) if str(ra.get("start_char", "")).isdigit() else 10**9
                seg_items.append((pos, merged_item))
            for ra in oa_list:
                m_disputes.append({**ra, "side": "a"})
                pos = int(ra["start_char"]) if str(ra.get("start_char", "")).isdigit() else 10**9
                seg_items.append((pos, {
                    **ra, "consensus_status": "only_a",
                    "b_mention_text": "", "b_mention_type": "", "human_action": "",
                }))
            for rb in ob_list:
                m_disputes.append({**rb, "side": "b"})
                pos = int(rb["start_char"]) if str(rb.get("start_char", "")).isdigit() else 10**9
                bg = str(rb.get("entity_group", "")).strip()
                # 防止 b 侧独立的 E1..En 与同段 a 侧的 E1..En 在并集表与预聚类中撞号混淆
                remapped_bg = b_to_a_group_id.get((seg, bg), f"B_{bg}" if bg else "")
                seg_items.append((pos, {
                    **rb,
                    "entity_group": remapped_bg,
                    "consensus_status": "only_b",
                    "b_mention_text": rb.get("mention_text", ""),
                    "b_mention_type": rb.get("mention_type", ""),
                    "human_action": "",
                }))
            seg_items.sort(key=lambda x: x[0])
            review_mentions.extend(it for _, it in seg_items)

        only_a_n = sum(1 for x in m_disputes if x["side"] == "a")
        only_b_n = sum(1 for x in m_disputes if x["side"] == "b")
        total_m = m_agreed + only_a_n + only_b_n
        merged_m = [
            {k: r[k] for k in base_m_cols} | {"disagree_fields": ""}
            for r in review_mentions if r.get("consensus_status") == "agreed"
        ]
        _write(out_dir / "merged-windows-mentions.csv", base_m_cols + ["disagree_fields"], merged_m)
        _write(out_dir / "disputes-windows-mentions.csv", base_m_cols + ["side"], m_disputes)
        _write(
            out_dir / "review-windows-mentions.csv",
            base_m_cols + ["consensus_status", "b_mention_text", "b_mention_type", "human_action"],
            review_mentions,
        )
        _write(
            out_dir / "cluster-draft.csv",
            [
                "gold_id", "canonical_name", "type", "aliases_in_window",
                "segment_ids", "local_group_refs", "human_merge_into", "human_type_override",
            ],
            _build_cluster_draft(review_mentions),
        )
        res["mentions"] = {
            "agreed": m_agreed,
            "only_a": only_a_n,
            "only_b": only_b_n,
            "disagreement_rate": round((only_a_n + only_b_n) / total_m, 6) if total_m else None,
        }

    # --- 2. Statements 层同段一对一配对 ---
    if not a_s and not b_s:
        res["statements"] = {"agreed": 0, "only_a": 0, "only_b": 0, "disagreement_rate": None}
        review_statements: list[dict] = []
    else:
        canon_a = _seg_group_canon(a_m)
        canon_b = _seg_group_canon(b_m)
        # 若 b 某组在 mentions 配对中与 a 对齐（例如 a 写 "Don Antonio Ruffo"、b 首提及写 "Ruffo"），桥接到同一锚名
        if "mentions" in res and (a_m or b_m):
            for k, v in b_to_a_group_text.items():
                canon_b[k] = v

        b_buckets: dict[tuple, list[int]] = defaultdict(list)
        for ib, rb in enumerate(b_s):
            b_buckets[_statement_sig(rb, canon_b, sym_preds)].append(ib)

        used_b_s: set[int] = set()
        s_agreed = 0
        s_disputes: list[dict] = []
        review_statements = []
        base_s_cols = list((a_s or b_s)[0].keys())

        for ra in a_s:
            sig = _statement_sig(ra, canon_a, sym_preds)
            matched_ib = None
            for ib in b_buckets.get(sig, []):
                if ib not in used_b_s:
                    matched_ib = ib
                    break
            if matched_ib is not None:
                used_b_s.add(matched_ib)
                s_agreed += 1
                review_statements.append({**ra, "consensus_status": "agreed", "human_action": "keep"})
            else:
                s_disputes.append({**ra, "side": "a"})
                review_statements.append({**ra, "consensus_status": "only_a", "human_action": ""})

        for ib, rb in enumerate(b_s):
            if ib not in used_b_s:
                s_disputes.append({**rb, "side": "b"})
                seg_b = str(rb.get("segment_id", ""))
                rev_rb = dict(rb)
                if "mentions" in res and (a_m or b_m):
                    for ep_col in ("subj", "obj"):
                        val = str(rev_rb.get(ep_col, "")).strip()
                        if re.fullmatch(r"E\d+", val):
                            rev_rb[ep_col] = b_to_a_group_id.get((seg_b, val), f"B_{val}")
                review_statements.append({**rev_rb, "consensus_status": "only_b", "human_action": ""})

        only_a_s = sum(1 for x in s_disputes if x["side"] == "a")
        only_b_s = sum(1 for x in s_disputes if x["side"] == "b")
        total_s = s_agreed + only_a_s + only_b_s
        merged_s = [
            {k: r[k] for k in base_s_cols} | {"disagree_fields": ""}
            for r in review_statements if r.get("consensus_status") == "agreed"
        ]
        _write(out_dir / "merged-windows-statements.csv", base_s_cols + ["disagree_fields"], merged_s)
        _write(out_dir / "disputes-windows-statements.csv", base_s_cols + ["side"], s_disputes)
        _write(
            out_dir / "review-windows-statements.csv",
            base_s_cols + ["consensus_status", "human_action"],
            review_statements,
        )
        res["statements"] = {
            "agreed": s_agreed,
            "only_a": only_a_s,
            "only_b": only_b_s,
            "disagreement_rate": round((only_a_s + only_b_s) / total_s, 6) if total_s else None,
        }

    # --- 3. 顺读式段落审定工作簿（可选，当提供原文窗口 CSV 时生成） ---
    if windows_csv is not None and Path(windows_csv).exists():
        win_rows = _read(Path(windows_csv))
        md_lines = ["# 窗口金标逐段并集审定工作台（Schema v3）\n"]
        m_by_seg_rev: dict[str, list[dict]] = defaultdict(list)
        s_by_seg_rev: dict[str, list[dict]] = defaultdict(list)
        for r in review_mentions:
            m_by_seg_rev[r.get("segment_id", "")].append(r)
        for r in review_statements:
            s_by_seg_rev[r.get("segment_id", "")].append(r)
        for idx, w in enumerate(win_rows, 1):
            sid = w["segment_id"]
            md_lines.append(f"## [{idx}/{len(win_rows)}] `{sid}`\n")
            md_lines.append("```text\n" + str(w.get("text", "")).strip() + "\n```\n")
            md_lines.append("### 候选提及（Mentions）")
            for m in m_by_seg_rev.get(sid, []):
                md_lines.append(
                    f"- `[{m['consensus_status']}]` **{m.get('mention_text', '')}** "
                    f"(`{m.get('mention_type', '')}`, group=`{m.get('entity_group', '')}`, "
                    f"chars=`{m.get('start_char', '')}:{m.get('end_char', '')}`)"
                )
            md_lines.append("\n### 候选断言（Statements）")
            for s in s_by_seg_rev.get(sid, []):
                pred_disp = s.get("pred") if s.get("pred") != "unmapped" else f"unmapped({s.get('pred_free', '')})"
                md_lines.append(
                    f"- `[{s['consensus_status']}]` `{s.get('subj', '')}` —**{pred_disp}**→ `{s.get('obj', '')}` "
                    f"| quote: _{s.get('text', '')}_"
                )
            md_lines.append("\n---\n")
        (out_dir / "review-windows.md").write_text("\n".join(md_lines), encoding="utf-8")

    return res
