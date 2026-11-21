import csv
import json
from pathlib import Path

from experiments.expkit.synth import diff as sd
def test_diff_audit_merged_and_disputes(tmp_path):
    for tag, verdict in (("a", "accept"), ("b", "reject")):
        (tmp_path / f"{tag}.csv").write_text(
            "relation_id,predicate,verdict,audit_note\nr1,cites,accept,x\n"
            f"r2,taught_by,{verdict},y\n", encoding="utf-8")
    res = sd.diff_audit(tmp_path / "a.csv", tmp_path / "b.csv", key="relation_id",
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


def test_diff_windows_normalized_keys(tmp_path):
    def mk(tag, names):
        d = tmp_path / tag; d.mkdir()
        (d / "mentions.csv").write_text(
            "segment_id,mention_text,mention_type,entity_group,span\n" + "".join(
                f"s1,{n},term,,L1-L1\n" for n in names), encoding="utf-8")
    mk("a", ["Guercino", "Barberini"])
    mk("b", ["guercino ", "Albani"])
    res = sd.diff_windows(tmp_path / "a", tmp_path / "b", out_dir=tmp_path)
    g = res["mentions"]
    assert g["agreed"] == 1 and g["only_a"] == 1 and g["only_b"] == 1


def test_diff_windows_statements_group_aligned_key(tmp_path):
    """statements 键 =（组规范化 subj, pred|free:pred_free, 规范化 obj）：
    两模型独立编组号（a 的 E2 vs b 的 E5）经各自 mentions 规范化后应判一致；
    unmapped 用 free: 前缀防单目属性互撞；谓词不同算分歧。"""
    def mk(tag, subj_group, obj_group, extra_group):
        d = tmp_path / tag; d.mkdir()
        (d / "mentions.csv").write_text(
            "segment_id,mention_text,mention_type,entity_group,span\n"
            f"s1,Guercino,person,{subj_group},L1-L1\n"
            f"s1,Barberini,family,{obj_group},L1-L1\n"
            f"s1,Cento,place,{extra_group},L1-L1\n", encoding="utf-8")
        (d / "statements.csv").write_text(
            "segment_id,text,subj,obj,pred,pred_free,qualifiers,span\n"
            f"s1,patronized,{subj_group},{obj_group},patronized_by,,{{}},L1-L1\n"
            f"s1,flourished,{subj_group},flourishing,unmapped,flourished,{{}},L1-L1\n"
            f"s1,lived in,{subj_group},{extra_group},located_at,,{{}},L1-L1\n",
            encoding="utf-8")
    mk("a", "E1", "E2", "E3")
    mk("b", "E7", "E5", "E9")          # 组号完全不同、表面形式相同
    res = sd.diff_windows(tmp_path / "a", tmp_path / "b", out_dir=tmp_path)
    g = res["statements"]
    assert g["agreed"] == 3 and g["only_a"] == 0 and g["only_b"] == 0
    dq = list(csv.DictReader(open(tmp_path / "disputes-windows-statements.csv",
                                  encoding="utf-8-sig")))
    assert dq == []
