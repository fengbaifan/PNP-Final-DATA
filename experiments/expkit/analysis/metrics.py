"""规则层指标：实体、关系、证据、幻觉（spec §5.4）。全部纯函数。

实体与端点对的匹配结果各只有一份定义（`entity_outcomes`、`match_endpoint_pairs`）：这里的计分取各结果清单的长度，
论文表的段级分解（`scoring/report_tables.py`）拿同一份清单往窗口段上摊，两边不会各算各的。
"""
from __future__ import annotations


def entity_outcomes(gold: dict, sys_entities: dict, matches: list[dict]) -> dict:
    """实体严格口径的逐条结果：每个金标实体、每个系统实体各落在恰好一个清单里。

    strict      配对成立且类型一致
    type_error  配对成立但类型不符（严格口径里同时算作一个假阳性与一个漏报）
    missed      没配上的金标实体（gold_id）
    spurious    没配上的系统实体（entity_id）
    """
    strict: list[dict] = []
    type_error: list[dict] = []
    for m in matches:
        same_type = gold[m["gold_id"]]["type"] == sys_entities[m["sys_id"]]["type"]
        (strict if same_type else type_error).append(m)
    matched_gold = {m["gold_id"] for m in matches}
    matched_sys = {m["sys_id"] for m in matches}
    return {
        "strict": strict,
        "type_error": type_error,
        "missed": [gid for gid in gold if gid not in matched_gold],
        "spurious": [sid for sid in sys_entities if sid not in matched_sys],
    }


def score_entities(gold: dict, sys_entities: dict, matches: list[dict]) -> dict:
    """TP 要求匹配成立且 gold/sys 类型一致。
    计数拆为互斥三桶：tp（配对且类型对）、type_errors（配对但类型错）、fp/fn（未配对纯误报/纯漏报），
    各桶的成员见 `entity_outcomes`；对账恒等式：tp + fp + type_errors = |sys|，tp + fn + type_errors = |gold|。
    严格精确率与严格召回率分母分别为 |sys|（= tp + fp + type_errors）与 |gold|（= tp + fn + type_errors），
    确保类型错误同时惩罚严格 P 与严格 R（防止从分母中扣掉 type_errors 导致错型越多 F1 越高的失真）。"""
    outcome = entity_outcomes(gold, sys_entities, matches)
    tp, type_errors = len(outcome["strict"]), len(outcome["type_error"])
    fp, fn = len(outcome["spurious"]), len(outcome["missed"])
    p_denom = tp + fp + type_errors
    r_denom = tp + fn + type_errors
    p = tp / p_denom if p_denom else 0.0
    r = tp / r_denom if r_denom else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    r_tp = len(matches)
    r_fp = max(0, len(sys_entities) - r_tp)
    r_fn = max(0, len(gold) - r_tp)
    r_p = r_tp / (r_tp + r_fp) if r_tp + r_fp else 0.0
    r_r = r_tp / (r_tp + r_fn) if r_tp + r_fn else 0.0
    r_f1 = 2 * r_p * r_r / (r_p + r_r) if r_p + r_r else 0.0
    return {
        "tp": tp, "fp": fp, "fn": fn, "type_errors": type_errors,
        "precision": p, "recall": r, "f1": f1,
        "relaxed": {
            "tp": r_tp, "fp": r_fp, "fn": r_fn,
            "precision": r_p, "recall": r_r, "f1": r_f1,
        },
    }


def aggregate_entity_scores(per_window_scores: list[dict]) -> dict:
    """6.D5 / M2 方案 B：按窗口一对一评测后微平均聚合实体计数与 P/R/F1。

    每个窗口内部满足 tp_w + fp_w + type_errors_w = |sys_w| 与 tp_w + fn_w + type_errors_w = |gold_w|，
    跨窗口求和后对账恒等式严格保持，严格 P/R 分母含 type_errors，同时允许全书归并后的单个 sys_id 在不同章窗口分别一对一命中。
    """
    tp = sum(int(s["tp"]) for s in per_window_scores)
    fp = sum(int(s["fp"]) for s in per_window_scores)
    fn = sum(int(s["fn"]) for s in per_window_scores)
    te = sum(int(s["type_errors"]) for s in per_window_scores)
    p_denom = tp + fp + te
    r_denom = tp + fn + te
    p = tp / p_denom if p_denom else 0.0
    r = tp / r_denom if r_denom else 0.0
    f1 = 2 * p * r / (p + r) if (p + r) else 0.0

    r_tp = sum(int(s["relaxed"]["tp"]) for s in per_window_scores)
    r_fp = sum(int(s["relaxed"]["fp"]) for s in per_window_scores)
    r_fn = sum(int(s["relaxed"]["fn"]) for s in per_window_scores)
    r_p = r_tp / (r_tp + r_fp) if (r_tp + r_fp) else 0.0
    r_r = r_tp / (r_tp + r_fn) if (r_tp + r_fn) else 0.0
    r_f1 = 2 * r_p * r_r / (r_p + r_r) if (r_p + r_r) else 0.0
    return {
        "tp": tp, "fp": fp, "fn": fn, "type_errors": te,
        "precision": p, "recall": r, "f1": f1,
        "relaxed": {
            "tp": r_tp, "fp": r_fp, "fn": r_fn,
            "precision": r_p, "recall": r_r, "f1": r_f1,
        },
    }


# 边界错误（合并/拆分）统计已移除（2026-11-27）。原因：管线在候选生成（每金标只取
# top-1）与一对一裁决（adjudicate_match_pairs）两处均不允许一对多，任何真实输入上
# merged/split 恒为 0，读到的 0 会被误认为"系统没有边界错误"。边界主张改由案例台账
# 承载。若日后恢复，口径与重启条件见 experiments/protocols/e1-entity-boundary-decomposition.md
# 的 §1.2（度定义）与 §0（恢复条件），切勿照旧桶名实现——merged 实际指系统"拆"。


def _compat(a: str, b: str, compat_classes: set[frozenset]) -> bool:
    if a == b:
        return True
    return any(a in cls and b in cls for cls in compat_classes)


def unordered_pair(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a <= b else (b, a)


def match_endpoint_pairs(gold_rels: list[dict], sys_rels: list[dict], g2s: dict) -> dict:
    """谓词无关的无向端点对配对的全部原始结果，主表指标 `endpoint_pair` 与段级分解共用这一份。

    金标关系、系统关系各按无向端点对 `{subj, obj}` 去重后一对一贪婪配对：系统关系按出现顺序，
    每个系统端点对至多配上一个金标端点对，每个金标端点对至多被配一次。各清单都按首次出现的顺序。

    gold_pairs              金标去重端点对
    aligned                 两端实体都已配对的金标端点对及其对应的系统端点对：(金标端点对, 系统端点对)
    sys_pairs               系统去重端点对
    matched                 配对成立的 (金标端点对, 系统端点对)
    unmatched_sys           没配上的系统端点对
    unmatched_gold          没配上的金标端点对（含两端实体未全部配对的）
    gold_relations_aligned  金标关系里两端实体都已配对的条数，按关系条计、不去重
    """
    gold_pairs: list[tuple[str, str]] = []
    aligned: list[tuple[tuple[str, str], tuple[str, str]]] = []
    seen_gold: set[tuple[str, str]] = set()
    gold_relations_aligned = 0
    for gr in gold_rels:
        subj_sys, obj_sys = g2s.get(gr["subj"]), g2s.get(gr["obj"])
        both_aligned = subj_sys is not None and obj_sys is not None
        if both_aligned:
            gold_relations_aligned += 1
        g_pair = unordered_pair(gr["subj"], gr["obj"])
        if g_pair in seen_gold:
            continue
        seen_gold.add(g_pair)
        gold_pairs.append(g_pair)
        if both_aligned:
            aligned.append((g_pair, unordered_pair(subj_sys, obj_sys)))

    sys_pairs: list[tuple[str, str]] = []
    matched: list[tuple[tuple[str, str], tuple[str, str]]] = []
    unmatched_sys: list[tuple[str, str]] = []
    taken = [False] * len(aligned)
    seen_sys: set[tuple[str, str]] = set()
    for sr in sys_rels:
        s_pair = unordered_pair(sr["subj"], sr["obj"])
        if s_pair in seen_sys:
            continue                                    # 同一对实体的多条边只算一对
        seen_sys.add(s_pair)
        sys_pairs.append(s_pair)
        idx = next((i for i, (_, g_sys_pair) in enumerate(aligned) if not taken[i] and g_sys_pair == s_pair), None)
        if idx is None:
            unmatched_sys.append(s_pair)
        else:
            taken[idx] = True
            matched.append(aligned[idx])

    matched_gold = {g_pair for g_pair, _ in matched}
    return {
        "gold_pairs": gold_pairs,
        "aligned": aligned,
        "sys_pairs": sys_pairs,
        "matched": matched,
        "unmatched_sys": unmatched_sys,
        "unmatched_gold": [g_pair for g_pair in gold_pairs if g_pair not in matched_gold],
        "gold_relations_aligned": gold_relations_aligned,
    }


def score_relations(
    gold_rels: list[dict],
    sys_rels: list[dict],
    g2s: dict,
    compat_classes: set[frozenset] | None = None,
    symmetric_preds: set[str] | None = None,
    *,
    controlled_preds: set[str] | None = None,
    schema_constrained: bool = True,
) -> dict:
    """关系轨多维解耦评分（2026-11-27 审查决策 6.D2 + M1）：

    1. 前置独立指标 `endpoint_alignment`（M1）：金标关系两端实体均获匹配的条数与比例，
       以及去重金标端点对的匹配比例——将"端点未匹配"显式剥离并前置披露。
    2. 主表指标 `endpoint_pair`（6.D2，全部系统可计分、谓词无关）：
       - 金标关系按无向端点对 `{subj, obj}` 去重（同一对实体的多条谓词边只算一对，兼容对称谓词、
         `GraphRAG`/`LightRAG` 无向边以及 `Onestep` 自由主动语态谓词）；
       - Precision 分母是系统在评测范围内去重后的无向端点对数（`sys_pairs_total`），P、R、F1 独立分列；
         关系条数与每对平均边数（`edges_per_pair`）只作描述，在结构属性栏披露；
       - 同时提供端到端召回 `recall`（分母=全部金标端点对）与条件召回 `recall_given_aligned`
         （分母=两端均已匹配的金标端点对）。
    3. 补充表指标 三元组 P/R/F1（`strict` / `lenient` 及 M1 条件分母版 `aligned_triplet`）：
       - 仅对接受受控词表契约的系统（`schema_constrained=True`，如 `Twostage`、`SingleShot-Contract`、`Ours-*`）计分；
       - 未使用受控词表的系统（`schema_constrained=False`，即 `Onestep`、`GraphRAG`、`LightRAG`）
         显式标 `triplet_applicable=False`，`strict` / `lenient` / `aligned_triplet` 置 `None`
         并附 `triplet_na_reason="n/a（未使用受控词表）"`，严禁把未告知词表的 0% 计作抽取准确率。
    4. 结构属性栏 `structural_validity`（6.D2，只解释不计分、不排序）：
       - 谓词词表覆盖率（`vocab_coverage_rate`）、不同谓词写法数（`unique_predicates`）、
         关系类型复用率（`predicate_reuse_ratio`）与字面 `unmapped` 占比（`literal_unmapped_rate`）。
    5. 附录诊断 `error_attribution`（6.D2 + M1 二分归因）：
       - 拆分金标未命中原因：端点未对齐（`endpoint_unaligned`）vs 两端已对齐但漏边（`missing_edge`）
         vs 有边但谓词/方向不符（`wrong_predicate_or_direction`，无词表系统置 `None`）。
    """
    compat_classes = compat_classes or set()
    symmetric_preds = symmetric_preds or set()

    def _prf(tp: int, gold_n: int) -> dict:
        p = tp / len(sys_rels) if sys_rels else 0.0
        r = tp / gold_n if gold_n else 0.0
        f1 = 2 * p * r / (p + r) if p + r else 0.0
        return {
            "tp": tp,
            "fp": len(sys_rels) - tp,
            "fn": gold_n - tp,
            "precision": p,
            "recall": r,
            "f1": f1,
        }

    def _is_sym_gold(gr: dict) -> bool:
        return bool(gr.get("symmetric")) or (gr["pred"] in symmetric_preds)

    def _canon_ep(s: str, o: str, is_sym: bool) -> tuple[str, str]:
        if is_sym and s > o:
            return (o, s)
        return (s, o)

    # ---- 1) 端点对去重与 M1 端点匹配前置统计（去重与配对见 match_endpoint_pairs） ----
    pairs = match_endpoint_pairs(gold_rels, sys_rels, g2s)
    gold_pairs_n = len(pairs["gold_pairs"])
    gold_pair_merged = len(gold_rels) - gold_pairs_n
    gold_rels_aligned_count = pairs["gold_relations_aligned"]
    aligned_pairs_n = len(pairs["aligned"])

    endpoint_alignment = {
        "gold_relations_total": len(gold_rels),
        "gold_relations_aligned": gold_rels_aligned_count,
        "gold_relations_unaligned": len(gold_rels) - gold_rels_aligned_count,
        "gold_relation_align_rate": (gold_rels_aligned_count / len(gold_rels)) if gold_rels else 0.0,
        "gold_unique_pairs_total": gold_pairs_n,
        "gold_unique_pairs_aligned": aligned_pairs_n,
        "gold_pair_align_rate": (aligned_pairs_n / gold_pairs_n) if gold_pairs_n else 0.0,
    }

    # ---- 2) 6.D2 主表：谓词无关无向端点对评分 ----
    pair_tp = len(pairs["matched"])
    # 精确率分母 = 系统去重后的无向端点对数：这一项测的是实体配对准不准，与一对实体上写了几条边无关；
    # 每对平均边数只作描述，由结构属性栏披露。
    sys_pairs_n = len(pairs["sys_pairs"])
    p_pair = pair_tp / sys_pairs_n if sys_pairs_n else 0.0
    r_pair = pair_tp / gold_pairs_n if gold_pairs_n else 0.0
    endpoint_pair_prf = {
        "tp": pair_tp,
        "fp": sys_pairs_n - pair_tp,
        "fn": gold_pairs_n - pair_tp,
        "precision": p_pair,
        "recall": r_pair,
        "f1": 2 * p_pair * r_pair / (p_pair + r_pair) if p_pair + r_pair else 0.0,
        "sys_pairs_total": sys_pairs_n,
        "sys_relations_total": len(sys_rels),
        "edges_per_pair": round(len(sys_rels) / sys_pairs_n, 4) if sys_pairs_n else None,
    }
    endpoint_pair_prf["gold_pairs_total"] = gold_pairs_n
    endpoint_pair_prf["gold_pair_merged"] = gold_pair_merged
    endpoint_pair_prf["aligned_pairs_total"] = aligned_pairs_n
    endpoint_pair_prf["fn_given_aligned"] = aligned_pairs_n - pair_tp
    endpoint_pair_prf["recall_given_aligned"] = (
        pair_tp / aligned_pairs_n if aligned_pairs_n else 0.0
    )

    # ---- 3) 三元组预备与一对一匹配（先在金标空间去重，确保 gold_n 恒定且不随系统 g2s 缩水） ----
    unique_gold_rels: list[dict] = []
    seen_gold_triplets: set[tuple[str, str, str, str]] = set()
    merged = 0
    for gr in gold_rels:
        g_sym = _is_sym_gold(gr)
        g_ep = _canon_ep(gr["subj"], gr["obj"], g_sym)
        g_dir = "<->" if g_sym else str(gr.get("dir", "->"))
        g_key = (g_ep[0], g_ep[1], gr["pred"], g_dir)
        if g_key in seen_gold_triplets:
            merged += 1
            continue
        seen_gold_triplets.add(g_key)
        unique_gold_rels.append(gr)

    gold_n = len(unique_gold_rels)
    aligned_gold_list: list[tuple[str, str, dict]] = []
    unmapped_n = 0
    for gr in unique_gold_rels:
        s_m, o_m = g2s.get(gr["subj"]), g2s.get(gr["obj"])
        if s_m is None or o_m is None:
            unmapped_n += 1
        else:
            aligned_gold_list.append((s_m, o_m, gr))
    aligned_gold_triplets_n = len(aligned_gold_list)

    strict_used: set[int] = set()
    strict_tp = 0
    for sr in sys_rels:
        sr_sym = sr["pred"] in symmetric_preds
        sr_undir = bool(sr.get("undirected"))
        for idx, (s_m, o_m, gr) in enumerate(aligned_gold_list):
            if idx in strict_used or sr["pred"] != gr["pred"]:
                continue
            is_sym = sr_sym or _is_sym_gold(gr)
            if is_sym:
                if unordered_pair(sr["subj"], sr["obj"]) != unordered_pair(s_m, o_m):
                    continue
            else:
                if sr_undir:
                    continue
                if (sr["subj"], sr["obj"]) != (s_m, o_m):
                    continue
                if sr.get("dir", "->") != gr.get("dir", "->"):
                    continue
            strict_used.add(idx)
            strict_tp += 1
            break

    lenient_used: set[int] = set()
    lenient_tp = 0
    for sr in sys_rels:
        sr_undir = bool(sr.get("undirected")) or (sr["pred"] in symmetric_preds)
        for idx, (s_m, o_m, gr) in enumerate(aligned_gold_list):
            if idx in lenient_used:
                continue
            gr_sym = _is_sym_gold(gr)
            if sr_undir or gr_sym:
                ep_ok = unordered_pair(sr["subj"], sr["obj"]) == unordered_pair(s_m, o_m)
                dir_ok = True
            else:
                ep_ok = (sr["subj"], sr["obj"]) == (s_m, o_m)
                dir_ok = sr.get("dir", "->") == gr.get("dir", "->")
            if not ep_ok or not dir_ok:
                continue
            if sr["pred"] == gr["pred"] or _compat(sr["pred"], gr["pred"], compat_classes):
                lenient_tp += 1
                lenient_used.add(idx)
                break

    # ---- 4) 6.D2 结构有效性属性栏（只解释不计分） ----
    raw_preds = [str(sr.get("pred") or "").strip() for sr in sys_rels]
    non_empty_preds = [p for p in raw_preds if p]
    unique_pred_n = len(set(non_empty_preds))
    reuse_ratio = round(len(sys_rels) / unique_pred_n, 4) if unique_pred_n else None
    unmapped_lit_n = sum(1 for p in non_empty_preds if p == "unmapped")
    in_vocab_n = (
        sum(1 for p in non_empty_preds if p in controlled_preds)
        if controlled_preds is not None else None
    )
    vocab_cov = (
        (in_vocab_n / len(sys_rels) if sys_rels else 0.0)
        if in_vocab_n is not None else None
    )
    structural_validity = {
        "schema_status": "controlled_schema" if schema_constrained else "n/a（未使用受控词表）",
        "total_relations": len(sys_rels),
        "unique_predicates": unique_pred_n,
        "predicate_reuse_ratio": reuse_ratio,
        "in_vocab_count": in_vocab_n,
        "vocab_coverage_rate": vocab_cov,
        "literal_unmapped_count": unmapped_lit_n,
        "literal_unmapped_rate": (unmapped_lit_n / len(sys_rels)) if sys_rels else 0.0,
    }

    # ---- 5) 6.D2 + M1 附录二分归因 ----
    sys_undir_pairs = {unordered_pair(sr["subj"], sr["obj"]) for sr in sys_rels}
    has_edge_n = sum(
        1 for s_m, o_m, _ in aligned_gold_list
        if unordered_pair(s_m, o_m) in sys_undir_pairs
    )
    missing_edge_n = aligned_gold_triplets_n - has_edge_n
    if schema_constrained:
        matched_strict_n = len(strict_used)
        matched_lenient_only_n = sum(
            1 for idx in range(aligned_gold_triplets_n)
            if idx not in strict_used and idx in lenient_used
        )
        wrong_pred_or_dir_n = sum(
            1 for idx, (s_m, o_m, _) in enumerate(aligned_gold_list)
            if idx not in strict_used
            and idx not in lenient_used
            and unordered_pair(s_m, o_m) in sys_undir_pairs
        )
        error_attribution = {
            "endpoint_unaligned": unmapped_n,
            "aligned_triplets_total": aligned_gold_triplets_n,
            "matched_strict": matched_strict_n,
            "matched_lenient_only": matched_lenient_only_n,
            "wrong_predicate_or_direction": wrong_pred_or_dir_n,
            "missing_edge": missing_edge_n,
        }
        out_strict: dict | None = _prf(strict_tp, gold_n)
        out_lenient: dict | None = _prf(lenient_tp, gold_n)
        aligned_triplet: dict | None = {
            "strict": _prf(strict_tp, aligned_gold_triplets_n),
            "lenient": _prf(lenient_tp, aligned_gold_triplets_n),
            "aligned_gold_triplets": aligned_gold_triplets_n,
            "unaligned_gold_relations": unmapped_n,
        }
        na_reason = None
    else:
        error_attribution = {
            "endpoint_unaligned": unmapped_n,
            "aligned_triplets_total": aligned_gold_triplets_n,
            "has_endpoint_edge": has_edge_n,
            "missing_edge": missing_edge_n,
            "wrong_predicate_or_direction": None,
        }
        out_strict = None
        out_lenient = None
        aligned_triplet = None
        na_reason = "n/a（未使用受控词表）"

    return {
        "schema_constrained": schema_constrained,
        "triplet_applicable": schema_constrained,
        "triplet_na_reason": na_reason,
        "endpoint_alignment": endpoint_alignment,
        "endpoint_pair": endpoint_pair_prf,
        "strict": out_strict,
        "lenient": out_lenient,
        "aligned_triplet": aligned_triplet,
        "structural_validity": structural_validity,
        "error_attribution": error_attribution,
        "gold_triple_merged": merged,
    }


_SCOPE_QUAL_KEYS = frozenset({"time", "role", "scope"})
_EPISTEMIC_QUAL_KEYS = frozenset({"polarity", "modality", "attribution"})


def qualification_accuracy(matched: list[dict]) -> dict:
    """条目级：gold 的全部限定字段都被系统正确给出才算全对（overall）；
    fieldwise 按字段统计正确率；另按职责切分为 scope_dim（time/role/scope）
    与 epistemic_dim（polarity/modality/attribution）两个子维度微平均。"""
    from collections import defaultdict
    hits: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    all_ok = 0
    for pair in matched:
        g, s = pair["gold_qual"], pair["sys_qual"]
        ok = True
        for k, v in g.items():
            h = hits[k]
            h[1] += 1
            if str(s.get(k, "")) == str(v):
                h[0] += 1
            else:
                ok = False
        all_ok += 1 if ok else 0
    n = len(matched)

    def _dim_acc(keys_set: frozenset[str]) -> float | None:
        num = sum(hits[k][0] for k in keys_set if k in hits)
        den = sum(hits[k][1] for k in keys_set if k in hits)
        return (num / den) if den else None

    return {
        "overall": all_ok / n if n else 0.0,
        "fieldwise": {k: (v[0] / v[1] if v[1] else 0.0) for k, v in hits.items()},
        "scope_dim": _dim_acc(_SCOPE_QUAL_KEYS),
        "epistemic_dim": _dim_acc(_EPISTEMIC_QUAL_KEYS),
    }


def evidence_localization_rate(evidence: list[dict], resolver) -> dict:
    """resolver(source_file, span) -> str|None：跨度可解析出原文则定位成功。

    语义支持率（跨度是否语义支持该事实）属裁判层（judge_layer），此处只算定位率。
    """
    localized = sum(1 for e in evidence if resolver(e["source_file"], e["source_span"]))
    total = len(evidence)
    return {"localized": localized, "total": total,
            "rate": localized / total if total else 0.0}


def hallucinated_endpoint_rate(relations: list[dict], grounded_ids: set[str]) -> dict:
    """端点（subj 或 obj）不在接地集合即幻觉；rate 按含幻觉的关系数占比。
    ghost_ids 为含幻觉端点的关系 id（非端点名）。"""
    bad = [r["id"] for r in relations
           if r["subj"] not in grounded_ids or r["obj"] not in grounded_ids]
    return {"relations_with_ghost": len(bad), "ghost_ids": bad,
            "rate": len(bad) / len(relations) if relations else 0.0}
