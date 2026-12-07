"""出题器：从一个金标目录（两张 JSONL）与窗口表出题。

页块是夹具造的人造英文短文（不是书稿），窗口表的 source_file 与行号对准夹具里那份带行号的「原书」。
"""
import hashlib
import json

from gold_fixture import add_mention, make_entity, make_page, make_statement, write_custom_gold, write_pages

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


# ---------- 夹具：两章原书（带行号）、三个页块、一份金标 ----------

CH7_MD, CH15_MD = "02-sources/02-Markdown/07_CHP-7.md", "02-sources/02-Markdown/15_CHP-15.md"
P2_TEXT = "Much later Orazio Gentileschi worked for Charles I in London.\nCharles I owned his family palace there."
P3_TEXT = "Filippo Farsetti lived in Venice and patronized Carlo Lodoli.\nHe never visited London."


def _book(tmp_path) -> dict:
    """第 7 章两个页块（原书第 2–4 行）、第 15 章一个页块（第 1–2 行），以及七条断言的金标。

    能出题的是四条谓词在词表里、原文肯定的关系（created_by、employed_by、travelled_to、patronized_by）；
    另有三条不该出题：主语是泛称的（his family palace）、谓词在词表外的（lived in）、原文否定的（never visited）。
    """
    md = tmp_path / "repo" / "02-sources" / "02-Markdown"
    md.mkdir(parents=True)
    (md / "01_CHP-1.md").write_text("Chapter 1 unrelated text.\n", encoding="utf-8")
    (md / "07_CHP-7.md").write_text(
        "Chapter 7\n"
        "Orazio Gentileschi painted Muses and Virtues in 1626.\n" + P2_TEXT + "\n", encoding="utf-8")
    (md / "07_CHP-7_sec_i.md").write_text("Duplicate split file.\n", encoding="utf-8")
    (md / "15_CHP-15.md").write_text(P3_TEXT + "\n", encoding="utf-8")

    p1 = make_page("c7-01", "Orazio Gentileschi painted Muses and Virtues in 1626.", segment_id="chp-7:s1", line_start=2)
    p2 = make_page("c7-02", P2_TEXT, segment_id="chp-7:s2", line_start=3)
    p3 = make_page("c15-01", P3_TEXT, segment_id="chp-15:s1", line_start=1)
    for page in (p1, p2, p3):
        page["source_file"] = CH7_MD if page["chapter"] == 7 else CH15_MD
    orazio = make_entity(p1, 1, "Orazio Gentileschi", "person", ["Orazio Gentileschi"])
    add_mention(orazio, p2, "Orazio Gentileschi")
    add_mention(orazio, p2, "Gentileschi")              # 第二页里出现的姓氏提法，出题时当别名
    muses = make_entity(p1, 2, "Muses and Virtues", "work", ["Muses and Virtues"])
    charles = make_entity(p2, 1, "Charles I", "person", ["Charles I"])
    palace = make_entity(p2, 2, "his family palace", "place", ["his family palace"])
    london = make_entity(p2, 3, "London", "place", ["London"])
    add_mention(london, p3, "London")                   # 跨章的簇
    farsetti = make_entity(p3, 1, "Filippo Farsetti", "person", ["Filippo Farsetti"])
    venice = make_entity(p3, 2, "Venice", "place", ["Venice"])
    lodoli = make_entity(p3, 3, "Carlo Lodoli", "person", ["Carlo Lodoli"])
    statements = [
        make_statement(p1, 1, muses["id"], "created_by", orazio["id"], "Orazio Gentileschi painted Muses and Virtues",
                       qualifiers={"time": "1626"}),
        make_statement(p2, 1, orazio["id"], "employed_by", charles["id"],
                       "Orazio Gentileschi worked for Charles I in London."),
        make_statement(p2, 2, palace["id"], "owned_by", charles["id"], "Charles I owned his family palace there."),
        make_statement(p2, 3, orazio["id"], "travelled_to", london["id"], P2_TEXT),      # 证据跨两行
        make_statement(p3, 1, farsetti["id"], "lived in", venice["id"], "Filippo Farsetti lived in Venice"),
        make_statement(p3, 2, lodoli["id"], "patronized_by", farsetti["id"],
                       "Filippo Farsetti lived in Venice and patronized Carlo Lodoli."),
        make_statement(p3, 3, farsetti["id"], "travelled_to", london["id"], "He never visited London.",
                       qualifiers={"polarity": "negated"}),
    ]
    return {
        "repo": tmp_path / "repo", "md_dir": md,
        "windows": write_pages(tmp_path / "windows", [p1, p2, p3]),
        "gold": write_custom_gold(tmp_path / "gold",
                                  [orazio, muses, charles, palace, london, farsetti, venice, lodoli], statements),
        "out": tmp_path / "qa.jsonl",
    }


def _generate(book: dict, **counts) -> list[dict]:
    wanted = {"single": 0, "multi": 0, "qualifier": 0, "unsupported": 0} | counts
    return qa_gen.generate_from_gold(book["gold"], book["windows"], book["out"], wanted, seed=7,
                                     sources_root=book["repo"], chapters=(7, 15))


def _by_refs(rows: list[dict]) -> dict[tuple, dict]:
    """有据题按它所依据的断言编号归拢：{kb_refs: 题}。"""
    return {tuple(r["provenance"]["kb_refs"]): r for r in rows if r["qtype"] != "unsupported"}


def test_generate_from_gold_natural_names_cross_segment_and_chapter_scoping(tmp_path):
    """独立于被测知识库的金标出题：题面用自然实体名、优先跨段多跳、无据题扫两章全文排除邻近共现并标记待人工终审。"""
    from experiments.expkit.qa import retrieval

    book = _book(tmp_path)
    # 整章主文件的选取只认第 7、15 章的主文件，不带分节文件
    selected = retrieval.select_canonical_markdown_files(book["md_dir"], chapters=(7, 15))
    assert [p.name for p in selected] == ["07_CHP-7.md", "15_CHP-15.md"]

    rows = _generate(book, single=1, multi=1, qualifier=1, unsupported=1)

    assert len(rows) == 4 and qa.validate_qa(rows) == []
    by_type = {r["qtype"]: r for r in rows}
    # 泛称 his family palace 被过滤，不出题；自然实体名不带中英双语括号拼接
    assert all("his family palace" not in r["question"] for r in rows)
    assert "（" not in by_type["single"]["question"].split("？")[0]
    assert "Muses and Virtues" in by_type["single"]["question"]
    assert by_type["multi"]["provenance"]["cross_segment"] is True
    assert by_type["qualifier"]["qualifiers_expected"] == ["time=1626"]
    # 无据题标记待原书终审
    assert by_type["unsupported"]["provenance"]["human_book_verified"] is False
    a, b = by_type["unsupported"]["provenance"]["pair"]
    # 两章各一个：不同章、不同段，两章全文里也不邻近共现
    assert sorted(page_id[1:].split("-")[0] for page_id in (a.split(":")[0], b.split(":")[0])) == ["15", "7"]


def test_questions_come_from_vocabulary_relations_of_the_gold(tmp_path):
    """题只出自谓词在词表里、原文肯定、两端都是特指专名的关系断言；题记着它所依据的断言编号；别名取自各处提及的写法。"""
    rows = _generate(_book(tmp_path), single=50)
    by_refs = _by_refs(rows)

    assert sorted(by_refs) == [("c15-01:002",), ("c7-01:001",), ("c7-02:001",), ("c7-02:003",)]
    assert "his family palace" not in json.dumps(rows, ensure_ascii=False)
    created = by_refs[("c7-01:001",)]
    assert created["gold_answer"] == "Orazio Gentileschi" and "Gentileschi" in created["gold_aliases"]
    assert created["gold_aliases"][:2] == ["Orazio Gentileschi", "Gentileschi"]
    assert by_refs[("c15-01:002",)]["gold_answer"] == "Filippo Farsetti"     # patronized_by：答的是赞助人
    assert by_refs[("c7-02:003",)]["gold_answer"] == "London"


def test_evidence_lines_come_from_page_offsets(tmp_path):
    """每道题的证据行号由断言证据在页块内的偏移加上页块首行行号换算；跨行的证据给出起止两行。"""
    book = _book(tmp_path)
    rows = _generate(book, single=50, multi=50)
    by_refs = _by_refs(rows)

    assert by_refs[("c7-01:001",)]["gold_evidence"] == [{"source_file": CH7_MD, "source_span": "L2-2"}]
    assert by_refs[("c7-02:001",)]["gold_evidence"] == [{"source_file": CH7_MD, "source_span": "L3-3"}]
    assert by_refs[("c7-02:003",)]["gold_evidence"] == [{"source_file": CH7_MD, "source_span": "L3-4"}]
    assert by_refs[("c15-01:002",)]["gold_evidence"] == [{"source_file": CH15_MD, "source_span": "L1-1"}]
    multi = by_refs[("c7-01:001", "c7-02:001")]
    assert multi["gold_evidence"] == [{"source_file": CH7_MD, "source_span": "L2-2"},
                                      {"source_file": CH7_MD, "source_span": "L3-3"}]
    assert multi["provenance"]["cross_segment"] is True


def test_meta_records_the_hash_of_the_two_tables(tmp_path):
    book = _book(tmp_path)
    _generate(book, single=50)

    meta = json.loads(book["out"].with_name("qa.meta.json").read_text(encoding="utf-8"))
    assert meta["gold_sha256"] == {
        name: hashlib.sha256((book["gold"] / name).read_bytes()).hexdigest()
        for name in ("entities.jsonl", "statements.jsonl")}
    assert meta["generated"] == {"single": 4, "multi": 0, "qualifier": 0, "unsupported": 0}
    # 七条关系断言里三条没出题：主语是泛称的、谓词在词表外的、原文否定的
    assert meta["skips"]["relation_statements_without_a_question"] == 3
