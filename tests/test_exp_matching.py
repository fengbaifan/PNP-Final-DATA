import csv
import json

import pytest

from experiments.expkit.match import matching
class FakeClient:
    def __init__(self, content):
        self.content = content
        self.prompts = []
    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.prompts.append(messages[0]["content"])
        return self.content, {"prompt_tokens": 10, "completion_tokens": 5}
    def cost_row(self, usage, system, run_id, stage, seconds):
        return {"system": system, "run_id": run_id, "stage": stage,
                "tokens_in": usage["prompt_tokens"],
                "tokens_out": usage["completion_tokens"], "calls": 1,
                "usd": 0.0, "seconds": seconds}


GOLD = {"g1": {"name": "Guercino", "type": "person"}, "g2": {"name": "X", "type": "work"}}
SYS = {"s1": {"name": "Guercino (Centesino)", "type": "person"}, "s2": {"name": "Y", "type": "work"}}


def test_propose_matches_parses_and_validates():
    fc = FakeClient(json.dumps([{"gold_id": "g1", "sys_id": "s1",
                                 "match_type": "exact", "confidence": 0.95,
                                 "reason": "同一画家"}]))
    pairs = matching.propose_matches(GOLD, SYS, fc, run_id="r1")
    assert pairs == [{"gold_id": "g1", "sys_id": "s1", "match_type": "exact",
                      "confidence": 0.95, "reason": "同一画家"}]


def test_propose_matches_drops_unknown_ids():
    fc = FakeClient(json.dumps([
        {"gold_id": "gX", "sys_id": "s1", "match_type": "exact", "confidence": 0.9, "reason": ""},
        {"gold_id": "g1", "sys_id": "sY", "match_type": "exact", "confidence": 0.9, "reason": ""},
        {"gold_id": "g1", "sys_id": "s1", "match_type": "bad-type", "confidence": 0.9, "reason": ""},
    ]))
    pairs = matching.propose_matches(GOLD, SYS, fc, run_id="r1")
    assert pairs == []                       # 未知 id 与非法 match_type 均丢弃


def test_propose_matches_size_guard():
    big_gold = {f"g{i}": {"name": f"E{i}", "type": "person"} for i in range(250)}
    fc = FakeClient("[]")
    with pytest.raises(ValueError, match="分批"):
        matching.propose_matches(big_gold, SYS, fc, run_id="r1", batch=200)


def test_write_match_draft_queues_ambiguous(tmp_path):
    pairs = [
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.95, "reason": ""},
        {"gold_id": "g2", "sys_id": "s2", "match_type": "partial", "confidence": 0.5, "reason": ""},
        {"gold_id": "g1", "sys_id": "s2", "match_type": "exact", "confidence": 0.9, "reason": ""},
    ]
    draft, n_queue = matching.write_match_draft(pairs, tmp_path / "em.csv",
                                                tmp_path / "amb.csv", threshold=0.8)
    rows = list(csv.DictReader(open(tmp_path / "em.csv", encoding="utf-8-sig")))
    assert all(r["confirmed"] == "" for r in rows)          # 全部留人工确认
    assert n_queue == 2                                      # 低置信 + 多配对落败
    amb = list(csv.DictReader(open(tmp_path / "amb.csv", encoding="utf-8-sig")))
    assert {a["reason_code"] for a in amb} == {"low_confidence", "multi_match"}


def test_scan_duplicate_endpoints():
    gold_rels = [{"id": "r1", "subj": "a", "obj": "b", "pred": "created_by"},
                 {"id": "r2", "subj": "a", "obj": "b", "pred": "cites"},
                 {"id": "r3", "subj": "a", "obj": "c", "pred": "cites"}]
    dups = matching.scan_duplicate_endpoints(gold_rels)
    assert dups == [{"endpoint": ("a", "b"), "relation_ids": ["r1", "r2"]}]


def test_propose_matches_batches_gold_keeps_sys_full():
    # 批量路径锁：金标 250/batch 100 → 3 次调用；每提示全量注入 SYS 表；
    # 金标切片互斥、边界正确（250 = 100+100+50）。
    big_gold = {f"g{i}": {"name": f"E{i}", "type": "person"} for i in range(250)}
    fc = FakeClient("[]")
    pairs = matching.propose_matches(big_gold, SYS, fc, run_id="r1", batch=100)
    assert pairs == []
    assert len(fc.prompts) == 3                             # ⌈250/100⌉ 次调用
    for p in fc.prompts:                                    # SYS 全量注入每批
        assert "s1 | Guercino (Centesino) (person)" in p
        assert "s2 | Y (work)" in p
    assert "g0 | E0 (person)" in fc.prompts[0]
    assert "g99 | E99 (person)" in fc.prompts[0]
    assert "g100 | E100 (person)" not in fc.prompts[0]      # 批1 到 g99 截止
    assert "g100 | E100 (person)" in fc.prompts[1]
    assert "g199 | E199 (person)" in fc.prompts[1]
    assert "g199 | E199 (person)" not in fc.prompts[2]      # 批3 自 g200 起
    assert "g249 | E249 (person)" in fc.prompts[2]


def test_propose_matches_cost_rows_per_call():
    # cost 行锁：行数=调用数，system/stage 恒 "match"（FakeClient 回显实参）。
    big_gold = {f"g{i}": {"name": f"E{i}", "type": "person"} for i in range(250)}
    fc = FakeClient("[]")
    costs = []
    matching.propose_matches(big_gold, SYS, fc, run_id="r1", batch=150,
                             cost_rows_out=costs)
    assert len(costs) == 2                                  # ⌈250/150⌉ 次调用
    assert all(r["system"] == "match" and r["stage"] == "match" for r in costs)
    assert {r["run_id"] for r in costs} == {"r1"}


def test_write_match_draft_gold_side_adjudicates_first(tmp_path):
    # 裁决序锁：g1 侧先裁——g1↔s2 出局后，s2 侧仅剩 g3↔s2，不得再判
    # multi_match（出局者不参与另一侧竞争），0.85 ≥ 阈值故干净留主表。
    pairs = [
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.95, "reason": ""},
        {"gold_id": "g1", "sys_id": "s2", "match_type": "exact", "confidence": 0.9, "reason": ""},
        {"gold_id": "g3", "sys_id": "s2", "match_type": "partial", "confidence": 0.85, "reason": ""},
    ]
    rows, n_queue = matching.write_match_draft(pairs, tmp_path / "em.csv",
                                               tmp_path / "amb.csv")
    assert {(r["gold_id"], r["sys_id"]) for r in rows} == {("g1", "s1"), ("g3", "s2")}
    assert n_queue == 1
    amb = list(csv.DictReader(open(tmp_path / "amb.csv", encoding="utf-8-sig")))
    assert [(a["gold_id"], a["sys_id"], a["reason_code"]) for a in amb] \
        == [("g1", "s2", "multi_match")]


def test_write_match_draft_tie_first_seen_wins(tmp_path):
    # 平局锁：同 gold 侧 confidence 并列 0.9——首见 (g1,s1) 胜出留主表，
    # 后见 (g1,s2) 落败入队（非按出现顺序外的任何排序）。
    pairs = [
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.9, "reason": "first"},
        {"gold_id": "g1", "sys_id": "s2", "match_type": "exact", "confidence": 0.9, "reason": "second"},
    ]
    rows, n_queue = matching.write_match_draft(pairs, tmp_path / "em.csv",
                                               tmp_path / "amb.csv")
    assert len(rows) == 1 and rows[0]["reason"] == "first"
    assert n_queue == 1
    amb = list(csv.DictReader(open(tmp_path / "amb.csv", encoding="utf-8-sig")))
    assert (amb[0]["gold_id"], amb[0]["sys_id"]) == ("g1", "s2")


def test_propose_matches_drops_noise_and_counts():
    # 丢弃口径锁：N 条提议 = pairs + 丢弃——未知 id、重复 (g,s)（首见胜出，
    # 即便后见置信更高）、NaN confidence 均丢弃并计入 dropped_out。
    raw = [
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.9, "reason": "ok"},
        {"gold_id": "gX", "sys_id": "s1", "match_type": "exact", "confidence": 0.9, "reason": ""},
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.99, "reason": "dup"},
        {"gold_id": "g2", "sys_id": "s2", "match_type": "partial", "confidence": float("nan"), "reason": ""},
    ]
    fc = FakeClient(json.dumps(raw))
    dropped = []
    pairs = matching.propose_matches(GOLD, SYS, fc, run_id="r1", dropped_out=dropped)
    assert pairs == [{"gold_id": "g1", "sys_id": "s1", "match_type": "exact",
                      "confidence": 0.9, "reason": "ok"}]   # 重复 (g,s) 首见胜出
    assert dropped == [3]                                   # LLM 提议 4 条、3 条丢弃
