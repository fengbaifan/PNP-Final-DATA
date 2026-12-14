import pytest

from candidate_fixture import PAGE_TEXT, STATEMENTS_A, STATEMENTS_B, fixture_page_entities
from experiments.expkit.goldbuild.sentences import split_sentences
from experiments.expkit.goldbuild.candidates.statements import (
    build_statement_candidates, check_statements, render_entity_list)

SYMMETRIC = {"corresponded_with", "friend_of", "same_as"}


def test_render_entity_list_marks_colliding_wordings_with_context():
    assert render_entity_list(fixture_page_entities(), PAGE_TEXT).splitlines() == [
        "e1 | Don Antonio Ruffo | person | Don Antonio Ruffo、Ruffo",
        "e2 | Guercino | person | Guercino",
        "e3 | a picture | work | a picture",
        "e4 | the King | person | the King（a picture, and the King praised it.）",
        "e5 | Pietro Tacca | person | Pietro Tacca",
        "e6 | London | place | London",
        "e7 | Florence | place | Florence",
        "e8 | Tacca | person | Tacca",
        "e9 | Richelieu | person | Richelieu（who worked for Richelieu.）",
        "e10 | Richelieu | place | Richelieu（The chateau at Richelieu was described in）",
        "e11 | the King | person | the King（in 1635, and the King admired it.）",
    ]


def test_check_statements_reports_every_bad_field():
    problems, obj = check_statements({"statements": [
        {"subject": "e99", "predicate": "praised", "object": "e3", "kind": "relation", "evidence": "the King praised it"},
        {"subject": "e8", "predicate": "was a", "object": "e18", "kind": "attribute", "evidence": "Tacca was a Florentine sculptor"},
        {"subject": "e1", "predicate": "met", "object": "e2", "kind": "relation", "evidence": "they never met"},
        {"subject": "E4", "predicate": "praised", "object": "E3", "kind": "relation",
         "qualifiers": {"time": "1635"}, "evidence": "the King praised it"},
    ]}, PAGE_TEXT, fixture_page_entities())
    assert problems == [
        "statements.0: 主语 e99 不在实体清单里",
        "statements.1: kind 是 attribute，宾语却长得像实体编号（e18）；两个实体之间的关系用 relation",
        "statements.2: 证据引文未逐字出现在页块正文中",
    ]
    assert obj["statements"][3] == {"subject": "e4", "predicate": "praised", "object": "e3", "kind": "relation",
                                    "qualifiers": {"time": "1635"}, "evidence": "the King praised it"}


def test_check_statements_returns_structure_errors_first():
    problems, _ = check_statements({"statements": [
        {"subject": "e1", "predicate": "x", "object": "e2", "kind": "event", "evidence": "not in the page"}]},
        PAGE_TEXT, fixture_page_entities())
    assert problems == ["statements.0.kind: Input should be 'relation' or 'attribute'"]


def test_build_statement_candidates_merges_identical_and_symmetric():
    spans = split_sentences(PAGE_TEXT)
    got = build_statement_candidates("c7-01", PAGE_TEXT, spans, fixture_page_entities(),
                                     STATEMENTS_A, STATEMENTS_B, symmetric=SYMMETRIC)
    assert [(s["id"], s["subject"], s["predicate"], s["object"], s["kind"], s["qualifiers"], tuple(s["proposed_by"]))
            for s in got] == [
        ("c7-01:001", "c7-01:e1", "corresponded_with", "c7-01:e2", "relation", {"time": "1660"}, ("annot_a", "annot_b")),
        ("c7-01:002", "c7-01:e4", "praised", "c7-01:e3", "relation", {}, ("annot_a",)),
        ("c7-01:003", "c7-01:e4", "praised", "c7-01:e3", "relation", {"modality": "uncertain"}, ("annot_b",)),
        ("c7-01:004", "c7-01:e5", "travelled_to", "c7-01:e6", "relation", {"modality": "hypothetical"}, ("annot_a", "annot_b")),
        ("c7-01:005", "c7-01:e8", "was a", "Florentine sculptor", "attribute", {}, ("annot_a", "annot_b")),
        ("c7-01:006", "c7-01:e8", "worked for", "c7-01:e9", "relation", {}, ("annot_a",)),
        ("c7-01:007", "c7-01:e9", "employed", "c7-01:e8", "relation", {}, ("annot_b",)),
    ]
    assert got[3]["evidence"] == {"start": 107, "end": 144, "quote": "Pietro Tacca wished to come to London"}   # 取较长的一条
    assert got[0]["evidence"] == {"start": 0, "end": 43, "quote": "Don Antonio Ruffo wrote to Guercino in 1660"}


def test_merge_requires_the_same_evidence_sentence():
    text = "Ruffo wrote to Guercino. Guercino received a letter from Ruffo."
    first = dict(subject="e1", predicate="corresponded_with", object="e2", kind="relation",
                 qualifiers={}, evidence="Ruffo wrote to Guercino")
    second = dict(first, subject="e2", object="e1", evidence="Guercino received a letter from Ruffo")
    candidates = build_statement_candidates(
        "c7-01", text, split_sentences(text), fixture_page_entities(),
        [first], [dict(first, evidence="wrote to Guercino"), second], symmetric=SYMMETRIC)
    assert [(c["id"], c["evidence"]["quote"], c["proposed_by"]) for c in candidates] == [
        ("c7-01:001", first["evidence"], ["annot_a", "annot_b"]),
        ("c7-01:002", second["evidence"], ["annot_b"]),
    ]


def test_qualifier_order_is_irrelevant_but_the_values_must_match():
    text = "Ruffo wrote to Guercino in 1660."
    first = dict(subject="e1", predicate="corresponded_with", object="e2", kind="relation",
                 qualifiers={"time": "1660", "modality": "uncertain"}, evidence=text)
    same = dict(first, qualifiers={"modality": "uncertain", "time": "1660"})
    different = dict(first, qualifiers={"time": "1660"})
    got = build_statement_candidates("c7-01", text, split_sentences(text), fixture_page_entities(),
                                     [first], [same, different])
    assert [c["proposed_by"] for c in got] == [["annot_a", "annot_b"], ["annot_b"]]


def test_unknown_entity_reference_raises():
    spans = split_sentences(PAGE_TEXT)
    bad = [{"subject": "e99", "predicate": "x", "object": "e1", "kind": "relation", "qualifiers": {}, "evidence": "Guercino"}]
    with pytest.raises(ValueError, match="e99"):
        build_statement_candidates("c7-01", PAGE_TEXT, spans, fixture_page_entities(), bad, [])


def test_check_statements_rejects_relation_mislabelled_as_attribute():
    """宾语长得像实体编号时，不管它在不在清单里，都不能当成属性值。"""
    problems, _ = check_statements({"statements": [
        {"subject": "e5", "predicate": "travelled_to", "object": "e6", "kind": "attribute",
         "evidence": "wished to come to London"},
        {"subject": "e8", "predicate": "was a", "object": "e18", "kind": "attribute",
         "evidence": "Tacca was a Florentine sculptor"},
    ]}, PAGE_TEXT, fixture_page_entities())
    assert problems == [
        "statements.0: kind 是 attribute，宾语却长得像实体编号（e6）；两个实体之间的关系用 relation",
        "statements.1: kind 是 attribute，宾语却长得像实体编号（e18）；两个实体之间的关系用 relation",
    ]


def test_entity_list_keeps_one_line_per_entity_when_a_mention_spans_a_line_break():
    from candidate_fixture import ground
    from experiments.expkit.goldbuild.candidates.entities import build_page_entities
    page = "Duke\nVincenzo came to Rome. Vincenzo stayed."
    a = ground([("Duke\nVincenzo", "person", "g1", "Duke\nVincenzo came to"),
                ("Rome", "place", "g2", "came to Rome."),
                ("Vincenzo", "person", "g1", "Vincenzo stayed")], page)
    pe = build_page_entities("c7-01", 7, page, {0, 23}, a, [])
    assert render_entity_list(pe, page).splitlines() == [
        "e1 | Duke Vincenzo | person | Duke Vincenzo、Vincenzo",
        "e2 | Rome | place | Rome",
    ]


def test_check_statements_grounds_evidence_with_tolerance():
    from candidate_fixture import ground
    from experiments.expkit.goldbuild.candidates.entities import build_page_entities
    page = "Florence was famous for its wealth because ofthe artists who settled there."
    a = ground([("Florence", "place", "g1", "Florence was famous")], page)
    pe = build_page_entities("c7-01", 7, page, {0}, a, a)
    problems, _ = check_statements({"statements": [
        {"subject": "e1", "predicate": "was famous", "object": "wealth", "kind": "attribute", "qualifiers": {},
         "evidence": "Florence was famous ... because of the artists"},     # 省略号跳过中间文字、原文缺空格
    ]}, page, pe)
    assert problems == []


def test_check_statements_rejects_a_relation_from_an_entity_to_itself():
    problems, _ = check_statements({"statements": [
        {"subject": "e5", "predicate": "compared_with", "object": "e5", "kind": "relation",
         "evidence": "wished to come to London"}]}, PAGE_TEXT, fixture_page_entities())
    assert problems == ["statements.0: 关系的主语和宾语是同一个实体（e5）"]
