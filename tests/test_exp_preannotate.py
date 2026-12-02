import csv
import json
import re
import time

import pytest

# 窗口抽取（synth/preannotate）与审计行预裁决（audit/preannotate）共用同一套批量调用件，测试放在一起
from experiments.expkit.audit import preannotate as ap
from experiments.expkit.runtime import batch
from experiments.expkit.synth import preannotate as pa


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def chat(self, messages, temperature=0.0, max_tokens=None, json_schema=None):
        self.calls.append(messages[-1]["content"])
        return self.replies.pop(0), {"prompt_tokens": 1, "completion_tokens": 1}

    def cost_row(self, usage, **kw):
        return {"usd": 0.0, "tokens_in": 1, "tokens_out": 1, "calls": 1, **kw}


class ThreadedFakeClient:
    def __init__(self, reply_for, fail_substrings=()):
        self.reply_for = reply_for
        self.fail_substrings = tuple(fail_substrings)
        self.calls = []
        self.done_ids = []

    def chat(self, messages, temperature=0.0, max_tokens=None, json_schema=None):
        prompt = messages[-1]["content"]
        self.calls.append(prompt)
        m = _ROW_ID_RE.search(prompt) or _SEG_ID_RE.search(prompt)
        idx = int(m.group(1)) if m else len(prompt) % 7
        time.sleep(0.002 * max(1, 7 - idx))
        self.done_ids.append(int(m.group(1)) if m else 0)
        for sub in self.fail_substrings:
            if sub in prompt:
                raise RuntimeError(f"boom: {sub}")
        return self.reply_for(prompt), {"prompt_tokens": 1, "completion_tokens": 1}

    def cost_row(self, usage, **kw):
        return {"usd": 0.0, "tokens_in": usage.get("prompt_tokens", 0),
                "tokens_out": usage.get("completion_tokens", 0), "calls": 1, **kw}


_ROW_ID_RE = re.compile(r'"relation_id": "r(\d+)"')
_SEG_ID_RE = re.compile(r"segment (\d+)")
_VERDICTS = ("accept", "fix", "reject")
_DIRS = ("", "->")


def _audit_sheet_csv(tmp_path, n=6):
    pkt = tmp_path / "relations.csv"
    rows = "\n".join(f"r{i},units/x{i},ok" for i in range(1, n + 1))
    pkt.write_text(f"relation_id,subject_ku_id,endpoints_ok\n{rows}\n", encoding="utf-8")
    return pkt


def _audit_reply(prompt):
    i = int(_ROW_ID_RE.search(prompt).group(1))
    return json.dumps({"values": {"endpoints_ok": "ok", "predicate_ok": "ok",
        "direction_ok": "ok", "corrected_direction": _DIRS[i % 2],
        "qualifiers_ok": "na", "evidence_ok": "ok",
        "verdict": _VERDICTS[i % 3], "audit_note": ""}})


def test_fill_audit_validates_enums(tmp_path):
    pkt = tmp_path / "relations.csv"
    pkt.write_text("relation_id,subject_ku_id,endpoints_ok\nr1,units/x,ok\n", encoding="utf-8")
    good = json.dumps({"values": {"endpoints_ok": "ok", "predicate_ok": "ok",
        "direction_ok": "ok", "corrected_direction": "", "qualifiers_ok": "na",
        "evidence_ok": "ok", "verdict": "accept", "audit_note": ""}})
    bad_then_good = json.dumps({"values": {"endpoints_ok": "MAYBE"}})
    c = FakeClient([bad_then_good, good])
    out = ap.fill_audit(pkt, layer="relations", client=c, out_csv=tmp_path / "a.csv")
    rows = list(csv.DictReader(open(out, encoding="utf-8-sig")))
    assert rows[0]["verdict"] == "accept"


def test_extract_windows_schema_v3_grounding(tmp_path):
    """Schema v3：模型只出原文子串，Python 确定性反算 [start_char, end_char] 与行号 span，并拆出双层限定。"""
    window = tmp_path / "p.csv"
    seg_text = "In 1621, Guercino painted for Barberini, though Pascoli doubted it."
    window.write_text(f'segment_id,line_start,text\nchp-7:a:l10-12,10,"{seg_text}"\n',
                      encoding="utf-8")
    reply = json.dumps({
        "mentions": [
            {"text": "Guercino", "type": "person", "entity_group": "E1"},
            {"text": "Barberini", "type": "family", "entity_group": "E2"},
            {"text": "Pascoli", "type": "person", "entity_group": "E3"},
        ],
        "statements": [
            {
                "text": "In 1621, Guercino painted for Barberini, though Pascoli doubted it.",
                "subj": "E1", "obj": "E2", "pred": "patronized_by", "pred_free": "",
                "qualifiers": {"time": "1621", "modality": "uncertain", "attribution": "Pascoli"},
            },
            {
                "text": "Guercino painted for Barberini",
                "subj": "E1", "obj": "painter", "pred": "unmapped", "pred_free": "worked as painter",
            },
        ],
    })
    c = FakeClient([reply])
    out = pa.extract_windows(window, client=c, out_dir=tmp_path)
    assert "person" in c.calls[0] and "patronized_by" in c.calls[0]

    with open(out / "mentions.csv", encoding="utf-8-sig") as fh:
        dr = csv.DictReader(fh)
        mrows = list(dr)
        assert dr.fieldnames == pa.EXTRACT_COLUMNS["mentions"]
    assert mrows[0]["mention_text"] == "Guercino"
    s0, e0 = int(mrows[0]["start_char"]), int(mrows[0]["end_char"])
    assert seg_text[s0:e0] == "Guercino"
    assert mrows[0]["span"] == "L10-L10"

    with open(out / "statements.csv", encoding="utf-8-sig") as fh:
        dr = csv.DictReader(fh)
        srows = list(dr)
        assert dr.fieldnames == pa.EXTRACT_COLUMNS["statements"]
    assert srows[0]["statement_kind"] == "relational"
    assert srows[0]["modality"] == "uncertain"
    assert srows[0]["attribution"] == "Pascoli"
    assert srows[0]["time"] == "1621"
    assert srows[1]["statement_kind"] == "attribute"
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert meta["ungrounded_mentions"] == 0 and meta["ungrounded_statements"] == 0


def test_extract_windows_retry_catches_ungrounded_paraphrase_and_bad_enums(tmp_path):
    """校验-重试链：改写的不接地 mention/引文、非法 type、代词、词表外 pred 一并打回重试修正。"""
    window = tmp_path / "p.csv"
    window.write_text('segment_id,text\ns1,"Guercino painted for Barberini."\n', encoding="utf-8")
    bad = json.dumps({
        "mentions": [
            {"text": "Giovanni Barbieri", "type": "PER", "entity_group": "E1"},  # 未在段中出现 + 非法 type
            {"text": "he", "type": "person", "entity_group": "E1"},
            {"text": "Barberini", "type": "family", "entity_group": "E2"},
        ],
        "statements": [
            {"text": "He worked for the Barberini family", "subj": "Marco", "obj": "E2",
             "pred": "weird_pred", "pred_free": ""},
        ],
    })
    good = json.dumps({
        "mentions": [
            {"text": "Guercino", "type": "person", "entity_group": "E1"},
            {"text": "Barberini", "type": "family", "entity_group": "E2"},
        ],
        "statements": [
            {"text": "Guercino painted for Barberini.", "subj": "E1", "obj": "E2",
             "pred": "patronized_by", "pred_free": ""},
        ],
    })
    c = FakeClient([bad, good])
    out = pa.extract_windows(window, client=c, out_dir=tmp_path)
    assert len(c.calls) == 2
    assert "未逐字出现在原文段中" in c.calls[1]
    assert "PER" in c.calls[1] and "代词" in c.calls[1]
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert sum(meta["invalid"].values()) == 0
    assert meta["ungrounded_mentions"] == 0


def test_extract_windows_exhausted_retry_blank_and_drop(tmp_path):
    window = tmp_path / "p.csv"
    window.write_text('segment_id,text\ns1,"Guercino painted."\n', encoding="utf-8")
    bad = json.dumps({
        "mentions": [
            {"text": "Guercino", "type": "PER", "entity_group": "E1"},
            {"text": "he", "type": "person", "entity_group": "E1"},
        ],
        "statements": [
            {"text": "Guercino painted.", "subj": "Marco", "obj": "E1", "pred": "patronized_by", "pred_free": ""},
            {"text": "Guercino painted.", "subj": "E1", "obj": "E1", "pred": "not_in_table", "pred_free": ""},
        ],
    })
    c = FakeClient([bad, bad])
    out = pa.extract_windows(window, client=c, out_dir=tmp_path)
    mrows = list(csv.DictReader(open(out / "mentions.csv", encoding="utf-8-sig")))
    assert len(mrows) == 1 and mrows[0]["mention_text"] == "Guercino" and mrows[0]["mention_type"] == ""
    srows = list(csv.DictReader(open(out / "statements.csv", encoding="utf-8-sig")))
    assert srows[0]["subj"] == "" and srows[1]["pred"] == ""


def test_extract_prompt_fewshot_selfconsistent():
    """few-shot 示例与 Schema v3 接地 + v12 规范谓词规则完全自洽。"""
    text = (pa.PROMPTS / "extract.md").read_text(encoding="utf-8")
    assert "示例" in text and "{TYPES}" in text and "{TEXT}" in text and "{PREDS}" in text
    sample_seg = text.split("示例输出：")[0].split("示例原文段：")[1].strip()
    example = text.split("要点：")[0].split("示例输出：")[1].strip()
    obj = json.loads(example)
    pred_table = pa.load_predicate_table(pa.CONFIGS / "predicates.json")
    check = pa.make_extract_check(pred_table, seg_text=sample_seg)
    problems, _ = check(obj)
    assert problems == [], f"extract.md 示例未过 Schema v3 校验：{problems}"


def test_chat_until_ok_accumulates_usage_across_attempts():
    good = json.dumps({"values": {"verdict": "accept"}})
    c = FakeClient(["不是JSON", good])
    accepted, problems, usage, _ = batch.chat_until_ok(c, "p", lambda o: ([], o), retries=1)
    assert problems is None and accepted == {"values": {"verdict": "accept"}}
    assert usage == {"prompt_tokens": 2, "completion_tokens": 2}


def test_progress_log_roundtrip_and_bad_tail(tmp_path):
    p = tmp_path / "x.progress.jsonl"
    log = batch.ProgressLog(p)
    log.record("0", {"a": 1}, None, {"prompt_tokens": 1, "completion_tokens": 2}, 1.23)
    with open(p, "a", encoding="utf-8") as fh:
        fh.write('{"key": "1", "accep')
    log2 = batch.ProgressLog(p)
    assert set(log2.done) == {"0"}
    log2.record("1", None, ["x"], {}, 0.1)
    with open(p, "ab") as fh:
        fh.write('{"key": "2", "note": 中'.encode("utf-8")[:-1])
    log3 = batch.ProgressLog(p)
    assert set(log3.done) == {"0", "1"}
    log3.record("2", None, None, {}, 0.0)
    assert set(batch.ProgressLog(p).done) == {"0", "1", "2"}


def test_fill_audit_parallel_equals_serial(tmp_path):
    sheet = _audit_sheet_csv(tmp_path)
    c1 = ThreadedFakeClient(_audit_reply)
    ap.fill_audit(sheet, "relations", c1, tmp_path / "ser" / "relations.csv", concurrency=1)
    c2 = ThreadedFakeClient(_audit_reply)
    ap.fill_audit(sheet, "relations", c2, tmp_path / "par" / "relations.csv", concurrency=4)
    assert (tmp_path / "ser" / "relations.csv").read_bytes() == (tmp_path / "par" / "relations.csv").read_bytes()


def test_fill_audit_resume_after_crash(tmp_path):
    sheet = _audit_sheet_csv(tmp_path)
    out = tmp_path / "draft" / "relations.csv"
    c1 = ThreadedFakeClient(_audit_reply, fail_substrings=('"relation_id": "r3"',))
    with pytest.raises(RuntimeError):
        ap.fill_audit(sheet, "relations", c1, out, concurrency=3)
    c2 = ThreadedFakeClient(_audit_reply)
    ap.fill_audit(sheet, "relations", c2, out, concurrency=3)
    assert len(c2.calls) == 1


def test_cost_jsonl_no_interleave_under_threads(tmp_path):
    sheet = _audit_sheet_csv(tmp_path, n=8)
    out = tmp_path / "d" / "relations.csv"
    ap.fill_audit(sheet, "relations", ThreadedFakeClient(_audit_reply), out, concurrency=8)
    lines = (out.parent / "cost.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 8


def _windows_csv(tmp_path, n=6):
    window = tmp_path / "p.csv"
    segs = "\n".join(f's{i},"Guercino painted segment {i}."' for i in range(1, n + 1))
    window.write_text(f"segment_id,text\n{segs}\n", encoding="utf-8")
    return window


def _extract_reply(prompt):
    i = re.search(r"segment (\d+)", prompt).group(1)
    return json.dumps({
        "mentions": [{"text": "Guercino", "type": "person", "entity_group": "E1"}],
        "statements": [{"text": f"Guercino painted segment {i}.", "subj": "E1", "obj": "prolific",
                        "pred": "unmapped", "pred_free": f"was prolific {i}", "qualifiers": {}}],
    })


def test_extract_windows_parallel_equals_serial(tmp_path):
    window = _windows_csv(tmp_path)
    pa.extract_windows(window, ThreadedFakeClient(_extract_reply), tmp_path / "ser", concurrency=1)
    c_par = ThreadedFakeClient(_extract_reply)
    pa.extract_windows(window, c_par, tmp_path / "par", concurrency=4)
    assert c_par.done_ids != sorted(c_par.done_ids)
    for name in ("mentions.csv", "statements.csv", "_meta.json"):
        assert (tmp_path / "ser" / name).read_bytes() == (tmp_path / "par" / name).read_bytes()


def test_extract_windows_resume_after_crash(tmp_path):
    window = _windows_csv(tmp_path)
    out = tmp_path / "out"
    c1 = ThreadedFakeClient(_extract_reply, fail_substrings=("segment 3",))
    with pytest.raises(RuntimeError):
        pa.extract_windows(window, c1, out, concurrency=3)
    c2 = ThreadedFakeClient(_extract_reply)
    pa.extract_windows(window, c2, out, concurrency=3)
    assert len(c2.calls) == 1
    c3 = ThreadedFakeClient(_extract_reply)
    pa.extract_windows(window, c3, tmp_path / "fresh", concurrency=3)
    for name in ("mentions.csv", "statements.csv", "_meta.json"):
        assert (out / name).read_bytes() == (tmp_path / "fresh" / name).read_bytes()


def test_extract_windows_records_cost_before_parse_error(tmp_path):
    window = tmp_path / "p.csv"
    window.write_text('segment_id,text\ns1,"Guercino painted."\n', encoding="utf-8")
    c = ThreadedFakeClient(lambda p: "不是JSON")
    with pytest.raises(ValueError):
        pa.extract_windows(window, c, tmp_path / "out")
    lines = (tmp_path / "out" / "cost.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["tokens_in"] == 2
