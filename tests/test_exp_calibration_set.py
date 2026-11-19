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
