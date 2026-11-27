from __future__ import annotations

import json

import pytest

from experiments.expkit import run_bundle
from experiments.expkit.eval import window_scope
from experiments.runners import common


def _make_windows(tmp_path):
    wdir = tmp_path / "windows"
    wdir.mkdir()
    (wdir / "windows-ch7.csv").write_text(
        "segment_id,chapter,source_file,line_start,line_end,text\n"
        'chp-7:s1,7,07.md,1,2,"Guercino painted Saint Petronilla for Pope Gregory XV in Rome."\n',
        encoding="utf-8",
    )
    return wdir


def test_window_scope_segment_provenance_s_series(tmp_path):
    wdir = _make_windows(tmp_path)
    run_dir = tmp_path / "Ours-Full" / "r1"
    common.write_run_dir(
        run_dir,
        entities=[
            {"entity_id": "e1", "name": "Guercino", "type": "person"},
            {"entity_id": "e2", "name": "Saint Petronilla", "type": "work"},
            {"entity_id": "e3", "name": "Tiepolo", "type": "person"},  # 窗口外第 30 段实体
        ],
        relations=[
            {"relation_id": "r1", "subject_id": "e2", "object_id": "e1",
             "predicate": "created_by", "direction": "->", "origin": "book"},
            {"relation_id": "r2", "subject_id": "e3", "object_id": "e1",
             "predicate": "influenced_by", "direction": "->", "origin": "book"},
        ],
        qualifiers=[],
        evidence=[],
        cost_rows=[],
        entity_meta=[
            {"entity_id": "e1", "name_en": "Guercino", "name_zh": "圭尔奇诺",
             "aliases": "", "source_units": "chp-7:s1;chp-7:s30", "description": ""},
            {"entity_id": "e2", "name_en": "Saint Petronilla", "name_zh": "",
             "aliases": "", "source_units": "chp-7:s1", "description": ""},
            {"entity_id": "e3", "name_en": "Tiepolo", "name_zh": "",
             "aliases": "", "source_units": "chp-7:s30", "description": ""},
        ],
        relation_meta=[
            {"relation_id": "r1", "undirected": "false", "source_units": "chp-7:s1", "description": ""},
            {"relation_id": "r2", "undirected": "false", "source_units": "chp-7:s30", "description": ""},
        ],
    )
    proj = window_scope.project_run_to_window(run_dir, wdir, chapters=(7,))
    assert set(proj["entities"]) == {"e1", "e2"}
    assert [r["relation_id"] for r in proj["relations"]] == ["r1"]


def test_window_scope_straddling_and_outside_chunks(tmp_path):
    wdir = _make_windows(tmp_path)
    run_dir = tmp_path / "GraphRAG" / "r1"
    common.write_run_dir(
        run_dir,
        entities=[
            {"entity_id": "e1", "name": "Guercino", "type": ""},
            {"entity_id": "e2", "name": "Pope Gregory XV", "type": ""},
            {"entity_id": "e3", "name": "Rosalba Carriera", "type": ""},
        ],
        relations=[
            {"relation_id": "r1", "subject_id": "e1", "object_id": "e2",
             "predicate": "worked for", "direction": "->", "origin": "framework"},
            {"relation_id": "r2", "subject_id": "e1", "object_id": "e3",
             "predicate": "later compared with", "direction": "->", "origin": "framework"},
        ],
        qualifiers=[],
        evidence=[],
        cost_rows=[],
        entity_meta=[
            {"entity_id": "e1", "name_en": "Guercino", "name_zh": "", "aliases": "", "source_units": "tu1", "description": ""},
            {"entity_id": "e2", "name_en": "Pope Gregory XV", "name_zh": "", "aliases": "", "source_units": "tu2", "description": ""},
            {"entity_id": "e3", "name_en": "Rosalba Carriera", "name_zh": "", "aliases": "", "source_units": "tu2", "description": ""},
        ],
        relation_meta=[
            {"relation_id": "r1", "undirected": "true", "source_units": "tu2", "description": ""},
            {"relation_id": "r2", "undirected": "true", "source_units": "tu2", "description": ""},
        ],
        source_units=[
            {"unit_id": "tu1", "text": "Guercino painted Saint Petronilla"},
            # tu2 前半段在窗口内（含 Pope Gregory XV），后半段跨出窗口（含 Rosalba Carriera）
            {"unit_id": "tu2", "text": "for Pope Gregory XV in Rome. Much later in eighteenth-century Venice Rosalba Carriera painted pastels."},
        ],
    )
    proj = window_scope.project_run_to_window(run_dir, wdir, chapters=(7,))
    assert set(proj["entities"]) == {"e1", "e2"}  # e3 因不在窗口文本中被跨界块规则精准滤除
    assert [r["relation_id"] for r in proj["relations"]] == ["r1"]
    saved = json.loads((run_dir / "window_membership.json").read_text(encoding="utf-8"))
    assert saved["entities_in_window"] == 2


def test_projection_and_book_filter_refuse_a_directory_that_is_not_a_round(tmp_path):
    """连 entities.csv 都没有的目录不是一轮：窗口投影与全章过滤都报错并点名文件，不静默当成空产物。"""
    wdir = _make_windows(tmp_path)
    run_dir = tmp_path / "Twostage" / "r1"
    run_dir.mkdir(parents=True)
    (run_dir / "relations.csv").write_text(
        "relation_id,subject_id,object_id,predicate,direction,origin\n", encoding="utf-8")

    with pytest.raises(run_bundle.RunBundleError, match="entities.csv"):
        window_scope.project_run_to_window(run_dir, wdir, chapters=(7,))
    with pytest.raises(run_bundle.RunBundleError, match="entities.csv"):
        window_scope.filter_book_run(run_dir)


def test_real_windows_anchor_nonempty_outside_and_reach_all_synth_quotes():
    """M13 + M21 回归：真实 37 段窗口对整章文件提取非空窗口外文本，且全部草稿引文 100% 可达。"""
    import csv
    from pathlib import Path

    wdir = Path("experiments/data/drafting/windows")
    ctx = window_scope.load_window_context(wdir, chapters=(7, 15))
    assert len(ctx["outside_norm_text"]) > 40000
    assert ctx["chapter_stats"]["7"]["anchored_to_full_chapter"] is True
    assert ctx["chapter_stats"]["7"]["outside_norm_chars"] > 40000

    stmts_csv = Path("experiments/data/drafting/adapted-synth-draft/statements.csv")
    if stmts_csv.is_file():
        with open(stmts_csv, encoding="utf-8-sig", newline="") as fh:
            quotes = [r["evidence_quote"] for r in csv.DictReader(fh) if r.get("evidence_quote")]
        reach = window_scope.verify_window_quotes_reachable(quotes, chapters=(7, 15))
        assert reach["unreachable_count"] == 0, f"不可达引文：{reach['unreachable_quotes']}"


def test_straddle_policy_sensitivity_recorded(tmp_path):
    """M21 回归：显式跨界规则（grounded / strict_in / inclusive）及敏感性差值写入 membership。"""
    wdir = _make_windows(tmp_path)
    run_dir = tmp_path / "GraphRAG" / "r1"
    common.write_run_dir(
        run_dir,
        entities=[
            {"entity_id": "e1", "name": "Guercino", "type": "person"},
            {"entity_id": "e2", "name": "Pope Gregory XV", "type": "person"},
            {"entity_id": "e3", "name": "Rosalba Carriera", "type": "person"},
        ],
        relations=[
            {"relation_id": "r1", "subject_id": "e1", "object_id": "e2",
             "predicate": "worked for", "direction": "->", "origin": "framework"},
        ],
        qualifiers=[], evidence=[], cost_rows=[],
        entity_meta=[
            {"entity_id": "e1", "name_en": "Guercino", "name_zh": "", "aliases": "", "source_units": "tu1", "description": ""},
            {"entity_id": "e2", "name_en": "Pope Gregory XV", "name_zh": "", "aliases": "", "source_units": "tu2", "description": ""},
            {"entity_id": "e3", "name_en": "Rosalba Carriera", "name_zh": "", "aliases": "", "source_units": "tu2", "description": ""},
        ],
        relation_meta=[
            {"relation_id": "r1", "undirected": "true", "source_units": "tu2", "description": ""},
        ],
        source_units=[
            {"unit_id": "tu1", "text": "Guercino painted Saint Petronilla"},
            {"unit_id": "tu2", "text": "for Pope Gregory XV in Rome. Much later in eighteenth-century Venice Rosalba Carriera painted pastels."},
        ],
    )
    proj = window_scope.project_run_to_window(run_dir, wdir, chapters=(7,), straddle_policy="grounded")
    sens = proj["membership"]["straddle_sensitivity"]
    assert sens["strict_in"]["entities_in_window"] == 1
    assert sens["grounded"]["entities_in_window"] == 2
    assert sens["inclusive"]["entities_in_window"] == 3
