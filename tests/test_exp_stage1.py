import json
from pathlib import Path

from experiments.expkit import matrix
from experiments.expkit.gate import stage1
from experiments.runners import common

_COST_ROW = {"stage": "x", "tokens_in": 1, "tokens_out": 1, "calls": 1, "usd": 0.1, "seconds": 1}


def _mk_run(d: Path, system: str, snap: str = "snap-v1") -> None:
    d.mkdir(parents=True)
    (d / "entities.csv").write_text("entity_id\n", encoding="utf-8")
    (d / "relations.csv").write_text("relation_id,subject_id,object_id\n", encoding="utf-8")
    (d / "cost.jsonl").write_text(json.dumps({"system": system, **_COST_ROW}) + "\n", encoding="utf-8")
    (d / "_meta.json").write_text(json.dumps({"system": system, "snapshot_id": snap}), encoding="utf-8")


def _mk_ours_run(d: Path, system: str, snap: str = "snap-v1") -> None:
    common.write_run_dir(
        d,
        entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"}],
        relations=[{"relation_id": "r1", "subject_id": "e1", "object_id": "e1",
                    "predicate": "friend_of", "direction": "<->", "origin": "book"}],
        qualifiers=[],
        evidence=[] if system == "Ours-NoEvidence" else [
            {"item_id": "r1", "source_file": "02-sources/02-Markdown/07_CHP-7.md",
             "source_span": "L1-L2"}],
        cost_rows=[{"system": system, **_COST_ROW}],
        entity_meta=[{"entity_id": "e1", "name_en": "Guercino", "source_units": "chp-7:l1-l2"}],
        relation_meta=[{"relation_id": "r1", "undirected": "false", "source_units": "chp-7:l1-l2"}],
        mentions=[{"mention_id": "m1", "entity_id": "e1", "segment_id": "chp-7:l1-l2",
                   "surface_form": "Guercino", "start_char": 0, "end_char": 8}],
        source_units=[{"unit_id": "chp-7:l1-l2", "text": "Guercino was born in Cento."}],
    )
    (d / "_meta.json").write_text(json.dumps({"system": system, "snapshot_id": snap}), encoding="utf-8")


def _full_stage2_tree(root: Path, run_suffix: str = "") -> Path:
    root = Path(root)
    raw = matrix.load_raw_matrix()
    for trk in matrix.known_tracks():
        for sys_, rounds in matrix.expected_rounds(trk).items():
            for i in range(1, rounds + 1):
                make = _mk_ours_run if sys_.startswith("Ours-") else _mk_run
                make(root / "runs" / trk / sys_ / f"r{i}{run_suffix}", sys_, snap=f"snap-{trk}")

    for tv in raw["e4_perturbations"]:
        _mk_run(root / "runs" / "E4" / "perturb" / tv, "E4-perturb")

    for cond, cspec in raw["qa_conditions"].items():
        if cspec.get("optional"):
            continue
        d = root / "runs" / "qa" / cond / cspec["role"] / "r1"
        d.mkdir(parents=True)
        (d / "answers.csv").write_text("qid\n", encoding="utf-8")

    idx = root / "idx"
    idx.mkdir(parents=True)
    for name in raw["e3_indexes"].values():
        (idx / name).write_bytes(b"")
    for layer in raw["audit_layers"]:
        d = root / "audit"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{layer}.csv").write_text("id\n", encoding="utf-8")
    for ch in (7, 15):
        d = root / "windows"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"windows-ch{ch}.csv").write_text("segment_id\n", encoding="utf-8")

    sd = root / "scores" / "synth-draft"
    for rel_f in stage1.dryrun_expected_files():
        fp = sd / rel_f
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text("{}" if fp.suffix == ".json" else "system\n", encoding="utf-8")
    return root


def test_check_stage2_run_missing_reported(tmp_path):
    runs = tmp_path / "runs"
    (runs / "deepseek" / "Onestep" / "r1").mkdir(parents=True)
    (runs / "deepseek" / "Onestep" / "r1" / "entities.csv").write_text("entity_id\n", encoding="utf-8")
    res = stage1.check(
        "Stage2-Run",
        runs_root=runs,
        indexes_root=tmp_path / "idx",
        audit_root=tmp_path / "audit",
        windows_root=tmp_path / "windows",
        full_suite=True,
    )
    assert res["ok"] is False
    assert any("deepseek/Onestep" in m and "r2" in m for m in res["missing"])
    assert any("E4/perturb" in m for m in res["missing"])
    assert any(m.endswith("windows-ch7.csv: 缺失") for m in res["missing"])


def test_check_stage2_full_and_dryrun_all_present(tmp_path):
    root = _full_stage2_tree(tmp_path)
    res = stage1.check(
        "Stage2-Run",
        runs_root=root / "runs",
        indexes_root=root / "idx",
        audit_root=root / "audit",
        windows_root=root / "windows",
        full_suite=True,
    )
    assert res["ok"] is True, res["missing"]
    res2 = stage1.check("Stage1-Dryrun", scores_root=root / "scores")
    assert res2["ok"] is True, res2["missing"]


def test_check_stage2_run_accepts_dated_run_ids_and_checks_ours_strictly(tmp_path):
    root = _full_stage2_tree(tmp_path, run_suffix="-20261129")
    res_ok = stage1.check("Stage2-Run", runs_root=root / "runs")
    assert res_ok["ok"] is True, res_ok["missing"]

    incomplete = root / "runs" / "glm" / "Ours-Full" / "r2-20261129"
    for name in ("entity_meta.csv", "relation_meta.csv", "mentions.csv", "source_units.jsonl"):
        (incomplete / name).unlink()
    res_bad = stage1.check("Stage2-Run", runs_root=root / "runs")
    assert res_bad["ok"] is False
    assert any("glm/Ours-Full/r2-20261129" in m and "Ours-* 严格验收模式下必备" in m for m in res_bad["missing"])
