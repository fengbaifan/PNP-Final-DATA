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


def test_d2_endpoint_pair_schema_gating_and_m1_decoupling():
    """6.D2 + M1 核心检验：
    1) 无向端点对去重（同对实体两条不同谓词只计 1 个端点对，兼容主动语态与无向边）；
    2) schema_constrained=False（Onestep/GraphRAG/LightRAG）时 strict/lenient 置 None、标 n/a，绝不给 0.0；
    3) M1：aligned_triplet 分母剔除未对齐金标关系，error_attribution 恒等闭合；
    4) structural_validity 准确统计词表覆盖率、复用率与字面 unmapped 占比。
    """
    g2s = {"g-work": "s-work", "g-artist": "s-artist"}   # g-patron 未匹配
    gold = [
        {"id": "gr1", "subj": "g-work", "obj": "g-artist", "pred": "created_by", "dir": "->"},
        {"id": "gr2", "subj": "g-work", "obj": "g-artist", "pred": "designed_by", "dir": "->"},  # 同一端点对第二条谓词
        {"id": "gr3", "subj": "g-work", "obj": "g-patron", "pred": "commissioned_by", "dir": "->"},  # 宾语未对齐
    ]
    # 模拟 GraphRAG/Onestep：主动语态自由文本谓词 (artist -> work)，与金标 (work -> artist) 方向相反且不在词表内
    sys_free = [
        {"id": "sr1", "subj": "s-artist", "obj": "s-work", "pred": "Guercino painted this work.", "dir": "->"},
        {"id": "sr2", "subj": "s-artist", "obj": "s-other", "pred": "Guercino lived in Cento.", "dir": "->"},
    ]
    ctrl = {"created_by", "designed_by", "commissioned_by"}

    res_free = metrics.score_relations(
        gold, sys_free, g2s, controlled_preds=ctrl, schema_constrained=False
    )
    # 三元组不适用：严格置 None，不报 0 分
    assert res_free["triplet_applicable"] is False
    assert res_free["strict"] is None and res_free["lenient"] is None
    assert "未使用受控词表" in res_free["triplet_na_reason"]
    # 端点对去重分母 = 2 对 ({g-work,g-artist}, {g-work,g-patron})，合并 1 条
    ep = res_free["endpoint_pair"]
    assert ep["gold_pairs_total"] == 2 and ep["gold_pair_merged"] == 1
    assert ep["tp"] == 1                                  # 主动语态无向端点对成功命中
    assert abs(ep["precision"] - 0.5) < 1e-9              # 分母=系统去重后的端点对数 2（两条边分属两对）
    assert abs(ep["recall"] - 0.5) < 1e-9                 # 端到端分母=2
    assert abs(ep["recall_given_aligned"] - 1.0) < 1e-9   # 已对齐端点对(1对)上条件召回=100%
    sv = res_free["structural_validity"]
    assert sv["vocab_coverage_rate"] == 0.0 and sv["predicate_reuse_ratio"] == 1.0

    # 模拟 Twostage（受控词表契约）：1 条命中 created_by，1 条字面 unmapped
    sys_schema = [
        {"id": "sr1", "subj": "s-work", "obj": "s-artist", "pred": "created_by", "dir": "->"},
        {"id": "sr2", "subj": "s-work", "obj": "s-artist", "pred": "unmapped", "dir": "->"},
    ]
    res_schema = metrics.score_relations(
        gold, sys_schema, g2s, controlled_preds=ctrl, schema_constrained=True
    )
    assert res_schema["triplet_applicable"] is True
    # 全量分母 = 3（含未对齐 gr3），M1 已对齐分母 = 2（剔除 gr3）
    assert abs(res_schema["strict"]["recall"] - 1 / 3) < 1e-9
    assert abs(res_schema["aligned_triplet"]["strict"]["recall"] - 0.5) < 1e-9
    assert res_schema["structural_validity"]["literal_unmapped_count"] == 1
    assert abs(res_schema["structural_validity"]["literal_unmapped_rate"] - 0.5) < 1e-9
    attr = res_schema["error_attribution"]
    assert attr["endpoint_unaligned"] == 1
    assert attr["aligned_triplets_total"] == 2
    assert (
        attr["matched_strict"]
        + attr["matched_lenient_only"]
        + attr["wrong_predicate_or_direction"]
        + attr["missing_edge"]
        == attr["aligned_triplets_total"]
    )


def test_endpoint_pair_precision_counts_distinct_pairs_not_edges():
    """端点对精确率的分母是系统去重后的实体对数：同一对实体的几条谓词边只算一对，写得多细不影响这一项。"""
    gold = [{"id": "gr1", "subj": "g-work", "obj": "g-artist", "pred": "created_by", "dir": "->"}]
    g2s = {"g-work": "s-work", "g-artist": "s-artist", "g-patron": "s-patron"}
    sys_rels = [
        {"id": "sr1", "subj": "s-work", "obj": "s-artist", "pred": "created_by", "dir": "->"},
        {"id": "sr2", "subj": "s-work", "obj": "s-artist", "pred": "designed_by", "dir": "->"},
        {"id": "sr3", "subj": "s-work", "obj": "s-artist", "pred": "commissioned_by", "dir": "->"},
        {"id": "sr4", "subj": "s-work", "obj": "s-patron", "pred": "patronized_by", "dir": "->"},   # 金标里没有的一对
    ]
    res = metrics.score_relations(
        gold, sys_rels, g2s, controlled_preds={"created_by"}, schema_constrained=True
    )
    ep = res["endpoint_pair"]
    assert ep["sys_pairs_total"] == 2 and ep["tp"] == 1
    assert ep["fp"] == 1 and abs(ep["precision"] - 0.5) < 1e-9
    assert ep["edges_per_pair"] == 2.0                     # 4 条边落在 2 对上：只作描述，不计分
    assert res["strict"]["precision"] == 1 / 4             # 三元组仍按边计：分母是系统关系条数
