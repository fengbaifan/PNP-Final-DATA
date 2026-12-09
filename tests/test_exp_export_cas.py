import json
from pathlib import Path

import pytest
from cassis import load_cas_from_json, load_typesystem

from experiments.expkit.goldbuild.adjudication import to_cas as cas

SENT = "de.tudarmstadt.ukp.dkpro.core.api.segmentation.type.Sentence"


def _tiny_candidate(text="Charles came. He left."):
    return {"page": "c7-01", "segment_id": "s", "chapter": 7, "source_file": "x.md", "line_start": 1, "line_end": 2, "text": text,
            "sentences": [{"id": "c7-01:s1", "start": 0, "end": 13}, {"id": "c7-01:s2", "start": 14, "end": 22}],
            "entities": [{"id": "c7-01:e1", "name": "Charles", "type": "person",
                          "mentions": [{"id": "c7-01:m1", "start": 0, "end": 7, "text": "Charles", "type": "person",
                                        "proposed_by": ["annot_a", "annot_b"]}]}],
            "statements": [{"id": "c7-01:001", "subject": "c7-01:e1", "predicate": "left", "object": "early", "kind": "attribute",
                            "qualifiers": {"time": "1660"}, "evidence": {"start": 14, "end": 21, "quote": "He left"},
                            "proposed_by": ["annot_a"]}]}


def test_export_round_trips_through_cassis(tmp_path):
    src, out = tmp_path / "c7-01.json", tmp_path / "out"
    src.write_text(json.dumps(_tiny_candidate()), encoding="utf-8")
    assert cas.export_page(src, out / "c7-01.cas.json") == out / "c7-01.cas.json"
    with open(out / "c7-01.cas.json", "rb") as fh:
        back = load_cas_from_json(fh)
    assert back.get_sofa().sofaString == "Charles came. He left."
    assert [(s.id, s.begin, s.end) for s in back.select(SENT)] == [("c7-01:s1", 0, 13), ("c7-01:s2", 14, 22)]
    m = next(iter(back.select("custom.EntityMention")))
    assert (m.id, m.entity, m.entity_type, m.proposed_by, m.get_covered_text()) == (
        "c7-01:m1", "c7-01:e1", "person", "annot_a;annot_b", "Charles")
    s = next(iter(back.select("custom.Statement")))
    assert (s.id, s.kind, s.subject, s.predicate, s.object, s.time, s.modality, s.begin, s.end) == (
        "c7-01:001", "attribute", "c7-01:e1", "left", "early", "1660", "", 14, 22)


def test_offsets_are_utf16_units_for_non_bmp_text(tmp_path):
    text = "a😀 Charles came. He left."
    src, out = tmp_path / "c7-01.json", tmp_path / "out"
    doc = _tiny_candidate(text)
    doc["sentences"] = [{"id": "c7-01:s1", "start": 0, "end": 16}, {"id": "c7-01:s2", "start": 17, "end": 25}]
    doc["entities"][0]["mentions"][0].update(start=3, end=10)
    src.write_text(json.dumps(doc), encoding="utf-8")
    cas.export_page(src, out / "x.cas.json")
    structures = json.loads((out / "x.cas.json").read_text(encoding="utf-8"))["%FEATURE_STRUCTURES"]
    assert sorted((f["begin"], f["end"]) for f in structures if f.get("%TYPE") == SENT) == [(0, 17), (18, 26)]
    assert [(f["begin"], f["end"]) for f in structures if f.get("%TYPE") == "custom.EntityMention"] == [(4, 11)]


def test_typesystem_has_no_reserved_feature_name(tmp_path):
    xml = cas.write_typesystem(tmp_path / "ts.xml").read_text(encoding="utf-8")
    assert "<name>type</name>" not in xml and "<name>entity_type</name>" in xml
    ts = load_typesystem(xml)
    assert {f.name for f in ts.get_type("custom.EntityMention").features} == {"id", "entity", "entity_type", "proposed_by"}


def test_typesystem_has_keep_flag_and_merge_suggestion_type(tmp_path):
    ts = load_typesystem(cas.write_typesystem(tmp_path / "ts.xml").read_text(encoding="utf-8"))
    statement = {f.name: f.rangeType.name for f in ts.get_type("custom.Statement").features}
    assert statement["keep"] == "uima.cas.Boolean" and statement["evidence"] == "uima.cas.String"
    suggestion = {f.name: f.rangeType.name for f in ts.get_type("custom.MergeSuggestion").features}
    assert suggestion == {"first": "uima.cas.String", "second": "uima.cas.String", "summary": "uima.cas.String",
                          "context": "uima.cas.String", "merge": "uima.cas.Boolean", "keep_apart": "uima.cas.Boolean"}
    assert ts.get_type("custom.MergeSuggestion").supertype.name == "uima.tcas.Annotation"


def _exported(candidates_dir, page):
    out = Path(candidates_dir).parent / f"{page}.cas.json"
    chapter, _, index = page[1:].partition("-")
    cas.export_page(Path(candidates_dir) / f"ch{chapter}" / f"{index}.json", out,
                    suggestions=cas.merge_suggestions(candidates_dir, page))
    with open(out, "rb") as fh:
        return load_cas_from_json(fh)


def test_export_marks_merge_suggestions_once_on_the_first_entity_page(tmp_path):
    from candidate_fixture import candidates_dir_with_page_one
    back = _exported(candidates_dir_with_page_one(tmp_path), "c7-01")
    found = sorted((s.first, s.second, s.merge, s.keep_apart) for s in back.select("custom.MergeSuggestion"))
    assert found == [("c7-01:e4", "c7-01:e11", False, False), ("c7-01:e5", "c7-01:e8", False, False)]
    first = next(s for s in back.select("custom.MergeSuggestion") if s.first == "c7-01:e4")
    sentence = next(s for s in back.select(SENT) if s.begin <= first.begin < s.end)
    assert (first.begin, first.end) == (sentence.begin, sentence.end)          # 锚在 first 首次提及所在的那一句
    assert first.summary == "c7-01:e4 the King ← c7-01:e11 the King" and first.context == ""
    assert all(s.keep is False for s in back.select("custom.Statement"))       # 候选断言的 keep 栏都没勾


def test_export_ignores_cross_chapter_and_other_pages_suggestions(tmp_path):
    from gold_fixture import write_candidates
    _, cands = write_candidates(tmp_path)
    suggestions = cas.merge_suggestions(cands, "c7-01")
    assert [(s["first"], s["second"]) for s in suggestions] == [
        ("c7-01:e4", "c7-01:e11"), ("c7-01:e5", "c7-01:e8"), ("c7-01:e5", "c7-02:e4"),
        ("c7-01:e8", "c7-02:e1"), ("c7-01:e8", "c7-02:e4")]
    assert all(s["context"] == "" for s in suggestions[:2])                     # 同页的不带上下文
    across = next(s for s in suggestions if s["second"] == "c7-02:e4")
    assert across["context"] == "c7-02：Ferdinando Tacca stayed."              # 别页的给出它在那一页的那一句
    assert across["summary"] == "c7-01:e5 Pietro Tacca ← c7-02:e4 Ferdinando Tacca"
    assert cas.merge_suggestions(cands, "c7-02") == [] and cas.merge_suggestions(cands, "c15-01") == []


def test_a_merge_suggestion_pointing_outside_the_entity_list_is_named(tmp_path):
    """清单被改动过、合并建议指向清单里没有的实体：报错点名是哪个实体的建议指向谁，不是一处 KeyError。"""
    from gold_fixture import write_candidates
    _, cands = write_candidates(tmp_path)
    path = cands / "entities.jsonl"
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    next(row for row in rows if row["id"] == "c7-01:e4")["merge_suggestions"].append("c7-01:e99")
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
    with pytest.raises(ValueError, match="c7-01:e4.*c7-01:e99"):
        cas.merge_suggestions(cands, "c7-01")


def test_a_suggestion_whose_first_entity_is_not_on_the_page_is_named(tmp_path):
    src, out = tmp_path / "c7-01.json", tmp_path / "out"
    src.write_text(json.dumps(_tiny_candidate()), encoding="utf-8")
    suggestion = {"first": "c7-01:e9", "second": "c7-02:e1", "summary": "c7-01:e9 ← c7-02:e1"}
    with pytest.raises(ValueError, match="c7-01:e9.*不在这一页"):
        cas.export_page(src, out / "c7-01.cas.json", suggestions=[suggestion])
    assert not out.exists()


def test_export_carries_every_sentence_mention_and_statement(tmp_path):
    src, out = tmp_path / "c7-01.json", tmp_path / "out"
    src.write_text(json.dumps(_tiny_candidate()), encoding="utf-8")
    cas.export_page(src, out / "c7-01.cas.json")
    kinds = [f.get("%TYPE") for f in json.loads((out / "c7-01.cas.json").read_text(encoding="utf-8"))["%FEATURE_STRUCTURES"]]
    assert kinds.count(SENT) == 2 and kinds.count("custom.EntityMention") == 1 and kinds.count("custom.Statement") == 1
