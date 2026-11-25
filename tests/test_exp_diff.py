import csv

from experiments.expkit.synth import diff as sd


def test_diff_audit_merged_and_disputes(tmp_path):
    for tag, verdict in (("a", "accept"), ("b", "reject")):
        (tmp_path / f"{tag}.csv").write_text(
            "relation_id,predicate,verdict,audit_note\nr1,cites,accept,x\n"
            f"r2,trained_by,{verdict},y\n", encoding="utf-8")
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
        d = tmp_path / tag
        d.mkdir()
        (d / "mentions.csv").write_text(
            "segment_id,mention_text,mention_type,entity_group,span\n" + "".join(
                f"s1,{n},term,,L1-L1\n" for n in names), encoding="utf-8")
    mk("a", ["Guercino", "Barberini"])
    mk("b", ["guercino ", "Albani"])
    res = sd.diff_windows(tmp_path / "a", tmp_path / "b", out_dir=tmp_path)
    g = res["mentions"]
    assert g["agreed"] == 1 and g["only_a"] == 1 and g["only_b"] == 1


def test_diff_windows_preserves_cross_segment_and_intra_segment_repeats(tmp_path):
    """回归验证：不同段落及同一段落内不同偏移的同名提及绝不被全局 dict 静默覆盖！"""
    for tag in ("a", "b"):
        d = tmp_path / tag
        d.mkdir()
        (d / "mentions.csv").write_text(
            "segment_id,mention_text,mention_type,entity_group,start_char,end_char,span\n"
            "s1,Venice,place,E1,3,9,L1-L1\n"
            "s1,Venice,place,E1,40,46,L1-L1\n"
            "s2,Don Antonio Ruffo,person,E1,0,17,L1-L1\n"
            "s3,Ruffo,person,E1,10,15,L1-L1\n",
            encoding="utf-8",
        )
    res = sd.diff_windows(tmp_path / "a", tmp_path / "b", out_dir=tmp_path)
    assert res["mentions"]["agreed"] == 4
    rev = list(csv.DictReader(open(tmp_path / "review-windows-mentions.csv", encoding="utf-8-sig")))
    assert len(rev) == 4
    clusters = list(csv.DictReader(open(tmp_path / "cluster-draft.csv", encoding="utf-8-sig")))
    # Venice 合并为一簇（s1），Don Antonio Ruffo 与 Ruffo 尾姓匹配自动合并为一簇（s2;s3）
    assert len(clusters) == 2
    ruffo_cl = next(c for c in clusters if c["type"] == "person")
    assert ruffo_cl["canonical_name"] == "Don Antonio Ruffo"
    assert ruffo_cl["segment_ids"] == "s2;s3"


def test_diff_windows_statements_group_aligned_and_symmetric(tmp_path):
    """两模型独立编组号且对称谓词 friend_of 主宾顺序相反时，均能准确判为 agreed。"""
    def mk(tag, subj_group, obj_group, extra_group, flip_friend=False):
        d = tmp_path / tag
        d.mkdir()
        (d / "mentions.csv").write_text(
            "segment_id,mention_text,mention_type,entity_group,span\n"
            f"s1,Guercino,person,{subj_group},L1-L1\n"
            f"s1,Barberini,family,{obj_group},L1-L1\n"
            f"s1,Albani,person,{extra_group},L1-L1\n", encoding="utf-8")
        f_s, f_o = (extra_group, subj_group) if flip_friend else (subj_group, extra_group)
        (d / "statements.csv").write_text(
            "segment_id,text,subj,obj,pred,pred_free,qualifiers,span\n"
            f"s1,patronized,{subj_group},{obj_group},patronized_by,,{{}},L1-L1\n"
            f"s1,flourished,{subj_group},flourishing,unmapped,flourished,{{}},L1-L1\n"
            f"s1,friends,{f_s},{f_o},friend_of,,{{}},L1-L1\n",
            encoding="utf-8")
    mk("a", "E1", "E2", "E3", flip_friend=False)
    mk("b", "E7", "E5", "E9", flip_friend=True)
    res = sd.diff_windows(tmp_path / "a", tmp_path / "b", out_dir=tmp_path)
    g = res["statements"]
    assert g["agreed"] == 3 and g["only_a"] == 0 and g["only_b"] == 0
