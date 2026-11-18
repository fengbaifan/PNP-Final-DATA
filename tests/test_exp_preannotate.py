import csv
import json
from pathlib import Path

from experiments.expkit.synth import preannotate as pa
class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies); self.calls = []
    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.calls.append(messages[0]["content"])
        return self.replies.pop(0), {"prompt_tokens": 1, "completion_tokens": 1}
    def cost_row(self, usage, **kw):
        return {"usd": 0.0, "tokens_in": 1, "tokens_out": 1, "calls": 1, **kw}


def test_fill_audit_validates_enums(tmp_path):
    pkt = tmp_path / "G-REL.csv"
    pkt.write_text("relation_id,subject_ku_id,endpoints_ok\nr1,units/x,ok\n", encoding="utf-8")
    good = json.dumps({"values": {"endpoints_ok": "ok", "predicate_ok": "ok",
        "direction_ok": "ok", "corrected_direction": "", "qualifiers_ok": "na",
        "evidence_ok": "ok", "verdict": "accept", "audit_note": ""}})
    bad_then_good = json.dumps({"values": {"endpoints_ok": "MAYBE"}})
    c = FakeClient([bad_then_good, good])   # 第一次非法 → 带错误重试一次
    out = pa.fill_audit(pkt, layer="G-REL", client=c, out_csv=tmp_path / "a.csv")
    rows = list(csv.DictReader(open(out, encoding="utf-8-sig")))
    assert rows[0]["verdict"] == "accept"


def test_extract_windows(tmp_path):
    window = tmp_path / "p.csv"
    window.write_text("segment_id,text\nchp-7:a:l1-3,\"Guercino painted for Barberini.\"\n",
                      encoding="utf-8")
    reply = json.dumps({"mentions": [{"text": "Guercino", "type": "person",
        "entity_group": "", "span": "L1-L1"}, {"text": "Barberini", "type": "family",
        "entity_group": "", "span": "L1-L1"}],
        "statements": [{"text": "Guercino painted for Barberini.", "qualifiers": "",
                        "span": "L1-L1"}],
        "relations": [{"subj": "Guercino", "predicate": "commissioned_by",
                       "obj": "Barberini", "span": "L1-L1"}]})
    out = pa.extract_windows(window, client=FakeClient([reply]), out_dir=tmp_path)
    with open(out / "G-ENT-windows-extracted.csv", encoding="utf-8-sig") as fh:
        dr = csv.DictReader(fh)
        ent = list(dr)
        assert dr.fieldnames == ["segment_id", "mention_text", "mention_type",
                                 "entity_group", "span"]
    assert len(ent) == 2 and ent[0]["segment_id"] == "chp-7:a:l1-3"
    with open(out / "G-REL-windows-extracted.csv", encoding="utf-8-sig") as fh:
        dr2 = csv.DictReader(fh)
        rel = list(dr2)
        assert dr2.fieldnames == ["segment_id", "subj", "predicate", "obj", "span"]
    assert rel[0]["predicate"] == "commissioned_by"
