"""运行产物模块（expkit/run_bundle.py）：打开一个 run 目录的接口，以及验收与评分共用的事实。

run 目录 = 一轮运行落盘的地方；运行产物 = 其中全部契约文件。这里的用例只打模块的接口：
造目录用正式写方 runners.common.write_run_dir 或直接写文件，断言读到什么、缺什么报什么。
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from experiments.expkit import run_bundle
from experiments.runners import common


def _write_csv(path: Path, header: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=header)
        w.writeheader()
        w.writerows(rows)


def _write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")


def _full_round(run: Path) -> Path:
    """十个契约文件齐全的一轮（经正式写方落盘），每张表一行，内容各不相同以便辨认。"""
    common.write_run_dir(
        run,
        entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"}],
        relations=[{"relation_id": "r1", "subject_id": "e1", "object_id": "e1",
                    "predicate": "friend_of", "direction": "<->", "origin": "book"}],
        qualifiers=[{"relation_id": "r1", "qual_key": "time", "qual_value": "1630"}],
        evidence=[{"item_id": "r1", "source_file": "02-sources/02-Markdown/07_CHP-7.md",
                   "source_span": "L404-L410"}],
        cost_rows=[{"system": "Ours-Full", "run_id": "r1", "stage": "S2", "tokens_in": 7,
                    "tokens_out": 3, "calls": 1, "usd": 0.01, "seconds": 1}],
        entity_meta=[{"entity_id": "e1", "name_en": "Guercino", "name_zh": "圭尔奇诺",
                      "aliases": "Guercino da Cento", "source_units": "chp-7:l404-l410",
                      "description": "Italian Baroque painter."}],
        relation_meta=[{"relation_id": "r1", "undirected": "false", "source_units": "chp-7:l404-l410",
                        "description": "Friends with another painter."}],
        mentions=[{"mention_id": "m1", "entity_id": "e1", "segment_id": "chp-7:l404-l410",
                   "surface_form": "Guercino", "start_char": 0, "end_char": 8}],
        source_units=[{"unit_id": "chp-7:l404-l410", "text": "Guercino was born in Cento."}],
        external_provenance=[{"prov_id": "prov-1", "target_id": "r1", "source_name": "Treccani DBI",
                              "url_or_id": "https://www.treccani.it/x", "accessed_date": "2026-11-26",
                              "excerpt_quote": "amico", "sha256": "0" * 64}],
    )
    return run


# ---------------- 算不算一轮 ----------------

def test_directory_without_entities_csv_is_not_a_round(tmp_path):
    bare = tmp_path / "runs" / "GraphRAG" / "notes"
    _write_csv(bare / "relations.csv", ["relation_id", "subject_id", "object_id"], [])
    _write_jsonl(bare / "cost.jsonl", [{"system": "GraphRAG"}])

    assert run_bundle.is_run_dir(bare) is False
    assert run_bundle.is_run_dir(tmp_path / "nowhere") is False
    assert run_bundle.load_run_bundle(bare) is None

    _write_csv(bare / "entities.csv", ["entity_id", "name", "type"], [{"entity_id": "e1", "name": "A", "type": ""}])
    assert run_bundle.is_run_dir(bare) is True
    assert set(run_bundle.load_run_bundle(bare).entities) == {"e1"}


def test_round_missing_relations_csv_is_named_in_the_error(tmp_path):
    run = tmp_path / "runs" / "Twostage" / "r1"
    _write_csv(run / "entities.csv", ["entity_id", "name", "type"], [{"entity_id": "e1", "name": "A", "type": ""}])

    with pytest.raises(run_bundle.RunBundleError, match="relations.csv"):
        run_bundle.load_run_bundle(run)


def test_unreadable_file_is_named_in_the_error(tmp_path):
    run = _full_round(tmp_path / "runs" / "Ours-Full" / "r1")
    (run / "source_units.jsonl").write_text('{"unit_id": "u1", "text": "unclosed\n', encoding="utf-8")

    with pytest.raises(run_bundle.RunBundleError, match="source_units.jsonl"):
        run_bundle.load_run_bundle(run)


# ---------------- 旁路表可缺；E4 扰动轮只有三件 ----------------

def test_sidecars_are_optional_and_a_three_file_perturb_round_loads(tmp_path):
    perturb = tmp_path / "runs" / "E4" / "perturb" / "reflow-p1"
    _write_csv(perturb / "entities.csv", ["entity_id", "name", "type"], [{"entity_id": "p1", "name": "Maratta", "type": "person"}])
    _write_csv(perturb / "relations.csv",
               ["relation_id", "subject_id", "object_id", "predicate", "direction", "origin"],
               [{"relation_id": "pr1", "subject_id": "p1", "object_id": "p1", "predicate": "trained_by",
                 "direction": "->", "origin": "book"}])
    _write_jsonl(perturb / "cost.jsonl", [{"system": "E4-perturb", "usd": 0.1}])
    _write_jsonl(perturb / "_meta.json", {"transform": "reflow", "variant": "p1"})   # 契约外文件

    b = run_bundle.load_run_bundle(perturb)

    assert b.present_files == {"entities.csv", "relations.csv", "cost.jsonl"}
    assert [r["relation_id"] for r in b.relations] == ["pr1"]
    assert (b.mentions, b.evidence, b.provenance, b.source_units) == ([], [], [], [])
    assert b.qualifiers == {} and b.entity_meta == {} and b.relation_meta == {}
    assert b.cost_rows == [{"system": "E4-perturb", "usd": 0.1}]
    assert b.read_errors == {} and b.foreign_files == {}


# ---------------- 写什么读什么：正式写方落盘的十个文件都被认作契约文件 ----------------

def test_every_file_the_writer_produces_is_read_back_as_written(tmp_path):
    run = _full_round(tmp_path / "runs" / "Ours-Full" / "r1")

    b = run_bundle.load_run_bundle(run)

    assert b.present_files == {
        "entities.csv", "relations.csv", "qualifiers.csv", "evidence.csv", "cost.jsonl",
        "entity_meta.csv", "relation_meta.csv", "mentions.csv", "source_units.jsonl",
        "external_provenance.jsonl"}
    assert b.entities == {"e1": {"entity_id": "e1", "name": "Guercino", "type": "person"}}
    assert [r["predicate"] for r in b.relations] == ["friend_of"]
    assert b.qualifiers == {"r1": {"time": "1630"}}
    assert [e["item_id"] for e in b.evidence] == ["r1"]
    assert [c["stage"] for c in b.cost_rows] == ["S2"]
    assert b.entity_meta["e1"]["description"] == "Italian Baroque painter."
    assert b.relation_meta["r1"]["source_units"] == "chp-7:l404-l410"
    assert [m["surface_form"] for m in b.mentions] == ["Guercino"]
    assert [u["text"] for u in b.source_units] == ["Guercino was born in Cento."]
    assert [p["prov_id"] for p in b.provenance] == ["prov-1"]
    assert b.read_errors == {} and b.foreign_files == {}


# ---------------- 限定表重复键：Track A 今天报错，Track B 取后一行，统一为报错 ----------------

def test_duplicate_qualifier_key_is_an_error_naming_the_key(tmp_path):
    run = _full_round(tmp_path / "runs" / "Twostage" / "r1")
    _write_csv(run / "qualifiers.csv", ["relation_id", "qual_key", "qual_value"],
               [{"relation_id": "r1", "qual_key": "time", "qual_value": "1630"},
                {"relation_id": "r1", "qual_key": "time", "qual_value": "1665"}])

    with pytest.raises(run_bundle.RunBundleError, match="r1/time"):
        run_bundle.load_run_bundle(run)


# ---------------- 宽松模式：只给校验面用，把问题收齐而不抛 ----------------

def test_lenient_mode_collects_every_problem_without_raising(tmp_path):
    run = tmp_path / "runs" / "Ours-Full" / "r1"
    run.mkdir(parents=True)
    (run / "cost.jsonl").write_text('{"system": "Ours-Full"\n', encoding="utf-8")   # 没闭合的 JSON 行
    _write_csv(run / "qualifiers.csv", ["relation_id", "qual_key", "qual_value"],
               [{"relation_id": "r1", "qual_key": "time", "qual_value": "1630"},
                {"relation_id": "r1", "qual_key": "time", "qual_value": "1665"}])

    b = run_bundle.load_run_bundle(run, strict=False)

    assert b.read_errors["entities.csv"] == "缺失"
    assert b.read_errors["relations.csv"] == "缺失"
    assert b.read_errors["qualifiers.csv"] == "重复 (relation_id, qual_key)：r1/time"
    assert b.read_errors["cost.jsonl"].startswith("无法解析（")
    assert set(b.read_errors) == {"entities.csv", "relations.csv", "qualifiers.csv", "cost.jsonl"}
    assert b.present_files == {"qualifiers.csv", "cost.jsonl"}


def test_lenient_mode_returns_a_bundle_even_for_a_directory_that_is_not_a_round(tmp_path):
    b = run_bundle.load_run_bundle(tmp_path / "nowhere", strict=False)

    assert b is not None and b.read_errors == {"entities.csv": "缺失", "relations.csv": "缺失"}
    assert b.present_files == frozenset()


# ---------------- 什么算外部：本表 origin 或 meta 表 origin 任一处写了 external ----------------

def test_external_comes_from_the_table_or_from_the_meta_table(tmp_path):
    run = tmp_path / "runs" / "Ours-Full" / "r1"
    _write_csv(run / "entities.csv", ["entity_id", "name", "type", "origin"], [
        {"entity_id": "e-table", "name": "A", "type": "person", "origin": "external"},
        {"entity_id": "e-meta", "name": "B", "type": "person", "origin": "book"},
        {"entity_id": "e-both", "name": "C", "type": "person", "origin": "external"},
        {"entity_id": "e-book", "name": "D", "type": "person", "origin": "book"},
        {"entity_id": "e-blank", "name": "E", "type": "person", "origin": ""},
    ])
    _write_csv(run / "entity_meta.csv",
               ["entity_id", "name_en", "name_zh", "aliases", "source_units", "description", "origin", "prov_ids"], [
                   {"entity_id": "e-table", "origin": "book"},
                   {"entity_id": "e-meta", "origin": "external"},
                   {"entity_id": "e-both", "origin": "external"},
                   {"entity_id": "e-blank", "origin": "external"},
               ])   # e-book 没有 meta 行
    _write_csv(run / "relations.csv",
               ["relation_id", "subject_id", "object_id", "predicate", "direction", "origin"], [
                   {"relation_id": "r-table", "subject_id": "e1", "object_id": "e1", "predicate": "p", "direction": "->", "origin": "external"},
                   {"relation_id": "r-meta", "subject_id": "e1", "object_id": "e1", "predicate": "p", "direction": "->", "origin": "book"},
                   {"relation_id": "r-both", "subject_id": "e1", "object_id": "e1", "predicate": "p", "direction": "->", "origin": "external"},
                   {"relation_id": "r-book", "subject_id": "e1", "object_id": "e1", "predicate": "p", "direction": "->", "origin": "book"},
                   {"relation_id": "r-nometa", "subject_id": "e1", "object_id": "e1", "predicate": "p", "direction": "->", "origin": "book"},
               ])
    _write_csv(run / "relation_meta.csv",
               ["relation_id", "undirected", "source_units", "description", "origin", "prov_ids"], [
                   {"relation_id": "r-table", "origin": "book"},
                   {"relation_id": "r-meta", "origin": "external"},
                   {"relation_id": "r-both", "origin": "external"},
                   {"relation_id": "r-book", "origin": "book"},
               ])   # r-nometa 没有 meta 行

    b = run_bundle.load_run_bundle(run)

    assert b.external_entity_ids == {"e-table", "e-meta", "e-both", "e-blank"}
    assert b.external_relation_ids == {"r-table", "r-meta", "r-both"}


# ---------------- 快照背书：target_id 命中，或 prov_ids 全部存在 ----------------

def test_provenance_backing_needs_a_snapshot_for_the_object_or_for_every_prov_id(tmp_path):
    run = _full_round(tmp_path / "runs" / "Ours-Full" / "r1")     # 快照 prov-1 登记在 r1 名下
    _write_jsonl(run / "external_provenance.jsonl", [
        {"prov_id": "prov-1", "target_id": "r1"},
        {"prov_id": "prov-2", "target_id": "e-other"},
        {"prov_id": "prov-3", "target_id": "e-other"},
    ])

    b = run_bundle.load_run_bundle(run)

    assert b.is_provenance_backed("r1", []) is True                      # 快照直接登记在该对象名下
    assert b.is_provenance_backed("x1", ["prov-2", "prov-3"]) is True    # 引用的快照全部存在
    assert b.is_provenance_backed("x2", ["prov-2", "prov-nope"]) is False  # 有一张快照不存在
    assert b.is_provenance_backed("x3", []) is False                     # 既没登记也没引用
    assert b.is_provenance_backed("x4", ["prov-nope"]) is False


# ---------------- 段级溯源：书内对象在 meta 表里要有行且 source_units 非空；外部对象不计 ----------------

def test_missing_segment_provenance_lists_book_objects_without_a_segment_anchor(tmp_path):
    run = tmp_path / "runs" / "Ours-Full" / "r1"
    _write_csv(run / "entities.csv", ["entity_id", "name", "type"], [
        {"entity_id": "e-ok", "name": "A", "type": "person"},
        {"entity_id": "e-empty", "name": "B", "type": "person"},
        {"entity_id": "e-norow", "name": "C", "type": "person"},
        {"entity_id": "e-ext", "name": "D", "type": "person"},
    ])
    _write_csv(run / "entity_meta.csv",
               ["entity_id", "name_en", "name_zh", "aliases", "source_units", "description", "origin", "prov_ids"], [
                   {"entity_id": "e-ok", "source_units": "chp-7:l404-l410;chp-7:l411-l412"},
                   {"entity_id": "e-empty", "source_units": ""},
                   {"entity_id": "e-ext", "source_units": "", "origin": "external", "prov_ids": "prov-1"},
               ])   # e-norow 没有 meta 行
    _write_csv(run / "relations.csv",
               ["relation_id", "subject_id", "object_id", "predicate", "direction", "origin"], [
                   {"relation_id": "r-ok", "subject_id": "e-ok", "object_id": "e-ok", "predicate": "p", "direction": "->", "origin": "book"},
                   {"relation_id": "r-norow", "subject_id": "e-ok", "object_id": "e-ok", "predicate": "p", "direction": "->", "origin": "book"},
                   {"relation_id": "r-blank", "subject_id": "e-ok", "object_id": "e-ok", "predicate": "p", "direction": "->", "origin": "book"},
                   {"relation_id": "r-ext", "subject_id": "e-ext", "object_id": "e-ok", "predicate": "p", "direction": "->", "origin": "external"},
               ])
    _write_csv(run / "relation_meta.csv",
               ["relation_id", "undirected", "source_units", "description", "origin", "prov_ids"], [
                   {"relation_id": "r-ok", "source_units": "chp-7:l404-l410"},
                   {"relation_id": "r-blank", "source_units": " "},
                   {"relation_id": "r-ext", "source_units": "", "origin": "external", "prov_ids": "prov-1"},
               ])   # r-norow 没有 meta 行

    b = run_bundle.load_run_bundle(run)

    assert b.missing_segment_provenance() == [
        ("entity", "e-empty", "empty_source_units"),
        ("entity", "e-norow", "no_meta_row"),
        ("relation", "r-norow", "no_meta_row"),
        ("relation", "r-blank", "empty_source_units"),
    ]


def test_split_ids_ignores_blanks_and_surrounding_space():
    assert run_bundle.split_ids(" a ;b;; c ") == ["a", "b", "c"]
    assert run_bundle.split_ids("") == [] and run_bundle.split_ids(None) == []


# ---------------- 同名不同列：不算契约文件 ----------------

def test_file_with_a_contract_name_but_foreign_columns_is_not_a_contract_file(tmp_path):
    """E4 基线轮里有一张 E4 自己的 mentions.csv（键是 name），与契约里的 mentions.csv 同名不同列。"""
    baseline = tmp_path / "runs" / "E4" / "repeat" / "r1"
    _write_csv(baseline / "entities.csv", ["entity_id", "name", "type"], [{"entity_id": "b1", "name": "Maratta", "type": "person"}])
    _write_csv(baseline / "relations.csv",
               ["relation_id", "subject_id", "object_id", "predicate", "direction", "origin"],
               [{"relation_id": "br1", "subject_id": "b1", "object_id": "b1", "predicate": "p", "direction": "->", "origin": "book"}])
    _write_csv(baseline / "mentions.csv", ["name"], [{"name": "Guercino"}])
    _write_jsonl(baseline / "cost.jsonl", [{"system": "E4-repeat"}])

    b = run_bundle.load_run_bundle(baseline)

    assert b.mentions == []
    assert "mentions.csv" not in b.present_files
    assert set(b.foreign_files) == {"mentions.csv"}
    assert "mention_id" in b.foreign_files["mentions.csv"]
    assert b.read_errors == {}


def test_core_file_without_its_key_columns_is_a_damaged_round(tmp_path):
    run = tmp_path / "runs" / "Twostage" / "r1"
    _write_csv(run / "entities.csv", ["name", "type"], [{"name": "A", "type": "person"}])   # 没有 entity_id 列

    with pytest.raises(run_bundle.RunBundleError, match="entity_id"):
        run_bundle.load_run_bundle(run)


# ---------------- 哪些轮次属于本项目流水线的条件 ----------------

def test_ours_run_is_recognized_by_the_system_directory_name(tmp_path):
    assert run_bundle.is_ours_run(tmp_path / "runs" / "Ours-Full" / "r1-20261126") is True
    assert run_bundle.is_ours_run(tmp_path / "runs" / "Ours-NoEvidence" / "r1-20261126") is True
    assert run_bundle.is_ours_run(tmp_path / "runs" / "Twostage" / "r1-20261124") is False
    assert run_bundle.is_ours_run(tmp_path / "runs" / "E4" / "perturb" / "reflow-p1") is False


# ---------------- 按文件名取原始行：校验面逐行检查用 ----------------

def test_rows_of_gives_the_raw_rows_of_a_contract_file_and_none_when_absent(tmp_path):
    run = _full_round(tmp_path / "runs" / "Ours-Full" / "r1")

    b = run_bundle.load_run_bundle(run)

    assert [r["entity_id"] for r in b.rows_of("entities.csv")] == ["e1"]
    assert [r["prov_id"] for r in b.rows_of("external_provenance.jsonl")] == ["prov-1"]
    assert b.rows_of("mentions.csv") == b.mentions
    (run / "evidence.csv").unlink()
    (run / "mentions.csv").write_text("name\nGuercino\n", encoding="utf-8")     # 同名不同列
    b2 = run_bundle.load_run_bundle(run)
    assert b2.rows_of("evidence.csv") is None
    assert b2.rows_of("mentions.csv") is None


# ---------------- 写方与校验面共用同一份列清单 ----------------

def test_every_column_the_gate_requires_is_one_the_writers_produce():
    """校验面逐行查的最少列，必须都是写方落盘会写出的列；否则新写出的合规产物会被校验面判为缺列。"""
    for name, key_cols in run_bundle.KEY_COLUMNS.items():
        assert set(key_cols) <= set(run_bundle.COLUMNS[name]), name


def test_writer_headers_come_from_the_shared_column_lists(tmp_path):
    """写方落盘的表头就是运行产物模块里的列清单；两张 meta 表的双源列逐列按需追加（行里带了哪列才多哪列）。"""
    def headers(run: Path) -> dict[str, list[str]]:
        out = {}
        for name in run_bundle.COLUMNS:
            with open(run / name, encoding="utf-8-sig", newline="") as fh:
                out[name] = next(csv.reader(fh))
        return out

    plain = headers(_full_round(tmp_path / "runs" / "Ours-Full" / "r1"))
    assert plain == {name: list(cols) for name, cols in run_bundle.COLUMNS.items()}

    dual = tmp_path / "runs" / "Ours-Full" / "r2"
    common.write_run_dir(
        dual,
        entities=[{"entity_id": "e1", "name": "A", "type": "person"}],
        relations=[{"relation_id": "r1", "subject_id": "e1", "object_id": "e1", "predicate": "p",
                    "direction": "->", "origin": "book"}],
        qualifiers=[{"relation_id": "r1", "qual_key": "time", "qual_value": "1630"}],
        evidence=[{"item_id": "r1", "source_file": "a.md", "source_span": "L1"}],
        cost_rows=[],
        entity_meta=[{"entity_id": "e1", "origin": "external", "prov_ids": "prov-1"}],
        relation_meta=[{"relation_id": "r1", "origin": "book"}],     # 行里没有 prov_ids
        mentions=[{"mention_id": "m1", "entity_id": "e1", "segment_id": "chp-7:l1",
                   "surface_form": "A", "start_char": 0, "end_char": 1}])
    written = headers(dual)
    assert written["entity_meta.csv"] == (
        list(run_bundle.COLUMNS["entity_meta.csv"]) + list(run_bundle.EXT_COLUMNS))
    assert written["relation_meta.csv"] == (
        list(run_bundle.COLUMNS["relation_meta.csv"]) + ["origin"])
