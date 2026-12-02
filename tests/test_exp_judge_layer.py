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
                out_dir=out, conditions=["KB"], dispute_gap=0.5)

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
        tmp_path / "glm" / "Ours-Full" / "r1",
        entities=[{"entity_id": "w1", "name": "祭坛画", "type": "work"},
                  {"entity_id": "g1", "name": "Guercino", "type": "person"}],
        relations=[{"relation_id": "rel-1", "subject_id": "w1", "object_id": "g1",
                    "predicate": "created_by", "direction": "->", "origin": "book"}],
        qualifiers=[],
        evidence=[{"item_id": "rel-1", "source_file": "a.md", "source_span": "L1-2"}],
        cost_rows=[])
    common.write_run_dir(
        tmp_path / "glm" / "GraphRAG" / "r1",
        entities=[{"entity_id": "e1", "name": "A", "type": "person"}],
        relations=[], qualifiers=[], evidence=[], cost_rows=[])

    class Metric:
        def __init__(self):
            self.calls = []

        def measure(self, fact, span_text):
            self.calls.append((fact, span_text))
            return {"score": 1, "supported": True}

    metric = Metric()
    runtime = jl.JudgeRuntime("judge_a", evidence_metric=metric)
    monkeypatch.setattr(jl.JudgeRuntime, "build",
                        classmethod(lambda cls, name, models_path=None, resolver=None, thresholds=None: runtime))

    out = tmp_path / "out"
    jl.main(["--mode", "e1", "--runs", str(tmp_path / "glm"),
             "--sources", str(tmp_path), "--out", str(out)])

    with open(out / "evidence-support.csv", encoding="utf-8-sig", newline="") as fh:
        rows = {r["system"]: r for r in csv.DictReader(fh)}
    assert rows["Ours-Full"]["n"] == "1" and rows["Ours-Full"]["rate"] == "1.0"
    assert "evidence N/A" in rows["GraphRAG"]["note"]
    # 不传 --judges 时用配置里的名单（judge_a、judge_b）同跑双裁判，各判 1 次
    assert [c[0] for c in metric.calls] == ["祭坛画 created_by Guercino"] * 2


def test_main_e1_runs_dual_judges_and_writes_per_judge_and_disputes(tmp_path, monkeypatch):
    """M7 回归：--mode e1 支持双异源裁判同跑，输出分裁判统计与分歧队列，不再硬截首个同族裁判。"""
    from experiments.runners import common

    common.write_run_dir(
        tmp_path / "glm" / "Ours-Full" / "r1",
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
        classmethod(lambda cls, name, models_path=None, resolver=None, thresholds=None: rta if name == "judge_a" else rtb),
    )

    out = tmp_path / "out_dual"
    jl.main(["--mode", "e1", "--runs", str(tmp_path / "glm"), "--sources", str(tmp_path),
             "--judges", "judge_a,judge_b", "--out", str(out)])
    by_j = list(csv.DictReader(open(out / "evidence-support-by-judge.csv", encoding="utf-8-sig")))
    rates = {r["judge"]: r["rate"] for r in by_j if r["system"] == "Ours-Full"}
    assert rates == {"judge_a": "1.0", "judge_b": "0.0"}
    disps = list(csv.DictReader(open(out / "evidence-disputes.csv", encoding="utf-8-sig")))
    assert len(disps) == 1 and disps[0]["item_id"] == "rel-1"


# ---------- E3 引证有效率：没有逐条来源的条件标不适用，不记 0 分 ----------

class RecordingJudge:
    """引证判定的假裁判：一律回答“相关”，并记下每次被问的提示词。"""

    model = "fake-judge"
    prices = {"in_per_1m": 0.0, "out_per_1m": 0.0}

    def __init__(self):
        self.prompts: list[str] = []

    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.prompts.append(messages[0]["content"])
        return ('{"relevant": true, "reason": "原文支持该答案"}',
                {"prompt_tokens": 1, "completion_tokens": 1})


class _NoQualifier:
    def measure(self, answer, qualifiers):
        return {"score": None, "verdicts": []}


def _score_one_answer(tmp_path, monkeypatch, condition, items):
    """走命令入口给一道单跳题评分：答案带一个引用标记 [1]，检索上下文由调用方给出。"""
    from pathlib import Path
    from experiments.expkit.analysis import spans
    from experiments.scoring import judge_metrics as jm

    src = tmp_path / "src"
    src.mkdir()
    (src / "07_CHP-7.md").write_text("Guercino painted the altarpiece.\n", encoding="utf-8")
    run = tmp_path / "answers" / condition
    run.mkdir(parents=True)
    with open(run / "answers.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["question_id", "condition", "answer"])
        w.writerow(["q1", condition, "Guercino [1]"])
    (run / "contexts.jsonl").write_text(
        json.dumps({"question_id": "q1", "items": items}, ensure_ascii=False) + "\n",
        encoding="utf-8")
    (run / "run.json").write_text(json.dumps({"condition": condition}), encoding="utf-8")
    qa_path = tmp_path / "qa.jsonl"
    qa_path.write_text(json.dumps({
        "question_id": "q1", "qtype": "single", "question": "谁画了这幅祭坛画？",
        "gold_answer": "Guercino", "gold_aliases": ["Guercino"],
        "gold_evidence": [], "qualifiers_expected": []}, ensure_ascii=False) + "\n",
        encoding="utf-8")

    judge = RecordingJudge()
    runtime = jl.JudgeRuntime(
        "judge_a", faith_factory=lambda: FakeFaith(1.0), qualifier_metric=_NoQualifier(),
        citation_metric=jm.CitationValidityMetric(judge, spans.make_resolver(src)))
    monkeypatch.setattr(jl.JudgeRuntime, "build",
                        classmethod(lambda cls, name, models_path=None, resolver=None, thresholds=None: runtime))
    out = tmp_path / "judge" / condition
    jl.main(["--mode", "e3", "--answers", str(run / "answers.csv"), "--qa", str(qa_path),
             "--judges", "judge_a", "--out", str(out)])
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))[condition]
    judg = [json.loads(x) for x in
            (out / "judgements.jsonl").read_text(encoding="utf-8").splitlines()]
    return judge, summary, judg


def test_citation_validity_is_not_applicable_to_a_condition_without_per_item_sources(tmp_path, monkeypatch):
    """GraphRAG、LightRAG 的检索上下文是一整块没有出处的文字：引证的判定对它们不适用，不记 0 分，也不问裁判。"""
    items = [{"n": 1, "kind": "framework", "origin": "book", "source_file": "",
              "source_span": "", "text": "Guercino was active in Cento.", "evidence": []}]
    judge, summary, judg = _score_one_answer(tmp_path, monkeypatch, "GraphRAG", items)

    assert judge.prompts == []
    assert not any(r["metric"] == "citation_validity" for r in judg)
    block = summary["citation_validity"]
    assert block["n"] == 0 and block["mean"] is None and block["na_reason"].startswith("n/a")


def test_citation_validity_is_judged_against_the_located_source_for_other_conditions(tmp_path, monkeypatch):
    """对照：带逐条来源的条件照常判定，裁判读到的是按文件与行号取回的原文。"""
    items = [{"n": 1, "kind": "chunk", "origin": "book", "source_file": "07_CHP-7.md",
              "source_span": "L1-1", "text": "Guercino painted the altarpiece.", "evidence": []}]
    judge, summary, judg = _score_one_answer(tmp_path, monkeypatch, "KB", items)

    assert len(judge.prompts) == 1 and "Guercino painted the altarpiece." in judge.prompts[0]
    assert summary["citation_validity"] == {"n": 1, "mean": 1.0, "unresolved_disputes": 0}


# ---------- 裁判名单、指标阈值与分歧间隔只写在 judges.json 里 ----------

FULL_CFG = {
    "judges": ["jx", "jy"],
    "thresholds": {"calibration_agreement": 0.85, "faithfulness": 0.3, "multi_hop_correctness": 0.7},
    "dispute_score_gap": 0.2,
}


def _config_at(tmp_path, cfg):
    from pathlib import Path
    path = Path(tmp_path) / "judges.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    return path


def _write_answer_run(tmp_path):
    """一道单跳题的作答目录（上下文为空）与对应题集：够命令入口把裁判层走一遍。"""
    from pathlib import Path
    run = Path(tmp_path) / "answers" / "KB"
    run.mkdir(parents=True)
    with open(run / "answers.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["question_id", "condition", "answer"])
        w.writerow(["q1", "KB", "Guercino"])
    (run / "contexts.jsonl").write_text("", encoding="utf-8")
    (run / "run.json").write_text(json.dumps({"condition": "KB"}), encoding="utf-8")
    qa_path = Path(tmp_path) / "qa.jsonl"
    qa_path.write_text(json.dumps({
        "question_id": "q1", "qtype": "single", "question": "谁画了这幅祭坛画？",
        "gold_answer": "Guercino", "gold_aliases": ["Guercino"],
        "gold_evidence": [], "qualifiers_expected": []}, ensure_ascii=False) + "\n",
        encoding="utf-8")
    return run / "answers.csv", qa_path


def test_real_metric_thresholds_come_from_the_config_not_from_the_code():
    """配置里的两个指标阈值要落到真实指标对象上。构造指标不调用模型。"""

    class Client:
        model = "fake-judge"
        prices = {"in_per_1m": 0.0, "out_per_1m": 0.0}

        def chat(self, messages, temperature=0.0, max_tokens=None):
            raise AssertionError("构造指标时不应调用模型")

    rt = jl.JudgeRuntime("judge_a", chat_client=Client(), thresholds=FULL_CFG["thresholds"])
    assert rt.multihop_factory().threshold == 0.7
    assert rt.faith_factory().threshold == 0.3


def test_main_takes_the_judge_list_and_dispute_gap_from_the_config(tmp_path, monkeypatch):
    """不传 --judges 时按配置里的名单构造裁判，分歧间隔也取配置；显式传了才以命令行为准。"""
    answers, qa_path = _write_answer_run(tmp_path)
    cfg_path = _config_at(tmp_path, FULL_CFG)
    built, scored = [], {}

    def fake_build(cls, name, models_path=None, resolver=None, thresholds=None):
        built.append((name, thresholds))
        return jl.JudgeRuntime(name, faith_factory=lambda: FakeFaith(1.0),
                               qualifier_metric=_NoQualifier())

    def fake_score_e3(**kwargs):
        scored.clear()
        scored.update(kwargs)
        return {}

    monkeypatch.setattr(jl.JudgeRuntime, "build", classmethod(fake_build))
    monkeypatch.setattr(jl, "score_e3", fake_score_e3)
    argv = ["--mode", "e3", "--answers", str(answers), "--qa", str(qa_path),
            "--config", str(cfg_path), "--out", str(tmp_path / "out")]

    jl.main(argv)
    assert [j.name for j in scored["judges"]] == ["jx", "jy"]
    assert built == [("jx", FULL_CFG["thresholds"]), ("jy", FULL_CFG["thresholds"])]
    assert scored["dispute_gap"] == 0.2

    jl.main(argv + ["--judges", "jz"])
    assert [j.name for j in scored["judges"]] == ["jz"]


def test_judges_config_missing_a_value_names_it_instead_of_falling_back(tmp_path):
    """配置缺项就点名缺哪一项，不拿代码里的缺省值顶替：否则配置写的与实际用的会悄悄分叉。"""
    cfg_path = _config_at(tmp_path, {"judges": ["judge_a"],
                                     "thresholds": {"calibration_agreement": 0.85}})
    with pytest.raises(ValueError, match="thresholds.faithfulness"):
        jl.load_judges_config(cfg_path)


def test_judges_config_rejects_a_key_nothing_reads(tmp_path):
    """配置里出现代码不读的键就报错点名：没人读的键会让人以为改了它有用。"""
    stale = _config_at(tmp_path, {**FULL_CFG, "pinned_at": "2026-11-24"})
    with pytest.raises(ValueError, match="pinned_at"):
        jl.load_judges_config(stale)
    nested = _config_at(tmp_path, {**FULL_CFG, "thresholds": {**FULL_CFG["thresholds"], "confidence": 0.9}})
    with pytest.raises(ValueError, match="thresholds.confidence"):
        jl.load_judges_config(nested)
