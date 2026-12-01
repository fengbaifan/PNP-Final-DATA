"""路线 2：E1–E4 自包含全可复现闭环专项回归测试套件。

覆盖：
1. E1 双视图分源裁剪（window_scope + rule_layer + judge_layer.score_e1 + blind_pool）：
   - origin='external' 的外部补充实体与外部关系不计入书内窗口金标 FP（Precision/F1 不被压低）；
   - 两端实体都在窗口内的书内关系计入窗口，哪怕系统自报它出自窗口外的段（窗口归属对所有系统同一条规则，只看名称是否出现在窗口原文）；
   - external_expansion 准确汇总外部实体数、外部边数、触窗边数、快照绑定率与零未声明端点率；
   - 书内证据定位率与证据支持率不被外部 https:// URL 或窗口外关系污染；
   - 单盲池化 build_blind_pool 不抽样 origin='external' 边。
2. E1 runpack --strict-ours 验收门禁：
   - 拦截缺旁路表、缺书内边段级溯源、缺外部快照及外部关系混入 evidence.csv 的违规包；
   - 放行完整合规的路线 2 Ours-Full 运行包。
3. E2 audit_score 分层母体加权与双源零污染评分器：
   - 验证样本率、Wilson 95% CI、Cochran 分层母体反加权估计及 book/external 分口径统计。
4. E3 纯书内 QA 生成与双模 KB 检索/引证分桶：
   - qa.gen_single_hop / gen_multi_hop / gen_qualifier 拒绝 origin='external' 关系；
   - retrieval.serialize_kb_facts 的 kb_scope='book' vs 'all' 隔离，以及 qa_answer -> qa_rule 的引证定位透传与外部引证分桶。
5. E4 prepare_e4 沙箱与 stability 扰动不变性汇总。
"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest

from experiments.expkit.eval import window_scope
from experiments.expkit.gate import runpack
from experiments.expkit.qa import qa, retrieval
from experiments.expkit.synth import blind_pool
from experiments.runners import common
from experiments.runners.e4 import prepare_e4
from experiments.runners.qa import qa_answer
from experiments.scoring import audit_score, qa_rule, rule_layer, stability


def _quote_hash(quote: str) -> str:
    """外部来源快照的校验码：门禁要求它等于引文的 UTF-8 哈希，样例不能用占位值。"""
    return hashlib.sha256(quote.encode("utf-8")).hexdigest()


def _make_windows(tmp_path: Path) -> Path:
    wdir = tmp_path / "windows"
    wdir.mkdir()
    (wdir / "windows-ch7.csv").write_text(
        "segment_id,chapter,source_file,line_start,line_end,text\n"
        'chp-7:s1,7,07.md,1,2,"Guercino painted Saint Petronilla for Pope Gregory XV in Rome, admired by Treccani."\n',
        encoding="utf-8",
    )
    return wdir


def test_e1_route2_dual_view_isolates_external_and_windows_by_one_rule(tmp_path: Path):
    wdir = _make_windows(tmp_path)
    sources = tmp_path / "sources"
    sources.mkdir()
    (sources / "07.md").write_text(
        "Guercino painted Saint Petronilla for Pope Gregory XV in Rome.\n"
        "Line two in window.\n"
        "Much later in chapter tail Guercino met Pope Gregory XV again.\n",
        encoding="utf-8",
    )

    run_dir = tmp_path / "runs" / "Ours-Full" / "r1"
    common.write_run_dir(
        run_dir,
        entities=[
            {"entity_id": "u/p/guercino", "name": "Guercino", "type": "person"},
            {"entity_id": "u/w/petronilla", "name": "Saint Petronilla", "type": "work"},
            {"entity_id": "u/p/gregory", "name": "Pope Gregory XV", "type": "person"},
            # 即使名称 Treccani 碰巧出现在窗口文本中，纯外部 backlog 建卡也不得混入书内实体分母
            {"entity_id": "u/a/treccani", "name": "Treccani", "type": "archive"},
        ],
        relations=[
            # 1) 窗口内书内真阳性边
            {"relation_id": "r_win_book", "subject_id": "u/w/petronilla", "object_id": "u/p/guercino",
             "predicate": "created_by", "direction": "->", "origin": "book"},
            # 2) 两端实体都在窗口内，系统自报这条关系出自第 30 段（窗口外）-> 窗口归属不看自报的段，照常计入，成为一条假阳性
            {"relation_id": "r_tail_book", "subject_id": "u/p/guercino", "object_id": "u/p/gregory",
             "predicate": "advised", "direction": "->", "origin": "book"},
            # 3) 两端实体都在窗口内，但关系来自 S5 外部补足（origin=external）-> 必须进扩展视图，不计书内 FP！
            {"relation_id": "r_ext_1", "subject_id": "u/w/petronilla", "object_id": "u/p/gregory",
             "predicate": "commissioned_by", "direction": "->", "origin": "external"},
            # 4) 连接外部 backlog 端点的外部边
            {"relation_id": "r_ext_2", "subject_id": "u/p/guercino", "object_id": "u/a/treccani",
             "predicate": "documented_in", "direction": "->", "origin": "external"},
        ],
        qualifiers=[],
        evidence=[
            {"item_id": "r_win_book", "source_file": "07.md", "source_span": "L1-L2"},
            {"item_id": "r_tail_book", "source_file": "07.md", "source_span": "L3"},
        ],
        cost_rows=[
            {"system": "Ours-Full", "run_id": "r1", "stage": "S2",
             "tokens_in": 100, "tokens_out": 50, "calls": 1, "usd": 0.01, "seconds": 1},
        ],
        entity_meta=[
            {"entity_id": "u/p/guercino", "name_en": "Guercino", "name_zh": "圭尔奇诺",
             "aliases": "", "source_units": "chp-7:s1;chp-7:s30", "description": "Painter in Rome.",
             "origin": "book", "prov_ids": ""},
            {"entity_id": "u/w/petronilla", "name_en": "Saint Petronilla", "name_zh": "",
             "aliases": "", "source_units": "chp-7:s1", "description": "Altarpiece.",
             "origin": "book", "prov_ids": ""},
            {"entity_id": "u/p/gregory", "name_en": "Pope Gregory XV", "name_zh": "",
             "aliases": "", "source_units": "chp-7:s1;chp-7:s30", "description": "Pope.",
             "origin": "book", "prov_ids": ""},
            {"entity_id": "u/a/treccani", "name_en": "Treccani", "name_zh": "",
             "aliases": "", "source_units": "", "description": "",
             "origin": "external", "prov_ids": "prov-1"},
        ],
        relation_meta=[
            {"relation_id": "r_win_book", "undirected": "false", "source_units": "chp-7:s1",
             "description": "", "origin": "book", "prov_ids": ""},
            {"relation_id": "r_tail_book", "undirected": "false", "source_units": "chp-7:s30",
             "description": "", "origin": "book", "prov_ids": ""},
            {"relation_id": "r_ext_1", "undirected": "false", "source_units": "",
             "description": "", "origin": "external", "prov_ids": "prov-1"},
            {"relation_id": "r_ext_2", "undirected": "false", "source_units": "",
             "description": "", "origin": "external", "prov_ids": "prov-2"},
        ],
        mentions=[
            {"mention_id": "m1", "entity_id": "u/p/guercino", "segment_id": "chp-7:s1",
             "surface_form": "Guercino", "start_char": 0, "end_char": 8},
            {"mention_id": "m2", "entity_id": "u/w/petronilla", "segment_id": "chp-7:s1",
             "surface_form": "Saint Petronilla", "start_char": 17, "end_char": 33},
            {"mention_id": "m3", "entity_id": "u/p/gregory", "segment_id": "chp-7:s1",
             "surface_form": "Pope Gregory XV", "start_char": 38, "end_char": 53},
        ],
        # 合规样例须带段表：严格门禁要求实体/关系/提及引用的段都在其中；窗口归属不读段表
        source_units=[
            {"unit_id": "chp-7:s1", "text": "Guercino painted Saint Petronilla for Pope Gregory XV in Rome, admired by Treccani."},
            {"unit_id": "chp-7:s30", "text": "Much later in chapter tail Guercino met Pope Gregory XV again."},
        ],
        external_provenance=[
            {"prov_id": "prov-1", "target_id": "r_ext_1", "source_name": "Treccani DBI",
             "url_or_id": "https://www.treccani.it/enciclopedia/guercino",
             "accessed_date": "2026-11-26", "excerpt_quote": "Commissioned by Gregory XV.",
             "sha256": _quote_hash("Commissioned by Gregory XV.")},
            {"prov_id": "prov-2", "target_id": "r_ext_2", "source_name": "Treccani DBI",
             "url_or_id": "https://www.treccani.it/enciclopedia/guercino",
             "accessed_date": "2026-11-26", "excerpt_quote": "Entry in DBI.",
             "sha256": _quote_hash("Entry in DBI.")},
            {"prov_id": "prov-3", "target_id": "u/a/treccani", "source_name": "Treccani DBI",
             "url_or_id": "https://www.treccani.it/",
             "accessed_date": "2026-11-26", "excerpt_quote": "Istituto Treccani.",
             "sha256": _quote_hash("Istituto Treccani.")},
        ],
    )

    # 1) 严格验收门禁零错误通过
    gate = runpack.validate(run_dir, strict_ours=True)
    assert gate == {"errors": [], "warnings": []}

    # 2) 窗口子图裁剪：保留 3 个书内实体与 2 条两端都在窗口内的书内边；纯外部实体 Treccani 虽在窗口文本里出现，也不混入
    proj = window_scope.project_run_to_window(run_dir, wdir, chapters=(7,))
    assert set(proj["entities"]) == {"u/p/guercino", "u/w/petronilla", "u/p/gregory"}
    assert [r["relation_id"] for r in proj["relations"]] == ["r_win_book", "r_tail_book"]
    ext = proj["external_expansion"]
    assert ext["external_entities_total"] == 1
    assert ext["external_relations_total"] == 2
    assert ext["external_relations_touching_window"] == 2
    assert ext["external_provenance_rate"] == 1.0
    assert ext["external_ungrounded_endpoint_rate"] == 0.0

    # 3) 规则层评分：实体全对；窗口内的书内边有 2 条而金标只有 1 条，多出的 r_tail_book 是假阳性；
    #    两条外部边只进扩展统计，绝不混算成 FP
    from experiments.expkit.analysis import spans
    gold_dir = tmp_path / "gold"
    gold_dir.mkdir()
    gold = {
        "entities": {
            "g1": {"gold_id": "g1", "type": "person"},
            "g2": {"gold_id": "g2", "type": "work"},
            "g3": {"gold_id": "g3", "type": "person"},
        },
        "relations": [
            {"id": "gr1", "subj": "g2", "obj": "g1", "pred": "created_by", "dir": "->"},
        ],
        "matches": [
            {"system": "Ours-Full", "run_id": "r1", "gold_id": "g1", "sys_id": "u/p/guercino", "confirmed": "true"},
            {"system": "Ours-Full", "run_id": "r1", "gold_id": "g2", "sys_id": "u/w/petronilla", "confirmed": "true"},
            {"system": "Ours-Full", "run_id": "r1", "gold_id": "g3", "sys_id": "u/p/gregory", "confirmed": "true"},
        ],
        "span_resolver": spans.make_resolver(sources),
    }
    scored = rule_layer.score_run(run_dir, gold, windows_dir=wdir)
    assert scored["entity"]["precision"] == 1.0 and scored["entity"]["f1"] == 1.0
    assert scored["relation"]["endpoint_pair"]["tp"] == 1 and scored["relation"]["endpoint_pair"]["fp"] == 1
    assert scored["relation"]["strict"]["precision"] == 0.5
    assert scored["relation"]["strict"]["f1"] == pytest.approx(2 / 3)
    assert scored["evidence_localization"] == {"localized": 2, "total": 2, "rate": 1.0}
    assert scored["external_expansion"]["external_relations_total"] == 2

    # 4) 单盲池化抽样：窗口内没被金标覆盖的书内边（r_tail_book）进入盲审池，外部边不进
    (gold_dir / "entities.csv").write_text("gold_id,name,type\ng1,Guercino,person\ng2,Saint Petronilla,work\ng3,Pope Gregory XV,person\n", encoding="utf-8")
    (gold_dir / "relations.csv").write_text("id,subj,obj,pred,dir\ngr1,g2,g1,created_by,->\n", encoding="utf-8")
    (gold_dir / "entity_matches.csv").write_text(
        "system,run_id,gold_id,sys_id,match_type,confirmed\n"
        "Ours-Full,r1,g1,u/p/guercino,exact,true\n"
        "Ours-Full,r1,g2,u/w/petronilla,exact,true\n"
        "Ours-Full,r1,g3,u/p/gregory,exact,true\n",
        encoding="utf-8",
    )
    pool_res = blind_pool.build_blind_pool({"Ours-Full": run_dir}, gold_dir, wdir, tmp_path / "pool")
    assert pool_res["pool_size"] == 1
    with open(Path(pool_res["sheet_path"]), encoding="utf-8-sig", newline="") as fh:
        pooled = [(r["subj_name"], r["predicate"], r["obj_name"]) for r in csv.DictReader(fh)]
    assert pooled == [("Guercino", "advised", "Pope Gregory XV")]


def test_runpack_strict_ours_catches_unbacked_external_and_missing_segments(tmp_path: Path):
    bad_dir = tmp_path / "Ours-Full" / "r1"
    common.write_run_dir(
        bad_dir,
        entities=[{"entity_id": "e1", "name": "A", "type": "person"}],
        relations=[
            {"relation_id": "r_book", "subject_id": "e1", "object_id": "e1",
             "predicate": "friend_of", "direction": "<->", "origin": "book"},
            {"relation_id": "r_ext", "subject_id": "e1", "object_id": "e1",
             "predicate": "active_at", "direction": "->", "origin": "external"},
        ],
        qualifiers=[],
        evidence=[
            {"item_id": "r_ext", "source_file": "https://example.org", "source_span": "p1"},
        ],
        cost_rows=[{"system": "Ours-Full", "run_id": "r1", "stage": "S2",
                    "tokens_in": 1, "tokens_out": 1, "calls": 1, "usd": 0.01, "seconds": 1}],
        entity_meta=[{"entity_id": "e1", "name_en": "A", "name_zh": "", "aliases": "",
                      "source_units": "s1", "description": "", "origin": "book", "prov_ids": ""}],
        relation_meta=[
            {"relation_id": "r_book", "undirected": "false", "source_units": "", "description": ""},
            {"relation_id": "r_ext", "undirected": "false", "source_units": "", "description": ""},
        ],
        mentions=[{"mention_id": "m1", "entity_id": "e1", "segment_id": "s1",
                   "surface_form": "A", "start_char": 0, "end_char": 1}],
    )
    res = runpack.validate(bad_dir, strict_ours=True)
    assert any("source_units" in e for e in res["errors"])
    assert any("external_provenance.jsonl" in e for e in res["errors"])
    assert any("evidence.csv" in e and "origin=external" in e for e in res["errors"])


def test_e2_audit_score_stratified_weighting_and_origin_split(tmp_path: Path):
    adir = tmp_path / "audit"
    adir.mkdir()
    # 构造非等概分层抽样：book 母体 900 抽 2 全对（1.0），external 母体 100 抽 2 半对（0.5）
    # 未加权样本率 = 3/4 = 0.75；母体加权估计 = 0.9*1.0 + 0.1*0.5 = 0.95！
    (adir / "_meta.json").write_text(json.dumps({
        "seed": 20261030,
        "layers": {
            "fields": {"strata_population": {"book": 900, "external": 100}},
        },
    }), encoding="utf-8")
    with open(adir / "fields.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["occurrence_id", "origin", "value_supported", "origin_correct"])
        w.writeheader()
        w.writerows([
            {"occurrence_id": "f1", "origin": "book", "value_supported": "yes", "origin_correct": "yes"},
            {"occurrence_id": "f2", "origin": "book", "value_supported": "yes", "origin_correct": "yes"},
            {"occurrence_id": "f3", "origin": "external", "value_supported": "yes", "origin_correct": "yes"},
            {"occurrence_id": "f4", "origin": "external", "value_supported": "no", "origin_correct": "yes"},
        ])
    summary = audit_score.score_audit(adir)
    vs = summary["layers"]["fields"]["value_supported"]
    assert vs["sample_rate"] == 0.75
    assert vs["stratified_rate"] == 0.95
    assert summary["layers"]["fields"]["origin_correct"]["sample_rate"] == 1.0
    assert summary["origin_split"]["fields"]["book"]["value_supported"]["sample_rate"] == 1.0
    assert summary["origin_split"]["fields"]["external"]["value_supported"]["sample_rate"] == 0.5
    audit_score.write_outputs(summary, tmp_path / "e2_out")
    assert (tmp_path / "e2_out" / "audit_summary.md").exists()


def test_e3_qa_excludes_external_and_retrieval_kb_scopes(tmp_path: Path):
    names = {
        "units/works/w1": ("祭坛画", "Altarpiece"),
        "units/persons/g1": ("桂尔奇诺", "Guercino"),
        "units/persons/g2": ("里奇", "Ricciardi"),
    }
    rels = [
        {"relation_id": "r_book", "subject_ku_id": "units/works/w1", "object_ku_id": "units/persons/g1",
         "predicate": "created_by", "time": "1665", "role": "", "scope": "",
         "origin": "book", "status": "formal", "source_id": "s1",
         "source_file": "02-sources/02-Markdown/07_CHP-7.md", "source_span": "L10-12"},
        # 外部 URL 关系即使有 source_file + source_span + time，也绝不进入单跳/多跳/限定题
        {"relation_id": "r_ext", "subject_ku_id": "units/works/w1", "object_ku_id": "units/persons/g2",
         "predicate": "commissioned_by", "time": "1664", "role": "patron", "scope": "",
         "origin": "external", "status": "formal", "source_id": "s2",
         "source_file": "https://www.cini.it/entry", "source_span": "人物简介段"},
    ]
    singles = qa.gen_single_hop(rels, names, n=5, seed=7)
    assert [q["provenance"]["kb_refs"] for q in singles] == [["r_book"]]
    multis = qa.gen_multi_hop(rels, names, n=5, seed=7)
    assert multis == []
    quals = qa.gen_qualifier(rels, names, n=5, seed=7)
    assert [q["provenance"]["kb_refs"] for q in quals] == [["r_book"]]

    # KB 序列化双口径与引证透传
    td = tmp_path / "tables"
    td.mkdir()
    with open(td / "relations.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rels[0].keys()))
        w.writeheader()
        w.writerows(rels)
    (td / "book-statements.jsonl").write_text("", encoding="utf-8")
    (td / "segments.jsonl").write_text("", encoding="utf-8")

    book_facts = retrieval.serialize_kb_facts(td, names, kb_scope="book")
    all_facts = retrieval.serialize_kb_facts(td, names, kb_scope="all")
    assert [f["fact_id"] for f in book_facts] == ["r_book"]
    assert {f["fact_id"] for f in all_facts} == {"r_book", "r_ext"}

    # 验证 qa_answer._norm_items -> qa_rule.score_rows 引证可定位率与外部引证分桶
    normed = qa_answer._norm_items([{"item": f} for f in all_facts])
    rows = [{"question_id": "q1", "qtype": "single", "answer": "Guercino [1] [2]",
             "gold_aliases": ["Guercino"], "citations": [1, 2]}]
    loc = qa_rule.score_rows(
        rows,
        contexts={"q1": normed},
        resolver=lambda sf, ss: "ok" if sf.endswith(".md") else None,
    )["citation_locatable"]
    assert loc["n"] == 1 and loc["locatable"] == 1 and loc["rate"] == 1.0
    assert loc["external_citations"] == 1


def test_e4_prepare_sandboxes_and_perturb_invariance_cli(tmp_path: Path, monkeypatch):
    e4_work = tmp_path / "e4_sandboxes"
    monkeypatch.setattr(prepare_e4, "E4_WORK", e4_work)
    monkeypatch.setattr(prepare_e4, "BASE", e4_work / "_base")
    boxes = prepare_e4.assemble_all(date_tag="20261126", from_worktree=True)
    assert len(boxes) == 6  # 全局减负整合版默认仅生成 6 个排版中性扰动沙箱
    raw_ch7 = (prepare_e4.REPO / "02-sources/02-Markdown/07_CHP-7.md").read_text(encoding="utf-8")
    pert_ch7 = (e4_work / "perturb/headers-p1/02-sources/02-Markdown/07_CHP-7.md").read_text(encoding="utf-8")
    assert pert_ch7 != raw_ch7 and "〔page-header〕" in pert_ch7

    # 验证 stability CLI 一次跑通交付物轮间稳定性 + perturb_invariance
    e4_runs = tmp_path / "runs_e4"
    bdir = tmp_path / "Ours-Full" / "r1"
    bdir2 = tmp_path / "Ours-Full" / "r2"
    pdir = e4_runs / "perturb" / "reflow-p1"
    for d in (bdir, bdir2, pdir):
        d.mkdir(parents=True)
        (d / "entities.csv").write_text("entity_id,name,type\ne1,Guercino,person\n", encoding="utf-8")
        (d / "relations.csv").write_text(
            "relation_id,subject_id,object_id,predicate,direction,origin\nr1,e1,e1,friend_of,<->,book\n",
            encoding="utf-8",
        )
        (d / "cost.jsonl").write_text('{"system":"Ours-Full","usd":0.1}\n', encoding="utf-8")
    mdir = tmp_path / "pmatches"
    mdir.mkdir()
    (mdir / "reflow-p1.csv").write_text("gold_id,sys_id,confirmed\ne1,e1,true\n", encoding="utf-8")
    out_s = tmp_path / "stab_out"
    stability.main([
        "--runs", str(e4_runs),
        "--deliverable-runs", str(tmp_path / "Ours-Full"),
        "--out", str(out_s),
        "--perturb-baseline", str(bdir),
        "--perturb-matches-dir", str(mdir),
    ])
    sjson = json.loads((out_s / "stability.json").read_text(encoding="utf-8"))
    assert sjson["deliverable_repeat"]["entity_matched_mean"] == 1.0
    assert sjson["perturb_invariance"]["reflow-p1"]["entity_matched_fraction"] == 1.0
    assert sjson["perturb_invariance"]["reflow-p1"]["relations_jaccard"] == 1.0
