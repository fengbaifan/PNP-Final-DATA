"""读金标目录的共用模块（设计说明 4.6、4.7）：两张表、按章取、图谱边、匹配表、行号换算、页块。"""

import pytest
from gold_fixture import GOLD_PAGES, gold_entities, gold_statements, write_gold, write_gold_windows

from experiments.expkit import gold as G
from experiments.expkit import text_windows as TW
from experiments.expkit.match import match_table as MT
from experiments.expkit.match import predicates as P

CHAPTER_7_ENTITIES = ["c7-01:e1", "c7-01:e2", "c7-01:e3", "c7-01:e4", "c7-01:e5", "c7-02:e1", "c7-02:e2"]


def test_load_gold_reads_two_tables_and_indexes_them(tmp_path):
    gold = G.load_gold(write_gold(tmp_path / "g"))
    assert gold.directory == tmp_path / "g" and gold.chapters == (7, 15)
    assert gold.pages() == ("c7-01", "c7-02", "c15-01")
    assert gold.entity("c7-01:e1")["pages"] == ["c7-01", "c15-01"] and gold.has_entity("c7-01:e1")
    assert not gold.has_entity("c7-01:e99")
    assert [m["id"] for m in gold.entity("c7-01:e1")["mentions"]] == ["c7-01:m1", "c15-01:m1"]
    assert [s["id"] for s in gold.statements] == [s["id"] for s in gold_statements()]


def test_chapter_views_split_a_cross_chapter_cluster_into_both_chapters(tmp_path):
    gold = G.load_gold(write_gold(tmp_path / "g"))
    assert [e["id"] for e in gold.entities_in(15)] == ["c7-01:e1"]
    assert [e["id"] for e in gold.entities_in(7)] == CHAPTER_7_ENTITIES
    assert [s["id"] for s in gold.statements_in(15)] == ["c15-01:001"]        # 按断言所在的页块分章，不看主语在哪些章
    assert len(gold.statements_in(7)) == 6


def test_graph_edges_exclude_negated_and_hypothetical_and_attributes(tmp_path):
    gold = G.load_gold(write_gold(tmp_path / "g"))
    vocabulary = P.load_vocabulary()
    assert "travelled_to" in vocabulary and "employed_by" in vocabulary and "wrote to" not in vocabulary
    assert {s["id"] for s in gold.graph_edges()} == {"c7-01:001", "c7-01:002", "c7-02:001"}
    assert {s["id"] for s in gold.graph_edges() if s["predicate"] in vocabulary} == {"c7-01:001", "c7-01:002"}   # 三元组指标只取词表内的边


def _load_mutated(tmp_path, name, *, entities=None, statements=None):
    import copy
    return G.load_gold(write_gold(
        tmp_path / name,
        entities=copy.deepcopy(gold_entities()) if entities is None else entities,
        statements=copy.deepcopy(gold_statements()) if statements is None else statements))


def test_load_gold_names_broken_references_and_duplicates(tmp_path):
    rows = gold_statements()
    rows[0]["subject"] = "c7-01:e99"
    with pytest.raises(G.GoldError, match=r"c7-01:001.*主语.*c7-01:e99"):
        _load_mutated(tmp_path, "subject", statements=rows)
    rows = gold_statements()
    rows[0]["object"] = "somewhere"
    with pytest.raises(G.GoldError, match=r"c7-01:001.*宾语.*somewhere"):
        _load_mutated(tmp_path, "object", statements=rows)
    rows = gold_statements()
    rows.append(dict(rows[1]))
    with pytest.raises(G.GoldError, match="c7-01:002.*重复"):
        _load_mutated(tmp_path, "dup", statements=rows)
    rows = gold_statements()
    rows[2]["object"] = " "
    with pytest.raises(G.GoldError, match=r"c7-01:003.*属性值"):
        _load_mutated(tmp_path, "empty", statements=rows)
    ents = gold_entities()
    ents[0]["pages"] = ["c7-01"]
    with pytest.raises(G.GoldError, match=r"c7-01:e1.*pages"):
        _load_mutated(tmp_path, "pages", entities=ents)
    ents = gold_entities()
    ents[1]["mentions"][0]["id"] = "c7-01:m1"
    with pytest.raises(G.GoldError, match="c7-01:m1.*重复"):
        _load_mutated(tmp_path, "dupm", entities=ents)
    rows = gold_statements()
    rows[0]["origin"] = "c7-01:001"
    with pytest.raises(G.GoldError, match=r"c7-01:001.*origin"):
        _load_mutated(tmp_path, "origin", statements=rows)


def test_load_gold_refuses_a_relation_whose_subject_and_object_are_one_entity(tmp_path):
    rows = gold_statements()
    rows[0]["object"] = rows[0]["subject"]
    with pytest.raises(G.GoldError, match=r"c7-01:001.*主语和宾语是同一个实体.*c7-01:e1"):
        _load_mutated(tmp_path, "loop", statements=rows)


def test_load_gold_names_a_missing_file(tmp_path):
    write_gold(tmp_path / "g", statements=None)
    with pytest.raises(FileNotFoundError, match="statements.jsonl"):
        G.load_gold(tmp_path / "g")


def test_page_helpers_order_and_split_ids():
    assert TW.page_order("c15-01") == (15, 1) and TW.page_order("c7-10") == (7, 10)
    assert TW.chapter_of("c7-10") == 7 and TW.page_index("c7-10") == "10"


def test_line_numbers_map_page_offsets_to_book_lines():
    page = {"line_start": 10, "text": "a\nb\nc"}
    assert TW.line_numbers(page, 0, 1) == (10, 10)
    assert TW.line_numbers(page, 2, 3) == (11, 11)
    assert TW.line_numbers(page, 1, 5) == (10, 12)
    assert TW.line_numbers(page, 5, 5) == (12, 12)


def test_load_pages_reads_every_window_table_by_chapter(tmp_path):
    windows = write_gold_windows(tmp_path / "windows")
    pages = TW.load_pages(windows)
    assert list(pages) == ["c7-01", "c7-02", "c15-01"]
    assert pages["c7-01"]["text"] == GOLD_PAGES["c7-01"]["text"] and pages["c15-01"]["page"] == "c15-01"
    assert list(TW.load_pages(windows, chapters=(15,))) == ["c15-01"]
    assert [p["page"] for p in TW.read_pages(windows / "windows-ch7.csv", 7)] == ["c7-01", "c7-02"]


def test_matches_table_has_chapter_column_and_round_trips(tmp_path):
    row = {"track": "", "system": "s", "run_id": "r1", "chapter": 7, "gold_id": "c7-01:e1", "sys_id": "x1",
           "match_type": "exact", "tier": "", "confirmed": True, "reason": "t"}
    assert MT.load_matches(tmp_path) == []                                   # 没有匹配表就是空表
    MT.write_matches(tmp_path, [row])
    back = MT.load_matches(tmp_path)[0]
    assert list(back) == list(MT.MATCH_COLUMNS)
    assert back["chapter"] == 7 and back["confirmed"] is True and back["gold_id"] == "c7-01:e1"
    from experiments.expkit import inputs
    raw = inputs.read_csv_rows(tmp_path / MT.MATCHES_FILE)[0]
    assert raw["chapter"] == "7" and raw["confirmed"] == "true"             # 表里照旧写成字符串
