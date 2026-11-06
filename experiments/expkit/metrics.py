"""规则层指标：实体、关系、证据、幻觉（spec §5.4）。全部纯函数。"""
from __future__ import annotations


def score_entities(gold: dict, sys_entities: dict, matches: list[dict]) -> dict:
    """TP 要求匹配成立且 gold/sys 类型一致。类型不符的匹配计 type_errors，
    不计入 fp 与 fn（与 CoNLL 式双计不同，系本项目保守口径）。
    对账恒等式：tp + fp + type_errors = |sys|，tp + fn + type_errors = |gold|。
    fp/fn 由减法推导，假设每个 sys_id/gold_id 至多出现在一条匹配中
    （多对多匹配会虚计，见 classify_entity_errors 与匹配协议）。"""
    tp = type_errors = 0
    for m in matches:
        if gold[m["gold_id"]]["type"] == sys_entities[m["sys_id"]]["type"]:
            tp += 1
        else:
            type_errors += 1
    fp = len(sys_entities) - tp - type_errors
    fn = len(gold) - tp - type_errors
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "type_errors": type_errors,
            "precision": p, "recall": r, "f1": f1}


def classify_entity_errors(gold: dict, sys_entities: dict, matches: list[dict]) -> dict:
    """merged = 一个金标被多个系统实体覆盖（金标侧重复）；
    split  = 一个系统实体被匹配到多个金标（系统侧重复）。
    类型不符的匹配不落入 merged/split/spurious/missed 任何桶
    （见 score_entities.type_errors），论文合并两表时防错。"""
    from collections import Counter
    per_gold = Counter(m["gold_id"] for m in matches)
    per_sys = Counter(m["sys_id"] for m in matches)
    return {
        "merged": sum(1 for c in per_gold.values() if c > 1),
        "split": sum(1 for c in per_sys.values() if c > 1),
        "spurious": len(set(sys_entities) - set(per_sys)),
        "missed": len(set(gold) - set(per_gold)),
    }


def _compat(a: str, b: str, compat_classes: set[frozenset]) -> bool:
    if a == b:
        return True
    return any(a in cls and b in cls for cls in compat_classes)


def score_relations(gold_rels: list[dict], sys_rels: list[dict], g2s: dict,
                    compat_classes: set[frozenset] | None = None) -> dict:
    """严格级键=(端点对, 谓词)：金标侧按键去重（重复组合并、计数入
    gold_triple_merged 披露）；系统侧逐行消费未占键 → strict_tp，重复系统
    三元组不重复计 TP（余者落入 fp）。宽松级=端点对+方向+相容谓词，贪婪
    一对一消费（每条金标至多配一次）。方向仍两级都不计 TP；dir 缺省按
    "->" 处理。谓词错配在严格级计 fp+fn（与实体部分 type_errors 单列的口径
    不同，论文两表并读时注意）。端点未映射的金标不参与配对、自动计入 fn。
    金标分母 = 去重后映射键数 + 未映射行数（精确重复合并不重复计分母）。
    2026-11-06 计划 4 落地（ANALYSIS-PLAN 悬置②）：旧的同端点对重复 raise
    守卫移除。"""
    compat_classes = compat_classes or set()

    def _prf(tp: int, gold_n: int) -> dict:
        p = tp / len(sys_rels) if sys_rels else 0.0
        r = tp / gold_n if gold_n else 0.0
        f1 = 2 * p * r / (p + r) if p + r else 0.0
        return {"tp": tp, "fp": len(sys_rels) - tp, "fn": gold_n - tp,
                "precision": p, "recall": r, "f1": f1}

    gold_by_key: dict[tuple, dict] = {}
    merged = 0
    unmapped_n = 0
    for gr in gold_rels:
        key = (g2s.get(gr["subj"]), g2s.get(gr["obj"]))
        if None in key:
            unmapped_n += 1     # 端点未映射（正是召回要计量的部分）：不参与配对
            continue
        strict_key = (*key, gr["pred"])
        if strict_key in gold_by_key:
            merged += 1         # 金标精确三元组重复：合并并披露，不重复计分母
            continue
        gold_by_key[strict_key] = gr
    gold_n = len(gold_by_key) + unmapped_n

    strict_consumed: set[tuple] = set()
    strict_tp = 0
    for sr in sys_rels:
        strict_key = (sr["subj"], sr["obj"], sr["pred"])
        if strict_key in gold_by_key and strict_key not in strict_consumed \
                and sr.get("dir", "->") == gold_by_key[strict_key].get("dir", "->"):
            strict_tp += 1
            strict_consumed.add(strict_key)

    lenient_used: set[str] = set()      # 已配金标 id（每条金标至多配一次）
    lenient_tp = 0
    for sr in sys_rels:
        for strict_key, gr in gold_by_key.items():
            if strict_key[:2] != (sr["subj"], sr["obj"]) or gr["id"] in lenient_used:
                continue
            if sr.get("dir", "->") != gr.get("dir", "->"):
                continue
            if sr["pred"] == gr["pred"] or _compat(sr["pred"], gr["pred"], compat_classes):
                lenient_tp += 1
                lenient_used.add(gr["id"])
                break
    return {"strict": _prf(strict_tp, gold_n), "lenient": _prf(lenient_tp, gold_n),
            "gold_triple_merged": merged}


def qualification_accuracy(matched: list[dict]) -> dict:
    """条目级：gold 的全部限定字段都被系统正确给出才算全对（overall）；
    fieldwise 按字段统计正确率；系统多出的限定键不判错（另行报告由计划 3 扩展）。
    限定值比较经 str() 强转（int 1665 与 "1665" 视为相等；gold 值为 None 时按
    字面 "None" 比较；JSON 浮点 1665.0 与 "1665" 不等）——计划 3 裁判层扩展时
    沿用此约定。"""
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
    return {"overall": all_ok / n if n else 0.0,
            "fieldwise": {k: (v[0] / v[1] if v[1] else 0.0) for k, v in hits.items()}}


def evidence_localization_rate(evidence: list[dict], resolver) -> dict:
    """resolver(source_file, span) -> str|None：跨度可解析出原文则定位成功。

    语义支持率（跨度是否语义支持该事实）属裁判层（计划 3），此处只算定位率。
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
