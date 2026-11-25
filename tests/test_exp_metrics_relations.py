from experiments.expkit.analysis import metrics
# 映射：gold_id -> sys_id（来自匹配协议产物）
G2S = {"g-p1": "s-p1", "g-w1": "s-w1", "g-w2": "s-w2"}
GOLD_REL = [
    {"id": "gr1", "subj": "g-p1", "obj": "g-w1", "pred": "created_by", "dir": "->"},
    {"id": "gr2", "subj": "g-p1", "obj": "g-w2", "pred": "created_by", "dir": "->"},
]
SYS_REL = [
    {"id": "sr1", "subj": "s-p1", "obj": "s-w1", "pred": "created_by", "dir": "->"},   # 严格对
    {"id": "sr2", "subj": "s-p1", "obj": "s-w2", "pred": "painted", "dir": "->"},      # 宽松对
    {"id": "sr3", "subj": "s-w1", "obj": "s-p1", "pred": "created_by", "dir": "->"},   # 方向反
]
COMPAT = {frozenset({"created_by", "painted", "authored_by"})}


def test_strict_and_lenient_f1():
    res = metrics.score_relations(GOLD_REL, SYS_REL, G2S, compat_classes=COMPAT)
    assert res["strict"]["tp"] == 1 and res["strict"]["fn"] == 1
    assert res["lenient"]["tp"] == 2 and res["lenient"]["fn"] == 0
    assert abs(res["lenient"]["precision"] - 2 / 3) < 1e-9


def test_qualification_accuracy_fieldwise():
    matched = [
        {"gold_qual": {"time": "1665", "role": "委托人"}, "sys_qual": {"time": "1665", "role": "委托人"}},
        {"gold_qual": {"time": "1665"}, "sys_qual": {"time": "1670", "negation": "possible"}},
        {"gold_qual": {"time": 1665}, "sys_qual": {"time": "1665"}},  # int/str 经 str() 强转判等：命中
    ]
    acc = metrics.qualification_accuracy(matched)
    assert abs(acc["overall"] - 2 / 3) < 1e-9
    assert abs(acc["fieldwise"]["time"] - 2 / 3) < 1e-9
    assert acc["fieldwise"]["role"] == 1.0


def test_duplicate_gold_endpoint_guard_and_unmapped_fn():
    # 2026-11-06 计划 4（悬置②落判）：严格级键=(端点对, 谓词)——同端点对异谓词
    # 拆为两条独立金标，均可计分；守卫 raise 移除。
    g2s = {"g-p1": "s-p1", "g-w1": "s-w1"}
    sys_ = [{"id": "sr1", "subj": "s-p1", "obj": "s-w1", "pred": "created_by", "dir": "->"},
            {"id": "sr4", "subj": "s-p1", "obj": "s-w1", "pred": "painted", "dir": "->"}]
    dup = [
        {"id": "gr1", "subj": "g-p1", "obj": "g-w1", "pred": "created_by", "dir": "->"},
        {"id": "gr3", "subj": "g-p1", "obj": "g-w1", "pred": "painted", "dir": "->"},
    ]
    res = metrics.score_relations(dup, sys_, g2s)
    assert res["strict"]["tp"] == 2 and res["strict"]["fn"] == 0
    assert res["gold_triple_merged"] == 0

    # 同端点对异方向同样不 raise（方向反转两级都不计 TP，由既有方向用例覆盖）
    diff_dir = [dup[0], {"id": "gr4", "subj": "g-p1", "obj": "g-w1",
                         "pred": "painted", "dir": "<-"}]
    metrics.score_relations(diff_dir, sys_, g2s)

    # 端点未映射的金标：不参与配对，自动计入 fn（tp 无法计入）
    unmapped = dup[:1] + [{"id": "gr2", "subj": "g-p1", "obj": "g-nope", "pred": "created_by", "dir": "->"}]
    res2 = metrics.score_relations(unmapped, sys_[:1], g2s)
    assert res2["strict"]["tp"] == 1 and res2["strict"]["fn"] == 1


def test_score_relations_predicate_split_key():
    from experiments.expkit.analysis import metrics
    g2s = {"g1": "s1", "g2": "s2"}
    gold = [{"id": "a", "subj": "g1", "obj": "g2", "pred": "cites", "dir": "->"},
            {"id": "b", "subj": "g1", "obj": "g2", "pred": "taught_by", "dir": "->"},
            {"id": "c", "subj": "g1", "obj": "g2", "pred": "cites", "dir": "->"}]  # 精确三元组重复
    sysr = [{"id": "x", "subj": "s1", "obj": "s2", "pred": "cites", "dir": "->"},
            {"id": "y", "subj": "s1", "obj": "s2", "pred": "taught_by", "dir": "->"},
            {"id": "z", "subj": "s1", "obj": "s2", "pred": "cites", "dir": "->"}]  # 重复三元组
    r = metrics.score_relations(gold, sysr, g2s)
    assert r["strict"]["tp"] == 2          # cites+taught_by 各一；z 不重复计 TP
    assert r["gold_triple_merged"] == 1    # 金标精确三元组重复合并披露
    assert r["lenient"]["tp"] >= 2


def test_score_relations_no_more_duplicate_guard_raise():
    from experiments.expkit.analysis import metrics
    gold = [{"id": "a", "subj": "g", "obj": "h", "pred": "cites", "dir": "->"},
            {"id": "b", "subj": "g", "obj": "h", "pred": "cites", "dir": "<-"}]
    metrics.score_relations(gold, [], {})  # 同端点对异方向不 raise（旧守卫会炸）


def test_symmetric_predicates_and_undirected_framework_edges():
    g2s = {"g-a": "s-a", "g-b": "s-b"}
    # 1) 对称谓词（cooperated_with）：端点反转在严格级和宽松级均计 TP
    gold_sym = [{"id": "gr1", "subj": "g-a", "obj": "g-b", "pred": "cooperated_with", "dir": "->"}]
    sys_sym = [{"id": "sr1", "subj": "s-b", "obj": "s-a", "pred": "cooperated_with", "dir": "->"}]
    res_sym = metrics.score_relations(gold_sym, sys_sym, g2s, symmetric_preds={"cooperated_with"})
    assert res_sym["strict"]["tp"] == 1
    assert res_sym["lenient"]["tp"] == 1

    # 2) 框架无向边（undirected=True，如 GraphRAG/LightRAG 字典序端点）：严格级考核方向不计 TP，宽松级免除方向惩罚计 TP
    gold_dir = [{"id": "gr2", "subj": "g-b", "obj": "g-a", "pred": "commissioned_by", "dir": "->"}]
    sys_undir = [{"id": "sr2", "subj": "s-a", "obj": "s-b", "pred": "commissioned_by", "dir": "->", "undirected": True}]
    res_undir = metrics.score_relations(gold_dir, sys_undir, g2s)
    assert res_undir["strict"]["tp"] == 0
    assert res_undir["lenient"]["tp"] == 1


def test_qualification_accuracy_scope_and_epistemic_dims():
    matched = [
        {
            "gold_qual": {"time": "1621", "polarity": "negated", "modality": "uncertain"},
            "sys_qual": {"time": "1621", "polarity": "negated", "modality": "factual"},
        }
    ]
    acc = metrics.qualification_accuracy(matched)
    assert acc["scope_dim"] == 1.0
    assert acc["epistemic_dim"] == 0.5
