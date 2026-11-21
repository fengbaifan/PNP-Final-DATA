import csv
import json
import re
import time
from pathlib import Path

import pytest

from experiments.expkit.synth import preannotate as pa
class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies); self.calls = []
    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.calls.append(messages[-1]["content"])   # 重试时末条=错误反馈
        return self.replies.pop(0), {"prompt_tokens": 1, "completion_tokens": 1}
    def cost_row(self, usage, **kw):
        return {"usd": 0.0, "tokens_in": 1, "tokens_out": 1, "calls": 1, **kw}


class ThreadedFakeClient:
    """按提示词内容选答复的假客户端：并发下答复与行绑定（不依赖出队顺
    序）；sleep 随行/段号反向变化——早提交的行睡得最久、最后完成，乱序
    完成是构造出的刺激而非调度抖动；done_ids 记录完成序（无 id 记 0）。
    cost_row 如实回显 usage。"""

    def __init__(self, reply_for, fail_substrings=()):
        self.reply_for = reply_for
        self.fail_substrings = tuple(fail_substrings)
        self.calls = []
        self.done_ids = []

    def chat(self, messages, temperature=0.0, max_tokens=None):
        prompt = messages[-1]["content"]
        self.calls.append(prompt)
        m = _ROW_ID_RE.search(prompt) or _SEG_ID_RE.search(prompt)
        idx = int(m.group(1)) if m else len(prompt) % 7
        time.sleep(0.002 * max(1, 7 - idx))     # 行号小→睡得久：早行后完成
        self.done_ids.append(int(m.group(1)) if m else 0)
        for sub in self.fail_substrings:
            if sub in prompt:
                raise RuntimeError(f"boom: {sub}")
        return self.reply_for(prompt), {"prompt_tokens": 1, "completion_tokens": 1}

    def cost_row(self, usage, **kw):
        return {"usd": 0.0, "tokens_in": usage.get("prompt_tokens", 0),
                "tokens_out": usage.get("completion_tokens", 0), "calls": 1, **kw}


_ROW_ID_RE = re.compile(r'"relation_id": "r(\d+)"')
_SEG_ID_RE = re.compile(r"segment (\d+)")      # extract 窗口提示词内的段号
_VERDICTS = ("accept", "fix", "reject")        # configs/preannotate.json relations.verdict
_DIRS = ("", "->")                              # relations.corrected_direction 合法值


def _audit_sheet_csv(tmp_path, n=6):
    pkt = tmp_path / "relations.csv"
    rows = "\n".join(f"r{i},units/x{i},ok" for i in range(1, n + 1))
    pkt.write_text(f"relation_id,subject_ku_id,endpoints_ok\n{rows}\n", encoding="utf-8")
    return pkt


def _audit_reply(prompt):
    """行间答复必须全不相同且逐字段合法：audit_note 等自由文本字段合法值
    只有 ""（preannotate.json），填非空会触发重试；用 verdict（周期 3）×
    corrected_direction（周期 2）组合出 6 行互不相同的合法答复。"""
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


def test_chat_until_ok_accumulates_usage_across_attempts():
    """usage 跨尝试累加（spec §2.4）：后端每次调用都计费，只记末次会少报。"""
    good = json.dumps({"values": {"verdict": "accept"}})
    c = FakeClient(["不是JSON", good])          # 第一次解析失败 → 带反馈重试一次
    accepted, problems, usage, _ = pa._chat_until_ok(
        c, "p", lambda o: ([], o), retries=1)
    assert problems is None and accepted == {"values": {"verdict": "accept"}}
    assert usage == {"prompt_tokens": 2, "completion_tokens": 2}


def test_progress_log_roundtrip_and_bad_tail(tmp_path):
    """断点日志：追加落盘、载入跳过、崩溃半行容忍（spec §2.3，
    含多字节字符中间截断的尾行）。"""
    p = tmp_path / "x.progress.jsonl"
    log = pa._ProgressLog(p)
    log.record("0", {"a": 1}, None, {"prompt_tokens": 1, "completion_tokens": 2}, 1.23)
    with open(p, "a", encoding="utf-8") as fh:
        fh.write('{"key": "1", "accep')          # 模拟崩溃瞬间的半行
    log2 = pa._ProgressLog(p)
    assert set(log2.done) == {"0"}               # 坏尾行被忽略
    assert log2.done["0"]["accepted"] == {"a": 1}
    log2.record("1", None, ["x"], {}, 0.1)
    assert set(pa._ProgressLog(p).done) == {"0", "1"}
    with open(p, "ab") as fh:                    # 崩溃截断在多字节字符中间：
        fh.write('{"key": "2", "note": 中'.encode("utf-8")[:-1])  # 半个「中」
    log3 = pa._ProgressLog(p)                    # 载入不得抛 UnicodeDecodeError
    assert set(log3.done) == {"0", "1"}
    log3.record("2", None, None, {}, 0.0)
    assert set(pa._ProgressLog(p).done) == {"0", "1", "2"}


def test_fill_audit_parallel_equals_serial(tmp_path):
    """并发 ≡ 串行（spec §2.2）：乱序完成下产物行序与内容逐字节一致。"""
    sheet = _audit_sheet_csv(tmp_path)
    c1 = ThreadedFakeClient(_audit_reply)
    pa.fill_audit(sheet, "relations", c1, tmp_path / "ser" / "relations.csv",
                  concurrency=1)
    c2 = ThreadedFakeClient(_audit_reply)
    pa.fill_audit(sheet, "relations", c2, tmp_path / "par" / "relations.csv",
                  concurrency=4)
    assert (tmp_path / "ser" / "relations.csv").read_bytes() \
        == (tmp_path / "par" / "relations.csv").read_bytes()
    assert len(c1.calls) == len(c2.calls) == 6
    assert c2.done_ids != sorted(c2.done_ids)   # 乱序完成刺激确实生效（非抖动）
    prog = [json.loads(l) for l in
            open(tmp_path / "par" / "relations.progress.jsonl", encoding="utf-8")]
    assert {r["key"] for r in prog} == {str(i) for i in range(6)}


def test_fill_audit_resume_after_crash(tmp_path):
    """断点续跑（spec §2.3）：崩溃 → 重跑同命令只补失败行。键=0 起行号，
    r3 即索引 2。"""
    sheet = _audit_sheet_csv(tmp_path)
    out = tmp_path / "draft" / "relations.csv"
    c1 = ThreadedFakeClient(_audit_reply,
                            fail_substrings=('"relation_id": "r3"',))
    with pytest.raises(RuntimeError):
        pa.fill_audit(sheet, "relations", c1, out, concurrency=3)
    assert not out.exists()                     # 首轮中止：产物未写
    recs = [json.loads(l) for l in
            open(out.parent / "relations.progress.jsonl", encoding="utf-8")]
    assert len(recs) == 5 and "2" not in {r["key"] for r in recs}
    c2 = ThreadedFakeClient(_audit_reply)
    pa.fill_audit(sheet, "relations", c2, out, concurrency=3)      # 续跑
    rows = list(csv.DictReader(open(out, encoding="utf-8-sig")))
    assert [r["verdict"] for r in rows] == [_VERDICTS[i % 3] for i in range(1, 7)]
    assert len(c2.calls) == 1                   # 只补了失败行（r3），零重复调用


def test_cost_jsonl_no_interleave_under_threads(tmp_path):
    """cost 追加加锁（spec §2.4）：并发下逐行可解析、行数正确。"""
    sheet = _audit_sheet_csv(tmp_path, n=8)
    out = tmp_path / "d" / "relations.csv"
    pa.fill_audit(sheet, "relations", ThreadedFakeClient(_audit_reply),
                  out, concurrency=8)
    lines = (out.parent / "cost.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 8
    for line in lines:
        json.loads(line)


def test_chat_until_ok_exhausted_exit_accumulates_usage():
    """重试耗尽出口同样累加 usage（Task 1 质量审查建议补的保险）。"""
    c = FakeClient(["不是JSON", "还是不是"])
    accepted, problems, usage, _ = pa._chat_until_ok(
        c, "p", lambda o: ([], o), retries=1)
    assert accepted is None and problems is not None
    assert usage == {"prompt_tokens": 2, "completion_tokens": 2}


def _windows_csv(tmp_path, n=6):
    window = tmp_path / "p.csv"
    segs = "\n".join(f's{i},"Guercino segment {i}."' for i in range(1, n + 1))
    window.write_text(f"segment_id,text\n{segs}\n", encoding="utf-8")
    return window


def _extract_reply(prompt):
    i = re.search(r"segment (\d+)", prompt).group(1)
    return json.dumps({"mentions": [
        {"text": f"Guercino{i}", "type": "person", "entity_group": "E1",
         "span": "L1-L1"}],
        "statements": [{"text": f"painted {i}", "subj": "E1", "obj": "prolific",
                        "pred": "unmapped", "pred_free": f"was prolific {i}",
                        "qualifiers": {}, "span": "L1-L1"}]})


def test_extract_windows_parallel_equals_serial(tmp_path):
    """并发 ≡ 串行（spec §2.2）：三产物逐字节一致。"""
    window = _windows_csv(tmp_path)
    pa.extract_windows(window, ThreadedFakeClient(_extract_reply),
                       tmp_path / "ser", concurrency=1)
    c_par = ThreadedFakeClient(_extract_reply)
    pa.extract_windows(window, c_par, tmp_path / "par", concurrency=4)
    assert c_par.done_ids != sorted(c_par.done_ids)   # 乱序完成自证
    for name in ("mentions.csv", "statements.csv", "_meta.json"):
        assert (tmp_path / "ser" / name).read_bytes() \
            == (tmp_path / "par" / name).read_bytes()


def test_extract_windows_resume_after_crash(tmp_path):
    """断点续跑（spec §2.3）：失败段不落盘，重跑只补该段。"""
    window = _windows_csv(tmp_path)
    out = tmp_path / "out"
    c1 = ThreadedFakeClient(_extract_reply, fail_substrings=("segment 3",))
    with pytest.raises(RuntimeError):
        pa.extract_windows(window, c1, out, concurrency=3)
    recs = [json.loads(l) for l in open(out / "_progress.jsonl", encoding="utf-8")]
    assert {r["key"] for r in recs} == {"s1", "s2", "s4", "s5", "s6"}
    c2 = ThreadedFakeClient(_extract_reply)
    pa.extract_windows(window, c2, out, concurrency=3)
    mrows = list(csv.DictReader(open(out / "mentions.csv", encoding="utf-8-sig")))
    assert [r["mention_text"] for r in mrows] == [f"Guercino{i}" for i in range(1, 7)]
    assert len(c2.calls) == 1
    c3 = ThreadedFakeClient(_extract_reply)     # 续跑 ≡ 一次跑通
    pa.extract_windows(window, c3, tmp_path / "fresh", concurrency=3)
    for name in ("mentions.csv", "statements.csv", "_meta.json"):
        assert (out / name).read_bytes() == (tmp_path / "fresh" / name).read_bytes()


def test_extract_windows_records_cost_before_parse_error(tmp_path):
    """解析重试用尽：先记账再抛（spec §2.4）——末次尝试已计费不得漏记。
    用 ThreadedFakeClient（cost_row 如实回显 usage；既有 FakeClient 的
    cost_row 钉死 tokens=1，断言不了累加值）。"""
    window = tmp_path / "p.csv"
    window.write_text('segment_id,text\ns1,"Guercino painted."\n', encoding="utf-8")
    c = ThreadedFakeClient(lambda p: "不是JSON")   # 两次不可解析 → 重试耗尽
    with pytest.raises(ValueError):
        pa.extract_windows(window, c, tmp_path / "out")
    lines = (tmp_path / "out" / "cost.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["tokens_in"] == 2                # 两次尝试 usage 已累加
