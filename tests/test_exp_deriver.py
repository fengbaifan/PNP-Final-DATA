"""派生器测试（schema v2）：关系视图派生 + 损耗披露。"""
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
        ("painted for", "E1", "E2", "patronized_by", ""),          # 关系：派生
        ("commissioned", "E3", "E2", "commissioned_by", ""),       # 关系：派生
        ("refused", "E1", "E2", "unmapped", "refused to work for"),  # 表外关系
        ("was prolific", "E1", "prolific", "unmapped", "was prolific"),  # 属性
        ("broken subj", "Marco", "E2", "patronized_by", ""),       # 端点无效
        ("empty obj", "E1", "", "patronized_by", ""),              # 端点无效
    ])
    counts = deriver.derive_relations(tmp_path, tmp_path / "rel.csv")
    assert counts == {"statements": 6, "relation_edges": 3,
                      "attribute_claims": 1, "invalid_endpoint": 2,
                      "unmapped_relations": 1}
    rows = list(csv.DictReader(open(tmp_path / "rel.csv", encoding="utf-8-sig")))
    # 端点表面形式 = 组内首个 mention 文本；qualifiers 随行继承；方向不在此层
    assert rows[0]["subj_text"] == "Guercino" and rows[0]["obj_text"] == "Barberini"
    assert json.loads(rows[0]["qualifiers"]) == {"time": "1621"}
    # unmapped 关系照常派生：pred 留空、pred_free 保留（1a 优先处理，不静默丢）
    ref = rows[2]
    assert ref["pred"] == "" and ref["pred_free"] == "refused to work for"
    meta = json.loads((tmp_path / "derive-meta.json").read_text(encoding="utf-8"))
    assert meta == counts
