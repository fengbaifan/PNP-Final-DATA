import json
from pathlib import Path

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
