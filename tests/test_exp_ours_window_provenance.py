"""Ours-* 的窗口归属按段原文判定（与分块基线同一逻辑），不按段 ID。

背景：金标 37 段窗口取自分节文件的 S0 切分（段 ID 形如 chp-7:07_CHP-7_sec_i:l205-213），
Ours-* 沙箱只有整章文件且排版不同，两者段 ID 不可能重合。修复前协议只要求段级溯源、不要求
带原文的 source_units.jsonl，合规产物在窗口投影里被清零（0 实体 0 关系）而严格门禁不报错。
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from experiments.expkit.eval import window_scope
from experiments.expkit.freeze import inputs
from experiments.expkit.gate import runpack
from experiments.runners import common
from experiments.runners.ours import prepare_ours
from experiments.scoring import rule_layer

WINDOW_ID = "chp-7:07_CHP-7_sec_i:l205-213"          # 金标侧：分节文件里切出来的段
WINDOW_TEXT = "Guercino painted Saint Petronilla for Pope Gregory XV in Rome."
IN_ID = "chp-7:07_CHP-7:l404-l410"                   # Ours-* 侧：整章文件里切出来的段，原文落在窗口内
OUT_ID = "chp-7:07_CHP-7:l430-l431"                  # Ours-* 侧：原文在窗口之外
OUT_TEXT = ("Much later in the chapter, long after the window ends, "
            "Tiepolo worked for a different patron in Venice.")
COST = [{"system": "Ours-Full", "stage": "S2", "tokens_in": 1, "tokens_out": 1,
         "calls": 1, "usd": 0.01, "seconds": 1}]


def _make_windows(tmp_path: Path) -> Path:
    wdir = tmp_path / "windows"
    wdir.mkdir()
    (wdir / "windows-ch7.csv").write_text(
        "segment_id,chapter,source_file,line_start,line_end,text\n"
        f'{WINDOW_ID},7,07_CHP-7_sec_i.md,205,213,"{WINDOW_TEXT}"\n',
        encoding="utf-8",
    )
    return wdir


def _ours_rows(*, dangling_refs: bool = False, blank_relation: str | None = None,
               blank_entity: str | None = None, drop_relation_meta: str | None = None) -> dict:
    """一份合规的 Ours-Full 产物。

    dangling_refs=True：三处溯源指向段表里没有的段。
    blank_relation / blank_entity：把某条书内关系 / 某个书内实体的段级溯源抹空（模拟代理漏填）。
    drop_relation_meta：让某条书内关系在 relation_meta.csv 里没有行。
    r3 两端实体都在窗口内，但支持它的段在窗口外：会被窗口投影丢弃。
    """
    rel_units = {"r1": IN_ID, "r2": OUT_ID, "r3": OUT_ID}
    return dict(
        entities=[{"entity_id": "e1", "name": "Guercino", "type": "person", "origin": "book"},
                  {"entity_id": "e2", "name": "Pope Gregory XV", "type": "person", "origin": "book"},
                  {"entity_id": "e3", "name": "Tiepolo", "type": "person", "origin": "book"}],
        relations=[{"relation_id": "r1", "subject_id": "e2", "object_id": "e1",
                    "predicate": "created_by", "direction": "->", "origin": "book"},
                   {"relation_id": "r2", "subject_id": "e3", "object_id": "e1",
                    "predicate": "influenced_by", "direction": "->", "origin": "book"},
                   {"relation_id": "r3", "subject_id": "e1", "object_id": "e2",
                    "predicate": "patronized_by", "direction": "->", "origin": "book"},
                   {"relation_id": "r-ext", "subject_id": "e1", "object_id": "e2",
                    "predicate": "friend_of", "direction": "<->", "origin": "external"}],
        qualifiers=[],
        evidence=[{"item_id": "r1", "source_file": "02-sources/02-Markdown/07_CHP-7.md",
                   "source_span": "L404-L410"},
                  {"item_id": "r2", "source_file": "02-sources/02-Markdown/07_CHP-7.md",
                   "source_span": "L430-L431"},
                  {"item_id": "r3", "source_file": "02-sources/02-Markdown/07_CHP-7.md",
                   "source_span": "L430-L431"}],
        cost_rows=COST,
        entity_meta=[
            {"entity_id": "e1", "name_en": "Guercino", "aliases": "", "origin": "book",
             "source_units": f"{IN_ID};chp-7:07_CHP-7:l99-l99" if dangling_refs else IN_ID},
            {"entity_id": "e2", "name_en": "Pope Gregory XV", "aliases": "", "origin": "book",
             "source_units": "" if blank_entity == "e2" else IN_ID},
            {"entity_id": "e3", "name_en": "Tiepolo", "aliases": "", "origin": "book",
             "source_units": "" if blank_entity == "e3" else OUT_ID},
        ],
        relation_meta=[
            {"relation_id": "r1", "undirected": "false", "origin": "book",
             "source_units": "" if blank_relation == "r1" else rel_units["r1"]},
            {"relation_id": "r2", "undirected": "false", "origin": "book",
             "source_units": "chp-7:07_CHP-7:l77-l77" if dangling_refs else (
                 "" if blank_relation == "r2" else rel_units["r2"])},
            {"relation_id": "r3", "undirected": "false", "origin": "book",
             "source_units": "" if blank_relation == "r3" else rel_units["r3"]},
            {"relation_id": "r-ext", "undirected": "false", "origin": "external",
             "source_units": "", "prov_ids": "prov-1"},
        ],
        mentions=[
            {"mention_id": "m1", "entity_id": "e1", "segment_id": IN_ID,
             "surface_form": "Guercino", "start_char": 0, "end_char": 8},
            {"mention_id": "m2", "entity_id": "e2", "segment_id": IN_ID,
             "surface_form": "Pope Gregory XV", "start_char": 29, "end_char": 44},
            {"mention_id": "m3", "entity_id": "e3",
             "segment_id": "chp-7:07_CHP-7:l55-l55" if dangling_refs else OUT_ID,
             "surface_form": "Tiepolo", "start_char": 57, "end_char": 64},
        ],
        external_provenance=[{"prov_id": "prov-1", "target_id": "r-ext", "source_name": "Treccani DBI",
                              "url_or_id": "https://www.treccani.it/x", "accessed_date": "2026-11-26",
                              "excerpt_quote": "amico", "sha256": _quote_hash("amico")}],
    )


def _write_ours(run_dir: Path, *, with_units: bool = True, dangling_refs: bool = False,
                blank_relation: str | None = None, blank_entity: str | None = None,
                drop_relation_meta: str | None = None) -> Path:
    rows = _ours_rows(dangling_refs=dangling_refs, blank_relation=blank_relation, blank_entity=blank_entity)
    if drop_relation_meta:
        rows["relation_meta"] = [r for r in rows["relation_meta"] if r["relation_id"] != drop_relation_meta]
    units = [{"unit_id": IN_ID, "text": WINDOW_TEXT}, {"unit_id": OUT_ID, "text": OUT_TEXT}]
    common.write_run_dir(run_dir, source_units=units if with_units else None, **rows)
    return run_dir


def test_strict_ours_requires_source_units_with_segment_text(tmp_path: Path):
    run_dir = _write_ours(tmp_path / "Ours-Full" / "r1", with_units=False)

    strict = runpack.validate(run_dir, strict_ours=True)
    assert any("source_units.jsonl" in e for e in strict["errors"])

    lenient = runpack.validate(run_dir)   # 非严格口径面向四基线，不得因缺该文件报错
    assert lenient["errors"] == []


def test_strict_ours_rejects_provenance_pointing_outside_source_units(tmp_path: Path):
    run_dir = _write_ours(tmp_path / "Ours-Full" / "r1", dangling_refs=True)

    errors = runpack.validate(run_dir, strict_ours=True)["errors"]

    assert any("entity_meta.csv" in e and "l99-l99" in e for e in errors)
    assert any("relation_meta.csv" in e and "l77-l77" in e for e in errors)
    assert any("mentions.csv" in e and "l55-l55" in e for e in errors)


# ---------------- 外部来源快照的校验码：sha256 须与引文对得上 ----------------

def _quote_hash(quote: str) -> str:
    return hashlib.sha256(quote.encode("utf-8")).hexdigest()


def _provenance_record(**overrides) -> dict:
    record = {"prov_id": "prov-1", "target_id": "r-ext", "source_name": "Treccani DBI",
              "url_or_id": "https://www.treccani.it/x", "accessed_date": "2026-11-26",
              "excerpt_quote": "amico", "sha256": _quote_hash("amico")}
    record.update(overrides)
    return record


def _rewrite_provenance(run_dir: Path, records: list[dict]) -> None:
    (run_dir / "external_provenance.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")


def _hash_errors(run_dir: Path) -> list[str]:
    errors = runpack.validate(run_dir, strict_ours=True)["errors"] + runpack.validate(run_dir)["errors"]
    return [e for e in errors if "sha256" in e]


def test_gate_rejects_provenance_hash_that_does_not_match_the_quote(tmp_path: Path):
    run_dir = _write_ours(tmp_path / "Ours-Full" / "r1")
    _rewrite_provenance(run_dir, [_provenance_record(sha256="0" * 64)])   # 占位值，或抄错的哈希

    assert _hash_errors(run_dir)   # 严格与非严格口径都拦：校验码对不上是结构错误，不是 Ours-* 特有要求


def test_gate_rejects_provenance_record_without_hash(tmp_path: Path):
    run_dir = _write_ours(tmp_path / "Ours-Full" / "r1")
    _rewrite_provenance(run_dir, [{k: v for k, v in _provenance_record().items() if k != "sha256"}])

    assert any("缺必填键" in e for e in _hash_errors(run_dir))


def test_gate_accepts_hash_of_the_quote_with_or_without_edge_whitespace(tmp_path: Path):
    """代理常对去掉首尾空白的引文取哈希；两种写法都认，避免为空白差异拦下合规产物。"""
    run_dir = _write_ours(tmp_path / "Ours-Full" / "r1")

    for quote, digest in (("  amico  ", _quote_hash("  amico  ")), ("  amico  ", _quote_hash("amico"))):
        _rewrite_provenance(run_dir, [_provenance_record(excerpt_quote=quote, sha256=digest.upper())])
        assert not _hash_errors(run_dir)


def test_protocol_and_sandbox_entry_give_the_hash_formula():
    """门禁实查哈希，代理就得知道确切算法；协议与沙箱入口都要写出同一公式。"""
    formula = "hashlib.sha256(excerpt_quote.encode('utf-8')).hexdigest()"
    for where, text in (("协议", prepare_ours.PROTO_SRC.read_text(encoding="utf-8")),
                        ("沙箱入口", prepare_ours.agents_md("Ours-Full", "r1-x"))):
        assert formula in text, where


def test_ours_segments_are_windowed_by_text_when_ids_differ_from_gold(tmp_path: Path):
    wdir = _make_windows(tmp_path)
    run_dir = _write_ours(tmp_path / "Ours-Full" / "r1")

    assert runpack.validate(run_dir, strict_ours=True) == {"errors": [], "warnings": []}

    proj = window_scope.project_run_to_window(run_dir, wdir, chapters=(7,))
    # 段 ID 与金标窗口段无一相同；归属只看段原文是否落在窗口文本里
    assert WINDOW_ID not in {u["unit_id"] for u in
                             map(json.loads, (run_dir / "source_units.jsonl").read_text(encoding="utf-8").splitlines())}
    assert set(proj["entities"]) == {"e1", "e2"}
    assert [r["relation_id"] for r in proj["relations"]] == ["r1"]   # 窗口外书内边与外部边都不计
    assert proj["membership"]["units_summary"] == {"in": 1, "straddle": 0, "out": 1}


# ---------------- “无证据”消融的边界：段落锚点照常，只免行级证据 ----------------

def test_noevidence_ablation_waives_only_line_level_evidence_everywhere():
    """消融定义、沙箱入口、ABLATION.md、协议四处口径一致，代理不会读成“段落也不用标”。"""
    texts = {
        "消融定义": prepare_ours.ABLATION_DEF["Ours-NoEvidence"],
        "沙箱入口": prepare_ours.agents_md("Ours-NoEvidence", "r1-x"),
        "ABLATION.md": prepare_ours.ablation_md("Ours-NoEvidence"),
        "协议": prepare_ours.PROTO_SRC.read_text(encoding="utf-8"),
    }
    for where, text in texts.items():
        assert "段落锚点" in text, where
        assert "行级证据" in text, where


def test_noevidence_trim_tells_the_agent_to_keep_segment_anchors(tmp_path: Path):
    box = tmp_path / "box"
    (box / ".agents" / "skills" / "ingest").mkdir(parents=True)
    (box / ".agents" / "skills" / "relate").mkdir(parents=True)
    (box / ".agents" / "pipeline.md").write_text(
        "| S6 关系 | `relations.csv` | 逐候选裁决，绑定证据 | 主客体类型过域值域矩阵；每条`formal`至少1条证据 |\n",
        encoding="utf-8")
    (box / ".agents" / "skills" / "ingest" / "SKILL.md").write_text("# ingest\n", encoding="utf-8")
    (box / ".agents" / "skills" / "relate" / "SKILL.md").write_text("# relate\n", encoding="utf-8")

    trimmed = prepare_ours.apply_trim("Ours-NoEvidence", box)

    for rel in (".agents/skills/ingest/SKILL.md", ".agents/skills/relate/SKILL.md", ".agents/pipeline.md"):
        text = (box / rel).read_text(encoding="utf-8")
        assert "段落锚点" in text and "行级证据" in text, rel
    assert any("段落锚点" in t for t in trimmed)


# ---------------- Ours-* 缺段级溯源：拒评并报数，不静默算成 0 ----------------

def test_window_projection_refuses_ours_relations_without_segment_provenance(tmp_path: Path):
    """书内关系没有段级溯源时窗口投影只能把它丢掉；这种产物必须拒评，否则“无证据”消融会得到假的下拉。"""
    wdir = _make_windows(tmp_path)
    for i, kwargs in enumerate(({"blank_relation": "r1"}, {"drop_relation_meta": "r1"})):
        run_dir = _write_ours(tmp_path / "Ours-NoEvidence" / f"r{i}", **kwargs)
        with pytest.raises(ValueError, match="段级溯源"):
            window_scope.project_run_to_window(run_dir, wdir, chapters=(7,))


def test_window_projection_refuses_ours_book_entities_without_segment_provenance(tmp_path: Path):
    wdir = _make_windows(tmp_path)
    run_dir = _write_ours(tmp_path / "Ours-Full" / "r1", blank_entity="e2")
    with pytest.raises(ValueError, match="段级溯源"):
        window_scope.project_run_to_window(run_dir, wdir, chapters=(7,))


def test_strict_gate_catches_the_same_missing_provenance_as_the_scorer(tmp_path: Path):
    """门禁与评分层口径一致：评分层拒评的缺锚点产物，门禁就必须先拦下，不能出现“门禁零错误、评分却报错”。"""
    errors = runpack.validate(_write_ours(tmp_path / "Ours-Full" / "r1-a", blank_entity="e2"),
                              strict_ours=True)["errors"]
    assert any("e2" in e and "source_units" in e for e in errors)

    no_meta = _write_ours(tmp_path / "Ours-Full" / "r1-b", drop_relation_meta="r1")
    assert any("r1" in e and "source_units" in e for e in runpack.validate(no_meta, strict_ours=True)["errors"])


def test_provenance_rule_holds_only_ours_runs(tmp_path: Path):
    """分块框架没有关系级溯源表，投影照旧，不受 Ours-* 的拒评规则影响。"""
    wdir = _make_windows(tmp_path)
    run_dir = tmp_path / "GraphRAG" / "r1"
    rows = _ours_rows()
    common.write_run_dir(run_dir, rows["entities"], rows["relations"], qualifiers=[], evidence=[], cost_rows=[],
                         entity_meta=rows["entity_meta"],
                         source_units=[{"unit_id": IN_ID, "text": WINDOW_TEXT}, {"unit_id": OUT_ID, "text": OUT_TEXT}])
    proj = window_scope.project_run_to_window(run_dir, wdir, chapters=(7,))
    assert set(proj["entities"]) == {"e1", "e2"}


def test_window_projection_reports_book_relations_dropped_by_provenance(tmp_path: Path):
    wdir = _make_windows(tmp_path)
    run_dir = _write_ours(tmp_path / "Ours-Full" / "r1")

    proj = window_scope.project_run_to_window(run_dir, wdir, chapters=(7,))
    assert [r["relation_id"] for r in proj["relations"]] == ["r1"]
    # r3：两端实体都在窗口内，但支持它的段在窗口外——丢弃可以，但必须报数
    assert proj["membership"]["relations_dropped_outside_window"] == 1
    assert proj["membership"]["relations_dropped_no_provenance"] == 0

    gold = {"entities": {"g1": {"gold_id": "g1", "type": "person"}, "g2": {"gold_id": "g2", "type": "person"},
                         "g3": {"gold_id": "g3", "type": "person"}},
            "relations": [], "span_resolver": None,
            "matches": [{"system": "Ours-Full", "run_id": "r1", "gold_id": f"g{i}", "sys_id": f"e{i}", "confirmed": "true"}
                        for i in (1, 2, 3)]}
    scored = rule_layer.score_run(run_dir, gold, windows_dir=wdir)
    assert scored["window_scope"]["relations_dropped_outside_window"] == 1


# ---------------- rule_layer 的证据路径基准 ----------------

def _write_fixture_run(run: Path) -> None:
    def w(name, header, body):
        run.mkdir(parents=True, exist_ok=True)
        with open(run / name, "w", newline="", encoding="utf-8") as fh:
            cw = csv.DictWriter(fh, fieldnames=header)
            cw.writeheader()
            cw.writerows(body)

    w("entities.csv", ["entity_id", "name", "type"],
      [{"entity_id": "s1", "name": "Guercino", "type": "person"}])
    w("relations.csv", ["relation_id", "subject_id", "object_id", "predicate", "direction", "origin"],
      [{"relation_id": "sr1", "subject_id": "s1", "object_id": "s1", "predicate": "active_at",
        "direction": "->", "origin": "book"}])
    # Ours-* 协议规定的写法：source_file 相对仓库根
    w("evidence.csv", ["item_id", "source_file", "source_span"],
      [{"item_id": "sr1", "source_file": "02-sources/02-Markdown/a.md", "source_span": "L1"}])
    (run / "cost.jsonl").write_text(json.dumps(COST[0]) + "\n", encoding="utf-8")


def _write_fixture_gold(gold: Path) -> None:
    gold.mkdir(parents=True)
    (gold / "entities.csv").write_text("gold_id,type\ng1,person\n", encoding="utf-8")
    (gold / "relations.csv").write_text("id,subj,obj,pred,dir\n", encoding="utf-8")
    (gold / "entity_matches.csv").write_text(
        "gold_id,sys_id,match_type,confirmed\ng1,s1,exact,true\n", encoding="utf-8")


def _run_rule_layer(tmp_path: Path, sources: Path):
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    cmd = [sys.executable, "-m", "experiments.scoring.rule_layer", "--runs", str(tmp_path / "glm"),
           "--gold", str(tmp_path / "gold"), "--out", str(tmp_path / "scores"), "--sources", str(sources)]
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", env=env)
    data = json.loads((tmp_path / "scores" / "rule_layer.json").read_text(encoding="utf-8"))
    return r, data["Ours-Full"]["r1"]["evidence_localization"]


def test_rule_layer_cli_warns_when_no_evidence_row_resolves(tmp_path: Path):
    _write_fixture_run(tmp_path / "glm" / "Ours-Full" / "r1")
    _write_fixture_gold(tmp_path / "gold")
    md = tmp_path / "base" / "02-sources" / "02-Markdown" / "a.md"
    md.parent.mkdir(parents=True)
    md.write_text("Guercino was active in Rome.\n", encoding="utf-8")

    # 基准目录传成 Markdown 目录：按协议写的仓库根相对路径全部解析失败，定位率是 0，但必须在 stderr 提示
    r_wrong, loc_wrong = _run_rule_layer(tmp_path, md.parent)
    assert r_wrong.returncode == 0 and loc_wrong["rate"] == 0.0   # 评分照常，不因提示改变口径
    assert "--sources" in r_wrong.stderr

    # 基准目录传仓库根：全部解析成功，不该有这条提示
    r_right, loc_right = _run_rule_layer(tmp_path, tmp_path / "base")
    assert r_right.returncode == 0 and loc_right["rate"] == 1.0
    assert "--sources" not in r_right.stderr


# ---------------- 协议、沙箱入口与手册的文字契约 ----------------

def test_protocol_and_sandbox_entry_list_source_units_and_drop_id_alignment_claim():
    protocol = prepare_ours.PROTO_SRC.read_text(encoding="utf-8")
    sandbox_entry = prepare_ours.agents_md("Ours-Full", "r1-x")
    for text in (protocol, sandbox_entry):
        assert "source_units.jsonl" in text
    # 沙箱入口是 f-string：示例 JSON 的花括号必须原样输出，不能被当成占位符求值
    assert '{"unit_id","text"}' in sandbox_entry
    # 段 ID 与金标不重合，协议不得再声称按段 ID 或提及偏移精确对齐
    assert "偏移锚点精确对齐" not in protocol
    assert "精确滤除同章非窗口段" not in protocol


def test_rule_layer_docs_pass_repository_root_as_sources():
    for rel in ("experiments/README.md", "docs/experiments/runbooks/RUNBOOK-Stage1-Dryrun.md"):
        text = (inputs.REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "--sources 02-sources/02-Markdown" not in text   # 与协议的仓库根相对路径不匹配，定位率会静默为 0
        assert "--sources ." in text


# ---------------- 关系描述的隔离、双重证据的归属、不得说过头话 ----------------

DUAL_EVIDENCE_RULE = "书内与外部证据同时支持一条关系时记 `origin=book`"


def _protocol_and_sandbox_entry() -> dict[str, str]:
    return {"协议": prepare_ours.PROTO_SRC.read_text(encoding="utf-8"),
            "沙箱入口": prepare_ours.agents_md("Ours-Full", "r1-x")}


def test_book_only_description_rule_covers_relation_descriptions():
    """关系描述与实体描述一样会进入事实保留评分的邻域上下文，“只写书内陈述”须同时覆盖两者。"""
    for where, text in _protocol_and_sandbox_entry().items():
        assert "关系描述" in text and "只写两章书内陈述" in text, where


def test_dual_evidence_relations_belong_to_the_book_view():
    """书里写了、外部辞书也写了的关系若被记成 external，会被排除出书内评分而白白少算一条。"""
    for where, text in _protocol_and_sandbox_entry().items():
        assert DUAL_EVIDENCE_RULE in text and "`prov_ids`" in text, where


def test_docs_do_not_overclaim_source_identity_or_reproducibility():
    protocol = prepare_ours.PROTO_SRC.read_text(encoding="utf-8")
    spec = (inputs.REPO_ROOT / "docs/superpowers/specs/2026-11-24-schema-v3-and-eval-redesign.md").read_text(encoding="utf-8")
    plan = (inputs.REPO_ROOT / "docs/experiments/ANALYSIS-PLAN.md").read_text(encoding="utf-8")
    # S3 的外部身份核对与模型自身知识仍在，不能称信息源完全相同
    assert "100% 相同原书信息源" not in protocol
    # 快照只覆盖引文，网页日后会变，不能承诺离线复现
    assert "100% 可复现" not in protocol
    assert "100% 同源" not in spec
    # 并没有“独立核验”这道工序，快照只是留给事后人工复核
    assert "独立核验" not in plan
