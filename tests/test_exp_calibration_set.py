import csv
import json
from pathlib import Path

from experiments.expkit.synth import calibration_set as cs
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
    rows = [json.loads(x) for x in open(out, encoding="utf-8")]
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


def test_calibration_includes_fact_retention_and_two_arg_resolver(tmp_path):
    """M7 回归：默认配额纳入 fact_retention，且支持标准双参 spans.make_resolver 填充真实证据原文。"""
    w = tmp_path / "windows-ch7"
    w.mkdir()
    (w / "merged-windows-statements.csv").write_text(
        "segment_id,statement_kind,text,subj,obj,pred,polarity,modality,attribution,disagree_fields\n"
        "s1,relational,Guercino worked in Rome.,E1,E2,active_at,affirmed,stated,,\n"
        "s2,relational,Mazarin bought Venus.,E3,E4,acquired_by,affirmed,stated,,\n",
        encoding="utf-8",
    )
    (tmp_path / "merged-relations.csv").write_text(
        "relation_id,subject_ku_id,predicate,object_ku_id,source_file,source_span,verdict,disagree_fields\n"
        "r1,units/a,cites,units/b,a.md,L1-2,accept,\n",
        encoding="utf-8",
    )
    qa = tmp_path / "qa.jsonl"
    qa.write_text("", encoding="utf-8")
    out = cs.build_calibration_set(
        merged_dir=tmp_path,
        qa=qa,
        out=tmp_path / "cal.jsonl",
        resolver=lambda sf, ss: f"resolved:{sf}:{ss}",
    )
    rows = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    fr_rows = [r for r in rows if r["metric_type"] == "fact_retention"]
    ev_rows = [r for r in rows if r["metric_type"] == "evidence_support"]
    assert len(fr_rows) == 2
    assert ev_rows[0]["payload"]["span_text"] == "resolved:a.md:L1-2"
