"""成本核算（spec §5.4）：按系统/阶段聚合 tokens、调用、美元、时间。"""
from __future__ import annotations

NUM = ("tokens_in", "tokens_out", "calls", "usd", "seconds")


def aggregate(logs: list[dict]) -> dict:
    out: dict = {}
    for row in logs:
        sys_total = out.setdefault(row["system"],
                                   {k: 0.0 for k in NUM} | {"stages": {}})
        stage = sys_total["stages"].setdefault(row["stage"], {k: 0.0 for k in NUM})
        for k in NUM:
            sys_total[k] += row.get(k, 0.0)
            stage[k] += row.get(k, 0.0)
    return out


def per_formal_relation(system_totals: dict, n_relations: int) -> dict:
    if n_relations <= 0:
        raise ValueError("n_relations 必须为正")
    return {k: system_totals[k] / n_relations for k in NUM}
