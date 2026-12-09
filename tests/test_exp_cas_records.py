"""INCEpTION 导出的 CAS 转成审定记录（设计说明 4.8「在 INCEpTION 里审定」）。

测试用 dkpro-cassis 直接改导出的 CAS 来模拟人在 INCEpTION 里的操作，不依赖 INCEpTION。
"""

import json

import pytest
from cassis import load_cas_from_json
from gold_fixture import read_candidate, record, write_candidates

from experiments.expkit.gold import load_gold
from experiments.expkit.goldbuild.adjudication import from_cas as cas_records
from experiments.expkit.goldbuild.adjudication import to_cas as cas
from experiments.expkit.goldbuild.build_tables import GoldBuildError, build_gold
from experiments.expkit.goldbuild.adjudication.records import load_records, write_page_records

BY, AT = "zhang", "2026-12-08T10:00:00"
STATEMENT, MENTION, SUGGESTION = "custom.Statement", "custom.EntityMention", "custom.MergeSuggestion"


def _export(tmp_path, page="c7-01", overrides=None):
    windows, cands = write_candidates(tmp_path, overrides=overrides)
    candidate = read_candidate(cands, page)
    chapter, _, index = page[1:].partition("-")
    path = tmp_path / f"{page}.cas.json"
    cas.export_page(cands / f"ch{chapter}" / f"{index}.json", path, suggestions=cas.merge_suggestions(cands, page))
    return windows, cands, candidate, path


def _load(path):
    with open(path, "rb") as fh:
        return load_cas_from_json(fh)


def _convert(tmp_path, edited, candidate):
    """把改过的 CAS 存成文件再转成记录（走的是同一条路：文件进、记录出）。"""
    path = tmp_path / "edited.cas.json"
    edited.to_json(path=path)
    return cas_records.records_from_cas(candidate, path, by=BY, at=AT)


def _statement(cas_obj, statement_id):
    return next(a for a in cas_obj.select(STATEMENT) if a.id == statement_id)


def _mention(cas_obj, mention_id):
    return next(a for a in cas_obj.select(MENTION) if a.id == mention_id)


def _suggestion(cas_obj, first, second):
    return next(a for a in cas_obj.select(SUGGESTION) if (a.first, a.second) == (first, second))


def _summary(records):
    return [(r["action"], r["object"]) for r in records]


def _mention_id(candidate, entity_id, text):
    entity = next(e for e in candidate["entities"] if e["id"] == entity_id)
    return next(m["id"] for m in entity["mentions"] if m["text"] == text)


def _sentence_with(candidate, fragment):
    return next(s for s in candidate["sentences"] if fragment in candidate["text"][s["start"]:s["end"]])


def _text_of(candidate, sentence):
    return candidate["text"][sentence["start"]:sentence["end"]]


def test_untouched_unflagged_candidate_produces_no_record(tmp_path):
    _, _, candidate, path = _export(tmp_path)
    assert cas_records.records_from_cas(candidate, path, by=BY, at=AT) == []


def test_keep_flag_becomes_keep(tmp_path):
    _, _, candidate, path = _export(tmp_path)
    edited = _load(path)
    _statement(edited, "c7-01:004").keep = True
    assert _convert(tmp_path, edited, candidate) == [{"object": "c7-01:004", "action": "keep", "by": BY, "at": AT}]


def test_changed_feature_becomes_edit_with_only_changed_fields(tmp_path):
    _, _, candidate, path = _export(tmp_path)
    edited = _load(path)
    statement = _statement(edited, "c7-01:001")
    statement.predicate, statement.time, statement.modality = "wrote to", "", "uncertain"
    records = _convert(tmp_path, edited, candidate)
    assert records == [{"object": "c7-01:001", "action": "edit", "by": BY, "at": AT,
                        "set": {"predicate": "wrote to", "qualifiers": {"modality": "uncertain"}}}]
    # 证据引文改了，而引文在页内有两处：带上标注所盖的那一句作上下文
    edited = _load(path)
    _statement(edited, "c7-01:004").evidence = "London"
    records = _convert(tmp_path, edited, candidate)
    assert records[0]["set"] == {"evidence": "London", "context": _text_of(candidate, _sentence_with(candidate, "wished to come"))}


def test_deleted_statement_becomes_drop(tmp_path):
    _, _, candidate, path = _export(tmp_path)
    edited = _load(path)
    edited.remove(_statement(edited, "c7-01:006"))
    assert _summary(_convert(tmp_path, edited, candidate)) == [("drop", "c7-01:006")]


def _new_statement(edited, sentence, **features):
    edited.add(edited.typesystem.get_type(STATEMENT)(
        begin=sentence["start"], end=sentence["end"], id="", time="", role="", scope="", polarity="", modality="",
        attribution="", proposed_by="", keep=False, **features))


def test_new_statement_becomes_add_with_grounding_context(tmp_path):
    _, _, candidate, path = _export(tmp_path)
    edited = _load(path)
    sentence = _sentence_with(candidate, "stayed in Florence")
    _new_statement(edited, sentence, kind="relation", subject="c7-01:e5", predicate="stayed in", object="c7-01:e7",
                   evidence="stayed in Florence")
    records = _convert(tmp_path, edited, candidate)
    assert _summary(records) == [("add", "c7-01:n1")]
    assert records[0]["statement"] == {"subject": "c7-01:e5", "predicate": "stayed in", "object": "c7-01:e7",
                                       "kind": "relation", "qualifiers": {}, "evidence": "stayed in Florence"}
    edited = _load(path)                                     # 引文在页内有两处：用标注所在的那一句指明
    _new_statement(edited, sentence, kind="attribute", subject="c7-01:e5", predicate="was a", object="Florentine",
                   evidence="London")
    records = _convert(tmp_path, edited, candidate)
    assert records[0]["object"] == "c7-01:n1" and records[0]["statement"]["context"] == _text_of(candidate, sentence)
    edited = _load(path)                                     # 必填的栏空着：点名报错
    _new_statement(edited, sentence, kind="relation", subject="c7-01:e5", predicate="stayed in", object="", evidence="Florence")
    with pytest.raises(cas_records.CasRecordError, match="c7-01:n1.*宾语"):
        _convert(tmp_path, edited, candidate)


def test_a_new_statement_whose_quote_cannot_be_pinned_is_reported(tmp_path):
    """新建断言的证据引文在它所盖的那一句里也不止一处、上下文也筛不出唯一的一处：转换时就报错点名，
    不带着一处不明的证据去建库。"""
    text = "From Rome to Rome he travelled."
    doc = {"page": "c7-01", "text": text, "segment_id": "chp-7:s1",
           "sentences": [{"id": "c7-01:s1", "start": 0, "end": len(text)}],
           "entities": [{"id": "c7-01:e1", "name": "Rome", "type": "place",
                         "mentions": [{"id": "c7-01:m1", "start": 5, "end": 9, "text": "Rome", "type": "place",
                                       "proposed_by": ["annot_a", "annot_b"]}]}],
           "statements": []}
    (tmp_path / "cand.json").write_text(json.dumps(doc), encoding="utf-8")
    edited = _load(cas.export_page(tmp_path / "cand.json", tmp_path / "c7-01.cas.json"))
    _new_statement(edited, doc["sentences"][0], kind="attribute", subject="c7-01:e1", predicate="was called",
                   object="Roma", evidence="Rome")
    with pytest.raises(cas_records.CasRecordError, match="c7-01:n1.*Rome.*2 处"):
        _convert(tmp_path, edited, doc)


def test_mention_move_drop_add_and_entity_type_changes_become_records(tmp_path):
    _, _, candidate, path = _export(tmp_path)
    edited = _load(path)
    ruffo, king = _mention_id(candidate, "c7-01:e1", "Ruffo"), _mention_id(candidate, "c7-01:e11", "the King")
    _mention(edited, ruffo).entity = "c7-01:e2"
    edited.remove(_mention(edited, king))
    mention_type = edited.typesystem.get_type(MENTION)
    for text, entity, type_ in (("Florentine", "c7-01:ne1", "term"), ("Florentine sculptor", "c7-01:e8", "person")):
        start = candidate["text"].index(text)
        edited.add(mention_type(begin=start, end=start + len(text), id="", entity=entity, entity_type=type_, proposed_by=""))
    _mention(edited, _mention_id(candidate, "c7-01:e4", "the King")).entity_type = "place"
    records = _convert(tmp_path, edited, candidate)
    assert _summary(records) == [("move", ruffo), ("drop", king), ("add", "c7-01:ne1"), ("add", "c7-01:nm1"),
                                 ("add", "c7-01:nm2"), ("set_type", "c7-01:e4")]
    by_object = {r["object"]: r for r in records}
    assert by_object[ruffo]["to"] == "c7-01:e2" and by_object["c7-01:e4"]["type"] == "place"
    assert by_object["c7-01:ne1"]["entity"] == {"name": "Florentine", "type": "term", "mentions": []}
    assert by_object["c7-01:nm1"]["mention"] == {"entity": "c7-01:ne1", "text": "Florentine"}
    assert by_object["c7-01:nm2"]["mention"] == {"entity": "c7-01:e8", "text": "Florentine sculptor"}


def test_merge_suggestion_ticks_become_merge_or_keep_apart(tmp_path):
    _, _, candidate, path = _export(tmp_path)
    edited = _load(path)
    _suggestion(edited, "c7-01:e5", "c7-01:e8").merge = True
    _suggestion(edited, "c7-01:e4", "c7-01:e11").keep_apart = True
    records = _convert(tmp_path, edited, candidate)
    assert sorted((r["action"], r["object"], r.get("into") or r.get("from")) for r in records) == [
        ("keep_apart", "c7-01:e11", "c7-01:e4"), ("merge", "c7-01:e8", "c7-01:e5")]


def test_inconsistent_types_and_double_ticks_are_reported(tmp_path):
    _, _, candidate, path = _export(tmp_path)
    edited = _load(path)
    _mention(edited, _mention_id(candidate, "c7-01:e1", "Don Antonio Ruffo")).entity_type = "place"
    with pytest.raises(cas_records.CasRecordError, match="c7-01:e1.*person.*place"):
        _convert(tmp_path, edited, candidate)
    edited = _load(path)
    ticked = _suggestion(edited, "c7-01:e5", "c7-01:e8")
    ticked.merge = ticked.keep_apart = True
    with pytest.raises(cas_records.CasRecordError, match="c7-01:e5.*c7-01:e8.*merge.*keep_apart"):
        _convert(tmp_path, edited, candidate)


def test_text_mismatch_and_unknown_ids_are_refused(tmp_path):
    _, _, candidate, path = _export(tmp_path)
    with pytest.raises(cas_records.CasRecordError, match="正文"):
        cas_records.records_from_cas({**candidate, "text": candidate["text"] + "x"}, path, by=BY, at=AT)
    edited = _load(path)
    _statement(edited, "c7-01:004").id = "c7-01:099"
    with pytest.raises(cas_records.CasRecordError, match="c7-01:099"):
        _convert(tmp_path, edited, candidate)


def test_an_entity_left_untyped_in_the_candidates_is_left_to_the_build(tmp_path):
    """候选里类型留空的实体（两个模型给的类型不一致）原样导出时，不报「被改成了不同的类型」，也不产生定型记录：
    建库时按「类型还空着」点名，并入有类型的实体也留到建库去做。候选类型确定的实体被改得不一致，照旧报错。"""
    from candidate_fixture import MENTIONS_B, _mentions
    _, _, candidate, path = _export(tmp_path, overrides={
        ("c7-01", "entities", "annot_b"): _mentions([*MENTIONS_B, ("Richelieu", "term", "g12", "worked for Richelieu.")])})
    untyped = [e["id"] for e in candidate["entities"] if e["type"] is None]
    assert len(untyped) == 1
    assert cas_records.records_from_cas(candidate, path, by=BY, at=AT) == []        # 没动过：转得过去，什么都不记
    edited = _load(path)                                                             # 审定人统一了类型：记定型
    for mention in edited.select(MENTION):
        if mention.entity == untyped[0]:
            mention.entity_type = "term"
    assert _summary(_convert(tmp_path, edited, candidate)) == [("set_type", untyped[0])]
    edited = _load(path)                                                             # 类型确定的实体，提及的类型被清空：报错
    for mention in edited.select(MENTION):
        if mention.entity == "c7-01:e2":
            mention.entity_type = ""
    with pytest.raises(cas_records.CasRecordError, match="c7-01:e2.*清空"):
        _convert(tmp_path, edited, candidate)


def _adjudicated_page(tmp_path):
    """模拟审完 c7-01：三条勾 keep、两条只有一个模型提出的也勾 keep、一条改谓词、一条删掉、补一条、并入一对、其余四对回答不是同一对象。"""
    _, _, candidate, path = _export(tmp_path)
    edited = _load(path)
    for statement_id in ("c7-01:001", "c7-01:004", "c7-01:005", "c7-01:006", "c7-01:007"):
        _statement(edited, statement_id).keep = True
    _statement(edited, "c7-01:002").predicate = "admired"
    edited.remove(_statement(edited, "c7-01:003"))
    _new_statement(edited, _sentence_with(candidate, "stayed in Florence"), kind="relation", subject="c7-01:e5",
                   predicate="stayed in", object="c7-01:e7", evidence="stayed in Florence")
    for suggestion in edited.select(SUGGESTION):
        if (suggestion.first, suggestion.second) == ("c7-01:e5", "c7-01:e8"):
            suggestion.merge = True
        else:
            suggestion.keep_apart = True
    return edited, candidate


def test_edited_cas_round_trips_into_gold(tmp_path):
    edited, candidate = _adjudicated_page(tmp_path)
    records = _convert(tmp_path, edited, candidate)
    record_root = tmp_path / "gold"
    write_page_records(record_root, "c7-01", records)
    parsed = load_records(record_root)
    assert len(parsed) == len(records) and all(r.by == BY and r.at == AT for r in parsed)   # 转出来的每一条都是建库认得的记录
    windows, cands = write_candidates(tmp_path / "again")
    out = tmp_path / "out"
    summary = build_gold(cands, out, mode="adjudicated", windows_dir=windows, record_dir=record_root, pages=["c7-01"])
    gold = load_gold(out)
    assert summary["statements"] == {"kept_both": 3, "kept_single": 2, "edited": 1, "added": 1, "pooled": 0, "dropped": 1}
    assert {s["id"] for s in gold.statements} == {
        "c7-01:001", "c7-01:002", "c7-01:004", "c7-01:005", "c7-01:006", "c7-01:007", "c7-01:n1"}
    assert not gold.has_entity("c7-01:e8") and gold.entity("c7-01:e5")["pages"] == ["c7-01"]
    assert next(s for s in gold.statements if s["id"] == "c7-01:002")["predicate"] == "admired"
    assert next(s for s in gold.statements if s["id"] == "c7-01:007")["object"] == "c7-01:e5"
    assert next(s for s in gold.statements if s["id"] == "c7-01:n1")["origin"] == ["added"]


def test_statements_still_pointing_at_a_mentions_old_owner_need_a_fresh_decision(tmp_path):
    """一处提及被迁走之后，证据盖到这处文字、还以它原来所属的实体为主宾的断言须重新决定。
    导出文件里没有每条操作的时间，分不出勾选与迁走的先后：这样的勾选与只改了别的字段的改动都不转成记录，
    建库时按「还没有决定」点名；要保留就在主记录文件里再记一条。"""
    _, _, candidate, path = _export(tmp_path)
    ruffo = _mention_id(candidate, "c7-01:e1", "Don Antonio Ruffo")
    edited = _load(path)
    _mention(edited, ruffo).entity = "c7-01:e2"            # 这处提法其实属于 Guercino
    _statement(edited, "c7-01:001").keep = True           # 证据是 Don Antonio Ruffo wrote to Guercino，主语还是 e1
    _statement(edited, "c7-01:004").keep = True           # 另一句上的断言，与这处提及无关
    assert _summary(_convert(tmp_path, edited, candidate)) == [("move", ruffo), ("keep", "c7-01:004")]

    edited = _load(path)                                   # 只改了谓词、主宾没动：同样不采信
    _mention(edited, ruffo).entity = "c7-01:e2"
    _statement(edited, "c7-01:001").predicate = "wrote to"
    assert _summary(_convert(tmp_path, edited, candidate)) == [("move", ruffo)]

    edited = _load(path)                                   # 改写时已经把主宾换成别的实体：这是一次新的决定，采信
    _mention(edited, ruffo).entity = "c7-01:e2"
    statement = _statement(edited, "c7-01:001")
    statement.subject, statement.object = "c7-01:e2", "c7-01:e5"
    records = _convert(tmp_path, edited, candidate)
    assert _summary(records) == [("move", ruffo), ("edit", "c7-01:001")]
    assert records[1]["set"] == {"subject": "c7-01:e2", "object": "c7-01:e5"}

    edited = _load(path)                                   # 删掉提及同理
    edited.remove(_mention(edited, ruffo))
    _statement(edited, "c7-01:001").keep = True
    assert _summary(_convert(tmp_path, edited, candidate)) == [("drop", ruffo)]


def test_build_names_the_statements_left_undecided_by_a_moved_mention(tmp_path):
    """转出来的记录直接建库：那条断言被点名「还没有决定」；在主记录文件里补一条保留之后建得出来。"""
    _, _, candidate, path = _export(tmp_path)
    edited = _load(path)
    _mention(edited, _mention_id(candidate, "c7-01:e1", "Don Antonio Ruffo")).entity = "c7-01:e2"
    for statement_id in ("c7-01:001", "c7-01:002", "c7-01:003", "c7-01:004", "c7-01:005", "c7-01:006", "c7-01:007"):
        _statement(edited, statement_id).keep = True
    for suggestion in edited.select(SUGGESTION):
        suggestion.keep_apart = True
    record_root = tmp_path / "gold"
    write_page_records(record_root, "c7-01", _convert(tmp_path, edited, candidate))
    windows, cands = write_candidates(tmp_path / "again")
    with pytest.raises(GoldBuildError, match="没有决定：c7-01 1 条"):
        build_gold(cands, tmp_path / "out", mode="adjudicated", windows_dir=windows, record_dir=record_root, pages=["c7-01"])
    with (record_root / "adjudication-record.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record("keep", "c7-01:001", by=BY, at=AT), ensure_ascii=False) + "\n")
    build_gold(cands, tmp_path / "out", mode="adjudicated", windows_dir=windows, record_dir=record_root, pages=["c7-01"])
    assert load_gold(tmp_path / "out").has_entity("c7-01:e1")      # e1 还留着另一处提及 Ruffo


def test_cmd_record_from_cas_replaces_the_page_file(tmp_path):
    from experiments.expkit.goldbuild import cli_goldbuild
    windows, cands, candidate, path = _export(tmp_path)
    edited = _load(path)
    _statement(edited, "c7-01:004").keep = True
    edited.to_json(path=tmp_path / "edited.cas.json")
    record_dir = tmp_path / "gold"
    for _ in range(2):
        cli_goldbuild.main(["record-from-cas", "--candidates", str(cands), "--page", "c7-01",
                        "--cas", str(tmp_path / "edited.cas.json"), "--by", "zhang", "--at", AT, "--out", str(record_dir)])
    page_file = record_dir / "adjudication-pages" / "c7-01.jsonl"
    assert page_file.read_text(encoding="utf-8").count("\n") == 1
    assert [r.object for r in load_records(record_dir)] == ["c7-01:004"]
