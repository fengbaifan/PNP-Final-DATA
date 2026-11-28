"""匹配表读方（expkit/match/match_table.py）：从 entity_matches.csv 的行里取某一轮的已确认配对。

匹配表由 cli_match 按 (system, run_id) 写出；规则层、事实保留评分、单盲池化读它时都经这里。
这里的用例只打模块的接口：给一张表的行和一轮的评测范围，断言取到哪些配对、什么情况下拒评。
"""
from __future__ import annotations

import pytest

from experiments.expkit.match import match_table

SCOPE = {"e1": {"entity_id": "e1"}, "e2": {"entity_id": "e2"}}
GOLD = {"g1": {"gold_id": "g1"}, "g2": {"gold_id": "g2"}}


def _pair(system: str, run_id: str, gold_id: str, sys_id: str, confirmed: str = "true") -> dict:
    """一行匹配表，列与 cli_match 写出的主表一致。"""
    return {"system": system, "run_id": run_id, "gold_id": gold_id, "sys_id": sys_id,
            "match_type": "exact", "tier": "tier1_exact", "confirmed": confirmed, "reason": "init"}


def test_takes_only_this_round_s_confirmed_pairs_that_reach_its_scope():
    table = [
        _pair("Onestep", "r1", "g1", "e1"),
        _pair("Onestep", "r1", "g2", "e2", confirmed=""),   # 本轮的候选，还没确认
        _pair("Onestep", "r2", "g2", "e2"),                 # 同一系统的另一轮
        _pair("Twostage", "r1", "g2", "e2"),                # 轮次编号相同的另一个系统
        _pair("Onestep", "r1", "g1", "e9"),                 # 已确认，但系统实体不在本轮评测范围内
        _pair("Onestep", "r1", "g7", "e1"),                 # 已确认，但金标编号不在金标实体表里
    ]
    got = match_table.confirmed_pairs_for_run(table, "Onestep", "r1", SCOPE, gold_entities=GOLD)
    assert [(m["gold_id"], m["sys_id"]) for m in got] == [("g1", "e1")]


def test_table_without_system_and_round_columns_feeds_the_round_whole():
    """早期单轮夹具的写法：没有 system / run_id 的值，整张表都算这一轮的。"""
    table = [_pair("", "", "g1", "e1"), _pair("", "", "g2", "e2", confirmed=""), _pair("", "", "g1", "e9")]
    got = match_table.confirmed_pairs_for_run(table, "Twostage", "r1", SCOPE, gold_entities=GOLD)
    assert [(m["gold_id"], m["sys_id"]) for m in got] == [("g1", "e1")]


def test_blank_system_or_round_in_a_scoped_table_is_not_a_wildcard():
    """带轮次列的表里混进一行没填 system / run_id 的：不能当成对所有轮次都有效的配对。"""
    table = [_pair("Onestep", "r1", "g1", "e1"), _pair("", "", "g2", "e2")]
    got = match_table.confirmed_pairs_for_run(table, "Onestep", "r1", SCOPE, gold_entities=GOLD)
    assert [(m["gold_id"], m["sys_id"]) for m in got] == [("g1", "e1")]


# ---------------- 拒评：这一轮有系统实体，却没有一条已确认配对落进评测范围 ----------------
# 三种情形都不许返回空列表照常评分——那会让这一轮的指标静默算成 0，看起来像系统的表现。

def test_refuses_a_round_the_table_has_no_rows_for():
    table = [_pair("Onestep", "r1", "g1", "e1")]
    with pytest.raises(ValueError, match="Onestep/r2") as excinfo:
        match_table.confirmed_pairs_for_run(table, "Onestep", "r2", SCOPE, gold_entities=GOLD)
    assert "cli_match" in str(excinfo.value)     # 指向补表的办法


def test_refuses_on_a_table_with_no_rows():
    """只有表头的空表（系统名拼错的匹配命令就会写出这种表）。"""
    with pytest.raises(ValueError, match="Onestep/r1"):
        match_table.confirmed_pairs_for_run([], "Onestep", "r1", SCOPE, gold_entities=GOLD)


def test_refuses_a_round_whose_rows_are_all_unconfirmed():
    table = [_pair("Onestep", "r1", "g1", "e1", confirmed=""),
             _pair("Onestep", "r1", "g2", "e2", confirmed="")]
    with pytest.raises(ValueError, match="Onestep/r1") as excinfo:
        match_table.confirmed_pairs_for_run(table, "Onestep", "r1", SCOPE, gold_entities=GOLD)
    assert "确认" in str(excinfo.value)          # 说清是还没确认，不是没生成


def test_refuses_when_confirmed_pairs_none_reach_the_round_s_scope():
    table = [_pair("Onestep", "r1", "g1", "e9")]  # 已确认，但 e9 不在这一轮的评测范围里
    with pytest.raises(ValueError, match="Onestep/r1"):
        match_table.confirmed_pairs_for_run(table, "Onestep", "r1", SCOPE, gold_entities=GOLD)


def test_round_with_nothing_in_scope_needs_no_pairs():
    """评测范围里一个系统实体都没有的轮次无从配对，不算缺配对。"""
    assert match_table.confirmed_pairs_for_run([], "Onestep", "r1", {}, gold_entities=GOLD) == []


def test_partition_gold_by_window_splits_multi_chapter_gold(tmp_path):
    wdir = tmp_path / "windows"
    wdir.mkdir()
    (wdir / "windows-ch7.csv").write_text("segment_id,chapter,source_file,line_start,line_end,text\n", encoding="utf-8")
    (wdir / "windows-ch15.csv").write_text("segment_id,chapter,source_file,line_start,line_end,text\n", encoding="utf-8")
    gold_ents = {
        "windows-ch7:G0040": {"gold_id": "windows-ch7:G0040", "canonical_name": "Rome", "type": "place"},
        "windows-ch15:G0016": {"gold_id": "windows-ch15:G0016", "canonical_name": "Rome", "type": "place"},
    }
    groups = match_table.partition_gold_by_window(gold_ents, wdir)
    assert groups is not None
    assert [(ch, list(g.keys())) for ch, g in groups] == [
        (7, ["windows-ch7:G0040"]),
        (15, ["windows-ch15:G0016"]),
    ]
    # 单章夹具不拆组，保持向后兼容
    assert match_table.partition_gold_by_window({"windows-ch7:G0040": gold_ents["windows-ch7:G0040"]}, wdir) is None
