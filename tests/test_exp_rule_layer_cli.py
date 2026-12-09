"""规则层评分入口（experiments/scoring/rule_layer.py）：金标目录（两张 JSONL 加匹配表）× 运行目录 → rule_layer.json。

金标用 gold_fixture 的造法：一页短文、两个人物实体、一件作品。系统运行目录是评测装置约定的那几张表。
这里的用例经子进程跑命令行，断言产出与报错。
"""
import csv
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from gold_fixture import make_entity, make_page, make_statement, write_custom_gold

from experiments.expkit.gold import load_gold
from experiments.expkit.match.predicates import load_vocabulary


def _write(p: Path, header, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=header)
        w.writeheader(); w.writerows(rows)


def _write_run(run: Path, cost_system: str = "Ours-Full", source_span: str = "L1",
               relations=None, qualifiers=None) -> None:
    _write(run / "entities.csv", ["entity_id", "name", "type"],
           [{"entity_id": "s1", "name": "Guercino", "type": "person"},
            {"entity_id": "s2", "name": "Altarpiece", "type": "work"}])
    _write(run / "relations.csv",
           ["relation_id", "subject_id", "object_id", "predicate", "direction", "origin"],
           relations if relations is not None else [
               {"relation_id": "sr1", "subject_id": "s1", "object_id": "s2",
                "predicate": "created_by", "direction": "->", "origin": "book"}])
    _write(run / "qualifiers.csv", ["relation_id", "qual_key", "qual_value"],
           qualifiers if qualifiers is not None else [{"relation_id": "sr1", "qual_key": "time", "qual_value": "1665"}])
    # source_file 用纯相对名（make_resolver 拒绝带 : 的路径），与 _write_sources 的 a.md 对齐
    _write(run / "evidence.csv", ["item_id", "source_file", "source_span"],
           [{"item_id": "sr1", "source_file": "a.md", "source_span": source_span}])
    (run / "cost.jsonl").write_text(json.dumps(
        {"system": cost_system, "run_id": "r1", "stage": "S2", "tokens_in": 1,
         "tokens_out": 1, "calls": 1, "usd": 0.01, "seconds": 1}) + "\n", encoding="utf-8")


PAGE = make_page("c7-01", "Guercino painted the altarpiece.")
GUERCINO = make_entity(PAGE, 1, "Guercino", "person", ["Guercino"])
ALTARPIECE = make_entity(PAGE, 2, "Altarpiece", "work", ["altarpiece"])
CREATED = make_statement(PAGE, 1, GUERCINO["id"], "created_by", ALTARPIECE["id"], "painted the altarpiece")


def _pair(gold_id, sys_id, *, system="Ours-Full", run_id="r1", chapter=7, confirmed=True):
    """一行匹配表：这些用例的运行目录都在 glm/ 这一条模型轨下，所以轨道是 glm。"""
    return {"track": "glm", "system": system, "run_id": run_id, "chapter": chapter, "gold_id": gold_id, "sys_id": sys_id,
            "match_type": "exact", "tier": "tier1_exact", "confirmed": confirmed, "reason": "init"}


def _write_gold(gold: Path, *, statements=None, matches=None) -> Path:
    return write_custom_gold(
        gold, [GUERCINO, ALTARPIECE], [CREATED] if statements is None else statements,
        matches=matches if matches is not None else [_pair(GUERCINO["id"], "s1"), _pair(ALTARPIECE["id"], "s2")])


def _write_sources(sources: Path) -> None:
    sources.mkdir(parents=True, exist_ok=True)
    (sources / "a.md").write_text(
        "Guercino painted the altarpiece.\nClement XI commissioned the medallion.\n",
        encoding="utf-8")


def _run_cli(tmp_path: Path, gold: Path, sources: Path | None = None, windows: Path | None = None,
             predicates: Path | None = None):
    out = tmp_path / "scores" / "fixture"
    # 子进程 stderr 编码钉死为 UTF-8（避免宿主 locale 如 GBK 下中文报错信息乱码），父进程同口径解码
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    cmd = [sys.executable, "-m", "experiments.scoring.rule_layer",
           "--runs", str(tmp_path / "glm"), "--gold", str(gold), "--out", str(out)]
    if sources is not None:
        cmd += ["--sources", str(sources)]
    if windows is not None:
        cmd += ["--windows", str(windows)]
    if predicates is not None:
        cmd += ["--predicates", str(predicates)]
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", env=env)
    return r, out


def _block(out: Path, system="Ours-Full", run="r1"):
    return json.loads((out / "rule_layer.json").read_text(encoding="utf-8"))[system][run]


def test_rule_layer_end_to_end(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1")
    gold = _write_gold(tmp_path / "gold" / "fixture")
    r, out = _run_cli(tmp_path, gold)
    assert r.returncode == 0, r.stderr
    block = _block(out)
    assert block["entity"]["tp"] == 2          # 两端点都有映射与类型
    assert block["relation"]["strict"]["tp"] == 1 and block["relation"]["endpoint_pair"]["tp"] == 1
    assert block["cost"]["usd"] == 0.01
    assert "qualification" not in block          # 金标没有限定：不写貌似真实的占位值
    assert "evidence_localization" not in block  # 未传 --sources：span_resolver=None（桩），不写
    # 给人看的是实体表与关系表；逐项指标的机器可读结果只在 rule_layer.json，不再另出一份原始转储
    assert (out / "entities_e1.md").is_file() and (out / "relations_d2.md").is_file()
    assert not (out / "summary.md").exists()


def test_rule_layer_sources_localizes_evidence(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1")
    gold = _write_gold(tmp_path / "gold" / "fixture")
    sources = tmp_path / "sources"
    _write_sources(sources)
    r, out = _run_cli(tmp_path, gold, sources=sources)
    assert r.returncode == 0, r.stderr
    loc = _block(out)["evidence_localization"]
    assert loc["localized"] == 1 and loc["total"] == 1  # 真实解析器：a.md L1 可解析
    assert loc["rate"] == 1.0


def test_rule_layer_sources_unresolvable_span_rate_zero(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1", source_span="无行号")
    gold = _write_gold(tmp_path / "gold" / "fixture")
    sources = tmp_path / "sources"
    _write_sources(sources)
    r, out = _run_cli(tmp_path, gold, sources=sources)
    assert r.returncode == 0, r.stderr
    loc = _block(out)["evidence_localization"]
    assert loc["localized"] == 0 and loc["total"] == 1
    assert loc["rate"] == 0.0  # 真实解析器下跨度不可解析的合法 0（键仍输出）


def test_rule_layer_sources_dir_must_exist(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1")
    gold = _write_gold(tmp_path / "gold" / "fixture")
    r, _ = _run_cli(tmp_path, gold, sources=tmp_path / "no-such-dir")
    assert r.returncode != 0        # 错路径不许静默降级成 rate 0.0
    assert "不存在" in r.stderr


def test_rule_layer_keeps_every_run(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1")
    _write_run(tmp_path / "glm" / "Ours-Full" / "r2")
    gold = _write_gold(tmp_path / "gold" / "fixture", matches=[
        _pair(GUERCINO["id"], "s1"), _pair(ALTARPIECE["id"], "s2"),
        _pair(GUERCINO["id"], "s1", run_id="r2"), _pair(ALTARPIECE["id"], "s2", run_id="r2")])
    r, out = _run_cli(tmp_path, gold)
    assert r.returncode == 0, r.stderr
    assert _block(out, run="r1")["entity"]["tp"] == 2
    assert _block(out, run="r2")["entity"]["tp"] == 2   # 钉住不做 last-run-wins


def test_rule_layer_cost_system_mismatch_rejected(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1", cost_system="WRONG")
    gold = _write_gold(tmp_path / "gold" / "fixture")
    r, _ = _run_cli(tmp_path, gold)
    assert r.returncode != 0
    assert "不一致" in r.stderr


def test_rule_layer_missing_entities_rejected(tmp_path):
    run = tmp_path / "glm" / "Ours-Full" / "r1"
    _write_run(run)
    (run / "entities.csv").unlink()
    gold = _write_gold(tmp_path / "gold" / "fixture")
    r, _ = _run_cli(tmp_path, gold)
    assert r.returncode != 0
    assert "entities.csv" in r.stderr


def test_rule_layer_missing_entity_matches_rejected(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1")
    gold = _write_gold(tmp_path / "gold" / "fixture")
    (gold / "entity_matches.csv").unlink()
    r, _ = _run_cli(tmp_path, gold)
    assert r.returncode != 0
    assert "entity_matches.csv" in r.stderr


def test_rule_layer_unconfirmed_matches_rejected(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1")
    gold = _write_gold(tmp_path / "gold" / "fixture", matches=[_pair(GUERCINO["id"], "s1", confirmed=False)])
    r, _ = _run_cli(tmp_path, gold)
    assert r.returncode != 0
    assert "confirmed" in r.stderr


def test_rule_layer_predicates_and_qualifiers(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1")
    gold = _write_gold(tmp_path / "gold" / "fixture",
                       statements=[make_statement(PAGE, 1, GUERCINO["id"], "created_by", ALTARPIECE["id"],
                                                  "painted the altarpiece", qualifiers={"time": "1665"})])
    pred_json = tmp_path / "predicates.json"
    pred_json.write_text(json.dumps({
        "version": 12,
        "domain_range": {
            "created_by": {"domain": ["work"], "range": ["person"], "symmetric": False},
            "friend_of": {"domain": ["person"], "range": ["person"], "symmetric": True},
        },
        "compat_groups": {"creation": ["created_by", "authored_by"]},
    }), encoding="utf-8")
    r, out = _run_cli(tmp_path, gold, predicates=pred_json)
    assert r.returncode == 0, r.stderr
    blk = _block(out)
    assert blk["relation"]["strict"]["tp"] == 1
    assert blk["qualification"]["overall"] == 1.0
    assert blk["qualification"]["scope_dim"] == 1.0


def test_rule_layer_scoped_matches_do_not_bleed_across_rounds(tmp_path):
    # r1 与 r2 拥有完全相同的实体 ID 集合 {s1, s2}，但 r2 仅确认 s2->e2（s1 为误报）
    _write_run(tmp_path / "glm" / "Onestep" / "r1", cost_system="Onestep")
    _write_run(tmp_path / "glm" / "Onestep" / "r2", cost_system="Onestep")
    gold = _write_gold(tmp_path / "gold" / "scoped", matches=[
        _pair(GUERCINO["id"], "s1", system="Onestep", run_id="r1"),
        _pair(ALTARPIECE["id"], "s2", system="Onestep", run_id="r1"),
        _pair(ALTARPIECE["id"], "s2", system="Onestep", run_id="r2"),
    ])
    r, out = _run_cli(tmp_path, gold)
    assert r.returncode == 0, r.stderr
    assert _block(out, "Onestep", "r1")["entity"]["tp"] == 2
    assert _block(out, "Onestep", "r2")["entity"]["tp"] == 1
    assert _block(out, "Onestep", "r2")["entity"]["fp"] == 1
    assert _block(out, "Onestep", "r2")["relation"]["endpoint_pair"]["tp"] == 0
    assert _block(out, "Onestep", "r2")["relation"]["strict"] is None   # 6.D2：无词表基线三元组显式置 None（n/a）

    # 新增未对齐的 r3 时必须显式报错，不能静默算 0
    _write_run(tmp_path / "glm" / "Onestep" / "r3", cost_system="Onestep")
    r_bad, _ = _run_cli(tmp_path, gold)
    assert r_bad.returncode != 0
    assert "Onestep/r3" in r_bad.stderr


def test_rule_layer_refuses_a_round_whose_candidates_are_all_unconfirmed(tmp_path):
    # Onestep r2 在匹配表里有候选，但没有一条确认：不能把它算成 tp=0 照常出分
    _write_run(tmp_path / "glm" / "Onestep" / "r1", cost_system="Onestep")
    _write_run(tmp_path / "glm" / "Onestep" / "r2", cost_system="Onestep")
    gold = _write_gold(tmp_path / "gold" / "scoped", matches=[
        _pair(GUERCINO["id"], "s1", system="Onestep", run_id="r1"),
        _pair(ALTARPIECE["id"], "s2", system="Onestep", run_id="r1"),
        _pair(GUERCINO["id"], "s1", system="Onestep", run_id="r2", confirmed=False),
        _pair(ALTARPIECE["id"], "s2", system="Onestep", run_id="r2", confirmed=False),
    ])
    r, _ = _run_cli(tmp_path, gold)
    assert r.returncode != 0
    assert "Onestep/r2" in r.stderr


def test_rule_layer_writes_relations_d2_and_gates_schema_free_vs_contract(tmp_path):
    _write_run(tmp_path / "glm" / "GraphRAG" / "r1", cost_system="GraphRAG")
    _write_run(tmp_path / "glm" / "SingleShot-Contract" / "r1", cost_system="SingleShot-Contract")
    gold = _write_gold(tmp_path / "gold" / "d2", matches=[
        _pair(GUERCINO["id"], "s1", system="GraphRAG"), _pair(ALTARPIECE["id"], "s2", system="GraphRAG"),
        _pair(GUERCINO["id"], "s1", system="SingleShot-Contract"),
        _pair(ALTARPIECE["id"], "s2", system="SingleShot-Contract"),
    ])
    r, out = _run_cli(tmp_path, gold)
    assert r.returncode == 0, r.stderr
    assert _block(out, "GraphRAG")["relation"]["triplet_applicable"] is False
    assert _block(out, "GraphRAG")["relation"]["strict"] is None
    assert _block(out, "GraphRAG")["relation"]["endpoint_pair"]["tp"] == 1
    assert _block(out, "SingleShot-Contract")["relation"]["triplet_applicable"] is True
    assert _block(out, "SingleShot-Contract")["relation"]["strict"]["tp"] == 1

    d2_md = (out / "relations_d2.md").read_text(encoding="utf-8")
    assert "GraphRAG" in d2_md and "n/a（未使用受控词表）" in d2_md
    assert "SingleShot-Contract" in d2_md


def _two_chapter_world(tmp_path):
    """跨章的簇 Rome（第 15 章写作 Roma）在第 7 章、第 15 章各配到一个系统实体；每章有一条 → Rome 的金标断言。

    系统把 Rome 与 Roma 当成两个实体；两个写法各只出现在一章的正文里，所以窗口投影时各归各的章。
    """
    from gold_fixture import add_mention, write_pages
    from experiments.runners import common

    rome_page = make_page("c7-01", "Guercino worked in Rome.")
    farsetti_page = make_page("c15-01", "Filippo Farsetti stayed in Roma.")
    write_pages(tmp_path / "windows", [rome_page, farsetti_page])
    guercino = make_entity(rome_page, 1, "Guercino", "person", ["Guercino"])
    rome = make_entity(rome_page, 2, "Rome", "place", ["Rome"])
    add_mention(rome, farsetti_page, "Roma")
    farsetti = make_entity(farsetti_page, 1, "Filippo Farsetti", "person", ["Filippo Farsetti"])
    entities, statements = [guercino, rome, farsetti], []
    common.write_run_dir(
        tmp_path / "glm" / "Ours-Full" / "r1",
        entities=[{"entity_id": "guercino", "name": "Guercino", "type": "person"},
                  {"entity_id": "rome-7", "name": "Rome", "type": "place"},
                  {"entity_id": "farsetti", "name": "Filippo Farsetti", "type": "person"},
                  {"entity_id": "rome-15", "name": "Roma", "type": "place"}],
        relations=[{"relation_id": "r1", "subject_id": "guercino", "object_id": "rome-7", "predicate": "active_at",
                    "direction": "->", "origin": "book"},
                   {"relation_id": "r2", "subject_id": "farsetti", "object_id": "rome-15", "predicate": "active_at",
                    "direction": "->", "origin": "book"}],
        qualifiers=[], evidence=[], cost_rows=[],
        entity_meta=[{"entity_id": "guercino", "name_en": "Guercino", "source_units": "chp-7:s1", "origin": "book"},
                     {"entity_id": "rome-7", "name_en": "Rome", "source_units": "chp-7:s1", "origin": "book"},
                     {"entity_id": "farsetti", "name_en": "Filippo Farsetti", "source_units": "chp-15:s1", "origin": "book"},
                     {"entity_id": "rome-15", "name_en": "Roma", "source_units": "chp-15:s1", "origin": "book"}],
        relation_meta=[{"relation_id": "r1", "undirected": "false", "source_units": "chp-7:s1", "origin": "book"},
                       {"relation_id": "r2", "undirected": "false", "source_units": "chp-15:s1", "origin": "book"}],
        source_units=[{"unit_id": "chp-7:s1", "text": "Guercino worked in Rome."},
                      {"unit_id": "chp-15:s1", "text": "Filippo Farsetti stayed in Roma."}],
    )
    return rome_page, farsetti_page, guercino, rome, farsetti, entities, statements


def test_endpoints_are_matched_within_the_chapter_of_the_statement(tmp_path):
    """跨章的簇在第 7 章配到 rome-7、在第 15 章配到 rome-15：两章的断言各用各的配对，两条关系都算对。"""
    rome_page, farsetti_page, guercino, rome, farsetti, entities, statements = _two_chapter_world(tmp_path)
    statements += [make_statement(rome_page, 1, guercino["id"], "active_at", rome["id"], "worked in Rome"),
                   make_statement(farsetti_page, 1, farsetti["id"], "active_at", rome["id"], "stayed in Roma")]
    gold = write_custom_gold(tmp_path / "gold", entities, statements, matches=[
        _pair(guercino["id"], "guercino", chapter=7), _pair(rome["id"], "rome-7", chapter=7),
        _pair(farsetti["id"], "farsetti", chapter=15), _pair(rome["id"], "rome-15", chapter=15)])
    r, out = _run_cli(tmp_path, gold, windows=tmp_path / "windows")
    assert r.returncode == 0, r.stderr
    block = _block(out)
    assert block["entity"]["tp"] == 4 and block["entity"]["fn"] == 0 and block["entity"]["fp"] == 0
    assert sorted(block["entity"]["by_chapter"]) == ["ch15", "ch7"]
    assert block["relation"]["endpoint_pair"]["tp"] == 2 and block["relation"]["endpoint_pair"]["recall"] == 1.0
    assert block["relation"]["strict"]["tp"] == 2 and sorted(block["relation"]["by_chapter"]) == ["ch15", "ch7"]


def _merged_world(tmp_path):
    """全书归并的系统：Guercino 与 Rome 各只有一个实体，两个名字在第 7、15 两章的页块上都出现，
    所以同一条系统关系会落进两章的窗口投影。金标只在第 7 章的页块上写了 Guercino 在 Rome 这一条断言。

    系统给出三条书内关系：r1 是对的（Guercino, active_at, Rome），r2 同一对实体上谓词不对，r3 这一对实体金标里没有；
    另有一条外部扩展关系 r4，端点 Cento 只在第 15 章的页块上出现。
    """
    from gold_fixture import write_pages
    from experiments.runners import common

    rome_page = make_page("c7-01", "Guercino worked in Rome and saw Naples.")
    later_page = make_page("c15-01", "Guercino returned to Rome via Cento and Naples.")
    write_pages(tmp_path / "windows", [rome_page, later_page])
    guercino = make_entity(rome_page, 1, "Guercino", "person", ["Guercino"])
    rome = make_entity(rome_page, 2, "Rome", "place", ["Rome"])
    common.write_run_dir(
        tmp_path / "glm" / "Ours-Full" / "r1",
        entities=[{"entity_id": "guercino", "name": "Guercino", "type": "person"},
                  {"entity_id": "rome", "name": "Rome", "type": "place"},
                  {"entity_id": "naples", "name": "Naples", "type": "place"},
                  {"entity_id": "cento", "name": "Cento", "type": "place"},
                  {"entity_id": "x1", "name": "External Glossary", "type": "term"}],
        relations=[{"relation_id": "r1", "subject_id": "guercino", "object_id": "rome", "predicate": "active_at",
                    "direction": "->", "origin": "book"},
                   {"relation_id": "r2", "subject_id": "guercino", "object_id": "rome", "predicate": "friend_of",
                    "direction": "->", "origin": "book"},
                   {"relation_id": "r3", "subject_id": "guercino", "object_id": "naples", "predicate": "travelled_to",
                    "direction": "->", "origin": "book"},
                   {"relation_id": "r4", "subject_id": "cento", "object_id": "x1", "predicate": "housed_at",
                    "direction": "->", "origin": "external"}],
        qualifiers=[], evidence=[], cost_rows=[],
        entity_meta=[{"entity_id": "x1", "origin": "external"}],
    )
    cento = make_entity(later_page, 1, "Cento", "place", ["Cento"])      # 金标在第 15 章的页块上只有一个实体、没有断言
    return (rome_page, guercino, rome, cento)


def test_a_system_relation_in_two_chapter_windows_is_counted_once(tmp_path):
    """全书归并的系统只给出一条正确关系，它在两章的窗口投影里都出现：算一次命中，不在另一章再算一次假阳性。
    真错的系统端点对与三元组也一样，全窗口只算一次。"""
    from experiments.scoring import report_tables

    rome_page, guercino, rome, cento = _merged_world(tmp_path)
    later_page = {"segment_id": cento["mentions"][0]["segment_id"]}
    gold = write_custom_gold(tmp_path / "gold", [guercino, rome, cento], [
        make_statement(rome_page, 1, guercino["id"], "active_at", rome["id"], "Guercino worked in Rome")], matches=[
        _pair(guercino["id"], "guercino", chapter=7), _pair(rome["id"], "rome", chapter=7),
        _pair(cento["id"], "cento", chapter=15)])
    r, out = _run_cli(tmp_path, gold, windows=tmp_path / "windows")
    assert r.returncode == 0, r.stderr
    relation = _block(out)["relation"]
    assert relation["endpoint_pair"]["tp"] == 1 and relation["endpoint_pair"]["fn"] == 0
    assert relation["endpoint_pair"]["fp"] == 1                       # 只有 (Guercino, Naples) 这一对
    assert relation["endpoint_pair"]["precision"] == 0.5
    assert relation["endpoint_pair"]["sys_pairs_total"] == 2 and relation["endpoint_pair"]["sys_relations_total"] == 3
    assert (relation["strict"]["tp"], relation["strict"]["fp"], relation["strict"]["fn"]) == (1, 2, 0)   # r2、r3 各一次
    assert relation["strict"]["precision"] == pytest.approx(1 / 3)
    assert relation["structural_validity"]["total_relations"] == 3    # 结构属性栏也按全窗口去重
    assert sorted(relation["by_chapter"]) == ["ch15", "ch7"]

    # 段级分解加起来仍是这一轮的计数：错的那一对只算一个假阳性，摊在两端名称出现的段上
    ctx = report_tables.load_segment_context(gold, tmp_path / "windows")
    counts = report_tables.segment_counts_for_run(tmp_path / "glm" / "Ours-Full" / "r1", track="glm", ctx=ctx)["relation"]
    assert [sum(c[i] for c in counts.values()) for i in range(3)] == [1, 1, 0]
    here, there = rome_page["segment_id"], later_page["segment_id"]
    assert (counts[here][0], counts[there][0]) == (1, 0)                # 命中落在金标断言所在的段
    assert (counts[here][1], counts[there][1]) == (0.5, 0.5)            # 假阳性一个，摊在两端名称出现的两段上


def test_external_expansion_is_taken_over_the_whole_window(tmp_path):
    """外部扩展那一栏按全窗口统计，不是只看第一章的投影：端点只在第 15 章出现的外部关系也算进「连到窗口内书内实体」。"""
    rome_page, guercino, rome, cento = _merged_world(tmp_path)
    gold = write_custom_gold(tmp_path / "gold", [guercino, rome, cento], [], matches=[
        _pair(guercino["id"], "guercino", chapter=7), _pair(rome["id"], "rome", chapter=7),
        _pair(cento["id"], "cento", chapter=15)])
    r, out = _run_cli(tmp_path, gold, windows=tmp_path / "windows")
    assert r.returncode == 0, r.stderr
    expansion = _block(out)["external_expansion"]
    assert expansion["external_entities_total"] == 1 and expansion["external_relations_total"] == 1
    assert expansion["external_relations_touching_window"] == 1


def test_entity_pair_answer_includes_out_of_vocabulary_relations(tmp_path):
    """词表外的关系进实体对答案：系统照原文写法给出这条边，实体对算对；三元组指标里金标侧没有它。"""
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1", relations=[
        {"relation_id": "sr1", "subject_id": "s1", "object_id": "s2", "predicate": "painted", "direction": "->", "origin": "book"}])
    assert "painted" not in load_vocabulary() and "created_by" in load_vocabulary()
    gold = _write_gold(tmp_path / "gold" / "fixture", statements=[
        make_statement(PAGE, 1, GUERCINO["id"], "painted", ALTARPIECE["id"], "painted the altarpiece")])
    r, out = _run_cli(tmp_path, gold)
    assert r.returncode == 0, r.stderr
    relation = _block(out)["relation"]
    assert relation["endpoint_pair"]["tp"] == 1 and relation["endpoint_pair"]["f1"] == 1.0
    assert relation["gold_edges_out_of_vocabulary"] == 1
    assert relation["strict"]["tp"] == 0 and relation["strict"]["fn"] == 0 and relation["strict"]["fp"] == 1


def test_triple_precision_denominator_excludes_system_unmapped_edges(tmp_path):
    """系统按契约把词表外的真关系标成 unmapped：不计入三元组精确率的分母，照常进实体对指标。"""
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1", relations=[
        {"relation_id": "sr1", "subject_id": "s1", "object_id": "s2", "predicate": "created_by", "direction": "->", "origin": "book"},
        {"relation_id": "sr2", "subject_id": "s1", "object_id": "s2", "predicate": "unmapped", "direction": "->", "origin": "book"}])
    gold = _write_gold(tmp_path / "gold" / "fixture", statements=[
        make_statement(PAGE, 1, GUERCINO["id"], "created_by", ALTARPIECE["id"], "painted the altarpiece"),
        make_statement(PAGE, 2, GUERCINO["id"], "painted", ALTARPIECE["id"], "painted the altarpiece")])   # 词表外的真关系
    r, out = _run_cli(tmp_path, gold)
    assert r.returncode == 0, r.stderr
    relation = _block(out)["relation"]
    assert relation["strict"]["tp"] == 1 and relation["strict"]["precision"] == 1.0 and relation["strict"]["fp"] == 0
    assert relation["gold_edges_out_of_vocabulary"] == 1                   # 三元组的金标侧只有 created_by
    assert relation["structural_validity"]["literal_unmapped_count"] == 1
    assert relation["endpoint_pair"]["tp"] == 1 and relation["endpoint_pair"]["f1"] == 1.0


def test_graph_edges_exclude_negated_and_hypothetical(tmp_path):
    """原文否定的、未实现的设想，不是成立的图谱边：系统照原样抽出来也不进实体对指标。"""
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1", relations=[
        {"relation_id": "sr1", "subject_id": "s1", "object_id": "s2", "predicate": "painted", "direction": "->", "origin": "book"},
        {"relation_id": "sr2", "subject_id": "s2", "object_id": "s1", "predicate": "created_by", "direction": "->", "origin": "book"}])
    gold = _write_gold(tmp_path / "gold" / "fixture", statements=[
        make_statement(PAGE, 1, GUERCINO["id"], "painted", ALTARPIECE["id"], "painted the altarpiece",
                       qualifiers={"polarity": "negated"})])
    r, out = _run_cli(tmp_path, gold)
    assert r.returncode == 0, r.stderr
    relation = _block(out)["relation"]
    assert relation["endpoint_pair"]["gold_pairs_total"] == 0 and relation["endpoint_pair"]["sys_pairs_total"] == 1
    assert relation["endpoint_pair"]["fp"] == 1 and relation["strict"]["tp"] == 0


def test_qualifier_accuracy_pairs_by_subject_predicate_object_and_skips_unqualified_gold(tmp_path):
    """限定准确率按（主语、谓词、宾语）配对，只统计金标有限定的断言：没限定的那条金标不把有限定的那条盖掉。"""
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1",
               relations=[{"relation_id": "sr1", "subject_id": "s1", "object_id": "s2", "predicate": "created_by",
                           "direction": "->", "origin": "book"},
                          {"relation_id": "sr2", "subject_id": "s1", "object_id": "s2", "predicate": "painted",
                           "direction": "->", "origin": "book"}],
               qualifiers=[{"relation_id": "sr1", "qual_key": "time", "qual_value": "1670"}])
    gold = _write_gold(tmp_path / "gold" / "fixture", statements=[
        make_statement(PAGE, 1, GUERCINO["id"], "created_by", ALTARPIECE["id"], "painted the altarpiece",
                       qualifiers={"time": "1665"}),
        make_statement(PAGE, 2, GUERCINO["id"], "painted", ALTARPIECE["id"], "painted the altarpiece")])
    r, out = _run_cli(tmp_path, gold)
    assert r.returncode == 0, r.stderr
    qualification = _block(out)["qualification"]
    assert qualification["overall"] == 0.0 and qualification["scope_dim"] == 0.0     # 1665 对 1670：判错
    assert qualification["fieldwise"] == {"time": 0.0}


def test_scoring_without_windows_refuses_a_per_chapter_match_table(tmp_path):
    """匹配表是逐章生成的，评分却没带 --windows：同一个金标实体配到了两个系统实体，必须报错而不是让后者覆盖前者。"""
    from experiments.scoring import rule_layer
    rome_page, farsetti_page, guercino, rome, farsetti, entities, statements = _two_chapter_world(tmp_path)
    gold_dir = write_custom_gold(tmp_path / "gold", entities, statements, matches=[
        _pair(guercino["id"], "guercino", chapter=7), _pair(rome["id"], "rome-7", chapter=7),
        _pair(farsetti["id"], "farsetti", chapter=15), _pair(rome["id"], "rome-15", chapter=15)])
    from experiments.expkit.match.match_table import load_matches
    with pytest.raises(ValueError, match="配到了不止一个"):
        rule_layer.score_run(tmp_path / "glm" / "Ours-Full" / "r1", load_gold(gold_dir), load_matches(gold_dir), track="glm")
    scored = rule_layer.score_run(tmp_path / "glm" / "Ours-Full" / "r1", load_gold(gold_dir), load_matches(gold_dir),
                                  windows_dir=tmp_path / "windows", track="glm")   # 带上窗口目录逐章取配对就各归各的章
    assert scored["entity"]["tp"] == 4 and scored["entity"]["fp"] == 0
