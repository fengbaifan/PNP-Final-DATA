"""总控命令行（`python -m experiments`）的几处入口行为。

- 不带裁判的确定性评分只依赖装置的基础依赖：裁判层才装得上的包装不上，也要能跑完；
- 自动查找与缺省值不悄悄换成别的对象：GraphRAG 索引目录里要真有索引文件，E4 基线轮次要找得到，两条轨都正式的系统要指明轨；
- `status` 里各类数据的位置由 `--data-root` 决定，读过的表随手关掉。
"""
from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import warnings
from pathlib import Path

import pytest

from gold_fixture import make_entity, make_page, make_statement, write_custom_gold, write_pages

from experiments import cli as exp_cli
from experiments.expkit import matrix
from experiments.expkit.stability import perturb_match
from experiments.runners import common
from experiments.scoring import stability

REPO = Path(__file__).resolve().parents[1]

S169, S170, S361 = "chp-7:p169", "chp-7:p170", "chp-15:p361"
SEGMENTS = {
    7: [(S169, "Guercino painted Saint Petronilla for Pope Gregory XV in Rome."),
        (S170, "Caravaggio worked in Rome.")],
    15: [(S361, "Bernini designed the Baldachin for Pope Urban VIII.")],
}
COST = {"stage": "extract", "tokens_in": 1, "tokens_out": 1, "calls": 1, "usd": 0.0, "seconds": 1.0}


P169 = make_page("c7-01", "Guercino painted Saint Petronilla for Pope Gregory XV in Rome.", segment_id=S169)
P170 = make_page("c7-02", "Caravaggio worked in Rome.", segment_id=S170)
P361 = make_page("c15-01", "Bernini designed the Baldachin for Pope Urban VIII.", segment_id=S361)
GUERCINO = make_entity(P169, 1, "Guercino", "person", ["Guercino"])
PETRONILLA = make_entity(P169, 2, "Saint Petronilla", "work", ["Saint Petronilla"])
BERNINI = make_entity(P361, 1, "Bernini", "person", ["Bernini"])
CREATED = make_statement(P169, 1, PETRONILLA["id"], "created_by", GUERCINO["id"], "Guercino painted Saint Petronilla")


def _pair(gold_id, sys_id):
    chapter = int(gold_id[1:2])
    return {"track": "glm", "system": "Twostage", "run_id": "r1", "chapter": chapter, "gold_id": gold_id,
            "sys_id": sys_id, "match_type": "exact", "tier": "tier1_exact", "confirmed": True, "reason": "init"}


def _write_small_experiment(root: Path) -> dict:
    """两章窗口、一份金标和一个系统的一轮运行：够总控命令行把不带裁判的评分空跑一遍。"""
    windows = write_pages(root / "windows", [P169, P170, P361])
    gold = write_custom_gold(root / "gold", [GUERCINO, PETRONILLA, BERNINI], [CREATED], matches=[
        _pair(GUERCINO["id"], "e1"), _pair(PETRONILLA["id"], "e2"), _pair(BERNINI["id"], "e3")])

    common.write_run_dir(
        root / "runs" / "glm" / "Twostage" / "r1",
        entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"},
                  {"entity_id": "e2", "name": "Saint Petronilla", "type": "work"},
                  {"entity_id": "e3", "name": "Bernini", "type": "person"}],
        relations=[{"relation_id": "x1", "subject_id": "e2", "object_id": "e1",
                    "predicate": "created_by", "direction": "->", "origin": "book"}],
        qualifiers=[], evidence=[], cost_rows=[{"system": "Twostage", **COST}],
    )
    return {"data": root, "runs": str(root / "runs"), "gold": str(gold), "windows": str(windows),
            "scores": str(root / "scores"), "reports": str(root / "reports")}


def _cli_output(argv: list[str], capsys) -> str:
    with pytest.raises(SystemExit) as exc:
        exp_cli.main(argv)
    assert exc.value.code == 0
    return capsys.readouterr().out


# ---------- 不带裁判的确定性评分：不依赖裁判层才装的包 ----------

WITHOUT_JUDGE_PACKAGES = r"""
import importlib, json, sys
for name in ("pydantic", "deepeval"):       # 让 import 它们的语句直接失败，如同没装
    sys.modules[name] = None
from experiments.cli import main
for module in ("experiments.scoring.judge_layer", "experiments.scoring.qa_rule", "experiments.scoring.audit_score",
               "experiments.expkit.match.cli_match", "experiments.expkit.goldbuild.blind_pool"):
    importlib.import_module(module)
for argv in json.loads(sys.argv[1]):
    try:
        main(argv)
    except SystemExit as exc:
        if exc.code not in (0, None):
            raise
    print("DONE", argv[0])
"""


def test_commands_without_judges_run_when_the_judge_only_packages_are_missing(tmp_path):
    fx = _write_small_experiment(tmp_path)
    commands = [
        ["validate-matrix"],
        ["status", "--runs", fx["runs"], "--scores", fx["scores"], "--data-root", str(fx["data"])],
        ["eval", "--runs", fx["runs"], "--gold", fx["gold"], "--windows", fx["windows"],
         "--scores-root", fx["scores"], "--reports-root", fx["reports"], "--skip-judges", "--no-llm-match"],
        ["report", "--runs", fx["runs"], "--gold", fx["gold"], "--windows", fx["windows"],
         "--scores-root", fx["scores"], "--reports-root", fx["reports"]],
        ["diagnose", "--system", "Twostage", "--track", "glm", "--run-id", "r1",
         "--runs", fx["runs"], "--gold", fx["gold"], "--windows", fx["windows"]],
    ]

    r = subprocess.run(
        [sys.executable, "-c", WITHOUT_JUDGE_PACKAGES, json.dumps(commands)],
        cwd=REPO, capture_output=True, encoding="utf-8",
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )

    assert r.returncode == 0, r.stderr[-1500:]
    assert r.stdout.count("DONE ") == len(commands)
    assert (tmp_path / "scores" / "synth-draft" / "e1" / "rule_layer.json").is_file()
    assert (tmp_path / "reports" / "synth-draft" / "e1_main_table.md").is_file()


# ---------- 自动查找与缺省值：不悄悄换成别的对象 ----------

@pytest.mark.parametrize(
    "left_behind",
    [
        [],                                          # 中断的一轮只留下一个空 output 目录
        ["entities.parquet"],                        # 索引写到一半
    ],
)
def test_graphrag_index_lookup_ignores_a_run_whose_output_dir_is_not_a_usable_index(tmp_path, monkeypatch, left_behind):
    monkeypatch.chdir(tmp_path)
    runs = tmp_path / "experiments" / ".work" / "graphrag" / "glm"
    good = runs / "r1-20261128" / "output"
    good.mkdir(parents=True)
    for name in ("entities.parquet", "relationships.parquet", "text_units.parquet"):
        (good / name).write_bytes(b"")
    newer = runs / "r2-20261130" / "output"          # 名字排在最后，会被最先看到
    newer.mkdir(parents=True)
    for name in left_behind:
        (newer / name).write_bytes(b"")

    found = exp_cli._auto_find_framework_dir("graphrag", "glm", True)

    assert found is not None and found.resolve() == good.resolve()


def test_e3_run_refuses_when_the_only_graphrag_run_has_no_index(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "experiments" / ".work" / "graphrag" / "glm" / "r1-x" / "output").mkdir(parents=True)

    with pytest.raises(SystemExit, match="未找到 GraphRAG 索引目录"):
        exp_cli.main(["e3-run", "--conditions", "GraphRAG", "--track", "glm", "--dry-cmd"])


def test_e3_run_demands_a_declared_model_version(capsys):
    """E3 正式作答与其他参评系统的运行同一要求：模型版本代号须已写明，由作答命令自己检查。"""
    with pytest.raises(SystemExit) as exc:
        exp_cli.main(["e3-run", "--conditions", "ClosedBook", "--dry-cmd"])
    assert exc.value.code == 0
    assert " --require-pinned-snapshot" in capsys.readouterr().out


def test_e4_eval_refuses_when_no_round_matches_the_requested_baseline(tmp_path, monkeypatch):
    """扰动对比要拿基线轮作参照；找不到所指的那一轮就停下，不拿排在最前的轮次顶替。"""
    entities = [{"entity_id": "e1", "name": "Guercino", "type": "person"}]
    for run_id in ("r1", "r2"):
        common.write_run_dir(tmp_path / "runs" / "glm" / "Ours-Full" / run_id, entities=entities, relations=[],
                             qualifiers=[], evidence=[], cost_rows=[{"system": "Ours-Full", **COST}])
    common.write_run_dir(tmp_path / "e4" / "perturb" / "reflow-p1", entities=entities, relations=[],
                         qualifiers=[], evidence=[], cost_rows=[{"system": "E4-perturb", **COST}])
    handed_on = {}
    monkeypatch.setattr(perturb_match, "build_perturb_matches", lambda *a, **k: handed_on.setdefault("matches", a))
    monkeypatch.setattr(stability, "main", lambda argv: handed_on.setdefault("stability", argv))

    with pytest.raises(SystemExit, match="r9"):
        exp_cli.main(["e4-eval", "--track", "glm", "--runs", str(tmp_path / "runs"),
                      "--e4-runs", str(tmp_path / "e4"), "--scores-root", str(tmp_path / "scores"),
                      "--baseline-run-id", "r9"])

    assert handed_on == {}                        # 没有拿别的轮次顶替基线接着往下算


@pytest.mark.parametrize("system", ["Onestep", "Twostage", "GraphRAG", "LightRAG", "Ours-Full"])
def test_run_asks_for_the_track_when_the_system_is_on_both_formal_tracks(system, capsys):
    spec = matrix.load_systems()[system]
    assert {t for t, ts in spec.tracks.items() if ts.rounds > 0 and not ts.optional} == {"deepseek", "glm"}

    with pytest.raises(SystemExit, match="--track"):
        exp_cli.main(["run", "--system", system, "--run-id", "r1-x", "--dry-cmd"])


def test_run_defaults_to_the_track_the_system_only_runs_on(capsys):
    out = _cli_output(["run", "--system", "Ours-2Stage", "--run-id", "r1-x", "--dry-cmd"], capsys)

    assert "Ours-2Stage r1-x --track glm" in out


def test_run_defaults_to_the_only_formal_track_when_the_other_is_an_optional_zero_round_one(capsys):
    """SingleShot-Contract 的 deepseek 轨是 0 轮的可选项，正式矩阵里只有 glm 轨：缺省应当是 glm。"""
    out = _cli_output(["run", "--system", "SingleShot-Contract", "--run-id", "r1-x", "--dry-cmd"], capsys)

    # 命令行经 shlex.quote 打印，含反斜杠的路径带单引号；去掉引号再比对
    assert "--role singleshot_contract_main" in out and "singleshot_contract_deepseek" not in out
    assert f"--out-root {Path('experiments/data/runs') / 'glm'}" in out.replace("'", "")


def test_e3_eval_leaves_the_judge_list_to_the_config_unless_one_is_given(tmp_path, monkeypatch):
    """总控不替裁判层写死名单：没给 --judges 就不传，由 judges.json 决定用哪些裁判。"""
    from experiments.scoring import judge_layer, qa_rule, report_tables

    run = tmp_path / "qa" / "KB" / "answer_open" / "r1"
    run.mkdir(parents=True)
    (run / "answers.csv").write_text("question_id,condition,answer\nq1,KB,Guercino\n", encoding="utf-8")
    qa_path = tmp_path / "qa.jsonl"
    qa_path.write_text(json.dumps({"question_id": "q1", "qtype": "single"}) + "\n", encoding="utf-8")
    handed_on = []
    monkeypatch.setattr(qa_rule, "main", lambda argv: None)
    monkeypatch.setattr(judge_layer, "main", lambda argv: handed_on.append(argv))
    monkeypatch.setattr(report_tables, "build_all_reports",
                        lambda *args, **kwargs: {"e1_systems": [], "e3_qa": {"rows": []}})
    argv = ["e3-eval", "--conditions", "KB", "--qa", str(qa_path), "--runs-qa", str(tmp_path / "qa"),
            "--scores-root", str(tmp_path / "scores"), "--reports-root", str(tmp_path / "reports")]

    for extra in ([], ["--judges", "jz"]):
        with pytest.raises(SystemExit) as exc:
            exp_cli.main(argv + extra)
        assert exc.value.code == 0

    assert [("--judges" in a) for a in handed_on] == [False, True]
    assert handed_on[1][handed_on[1].index("--judges") + 1] == "jz"


# ---------- status：数据位置由 --data-root 决定，读过的表关掉 ----------

def test_status_reads_gold_and_audit_from_the_data_root_not_from_the_runs_parent(tmp_path, capsys):
    data = tmp_path / "data"
    (data / "audit").mkdir(parents=True)
    (data / "audit" / "entities.csv").write_text("id,subject_ku_id\ne1,units/x\n", encoding="utf-8")
    (data / "gold" / "qa").mkdir(parents=True)
    (data / "gold" / "qa" / "qa.jsonl").write_text(
        json.dumps({"question_id": "q1", "qtype": "single", "question": "Who?", "gold_answer": "Guercino"}) + "\n",
        encoding="utf-8")
    (data / "gold" / "adjudicated").mkdir(parents=True)
    for name in ("entities.jsonl", "statements.jsonl"):
        (data / "gold" / "adjudicated" / name).write_text("", encoding="utf-8")
    (data / "runs" / "glm").mkdir(parents=True)             # 只看 glm 一条轨的运行目录

    out = _cli_output(["status", "--runs", str(data / "runs" / "glm"),
                       "--scores", str(data / "out" / "scores"), "--data-root", str(data)], capsys)

    assert "entities    : rows=1 " in out
    assert "qa.jsonl: 1 题" in out
    assert "gold[adjudicated]: READY (matches=NO)" in out and "gold[pooled]: MISSING (matches=NO)" in out
    assert "gold[synth-draft]: MISSING" in out and "candidates: MISSING" in out


def test_status_closes_the_audit_sheets_it_counts(tmp_path, capsys):
    data = tmp_path / "data"
    (data / "audit").mkdir(parents=True)
    (data / "audit" / "entities.csv").write_text("id\ne1\ne2\n", encoding="utf-8")

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        out = _cli_output(["status", "--data-root", str(data)], capsys)

    assert "entities    : rows=2 " in out
    assert [str(w.message) for w in caught if issubclass(w.category, ResourceWarning)] == []


def test_status_reports_the_two_tables_and_matches_per_version(tmp_path, capsys):
    """各版本目录里两张表齐了才算 READY，匹配表另报；候选目录有汇总时报页数与候选数。"""
    data = tmp_path / "data"
    dry_run = data / "drafting" / "synth-draft"
    dry_run.mkdir(parents=True)
    for name in ("entities.jsonl", "statements.jsonl", "entity_matches.csv"):
        (dry_run / name).write_text("", encoding="utf-8")
    (data / "gold" / "adjudicated").mkdir(parents=True)
    (data / "gold" / "adjudicated" / "entities.jsonl").write_text("", encoding="utf-8")   # 只有一张表
    (data / "drafting" / "candidates").mkdir(parents=True)
    (data / "drafting" / "candidates" / "manifest.json").write_text(json.dumps({
        "pages": [{"page": "c7-01", "statements": 3}, {"page": "c7-02", "statements": 5}],
        "rejected_items": [], "failed": [{"page": "c15-01", "step": "entities", "role": "annot_a", "reasons": ["x"]}],
    }), encoding="utf-8")

    out = _cli_output(["status", "--data-root", str(data)], capsys)

    assert "gold[synth-draft]: READY (matches=YES)" in out
    assert "gold[adjudicated]: MISSING (matches=NO)" in out
    assert "candidates: 2 页、8 条候选断言，未生成 1 步" in out

