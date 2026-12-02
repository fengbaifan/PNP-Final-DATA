"""统计工具：Wilson 95% 区间、段级成对块重采样（也给单系统的区间）、McNemar 精确检验、Holm 步降校正。"""
from __future__ import annotations

import math
import random

Z95 = 1.959963984540054


def wilson_ci(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    """Wilson 闭式区间（默认 95%）。

    边界行为：
    - k=0 时下界恰为 0.0（闭式解在 p̂=0 处退化为中心减半宽=0）。
    - k=n 时上界理论上为 1.0，但受 IEEE 双精度舍入影响，可能为 1-ulp
      低于 1.0（如 0.9999999999999999）。报告层格式化时勿做 ==1.0 判等。
    """
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (centre - half, centre + half)


def prf_from_counts(tp: float, fp: float, fn: float) -> tuple[float, float, float]:
    p = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    r = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * p * r / (p + r)) if (p + r) > 0 else 0.0
    return p, r, f1


def paired_cluster_bootstrap(
    clusters: list,
    eval_fn_a,
    eval_fn_b=None,
    *,
    n_boot: int = 2000,
    seed: int = 0,
) -> dict:
    """通用段级成对块重采样 Bootstrap（支持跨段去重实体/关系图的 F1 CI 与两系统配对差值检验，M15）。

    - `clusters`：重采样单元列表（如各窗口的 `segment_id`）；
    - `eval_fn_a(sampled_clusters) -> float`：在重采样段列表上返回标量指标（如系统 A 的 F1）；
    - `eval_fn_b(sampled_clusters) -> float`（可选）：同批重采样段上返回系统 B 的指标；提供时额外返回
      成对差值 `diff = A - B` 的 `(lo, hi, point)` 与双侧经验 p 值 `p_two_sided`。
    """
    if not clusters:
        raise ValueError("clusters 不能为空")
    if n_boot <= 0:
        raise ValueError(f"n_boot 须为正整数：{n_boot}")
    k = len(clusters)
    pt_a = float(eval_fn_a(clusters))
    pt_b = float(eval_fn_b(clusters)) if eval_fn_b is not None else None

    rng = random.Random(seed)
    vals_a: list[float] = []
    vals_b: list[float] = []
    diffs: list[float] = []
    for _ in range(n_boot):
        sampled = [clusters[rng.randrange(k)] for _ in range(k)]
        va = float(eval_fn_a(sampled))
        vals_a.append(va)
        if eval_fn_b is not None:
            vb = float(eval_fn_b(sampled))
            vals_b.append(vb)
            diffs.append(va - vb)

    vals_a.sort()
    lo_i = int(0.025 * n_boot)
    hi_i = min(n_boot - 1, int(0.975 * n_boot))
    out: dict = {
        "a": (vals_a[lo_i], vals_a[hi_i], pt_a),
    }
    if eval_fn_b is not None and pt_b is not None:
        vals_b.sort()
        diffs_sorted = sorted(diffs)
        pt_diff = pt_a - pt_b
        # 中心化自举假设检验（H0: diff = 0）：2 * min(P(diff* <= 0), P(diff* >= 0))
        le_zero = sum(1 for d in diffs if d <= 0.0) / n_boot
        ge_zero = sum(1 for d in diffs if d >= 0.0) / n_boot
        p_val = min(1.0, 2.0 * min(le_zero, ge_zero))
        out["b"] = (vals_b[lo_i], vals_b[hi_i], pt_b)
        out["diff"] = (diffs_sorted[lo_i], diffs_sorted[hi_i], pt_diff)
        out["p_two_sided"] = p_val
    return out


def mcnemar_exact(b: int, c: int) -> float:
    """McNemar 精确检验（基于二项分布）。

    双侧 p = 2 × 下尾 P(X<=min(b,c))，并 cap 于 1.0。极端分歧（n 大且
    min(b,c) 极小）下尾概率可能下溢到 0.0，报告层应呈现为 "p < 阈值"
    而非 "p = 0.0"。
    """
    n, k = b + c, min(b, c)
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(0, k + 1)) / (2 ** n)
    return min(1.0, 2 * tail)


def holm(pvalues: list[float]) -> list[float]:
    """Holm 步降校正（spec §10 多重比较），返回与输入同序的校正 p 值。"""
    m = len(pvalues)
    order = sorted(range(m), key=lambda i: pvalues[i])
    adj = [0.0] * m
    running = 0.0
    for rank, idx in enumerate(order):
        running = max(running, (m - rank) * pvalues[idx])
        adj[idx] = min(1.0, running)
    return adj
