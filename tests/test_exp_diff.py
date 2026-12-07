"""E2 审计：两份预裁决草稿的比对（一致项与分歧队列）。"""
import csv

from experiments.expkit.audit import diff as ad


def test_diff_audit_merged_and_disputes(tmp_path):
    for tag, verdict in (("a", "accept"), ("b", "reject")):
        (tmp_path / f"{tag}.csv").write_text(
            "relation_id,predicate,verdict,audit_note\nr1,cites,accept,x\n"
            f"r2,trained_by,{verdict},y\n", encoding="utf-8")
    res = ad.diff_audit(tmp_path / "a.csv", tmp_path / "b.csv", key="relation_id",
                        fields=["verdict", "audit_note"], layer="relations",
                        out_dir=tmp_path)
    assert res["agreed"] == 1 and res["disputed"] == 1
    merged = list(csv.DictReader(open(tmp_path / "merged-relations.csv", encoding="utf-8-sig")))
    d1 = next(r for r in merged if r["relation_id"] == "r1")
    d2 = next(r for r in merged if r["relation_id"] == "r2")
    assert d1["verdict"] == "accept" and d1["disagree_fields"] == ""
    assert d2["verdict"] == "" and "verdict" in d2["disagree_fields"]
    dq = list(csv.DictReader(open(tmp_path / "disputes-relations.csv", encoding="utf-8-sig")))
    assert dq[0]["relation_id"] == "r2"
