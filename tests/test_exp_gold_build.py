"""建库（设计说明 4.6）：候选目录加审定记录，产出金标的两张表。"""

import json
import shutil

import pytest
from candidate_fixture import MENTIONS_2, MENTIONS_B, STATEMENTS_A, STATEMENTS_B, _mentions
from gold_fixture import (
    candidate_pages, keep_all_records, read_candidate, record, replaced, same_chapter_pairs, without, write_candidates,
    write_records)

from experiments.expkit.entity_types import MENTION_TYPE_ALLOWED
from experiments.expkit.gold import load_gold
from experiments.expkit.goldbuild.build_tables import GoldBuildError, build_gold


def _build(tmp_path, **kwargs):
    windows, cands = write_candidates(tmp_path)
    out = kwargs.pop("out", tmp_path / "out")
    summary = build_gold(cands, out, mode="synth-draft", windows_dir=windows, **kwargs)
    return summary, load_gold(out), cands


def test_synth_draft_keeps_both_model_statements_and_their_entities(tmp_path):
    summary, gold, cands = _build(tmp_path)
    expected = {s["id"] for page in ("c7-01", "c7-02", "c15-01")
                for s in read_candidate(cands, page)["statements"] if len(s["proposed_by"]) == 2}
    assert expected == {"c7-01:001", "c7-01:004", "c7-01:005", "c7-02:001"}
    assert {s["id"] for s in gold.statements} == expected
    assert summary["mode"] == "synth-draft" and summary["pages"] == 3 and summary["statements"] == {
        "kept_both": 4, "kept_single": 0, "edited": 0, "added": 0, "pooled": 0, "dropped": 0}
    names = {e["name"] for e in gold.entities}
    assert {"Pietro Tacca", "London", "Tacca", "Rome", "Guercino", "Don Antonio Ruffo"} <= names
    assert "a picture" not in names                                  # 只有一个模型提出的提及，也没有被保留的断言引用到


def test_synth_draft_prefers_mentions_proposed_by_both_models(tmp_path):
    # c7-02 上 annot_a 多列了一处只有它提出的提法（Ferdinando Tacca 里的 Tacca），归在 Pietro Tacca 名下：空跑草稿里只留双模型都提出的提及
    windows, cands = write_candidates(
        tmp_path, overrides={("c7-02", "entities", "annot_a"): _mentions([*MENTIONS_2, ("Tacca", "person", "g1", "Ferdinando Tacca stayed")])})
    build_gold(cands, tmp_path / "out", mode="synth-draft", windows_dir=windows)
    gold = load_gold(tmp_path / "out")
    tacca = gold.entity("c7-01:e5")
    assert tacca["pages"] == ["c7-01", "c7-02", "c15-01"]                    # 跨章的默认簇原样保留
    assert [m["text"] for m in tacca["mentions"]] == ["Pietro Tacca"] * 3    # Ferdinando Tacca 里那一处只有 annot_a 提出，不留


def test_synth_draft_falls_back_to_all_mentions_when_no_shared_mention(tmp_path):
    # 两个模型的断言完全一样，于是 e4 praised e3 被保留，而 a picture 只有 annot_b 列了：实体保留，它的全部候选提及都留
    windows, cands = write_candidates(tmp_path, overrides={("c7-01", "statements", "annot_b"): {"accepted": {"statements": STATEMENTS_A}}})
    build_gold(cands, tmp_path / "out", mode="synth-draft", windows_dir=windows)
    gold = load_gold(tmp_path / "out")
    picture = next(e for e in gold.entities if e["name"] == "a picture")
    assert [m["text"] for m in picture["mentions"]] == ["a picture"]
    assert any(s["id"].startswith("c7-01:") and s["object"] == picture["id"] for s in gold.statements)


def test_synth_draft_keeps_the_subject_of_a_kept_attribute_statement(tmp_path):
    """两个模型都提出的属性断言，主语实体只有一个模型列过提及：实体照样保留，否则这条断言的主语就悬空了。"""
    commissioned = {"subject": "e3", "predicate": "was", "object": "commissioned", "kind": "attribute",
                    "qualifiers": {}, "evidence": "Ruffo commissioned a picture"}
    windows, cands = write_candidates(tmp_path, overrides={
        ("c7-01", "statements", "annot_a"): {"statements": [*STATEMENTS_A, commissioned]},
        ("c7-01", "statements", "annot_b"): {"statements": [*STATEMENTS_B, commissioned]}})
    build_gold(cands, tmp_path / "out", mode="synth-draft", windows_dir=windows)
    gold = load_gold(tmp_path / "out")
    kept = next(s for s in gold.statements if s["object"] == "commissioned")
    picture = gold.entity(kept["subject"])
    assert [m["text"] for m in picture["mentions"]] == ["a picture"]      # 没有两个模型都提出的提法，全部候选提及都留


def test_synth_draft_takes_first_mention_type_for_untyped_entities(tmp_path):
    extra = _mentions([*MENTIONS_B, ("Richelieu", "term", "g12", "worked for Richelieu.")])
    windows, cands = write_candidates(tmp_path, overrides={("c7-01", "entities", "annot_b"): extra})
    untyped = [e for e in read_candidate(cands, "c7-01")["entities"] if e["type"] is None]
    assert len(untyped) == 1
    build_gold(cands, tmp_path / "out", mode="synth-draft", windows_dir=windows)
    gold = load_gold(tmp_path / "out")
    typed = gold.entity(untyped[0]["id"])
    assert typed["type"] == untyped[0]["mentions"][0]["type"] and typed["type"] in MENTION_TYPE_ALLOWED


def test_synth_draft_keeps_the_page_a_kept_statement_relies_on(tmp_path):
    """跨页的簇在第 7 章有双模型都提出的提及、在第 15 章只有 annot_b 提的提及；两个模型都提出的一条断言在第 15 章引用它。
    空跑草稿按实体判断回退：这个实体自己没有双模型提及，它的全部候选提及都留，第 15 章的页块才不会从簇上掉下来。"""
    died = {"subject": "e1", "predicate": "died in", "object": "Cento", "kind": "attribute", "qualifiers": {},
            "evidence": "Pietro Tacca died here"}
    windows, cands = write_candidates(tmp_path, overrides={
        ("c15-01", "entities", "annot_a"): {"mentions": []},
        ("c15-01", "statements", "annot_a"): {"statements": [died]},
        ("c15-01", "statements", "annot_b"): {"statements": [died]}})
    build_gold(cands, tmp_path / "out", mode="synth-draft", windows_dir=windows)
    gold = load_gold(tmp_path / "out")
    tacca = gold.entity("c7-01:e5")
    assert tacca["pages"] == ["c7-01", "c7-02", "c15-01"] and gold.chapters == (7, 15)
    assert "c7-01:e5" in {e["id"] for e in gold.entities_in(15)}
    assert [(s["id"], s["subject"]) for s in gold.statements if s["id"].startswith("c15-01")] == [("c15-01:001", "c7-01:e5")]


def test_synth_draft_refuses_to_write_into_gold(tmp_path):
    windows, cands = write_candidates(tmp_path)
    with pytest.raises(GoldBuildError, match="gold"):
        build_gold(cands, tmp_path / "data" / "gold" / "adjudicated", mode="synth-draft", windows_dir=windows)
    assert not (tmp_path / "data").exists()


def test_build_refuses_incomplete_candidates(tmp_path):
    windows, cands = write_candidates(tmp_path / "a")
    (cands / "ch7" / "02.json").unlink()
    with pytest.raises(GoldBuildError, match="c7-02"):
        build_gold(cands, tmp_path / "a" / "out", mode="synth-draft", windows_dir=windows)
    windows, cands = write_candidates(tmp_path / "b")
    manifest = json.loads((cands / "manifest.json").read_text(encoding="utf-8"))
    manifest["failed"] = [{"page": "c15-01", "step": "entities", "role": "annot_a", "reasons": ["x"]}]
    (cands / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(GoldBuildError, match="c15-01"):
        build_gold(cands, tmp_path / "b" / "out", mode="synth-draft", windows_dir=windows)


def test_build_refuses_a_whole_missing_chapter(tmp_path):
    """只跑了第 7 章的候选：没指定页块时，窗口表里第 15 章的页块一个都没有，也要点名拒绝，
    不能静默建出一份缺一章的金标；明确只建第 7 章的几页时可以。"""
    windows, cands = write_candidates(tmp_path)
    shutil.rmtree(cands / "ch15")
    for mode in ("synth-draft", "adjudicated"):
        with pytest.raises(GoldBuildError, match="c15-01"):
            build_gold(cands, tmp_path / "out", mode=mode, windows_dir=windows,
                       record_dir=tmp_path / "records" if mode == "adjudicated" else None)
    assert not (tmp_path / "out").exists()
    summary = build_gold(cands, tmp_path / "out", mode="synth-draft", windows_dir=windows, pages=["c7-01", "c7-02"])
    assert load_gold(tmp_path / "out").pages() == ("c7-01", "c7-02") and summary["pages"] == 2


def test_build_names_a_candidates_dir_missing_its_entity_list_or_manifest(tmp_path):
    """候选目录缺实体清单或汇总文件时不按「没有」处理：清单缺了，跨页的簇与合并建议会无声地丢掉。"""
    for name in ("entities.jsonl", "manifest.json"):
        windows, cands = write_candidates(tmp_path / name)
        (cands / name).unlink()
        for mode in ("synth-draft", "adjudicated"):
            with pytest.raises(GoldBuildError, match=name):
                build_gold(cands, tmp_path / "out", mode=mode, windows_dir=windows, record_dir=tmp_path / "records")
            assert not (tmp_path / "out").exists()


def test_statement_ids_and_origins_follow_candidates(tmp_path):
    _, gold, cands = _build(tmp_path)
    candidates = {s["id"]: (page, s) for page in ("c7-01", "c7-02", "c15-01")
                  for s in read_candidate(cands, page)["statements"]}
    for statement in gold.statements:
        page, cand = candidates[statement["id"]]
        assert statement["origin"] == [cand["id"]] and statement["segment_id"] == read_candidate(cands, page)["segment_id"]
        assert statement["evidence"] == cand["evidence"] and statement["kind"] == cand["kind"]
        assert statement["qualifiers"] == cand["qualifiers"] and statement["predicate"] == cand["predicate"]


def test_build_only_the_given_pages(tmp_path):
    summary, gold, _ = _build(tmp_path, pages=["c7-02"])
    assert gold.pages() == ("c7-02",) and summary["pages"] == 1
    assert all(s["id"].startswith("c7-02:") for s in gold.statements)


def test_unknown_mode_and_missing_candidates_are_refused(tmp_path):
    with pytest.raises(ValueError, match="mode"):
        build_gold(tmp_path / "none", tmp_path / "out", mode="adjudicate")
    with pytest.raises(GoldBuildError, match="候选目录"):
        build_gold(tmp_path / "none", tmp_path / "out", mode="synth-draft")


def test_summary_and_meta_are_written(tmp_path):
    summary, gold, cands = _build(tmp_path)
    out = tmp_path / "out"
    assert json.loads((out / "summary.json").read_text(encoding="utf-8")) == summary
    assert summary["entities"] == len(gold.entities)
    meta = json.loads((out / "build-meta.json").read_text(encoding="utf-8"))
    assert meta["mode"] == "synth-draft" and meta["candidates"] == str(cands)


# ---------- 审定模式 ----------

def _setup(tmp_path, **kwargs):
    windows, cands = write_candidates(tmp_path, **kwargs)
    return windows, cands, tmp_path / "records"


def _adjudicated(windows, cands, records_dir, records, *, pages=None, main=True):
    write_records(records_dir, main=records if main else (), pages=pages or {})
    out = records_dir.parent / "out"
    summary = build_gold(cands, out, mode="adjudicated", windows_dir=windows, record_dir=records_dir)
    return summary, load_gold(out)


def _statement(gold, statement_id):
    return next(s for s in gold.statements if s["id"] == statement_id)


def test_added_statement_evidence_that_occurs_twice_needs_a_context(tmp_path):
    """补录断言的证据引文在页内有两处：不给上下文就报错点名，不取第一处；给了上下文就落在上下文所指的那一处。"""
    windows, cands, records_dir = _setup(tmp_path)
    text = read_candidate(cands, "c7-01")["text"]
    assert text.count("London") == 2
    statement = {"subject": "c7-01:e5", "predicate": "travelled_to", "object": "c7-01:e6", "kind": "relation",
                 "qualifiers": {}, "evidence": "London"}
    records = keep_all_records(cands) + [record("add", "c7-01:n1", statement=statement)]
    with pytest.raises(GoldBuildError, match="证据引文.*London.*2 处") as caught:
        _adjudicated(windows, cands, records_dir, records)
    assert "c7-01:n1" in str(caught.value)
    statement["context"] = "described in London"                              # 只含第二处
    _, gold = _adjudicated(windows, cands, records_dir, records)
    start = text.index("described in London") + len("described in ")
    assert _statement(gold, "c7-01:n1")["evidence"] == {"start": start, "end": start + len("London"), "quote": "London"}


def test_a_complete_record_builds_every_candidate(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    summary, gold = _adjudicated(windows, cands, records_dir, keep_all_records(cands))
    assert {s["id"] for s in gold.statements} == {"c7-01:001", "c7-01:002", "c7-01:003", "c7-01:004", "c7-01:005",
                                                   "c7-01:006", "c7-01:007", "c7-02:001"}
    assert summary["mode"] == "adjudicated" and summary["statements"]["kept_both"] == 4 and summary["statements"]["kept_single"] == 4
    assert gold.has_entity("c7-01:e4") and gold.has_entity("c7-01:e11")        # 回答了「不是同一对象」的两个实体各自留着
    assert same_chapter_pairs(cands) == [("c7-01:e4", "c7-01:e11"), ("c7-01:e5", "c7-01:e8"), ("c7-01:e5", "c7-02:e4"),
                                         ("c7-01:e8", "c7-02:e1"), ("c7-01:e8", "c7-02:e4")]


def test_adjudicated_requires_a_decision_for_every_candidate(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    records = without(keep_all_records(cands), "c7-01:002", "c7-02:001")
    with pytest.raises(GoldBuildError, match="还没有决定.*c7-01 1 条.*c7-02 1 条"):
        _adjudicated(windows, cands, records_dir, records)
    with pytest.raises(GoldBuildError, match="还没有决定.*c7-01 7 条"):
        _adjudicated(windows, cands, records_dir, [])                               # 没有记录：一条都没定过


def test_edit_replaces_whole_qualifiers_and_regrounds_evidence(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    base = keep_all_records(cands)
    records = replaced(base, record("edit", "c7-01:004", set={"qualifiers": {"time": "1601"}, "evidence": "come to London"}))
    summary, gold = _adjudicated(windows, cands, records_dir, records)
    edited = _statement(gold, "c7-01:004")
    text = read_candidate(cands, "c7-01")["text"]
    start = text.index("come to London")
    assert edited["qualifiers"] == {"time": "1601"}                                # 限定整体替换，原来的 modality 没了
    assert edited["evidence"] == {"start": start, "end": start + len("come to London"), "quote": "come to London"}
    assert summary["statements"]["edited"] == 1 and summary["statements"]["kept_both"] == 3
    records = replaced(base, record("edit", "c7-01:004", set={"predicate": "wished to visit"}))
    _, gold = _adjudicated(windows, cands, records_dir, records)
    candidate = next(s for s in read_candidate(cands, "c7-01")["statements"] if s["id"] == "c7-01:004")
    assert _statement(gold, "c7-01:004")["predicate"] == "wished to visit"
    assert _statement(gold, "c7-01:004")["evidence"] == candidate["evidence"]     # 没给 evidence 就沿用候选的证据


def test_drop_removes_a_statement_and_counts_it(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    summary, gold = _adjudicated(windows, cands, records_dir, replaced(keep_all_records(cands), record("drop", "c7-01:001")))
    assert "c7-01:001" not in {s["id"] for s in gold.statements} and summary["statements"]["dropped"] == 1


def test_added_statement_entity_and_mention_are_grounded_and_validated(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    text = read_candidate(cands, "c7-01")["text"]
    additions = [
        record("add", "c7-01:n1", statement={"subject": "c7-01:e5", "predicate": "travelled_from", "object": "c7-01:e7",
                                             "kind": "relation", "qualifiers": {"time": "1620"}, "evidence": "come to London"}),
        record("add", "c7-01:nm1", mention={"entity": "c7-01:e9", "text": "Richelieu", "context": "chateau at Richelieu"}),
        record("add", "c7-01:ne1", entity={"name": "Florentine", "type": "term", "mentions": [{"text": "Florentine"}]}),
    ]
    summary, gold = _adjudicated(windows, cands, records_dir, keep_all_records(cands) + additions)
    added = _statement(gold, "c7-01:n1")
    assert (added["subject"], added["object"], added["origin"], added["qualifiers"]) == (
        "c7-01:e5", "c7-01:e7", ["added"], {"time": "1620"})
    assert added["segment_id"] == read_candidate(cands, "c7-01")["segment_id"] and added["evidence"]["quote"] == "come to London"
    richelieu = gold.entity("c7-01:e9")["mentions"]
    assert [m["text"] for m in richelieu] == ["Richelieu", "Richelieu"]
    second = text.index("chateau at") + len("chateau at ")
    assert (richelieu[1]["start"], richelieu[1]["end"]) == (second, second + len("Richelieu"))
    florentine = gold.entity("c7-01:ne1")
    assert florentine["type"] == "term" and [m["text"] for m in florentine["mentions"]] == ["Florentine"]
    assert summary["statements"]["added"] == 1
    # 引文在页内有两处：不带上下文、或上下文对上两处，都不行；定位不到也不行
    bad = [
        record("add", "c7-01:nm2", mention={"entity": "c7-01:e9", "text": "Richelieu"}),
        record("add", "c7-01:nm2", mention={"entity": "c7-01:e9", "text": "Richelieu", "context": "Richelieu"}),
        record("add", "c7-01:n2", statement={"subject": "c7-01:e5", "predicate": "travelled_to", "object": "c7-01:e7",
                                             "kind": "relation", "qualifiers": {}, "evidence": "went to Vienna"}),
        record("add", "c7-01:ne2", entity={"name": "Vienna", "type": "place", "mentions": [{"text": "Vienna"}]}),
    ]
    for item in bad:
        with pytest.raises(GoldBuildError, match="adjudication-record.jsonl"):
            _adjudicated(windows, cands, records_dir, keep_all_records(cands) + [item])


def test_merge_unions_clusters_and_repoints_statements(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    summary, gold = _adjudicated(windows, cands, records_dir, keep_all_records(cands) + [record("merge", "c7-01:e8", into="c7-01:e5")])
    tacca = gold.entity("c7-01:e5")
    assert not gold.has_entity("c7-01:e8") and [m["text"] for m in tacca["mentions"]] == [
        "Pietro Tacca", "Tacca", "Pietro Tacca", "Pietro Tacca"]
    assert tacca["pages"] == ["c7-01", "c7-02", "c15-01"]
    assert _statement(gold, "c7-01:005")["subject"] == "c7-01:e5" and _statement(gold, "c7-01:007")["object"] == "c7-01:e5"
    assert summary["merges"] == 1
    # 并入一个已经并入别人的实体：落进同一个簇
    summary, gold = _adjudicated(windows, cands, records_dir, keep_all_records(cands) + [
        record("merge", "c7-01:e8", into="c7-01:e5"), record("merge", "c7-01:e11", into="c7-01:e8")])
    assert not gold.has_entity("c7-01:e11") and len(gold.entity("c7-01:e5")["mentions"]) == 5 and summary["merges"] == 2


def test_merging_the_two_ends_of_a_kept_statement_is_refused_until_it_is_dropped(tmp_path):
    """补录一条连接两个实体的断言，再把这两个实体并入：断言的主语和宾语成了同一个实体，建库点名、要人删除或改写，
    补上删除才建得了。直接补录或改写出主宾相同的断言，同样被拒并点名。"""
    windows, cands, records_dir = _setup(tmp_path)
    statement = {"subject": "c7-01:e8", "predicate": "same_as", "object": "c7-01:e5", "kind": "relation",
                 "qualifiers": {}, "evidence": "Tacca was a Florentine sculptor"}
    added, merge = record("add", "c7-01:n1", statement=statement), record("merge", "c7-01:e8", into="c7-01:e5")
    with pytest.raises(GoldBuildError, match="同一个实体.*c7-01:n1"):
        _adjudicated(windows, cands, records_dir, keep_all_records(cands) + [added, merge])
    assert not (records_dir.parent / "out").exists()
    _, gold = _adjudicated(windows, cands, records_dir, keep_all_records(cands) + [added, merge, record("drop", "c7-01:n1")])
    assert "c7-01:n1" not in {s["id"] for s in gold.statements} and not gold.has_entity("c7-01:e8")
    for bad in (record("add", "c7-01:n1", statement={**statement, "object": "c7-01:e8"}),
                record("edit", "c7-01:001", set={"object": "c7-01:e1"})):
        with pytest.raises(GoldBuildError, match="adjudication-record.jsonl.*主语和宾语是同一个实体"):
            _adjudicated(windows, cands, records_dir, keep_all_records(cands) + [bad])


def test_keep_apart_records_the_decision_without_merging(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    _, gold = _adjudicated(windows, cands, records_dir, keep_all_records(cands))
    assert [gold.entity(x)["pages"] for x in ("c7-01:e4", "c7-01:e11")] == [["c7-01"], ["c7-01"]]


def test_detach_makes_an_entity_its_own_cluster_and_refuses_on_representative(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    _, gold = _adjudicated(windows, cands, records_dir, keep_all_records(cands) + [record("detach", "c15-01:e1")])
    assert gold.entity("c15-01:e1")["pages"] == ["c15-01"] and gold.entity("c7-01:e5")["pages"] == ["c7-01", "c7-02"]
    with pytest.raises(GoldBuildError, match="c7-01:e5.*代表"):
        _adjudicated(windows, cands, records_dir, keep_all_records(cands) + [record("detach", "c7-01:e5")])


def test_set_type_and_rename_apply_to_the_entity(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    _, gold = _adjudicated(windows, cands, records_dir, keep_all_records(cands) + [
        record("rename", "c7-01:e4", name="King Charles I"),
        record("set_type", "c7-01:e4", type="other"),
        record("rename", "c7-01:e4", name="Charles I")])
    assert gold.entity("c7-01:e4")["name"] == "Charles I"
    assert gold.entity("c7-01:e4")["type"] == "other"


def test_new_entity_decision_supersedes_an_earlier_export(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    older = record("rename", "c7-01:e4", name="earlier")
    later = {**record("set_type", "c7-01:e4", type="other"), "at": "2026-12-12T08:00:00"}
    _, gold = _adjudicated(windows, cands, records_dir, keep_all_records(cands) + [older, later])
    assert gold.entity("c7-01:e4")["name"] == "the King"
    assert gold.entity("c7-01:e4")["type"] == "other"


def test_move_mention_requires_redeciding_statements_whose_evidence_covers_it(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    base = keep_all_records(cands)
    move = record("move", "c7-01:m1", to="c7-01:e2")
    with pytest.raises(GoldBuildError, match="重新决定.*c7-01:001"):
        _adjudicated(windows, cands, records_dir, base + [move])
    _, gold = _adjudicated(windows, cands, records_dir, base + [move, record("keep", "c7-01:001")])
    assert [m["text"] for m in gold.entity("c7-01:e1")["mentions"] if m["id"].startswith("c7-01:")] == ["Ruffo"]
    assert [m["text"] for m in gold.entity("c7-01:e2")["mentions"]] == ["Don Antonio Ruffo", "Guercino"]   # 按出现位置排
    with pytest.raises(GoldBuildError, match="重新决定.*c7-01:001"):
        _adjudicated(windows, cands, records_dir, base + [record("drop", "c7-01:m1")])


def test_same_chapter_merge_suggestions_need_a_decision(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    records = [r for r in keep_all_records(cands) if not (r["action"] == "keep_apart" and r["from"] == "c7-01:e4")]
    with pytest.raises(GoldBuildError, match="合并建议.*c7-01 1 对"):
        _adjudicated(windows, cands, records_dir, records)
    records += [record("merge", "c7-01:e11", into="c7-01:e4")]                  # 并入了也算回答了
    _, gold = _adjudicated(windows, cands, records_dir, records)
    assert not gold.has_entity("c7-01:e11")


def test_untyped_entities_must_be_typed_dropped_or_merged(tmp_path):
    extra = _mentions([*MENTIONS_B, ("Richelieu", "term", "g12", "worked for Richelieu.")])
    windows, cands, records_dir = _setup(tmp_path, overrides={("c7-01", "entities", "annot_b"): extra})
    base = keep_all_records(cands)
    assert [r["object"] for r in base if r["action"] == "set_type"] == ["c7-01:e9"]
    untyped = [r for r in base if r["action"] != "set_type"]
    with pytest.raises(GoldBuildError, match="类型.*c7-01 1 个.*c7-01:e9"):
        _adjudicated(windows, cands, records_dir, untyped)
    _, gold = _adjudicated(windows, cands, records_dir, base)
    assert gold.entity("c7-01:e9")["type"] in MENTION_TYPE_ALLOWED
    # 并入有类型的实体也算定型。并入之后不能留下主宾相同的断言，所以并入的是同名的另一个实体，它俩之间没有断言
    _, gold = _adjudicated(windows, cands, records_dir, untyped + [record("merge", "c7-01:e9", into="c7-01:e10")])
    assert not gold.has_entity("c7-01:e9") and gold.entity("c7-01:e10")["type"] == "place"


def test_dropped_entity_forbids_statements_still_pointing_at_it(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    with pytest.raises(GoldBuildError, match="c7-01:002、c7-01:003.*c7-01:e3"):
        _adjudicated(windows, cands, records_dir, replaced(keep_all_records(cands), record("drop", "c7-01:e3")))
    _, gold = _adjudicated(windows, cands, records_dir, replaced(
        keep_all_records(cands), record("drop", "c7-01:e3"), record("drop", "c7-01:002"), record("drop", "c7-01:003")))
    assert not gold.has_entity("c7-01:e3")


def test_a_mention_moved_out_of_a_dropped_entity_follows_its_new_owner(tmp_path):
    """先删除一个实体，后把它的某处提及迁到别的实体：一处提及算不算数，只看它自己的最终决定（迁走，不是删除）
    和它最终所在的实体有没有被删，所以这处提及跟着新的归属留下来；实体名下没有迁走的提及照旧作废。"""
    windows, cands, records_dir = _setup(tmp_path)
    records = replaced(keep_all_records(cands), record("drop", "c7-01:e1"), record("move", "c7-01:m3", to="c7-01:e2"),
                       record("drop", "c7-01:001"))              # e1 被删后，以它为主语的断言另作删除
    _, gold = _adjudicated(windows, cands, records_dir, records)
    assert not gold.has_entity("c7-01:e1")
    assert [m["id"] for m in gold.entity("c7-01:e2")["mentions"]] == ["c7-01:m2", "c7-01:m3"]
    assert "c7-01:001" not in {s["id"] for s in gold.statements}
    partner = next(e for e in gold.entities if any(m["id"] == "c7-02:m3" for m in e["mentions"]))
    assert [m["id"] for m in partner["mentions"]] == ["c7-02:m3"]     # 簇里别的页块上的成员照旧，只是不再带 c7-01 上的提及


def test_a_mention_moved_into_an_entity_that_is_dropped_later_is_dropped_with_it(tmp_path):
    """镜像的情形：先把一处提及迁进某个实体，这个实体后来被删——提及跟着它最终所在的实体一起作废；
    这个实体所在的簇还有别的成员时，簇留着，只带那几个成员自己的提及。"""
    windows, cands, records_dir = _setup(tmp_path)
    records = replaced(keep_all_records(cands), record("merge", "c7-01:e11", into="c7-01:e4"),
                       record("move", "c7-01:m3", to="c7-01:e4"), record("drop", "c7-01:e4"),
                       record("drop", "c7-01:002"), record("drop", "c7-01:003"))
    _, gold = _adjudicated(windows, cands, records_dir, records)
    assert [m["id"] for m in gold.entity("c7-01:e11")["mentions"]] == ["c7-01:m13"]
    assert "c7-01:m3" not in {m["id"] for e in gold.entities for m in e["mentions"]}
    assert [m["id"] for m in gold.entity("c7-01:e1")["mentions"]] == ["c7-01:m1", "c7-02:m3"]


def test_later_record_wins_for_the_same_object(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    _, gold = _adjudicated(windows, cands, records_dir, keep_all_records(cands) + [record("drop", "c7-01:001")])
    assert "c7-01:001" not in {s["id"] for s in gold.statements}
    _, gold = _adjudicated(windows, cands, records_dir, [record("drop", "c7-01:001")] + keep_all_records(cands))
    assert "c7-01:001" in {s["id"] for s in gold.statements}


def test_records_from_inception_pages_come_before_manual_records(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    _, gold = _adjudicated(windows, cands, records_dir, keep_all_records(cands),
                           pages={"c7-01": [record("drop", "c7-01:001"), record("drop", "c7-01:004")]})
    assert {"c7-01:001", "c7-01:004"} <= {s["id"] for s in gold.statements}    # 主记录文件里后写的 keep 以它为准


def test_records_naming_unknown_objects_are_refused(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    base = keep_all_records(cands)
    bad = [
        record("merge", "c7-01:e99", into="c7-01:e5"),
        record("merge", "c7-01:e8", into="nowhere"),
        record("keep", "c7-01:099"),
        record("add", "c7-01:001", statement={"subject": "c7-01:e5", "predicate": "travelled_to", "object": "c7-01:e7",
                                              "kind": "relation", "qualifiers": {}, "evidence": "come to London"}),
        record("add", "c7-01:n1", statement={"subject": "c7-01:e99", "predicate": "travelled_to", "object": "c7-01:e7",
                                             "kind": "relation", "qualifiers": {}, "evidence": "come to London"}),
        record("move", "c7-01:m99", to="c7-01:e5"),
        record("add", "c7-01:n1", statement={"subject": "c7-01:e5", "predicate": "was a", "object": "e7",
                                             "kind": "attribute", "qualifiers": {}, "evidence": "stayed in Florence"}),
    ]
    for item in bad:
        with pytest.raises(GoldBuildError, match="adjudication-record.jsonl"):
            _adjudicated(windows, cands, records_dir, base + [item])


# ---------- 输出、去重与汇总 ----------

def test_identical_statements_after_merge_collapse_with_all_origins(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    twin = record("add", "c7-01:n1", statement={"subject": "c7-01:e8", "predicate": "was a", "object": "Florentine sculptor",
                                                "kind": "attribute", "qualifiers": {}, "evidence": "Tacca was a Florentine sculptor"})
    summary, gold = _adjudicated(windows, cands, records_dir, keep_all_records(cands) + [
        twin, record("merge", "c7-01:e8", into="c7-01:e5")])
    kept = [s for s in gold.statements if s["predicate"] == "was a"]
    assert [(s["id"], s["subject"], s["origin"]) for s in kept] == [("c7-01:005", "c7-01:e5", ["c7-01:005", "added"])]
    # 两条候选经改写变得一样：同样并成一条，编号取较前的候选，来源记两个
    summary, gold = _adjudicated(windows, cands, records_dir, replaced(
        keep_all_records(cands), record("edit", "c7-01:003", set={"qualifiers": {}})))
    praised = [s for s in gold.statements if s["predicate"] == "praised"]
    assert [(s["id"], s["origin"]) for s in praised] == [("c7-01:002", ["c7-01:002", "c7-01:003"])]
    assert summary["statements"]["edited"] == 1
    # 只是主宾一样、证据不在同一句里的，不并
    summary, gold = _adjudicated(windows, cands, records_dir, replaced(
        keep_all_records(cands), record("edit", "c7-01:006", set={"evidence": "Pietro Tacca wished to come to London"})))
    assert len([s for s in gold.statements if s["id"].startswith("c7-01:00")]) == 7


def test_gold_tables_match_design_4_6(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    summary, gold = _adjudicated(windows, cands, records_dir, keep_all_records(cands))
    assert all(list(e) == ["id", "name", "type", "pages", "mentions"] for e in gold.entities)
    assert all(list(m) == ["id", "segment_id", "start", "end", "text", "type"] for e in gold.entities for m in e["mentions"])
    assert all(list(s) == ["id", "segment_id", "subject", "predicate", "object", "kind", "qualifiers", "evidence", "origin"]
               for s in gold.statements)
    assert all(list(s["evidence"]) == ["start", "end", "quote"] for s in gold.statements)
    texts = {page: read_candidate(cands, page) for page in candidate_pages(cands)}
    for entity in gold.entities:                       # 证据切片与提及文字都等于候选正文在相应位置上的切片
        for mention in entity["mentions"]:
            page = mention["id"].split(":")[0]
            assert texts[page]["text"][mention["start"]:mention["end"]] == mention["text"]
            assert mention["segment_id"] == texts[page]["segment_id"]
    for statement in gold.statements:
        page = statement["id"].split(":")[0]
        evidence = statement["evidence"]
        assert texts[page]["text"][evidence["start"]:evidence["end"]] == evidence["quote"]
        assert statement["segment_id"] == texts[page]["segment_id"]
    tacca = gold.entity("c7-01:e5")
    assert tacca["pages"] == ["c7-01", "c7-02", "c15-01"]                     # 跨章的簇
    assert gold.pages() == ("c7-01", "c7-02", "c15-01") and summary["pages"] == 3


def test_summary_counts_origins(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    summary, gold = _adjudicated(windows, cands, records_dir, replaced(
        keep_all_records(cands),
        record("drop", "c7-01:002"), record("edit", "c7-01:004", set={"predicate": "wished to reach"}),
        record("merge", "c7-01:e8", into="c7-01:e5")))
    assert summary["statements"] == {
        "kept_both": 3, "kept_single": 3, "edited": 1, "added": 0, "pooled": 0, "dropped": 1}
    assert summary["merges"] == 1 and summary["entities"] == len(gold.entities) and summary["mode"] == "adjudicated"
    out = records_dir.parent / "out"
    assert json.loads((out / "summary.json").read_text(encoding="utf-8")) == summary
    meta = json.loads((out / "build-meta.json").read_text(encoding="utf-8"))
    assert meta["mode"] == "adjudicated" and meta["records"] == str(records_dir) and meta["built_at"]


def test_build_is_deterministic(tmp_path):
    windows, cands, records_dir = _setup(tmp_path)
    records = keep_all_records(cands)
    first = records_dir.parent / "first"
    second = records_dir.parent / "second"
    write_records(records_dir, main=records)
    build_gold(cands, first, mode="adjudicated", windows_dir=windows, record_dir=records_dir)
    build_gold(cands, second, mode="adjudicated", windows_dir=windows, record_dir=records_dir)
    for name in ("entities.jsonl", "statements.jsonl", "summary.json"):
        assert (first / name).read_bytes() == (second / name).read_bytes()
