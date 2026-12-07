"""规则层的关系指标（experiments/expkit/analysis/metrics.py）。

金标侧的行是金标断言（`subject`、`predicate`、`object`），系统侧的行是评分时从运行目录整理出来的关系
（`subj`、`obj`、`pred`）。计分口径见设计说明 4.6：实体对指标用全部成立的图谱边（含词表外的关系），
三元组指标只用谓词在词表里的，系统侧谓词为 `unmapped` 的边不计入精确率的分母。
"""
from experiments.expkit.analysis import metrics

VOCAB = {"created_by", "painted", "cites", "taught_by", "cooperated_with", "commissioned_by", "designed_by"}
COMPAT = {frozenset({"created_by", "painted", "authored_by"})}
# 映射：gold_id -> sys_id（来自匹配协议产物）
G2S = {"g-p1": "s-p1", "g-w1": "s-w1", "g-w2": "s-w2"}
GOLD_EDGE = [
    {"id": "gr1", "subject": "g-p1", "object": "g-w1", "predicate": "created_by"},
    {"id": "gr2", "subject": "g-p1", "object": "g-w2", "predicate": "created_by"},
]
SYS_REL = [
    {"id": "sr1", "subj": "s-p1", "obj": "s-w1", "pred": "created_by"},   # 严格对
    {"id": "sr2", "subj": "s-p1", "obj": "s-w2", "pred": "painted"},      # 宽松对
    {"id": "sr3", "subj": "s-w1", "obj": "s-p1", "pred": "created_by"},   # 方向反
]


def _score(gold, sys_rels, g2s, **kwargs):
    return metrics.score_relations(gold, sys_rels, g2s, vocabulary=VOCAB, **kwargs)


def test_strict_and_lenient_f1():
    res = _score(GOLD_EDGE, SYS_REL, G2S, compat_classes=COMPAT)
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


def test_same_endpoints_different_predicates_are_two_gold_triples():
    # 严格级键=(端点对, 谓词)——同端点对异谓词拆为两条独立金标，均可计分。
    g2s = {"g-p1": "s-p1", "g-w1": "s-w1"}
    sys_ = [{"id": "sr1", "subj": "s-p1", "obj": "s-w1", "pred": "created_by"},
            {"id": "sr4", "subj": "s-p1", "obj": "s-w1", "pred": "painted"}]
    gold = [{"id": "gr1", "subject": "g-p1", "object": "g-w1", "predicate": "created_by"},
            {"id": "gr3", "subject": "g-p1", "object": "g-w1", "predicate": "painted"}]
    res = _score(gold, sys_, g2s)
    assert res["strict"]["tp"] == 2 and res["strict"]["fn"] == 0
    assert res["gold_triple_merged"] == 0 and res["endpoint_pair"]["gold_pair_merged"] == 1   # 实体对只有一个

    # 端点未映射的金标：不参与配对，自动计入 fn（tp 无法计入）
    unmapped = gold[:1] + [{"id": "gr2", "subject": "g-p1", "object": "g-nope", "predicate": "created_by"}]
    res2 = _score(unmapped, sys_[:1], g2s)
    assert res2["strict"]["tp"] == 1 and res2["strict"]["fn"] == 1


def test_score_relations_predicate_split_key():
    g2s = {"g1": "s1", "g2": "s2"}
    gold = [{"id": "a", "subject": "g1", "object": "g2", "predicate": "cites"},
            {"id": "b", "subject": "g1", "object": "g2", "predicate": "taught_by"},
            {"id": "c", "subject": "g1", "object": "g2", "predicate": "cites"}]      # 精确三元组重复
    sysr = [{"id": "x", "subj": "s1", "obj": "s2", "pred": "cites"},
            {"id": "y", "subj": "s1", "obj": "s2", "pred": "taught_by"},
            {"id": "z", "subj": "s1", "obj": "s2", "pred": "cites"}]                 # 重复三元组
    r = _score(gold, sysr, g2s)
    assert r["strict"]["tp"] == 2          # cites+taught_by 各一；z 不重复计 TP
    assert r["gold_triple_merged"] == 1    # 金标精确三元组重复合并披露
    assert r["lenient"]["tp"] >= 2


def test_duplicate_gold_triples_do_not_raise():
    gold = [{"id": "a", "subject": "g", "object": "h", "predicate": "cites"},
            {"id": "b", "subject": "g", "object": "h", "predicate": "cites"}]
    _score(gold, [], {})


def test_symmetric_predicates_and_undirected_framework_edges():
    g2s = {"g-a": "s-a", "g-b": "s-b"}
    # 1) 对称谓词（cooperated_with）：端点反转在严格级和宽松级均计 TP
    gold_sym = [{"id": "gr1", "subject": "g-a", "object": "g-b", "predicate": "cooperated_with"}]
    sys_sym = [{"id": "sr1", "subj": "s-b", "obj": "s-a", "pred": "cooperated_with"}]
    res_sym = _score(gold_sym, sys_sym, g2s, symmetric_preds={"cooperated_with"})
    assert res_sym["strict"]["tp"] == 1
    assert res_sym["lenient"]["tp"] == 1

    # 2) 框架无向边（undirected=True，如 GraphRAG/LightRAG 字典序端点）：严格级考核方向不计 TP，宽松级免除方向惩罚计 TP
    gold_dir = [{"id": "gr2", "subject": "g-b", "object": "g-a", "predicate": "commissioned_by"}]
    sys_undir = [{"id": "sr2", "subj": "s-a", "obj": "s-b", "pred": "commissioned_by", "undirected": True}]
    res_undir = _score(gold_dir, sys_undir, g2s)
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
        {"id": "gr1", "subject": "g-work", "object": "g-artist", "predicate": "created_by"},
        {"id": "gr2", "subject": "g-work", "object": "g-artist", "predicate": "designed_by"},  # 同一端点对第二条谓词
        {"id": "gr3", "subject": "g-work", "object": "g-patron", "predicate": "commissioned_by"},  # 宾语未对齐
    ]
    # 模拟 GraphRAG/Onestep：主动语态自由文本谓词 (artist -> work)，与金标 (work -> artist) 方向相反且不在词表内
    sys_free = [
        {"id": "sr1", "subj": "s-artist", "obj": "s-work", "pred": "Guercino painted this work."},
        {"id": "sr2", "subj": "s-artist", "obj": "s-other", "pred": "Guercino lived in Cento."},
    ]

    res_free = _score(gold, sys_free, g2s, schema_constrained=False)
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
    assert res_free["error_attribution"]["has_endpoint_edge"] == 1 and res_free["error_attribution"]["missing_edge"] == 0

    # 模拟 Twostage（受控词表契约）：1 条命中 created_by，1 条字面 unmapped
    sys_schema = [
        {"id": "sr1", "subj": "s-work", "obj": "s-artist", "pred": "created_by"},
        {"id": "sr2", "subj": "s-work", "obj": "s-artist", "pred": "unmapped"},
    ]
    res_schema = _score(gold, sys_schema, g2s, schema_constrained=True)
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
    gold = [{"id": "gr1", "subject": "g-work", "object": "g-artist", "predicate": "created_by"}]
    g2s = {"g-work": "s-work", "g-artist": "s-artist", "g-patron": "s-patron"}
    sys_rels = [
        {"id": "sr1", "subj": "s-work", "obj": "s-artist", "pred": "created_by"},
        {"id": "sr2", "subj": "s-work", "obj": "s-artist", "pred": "designed_by"},
        {"id": "sr3", "subj": "s-work", "obj": "s-artist", "pred": "commissioned_by"},
        {"id": "sr4", "subj": "s-work", "obj": "s-patron", "pred": "patronized_by"},   # 金标里没有的一对
    ]
    res = _score(gold, sys_rels, g2s, schema_constrained=True)
    ep = res["endpoint_pair"]
    assert ep["sys_pairs_total"] == 2 and ep["tp"] == 1
    assert ep["fp"] == 1 and abs(ep["precision"] - 0.5) < 1e-9
    assert ep["edges_per_pair"] == 2.0                     # 4 条边落在 2 对上：只作描述，不计分
    assert res["strict"]["precision"] == 1 / 4             # 三元组仍按边计：分母是系统关系条数


def test_entity_pair_answer_includes_out_of_vocabulary_relations():
    """词表外的关系（谓词是原文写法）进实体对答案，不进三元组指标。"""
    gold = [{"id": "g1", "subject": "g-a", "object": "g-b", "predicate": "worked for"},
            {"id": "g2", "subject": "g-a", "object": "g-c", "predicate": "created_by"}]
    g2s = {"g-a": "s-a", "g-b": "s-b", "g-c": "s-c"}
    sys = [{"id": "s1", "subj": "s-a", "obj": "s-b", "pred": "worked for"},
           {"id": "s2", "subj": "s-a", "obj": "s-c", "pred": "created_by"}]
    res = _score(gold, sys, g2s, schema_constrained=True)
    assert res["endpoint_pair"]["tp"] == 2 and res["endpoint_pair"]["recall"] == 1.0
    assert res["endpoint_pair"]["gold_pairs_total"] == 2
    assert res["strict"]["tp"] == 1 and res["strict"]["fn"] == 0 and res["strict"]["recall"] == 1.0   # 三元组只算词表内的
    assert res["structural_validity"]["in_vocab_count"] == 1 and res["structural_validity"]["vocab_coverage_rate"] == 0.5


def test_triple_precision_denominator_excludes_system_unmapped_edges():
    """系统按契约把词表外的真关系标成 unmapped：这样的边不计入三元组精确率的分母，照常进实体对指标。"""
    gold = [{"id": "gr1", "subject": "g-a", "object": "g-b", "predicate": "created_by"}]
    g2s = {"g-a": "s-a", "g-b": "s-b"}
    sys = [{"id": "sr1", "subj": "s-a", "obj": "s-b", "pred": "created_by"},
           {"id": "sr2", "subj": "s-a", "obj": "s-b", "pred": "unmapped"},
           {"id": "sr3", "subj": "s-a", "obj": "s-b", "pred": "commissioned_by"}]
    res = _score(gold, sys, g2s, schema_constrained=True)
    assert res["strict"]["tp"] == 1 and res["strict"]["fp"] == 1 and res["strict"]["precision"] == 0.5
    assert res["structural_validity"]["literal_unmapped_count"] == 1 and res["structural_validity"]["literal_unmapped_rate"] == 1 / 3
    assert res["endpoint_pair"]["sys_pairs_total"] == 1 and res["endpoint_pair"]["tp"] == 1 and res["endpoint_pair"]["edges_per_pair"] == 3.0
