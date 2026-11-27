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


def test_main_e1_scores_evidence_rows_read_from_each_round(tmp_path, monkeypatch):
    """命令入口对照用例：--mode e1 自己枚举系统、读各轮的证据表与实体表；目录里没有证据表的系统记 N/A，不报错。"""
    from experiments.runners import common

    common.write_run_dir(
        tmp_path / "runs" / "Ours-Full" / "r1",
        entities=[{"entity_id": "w1", "name": "祭坛画", "type": "work"},
                  {"entity_id": "g1", "name": "Guercino", "type": "person"}],
        relations=[{"relation_id": "rel-1", "subject_id": "w1", "object_id": "g1",
                    "predicate": "created_by", "direction": "->", "origin": "book"}],
        qualifiers=[],
        evidence=[{"item_id": "rel-1", "source_file": "a.md", "source_span": "L1-2"}],
        cost_rows=[])
    (tmp_path / "runs" / "GraphRAG" / "r1").mkdir(parents=True)    # 没有证据表的系统

    class Metric:
        def __init__(self):
            self.calls = []

        def measure(self, fact, span_text):
            self.calls.append((fact, span_text))
            return {"score": 1, "supported": True}

    metric = Metric()
    runtime = jl.JudgeRuntime("judge_a", evidence_metric=metric)
    monkeypatch.setattr(jl.JudgeRuntime, "build",
                        classmethod(lambda cls, name, models_path=None, resolver=None: runtime))

    out = tmp_path / "out"
    jl.main(["--mode", "e1", "--runs", str(tmp_path / "runs"),
             "--sources", str(tmp_path), "--out", str(out)])

    with open(out / "evidence-support.csv", encoding="utf-8-sig", newline="") as fh:
        rows = {r["system"]: r for r in csv.DictReader(fh)}
    assert rows["Ours-Full"]["n"] == "1" and rows["Ours-Full"]["rate"] == "1.0"
    assert "evidence N/A" in rows["GraphRAG"]["note"]
    # 默认 --judges judge_a,judge_b 同跑双裁判，各判 1 次
    assert [c[0] for c in metric.calls] == ["祭坛画 created_by Guercino"] * 2


def test_main_map_predicates_without_a_window_reads_book_relations_only(tmp_path, monkeypatch):
    """谓词映射不带 --windows 时是全章口径：origin=external 的扩展关系不进映射，与其他回退分支同一口径。"""
    from experiments.runners import common

    common.write_run_dir(
        tmp_path / "runs" / "Ours-Full" / "r1",
        entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"},
                  {"entity_id": "e2", "name": "Cento", "type": "place"}],
        relations=[{"relation_id": "r-book", "subject_id": "e1", "object_id": "e2",
                    "predicate": "painted for", "direction": "->", "origin": "book"},
                   {"relation_id": "r-ext", "subject_id": "e1", "object_id": "e2",
                    "predicate": "sourced from", "direction": "->", "origin": "external"}],
        qualifiers=[], evidence=[], cost_rows=[])
    pred_json = tmp_path / "predicates.json"
    pred_json.write_text(json.dumps({"domain_range": {"created_by": {}}}), encoding="utf-8")

    asked = []

    class Judge:
        def chat(self, messages, temperature=0.0, max_tokens=None):
            asked.append(messages[0]["content"])
            return '{"controlled": null}', {}      # 表内没有相容谓词

    runtime = jl.JudgeRuntime("judge_a")
    runtime.judge_llm = Judge()
    monkeypatch.setattr(jl.JudgeRuntime, "build",
                        classmethod(lambda cls, name, models_path=None, resolver=None: runtime))

    out = tmp_path / "out"
    jl.main(["--mode", "map-predicates", "--runs", str(tmp_path / "runs"),
             "--systems", "Ours-Full", "--predicates", str(pred_json), "--out", str(out)])

    with open(out / "predicate-map.csv", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert [r["system_predicate"] for r in rows] == ["painted for"]   # 外部关系的谓词不进映射
    assert len(asked) == 1 and "painted for" in asked[0]


def test_main_e1_runs_dual_judges_and_writes_per_judge_and_disputes(tmp_path, monkeypatch):
    """M7 回归：--mode e1 支持双异源裁判同跑，输出分裁判统计与分歧队列，不再硬截首个同族裁判。"""
    from experiments.runners import common

    common.write_run_dir(
        tmp_path / "runs" / "Ours-Full" / "r1",
        entities=[{"entity_id": "w1", "name": "祭坛画", "type": "work"},
                  {"entity_id": "g1", "name": "Guercino", "type": "person"}],
        relations=[{"relation_id": "rel-1", "subject_id": "w1", "object_id": "g1",
                    "predicate": "created_by", "direction": "->", "origin": "book"}],
        qualifiers=[],
        evidence=[{"item_id": "rel-1", "source_file": "a.md", "source_span": "L1-2"}],
        cost_rows=[],
    )

    class ConstMetric:
        def __init__(self, val):
            self.val = val

        def measure(self, fact, span_text):
            return {"score": self.val, "supported": bool(self.val)}

    rta = jl.JudgeRuntime("judge_a", evidence_metric=ConstMetric(1))
    rtb = jl.JudgeRuntime("judge_b", evidence_metric=ConstMetric(0))
    monkeypatch.setattr(
        jl.JudgeRuntime, "build",
        classmethod(lambda cls, name, models_path=None, resolver=None: rta if name == "judge_a" else rtb),
    )

    out = tmp_path / "out_dual"
    jl.main(["--mode", "e1", "--runs", str(tmp_path / "runs"), "--sources", str(tmp_path),
             "--judges", "judge_a,judge_b", "--out", str(out)])
    by_j = list(csv.DictReader(open(out / "evidence-support-by-judge.csv", encoding="utf-8-sig")))
    rates = {r["judge"]: r["rate"] for r in by_j if r["system"] == "Ours-Full"}
    assert rates == {"judge_a": "1.0", "judge_b": "0.0"}
    disps = list(csv.DictReader(open(out / "evidence-disputes.csv", encoding="utf-8-sig")))
    assert len(disps) == 1 and disps[0]["item_id"] == "rel-1"
