"""规则层指标：实体、关系、证据、幻觉（spec §5.4）。全部纯函数。

实体与端点对的匹配结果各只有一份定义（`entity_outcomes`、`match_endpoint_pairs`）：这里的计分取各结果清单的长度，
论文表的段级分解（`scoring/report_tables.py`）拿同一份清单往窗口段上摊，两边不会各算各的。

关系指标的两边：金标侧是金标断言里的图谱边（`subject`、`predicate`、`object`），系统侧是评分时从运行目录整理出来的关系
（`subj`、`obj`、`pred`）。实体对指标用全部边，三元组指标只看谓词在词表里的，取数口径见设计说明 4.6。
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


def match_endpoint_pairs(gold_edges: list[dict], sys_rels: list[dict], g2s: dict) -> dict:
    """谓词无关的无向端点对配对的全部原始结果，主表指标 `endpoint_pair` 与段级分解共用这一份。

    金标断言（`subject`、`object`）、系统关系（`subj`、`obj`）各按无向端点对去重后一对一贪婪配对：系统关系按出现顺序，
    每个系统端点对至多配上一个金标端点对，每个金标端点对至多被配一次。各清单都按首次出现的顺序。

    gold_pairs              金标去重端点对
    aligned                 两端实体都已配对的金标端点对及其对应的系统端点对：(金标端点对, 系统端点对)
    sys_pairs               系统去重端点对
    matched                 配对成立的 (金标端点对, 系统端点对)
    unmatched_sys           没配上的系统端点对
    unmatched_gold          没配上的金标端点对（含两端实体未全部配对的）
    gold_relations_aligned  金标断言里两端实体都已配对的条数，按断言计、不去重
    """
    gold_pairs: list[tuple[str, str]] = []
    aligned: list[tuple[tuple[str, str], tuple[str, str]]] = []
    seen_gold: set[tuple[str, str]] = set()
    gold_relations_aligned = 0
    for gr in gold_edges:
        subj_sys, obj_sys = g2s.get(gr["subject"]), g2s.get(gr["object"])
        both_aligned = subj_sys is not None and obj_sys is not None
        if both_aligned:
            gold_relations_aligned += 1
        g_pair = unordered_pair(gr["subject"], gr["object"])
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


#: 系统按受控词表契约，给词表外的关系写的占位谓词；这样的边不计入三元组精确率的分母。
UNMAPPED_PREDICATE = "unmapped"


def _rel_key(sr: dict, index: int) -> tuple:
    """一条系统关系在各个章之间认得出是同一条的记号：有编号用编号；没给编号时（直接调用指标函数的测试）用它在清单里的位置。"""
    return ("id", sr["id"]) if sr.get("id") is not None else ("row", index)


def score_relations(
    gold_edges: list[dict],
    sys_rels: list[dict],
    g2s: dict,
    *,
    vocabulary: set[str],
    compat_classes: set[frozenset] | None = None,
    symmetric_preds: set[str] | None = None,
    schema_constrained: bool = True,
) -> dict:
    """关系轨多维解耦评分（2026-11-27 审查决策 6.D2 + M1；取数口径见设计说明 4.6）。

    `gold_edges` 是金标里成立的图谱边（两个实体之间的关系，原文没有否定，也不是未实现的设想），
    每条有 `subject`、`predicate`、`object`；`sys_rels` 是系统在评测范围内的关系，每条有 `subj`、`obj`、`pred`。

    1. 前置独立指标 `endpoint_alignment`（M1）：金标断言两端实体均获匹配的条数与比例，
       以及去重金标端点对的匹配比例——将"端点未匹配"显式剥离并前置披露。
    2. 主表指标 `endpoint_pair`（6.D2，全部系统可计分、谓词无关）：
       - 金标断言按无向端点对 `{subject, object}` 去重（同一对实体的多条边只算一对，兼容对称谓词、
         `GraphRAG`/`LightRAG` 无向边以及 `Onestep` 自由主动语态谓词）；词表外的关系也在答案里；
       - Precision 分母是系统在评测范围内去重后的无向端点对数（`sys_pairs_total`），P、R、F1 独立分列；
         关系条数与每对平均边数（`edges_per_pair`）只作描述，在结构属性栏披露；
       - 同时提供端到端召回 `recall`（分母=全部金标端点对）与条件召回 `recall_given_aligned`
         （分母=两端均已匹配的金标端点对）。
    3. 补充表指标 三元组 P/R/F1（`strict` / `lenient` 及 M1 条件分母版 `aligned_triplet`）：
       - 金标侧只取谓词在词表里的边；系统侧不取谓词为 `unmapped` 的边（系统按契约给词表外的关系写的占位），
         所以精确率的分母里没有它们，不惩罚如实标出词表外关系的系统；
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
    gold_triples = [gr for gr in gold_edges if gr["predicate"] in vocabulary]
    # 计入三元组指标的系统关系，连同它在各章之间认得出是同一条的记号
    sys_triples = [(_rel_key(sr, index), sr) for index, sr in enumerate(sys_rels) if sr["pred"] != UNMAPPED_PREDICATE]

    def _prf(tp: int, gold_n: int, sys_n: int) -> dict:
        p = tp / sys_n if sys_n else 0.0
        r = tp / gold_n if gold_n else 0.0
        f1 = 2 * p * r / (p + r) if p + r else 0.0
        return {
            "tp": tp,
            "fp": sys_n - tp,
            "fn": gold_n - tp,
            "precision": p,
            "recall": r,
            "f1": f1,
        }

    def _is_sym_gold(gr: dict) -> bool:
        return gr["predicate"] in symmetric_preds

    def _canon_ep(s: str, o: str, is_sym: bool) -> tuple[str, str]:
        if is_sym and s > o:
            return (o, s)
        return (s, o)

    # ---- 1) 端点对去重与 M1 端点匹配前置统计（去重与配对见 match_endpoint_pairs） ----
    pairs = match_endpoint_pairs(gold_edges, sys_rels, g2s)
    gold_pairs_n = len(pairs["gold_pairs"])
    gold_pair_merged = len(gold_edges) - gold_pairs_n
    gold_edges_aligned_count = pairs["gold_relations_aligned"]
    aligned_pairs_n = len(pairs["aligned"])

    endpoint_alignment = {
        "gold_relations_total": len(gold_edges),
        "gold_relations_aligned": gold_edges_aligned_count,
        "gold_relations_unaligned": len(gold_edges) - gold_edges_aligned_count,
        "gold_relation_align_rate": (gold_edges_aligned_count / len(gold_edges)) if gold_edges else 0.0,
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
    seen_gold_triplets: set[tuple[str, str, str]] = set()
    merged = 0
    for gr in gold_triples:
        g_ep = _canon_ep(gr["subject"], gr["object"], _is_sym_gold(gr))
        g_key = (g_ep[0], g_ep[1], gr["predicate"])
        if g_key in seen_gold_triplets:
            merged += 1
            continue
        seen_gold_triplets.add(g_key)
        unique_gold_rels.append(gr)

    gold_n = len(unique_gold_rels)
    aligned_gold_list: list[tuple[str, str, dict]] = []
    unmapped_n = 0
    for gr in unique_gold_rels:
        s_m, o_m = g2s.get(gr["subject"]), g2s.get(gr["object"])
        if s_m is None or o_m is None:
            unmapped_n += 1
        else:
            aligned_gold_list.append((s_m, o_m, gr))
    aligned_gold_triplets_n = len(aligned_gold_list)

    strict_used: set[int] = set()
    strict_hit: set[tuple] = set()          # 配上了金标三元组的系统关系的记号
    strict_tp = 0
    for key, sr in sys_triples:
        sr_sym = sr["pred"] in symmetric_preds
        sr_undir = bool(sr.get("undirected"))
        for idx, (s_m, o_m, gr) in enumerate(aligned_gold_list):
            if idx in strict_used or sr["pred"] != gr["predicate"]:
                continue
            if sr_sym or _is_sym_gold(gr):
                if unordered_pair(sr["subj"], sr["obj"]) != unordered_pair(s_m, o_m):
                    continue
            else:
                if sr_undir or (sr["subj"], sr["obj"]) != (s_m, o_m):
                    continue
            strict_used.add(idx)
            strict_hit.add(key)
            strict_tp += 1
            break

    lenient_used: set[int] = set()
    lenient_hit: set[tuple] = set()
    lenient_tp = 0
    for key, sr in sys_triples:
        sr_undir = bool(sr.get("undirected")) or (sr["pred"] in symmetric_preds)
        for idx, (s_m, o_m, gr) in enumerate(aligned_gold_list):
            if idx in lenient_used:
                continue
            if sr_undir or _is_sym_gold(gr):
                ep_ok = unordered_pair(sr["subj"], sr["obj"]) == unordered_pair(s_m, o_m)
            else:
                ep_ok = (sr["subj"], sr["obj"]) == (s_m, o_m)
            if not ep_ok:
                continue
            if sr["pred"] == gr["predicate"] or _compat(sr["pred"], gr["predicate"], compat_classes):
                lenient_tp += 1
                lenient_used.add(idx)
                lenient_hit.add(key)
                break

    # ---- 4) 6.D2 结构有效性属性栏（只解释不计分） ----
    structural_validity = structural_validity_of(sys_rels, vocabulary, schema_constrained)

    # ---- 5) 6.D2 + M1 附录二分归因 ----
    sys_undir_pairs = {unordered_pair(sr["subj"], sr["obj"]) for sr in sys_rels}
    if schema_constrained:
        has_edge_n = sum(
            1 for s_m, o_m, _ in aligned_gold_list
            if unordered_pair(s_m, o_m) in sys_undir_pairs
        )
        missing_edge_n = aligned_gold_triplets_n - has_edge_n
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
        out_strict: dict | None = _prf(strict_tp, gold_n, len(sys_triples))
        out_lenient: dict | None = _prf(lenient_tp, gold_n, len(sys_triples))
        aligned_triplet: dict | None = {
            "strict": _prf(strict_tp, aligned_gold_triplets_n, len(sys_triples)),
            "lenient": _prf(lenient_tp, aligned_gold_triplets_n, len(sys_triples)),
            "aligned_gold_triplets": aligned_gold_triplets_n,
            "unaligned_gold_relations": unmapped_n,
        }
        na_reason = None
    else:
        # 不用词表的系统只看边：已对齐的金标端点对里，系统连了一条的有几对、漏了几对
        has_edge_n = sum(1 for _, s_pair in pairs["aligned"] if s_pair in sys_undir_pairs)
        missing_edge_n = aligned_pairs_n - has_edge_n
        error_attribution = {
            "endpoint_unaligned": len(gold_edges) - gold_edges_aligned_count,
            "aligned_triplets_total": aligned_pairs_n,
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
        "gold_edges_out_of_vocabulary": len(gold_edges) - len(gold_triples),
        # 这一组的系统侧清单，逐章各算一次之后合成全窗口的指标要用（见 aggregate_relation_scores）；不进 rule_layer.json
        "system_side": {
            "pairs": [list(pair) for pair in pairs["sys_pairs"]],
            "matched_pairs": [list(pair) for _, pair in pairs["matched"]],
            "triples": [list(key) for key, _ in sys_triples],
            "strict": [list(key) for key in strict_hit],
            "lenient": [list(key) for key in lenient_hit],
        },
    }


def structural_validity_of(sys_rels: list[dict], vocabulary: set[str], schema_constrained: bool) -> dict:
    """6.D2 结构有效性属性栏（只解释不计分）：谓词写法、词表覆盖率、复用率与字面 `unmapped` 占比。"""
    raw_preds = [str(sr.get("pred") or "").strip() for sr in sys_rels]
    non_empty_preds = [p for p in raw_preds if p]
    unique_pred_n = len(set(non_empty_preds))
    unmapped_lit_n = sum(1 for p in non_empty_preds if p == UNMAPPED_PREDICATE)
    in_vocab_n = sum(1 for p in non_empty_preds if p in vocabulary)
    return {
        "schema_status": "controlled_schema" if schema_constrained else "n/a（未使用受控词表）",
        "total_relations": len(sys_rels),
        "unique_predicates": unique_pred_n,
        "predicate_reuse_ratio": round(len(sys_rels) / unique_pred_n, 4) if unique_pred_n else None,
        "in_vocab_count": in_vocab_n,
        "vocab_coverage_rate": (in_vocab_n / len(sys_rels)) if sys_rels else 0.0,
        "literal_unmapped_count": unmapped_lit_n,
        "literal_unmapped_rate": (unmapped_lit_n / len(sys_rels)) if sys_rels else 0.0,
    }


#: 汇总各章时按计数相加的键（比率都由相加后的计数重新算，不对比率取平均）。
#: 系统一侧的假阳性与系统侧的总数不在这里相加：同一条系统关系可以落进两章的窗口，按集合去重后另算（见 aggregate_relation_scores）。
_COUNTS = {
    "endpoint_alignment": ("gold_relations_total", "gold_relations_aligned", "gold_relations_unaligned",
                           "gold_unique_pairs_total", "gold_unique_pairs_aligned"),
    "endpoint_pair": ("tp", "fn", "gold_pairs_total", "gold_pair_merged", "aligned_pairs_total", "fn_given_aligned"),
    "error_attribution": ("endpoint_unaligned", "aligned_triplets_total", "matched_strict", "matched_lenient_only",
                          "wrong_predicate_or_direction", "missing_edge", "has_endpoint_edge"),
}


def _prf_from_counts(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": p, "recall": r, "f1": 2 * p * r / (p + r) if p + r else 0.0}


def aggregate_relation_scores(per_chapter: list[tuple[str, dict]], *, sys_rels: list[dict],
                              vocabulary: set[str], schema_constrained: bool) -> dict:
    """逐章各算一次的关系指标合成一轮，再由计数算出比率。

    金标一侧每条断言只属于一章，各章的计数相加就是全窗口的计数（与实体分的微平均是同一种做法）。
    系统一侧不能相加：窗口归属只看实体名称是否出现在这一章的原文里，全书归并的系统里同一条关系会落进两章的投影，
    相加就把它算了两遍——在一章配上了算命中，在另一章没配上又算一次假阳性，等于按系统是否跨章归并实体来区别计分。
    所以系统一侧按全窗口取集合：一个系统端点对（或三元组）在它出现过的任一章配上了就算命中，
    只有在出现过的所有章都没配上，才算一次假阳性。

    `per_chapter` 是 [（章的标签，这一章的 `score_relations` 结果）]。结构有效性栏不看分章，
    按这一轮全部系统关系重算；各章的结果留在 `by_chapter` 里（去掉合成用的系统侧清单）——各章自己的假阳性
    只在本章内看，别把它们相加。
    """
    blocks = [result for _, result in per_chapter]
    counts = {block: {key: sum(int(b[block][key]) for b in blocks if b[block].get(key) is not None) for key in keys}
              for block, keys in _COUNTS.items()}

    def _union(name: str) -> set[tuple]:
        return {tuple(item) for block in blocks for item in block["system_side"][name]}

    sys_pairs, matched_pairs = _union("pairs"), _union("matched_pairs")
    triple_keys, strict_hit, lenient_hit = _union("triples"), _union("strict"), _union("lenient")
    n_relations = len({_rel_key(sr, index) for index, sr in enumerate(sys_rels)})

    def _triplet(tp: int, fn: int, hit: set) -> dict:
        return _prf_from_counts(tp, len(triple_keys - hit), fn)

    alignment = counts["endpoint_alignment"]
    alignment["gold_relation_align_rate"] = (
        alignment["gold_relations_aligned"] / alignment["gold_relations_total"]
        if alignment["gold_relations_total"] else 0.0)
    alignment["gold_pair_align_rate"] = (
        alignment["gold_unique_pairs_aligned"] / alignment["gold_unique_pairs_total"]
        if alignment["gold_unique_pairs_total"] else 0.0)
    pair = counts["endpoint_pair"]
    endpoint_pair = _prf_from_counts(pair["tp"], len(sys_pairs - matched_pairs), pair["fn"]) | {
        "sys_pairs_total": len(sys_pairs),
        "sys_relations_total": n_relations,
        "gold_pairs_total": pair["gold_pairs_total"],
        "gold_pair_merged": pair["gold_pair_merged"],
        "aligned_pairs_total": pair["aligned_pairs_total"],
        "fn_given_aligned": pair["fn_given_aligned"],
    }
    endpoint_pair["recall_given_aligned"] = pair["tp"] / pair["aligned_pairs_total"] if pair["aligned_pairs_total"] else 0.0
    endpoint_pair["edges_per_pair"] = round(n_relations / len(sys_pairs), 4) if sys_pairs else None
    attribution = counts["error_attribution"] | (
        {} if schema_constrained else {"wrong_predicate_or_direction": None})
    aligned_triplet = None
    strict = lenient = None
    if schema_constrained:
        parts = [b["aligned_triplet"] for b in blocks]
        strict_tp = sum(int(b["strict"]["tp"]) for b in blocks)
        lenient_tp = sum(int(b["lenient"]["tp"]) for b in blocks)
        aligned_gold = sum(p["aligned_gold_triplets"] for p in parts)
        strict = _triplet(strict_tp, sum(int(b["strict"]["fn"]) for b in blocks), strict_hit)
        lenient = _triplet(lenient_tp, sum(int(b["lenient"]["fn"]) for b in blocks), lenient_hit)
        aligned_triplet = {
            "strict": _prf_from_counts(strict_tp, len(triple_keys - strict_hit), aligned_gold - strict_tp),
            "lenient": _prf_from_counts(lenient_tp, len(triple_keys - lenient_hit), aligned_gold - lenient_tp),
            "aligned_gold_triplets": aligned_gold,
            "unaligned_gold_relations": sum(p["unaligned_gold_relations"] for p in parts),
        }
    return {
        "schema_constrained": schema_constrained,
        "triplet_applicable": schema_constrained,
        "triplet_na_reason": None if schema_constrained else "n/a（未使用受控词表）",
        "endpoint_alignment": alignment,
        "endpoint_pair": endpoint_pair,
        "strict": strict,
        "lenient": lenient,
        "aligned_triplet": aligned_triplet,
        "structural_validity": structural_validity_of(sys_rels, vocabulary, schema_constrained),
        "error_attribution": attribution,
        "gold_triple_merged": sum(int(b["gold_triple_merged"]) for b in blocks),
        "gold_edges_out_of_vocabulary": sum(int(b["gold_edges_out_of_vocabulary"]) for b in blocks),
        "by_chapter": {label: {k: v for k, v in result.items() if k != "system_side"}
                       for label, result in per_chapter},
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
