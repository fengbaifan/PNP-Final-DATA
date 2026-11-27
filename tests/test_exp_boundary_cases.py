"""B3（6.D3）专项回归测试：边界案例研究台账抽取与门禁校验 + E2 审计 merge/split 描述性占比。"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from experiments.expkit.audit import boundary_cases
from experiments.expkit.freeze import inputs
from experiments.scoring import audit_score


def test_extract_draft_rows_from_real_s3_reconcile_scripts():
    pdir = inputs.REPO_ROOT / "03-processing" / "patrons-and-painters-full-book-s2" / "process"
    rows = boundary_cases.extract_draft_rows(pdir)
    assert len(rows) >= 140
    assert all(set(r.keys()) == set(boundary_cases.CASE_COLUMNS) for r in rows)
    assert any(r["type"] == "T2" for r in rows)
    assert all(r["source"].startswith("reconcile_s3_") for r in rows)


def _valid_case_row(idx: int, ctype: str) -> dict[str, str]:
    return {
        "case_id": f"BC-{ctype}-{idx:02d}",
        "type": ctype,
        "candidates": f"cand-{idx}; units/persons/p-{idx}",
        "decision": "keep_separate" if ctype == "T1" else "merge",
        "rival_reading": "若按同名合并会将枢机与蒙席混为同一人",
        "evidence": 'chp-7:07_CHP-7_sec_i:L120-L125 "Monsignor Angelo Cesi and his brother the Cardinal"',
        "rationale": "原文并列提及 the Cardinal 与 his brother，证明二人并存而非同人异称",
        "artifact": "04-knowledge/tables/alignment.csv#L10",
        "falsifier": "若档案证明该年枢机尚未晋封且仅有一位 Angelo Cesi 在世则推翻拆分",
        "source": "reconcile_s3_cesi.py (S3-2026-10-17)",
    }


def test_validate_ledger_enforces_protocol_gates_and_prose_guard(tmp_path: Path):
    fake_repo = tmp_path / "repo"
    (fake_repo / "04-knowledge" / "tables").mkdir(parents=True)
    (fake_repo / "04-knowledge" / "tables" / "alignment.csv").write_text("id\n1\n", encoding="utf-8")

    # 构造满足 >= 40 例且 T1-T6 各 >= 3 例的合规台账（7 类 × 6 例 = 42 例）
    rows = []
    seq = 1
    for t in ("T1", "T2", "T3", "T4", "T5", "T6", "T7"):
        for _ in range(6):
            rows.append(_valid_case_row(seq, t))
            seq += 1

    ledger = tmp_path / "ledger.csv"
    boundary_cases.write_ledger_csv(rows, ledger)
    clean_doc = tmp_path / "clean.md"
    clean_doc.write_text("本协议使每个实体边界决策留痕、可复核。", encoding="utf-8")

    ok_res = boundary_cases.validate_ledger(ledger, repo_root=fake_repo, prose_paths=[clean_doc])
    assert ok_res["ok"] is True, ok_res["errors"]
    assert ok_res["count"] == 42

    # 违例 1：空 rival_reading、模糊 rationale、缺段级锚点、断链 artifact 与越界措辞
    bad_rows = list(rows)
    bad_rows[0] = {
        **bad_rows[0],
        "rival_reading": "",
        "rationale": "依上下文",
        "evidence": "原文提到了兄弟俩",
        "artifact": "04-knowledge/units/persons/not-exist.md",
    }
    bad_ledger = tmp_path / "bad_ledger.csv"
    boundary_cases.write_ledger_csv(bad_rows, bad_ledger)
    overclaim_doc = tmp_path / "overclaim.md"
    overclaim_doc.write_text("实验表明本方法的实体边界处理显著优于基线。", encoding="utf-8")

    bad_res = boundary_cases.validate_ledger(
        bad_ledger, repo_root=fake_repo, prose_paths=[overclaim_doc]
    )
    assert bad_res["ok"] is False
    joined = "\n".join(bad_res["errors"])
    assert "rival_reading 为空" in joined
    assert "模糊套话" in joined
    assert "缺少章/段/行号定位锚点" in joined
    assert "artifact 路径不存在" in joined
    assert "越界比较措辞" in joined


def test_e2_audit_score_reports_descriptive_boundary_merge_and_split_rates(tmp_path: Path):
    adir = tmp_path / "audit"
    adir.mkdir()
    (adir / "_meta.json").write_text(json.dumps({
        "seed": 20261030,
        "layers": {"entities": {"strata_population": {"person": 100}}},
    }), encoding="utf-8")
    with open(adir / "entities.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["candidate_id", "suggested_type", "type_ok", "boundary_verdict"])
        w.writeheader()
        w.writerows([
            {"candidate_id": "c1", "suggested_type": "person", "type_ok": "ok", "boundary_verdict": "ok"},
            {"candidate_id": "c2", "suggested_type": "person", "type_ok": "ok", "boundary_verdict": "ok"},
            {"candidate_id": "c3", "suggested_type": "person", "type_ok": "ok", "boundary_verdict": "merge"},
            {"candidate_id": "c4", "suggested_type": "person", "type_ok": "ok", "boundary_verdict": "split"},
        ])
    res = audit_score.score_audit(adir)["layers"]["entities"]
    assert res["boundary_ok"]["sample_rate"] == 0.5
    assert res["boundary_merge_error"]["sample_rate"] == 0.25
    assert res["boundary_split_error"]["sample_rate"] == 0.25
    assert len(res["boundary_merge_error"]["wilson95"]) == 2
