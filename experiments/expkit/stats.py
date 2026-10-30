"""统计工具（spec §10）：Wilson 95% CI、bootstrap F1 CI、McNemar 精确检验、Holm。"""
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


def _f1(gold: list[bool], pred: list[bool]) -> float:
    tp = sum(1 for g, p in zip(gold, pred) if g and p)
    fp = sum(1 for g, p in zip(gold, pred) if not g and p)
    fn = sum(1 for g, p in zip(gold, pred) if g and not p)
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    return 2 * prec * rec / (prec + rec) if prec + rec else 0.0


def bootstrap_metric_ci(gold: list[bool], pred: list[bool], metric: str = "f1",
                        n_boot: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    """经验 bootstrap 的 95% CI。

    分位数采用索引法：对排序后的 vals 取 vals[int(q*n_boot)]（hi 侧夹在
    n_boot-1 内），非 numpy 百分位的线性插值——与 scipy/numpy.quantile
    交叉核对时属口径差异，非实现错误。

    返回三元组 (lo, hi, point)：lo/hi 为 bootstrap 分布的 2.5%/97.5% 分位，
    point 为原始全量样本上的点估计。
    """
    if metric != "f1":
        raise ValueError("仅实现 f1；其他指标按需扩展")
    if len(gold) != len(pred):
        raise ValueError(f"gold/pred 长度不一致：{len(gold)} vs {len(pred)}")
    fn = _f1
    point = fn(gold, pred)
    rng = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        idx = [rng.randrange(len(gold)) for _ in range(len(gold))]
        vals.append(fn([gold[i] for i in idx], [pred[i] for i in idx]))
    vals.sort()
    lo = vals[int(0.025 * n_boot)]
    hi = vals[min(n_boot - 1, int(0.975 * n_boot))]
    return (lo, hi, point)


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
