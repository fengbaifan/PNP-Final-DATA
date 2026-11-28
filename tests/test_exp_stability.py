import json
from pathlib import Path

import pytest

from experiments.runners import common
from experiments.scoring import stability as st


def _mk_round(root, rid, names, statements, usd):
    d = Path(root) / rid
    d.mkdir(parents=True)
    (d / "mentions.csv").write_text("name\n" + "\n".join(names) + "\n", encoding="utf-8")
    (d / "statements.csv").write_text("statement_id\n" + "\n".join(statements) + "\n",
                                      encoding="utf-8")
    (d / "identity-groups.csv").write_text("group_key\n\n", encoding="utf-8")
    (d / "relation-candidates.csv").write_text("cand_key\n\n", encoding="utf-8")
    (d / "cost.jsonl").write_text(json.dumps(
        {"system": "E4-repeat", "tokens_in": 1, "tokens_out": 1, "calls": 1,
         "usd": usd, "seconds": 1}) + "\n", encoding="utf-8")


def test_compare_rounds_jaccard_and_cost(tmp_path):
    _mk_round(tmp_path, "r1", ["A", "B", "C"], ["s1", "s2"], 0.10)
    _mk_round(tmp_path, "r2", ["A", "B", "D"], ["s1", "s3"], 0.20)
    res = st.compare_rounds(tmp_path)
    assert res["mentions.csv"]["pairs"][("r1", "r2")] == 2 / 4   # |{A,B}|/|{A,B,C,D}|
    assert res["cost"]["mean"] == 0.15 and res["cost"]["n"] == 2
    st.write_outputs(res, tmp_path / "out")
    assert (tmp_path / "out" / "stability.json").exists()


def test_cli_layout(tmp_path):
    _mk_round(tmp_path / "runs" / "E4" / "repeat", "r1", ["A"], ["s"], 0.1)
    _mk_round(tmp_path / "runs" / "E4" / "crossmodel", "r1", ["A", "B"], ["s"], 0.2)
    res = st.compare_rounds(tmp_path / "runs" / "E4", groups=("repeat/*", "crossmodel/*"))
    assert ("repeat/r1", "crossmodel/r1") in res["mentions.csv"]["pairs"]



def test_invariance_via_matches(tmp_path):
    base = tmp_path / "base"; per = tmp_path / "per"
    for d, names in ((base, ["A", "B", "C"]), (per, ["A2", "B2", "X"])):
        d.mkdir()
        (d / "entities.csv").write_text(
            "entity_id,name,type\n" + "".join(f"{n.lower()},{n},term\n" for n in names),
            encoding="utf-8")
        (d / "relations.csv").write_text(
            "relation_id,subject_id,object_id,predicate,direction,origin\n"
            f"r1,{names[0].lower()},{names[1].lower()},cites,->,book\n", encoding="utf-8")
    (tmp_path / "matches.csv").write_text(
        "gold_id,sys_id,match_type,confirmed\na,a2,exact,true\nb,b2,exact,true\n",
        encoding="utf-8")
    res = st.invariance(base, per, tmp_path / "matches.csv")
    assert res["entity_matched_fraction"] == 2 / 3   # confirmed 2 / perturbed 3
    assert res["relations_jaccard"] == 1.0           # 映射后三元组一致


def test_column_keys_rejects_wrong_header_and_empty_union_returns_none(tmp_path):
    """m1 + M18：表头缺规定列名必须抛 ValueError；双空集合 Jaccard 返回 None 而非 1.0。"""
    assert st.jaccard(set(), set()) is None
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "mentions.csv").write_text("wrong_col\nx1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="name"):
        st._column_keys(bad / "mentions.csv", "name")


def test_deliverable_stability_and_two_chapter_baseline_slicing(tmp_path):
    """M18 最终交付物轮间稳定性 + 两章合一基线自动切出第 7 章供 E4 扰动比对。"""
    for rid, extra_ent in (("r1", []), ("r2", [{"entity_id": "e_extra", "name": "Extra", "type": "person"}])):
        common.write_run_dir(
            tmp_path / "Ours-Full" / rid,
            entities=[
                {"entity_id": "guercino", "name": "Guercino", "type": "person"},
                {"entity_id": "farsetti", "name": "Filippo Farsetti", "type": "person"},
                *extra_ent,
            ],
            relations=[
                {"relation_id": "r_ch7", "subject_id": "guercino", "object_id": "guercino",
                 "predicate": "friend_of", "direction": "<->", "origin": "book"},
                {"relation_id": "r_ch15", "subject_id": "farsetti", "object_id": "farsetti",
                 "predicate": "friend_of", "direction": "<->", "origin": "book"},
            ],
            qualifiers=[], evidence=[],
            cost_rows=[{"system": "Ours-Full", "stage": "S2", "tokens_in": 1, "tokens_out": 1,
                        "calls": 1, "usd": 0.1, "seconds": 1}],
            entity_meta=[
                {"entity_id": "guercino", "name_en": "Guercino", "source_units": "chp-7:s1", "origin": "book"},
                {"entity_id": "farsetti", "name_en": "Filippo Farsetti", "source_units": "chp-15:s1", "origin": "book"},
                *([{"entity_id": "e_extra", "name_en": "Extra", "source_units": "chp-7:s1", "origin": "book"}] if extra_ent else []),
            ],
            relation_meta=[
                {"relation_id": "r_ch7", "undirected": "true", "source_units": "chp-7:s1", "origin": "book"},
                {"relation_id": "r_ch15", "undirected": "true", "source_units": "chp-15:s1", "origin": "book"},
            ],
            mentions=[],
            source_units=[
                {"unit_id": "chp-7:s1", "text": "Guercino."},
                {"unit_id": "chp-15:s1", "text": "Filippo Farsetti."},
            ],
        )

    dr = st.deliverable_stability([tmp_path / "Ours-Full" / "r1", tmp_path / "Ours-Full" / "r2"])
    assert dr["n_runs"] == 2
    assert abs(dr["entity_matched_mean"] - 2 / 3) < 1e-9
    assert dr["relations_jaccard_mean"] == 1.0

    # 验证第 7 章扰动对比时，两章合一的 Ours-Full/r1 自动切出仅含 ch7 的实体分母（1 个而非 2 个）
    pert = tmp_path / "E4" / "perturb" / "reflow-p1"
    pert.mkdir(parents=True)
    (pert / "entities.csv").write_text("entity_id,name,type\np_g,Guercino,person\n", encoding="utf-8")
    (pert / "relations.csv").write_text(
        "relation_id,subject_id,object_id,predicate,direction,origin\npr1,p_g,p_g,friend_of,<->,book\n",
        encoding="utf-8",
    )
    mcsv = tmp_path / "reflow-p1.csv"
    mcsv.write_text("gold_id,sys_id,confirmed\nguercino,p_g,true\n", encoding="utf-8")
    inv = st.invariance(tmp_path / "Ours-Full" / "r1", pert, mcsv, baseline_chapter=7)
    assert inv["entities_baseline"] == 1
    assert inv["entity_matched_fraction"] == 1.0
    assert inv["relations_jaccard"] == 1.0
