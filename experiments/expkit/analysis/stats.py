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
    """封闭固定样本集上的经验 bootstrap 95% CI（仅适用于固定题本二分类，如 QA 题集）。

    警告（M15）：开放实体/关系抽取中系统侧假阳性（FP）规模可变、条目宇宙不固定，
    严禁将本函数用于开放抽取 F1（否则会退化为召回率变换区间）；开放抽取须使用下方的
    `cluster_bootstrap_counts` 或 `paired_cluster_bootstrap` 按原文段落块重采样。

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


def _prf_from_counts(tp: float, fp: float, fn: float) -> tuple[float, float, float]:
    p = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    r = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * p * r / (p + r)) if (p + r) > 0 else 0.0
    return p, r, f1


def cluster_bootstrap_counts(
    cluster_counts: list[tuple[float, float, float]],
    n_boot: int = 2000,
    seed: int = 0,
) -> dict[str, tuple[float, float, float]]:
    """开放抽取段级块重采样 Bootstrap 95% CI（M15）。

    `cluster_counts` 每项为一个重采样单元（如 37 个窗口段之一）上的 `(tp, fp, fn)` 贡献。
    每次有放回抽取 `K = len(cluster_counts)` 个段，累加 `(tp, fp, fn)` 后重算 P / R / F1，
    完整保留系统假阳性波动与段内事实相关性。返回 `{"precision": (lo, hi, pt), "recall": ..., "f1": ...}`。
    """
    if not cluster_counts:
        raise ValueError("cluster_counts 不能为空")
    if n_boot <= 0:
        raise ValueError(f"n_boot 须为正整数：{n_boot}")
    k = len(cluster_counts)
    tot_tp = sum(c[0] for c in cluster_counts)
    tot_fp = sum(c[1] for c in cluster_counts)
    tot_fn = sum(c[2] for c in cluster_counts)
    pt_p, pt_r, pt_f1 = _prf_from_counts(tot_tp, tot_fp, tot_fn)

    rng = random.Random(seed)
    p_vals, r_vals, f1_vals = [], [], []
    for _ in range(n_boot):
        b_tp = b_fp = b_fn = 0.0
        for _ in range(k):
            tp_i, fp_i, fn_i = cluster_counts[rng.randrange(k)]
            b_tp += tp_i
            b_fp += fp_i
            b_fn += fn_i
        bp, br, bf1 = _prf_from_counts(b_tp, b_fp, b_fn)
        p_vals.append(bp)
        r_vals.append(br)
        f1_vals.append(bf1)

    p_vals.sort()
    r_vals.sort()
    f1_vals.sort()
    lo_i = int(0.025 * n_boot)
    hi_i = min(n_boot - 1, int(0.975 * n_boot))
    return {
        "precision": (p_vals[lo_i], p_vals[hi_i], pt_p),
        "recall": (r_vals[lo_i], r_vals[hi_i], pt_r),
        "f1": (f1_vals[lo_i], f1_vals[hi_i], pt_f1),
    }


def paired_cluster_bootstrap(
    clusters: list,
    eval_fn_a,
    eval_fn_b=None,
    *,
    n_boot: int = 2000,
    seed: int = 0,
) -> dict:
    """通用段级成对块重采样 Bootstrap（支持跨段去重实体/关系图的 F1 CI 与两系统配对差值检验，M15）。

    - `clusters`：重采样单元列表（如 37 个窗口 `segment_id`）；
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
