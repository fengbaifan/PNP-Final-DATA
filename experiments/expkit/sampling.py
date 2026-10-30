"""确定性分层抽样：固定配额优先，其余按比例配额（最大余数法），
层内按 id 排序后 seeded 抽取（spec §4.1/§6.1）。固定配额不足时显式报错，
不静默缩样。

fixed_quotas 的键是 strata 各列的值按序用 "|" 连接的字符串：单 strata 时即该值
本身（如 "conflict"），多 strata 时形如 "15|b"（对应 strata=["chapter","kind"]）。
"""
from __future__ import annotations

import random
from collections import defaultdict


def stratified_sample(rows: list[dict], strata: list[str], total: int, seed: int,
                      id_key: str = "id",
                      fixed_quotas: dict[str, int] | None = None) -> list[str]:
    if total <= 0 or not rows:
        raise ValueError("total 与 rows 必须为正")
    groups: dict[tuple[str, ...], list[dict]] = defaultdict(list)
    for r in rows:
        groups[tuple(str(r.get(c, "?")) for c in strata)].append(r)
    # 1) 固定配额：先校验再钉住，非法或不足即显式报错
    fixed: dict[tuple[str, ...], int] = {}
    remaining = total
    for key_str, quota in (fixed_quotas or {}).items():
        if not isinstance(quota, int) or quota < 0:
            raise ValueError(f"固定配额 {key_str}={quota!r} 须为非负整数")
        key = tuple(key_str.split("|"))
        have = len(groups.get(key, []))
        if have < quota:
            raise ValueError(f"层 {key_str} 只有 {have} 行，不足固定配额 {quota}")
        fixed[key] = quota
        remaining -= quota
    if remaining < 0:
        raise ValueError(f"固定配额之和 {total - remaining} 超过样本总量 {total}")
    rest = [k for k in groups if k not in fixed]
    rest_rows = sum(len(groups[k]) for k in rest)
    quotas = dict(fixed)
    left = remaining
    if rest_rows:
        # 2) 比例基额：按行数占比取整（小层封顶全取）
        exact = {k: remaining * len(groups[k]) / rest_rows for k in rest}
        base = {k: min(len(groups[k]), int(exact[k])) for k in rest}
        quotas.update(base)
        left = remaining - sum(base.values())
        # 3) 余数补 1：按余数从大到小（同余数按键字典序）
        by_remainder = sorted(rest, key=lambda k: (-(exact[k] - int(exact[k])), str(k)))
        for key in by_remainder:
            if left <= 0:
                break
            if quotas[key] < len(groups[key]):
                quotas[key] += 1
                left -= 1
        # 4) 余额让给大层
        for key in sorted(rest, key=lambda k: (-len(groups[k]), str(k))):
            while left > 0 and quotas[key] < len(groups[key]):
                quotas[key] += 1
                left -= 1
    if left > 0:
        if total > len(rows):
            raise ValueError(f"样本总量 {total} 超过可用行数 {len(rows)}")
        raise ValueError(f"固定配额外仅剩 {rest_rows} 行可抽，还需 {left} 行"
                         "（检查 fixed_quotas 或调大 total）")
    rng = random.Random(seed)
    picked: list[str] = []
    for key, grp in sorted(groups.items()):
        ordered = sorted(grp, key=lambda r: str(r.get(id_key)))
        picked += [r[id_key] for r in rng.sample(ordered, quotas[key])]
    return picked
