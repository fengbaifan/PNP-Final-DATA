"""窗口归属规则：对所有系统只有一条，只看实体的名称是否出现在窗口原文里。"""
from __future__ import annotations

import csv
from pathlib import Path

import pytest

from experiments.expkit import run_bundle
from experiments.expkit.eval import window_scope
from experiments.runners import common

S169, S170 = "chp-7:p169", "chp-7:p170"
SEGMENTS = {
    S169: "Guercino painted Saint Petronilla for Pope Gregory XV in Rome.",
    S170: "Caravaggio worked in Rome; Salvator Rosa was born in Naples.",
}


def _make_windows(tmp_path) -> Path:
    wdir = tmp_path / "windows"
    wdir.mkdir()
    with open(wdir / "windows-ch7.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["segment_id", "chapter", "source_file", "line_start", "line_end", "text"])
        w.writeheader()
        for i, (seg, text) in enumerate(SEGMENTS.items(), 1):
            w.writerow({"segment_id": seg, "chapter": 7, "source_file": "07_CHP-7.md",
                        "line_start": i, "line_end": i, "text": text})
    return wdir


def _write_run(run_dir: Path, entities: list[dict], relations: list[dict], **extra) -> Path:
    common.write_run_dir(run_dir, entities=entities, relations=relations,
                         qualifiers=[], evidence=[], cost_rows=[], **extra)
    return run_dir


def _edge(rid: str, subj: str, obj: str) -> dict:
    return {"relation_id": rid, "subject_id": subj, "object_id": obj,
            "predicate": "worked_for", "direction": "->", "origin": "book"}


def test_entity_is_in_window_when_any_of_its_names_appears_as_a_whole_word(tmp_path):
    wdir = _make_windows(tmp_path)
    run_dir = _write_run(
        tmp_path / "Onestep" / "r1",
        [{"entity_id": "exact", "name": "Guercino", "type": "person"},
         {"entity_id": "case", "name": "ROME", "type": "place"},                 # 大小写不敏感
         {"entity_id": "part-of-name", "name": "Gregory", "type": "person"},     # 名称的一部分，两侧是词边界
         {"entity_id": "inside-word", "name": "Rom", "type": "place"},           # 只出现在 Rome 这个词里面，不算
         {"entity_id": "absent", "name": "Tiepolo", "type": "person"},
         {"entity_id": "english-name", "name": "圭尔奇诺", "type": "person"},     # 名称是中文，英文名在窗口里
         {"entity_id": "alias", "name": "米开朗杰罗·梅里西", "type": "person"}],  # 靠别名 Caravaggio 入窗
        [],
        entity_meta=[
            {"entity_id": "english-name", "name_en": "Guercino", "name_zh": "圭尔奇诺", "aliases": "", "source_units": "", "description": ""},
            {"entity_id": "alias", "name_en": "Michelangelo Merisi", "name_zh": "", "aliases": "Caravaggio;Cento", "source_units": "", "description": ""},
        ],
    )

    proj = window_scope.project_run_to_window(run_dir, wdir, chapters=(7,))

    assert set(proj["entities"]) == {"exact", "case", "part-of-name", "english-name", "alias"}
    assert proj["membership"]["entities_in_window"] == 5
    assert proj["membership"]["mode"] == "text_grounded"


def test_relation_is_in_window_only_when_both_endpoints_are(tmp_path):
    wdir = _make_windows(tmp_path)
    run_dir = _write_run(
        tmp_path / "Onestep" / "r1",
        [{"entity_id": "e1", "name": "Guercino", "type": "person"},
         {"entity_id": "e2", "name": "Salvator Rosa", "type": "person"},
         {"entity_id": "e3", "name": "Tiepolo", "type": "person"}],
        [_edge("r-both-in", "e1", "e2"), _edge("r-one-out", "e1", "e3")],
    )

    proj = window_scope.project_run_to_window(run_dir, wdir, chapters=(7,))

    assert [r["relation_id"] for r in proj["relations"]] == ["r-both-in"]
    assert proj["membership"]["relations_dropped_endpoint_outside"] == 1


def test_window_membership_does_not_depend_on_what_the_run_reports_as_its_sources(tmp_path):
    """同一份实体与关系，不报来源和报了来源（甚至报得与窗口相反）得到同样的窗口子图。"""
    wdir = _make_windows(tmp_path)
    entities = [{"entity_id": "e1", "name": "Guercino", "type": "person"},
                {"entity_id": "e2", "name": "Salvator Rosa", "type": "person"},
                {"entity_id": "e3", "name": "Tiepolo", "type": "person"}]
    relations = [_edge("r1", "e1", "e2"), _edge("r2", "e1", "e3")]
    plain = _write_run(tmp_path / "Onestep" / "r1", entities, relations)
    # 自报来源与窗口相反：窗口外的 Tiepolo 报成出自窗口内那一段，窗口内的 Salvator Rosa 和 r1 报成出自窗口外
    claims = _write_run(
        tmp_path / "GraphRAG" / "r1", entities, relations,
        entity_meta=[{"entity_id": "e1", "name_en": "Guercino", "name_zh": "", "aliases": "", "source_units": "tu-in", "description": ""},
                     {"entity_id": "e2", "name_en": "Salvator Rosa", "name_zh": "", "aliases": "", "source_units": "tu-out", "description": ""},
                     {"entity_id": "e3", "name_en": "Tiepolo", "name_zh": "", "aliases": "", "source_units": "tu-in", "description": ""}],
        relation_meta=[{"relation_id": "r1", "undirected": "true", "source_units": "tu-out", "description": ""},
                       {"relation_id": "r2", "undirected": "true", "source_units": "tu-in", "description": ""}],
        source_units=[{"unit_id": "tu-in", "text": SEGMENTS[S169]},
                      {"unit_id": "tu-out", "text": "Much later Tiepolo arrived in Rome."}],
    )

    for run_dir in (plain, claims):
        proj = window_scope.project_run_to_window(run_dir, wdir, chapters=(7,))
        assert set(proj["entities"]) == {"e1", "e2"}
        assert [r["relation_id"] for r in proj["relations"]] == ["r1"]
        assert proj["membership"]["entities_in_window"] == 2
        assert not (run_dir / "window_membership.json").exists()     # 投影只读，不往运行目录里写


def test_entity_sharing_a_name_with_one_in_the_window_is_counted_too(tmp_path):
    """已知局限：判定只看名称。窗口外的一个实体只要与窗口里的实体同名，也会被计入。"""
    wdir = _make_windows(tmp_path)
    run_dir = _write_run(
        tmp_path / "Onestep" / "r1",
        [{"entity_id": "rome-city", "name": "Rome", "type": "place"},
         {"entity_id": "rome-other-reference", "name": "Rome", "type": "event"}],
        [],
    )

    proj = window_scope.project_run_to_window(run_dir, wdir, chapters=(7,))

    assert set(proj["entities"]) == {"rome-city", "rome-other-reference"}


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


def test_real_windows_reach_all_synth_quotes():
    """真实窗口：空跑草稿里的每条引文都能在整章原文里找到。"""
    stmts_csv = Path("experiments/data/drafting/adapted-synth-draft/statements.csv")
    if not stmts_csv.is_file():
        pytest.skip("空跑草稿不在盘上")
    with open(stmts_csv, encoding="utf-8-sig", newline="") as fh:
        quotes = [r["evidence_quote"] for r in csv.DictReader(fh) if r.get("evidence_quote")]
    assert quotes

    reach = window_scope.verify_window_quotes_reachable(quotes, chapters=(7, 15))

    assert reach["checked"] == len(quotes)
    assert reach["unreachable_count"] == 0, f"不可达引文：{reach['unreachable_quotes']}"
