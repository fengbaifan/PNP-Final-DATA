"""问答条件、E4 扰动变体与 E3 索引这三份清单只在 `configs/matrix.yaml` 里写一次，审计层另与层规格核对。

命令行、运行器与门禁都从配置取清单；哪一处又把清单抄回代码，改了矩阵它就跟不上。
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
import yaml

from experiments import cli as exp_cli
from experiments.expkit import matrix
from experiments.expkit.gate import stage1
from experiments.runners.e4 import prepare_e4
from experiments.runners.qa import qa_answer

MAIN_CONDITIONS = ("ClosedBook", "BookRAG", "KB", "BookPlusKB", "GraphRAG", "LightRAG")


@pytest.fixture
def declared(monkeypatch) -> dict:
    """matrix.yaml 的内存副本。改它，凡是从矩阵取清单的地方都应该跟着变。"""
    raw = copy.deepcopy(matrix.load_raw_matrix())
    monkeypatch.setattr(matrix, "load_raw_matrix", lambda path=matrix.MATRIX_PATH: raw)
    return raw


def _cli_output(argv: list[str], capsys) -> str:
    with pytest.raises(SystemExit) as exc:
        exp_cli.main(argv)
    assert exc.value.code == 0
    return capsys.readouterr().out


def test_e3_run_and_e3_eval_default_to_every_main_condition_declared_in_the_matrix(declared):
    declared["qa_conditions"]["ExtraCond"] = {"role": "answer_open"}

    for sub in ("e3-run", "e3-eval"):
        args = exp_cli.build_parser().parse_args([sub])
        assert args.conditions == ",".join((*MAIN_CONDITIONS, "ExtraCond")), sub


def test_status_counts_conditions_and_perturbations_as_declared(declared, tmp_path, capsys):
    declared["qa_conditions"]["ExtraCond"] = {"role": "answer_open"}
    declared["e4_perturbations"] = ["reflow-p1", "headers-p2"]

    out = _cli_output(["status", "--runs", str(tmp_path / "runs"), "--scores", str(tmp_path / "scores")], capsys)

    assert "E3 已产答条件 (0/7)" in out
    assert "E4 扰动变体 (0/2)" in out


def test_e3_run_takes_the_answer_role_from_the_condition_spec(declared, tmp_path, capsys):
    declared["qa_conditions"]["ClosedBook"]["role"] = "answer_closed_v2"

    out = _cli_output(
        ["e3-run", "--index-dir", str(tmp_path), "--conditions", "ClosedBook", "--dry-cmd"], capsys
    )

    assert "--answer-role answer_closed_v2" in out


def test_e3_commands_name_the_index_files_declared_in_the_matrix(declared, tmp_path, capsys):
    declared["e3_indexes"] = {"book": "book_v2.npz", "kb": "kb_v2.npz"}
    index_dir = tmp_path / "idx"

    # 命令行经 shlex.quote 打印，含反斜杠的路径会带单引号；去掉引号再比对
    built = _cli_output(["e3-index", "--index-dir", str(index_dir), "--dry-cmd"], capsys).replace("'", "")
    assert f"--out {index_dir / 'book_v2.npz'}" in built and f"--out {index_dir / 'kb_v2.npz'}" in built

    answered = _cli_output(
        ["e3-run", "--index-dir", str(index_dir), "--conditions", "BookRAG,KB,BookPlusKB", "--dry-cmd"], capsys
    ).replace("'", "")
    assert f"--book-index {index_dir / 'book_v2.npz'}" in answered
    assert f"--kb-index {index_dir / 'kb_v2.npz'}" in answered
    assert "book.npz" not in answered.replace("book_v2.npz", "")
    assert "kb.npz" not in answered.replace("kb_v2.npz", "")


def test_e3_run_refuses_a_condition_the_matrix_does_not_declare(declared, tmp_path):
    with pytest.raises(SystemExit, match="Undeclared"):
        exp_cli.main(["e3-run", "--index-dir", str(tmp_path), "--conditions", "Undeclared", "--dry-cmd"])


def test_answer_runner_offers_the_conditions_declared_in_the_matrix():
    declared = yaml.safe_load(matrix.MATRIX_PATH.read_text(encoding="utf-8"))["qa_conditions"]
    assert tuple(qa_answer.CONDITIONS) == tuple(declared)


def test_e4_sandboxes_follow_the_perturbations_declared_in_the_matrix(declared, tmp_path, monkeypatch):
    declared["e4_perturbations"] = ["reflow-p1", "headers-p2"]
    e4_work = tmp_path / "e4_sandboxes"
    monkeypatch.setattr(prepare_e4, "E4_WORK", e4_work)
    monkeypatch.setattr(prepare_e4, "BASE", e4_work / "_base")

    boxes = prepare_e4.assemble_all()

    assert sorted(box.name for box in boxes) == ["headers-p2", "reflow-p1"]


def test_dryrun_gate_expects_a_judge_summary_for_each_declared_condition(declared, tmp_path):
    declared["qa_conditions"]["ExtraCond"] = {"role": "answer_open"}
    scores = tmp_path / "scores"
    rel_files = ["e1/rule_layer.json", "e1/evidence-support.csv",
                 "calibration/judge_a/agreement.json", "calibration/judge_b/agreement.json"]
    rel_files += [f"e3/judge/{cond}/summary.json" for cond in MAIN_CONDITIONS]
    for rel in rel_files:
        fp = scores / "synth-draft" / rel
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text("system\n" if fp.suffix == ".csv" else "{}", encoding="utf-8")

    res = stage1.check("Stage1-Dryrun", scores_root=scores)

    assert res["missing"] == ["experiments/data/output/scores/synth-draft/e3/judge/ExtraCond/summary.json: 缺失"]


def test_matrix_check_reports_audit_layers_that_have_no_layer_spec(declared, tmp_path, monkeypatch):
    specs = json.loads(Path("experiments/configs/layers.json").read_text(encoding="utf-8"))
    del specs["layers"]["fields"]
    other = tmp_path / "layers.json"
    other.write_text(json.dumps(specs, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(matrix, "LAYERS_PATH", other, raising=False)

    errors = matrix.validate_matrix_consistency()

    assert any("fields" in e and "layers.json" in e for e in errors)


def test_matrix_check_reports_a_declared_perturbation_that_has_no_transform_parameters(declared):
    declared["e4_perturbations"] = ["reflow-p1", "reflow-p9"]

    errors = matrix.validate_matrix_consistency()

    assert any("reflow-p9" in e for e in errors)


def test_matrix_check_names_a_key_nothing_reads(declared):
    """配置里出现代码不读的键就点名：没人读的键会让人以为改了它有用。"""
    declared["paper_target"] = "Some Journal"
    declared["systems"]["Onestep"]["display_name"] = "Onestep"
    declared["qa_conditions"]["KB"]["requires_context"] = True

    errors = matrix.validate_matrix_consistency()

    assert len(errors) == 1
    for key in ("paper_target", "systems.Onestep.display_name", "qa_conditions.KB.requires_context"):
        assert key in errors[0]
