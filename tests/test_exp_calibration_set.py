"""裁判校准题集：事实保留一档取自空跑草稿金标的断言，其余几档照旧读 E2 审计的双模型一致项。"""
import json
from pathlib import Path

import pytest
from gold_fixture import make_entity, make_page, make_statement, write_custom_gold

from experiments.scoring import calibration_set as cs


def _lines(path: Path) -> list[dict]:
    return [json.loads(x) for x in Path(path).read_text(encoding="utf-8").splitlines() if x.strip()]


def test_build_calibration_set_quotas_and_schema(tmp_path):
    merged = tmp_path / "merged-relations.csv"
    merged.write_text("relation_id,subject_ku_id,predicate,object_ku_id,source_file,"
                      "source_span,verdict,disagree_fields\n" + "".join(
        f"r{i},units/a,cites,units/b,02-sources/02-Markdown/01_CHP-1.md,"
        f"lines 68–70,accept,\n" for i in range(8)), encoding="utf-8")
    stmt = tmp_path / "merged-statements.csv"
    stmt.write_text("statement_id,original_quote,qualifiers,claim_faithful,"
                    "disagree_fields\n" + "".join(
        f"s{i},某断言原文,time=约1665年,yes,\n" for i in range(6)), encoding="utf-8")
    qa = tmp_path / "qa.jsonl"
    qa.write_text("".join(json.dumps({"question_id": f"q{i}", "qtype": "multi",
        "question": "Q", "gold_answer": "G", "gold_aliases": []}) + "\n"
        for i in range(5)), encoding="utf-8")
    out = cs.build_calibration_set(merged_dir=tmp_path, qa=qa, out=tmp_path / "calibration-set.jsonl",
                        quotas={"evidence_support": 4, "qualifier_preservation": 3,
                                "multi_hop_correctness": 3})
    rows = _lines(out)
    assert len(rows) == 10
    assert all(r["item_id"] and r["human_verdict"] == {"score": None, "note": ""}
               for r in rows)   # schema 与 judge_calibration 消费口径一致（item_id 必填）
    from collections import Counter
    assert Counter(r["metric_type"] for r in rows) == {
        "evidence_support": 4, "qualifier_preservation": 3, "multi_hop_correctness": 3}
    assert all(r["human_verdict"] == {"score": None, "note": ""} for r in rows)
    ev = next(r for r in rows if r["metric_type"] == "evidence_support")
    assert "cites" in ev["payload"]["fact"] and ev["payload"]["span_text"] == ""
    # M7：多跳题校准默认混入正例与干扰负例，不再全量 actual_output == gold_answer
    gm_rows = [r for r in rows if r["metric_type"] == "multi_hop_correctness"]
    assert any(r["payload"]["actual_output"] != r["payload"]["gold_answer"] for r in gm_rows)


def _dry_run_gold(tmp_path: Path) -> Path:
    """一份三条断言的空跑草稿金标：肯定的关系、原文否定的关系、属性。"""
    page = make_page("c7-01", "Guercino worked in Rome. Guercino never lived in Naples. "
                              "Pietro Tacca was a Florentine sculptor.")
    guercino = make_entity(page, 1, "Guercino", "person", ["Guercino"])
    rome = make_entity(page, 2, "Rome", "place", ["Rome"])
    naples = make_entity(page, 3, "Naples", "place", ["Naples"])
    tacca = make_entity(page, 4, "Pietro Tacca", "person", ["Pietro Tacca"])
    return write_custom_gold(tmp_path / "synth-draft", [guercino, rome, naples, tacca], [
        make_statement(page, 1, guercino["id"], "active_at", rome["id"], "Guercino worked in Rome"),
        make_statement(page, 2, guercino["id"], "lived_in", naples["id"], "Guercino never lived in Naples",
                       qualifiers={"polarity": "negated"}),
        make_statement(page, 3, tacca["id"], "was a", "Florentine sculptor", "Pietro Tacca was a Florentine sculptor",
                       kind="attribute"),
    ])


def test_calibration_supports_a_two_arg_resolver_for_evidence_spans(tmp_path):
    """证据支持一档支持标准双参 spans.make_resolver 填充真实证据原文。"""
    (tmp_path / "merged-relations.csv").write_text(
        "relation_id,subject_ku_id,predicate,object_ku_id,source_file,source_span,verdict,disagree_fields\n"
        "r1,units/a,cites,units/b,a.md,L1-2,accept,\n", encoding="utf-8")
    qa = tmp_path / "qa.jsonl"
    qa.write_text("", encoding="utf-8")
    out = cs.build_calibration_set(
        merged_dir=tmp_path, qa=qa, out=tmp_path / "cal.jsonl",
        quotas={"evidence_support": 1}, resolver=lambda sf, ss: f"resolved:{sf}:{ss}")
    ev_rows = [r for r in _lines(out) if r["metric_type"] == "evidence_support"]
    assert ev_rows[0]["payload"]["span_text"] == "resolved:a.md:L1-2"


def test_fact_retention_quota_comes_from_the_dry_run_gold(tmp_path):
    """事实保留一档的题取自空跑草稿金标的断言：给裁判的陈述就是那条金标断言（主宾带名称），
    子图上下文正负相间——负例里带认识论标记的断言把标记抹掉照写成肯定，看裁判识不识得语气反转。"""
    qa = tmp_path / "qa.jsonl"
    qa.write_text("", encoding="utf-8")
    out = cs.build_calibration_set(
        merged_dir=tmp_path, qa=qa, out=tmp_path / "calibration-set.jsonl",
        quotas={"fact_retention": 3}, gold_dir=_dry_run_gold(tmp_path))

    rows = _lines(out)
    assert [(r["item_id"], r["metric_type"]) for r in rows] == [
        ("cal-fr-001", "fact_retention"), ("cal-fr-002", "fact_retention"), ("cal-fr-003", "fact_retention")]
    first = rows[0]["payload"]
    assert first["statement"]["evidence"]["quote"] == "Guercino worked in Rome"
    assert (first["statement"]["_subject_name"], first["statement"]["_object_name"]) == ("Guercino", "Rome")
    assert first["statement"]["kind"] == "relation" and first["statement"]["qualifiers"] == {}
    assert first["subgraph_context"] == (
        "[节点] s1: Guercino (type=person) | desc=Guercino worked in Rome\n"
        "[边] Guercino --[active_at]--> Rome")
    negated = rows[1]["payload"]
    assert negated["statement"]["qualifiers"] == {"polarity": "negated"}
    assert negated["subgraph_context"] == (
        "[节点] s1: Guercino (type=person)\n"
        "[节点] s2: Naples (type=place)\n"
        "[边] Guercino --[lived_in]--> Naples")
    attribute = rows[2]["payload"]
    assert attribute["statement"]["kind"] == "attribute" and attribute["statement"]["object"] == "Florentine sculptor"
    assert attribute["subgraph_context"] == "[节点] s1: Pietro Tacca (type=person) | desc=Pietro Tacca was a Florentine sculptor"

    # 这份陈述与上下文正是事实保留裁判读的那两个入参：提示里写的是原句与主宾名称，不是编号
    from experiments.scoring.fact_retention import FactRetentionMetric

    class Capturing:
        prompts: list[str] = []

        def chat(self, messages, **kwargs):
            self.prompts.append(messages[0]["content"])
            return json.dumps({"entailment": 1, "fact_present": True, "epistemic_preserved": None,
                               "reason": "子图里有这条边"}), {}

    judge = Capturing()
    verdict = FactRetentionMetric(judge).measure(first["statement"], first["subgraph_context"])
    prompt = judge.prompts[0]
    assert "陈述：Guercino worked in Rome" in prompt
    assert "结构槽位：subj=Guercino, pred=active_at, obj=Rome" in prompt
    assert "c7-01:e" not in prompt and "None" not in prompt and "{FACT_TEXT}" not in prompt
    assert verdict["score"] == 1.0 and verdict["auto_zero"] is False


def test_calibration_names_a_missing_dry_run_gold(tmp_path):
    """事实保留一档缺不了金标：没给、目录不在、表不全都点名报错，不悄悄少一档。"""
    qa = tmp_path / "qa.jsonl"
    qa.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="gold_dir"):
        cs.build_calibration_set(merged_dir=tmp_path, qa=qa, out=tmp_path / "cal.jsonl")     # 缺省配额含事实保留
    missing = tmp_path / "synth-draft"
    with pytest.raises(FileNotFoundError, match="synth-draft"):
        cs.build_calibration_set(merged_dir=tmp_path, qa=qa, out=tmp_path / "cal.jsonl", gold_dir=missing)
    _dry_run_gold(tmp_path)
    (missing / "statements.jsonl").unlink()
    with pytest.raises(FileNotFoundError, match="statements.jsonl"):
        cs.build_calibration_set(merged_dir=tmp_path, qa=qa, out=tmp_path / "cal.jsonl", gold_dir=missing)
    assert not (tmp_path / "cal.jsonl").exists()


def test_calibration_set_cli_main(tmp_path):
    """scoring.calibration_set 命令行：事实保留一档读 --gold，证据支持读 E2 一致项，多跳读问答集。"""
    from collections import Counter

    from gold_fixture import make_entity, make_page, make_statement, write_custom_gold

    merged = tmp_path / "merged"
    merged.mkdir()
    (merged / "merged-relations.csv").write_text(
        "relation_id,subject_ku_id,predicate,object_ku_id,verdict,disagree_fields\n"
        "r1,units/a,cites,units/b,accept,\n", encoding="utf-8")
    qa = tmp_path / "qa.jsonl"
    qa.write_text(json.dumps({"question_id": "q1", "qtype": "multi",
                              "question": "Q", "gold_answer": "G"}) + "\n",
                  encoding="utf-8")
    page = make_page("c7-01", "Guercino worked in Rome.")
    guercino = make_entity(page, 1, "Guercino", "person", ["Guercino"])
    rome = make_entity(page, 2, "Rome", "place", ["Rome"])
    gold = write_custom_gold(tmp_path / "synth-draft", [guercino, rome], [
        make_statement(page, 1, guercino["id"], "active_at", rome["id"], "Guercino worked in Rome")])
    out = tmp_path / "calibration-set.jsonl"
    cs.main(["--merged", str(merged), "--qa", str(qa), "--out", str(out), "--gold", str(gold)])
    rows = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert Counter(r["metric_type"] for r in rows) == {
        "fact_retention": 1, "evidence_support": 1, "multi_hop_correctness": 1}
    assert rows[0]["payload"]["statement"]["evidence"]["quote"] == "Guercino worked in Rome"
    meta = json.loads((tmp_path / "calibration-meta.json").read_text(encoding="utf-8"))
    assert meta["actual"]["evidence_support"] == 1 and meta["actual"]["qualifier_preservation"] == 0


def test_calibration_set_cli_defaults_to_dry_run_gold(tmp_path, monkeypatch):
    """不带 --gold 时读缺省的空跑草稿金标目录。"""
    from experiments.expkit.gold import DEFAULT_GOLD_BY_VERSION

    seen = {}

    def fake(merged_dir, qa, out, quotas=None, resolver=None, *, qa_answers=None, gold_dir=None):
        seen["gold_dir"] = gold_dir
        return Path(out)

    monkeypatch.setattr(cs, "build_calibration_set", fake)
    (tmp_path / "calibration-meta.json").write_text(json.dumps({"requested": {}, "actual": {}}), encoding="utf-8")
    cs.main(["--merged", str(tmp_path), "--qa", str(tmp_path / "qa.jsonl"),
             "--out", str(tmp_path / "calibration-set.jsonl")])
    assert seen["gold_dir"] == DEFAULT_GOLD_BY_VERSION["synth-draft"]
