import csv
import json
from pathlib import Path

from experiments.expkit.synth import synthdiff as sd
def test_diff_audit_merged_and_disputes(tmp_path):
    for tag, verdict in (("a", "accept"), ("b", "reject")):
        (tmp_path / f"{tag}.csv").write_text(
            "relation_id,predicate,verdict,audit_note\nr1,cites,accept,x\n"
            f"r2,taught_by,{verdict},y\n", encoding="utf-8")
    res = sd.diff_audit(tmp_path / "a.csv", tmp_path / "b.csv", key="relation_id",
                        fields=["verdict", "audit_note"], layer="G-REL",
                        out_dir=tmp_path)
    assert res["agreed"] == 1 and res["disputed"] == 1
    merged = list(csv.DictReader(open(tmp_path / "merged-G-REL.csv", encoding="utf-8-sig")))
    d1 = next(r for r in merged if r["relation_id"] == "r1")
    d2 = next(r for r in merged if r["relation_id"] == "r2")
    assert d1["verdict"] == "accept" and d1["disagree_fields"] == ""
    assert d2["verdict"] == "" and "verdict" in d2["disagree_fields"]
    dq = list(csv.DictReader(open(tmp_path / "disputes-G-REL.csv", encoding="utf-8-sig")))
    assert dq[0]["relation_id"] == "r2"


def test_diff_panels_normalized_keys(tmp_path):
    def mk(tag, names):
        d = tmp_path / tag; d.mkdir()
        (d / "G-ENT-panels-extracted.csv").write_text(
            "segment_id,mention_text,mention_type,entity_group,span\n" + "".join(
                f"s1,{n},term,,L1-L1\n" for n in names), encoding="utf-8")
    mk("a", ["Guercino", "Barberini"])
    mk("b", ["guercino ", "Albani"])
    res = sd.diff_panels(tmp_path / "a", tmp_path / "b", out_dir=tmp_path)
    g = res["G-ENT"]
    assert g["agreed"] == 1 and g["only_a"] == 1 and g["only_b"] == 1
