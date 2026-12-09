from candidate_fixture import MENTIONS_2, PAGE2_TEXT, fixture_page_entities, ground
from experiments.expkit.goldbuild.candidates.clusters import build_entity_rows
from experiments.expkit.goldbuild.candidates.entities import build_page_entities
from experiments.expkit.goldbuild.sentences import split_sentences


def _three_pages():
    page2 = ground(MENTIONS_2, PAGE2_TEXT)
    pe2 = build_page_entities("c7-02", 7, PAGE2_TEXT, {b for b, _ in split_sentences(PAGE2_TEXT)}, page2, page2)
    page3 = "Pietro Tacca died here.\n"
    g3 = ground([("Pietro Tacca", "person", "g1", "Pietro Tacca died")], page3)
    pe3 = build_page_entities("c15-01", 15, page3, {b for b, _ in split_sentences(page3)}, g3, g3)
    return [fixture_page_entities(), pe2, pe3]


def test_default_clusters_merge_same_proper_name_with_compatible_type():
    rows = {r["id"]: r for r in build_entity_rows(_three_pages())}
    assert rows["c7-02:e3"]["cluster"] == "c7-01:e1"            # Antonio Ruffo 与 Don Antonio Ruffo
    assert rows["c15-01:e1"]["cluster"] == "c7-01:e5"           # Pietro Tacca 跨章
    assert rows["c7-01:e5"]["cross_chapter"] is True
    assert rows["c15-01:e1"]["cross_chapter"] is True
    assert rows["c7-01:e1"]["cross_chapter"] is False
    assert rows["c7-02:e5"]["cluster"] == "c7-02:e5"            # The King 是称谓，不自动并
    assert rows["c7-01:e9"]["cluster"] == "c7-01:e9" and rows["c7-01:e10"]["cluster"] == "c7-01:e10"


def test_cross_page_suggestions_by_containment_or_surname():
    rows = {r["id"]: r for r in build_entity_rows(_three_pages())}
    assert rows["c7-01:e5"]["merge_suggestions"] == ["c7-01:e8", "c7-02:e4"]
    assert rows["c7-01:e8"]["merge_suggestions"] == ["c7-01:e5", "c7-02:e1", "c7-02:e4", "c15-01:e1"]
    assert rows["c7-02:e4"]["merge_suggestions"] == ["c7-01:e5", "c7-01:e8", "c15-01:e1"]
    assert rows["c7-01:e4"]["merge_suggestions"] == ["c7-01:e11"]     # 页内建议也在这里
    assert rows["c7-02:e5"]["merge_suggestions"] == []                # 称谓不产生建议
    assert rows["c7-01:e3"]["merge_suggestions"] == []                # a picture 不是专名


def test_rows_are_ordered_and_have_the_spec_fields():
    rows = build_entity_rows(_three_pages())
    assert list(rows[0]) == ["id", "page", "name", "type", "cluster", "cross_chapter", "merge_suggestions"]
    assert [r["id"] for r in rows][:3] == ["c7-01:e1", "c7-01:e2", "c7-01:e3"]
    assert len(rows) == 11 + 5 + 1 and rows[-1]["page"] == "c15-01" and rows[0]["page"] == "c7-01"
