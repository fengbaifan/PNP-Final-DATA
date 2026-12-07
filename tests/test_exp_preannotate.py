import csv
import json
import re
import time

import pytest

# E2 审计行预裁决与它共用的批量调用件；候选生成的抽取步骤另有测试（test_exp_candidate_extract.py）
from experiments.expkit.audit import preannotate as ap
from experiments.expkit.runtime import batch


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
        m = _ROW_ID_RE.search(prompt)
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
