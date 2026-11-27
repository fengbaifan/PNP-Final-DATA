from experiments.expkit.runtime import cost
LOGS = [
    {"system": "Ours-Full", "run_id": "r1", "stage": "S2", "tokens_in": 100, "tokens_out": 50,
     "calls": 3, "usd": 0.10, "seconds": 60},
    {"system": "Ours-Full", "run_id": "r1", "stage": "S6", "tokens_in": 10, "tokens_out": 5,
     "calls": 1, "usd": 0.01, "seconds": 20},
    {"system": "Onestep", "run_id": "r1", "stage": "onestep", "tokens_in": 200, "tokens_out": 80,
     "calls": 2, "usd": 0.05, "seconds": 30},
    # 缺 usd/seconds 键：钉住 NUM 键 get 缺省计 0.0；且与 r1 跨 run 合入同一 system 合计
    {"system": "Onestep", "run_id": "r2", "stage": "onestep", "tokens_in": 20, "tokens_out": 8,
     "calls": 1},
]


def test_aggregate_by_system_and_stage():
    agg = cost.aggregate(LOGS)
    assert abs(agg["Ours-Full"]["usd"] - 0.11) < 1e-9 and agg["Ours-Full"]["calls"] == 4
    assert agg["Ours-Full"]["currency"] == "CNY" and abs(agg["Ours-Full"]["cny"] - 0.11) < 1e-9
    assert agg["Ours-Full"]["stages"]["S2"]["tokens_in"] == 100
    assert agg["Onestep"]["usd"] == 0.05 and agg["Onestep"]["seconds"] == 30
    assert agg["Onestep"]["calls"] == 3 and agg["Onestep"]["tokens_in"] == 220
    per = cost.per_formal_relation(agg["Ours-Full"], n_relations=22)
    assert abs(per["usd"] - 0.005) < 1e-12 and per["currency"] == "CNY"
