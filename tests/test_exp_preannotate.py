import csv
import json
from pathlib import Path

from experiments.expkit.synth import preannotate as pa
class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies); self.calls = []
    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.calls.append(messages[-1]["content"])   # 重试时末条=错误反馈
        return self.replies.pop(0), {"prompt_tokens": 1, "completion_tokens": 1}
    def cost_row(self, usage, **kw):
        return {"usd": 0.0, "tokens_in": 1, "tokens_out": 1, "calls": 1, **kw}


def test_fill_audit_validates_enums(tmp_path):
    pkt = tmp_path / "relations.csv"
    pkt.write_text("relation_id,subject_ku_id,endpoints_ok\nr1,units/x,ok\n", encoding="utf-8")
    good = json.dumps({"values": {"endpoints_ok": "ok", "predicate_ok": "ok",
        "direction_ok": "ok", "corrected_direction": "", "qualifiers_ok": "na",
        "evidence_ok": "ok", "verdict": "accept", "audit_note": ""}})
    bad_then_good = json.dumps({"values": {"endpoints_ok": "MAYBE"}})
    c = FakeClient([bad_then_good, good])   # 第一次非法 → 带错误重试一次
    out = pa.fill_audit(pkt, layer="relations", client=c, out_csv=tmp_path / "a.csv")
    rows = list(csv.DictReader(open(out, encoding="utf-8-sig")))
    assert rows[0]["verdict"] == "accept"


def test_extract_windows(tmp_path):
    """两层 schema（2026-11-20 v2）：mentions + 结构化 statements，无 relations 层。"""
    window = tmp_path / "p.csv"
    window.write_text("segment_id,text\nchp-7:a:l1-3,\"Guercino painted for Barberini.\"\n",
                      encoding="utf-8")
    reply = json.dumps({"mentions": [
        {"text": "Guercino", "type": "person", "entity_group": "E1", "span": "L1-L1"},
        {"text": "Barberini", "type": "family", "entity_group": "E2", "span": "L1-L1"}],
        "statements": [
            {"text": "Guercino painted for Barberini.", "subj": "E1", "obj": "E2",
             "pred": "patronized_by", "pred_free": "",
             "qualifiers": {"time": "1621"}, "span": "L1-L1"},
            {"text": "Guercino was prolific", "subj": "E1", "obj": "prolific",
             "pred": "unmapped", "pred_free": "was prolific", "span": "L1-L1"}]})
    c = FakeClient([reply])
    out = pa.extract_windows(window, client=c, out_dir=tmp_path)
    # 词表与谓词表注入（单一来源），无残留占位符
    assert "person" in c.calls[0] and "procedure" in c.calls[0]
    assert "patronized_by" in c.calls[0] and "{TYPES}" not in c.calls[0]
    with open(out / "mentions.csv", encoding="utf-8-sig") as fh:
        dr = csv.DictReader(fh)
        assert dr.fieldnames == ["segment_id", "mention_text", "mention_type",
                                 "entity_group", "span"]
    with open(out / "statements.csv", encoding="utf-8-sig") as fh:
        dr = csv.DictReader(fh)
        rows = list(dr)
        assert dr.fieldnames == ["segment_id", "text", "subj", "obj", "pred",
                                 "pred_free", "qualifiers", "span"]
    assert rows[0]["pred"] == "patronized_by"          # 关系主张：obj=组引用
    assert rows[1]["obj"] == "prolific"                # 属性主张：obj=属性值
    assert json.loads(rows[0]["qualifiers"]) == {"time": "1621"}
    assert rows[1]["qualifiers"] == "{}"               # 无限定省略 → 空 dict
    assert not (out / "relations.csv").exists()        # 独立关系层已取消
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert sum(meta["invalid"].values()) == 0


def test_extract_windows_retry_and_tolerances(tmp_path):
    """校验-重试-容忍链：词表外 type/代词 mention/非法 subj/词表外 pred 各自处置。"""
    window = tmp_path / "p.csv"
    window.write_text("segment_id,text\ns1,\"Guercino painted for Barberini.\"\n",
                      encoding="utf-8")
    bad = json.dumps({"mentions": [
        {"text": "Guercino", "type": "PER", "entity_group": "E1", "span": "L1-L1"},
        {"text": "he", "type": "person", "entity_group": "E1", "span": "L1-L1"},
        {"text": "Barberini", "type": "family", "entity_group": "E2", "span": "L1-L1"}],
        "statements": [
            {"text": "painted for", "subj": "Marco", "obj": "E2",
             "pred": "patronized_by", "pred_free": "", "span": "L1-L1"},
            {"text": "odd", "subj": "E1", "obj": "E2", "pred": "weird_pred",
             "pred_free": "", "span": "L1-L1"}]})
    good = json.dumps({"mentions": [
        {"text": "Guercino", "type": "person", "entity_group": "E1", "span": "L1-L1"},
        {"text": "Barberini", "type": "family", "entity_group": "E2", "span": "L1-L1"}],
        "statements": [
            {"text": "Guercino painted for Barberini.", "subj": "E1", "obj": "E2",
             "pred": "patronized_by", "pred_free": "", "span": "L1-L1"}]})
    c = FakeClient([bad, good])
    out = pa.extract_windows(window, client=c, out_dir=tmp_path)
    assert len(c.calls) == 2                      # 带错误反馈重试一次
    assert "PER" in c.calls[1] and "代词" in c.calls[1] and "subj" in c.calls[1]
    mrows = list(csv.DictReader(open(out / "mentions.csv", encoding="utf-8-sig")))
    assert [r["mention_text"] for r in mrows] == ["Guercino", "Barberini"]
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert sum(meta["invalid"].values()) == 0      # 重试后全部修正


def test_extract_windows_exhausted_retry_blank_and_drop(tmp_path):
    """重试用尽：非法 type 置空计数、代词 mention 丢行计数、非法 subj/pred 置空。"""
    window = tmp_path / "p.csv"
    window.write_text("segment_id,text\ns1,\"Guercino painted.\"\n", encoding="utf-8")
    bad = json.dumps({"mentions": [
        {"text": "Guercino", "type": "PER", "entity_group": "E1", "span": "L1-L1"},
        {"text": "he", "type": "person", "entity_group": "E1", "span": "L1-L1"}],
        "statements": [
            {"text": "x", "subj": "Marco", "obj": "E1", "pred": "patronized_by",
             "pred_free": "", "span": "L1-L1"},
            {"text": "y", "subj": "E1", "obj": "E1", "pred": "not_in_table",
             "pred_free": "", "span": "L1-L1"}]})
    c = FakeClient([bad, bad])                    # 两次同坏，重试耗尽
    out = pa.extract_windows(window, client=c, out_dir=tmp_path)
    mrows = list(csv.DictReader(open(out / "mentions.csv", encoding="utf-8-sig")))
    assert mrows == [{"segment_id": "s1", "mention_text": "Guercino",
                      "mention_type": "", "entity_group": "E1", "span": "L1-L1"}]
    srows = list(csv.DictReader(open(out / "statements.csv", encoding="utf-8-sig")))
    assert srows[0]["subj"] == "" and srows[1]["pred"] == ""
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert meta["invalid"] == {"type": 1, "pronoun": 1, "subj": 1, "obj": 0,
                               "pred": 1, "pred_free": 0}


def test_extract_prompt_fewshot_selfconsistent():
    """few-shot 示例与校验/派生规则自洽（防漂移）：type/pred 在词表内、
    subj/obj 引用合法、属性值非代词、span 合法、共指编号一致、
    拆分与 influenced_by 映射演示到位。"""
    text = (pa.PROMPTS / "extract.md").read_text(encoding="utf-8")
    assert "示例" in text and "{TYPES}" in text and "{TEXT}" in text \
        and "{PREDS}" in text
    example = text.split("要点：")[0].split("示例输出：")[1].strip()
    obj = json.loads(example)
    pred_table = pa.load_predicate_table(pa.CONFIGS / "predicates.json")
    texts_by_group: dict[str, str] = {}
    for m in obj["mentions"]:
        assert m["type"] in pa.MENTION_TYPE_ALLOWED
        assert m["text"].strip().casefold() not in pa.PRONOUNS
        assert pa._GROUP_RE.fullmatch(m["entity_group"])
        assert pa._span_ok(m["span"], n_lines=3)
        texts_by_group.setdefault(m["entity_group"], m["text"])
    for st in obj["statements"]:
        assert st["subj"] in texts_by_group           # subj 须组引用
        if st["pred"] != "unmapped":
            assert st["pred"] in pred_table and not st["pred_free"]
        else:
            assert st["pred_free"]                    # unmapped 必带短语
        if pa._GROUP_RE.fullmatch(str(st["obj"])):
            assert st["obj"] in texts_by_group        # 关系：obj=组引用
        else:
            assert st["obj"].strip() and \
                st["obj"].casefold() not in pa.PRONOUNS   # 属性：明确值
    # 关键演示存在：受控映射（influenced_by）与属性值 obj（unfinished）
    preds = {st["pred"] for st in obj["statements"]}
    assert "influenced_by" in preds
    assert any(st["obj"] == "unfinished" for st in obj["statements"])
    # 拆分演示：首句四条（两 commissioned_by + 两 created_by）
    from collections import Counter
    cnt = Counter(st["pred"] for st in obj["statements"])
    assert cnt["commissioned_by"] == 2 and cnt["created_by"] == 2
