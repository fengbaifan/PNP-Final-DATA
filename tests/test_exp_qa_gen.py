import csv
import json
from pathlib import Path

from experiments.expkit.qa import qa, qa_gen
def _rel(rid, subj, obj, pred, **kw):
    base = {"relation_id": rid, "subject_ku_id": subj, "object_ku_id": obj,
            "predicate": pred, "time": "", "role": "", "scope": "",
            "origin": "book", "status": "formal", "source_id": "s",
            "source_span": "L10-12",
            "source_file": "02-sources/02-Markdown/07_CHP-7.md", "note": ""}
    base.update(kw); return base


NAMES = {"units/works/w1": ("祭坛画", "Altarpiece"),
         "units/persons/g1": ("桂尔奇诺", "Guercino"),
         "units/persons/g2": ("里奇", "Ricciardi"),
         "units/places/p1": ("罗马", "Rome")}


def test_gen_multi_hop_two_edge_chain():
    rels = [_rel("r1", "units/works/w1", "units/persons/g1", "created_by"),
            _rel("r2", "units/persons/g1", "units/persons/g2", "friend_of")]
    out = qa.gen_multi_hop(rels, NAMES, n=1, seed=1)
    assert len(out) == 1 and out[0]["qtype"] == "multi"
    assert "里奇" in out[0]["question"] or "Ricciardi" in out[0]["question"]
    # 金标答案 = 中间实体；证据 = 两边证据并集
    assert out[0]["gold_aliases"] == ["桂尔奇诺", "Guercino"]
    assert len(out[0]["gold_evidence"]) == 2
    assert sorted(out[0]["provenance"]["kb_refs"]) == ["r1", "r2"]


def test_gen_qualifier_requires_time():
    rels = [_rel("r1", "units/works/w1", "units/persons/g1", "created_by",
                time="约1665-1666年"),
            _rel("r2", "units/persons/g1", "units/persons/g2", "friend_of")]
    out = qa.gen_qualifier(rels, NAMES, n=1, seed=1)
    assert len(out) == 1 and out[0]["qtype"] == "qualifier"
    assert "约1665-1666年" in out[0]["gold_answer"]
    assert out[0]["qualifiers_expected"] == ["time=约1665-1666年"]


def test_gen_cli_writes_valid_qa(tmp_path, monkeypatch):
    td = tmp_path / "tables"
    td.mkdir()
    cols = ["relation_id", "subject_ku_id", "object_ku_id", "predicate", "time",
            "role", "scope", "origin", "status", "source_id", "source_span",
            "source_file", "note"]
    with open(td / "relations.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols); w.writeheader()
        w.writerow(_rel("r1", "units/works/w1", "units/persons/g1", "created_by"))
        w.writerow(_rel("r2", "units/persons/g1", "units/persons/g2", "friend_of"))
    (td / "ku-manifest.csv").write_text(
        "ku_id,type,canonical_name,name_en\n"
        "units/works/w1,work,祭坛画,Altarpiece\n"
        "units/persons/g1,person,桂尔奇诺,Guercino\n"
        "units/persons/g2,person,里奇,Ricciardi\n", encoding="utf-8")
    (td / "mentions.csv").write_text(
        "mention_id,segment_id,candidate_id,surface_form,start_char,end_char,note\n"
        "m1,s1,c-w1,Altarpiece,0,9,\nm2,s2,c-g2,Ricciardi,0,8,\n", encoding="utf-8")
    (td / "entity-candidates.csv").write_text(
        "candidate_id,index_entry_id,canonical_name,suggested_type,status\n"
        "c-w1,ie1,祭坛画,work,accepted\n"
        "c-g2,ie2,里奇,person,accepted\n", encoding="utf-8")
    out = tmp_path / "qa.jsonl"
    qa_gen.generate(tables=td, out=out, counts={"single": 1, "multi": 1,
                                                "qualifier": 0, "unsupported": 1},
                    seed=11)
    rows = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 3 and qa.validate_qa(rows) == []
    assert {r["qtype"] for r in rows} == {"single", "multi", "unsupported"}
    meta = json.loads((tmp_path / "qa.meta.json").read_text(encoding="utf-8"))
    assert meta["counts"] == {"single": 1, "multi": 1, "qualifier": 0,
                              "unsupported": 1} and meta["seed"] == 11
