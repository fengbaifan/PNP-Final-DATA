import json
from pathlib import Path

from experiments.expkit.gate import phase0


def test_check_0b_missing_reported(tmp_path):
    runs = tmp_path / "runs"; runs.mkdir()
    (runs / "B0").mkdir(); (runs / "B0" / "r1").mkdir()
    (runs / "B0" / "r1" / "entities.csv").write_text("entity_id\n", encoding="utf-8")
    res = phase0.check("0b", runs_root=runs, scores_root=tmp_path / "scores",
                       indexes_root=tmp_path / "idx", audit_root=tmp_path / "audit",
                       drafting_root=tmp_path / "drafting")
    assert res["ok"] is False
    assert any("B0" in m and "r2" in m for m in res["missing"])   # B0 需 3 轮
    assert any("E4" in m for m in res["missing"])


def _mk_run(d, system):                # 最小可过 runpack.validate 的 run 目录
    d.mkdir(parents=True)
    (d / "entities.csv").write_text("entity_id\n", encoding="utf-8")
    (d / "relations.csv").write_text(
        "relation_id,subject_id,object_id\n", encoding="utf-8")
    (d / "cost.jsonl").write_text(json.dumps(
        {"system": system, "stage": "x", "tokens_in": 1, "tokens_out": 1,
         "calls": 1, "usd": 0.1, "seconds": 1}) + "\n", encoding="utf-8")


def _full_0b_tree(root):
    """按 phase0-manifest.json 枚举造满 0b 全目录**与 0c scores 清单**（四族
    scores 产物逐项全建；0b 侧系统/轮次/E4/QA/索引/audit/drafting 亦逐项全建）。与
    manifest 一一对应：两侧任一缺项本测试即红——执行者不得私下裁 manifest
    清单来救绿。轮次矩阵=spec §5.1/§5.2：B0/B1/S-Full ×3、B2/B3 与三消融
    ×1；run_id 以首段 r<N> 计轮（协议 r<N>-<date> 兼容）。"""
    root = Path(root)
    for sys_, rounds in {"B0": 3, "B1": 3, "S-Full": 3, "B2": 1, "B3": 1,
                         "S-S3": 1, "S-NoEvidence": 1, "S-ContextRules": 1}.items():
        for i in range(1, rounds + 1):
            _mk_run(root / "runs" / sys_ / f"r{i}", sys_)
    for grp, rounds in (("repeat", 3), ("crossmodel", 1)):  # repeat ×3=用户决定
        for i in range(1, rounds + 1):
            d = root / "runs" / "E4" / grp / f"r{i}"
            d.mkdir(parents=True)
            for name in ("mentions", "statements", "identity-groups",
                         "relation-candidates"):
                (d / f"{name}.csv").write_text("id\n", encoding="utf-8")
    for tv in ("reflow-v1", "reflow-v2", "headers-v1", "headers-v2",
               "footnotes-v1", "footnotes-v2"):  # perturb：agent 布局
        _mk_run(root / "runs" / "E4" / "perturb" / tv, "E4-perturb")
    qa_roles = {"C1": "answer_closed", "C2": "answer_open", "C3": "answer_open",
                "C4": "answer_open", "C5": "answer_open", "C6": "answer_open"}
    for cond, role in qa_roles.items():        # qa_answer 真实布局 <COND>/<role>/<run_id>
        d = root / "runs" / "qa" / cond / role / "r1"
        d.mkdir(parents=True)
        (d / "answers.csv").write_text("qid\n", encoding="utf-8")
    idx = root / "idx"
    idx.mkdir(parents=True)
    for name in ("book.npz", "kb.npz"):
        (idx / name).write_bytes(b"")
    for layer in ("entities", "statements", "relations", "decisions", "fields"):
        d = root / "audit"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{layer}.csv").write_text("id\n", encoding="utf-8")
    for ch in (7, 15):
        d = root / "drafting" / "windows"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"windows-ch{ch}.csv").write_text("segment_id\n", encoding="utf-8")
    # —— 0c scores 清单（四族真实产物路径，逐项全建）——
    v0 = root / "scores" / "v0"
    v0.mkdir(parents=True)
    (v0 / "e1").mkdir()
    (v0 / "e1" / "rule_layer.json").write_text("{}", encoding="utf-8")
    (v0 / "e1" / "evidence-support.csv").write_text("system\n", encoding="utf-8")
    for cond in qa_roles:
        (v0 / "e3" / "judge" / cond).mkdir(parents=True)
        (v0 / "e3" / "judge" / cond / "summary.json").write_text(
            "{}", encoding="utf-8")
    for judge in ("judge_a", "judge_b"):
        (v0 / "calibration" / judge).mkdir(parents=True)
        (v0 / "calibration" / judge / "agreement.json").write_text(
            "{}", encoding="utf-8")
    return root


def test_check_0c_and_all_present(tmp_path):
    runs = _full_0b_tree(tmp_path)
    res = phase0.check("0b", runs_root=runs / "runs", scores_root=runs / "scores",
                       indexes_root=runs / "idx", audit_root=runs / "audit",
                       drafting_root=runs / "drafting")
    assert res["ok"] is True and not res["missing"]
    res2 = phase0.check("0c", runs_root=runs / "runs", scores_root=runs / "scores",
                        indexes_root=runs / "idx", audit_root=runs / "audit",
                       drafting_root=runs / "drafting")
    assert res2["ok"] is True and not res2["missing"]
