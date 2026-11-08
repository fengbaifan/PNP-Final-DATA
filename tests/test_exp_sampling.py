import pytest

from experiments.expkit.audit import sampling
ROWS = ([{"id": f"r{i}", "chapter": "7", "kind": "a"} for i in range(30)]
        + [{"id": f"r{i}", "chapter": "15", "kind": "b"} for i in range(30, 50)])


def test_stratified_deterministic_and_proportional():
    ids1 = sampling.stratified_sample(ROWS, strata=["chapter"], total=20, seed=42)
    ids2 = sampling.stratified_sample(ROWS, strata=["chapter"], total=20, seed=42)
    assert ids1 == ids2                       # 确定性
    assert len(ids1) == 20
    assert len(set(ids1)) == 20               # 无重复
    by = {}
    for r in ROWS:
        if r["id"] in ids1:
            by[r["chapter"]] = by.get(r["chapter"], 0) + 1
    assert by == {"7": 12, "15": 8}           # 30:20 比例配额（最大余数法）


def test_fixed_quotas_pin_tiny_stratum():
    rows = ([{"id": f"a{i}", "k": "same"} for i in range(50)]
            + [{"id": f"b{i}", "k": "new"} for i in range(50)]
            + [{"id": f"c{i}", "k": "conflict"} for i in range(8)])
    ids = sampling.stratified_sample(rows, strata=["k"], total=20, seed=3,
                                     fixed_quotas={"conflict": 8, "same": 6})
    by = {}
    for r in rows:
        if r["id"] in ids:
            by[r["k"]] = by.get(r["k"], 0) + 1
    assert by == {"same": 6, "new": 6, "conflict": 8}  # 固定层钉住，余额按比例


def test_fixed_quota_insufficient_raises():
    rows = [{"id": f"c{i}", "k": "conflict"} for i in range(3)]
    try:
        sampling.stratified_sample(rows, strata=["k"], total=3, seed=1,
                                   fixed_quotas={"conflict": 5})
        raised = False
    except ValueError:
        raised = True
    assert raised


def test_small_stratum_takes_all_and_raises_on_impossible():
    rows = [{"id": "a", "k": "x"}] + [{"id": f"b{i}", "k": "y"} for i in range(9)]
    ids = sampling.stratified_sample(rows, strata=["k"], total=10, seed=1)
    assert set(ids) == {r["id"] for r in rows}  # 小层全取
    try:
        sampling.stratified_sample(rows[:1], strata=["k"], total=5, seed=1)
        raised = False
    except ValueError:
        raised = True
    assert raised


def test_multi_strata_composite_fixed_quota():
    ids = sampling.stratified_sample(ROWS, strata=["chapter", "kind"], total=15,
                                     seed=7, fixed_quotas={"15|b": 5})
    assert len(ids) == 15
    assert len(set(ids)) == 15
    by = {}
    for r in ROWS:
        if r["id"] in ids:
            key = (r["chapter"], r["kind"])
            by[key] = by.get(key, 0) + 1
    assert by == {("7", "a"): 10, ("15", "b"): 5}  # 复合键 "15|b" 恰好钉住 5


def test_seed_changes_selection_and_quota_type_validated():
    a = sampling.stratified_sample(ROWS, strata=["chapter"], total=20, seed=42)
    b = sampling.stratified_sample(ROWS, strata=["chapter"], total=20, seed=43)
    assert a != b                                   # 换 seed 产出不同列表
    with pytest.raises(ValueError, match="须为非负整数"):
        sampling.stratified_sample(ROWS, strata=["chapter"], total=20, seed=42,
                                   fixed_quotas={"7": "8"})  # 字符串配额被拒绝
