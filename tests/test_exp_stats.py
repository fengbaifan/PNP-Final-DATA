import pytest

from experiments.expkit.analysis import stats
def test_wilson_known_value():
    lo, hi = stats.wilson_ci(8, 10)
    # 已知值（z=1.96, p̂=0.8, n=10）：约 (0.490, 0.943)
    assert abs(lo - 0.490) < 0.01 and abs(hi - 0.943) < 0.01
    assert stats.wilson_ci(0, 0) == (0.0, 0.0)
    # k=n 边界：上界因 IEEE 双精度可能为 1-ulp 低于 1.0，但绝不超过 1.0
    assert stats.wilson_ci(10, 10)[1] <= 1.0


def test_bootstrap_f1_ci_deterministic_and_brackets():
    import random
    rng = random.Random(0)
    gold = [rng.random() < 0.7 for _ in range(200)]
    pred = [g if rng.random() < 0.8 else not g for g in gold]
    r1 = stats.bootstrap_metric_ci(gold, pred, metric="f1", n_boot=500, seed=1)
    r2 = stats.bootstrap_metric_ci(gold, pred, metric="f1", n_boot=500, seed=1)
    assert r1 == r2
    lo, hi, point = r1
    assert lo <= point <= hi
    # 换 seed 应改变重采样，(lo, hi) 不全等
    lo2, hi2, _ = stats.bootstrap_metric_ci(gold, pred, metric="f1", n_boot=500, seed=2)
    assert (lo, hi) != (lo2, hi2)
    # 长度守卫：gold/pred 不等长直接拒绝
    with pytest.raises(ValueError, match="长度不一致"):
        stats.bootstrap_metric_ci([True] * 10, [True] * 9, metric="f1", n_boot=50)


def test_mcnemar_exact_known_value():
    # b=1, c=9：精确二项 p = 2 * P(X<=1 | n=10, 0.5) = 2*(1+10)/1024 ≈ 0.02148
    p = stats.mcnemar_exact(b=1, c=9)
    assert abs(p - 22 / 1024) < 1e-12
    assert stats.mcnemar_exact(0, 0) == 1.0
    # b=c：对称分歧，双侧 p 触及 cap 恰为 1.0
    assert stats.mcnemar_exact(5, 5) == 1.0


def test_holm_known_values():
    adj = stats.holm([0.01, 0.04, 0.03])
    # 排序 0.01(×3)=0.03, 0.03(×2)=0.06, 0.04(×1)=0.04→runmax=0.06
    assert adj == [0.03, 0.06, 0.06]
    assert stats.holm([0.5]) == [0.5]
    assert stats.holm([]) == []
