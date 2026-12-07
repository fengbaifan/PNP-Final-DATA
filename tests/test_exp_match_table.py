"""匹配表读方（experiments/expkit/match/match_table.py）：从 entity_matches.csv 的行里取某一轮、某一章的已确认配对，以及金标实体按章分组。

匹配表由 cli_match 按轨道、系统、轮次、章写出；规则层、事实保留评分、统计制表、单盲池化读它时都经这里。
这里的用例只打模块的接口：给一张表的行和一轮的评测范围，断言取到哪些配对、什么情况下拒评。
"""
from __future__ import annotations

import pytest
from gold_fixture import write_gold

from experiments.expkit.gold import load_gold
from experiments.expkit.match import match_table

SCOPE = {"x1": {"entity_id": "x1"}, "x2": {"entity_id": "x2"}}
GOLD = {"c7-01:e1": {"id": "c7-01:e1"}, "c7-01:e2": {"id": "c7-01:e2"}}


def _pair(system: str, run_id: str, gold_id: str, sys_id: str, *, confirmed: bool = True, chapter: int = 7, track: str = "") -> dict:
    """一行匹配表，列与 cli_match 写出的主表一致（读入后 chapter 是整数、confirmed 是布尔）。"""
    return {"track": track, "system": system, "run_id": run_id, "chapter": chapter, "gold_id": gold_id, "sys_id": sys_id,
            "match_type": "exact", "tier": "tier1_exact", "confirmed": confirmed, "reason": "init"}


def test_takes_only_this_round_s_confirmed_pairs_that_reach_its_scope():
    table = [
        _pair("Onestep", "r1", "c7-01:e1", "x1"),
        _pair("Onestep", "r1", "c7-01:e2", "x2", confirmed=False),   # 本轮的候选，还没确认
        _pair("Onestep", "r2", "c7-01:e2", "x2"),                    # 同一系统的另一轮
        _pair("Twostage", "r1", "c7-01:e2", "x2"),                   # 轮次编号相同的另一个系统
        _pair("Onestep", "r1", "c7-01:e1", "x9"),                    # 已确认，但系统实体不在本轮评测范围内
        _pair("Onestep", "r1", "c7-01:e7", "x1"),                    # 已确认，但金标编号不在金标实体表里
    ]
    got = match_table.confirmed_pairs_for_run(table, "Onestep", "r1", SCOPE, gold_entities=GOLD)
    assert [(m["gold_id"], m["sys_id"]) for m in got] == [("c7-01:e1", "x1")]


def test_confirmed_pairs_are_taken_per_chapter_and_track():
    """跨章的簇在两章各配到一个不同的系统实体；两条模型轨各自取各自的行。"""
    table = [
        _pair("Ours-Full", "r1", "c7-01:e1", "x1", chapter=7, track="deepseek"),
        _pair("Ours-Full", "r1", "c7-01:e1", "x9", chapter=15, track="deepseek"),
        _pair("Ours-Full", "r1", "c7-01:e1", "x7", chapter=7, track="glm"),
    ]
    by_chapter = {
        chapter: [(m["gold_id"], m["sys_id"]) for m in match_table.confirmed_pairs_for_run(
            table, "Ours-Full", "r1", {"x1": {}, "x9": {}, "x7": {}}, track="deepseek", gold_entities=GOLD, chapter=chapter)]
        for chapter in (7, 15)
    }
    assert by_chapter == {7: [("c7-01:e1", "x1")], 15: [("c7-01:e1", "x9")]}
    everything = match_table.confirmed_pairs_for_run(table, "Ours-Full", "r1", {"x1": {}, "x9": {}}, track="deepseek", gold_entities=GOLD)
    assert [m["sys_id"] for m in everything] == ["x1", "x9"]        # 不指明章就取这一轮全部章的


# ---------------- 拒评：这一轮有系统实体，却没有一条已确认配对落进评测范围 ----------------
# 三种情形都不许返回空列表照常评分——那会让这一轮的指标静默算成 0，看起来像系统的表现。

def test_refuses_a_round_the_table_has_no_rows_for():
    table = [_pair("Onestep", "r1", "c7-01:e1", "x1")]
    with pytest.raises(ValueError, match="Onestep/r2") as excinfo:
        match_table.confirmed_pairs_for_run(table, "Onestep", "r2", SCOPE, gold_entities=GOLD)
    assert "cli_match" in str(excinfo.value)     # 指向补表的办法


def test_refuses_on_a_table_with_no_rows():
    """只有表头的空表（系统名拼错的匹配命令就会写出这种表）。"""
    with pytest.raises(ValueError, match="Onestep/r1"):
        match_table.confirmed_pairs_for_run([], "Onestep", "r1", SCOPE, gold_entities=GOLD)


def test_refuses_a_round_whose_rows_are_all_unconfirmed():
    table = [_pair("Onestep", "r1", "c7-01:e1", "x1", confirmed=False),
             _pair("Onestep", "r1", "c7-01:e2", "x2", confirmed=False)]
    with pytest.raises(ValueError, match="Onestep/r1") as excinfo:
        match_table.confirmed_pairs_for_run(table, "Onestep", "r1", SCOPE, gold_entities=GOLD)
    assert "确认" in str(excinfo.value)          # 说清是还没确认，不是没生成


def test_refuses_when_confirmed_pairs_none_reach_the_round_s_scope():
    table = [_pair("Onestep", "r1", "c7-01:e1", "x9")]  # 已确认，但 x9 不在这一轮的评测范围里
    with pytest.raises(ValueError, match="Onestep/r1"):
        match_table.confirmed_pairs_for_run(table, "Onestep", "r1", SCOPE, gold_entities=GOLD)


def test_no_confirmed_pair_in_a_chapter_is_refused_by_name():
    table = [_pair("Onestep", "r1", "c7-01:e1", "x1", chapter=7)]
    with pytest.raises(ValueError, match="Onestep/r1.*第 15 章"):
        match_table.confirmed_pairs_for_run(table, "Onestep", "r1", SCOPE, gold_entities=GOLD, chapter=15)
    assert match_table.confirmed_pairs_for_run(                         # 逐章分组时由外层汇总核验，单章可以先放行
        table, "Onestep", "r1", SCOPE, gold_entities=GOLD, chapter=15, allow_empty_landed=True) == []


def test_round_with_nothing_in_scope_needs_no_pairs():
    """评测范围里一个系统实体都没有的轮次无从配对，不算缺配对。"""
    assert match_table.confirmed_pairs_for_run([], "Onestep", "r1", {}, gold_entities=GOLD) == []


def test_chapter_groups_put_a_cross_chapter_cluster_in_both_chapters(tmp_path):
    groups = match_table.chapter_groups(load_gold(write_gold(tmp_path / "g")))
    assert [(chapter, list(entities)) for chapter, entities in groups] == [
        (7, ["c7-01:e1", "c7-01:e2", "c7-01:e3", "c7-01:e4", "c7-01:e5", "c7-02:e1", "c7-02:e2"]),
        (15, ["c7-01:e1"]),
    ]
