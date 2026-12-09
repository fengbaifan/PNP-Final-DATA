import json

import pytest

from candidate_fixture import (
    PAGE_TEXT, candidates_dir_with_page_one, raw_record, write_raw_outputs, write_windows)


def test_build_candidates_writes_every_artifact_and_is_deterministic(tmp_path):
    from experiments.expkit.goldbuild.candidates.build import build_candidates
    windows = write_windows(tmp_path)
    raw = write_raw_outputs(tmp_path / "raw")
    out1, out2 = tmp_path / "c1", tmp_path / "c2"
    with pytest.raises(ValueError, match="c7-02、c15-01"):        # 另外两页没有原始输出
        build_candidates(windows, raw, out1, (7, 15))
    with pytest.raises(ValueError, match="c7-02、c15-01"):        # 同样的输入再生成一次，用来比编号是否稳定
        build_candidates(windows, raw, out2, (7, 15))
    for name in ("ch7/01.json", "entities.jsonl", "review-ch7.md", "manifest.json"):
        assert (out1 / name).read_bytes() == (out2 / name).read_bytes(), name
    doc = json.loads((out1 / "ch7/01.json").read_text(encoding="utf-8"))
    assert list(doc) == ["page", "segment_id", "chapter", "source_file", "line_start", "line_end", "text",
                         "sentences", "entities", "statements"]
    assert doc["page"] == "c7-01" and doc["chapter"] == 7 and doc["line_start"] == 1 and doc["text"] == PAGE_TEXT
    assert doc["sentences"] == [{"id": "c7-01:s1", "start": 0, "end": 44}, {"id": "c7-01:s2", "start": 45, "end": 106},
                                {"id": "c7-01:s3", "start": 107, "end": 172}, {"id": "c7-01:s4", "start": 173, "end": 230},
                                {"id": "c7-01:s5", "start": 231, "end": 313}]
    assert len(doc["entities"]) == 11 and len(doc["statements"]) == 7
    assert all(PAGE_TEXT[m["start"]:m["end"]] == m["text"] for e in doc["entities"] for m in e["mentions"])
    assert all(PAGE_TEXT[s["evidence"]["start"]:s["evidence"]["end"]] == s["evidence"]["quote"] for s in doc["statements"])
    assert all(doc["text"][s["start"]:s["end"]].strip() for s in doc["sentences"])
    rows = [json.loads(x) for x in (out1 / "entities.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 11
    assert rows[4] == {"id": "c7-01:e5", "page": "c7-01", "name": "Pietro Tacca", "type": "person",
                       "cluster": "c7-01:e5", "cross_chapter": False, "merge_suggestions": ["c7-01:e8"]}


def test_manifest_counts_pages_and_names_failed_inputs(tmp_path):
    from experiments.expkit.goldbuild.candidates.build import build_candidates
    windows, out = write_windows(tmp_path), tmp_path / "out"
    raw = write_raw_outputs(tmp_path / "raw")
    with pytest.raises(ValueError, match="c7-02、c15-01"):
        build_candidates(windows, raw, out, (7, 15))
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["pages"] == [{"page": "c7-01", "segment_id": "chp-7:07_CHP-7:l1-9", "sentences": 5, "entities": 11,
                                  "entities_type_empty": 0, "mentions": 13, "statements": 7, "statements_both": 3,
                                  "raw_statements": {"annot_a": 5, "annot_b": 5}}]
    assert {(f["page"], f["step"], f["role"]) for f in manifest["failed"]} == {
        (p, s, r) for p in ("c7-02", "c15-01") for s in ("entities", "statements") for r in ("annot_a", "annot_b")}
    assert all(f["reasons"] == ["缺少原始输出文件"] for f in manifest["failed"])
    write_raw_outputs(raw, {("statements", "annot_b"): raw_record(raw, "statements", "annot_b", problems=["解析重试用尽"])})
    with pytest.raises(ValueError, match="c7-01、c7-02、c15-01"):
        build_candidates(windows, raw, out, (7, 15))
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["pages"] == []
    failed = {(f["page"], f["step"], f["role"]): f["reasons"] for f in manifest["failed"]}
    assert failed[("c7-01", "statements", "annot_b")] == ["解析重试用尽"]


def test_review_draft_shows_candidates_entities_and_suggestions(tmp_path):
    md = (candidates_dir_with_page_one(tmp_path) / "review-ch7.md").read_text(encoding="utf-8")
    lines = md.splitlines()
    assert lines[0] == "## c7-01（第 7 章第 1 页，L1-L9）：5 句，11 个实体，7 条候选断言（两个模型都提出 3 条）"
    assert "**s3** Pietro Tacca wished to come to London, but he stayed in Florence." in lines
    assert ("- c7-01:004 | 都提出 | c7-01:e5 Pietro Tacca | travelled_to | c7-01:e6 London | modality=hypothetical"
            " | “Pietro Tacca wished to come to London”") in lines
    praised = [x for x in lines if x.startswith("- c7-01:00") and "praised" in x]
    assert len(praised) == 2 and all(x.endswith(" ≈") for x in praised)
    predicates = [x for x in lines if x.startswith("- c7-01:00") and ("worked for" in x or "employed" in x)]
    assert len(predicates) == 2 and all("（词表外）" in x for x in predicates)
    attribute = next(x for x in lines if x.startswith("- c7-01:005 "))
    assert "| “Florentine sculptor” |  | “Tacca was a Florentine sculptor”" in attribute
    assert "- c7-01:e11 | the King | person | the King" in lines
    suggestions = [x for x in lines if x.startswith("- ？")]
    assert len(suggestions) == 2
    assert suggestions[0].startswith("- ？c7-01:e4 the King 与 c7-01:e11 the King 可能是同一对象：")
    assert suggestions[0].count("“") == 2 and " / " in suggestions[0]


def test_cross_chapter_suggestions_do_not_break_the_readable_draft(tmp_path):
    from candidate_fixture import write_all_raw_outputs
    from experiments.expkit.goldbuild.candidates.build import build_candidates
    windows, out = write_windows(tmp_path), tmp_path / "out"
    manifest = build_candidates(windows, write_all_raw_outputs(tmp_path / "raw"), out, (7, 15))
    assert [p["page"] for p in manifest["pages"]] == ["c7-01", "c7-02", "c15-01"]
    review7 = (out / "review-ch7.md").read_text(encoding="utf-8").splitlines()
    review15 = (out / "review-ch15.md").read_text(encoding="utf-8").splitlines()
    assert "- ？c7-01:e8 Tacca 与 c15-01:e1 Pietro Tacca 可能是同一对象（在 c15-01）" in review7
    assert "- ？c7-01:e8 Tacca 与 c15-01:e1 Pietro Tacca 可能是同一对象（在 c7-01）" in review15
    assert any(x.startswith("合并建议（跨章，可以不处理）：") for x in review7)
    assert (out / "entities.jsonl").exists() and (out / "ch15/01.json").exists()


def test_build_refuses_statements_made_on_a_different_entity_list(tmp_path):
    """第 1 步重做过之后，第 3 步旧的断言输出依据的是另一份实体清单，不能拿来生成候选。"""
    from candidate_fixture import MENTIONS_B, _mentions, write_raw_outputs
    from experiments.expkit.goldbuild.candidates.build import build_candidates
    windows, out = write_windows(tmp_path), tmp_path / "out"
    raw = write_raw_outputs(tmp_path / "raw")
    changed = {"mentions": [_mentions(MENTIONS_B)["mentions"][i] for i in range(len(MENTIONS_B)) if i != 3]}
    write_raw_outputs(raw, {("entities", "annot_b"): raw_record(raw, "entities", "annot_b", accepted=changed),
                            ("statements", "annot_a"): "keep", ("statements", "annot_b"): "keep"})
    with pytest.raises(ValueError, match="c7-01"):
        build_candidates(windows, raw, out, (7,), pages=["c7-01"])
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    stale = {(f["step"], f["role"]) for f in manifest["failed"] if any("实体清单" in r for r in f["reasons"])}
    assert stale == {("statements", "annot_a"), ("statements", "annot_b")}
    assert not (out / "ch7/01.json").exists()


def test_pages_subset_does_not_wipe_other_pages(tmp_path):
    from candidate_fixture import write_all_raw_outputs
    from experiments.expkit.goldbuild.candidates.build import build_candidates
    windows, out = write_windows(tmp_path), tmp_path / "out"
    raw = write_all_raw_outputs(tmp_path / "raw")
    build_candidates(windows, raw, out, (7, 15))
    assert (out / "ch7/02.json").exists() and (out / "ch15/01.json").exists()
    with pytest.raises(ValueError, match="未选"):
        build_candidates(windows, raw, out, (7,), pages=["c7-01"])
    assert (out / "ch7/02.json").exists() and (out / "ch15/01.json").exists()      # 一个文件都没被删


def test_review_draft_flags_untyped_entities_and_splits_suggestions_by_chapter():
    from experiments.expkit.goldbuild.candidates import review_markdown as render
    text = "The Florentine sculptor worked in Florence.\n"
    doc = {"page": "c7-01", "line_start": 1, "line_end": 2, "text": text,
           "sentences": [{"id": "c7-01:s1", "start": 0, "end": 40}],
           "entities": [{"id": "c7-01:e1", "name": "the Florentine sculptor", "type": None,
                         "mentions": [{"id": "c7-01:m1", "start": 0, "end": 22,
                                       "text": "The Florentine sculptor", "type": "person"}]},
                        {"id": "c7-01:e2", "name": "Florence", "type": "place",
                         "mentions": [{"id": "c7-01:m2", "start": 33, "end": 40,
                                       "text": "Florence", "type": "place"}]}],
           "statements": []}
    rows = [{"id": "c7-01:e1", "page": "c7-01", "name": "the Florentine sculptor", "type": None,
             "cluster": "c7-01:e1", "cross_chapter": False, "merge_suggestions": ["c7-01:e2", "c15-01:e1"]},
            {"id": "c7-01:e2", "page": "c7-01", "name": "Florence", "type": "place",
             "cluster": "c7-01:e2", "cross_chapter": False, "merge_suggestions": ["c7-01:e1"]},
            {"id": "c15-01:e1", "page": "c15-01", "name": "the Florentine sculptor", "type": "person",
             "cluster": "c15-01:e1", "cross_chapter": False, "merge_suggestions": ["c7-01:e1"]}]
    lines = render.render_chapter(7, [doc], rows, set()).splitlines()
    assert "待定型的实体：c7-01:e1（没有类型，须由人定）" in lines
    same = lines.index("合并建议（同章，审定时须逐条决定）：")
    same_line = next(i for i, x in enumerate(lines) if x.startswith("- ？c7-01:e1 the Florentine sculptor 与 c7-01:e2 Florence"))
    assert lines[same_line].count("“") == 2
    cross = lines.index("合并建议（跨章，可以不处理）：")
    cross_line = next(i for i, x in enumerate(lines) if x.startswith("- ？c7-01:e1 the Florentine sculptor 与 c15-01:e1"))
    assert same < same_line < cross < cross_line


def test_readable_draft_puts_each_candidate_on_one_line():
    from experiments.expkit.goldbuild.candidates import review_markdown as render
    doc = {"page": "c7-01", "line_start": 1, "line_end": 2, "text": "A met B\nin Rome.",
           "sentences": [{"id": "c7-01:s1", "start": 0, "end": 18}],
           "entities": [{"id": "c7-01:e1", "name": "A", "type": "person",
                         "mentions": [{"id": "c7-01:m1", "start": 0, "end": 1, "text": "A", "type": "person"}]},
                        {"id": "c7-01:e2", "name": "B", "type": "person",
                         "mentions": [{"id": "c7-01:m2", "start": 7, "end": 8, "text": "B", "type": "person"}]}],
           "statements": [{"id": "c7-01:001", "subject": "c7-01:e1", "predicate": "met", "object": "c7-01:e2",
                            "kind": "relation", "qualifiers": {}, "evidence": {"start": 0, "end": 18, "quote": "A met B\nin Rome"},
                            "proposed_by": ["annot_a"]}]}
    lines = render.render_chapter(7, [doc], [], set()).splitlines()
    assert "- c7-01:001 | 单模型提出 | c7-01:e1 A | met（词表外） | c7-01:e2 B |  | “A met B in Rome”" in lines


def test_readable_draft_puts_each_merge_suggestion_on_one_line():
    from experiments.expkit.goldbuild.candidates import review_markdown as render
    doc = {"page": "c7-01", "line_start": 1, "line_end": 2, "text": "A met B\nin Rome.",
           "sentences": [{"id": "c7-01:s1", "start": 0, "end": 16}],
           "entities": [{"id": "c7-01:e1", "name": "B in Rome", "type": "place",
                         "mentions": [{"id": "c7-01:m1", "start": 6, "end": 15, "text": "B\nin Rome", "type": "place"}]},
                        {"id": "c7-01:e2", "name": "A", "type": "person",
                         "mentions": [{"id": "c7-01:m2", "start": 0, "end": 1, "text": "A", "type": "person"}]}],
           "statements": []}
    rows = [{"id": "c7-01:e1", "page": "c7-01", "name": "B in Rome", "type": "place", "cluster": "k1",
             "cross_chapter": False, "merge_suggestions": ["c7-01:e2"]},
            {"id": "c7-01:e2", "page": "c7-01", "name": "A", "type": "person", "cluster": "k2",
             "cross_chapter": False, "merge_suggestions": ["c7-01:e1"]}]
    lines = render.render_chapter(7, [doc], rows, set()).splitlines()
    suggestions = [line for line in lines if line.startswith("- ？")]
    assert suggestions == ["- ？c7-01:e1 B in Rome 与 c7-01:e2 A 可能是同一对象：“A met B in Rome .” / “A met B in Rome.”"]
