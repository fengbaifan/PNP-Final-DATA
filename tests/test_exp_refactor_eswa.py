"""ESWA 实验装置重构专项回归测试：声明式矩阵、双轨隔离、增量匹配、断点缓存、统计报表与总控 CLI。"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from experiments import cli as exp_cli
from experiments.expkit import matrix, run_bundle
from experiments.expkit.gate import stage1
from experiments.expkit.match import cli_match
from experiments.expkit.qa import qa, qa_lint
from experiments.expkit.runtime import cache as cache_mod
from experiments.runners import common
from experiments.runners.ours import prepare_ours
from experiments.scoring import fact_retention, judge_layer, report_tables, rule_layer


def test_declarative_matrix_is_consistent_with_models_and_manifest():
    assert matrix.validate_matrix_consistency() == []
    systems = matrix.load_systems()
    assert "SingleShot-Contract" in systems
    assert "Ours-2Stage" in systems
    assert matrix.is_schema_constrained("Onestep") is False
    assert matrix.is_schema_constrained("glm/SingleShot-Contract") is True
    assert matrix.has_line_evidence("Ours-Full") is True
    assert matrix.has_line_evidence("Ours-NoEvidence") is False


def test_dual_track_runs_discovery_incremental_upsert_and_immutable_runs(tmp_path: Path):
    wdir = tmp_path / "windows"
    wdir.mkdir()
    (wdir / "windows-ch7.csv").write_text(
        "segment_id,chapter,source_file,line_start,line_end,text\n"
        'chp-7:s1,7,07.md,1,2,"Guercino painted Saint Petronilla in Rome."\n',
        encoding="utf-8",
    )
    gold = tmp_path / "gold"
    gold.mkdir()
    (gold / "entities.csv").write_text(
        "gold_id,canonical_name,type,aliases_in_window,segment_ids\n"
        "g1,Guercino,person,Guercino,chp-7:s1\n"
        "g2,Rome,place,Rome,chp-7:s1\n",
        encoding="utf-8-sig",
    )
    (gold / "relations.csv").write_text(
        "id,subj,obj,pred,dir,segment_id\n"
        "gr1,g1,g2,active_at,->,chp-7:s1\n",
        encoding="utf-8-sig",
    )

    runs = tmp_path / "runs"
    for trk, place_type in (("deepseek", "institution"), ("glm", "place")):
        rdir = runs / trk / "Onestep" / "r1"
        common.write_run_dir(
            rdir,
            entities=[
                {"entity_id": "e1", "name": "Guercino", "type": "person"},
                {"entity_id": "e2", "name": "Rome", "type": place_type},
            ],
            relations=[
                {"relation_id": "r1", "subject_id": "e1", "object_id": "e2",
                 "predicate": "worked_in", "direction": "->", "origin": "book"}
            ],
            qualifiers=[],
            evidence=[],
            cost_rows=[{"system": "Onestep", "run_id": "r1", "stage": "onestep",
                        "tokens_in": 100, "tokens_out": 50, "calls": 1, "usd": 0.02, "cny": 0.02, "seconds": 1.0}],
        )
        common.write_run_meta(
            rdir, system="Onestep", run_id="r1", role=f"onestep_{trk}",
            role_cfg={"provider": trk, "model": "m", "model_track": trk, "snapshot_id": f"snap-{trk}"},
            sampling=common.sampling_record({}, "http"),
        )

    # 1) 先只匹配 deepseek 轨，再增量匹配 glm 轨——验证不会清空 deepseek 轨配对
    cli_match.main([
        "--runs", str(runs), "--gold", str(gold), "--windows", str(wdir),
        "--tracks", "deepseek", "--threshold", "0.5", "--no-llm", "--auto-confirm",
    ])
    cli_match.main([
        "--runs", str(runs), "--gold", str(gold), "--windows", str(wdir),
        "--tracks", "glm", "--threshold", "0.5", "--no-llm", "--auto-confirm",
    ])
    mrows = list(csv.DictReader(open(gold / "entity_matches.csv", encoding="utf-8-sig")))
    assert {r["track"] for r in mrows} == {"deepseek", "glm"}
    assert len(mrows) == 4

    # 2) 规则层同时评双轨，且严禁向只读 runs/ 目录反向写 window_membership.json
    scores_ver = tmp_path / "scores" / "v1"
    rule_layer.main([
        "--runs", str(runs), "--gold", str(gold), "--windows", str(wdir),
        "--out", str(scores_ver / "e1"),
    ])
    assert not (runs / "deepseek" / "Onestep" / "r1" / "window_membership.json").exists()
    assert not (runs / "glm" / "Onestep" / "r1" / "window_membership.json").exists()
    assert (scores_ver / "e1" / "window_membership" / "deepseek__Onestep__r1.json").is_file()
    assert (scores_ver / "e1" / "entities_e1.md").is_file()

    rj = json.loads((scores_ver / "e1" / "rule_layer.json").read_text(encoding="utf-8"))
    # deepseek 轨把 Rome 标成了 institution（1 处 type_error），glm 轨标成了 place（严格全对）
    assert rj["deepseek/Onestep"]["r1"]["entity"]["type_errors"] == 1
    assert rj["glm/Onestep"]["r1"]["entity"]["f1"] == 1.0

    # 3) 生成 ESWA 报表与细粒度错误诊断单
    rep_dir = tmp_path / "reports" / "v1"
    bundle = report_tables.build_all_reports(
        scores_ver, rep_dir, runs_root=runs, gold_dir=gold, windows_dir=wdir, n_boot=100
    )
    assert len(bundle["e1_systems"]) == 2
    assert (rep_dir / "e1_main_table.md").is_file()
    assert (rep_dir / "error_diagnosis.md").is_file()
    diag_md = (rep_dir / "error_diagnosis.md").read_text(encoding="utf-8")
    assert "institution" in diag_md and "Rome" in diag_md


def test_fact_retention_rejects_empty_runs_directory_explicitly(tmp_path: Path):
    empty_runs = tmp_path / "runs"
    empty_runs.mkdir()
    gold = tmp_path / "gold"
    gold.mkdir()
    (gold / "statements.csv").write_text("statement_id,statement_kind,subj,obj\n", encoding="utf-8-sig")
    (gold / "entity_matches.csv").write_text("gold_id,sys_id,confirmed\n", encoding="utf-8-sig")
    (tmp_path / "judges.json").write_text('{"dispute_score_gap": 0.5}', encoding="utf-8")

    with pytest.raises(ValueError, match="未找到任何有效运行轮次"):
        fact_retention.main([
            "--runs", str(empty_runs), "--gold", str(gold),
            "--out", str(tmp_path / "out"), "--config", str(tmp_path / "judges.json"),
        ])


def test_sqlite_checkpoint_cache_isolates_namespaces_and_preserves_retry_slots(tmp_path: Path):
    db = tmp_path / "cache.sqlite3"
    calls = []

    class DummyInner:
        model = "test-model"
        cfg = {"provider": "deepseek", "model": "test-model", "snapshot_id": "v1"}

        def chat(self, messages, temperature=0.0, max_tokens=None, json_schema=None):
            calls.append(messages[0]["content"])
            idx = len(calls)
            return f'{{"attempt": {idx}}}', {"prompt_tokens": 10, "completion_tokens": 5}

        def cost_row(self, usage, **kw):
            return {"usd": 0.01, **kw}

    # 第一轮运行中断模拟：块1正常，块2连续两次同 prompt 调用（重试）
    c1 = cache_mod.CachedClient(DummyInner(), namespace="Twostage:r1", cache_path=db)
    r_a1, _ = c1.chat([{"role": "user", "content": "chunk-1"}])
    r_b1, _ = c1.chat([{"role": "user", "content": "chunk-2"}])
    r_b2, _ = c1.chat([{"role": "user", "content": "chunk-2"}])
    assert (r_a1, r_b1, r_b2) == ('{"attempt": 1}', '{"attempt": 2}', '{"attempt": 3}')
    assert len(calls) == 3

    # 同一 r1 崩溃后续跑：前三次调用 100% 命中本地 SQLite，块3才发真实请求
    c1_resume = cache_mod.CachedClient(DummyInner(), namespace="Twostage:r1", cache_path=db)
    assert c1_resume.chat([{"role": "user", "content": "chunk-1"}])[0] == '{"attempt": 1}'
    assert c1_resume.chat([{"role": "user", "content": "chunk-2"}])[0] == '{"attempt": 2}'
    assert c1_resume.chat([{"role": "user", "content": "chunk-2"}])[0] == '{"attempt": 3}'
    assert c1_resume.cache_hits == 3 and len(calls) == 3
    assert c1_resume.chat([{"role": "user", "content": "chunk-3"}])[0] == '{"attempt": 4}'
    assert len(calls) == 4

    # 独立轮次 r2 绝不复用 r1 缓存
    c2 = cache_mod.CachedClient(DummyInner(), namespace="Twostage:r2", cache_path=db)
    assert c2.chat([{"role": "user", "content": "chunk-1"}])[0] == '{"attempt": 5}'
    assert c2.cache_hits == 0


def test_qa_normalize_collapses_ocr_newlines_and_matches_leading_the_article(tmp_path: Path):
    assert qa.score_single("Mattia Preti", ["Mattia\nPreti"]) == 1
    assert qa.score_single("Bentivoglio", ["the Bentivoglio"]) == 1
    assert qa.score_single("The Bentivoglio family", ["the Bentivoglio"]) == 1

    qa_file = tmp_path / "qa.jsonl"
    qa_file.write_text(
        json.dumps({
            "question_id": "q1",
            "qtype": "single",
            "question": "Who painted\nthe ceiling?",
            "gold_answer": "Mattia\nPreti",
            "gold_aliases": ["Mattia\nPreti", "the Calabrese"],
            "provenance": {},
        }, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    rep = qa_lint.lint_qa_dataset(qa_file)
    assert rep["issue_counts"]["embedded_newline"] == 1
    assert rep["issue_counts"]["article_only_alias"] == 1

    cleaned, n_fixed = qa_lint.sanitize_qa_rows([json.loads(qa_file.read_text(encoding="utf-8"))])
    assert n_fixed == 1
    assert cleaned[0]["gold_answer"] == "Mattia Preti"
    assert "Calabrese" in cleaned[0]["gold_aliases"]


def test_prepare_ours_nocontext_strips_headings_structurally(tmp_path: Path):
    box = tmp_path / "box"
    (box / "01-domain").mkdir(parents=True)
    (box / ".agents" / "skills" / "ingest").mkdir(parents=True)
    (box / "01-domain" / "taxonomy-registry.md").write_text(
        "# 对象表达类型\n\n| type | 内容 |\n|---|---|\n| person | 人物 |\n\n"
        "## 按语境辨认边界（REV-016）\n\n- 即使这里改了措辞也能按标题裁掉。\n\n"
        "## 家族、成员与家户（REV-036）\n\n- 第二节语境规则。\n\n"
        "类型数量不是提取配额，也不是完整性证明。\n",
        encoding="utf-8",
    )
    (box / ".agents" / "skills" / "ingest" / "SKILL.md").write_text(
        "---\nname: ingest\n---\n\n# ingest\n正文说明。\n",
        encoding="utf-8",
    )
    trimmed = prepare_ours.apply_trim("Ours-NoContext", box)
    assert len(trimmed) == 2
    taxo_after = (box / "01-domain" / "taxonomy-registry.md").read_text(encoding="utf-8")
    assert "即使这里改了措辞也能按标题裁掉" not in taxo_after
    assert "类型数量不是提取配额" in taxo_after
    ing_after = (box / ".agents" / "skills" / "ingest" / "SKILL.md").read_text(encoding="utf-8")
    assert "[!IMPORTANT] Ours-NoContext 消融覆盖" in ing_after


def test_unified_cli_validate_and_dry_run_commands(capsys):
    with pytest.raises(SystemExit) as e1:
        exp_cli.main(["validate-matrix"])
    assert e1.value.code == 0

    with pytest.raises(SystemExit) as e2:
        exp_cli.main(["run", "--system", "SingleShot-Contract", "--track", "glm", "--run-id", "r1-test", "--dry-cmd"])
    assert e2.value.code == 0
    out = capsys.readouterr().out
    assert "singleshot_contract" in out and "singleshot_contract_main" in out and "--require-pinned-snapshot" in out


def test_stage2_gate_checks_dual_track_and_meta_consistency(tmp_path: Path):
    runs = tmp_path / "runs"
    # 造一个缺 _meta.json 的轮次，验证 Stage2-Run 门禁准确捕获
    d = runs / "deepseek" / "Onestep" / "r1-20261128"
    common.write_run_dir(
        d,
        entities=[{"entity_id": "e1", "name": "A", "type": "person"}],
        relations=[], qualifiers=[], evidence=[],
        cost_rows=[{"system": "Onestep", "stage": "s", "tokens_in": 1, "tokens_out": 1, "calls": 1, "usd": 0.1, "seconds": 1}],
    )
    res = stage1.check("Stage2-Run", runs_root=runs, tracks=("deepseek",))
    assert res["ok"] is False
    assert any("_meta.json" in m for m in res["missing"])
    assert any("Onestep: 第 2 轮" in m for m in res["missing"])


def test_e2_audit_dispute_adjudication_and_apply_audit_loop(tmp_path: Path):
    """验证 E2 断头路已闭合：diff_audit 保留上下文与预填列 -> 未裁决报错阻断 -> 填妥后 apply-audit 合表 -> audit_score 出分。"""
    from experiments.expkit.synth import cli_synth, diff as synth_diff
    from experiments.scoring import audit_score

    audit_dir = tmp_path / "audit"
    draft_a = tmp_path / "drafts" / "draft_a"
    draft_b = tmp_path / "drafts" / "draft_b"
    synth_dir = tmp_path / "synth"
    out_audit = tmp_path / "audit_adjudicated"
    for p in (audit_dir, draft_a, draft_b):
        p.mkdir(parents=True)

    (audit_dir / "_meta.json").write_text(
        json.dumps({"seed": 42, "layers": {"fields": {"strata_population": {"book": 10, "external": 10}}}}),
        encoding="utf-8",
    )
    (audit_dir / "fields.csv").write_text(
        "occurrence_id,ku_id,field_path,value,origin\n"
        "f1,u1,birth,1600,book\n"
        "f2,u2,ulan,5001,external\n",
        encoding="utf-8",
    )
    (draft_a / "fields.csv").write_text(
        "occurrence_id,ku_id,field_path,value,origin,value_supported,origin_correct,audit_note\n"
        "f1,u1,birth,1600,book,yes,yes,\n"
        "f2,u2,ulan,5001,external,yes,yes,\n",
        encoding="utf-8",
    )
    (draft_b / "fields.csv").write_text(
        "occurrence_id,ku_id,field_path,value,origin,value_supported,origin_correct,audit_note\n"
        "f1,u1,birth,1600,book,yes,yes,\n"
        "f2,u2,ulan,5001,external,no,yes,\n",
        encoding="utf-8",
    )

    synth_diff.diff_audit(
        draft_a / "fields.csv", draft_b / "fields.csv",
        key="occurrence_id", fields=["value_supported", "origin_correct"],
        layer="fields", out_dir=synth_dir,
    )
    dq_path = synth_dir / "disputes-fields.csv"
    dq_rows = list(csv.DictReader(open(dq_path, encoding="utf-8-sig")))
    assert len(dq_rows) == 1
    assert dq_rows[0]["ku_id"] == "u2"  # 原表上下文列已保留
    assert dq_rows[0]["human_origin_correct"] == "yes"  # 双侧一致列已自动预填
    assert dq_rows[0]["human_value_supported"] == ""    # 分歧列留空待人工填

    # 未填写 human_value_supported 时严格模式阻断
    with pytest.raises(ValueError, match="human_value_supported"):
        synth_diff.apply_audit_adjudication(audit_dir, synth_dir, out_audit, strict=True)

    # 人工填入裁决后通过 cli_synth apply-audit 合表并直接驱动 audit_score
    dq_rows[0]["human_value_supported"] = "yes"
    with open(dq_path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(dq_rows[0].keys()))
        w.writeheader()
        w.writerows(dq_rows)

    cli_synth.main(["apply-audit", "--audit", str(audit_dir), "--synth", str(synth_dir), "--out", str(out_audit)])
    scored = audit_score.score_audit(out_audit)
    assert scored["layers"]["fields"]["value_supported"]["sample_rate"] == 1.0
    assert scored["layers"]["fields"]["origin_correct"]["sample_rate"] == 1.0


def test_qa_unsupported_verification_sheet_roundtrip_and_framework_workdir_isolation(tmp_path: Path, capsys):
    qa_path = tmp_path / "qa.jsonl"
    meta_path = tmp_path / "qa.meta.json"
    qa_path.write_text(
        json.dumps({"question_id": "q-s1", "qtype": "single", "question": "Q?", "gold_answer": "A", "gold_aliases": ["A"], "provenance": {}}) + "\n"
        + json.dumps({
            "question_id": "q-u1", "qtype": "unsupported", "question": "A与B？",
            "gold_answer": "书内无据", "gold_aliases": [],
            "provenance": {"pair": ["G1", "G2"], "check": "no_edge", "human_book_verified": False},
        }, ensure_ascii=False) + "\n"
        + json.dumps({
            "question_id": "q-u2", "qtype": "unsupported", "question": "C与D？",
            "gold_answer": "书内无据", "gold_aliases": [],
            "provenance": {"pair": ["G3", "G4"], "check": "no_edge", "human_book_verified": False},
        }, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    meta_path.write_text(json.dumps({"generated": {"single": 1, "unsupported": 2}}), encoding="utf-8")

    sheet = tmp_path / "unsup.csv"
    exp_res = qa_lint.export_unsupported_sheet(qa_path, sheet)
    assert exp_res["total_unsupported"] == 2 and exp_res["already_verified"] == 0

    # 未填裁决阻断
    with pytest.raises(ValueError, match="未裁决"):
        qa_lint.apply_unsupported_sheet(qa_path, sheet)

    srows = list(csv.DictReader(open(sheet, encoding="utf-8-sig")))
    srows[0]["human_verdict"] = "verified_unsupported"
    srows[1]["human_verdict"] = "drop"
    with open(sheet, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(srows[0].keys()))
        w.writeheader()
        w.writerows(srows)

    app_res = qa_lint.apply_unsupported_sheet(qa_path, sheet)
    assert app_res["verified_unsupported"] == 1 and app_res["dropped"] == 1 and app_res["total_questions_after"] == 2
    after_rows = [json.loads(x) for x in qa_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    unsup_after = [r for r in after_rows if r["qtype"] == "unsupported"]
    assert len(unsup_after) == 1 and unsup_after[0]["provenance"]["human_book_verified"] is True

    # 验证 GraphRAG 双轨运行自动隔离 .work/graphrag/<track>/<run_id>
    with pytest.raises(SystemExit) as e_gr:
        exp_cli.main(["run", "--system", "GraphRAG", "--track", "deepseek", "--run-id", "r1-20261128", "--dry-cmd"])
    assert e_gr.value.code == 0
    out_cmd = capsys.readouterr().out.replace("\\", "/")
    assert "experiments/.work/graphrag/deepseek/r1-20261128" in out_cmd


def test_judge_runtime_client_property_and_cache_wrap(tmp_path: Path, monkeypatch):
    """核验修复 #1：JudgeLLM 暴露 .client 属性且 JudgeRuntime.build 默认缓存包装不再抛 AttributeError。"""
    from experiments.expkit.runtime import claude_cli
    from experiments.scoring import judge_layer

    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: "C:/fake/claude.exe")
    rt = judge_layer.JudgeRuntime.build(
        "judge_a",
        cache_namespace="test:judge_a",
    )
    assert rt.judge_llm is not None
    assert rt.judge_llm.client is rt.judge_llm._client
    wrapped = cache_mod.wrap_client(rt.judge_llm.client, namespace="test:judge_a", cache_path=tmp_path / "c.sqlite")
    rt.judge_llm.client = wrapped
    assert rt.judge_llm._client is wrapped


def _make_minimal_run(rdir: Path, sys_name: str, ent_name: str) -> None:
    common.write_run_dir(
        rdir,
        entities=[{"entity_id": "e1", "name": ent_name, "type": "person"}],
        relations=[],
        qualifiers=[],
        evidence=[],
        cost_rows=[{
            "system": sys_name, "stage": "extract", "tokens_in": 10, "tokens_out": 5,
            "calls": 1, "usd": 0.01, "seconds": 0.1,
        }],
    )


def test_eval_and_cli_match_preserve_human_confirmations(tmp_path: Path):
    """核验修复 #2：正式口径（无 --auto-confirm）下重跑 cli_match 或总控 eval 绝不抹空已确认配对。"""
    runs, gold, wins = tmp_path / "runs", tmp_path / "gold", tmp_path / "wins"
    wins.mkdir(parents=True); gold.mkdir(parents=True)
    (wins / "windows-ch7.csv").write_text(
        "segment_id,chapter,source_file,line_start,line_end,text\n"
        'chp-7:s1,7,02-sources/02-Markdown/07_CHP-7.md,1,2,"Salvator Rosa lived in Rome."\n',
        encoding="utf-8",
    )
    (gold / "entities.csv").write_text(
        "gold_id,canonical_name,type,aliases_in_window,segment_ids\n"
        "windows-ch7:G1,Salvator Rosa,person,Salvator Rosa,chp-7:s1\n",
        encoding="utf-8",
    )
    (gold / "relations.csv").write_text("id,subj,obj,pred,dir,segment_ids\n", encoding="utf-8")
    _make_minimal_run(runs / "glm" / "Onestep" / "r1-20261128", "Onestep", "Salvator Rosa")

    # 初次正式模式匹配（不带 --auto-confirm）：confirmed 为空
    cli_match.main(["--runs", str(runs), "--gold", str(gold), "--windows", str(wins), "--no-llm"])
    mpath = gold / "entity_matches.csv"
    rows = list(csv.DictReader(open(mpath, encoding="utf-8-sig")))
    assert len(rows) == 1 and rows[0]["confirmed"] == ""

    # 模拟人工审定确认 confirmed=true，并追加一条人工从歧义表提升的确认记录
    rows[0]["confirmed"] = "true"
    with open(mpath, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    # 1) 再次无 --auto-confirm 重跑 cli_match：已确认的 true 必须被继承保留
    cli_match.main(["--runs", str(runs), "--gold", str(gold), "--windows", str(wins), "--no-llm"])
    rows_after = list(csv.DictReader(open(mpath, encoding="utf-8-sig")))
    assert rows_after[0]["confirmed"] == "true"

    # 2) 运行总控 eval --version adjudicated：直接复用并成功跑通全套评分与报表
    with pytest.raises(SystemExit) as exc:
        exp_cli.main([
            "eval", "--version", "adjudicated",
            "--runs", str(runs), "--gold", str(gold), "--windows", str(wins),
            "--scores-root", str(tmp_path / "scores"),
            "--reports-root", str(tmp_path / "reports"),
            "--skip-judges", "--no-llm-match",
        ])
    assert exc.value.code == 0
    rows_eval = list(csv.DictReader(open(mpath, encoding="utf-8-sig")))
    assert rows_eval[0]["confirmed"] == "true"


def test_entity_strict_prf_penalizes_type_errors_and_triplet_gold_n_is_invariant():
    """核验修复 #3 与 #4：
    - #3：类型不符实体必须进入严格 P/R 分母（绝不允许 1 对 + 9 错型算成 100% 严格 F1）；
    - #4：三元组 gold_n 在金标空间按 (subj, obj, pred, dir) 去重，不因反向边或跨章同 sys_id 缩水，也不随 g2s 浮动。
    """
    from experiments.expkit.analysis import metrics

    gold_e = {"g1": {"type": "person"}, "g2": {"type": "place"}, "g3": {"type": "work"}}
    sys_e = {"s1": {"type": "person"}, "s2": {"type": "institution"}, "s3": {"type": "term"}, "s4": {"type": "person"}}
    # g1↔s1 类型对(tp=1)，g2↔s2 与 g3↔s3 类型均错(type_errors=2)，s4 未配对(fp=1, fn=0)
    m = [{"gold_id": "g1", "sys_id": "s1"}, {"gold_id": "g2", "sys_id": "s2"}, {"gold_id": "g3", "sys_id": "s3"}]
    ent_res = metrics.score_entities(gold_e, sys_e, m)
    assert ent_res["tp"] == 1 and ent_res["type_errors"] == 2 and ent_res["fp"] == 1 and ent_res["fn"] == 0
    assert abs(ent_res["precision"] - 0.25) < 1e-9          # 1 / |sys|(4)
    assert abs(ent_res["recall"] - 1 / 3) < 1e-9            # 1 / |gold|(3)
    assert ent_res["f1"] < ent_res["relaxed"]["f1"]

    # #4a: 非对称谓词同端点异方向（-> 与 <-）不得被合并吞分母
    gold_dir = [
        {"id": "r1", "subj": "g1", "obj": "g2", "pred": "cites", "dir": "->"},
        {"id": "r2", "subj": "g1", "obj": "g2", "pred": "cites", "dir": "<-"},
    ]
    r_full = metrics.score_relations(gold_dir, [], {"g1": "s1", "g2": "s2"})
    r_empty = metrics.score_relations(gold_dir, [], {})
    assert r_full["gold_triple_merged"] == 0
    assert r_full["strict"]["fn"] == 2 and r_empty["strict"]["fn"] == 2

    # #4b: 跨章金标实体映射到同一全书 sys_id 时，两条独立金标关系不得合并缩减分母
    gold_cross = [
        {"id": "r7", "subj": "ch7:g1", "obj": "ch7:g2", "pred": "active_at", "dir": "->"},
        {"id": "r15", "subj": "ch15:g1", "obj": "ch15:g2", "pred": "active_at", "dir": "->"},
    ]
    g2s_cross = {"ch7:g1": "u_person", "ch7:g2": "u_rome", "ch15:g1": "u_person", "ch15:g2": "u_rome"}
    r_cross = metrics.score_relations(
        gold_cross,
        [{"id": "sr1", "subj": "u_person", "obj": "u_rome", "pred": "active_at", "dir": "->"}],
        g2s_cross,
    )
    assert r_cross["gold_triple_merged"] == 0
    assert r_cross["aligned_triplet"]["aligned_gold_triplets"] == 2
    assert abs(r_cross["strict"]["recall"] - 0.5) < 1e-9


def test_cli_match_embed_flag_and_predicate_count_docs_sync(tmp_path: Path, monkeypatch):
    """核验修复 #6（cli_match --embed 向量召回不崩溃）与修复 #7（文档谓词数与 predicates.json 81 项一致）。"""
    from experiments.expkit import inputs
    from experiments.expkit.runtime import embed as embed_mod

    monkeypatch.setenv("EMB_API_KEY", "dummy")
    monkeypatch.setattr(
        embed_mod.EmbedClient,
        "embed",
        lambda self, texts: ([[1.0, 0.0] for _ in texts], {"prompt_tokens": len(texts)}),
    )
    runs, gold = tmp_path / "runs", tmp_path / "gold"
    gold.mkdir(parents=True)
    (gold / "entities.csv").write_text(
        "gold_id,canonical_name,type\nG1,Filippo Farsetti,person\n",
        encoding="utf-8",
    )
    _make_minimal_run(runs / "deepseek" / "Onestep" / "r1", "Onestep", "Farsetti")
    cli_match.main(["--runs", str(runs), "--gold", str(gold), "--no-llm", "--embed", "--auto-confirm"])
    assert (gold / "entity_matches.csv").is_file()

    # 护栏：禁止在 runs/ 顶层平铺无 track 的系统目录
    _make_minimal_run(tmp_path / "bad_flat_runs" / "Onestep" / "r1", "Onestep", "Farsetti")
    with pytest.raises(ValueError, match="非法顶层运行子目录"):
        run_bundle.iter_e1_runs(tmp_path / "bad_flat_runs")

    pred_cfg = json.loads((inputs.REPO_ROOT / "experiments/configs/predicates.json").read_text(encoding="utf-8"))
    assert len(pred_cfg["domain_range"]) == 81
    for doc_rel in ("experiments/README.md", "docs/experiments/ANALYSIS-PLAN.md", "GLOSSARY.md"):
        txt = (inputs.REPO_ROOT / doc_rel).read_text(encoding="utf-8")
        assert "59 个单向规范谓词" not in txt
        assert "81 个单向规范谓词" in txt
