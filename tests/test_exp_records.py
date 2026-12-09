"""审定记录（设计说明 4.5）：十一种动作的结构、读入的先后、各页文件的写法。"""

import pytest

from experiments.expkit.goldbuild.adjudication import records as R

BY, AT = "zhang", "2026-12-08T10:00:00"

SAMPLES = {
    "keep": {"object": "c7-01:001", "action": "keep"},
    "edit": {"object": "c7-01:002", "action": "edit",
             "set": {"qualifiers": {"time": "1660"}, "evidence": "went to Rome"}},
    "drop": {"object": "c7-01:003", "action": "drop"},
    "add": {"object": "c7-01:n1", "action": "add",
            "statement": {"subject": "c7-01:e1", "predicate": "travelled_to", "object": "c7-01:e3", "kind": "relation",
                          "qualifiers": {}, "evidence": "went to Rome"}},
    "merge": {"object": "c7-01:e2", "action": "merge", "into": "c7-01:e1"},
    "keep_apart": {"object": "c7-01:e4", "action": "keep_apart", "from": "c7-01:e5"},
    "detach": {"object": "c7-01:e5", "action": "detach"},
    "set_type": {"object": "c7-01:e5", "action": "set_type", "type": "event"},
    "rename": {"object": "c7-01:e2", "action": "rename", "name": "Ferdinand II"},
    "move": {"object": "c7-01:m4", "action": "move", "to": "c7-01:e5"},
}
ADD_ENTITY = {"object": "c7-01:ne1", "action": "add",
              "entity": {"name": "Ferdinand II", "type": "person", "mentions": [{"text": "the Emperor"}]}}
ADD_MENTION = {"object": "c7-01:nm1", "action": "add", "mention": {"entity": "c7-01:e1", "text": "Tacca", "context": "Later Tacca went"}}


def _full(sample):
    return {"by": BY, "at": AT, **sample}


def test_every_action_parses_with_its_payload():
    assert set(SAMPLES) == set(R.ACTIONS)
    parsed = {action: R.parse_record(_full(sample), where="x:1") for action, sample in SAMPLES.items()}
    assert all(record.by == BY and record.at == AT and record.action == action for action, record in parsed.items())
    assert parsed["edit"].set.qualifiers.given() == {"time": "1660"} and parsed["edit"].set.evidence == "went to Rome"
    assert parsed["merge"].into == "c7-01:e1" and parsed["keep_apart"].from_entity == "c7-01:e5"
    assert parsed["set_type"].type == "event" and parsed["rename"].name == "Ferdinand II" and parsed["move"].to == "c7-01:e5"
    assert parsed["add"].statement.predicate == "travelled_to"


def test_add_entity_and_mention_parse():
    entity = R.parse_record(_full(ADD_ENTITY), where="x:1")
    mention = R.parse_record(_full(ADD_MENTION), where="x:2")
    assert entity.entity.name == "Ferdinand II" and entity.entity.mentions[0].text == "the Emperor"
    assert mention.mention.entity == "c7-01:e1" and mention.mention.context == "Later Tacca went"


def test_unknown_action_or_missing_payload_is_named():
    with pytest.raises(ValueError, match="x:3.*merge.*into"):
        R.parse_record({"object": "c7-01:e1", "action": "merge", "by": "a", "at": "t"}, where="x:3")
    with pytest.raises(ValueError, match="x:4.*action"):
        R.parse_record({"object": "c7-01:e1", "action": "teleport", "by": "a", "at": "t"}, where="x:4")
    with pytest.raises(ValueError, match="x:5.*extra"):
        R.parse_record({"object": "c7-01:e1", "action": "detach", "by": "a", "at": "t", "extra": 1}, where="x:5")
    with pytest.raises(ValueError, match="x:6.*set"):
        R.parse_record({"object": "c7-01:001", "action": "edit", "by": "a", "at": "t"}, where="x:6")


def test_object_kind_follows_the_id_shape():
    kinds = {action: R.parse_record(_full(sample), where="x").object_kind for action, sample in SAMPLES.items()}
    assert kinds["keep"] == "statement" and kinds["add"] == "statement"
    assert kinds["merge"] == "entity" and kinds["set_type"] == "entity"
    assert kinds["move"] == "mention"
    assert R.parse_record(_full(ADD_ENTITY), where="x").object_kind == "entity"
    assert R.parse_record(_full(ADD_MENTION), where="x").object_kind == "mention"
    with pytest.raises(ValueError, match="编号"):
        R.parse_record({"object": "G0040", "action": "keep", "by": "a", "at": "t"}, where="x:7")


def test_action_must_suit_the_object_kind():
    with pytest.raises(ValueError, match="c7-01:e1.*keep"):
        R.parse_record({"object": "c7-01:e1", "action": "keep", "by": "a", "at": "t"}, where="x:1")
    with pytest.raises(ValueError, match="c7-01:m1.*merge"):
        R.parse_record({"object": "c7-01:m1", "action": "merge", "into": "c7-01:e2", "by": "a", "at": "t"}, where="x:1")


def test_type_and_qualifiers_are_validated():
    with pytest.raises(ValueError, match="type"):
        R.parse_record({"object": "c7-01:e1", "action": "set_type", "type": "hero", "by": "a", "at": "t"}, where="x:1")
    bad = _full(dict(SAMPLES["add"]))
    bad["statement"]["qualifiers"] = {"mood": "happy"}
    with pytest.raises(ValueError, match="qualifiers"):
        R.parse_record(bad, where="x:1")


def test_records_are_ordered_pages_first_then_main_file(tmp_path):
    pages = tmp_path / "adjudication-pages"
    pages.mkdir()
    (pages / "c15-01.jsonl").write_text('{"object": "c15-01:001", "action": "keep", "by": "a", "at": "t"}\n', encoding="utf-8")
    (pages / "c7-01.jsonl").write_text('{"object": "c7-01:001", "action": "drop", "by": "a", "at": "t"}\n', encoding="utf-8")
    (tmp_path / "adjudication-record.jsonl").write_text('{"object": "c7-01:001", "action": "keep", "by": "a", "at": "t"}\n', encoding="utf-8")
    loaded = R.load_records(tmp_path)
    assert [(r.object, r.index) for r in loaded] == [("c7-01:001", 1), ("c15-01:001", 2), ("c7-01:001", 3)]


def test_reading_does_not_check_references(tmp_path):
    (tmp_path / "adjudication-record.jsonl").write_text(
        '{"object": "c7-99:e1", "action": "merge", "into": "nowhere", "by": "a", "at": "t"}\n', encoding="utf-8")
    assert [r.object for r in R.load_records(tmp_path)] == ["c7-99:e1"]          # 引用是否存在由建库时核对


def test_a_missing_record_dir_is_named_and_an_empty_one_reads_as_no_records(tmp_path):
    """目录不存在多半是路径写错了，报错点名；目录在、里面没有记录文件，才是「一条都没定过」。"""
    with pytest.raises(FileNotFoundError, match="审定记录目录不存在.*missing"):
        R.load_records(tmp_path / "missing")
    (tmp_path / "empty").mkdir()
    assert R.load_records(tmp_path / "empty") == []


def test_a_file_in_the_pages_dir_that_is_not_named_after_a_page_is_named(tmp_path):
    """各页的记录文件须以页块编号命名：混进别的文件名时报错点名这个文件，不是抛一处整数转换错误。"""
    pages = tmp_path / "adjudication-pages"
    pages.mkdir()
    (pages / "c7-01.jsonl").write_text('{"object": "c7-01:001", "action": "keep", "by": "a", "at": "t"}\n', encoding="utf-8")
    (pages / "notes.jsonl").write_text('{"object": "c7-01:002", "action": "keep", "by": "a", "at": "t"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="notes.jsonl.*页块编号"):
        R.load_records(tmp_path)


def test_a_broken_line_is_named(tmp_path):
    (tmp_path / "adjudication-record.jsonl").write_text('{"object": "c7-01:001", "action": "keep"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="adjudication-record.jsonl:1"):
        R.load_records(tmp_path)


def test_write_page_records_replaces_the_page_file(tmp_path):
    R.write_page_records(tmp_path, "c7-02", [{"object": "c7-02:001", "action": "keep", "by": "a", "at": "t"}])
    R.write_page_records(tmp_path, "c7-02", [{"object": "c7-02:002", "action": "keep", "by": "a", "at": "t"}])
    path = tmp_path / "adjudication-pages" / "c7-02.jsonl"
    assert path.read_text(encoding="utf-8").count("\n") == 1
    assert [r.object for r in R.load_records(tmp_path)] == ["c7-02:002"]
