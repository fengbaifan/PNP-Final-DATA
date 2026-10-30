from experiments.expkit import cost

LOGS = [
    {"system": "S-Full", "run_id": "r1", "stage": "S2", "tokens_in": 100, "tokens_out": 50,
     "calls": 3, "usd": 0.10, "seconds": 60},
    {"system": "S-Full", "run_id": "r1", "stage": "S6", "tokens_in": 10, "tokens_out": 5,
     "calls": 1, "usd": 0.01, "seconds": 20},
    {"system": "B0", "run_id": "r1", "stage": "oneshot", "tokens_in": 200, "tokens_out": 80,
     "calls": 2, "usd": 0.05, "seconds": 30},
]


def test_aggregate_by_system_and_stage():
    agg = cost.aggregate(LOGS)
    assert agg["S-Full"]["usd"] == 0.11 and agg["S-Full"]["calls"] == 4
    assert agg["S-Full"]["stages"]["S2"]["tokens_in"] == 100
    assert agg["B0"]["usd"] == 0.05
    per = cost.per_formal_relation(agg["S-Full"], n_relations=22)
    assert abs(per["usd"] - 0.005) < 1e-12
