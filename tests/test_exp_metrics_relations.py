import pytest

from experiments.expkit import metrics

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
    g2s = {"g-p1": "s-p1", "g-w1": "s-w1"}
    sys_ = [{"id": "sr1", "subj": "s-p1", "obj": "s-w1", "pred": "created_by", "dir": "->"}]
    # 两条金标同端点同向、端点均映射成功 → 匹配协议或金标存在歧义，显式 raise 且消息含两条 id
    dup = [
        {"id": "gr1", "subj": "g-p1", "obj": "g-w1", "pred": "created_by", "dir": "->"},
        {"id": "gr3", "subj": "g-p1", "obj": "g-w1", "pred": "painted", "dir": "->"},
    ]
    with pytest.raises(ValueError) as ei:
        metrics.score_relations(dup, sys_, g2s)
    assert "gr1" in str(ei.value) and "gr3" in str(ei.value)

    # 端点未映射的金标在守卫之前跳过（不触发 raise），且自动计入 fn（tp 无法计入）
    unmapped = dup[:1] + [{"id": "gr2", "subj": "g-p1", "obj": "g-nope", "pred": "created_by", "dir": "->"}]
    res = metrics.score_relations(unmapped, sys_, g2s)
    assert res["strict"]["tp"] == 1 and res["strict"]["fn"] == 1
