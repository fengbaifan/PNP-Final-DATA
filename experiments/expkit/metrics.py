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
    """严格=端点对（金标端点经 g2s 映射到系统空间）+谓词相等+方向相等；
    宽松=端点对+方向相等，谓词只需相容（freeform 系统的谓词映射见计划 2 配置）。
    方向反转两级都不计 TP；dir 缺省按 "->" 处理（系统省略方向视为正向）。
    谓词错配在严格级计 fp+fn（与实体部分 type_errors 单列的口径不同，论文两表
    并读时注意）。同端点对多条系统关系可能对同一条金标重复计数，v1 已知
    限制，守卫不改；同端点对拆键决策（键加谓词维度或裁决合并）留待计划 3/4
    在真实审定金标首次流经评分时裁定（基础层计划接线备注⑤）。"""
    compat_classes = compat_classes or set()

    def _prf(tp: int) -> dict:
        p = tp / len(sys_rels) if sys_rels else 0.0
        r = tp / len(gold_rels) if gold_rels else 0.0
        f1 = 2 * p * r / (p + r) if p + r else 0.0
        return {"tp": tp, "fp": len(sys_rels) - tp, "fn": len(gold_rels) - tp,
                "precision": p, "recall": r, "f1": f1}

    gold_by_key: dict[tuple, dict] = {}
    for gr in gold_rels:
        key = (g2s.get(gr["subj"]), g2s.get(gr["obj"]))
        if None in key:
            continue  # 端点未映射（正是召回要计量的部分）：不参与配对，也不触发重复键守卫
        if key in gold_by_key:
            raise ValueError(f"金标端点键重复：{gr['id']} 与 {gold_by_key[key]['id']}")
        gold_by_key[key] = gr
    strict_tp = lenient_tp = 0
    for sr in sys_rels:
        gr = gold_by_key.get((sr["subj"], sr["obj"]))
        if gr is None or sr.get("dir", "->") != gr.get("dir", "->"):
            continue
        if sr["pred"] == gr["pred"]:
            strict_tp += 1
            lenient_tp += 1
        elif _compat(sr["pred"], gr["pred"], compat_classes):
            lenient_tp += 1
    return {"strict": _prf(strict_tp), "lenient": _prf(lenient_tp)}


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
