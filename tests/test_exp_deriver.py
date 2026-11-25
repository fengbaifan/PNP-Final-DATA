"""派生器测试（兼容段级 derive_relations 与 Schema v3 全局共指簇 derive_gold_v3）。"""
import csv
import json

from experiments.expkit.synth import deriver


def _mk(tmp_path, statements):
    (tmp_path / "mentions.csv").write_text(
        "segment_id,mention_text,mention_type,entity_group,span\n"
        "s1,Guercino,person,E1,L1-L1\n"
        "s1,Barberini,family,E2,L1-L1\n"
        "s1,altarpiece,work,E3,L1-L1\n", encoding="utf-8")
    (tmp_path / "statements.csv").write_text(
        "segment_id,text,subj,obj,pred,pred_free,qualifiers,span\n" + "".join(
            f"s1,{t},{s},{o},{p},{pf},{{\"time\": \"1621\"}},L1-L1\n"
            for t, s, o, p, pf in statements), encoding="utf-8")


def test_derive_relations_and_disclosure(tmp_path):
    _mk(tmp_path, [
        ("painted for", "E1", "E2", "patronized_by", ""),
        ("commissioned", "E3", "E2", "commissioned_by", ""),
        ("refused", "E1", "E2", "unmapped", "refused to work for"),
        ("was prolific", "E1", "prolific", "unmapped", "was prolific"),
        ("broken subj", "Marco", "E2", "patronized_by", ""),
        ("empty obj", "E1", "", "patronized_by", ""),
    ])
    counts = deriver.derive_relations(tmp_path, tmp_path / "rel.csv")
    assert counts == {"statements": 6, "relation_edges": 3,
                      "attribute_claims": 1, "invalid_endpoint": 2,
                      "unmapped_relations": 1}
    rows = list(csv.DictReader(open(tmp_path / "rel.csv", encoding="utf-8-sig")))
    assert rows[0]["subj_text"] == "Guercino" and rows[0]["obj_text"] == "Barberini"
    assert json.loads(rows[0]["qualifiers"]) == {"time": "1621"}
    ref = rows[2]
    assert ref["pred"] == "" and ref["pred_free"] == "refused to work for"


def test_derive_gold_v3_cross_segment_clusters_and_epistemic_qualifiers(tmp_path):
    win_dir = tmp_path / "win"
    win_dir.mkdir()
    (win_dir / "mentions.csv").write_text(
        "segment_id,mention_text,mention_type,entity_group,start_char,end_char,span\n"
        "s1,Don Antonio Ruffo,person,E1,0,17,L1-L1\n"
        "s1,Guercino,person,E2,25,33,L1-L1\n"
        "s2,Ruffo,person,E1,0,5,L1-L1\n"
        "s2,Guercino,person,E2,15,23,L1-L1\n",
        encoding="utf-8",
    )
    (win_dir / "statements.csv").write_text(
        "segment_id,statement_kind,text,subj,obj,pred,pred_free,polarity,modality,attribution,time,role,scope,qualifiers,start_char,end_char,span\n"
        "s1,relational,Ruffo patronized Guercino,E2,E1,patronized_by,,affirmed,stated,,1660,,,{},0,25,L1-L1\n"
        "s2,relational,Ruffo again patronized Guercino,E2,E1,patronized_by,,affirmed,stated,,1660,,,{},0,31,L1-L1\n"
        "s2,relational,corresponded,E1,E2,corresponded_with,,affirmed,uncertain,Malvasia,,,,{},0,12,L1-L1\n",
        encoding="utf-8",
    )
    gold_out = tmp_path / "gold_v3"
    meta = deriver.derive_gold_v3([win_dir], gold_out)
    assert meta["entities"] == 2
    assert meta["relations"] == 2
    assert meta["cross_segment_relations_merged"] == 1

    ents = list(csv.DictReader(open(gold_out / "entities.csv", encoding="utf-8-sig")))
    ruffo = next(e for e in ents if "Ruffo" in e["canonical_name"])
    assert ruffo["canonical_name"] == "Don Antonio Ruffo"
    assert "Ruffo" in ruffo["aliases_in_window"]
    assert ruffo["segment_ids"] == "s1;s2"

    rels = list(csv.DictReader(open(gold_out / "relations.csv", encoding="utf-8-sig")))
    corr = next(r for r in rels if r["pred"] == "corresponded_with")
    assert corr["symmetric"] == "true" and corr["dir"] == "<->"
    assert corr["modality"] == "uncertain" and corr["attribution"] == "Malvasia"
