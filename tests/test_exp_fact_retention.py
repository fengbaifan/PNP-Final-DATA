from __future__ import annotations

import json

from experiments.scoring import fact_retention, judge_layer


class ScriptJudge:
    def __init__(self, responses: list[str]):
        self.responses = list(responses)
        self.calls = 0

    def chat(self, messages, temperature=0.0, max_tokens=None):
        resp = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        return resp, {"prompt_tokens": 20, "completion_tokens": 10}


def test_fact_retention_auto_zero_without_llm_call():
    sj = ScriptJudge(['{"entailment": 1, "epistemic_preserved": true, "reason": "不应被调"}'])
    metric = fact_retention.FactRetentionMetric(sj)
    stmt = {
        "statement_id": "st1",
        "statement_kind": "relational",
        "quote": "Malvasia denied that Ludovisi commissioned the fresco.",
        "subj": "g_fresco",
        "pred": "commissioned_by",
        "obj": "g_ludovisi",
        "polarity": "negated",
        "modality": "attributed",
        "attribution": "Malvasia",
    }
    ctx = fact_retention.build_statement_subgraph_context(
        stmt, g2s={}, sys_entities={"s1": {"name": "Other", "type": "person"}}, sys_relations=[]
    )
    assert ctx is None
    res = metric.measure(stmt, ctx)
    assert res["score"] == 0.0
    assert res["epistemic_preserved"] is False
    assert res["auto_zero"] is True
    assert sj.calls == 0


def test_score_fact_retention_dual_judges_and_epistemic_fidelity(tmp_path):
    stmts = [
        {
            "statement_id": "st_aff",
            "statement_kind": "relational",
            "quote": "Guercino painted Saint Petronilla in 1623.",
            "subj": "g_work",
            "pred": "created_by",
            "obj": "g_artist",
            "polarity": "affirmed",
            "modality": "factual",
            "attribution": "",
        },
        {
            "statement_id": "st_neg",
            "statement_kind": "relational",
            "quote": "Urban VIII did not renew Guercino's stipend.",
            "subj": "g_urban",
            "pred": "patron_of",
            "obj": "g_artist",
            "polarity": "negated",
            "modality": "factual",
            "attribution": "",
        },
        {
            "statement_id": "st_gen",
            "statement_kind": "generalization",
            "quote": "Baroque patronage shifted dramatically.",
        },
    ]
    subgraphs = {
        "B2": {
            "g2s": {"g_work": "s_w", "g_artist": "s_a", "g_urban": "s_u"},
            "entities": {
                "s_w": {"name": "Saint Petronilla", "type": ""},
                "s_a": {"name": "Guercino", "type": ""},
                "s_u": {"name": "Urban VIII", "type": ""},
            },
            "entity_meta": {
                "s_w": {"description": "Altarpiece painted by Guercino in 1623."},
            },
            "relations": [
                {"relation_id": "r1", "subject_id": "s_u", "object_id": "s_a", "predicate": "patronized"},
            ],
        }
    }

    ja = ScriptJudge([
        '{"entailment": 1, "epistemic_preserved": null, "reason": "节点描述完整覆盖"}',
        '{"entailment": 0, "epistemic_preserved": false, "reason": "把否定错误翻转成了肯定赞助边"}',
    ])
    jb = ScriptJudge([
        '{"entailment": 1, "epistemic_preserved": null, "reason": "一致"}',
        '{"entailment": 1, "epistemic_preserved": true, "reason": "分歧测试"}',
    ])
    rt_a = judge_layer.JudgeRuntime("judge_a", fact_retention_metric=fact_retention.FactRetentionMetric(ja))
    rt_b = judge_layer.JudgeRuntime("judge_b", fact_retention_metric=fact_retention.FactRetentionMetric(jb))

    summary = fact_retention.score_fact_retention(stmts, subgraphs, [rt_a, rt_b], tmp_path / "out")
    # generalization 自动排除，仅评 2 条（st_aff, st_neg）
    assert summary["B2"]["n_statements"] == 2
    assert abs(summary["B2"]["fact_retention_rate"] - 0.75) < 1e-9
    assert summary["B2"]["n_epistemic_marked"] == 1
    assert abs(summary["B2"]["epistemic_fidelity_rate"] - 0.5) < 1e-9
    assert summary["B2"]["disputes"] == 1

    # 校验 JudgeRuntime.run_metric 分派接口
    rt_single = judge_layer.JudgeRuntime(
        "judge_single",
        fact_retention_metric=fact_retention.FactRetentionMetric(
            ScriptJudge(['{"entailment": 0.5, "epistemic_preserved": null, "reason": "部分保留"}'])
        ),
    )
    out = rt_single.run_metric("fact_retention", {"statement": stmts[0], "subgraph_context": "[节点] s_w: Saint Petronilla"})
    assert out["score"] == 0.5
    assert json.loads((tmp_path / "out" / "fact-retention-summary.json").read_text(encoding="utf-8"))["B2"]["disputes"] == 1
