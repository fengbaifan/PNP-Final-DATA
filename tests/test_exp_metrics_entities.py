from experiments.expkit.analysis import metrics
GOLD = {"g1": {"type": "person"}, "g2": {"type": "work"}, "g3": {"type": "place"}}
SYS = {"s1": {"type": "person"}, "s2": {"type": "work"}, "s3": {"type": "term"},
       "s4": {"type": "person"}}
# 匹配：g1↔s1（类型对），g2↔s2（类型对），g3 无匹配；s3、s4 无匹配
MATCHES = [{"gold_id": "g1", "sys_id": "s1"}, {"gold_id": "g2", "sys_id": "s2"}]


def test_entity_prf_counts_matches_with_type():
    res = metrics.score_entities(GOLD, SYS, MATCHES)
    assert res["tp"] == 2 and res["fp"] == 2 and res["fn"] == 1
    assert abs(res["precision"] - 0.5) < 1e-9
    assert abs(res["recall"] - 2 / 3) < 1e-9
    assert abs(res["f1"] - 4 / 7) < 1e-9


def test_type_mismatch_is_not_tp():
    bad = [{"gold_id": "g1", "sys_id": "s3"}]
    res = metrics.score_entities(GOLD, SYS, bad)
    assert res["tp"] == 0 and res["type_errors"] == 1
    assert res["fp"] == 3 and res["fn"] == 2  # 错配对计入 type_errors，不占 fp/fn


def test_relaxed_entity_prf_for_untyped_systems():
    """B2 等无类型框架系统（type=''）在严格级记入 type_errors，在宽松级（relaxed）正常计 TP。"""
    b2_sys = {"s1": {"type": ""}, "s2": {"type": ""}, "s3": {"type": ""}}
    res = metrics.score_entities(GOLD, b2_sys, MATCHES)
    assert res["tp"] == 0 and res["type_errors"] == 2
    assert res["relaxed"]["tp"] == 2
    assert res["relaxed"]["fp"] == 1
    assert res["relaxed"]["fn"] == 1
    assert abs(res["relaxed"]["precision"] - 2 / 3) < 1e-9
    assert abs(res["relaxed"]["recall"] - 2 / 3) < 1e-9
