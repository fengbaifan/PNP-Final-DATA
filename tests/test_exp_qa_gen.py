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


def test_generate_from_window_gold_natural_names_cross_segment_and_chapter_scoping(tmp_path):
    """M8/M9/M11 方案 A：独立窗口金标出题使用自然实体名、优先跨段多跳、验证全章零共现无据题，且检索支持章节过滤。"""
    from experiments.expkit.qa import retrieval

    sroot = tmp_path / "repo"
    md_dir = sroot / "02-sources" / "02-Markdown"
    md_dir.mkdir(parents=True)
    (md_dir / "01_CHP-1.md").write_text("Chapter 1 unrelated text.\n", encoding="utf-8")
    (md_dir / "07_CHP-7.md").write_text(
        "Line 1 header.\n"
        "Orazio Gentileschi painted Muses and Virtues in 1626.\n"
        "Much later Orazio Gentileschi worked for Charles I in London.\n",
        encoding="utf-8",
    )
    (md_dir / "07_CHP-7_sec_i.md").write_text("Duplicate split file.\n", encoding="utf-8")
    (md_dir / "15_CHP-15.md").write_text(
        "Filippo Farsetti lived in Venice and patronized Carlo Lodoli.\n",
        encoding="utf-8",
    )

    # 验证 BookRAG 章节过滤仅选出第 7、15 章整章主文件
    selected = retrieval.select_canonical_markdown_files(md_dir, chapters=(7, 15))
    assert [p.name for p in selected] == ["07_CHP-7.md", "15_CHP-15.md"]

    wdir = tmp_path / "windows"
    wdir.mkdir()
    (wdir / "windows-ch7.csv").write_text(
        "segment_id,chapter,source_file,line_start,line_end,text\n"
        'chp-7:s1,7,02-sources/02-Markdown/07_CHP-7.md,2,2,"Orazio Gentileschi painted Muses and Virtues in 1626."\n'
        'chp-7:s2,7,02-sources/02-Markdown/07_CHP-7.md,3,3,"Much later Orazio Gentileschi worked for Charles I in London."\n',
        encoding="utf-8",
    )
    (wdir / "windows-ch15.csv").write_text(
        "segment_id,chapter,source_file,line_start,line_end,text\n"
        'chp-15:s1,15,02-sources/02-Markdown/15_CHP-15.md,1,1,"Filippo Farsetti lived in Venice and patronized Carlo Lodoli."\n',
        encoding="utf-8",
    )

    gdir = tmp_path / "gold"
    gdir.mkdir()
    (gdir / "entities.csv").write_text(
        "gold_id,canonical_name,type,aliases_in_window,segment_ids\n"
        "windows-ch7:G1,Orazio Gentileschi,person,Orazio Gentileschi; Gentileschi,chp-7:s1;chp-7:s2\n"
        "windows-ch7:G2,Muses and Virtues,work,Muses and Virtues,chp-7:s1\n"
        "windows-ch7:G3,Charles I,person,Charles I,chp-7:s2\n"
        "windows-ch7:G4,his family palace,place,his family palace,chp-7:s2\n"
        "windows-ch15:G5,Filippo Farsetti,person,Filippo Farsetti; Farsetti,chp-15:s1\n",
        encoding="utf-8",
    )
    (gdir / "relations.csv").write_text(
        "id,subj,obj,pred,dir,time,role,scope,segment_ids\n"
        "gr1,windows-ch7:G2,windows-ch7:G1,created_by,->,1626,,,chp-7:s1\n"
        "gr2,windows-ch7:G1,windows-ch7:G3,employed_by,->,,,,chp-7:s2\n"
        "gr3,windows-ch7:G4,windows-ch7:G3,owned_by,->,,,,chp-7:s2\n",
        encoding="utf-8",
    )
    (gdir / "statements.csv").write_text(
        "statement_id,segment_id,statement_kind,subj_gold_id,pred,obj_gold_id,evidence_quote\n"
        "gs1,chp-7:s1,relational,windows-ch7:G2,created_by,windows-ch7:G1,Orazio Gentileschi painted Muses and Virtues in 1626.\n",
        encoding="utf-8",
    )

    out_qa = tmp_path / "qa.jsonl"
    rows = qa_gen.generate_from_window_gold(
        gdir, wdir, out_qa,
        counts={"single": 1, "multi": 1, "qualifier": 1, "unsupported": 1},
        seed=7, sources_root=sroot, chapters=(7, 15),
    )
    assert len(rows) == 4 and qa.validate_qa(rows) == []
    by_type = {r["qtype"]: r for r in rows}
    # 泛称 his family palace 被过滤，不出题；自然实体名不带中英双语括号拼接
    assert all("his family palace" not in r["question"] for r in rows)
    assert "（" not in by_type["single"]["question"].split("？")[0]
    # 多跳题跨段标记为 True
    assert by_type["multi"]["provenance"]["cross_segment"] is True
    # 无据题标记待原书终审
    assert by_type["unsupported"]["provenance"]["human_book_verified"] is False
