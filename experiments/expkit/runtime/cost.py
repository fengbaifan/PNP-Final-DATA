"""成本核算（spec §5.4）：按系统/阶段聚合 tokens、调用、金额、时间（计价币种显式标注为 CNY，保留 usd 键向后兼容）。"""
from __future__ import annotations

CURRENCY = "CNY"
NUM = ("tokens_in", "tokens_out", "calls", "usd", "seconds")


def aggregate(logs: list[dict]) -> dict:
    """行必需键 system/stage（缺则 KeyError，属调用方契约错误）；NUM 键缺省计 0.0。
    run_id 不参与分组——同一 system 的多轮 run 在此合并，需要按 run 分账的报告层
    应先按 run_id 切分日志再分别调用。返回 {system: {currency: "CNY", cny: ..., NUM 合计...,
    stages: {stage: {NUM 合计...}}}}，顶层含显式币种、全部数值键与 stages 子字典。"""
    out: dict = {}
    for row in logs:
        sys_total = out.setdefault(
            row["system"],
            {"currency": CURRENCY} | {k: 0.0 for k in NUM} | {"stages": {}},
        )
        stage = sys_total["stages"].setdefault(row["stage"], {k: 0.0 for k in NUM})
        for k in NUM:
            sys_total[k] += row.get(k, 0.0)
            stage[k] += row.get(k, 0.0)
        sys_total["cny"] = sys_total["usd"]
    return out


def per_formal_relation(system_totals: dict, n_relations: int) -> dict:
    if n_relations <= 0:
        raise ValueError("n_relations 必须为正")
    res = {k: system_totals[k] / n_relations for k in NUM}
    res["cny"] = res["usd"]
    res["currency"] = CURRENCY
    return res
