import csv
import json

import pytest

pytest.importorskip("deepeval")

from experiments.scoring import judge_layer as jl


class FakeFaith:
    def __init__(self, score, reason="ok"):
        self.score, self.reason = score, reason
    def measure(self, test_case):
        return self


class FakeGEval:
    def __init__(self, score):
        self.score, self.reason = score, "rubric"
    def measure(self, test_case):
        return self


def test_e3_flow_two_judges_and_dispute(tmp_path):
    answers = [
        {"question_id": "q1", "qtype": "multi", "condition": "KB",
         "answer": "桂尔奇诺 [1]"},
        {"question_id": "q2", "qtype": "qualifier", "condition": "KB",
         "answer": "约1665年 [1]"},
        {"question_id": "q3", "qtype": "single", "condition": "KB",
         "answer": "Guercino"},
        {"question_id": "q4", "qtype": "unsupported", "condition": "KB",
         "answer": "书中无据"},
    ]
    qa = {r["question_id"]: r for r in [
        {"question_id": "q1", "qtype": "multi", "question": "…",
         "gold_answer": "桂尔奇诺", "gold_aliases": ["Guercino"],
         "gold_evidence": [], "qualifiers_expected": []},
        {"question_id": "q2", "qtype": "qualifier", "question": "…",
         "gold_answer": "约1665年", "gold_aliases": [],
         "gold_evidence": [], "qualifiers_expected": ["time=约1665年"]},
        {"question_id": "q3", "qtype": "single", "question": "…",
         "gold_answer": "Guercino", "gold_aliases": ["Guercino"],
         "gold_evidence": [], "qualifiers_expected": []},
        {"question_id": "q4", "qtype": "unsupported", "question": "…",
         "gold_answer": "书内无据", "gold_aliases": [],
         "gold_evidence": [], "qualifiers_expected": []},
    ]}
    contexts = {r: [] for r in qa}          # 空上下文（C1 型）
    out = tmp_path

    class FakeQual:
        def measure(self, answer, qualifiers):
            return {"score": 1.0, "verdicts": []}

    # 双裁判对 q1 的 GEval 给出 1.0 与 0.2 → 分歧入队
    multihop_seq = [FakeGEval(1.0), FakeGEval(0.2)]
    j1 = jl.JudgeRuntime(name="judge_a", multihop_factory=lambda: multihop_seq.pop(0),
                         faith_factory=lambda: FakeFaith(1.0),
                         qualifier_metric=FakeQual())
    j2 = jl.JudgeRuntime(name="judge_b", multihop_factory=lambda: FakeGEval(0.2),
                         faith_factory=lambda: FakeFaith(1.0),
                         qualifier_metric=FakeQual())
    jl.score_e3(answers=answers, qa=qa, contexts=contexts, judges=[j1, j2],
                out_dir=out, conditions=["KB"])

    judg = [json.loads(x) for x in
            (out / "judgements.jsonl").read_text(encoding="utf-8").splitlines()]
    metrics = {(j["judge"], j["question_id"], j["metric"]) for j in judg}
    assert ("judge_a", "q1", "multi_hop_correctness") in metrics
    assert ("judge_b", "q2", "qualifier_preservation") in metrics
    # 空上下文：faithfulness 一律跳过；引证虽有标记但上下文为空也不判
    assert not any(j["metric"] == "faithfulness" for j in judg)
    assert not any(j["metric"] == "citation_validity" for j in judg)
    with open(out / "disputes.csv", encoding="utf-8-sig", newline="") as fh:
        disputes = list(csv.DictReader(fh))
    assert any(d["question_id"] == "q1" for d in disputes)
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert "KB" in summary and (out / "judge-cost.jsonl").exists()


def test_e1_evidence_support_batch(tmp_path):
    runs = tmp_path
    from pathlib import Path
    run = Path(runs) / "Ours-Full" / "r1"
    run.mkdir(parents=True)
    with open(run / "entities.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["entity_id", "name", "type"])
        w.writeheader()
        w.writerow({"entity_id": "units/works/w1", "name": "祭坛画", "type": "work"})
        w.writerow({"entity_id": "units/persons/g1", "name": "Guercino", "type": "person"})
    with open(run / "relations.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["relation_id", "subject_id", "object_id",
                                           "predicate", "direction", "origin"])
        w.writeheader()
        w.writerow({"relation_id": "rel-1", "subject_id": "units/works/w1",
                    "object_id": "units/persons/g1", "predicate": "created_by",
                    "direction": "->", "origin": "book"})
    with open(run / "evidence.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["item_id", "source_file", "source_span"])
        w.writeheader()
        w.writerow({"item_id": "rel-1", "source_file": "a.md",
                    "source_span": "L1-2"})

    class OkMetric:
        name = "evidence_support"
        def __init__(self):
            self.calls = []
        def measure(self, fact, span_text):
            self.calls.append((fact, span_text)); return {"score": 1, "supported": True}

    m = OkMetric()
    out = tmp_path / "out"
    jl.score_e1(runs_root=runs, systems=["Ours-Full"], metric=m,
                resolver=lambda f, s: "span text", out_dir=out)
    csv_out = list(csv.DictReader(open(out / "evidence-support.csv", encoding="utf-8-sig")))
    assert csv_out[0]["system"] == "Ours-Full" and csv_out[0]["n"] == "1"
    assert csv_out[0]["rate"] == "1.0"
    assert "created_by" in m.calls[0][0]

    # 无 evidence.csv 的系统（B0–B3）：n=0 行 + evidence N/A 注记
    (tmp_path / "GraphRAG" / "r1").mkdir(parents=True)
    jl.score_e1(runs_root=runs, systems=["GraphRAG"], metric=m,
                resolver=lambda f, s: "span text", out_dir=out)
    csv_out = list(csv.DictReader(open(out / "evidence-support.csv", encoding="utf-8-sig")))
    b2 = next(r for r in csv_out if r["system"] == "GraphRAG")
    assert b2["n"] == "0" and "evidence N/A" in b2["note"]


def test_predicate_mapping_cache_and_none(tmp_path):
    class MapJudge:
        def __init__(self):
            self.calls = []
        def __call__(self, pred, candidates):
            self.calls.append(pred)
            return "created_by" if pred == "painted for" else None
    cache = {}
    mj = MapJudge()
    out = jl.map_predicates(["painted for", "painted for", "studied under"],
                            candidates=["created_by", "cites"],
                            judge=mj, cache=cache)
    assert out == {"painted for": "created_by", "studied under": None}
    assert len(cache) == 2                     # 重复谓词走缓存
    assert len(mj.calls) == 2                  # 重复项未重复判
    (tmp_path / "predicate-map.csv").write_text("", encoding="utf-8")


def test_run_metric_dispatch_by_type():
    class M:
        def __init__(self, ret):
            self.ret, self.calls = ret, []
        def measure(self, *a):
            self.calls.append(a)
            return self.ret

    qual = M({"score": 1.0, "verdicts": []})
    evid = M({"score": 1, "supported": True})
    j = jl.JudgeRuntime(name="judge_a", qualifier_metric=qual, evidence_metric=evid)
    r1 = j.run_metric("qualifier_preservation",
                      {"answer": "答", "qualifiers": ["time=约1665年"]})
    r2 = j.run_metric("evidence_support", {"fact": "f", "span_text": "s"})
    assert r1["score"] == 1.0 and r2["score"] == 1
    assert qual.calls == [("答", ["time=约1665年"])]
    assert evid.calls == [("f", "s")]
    with pytest.raises(ValueError):
        j.run_metric("no_such_type", {})
