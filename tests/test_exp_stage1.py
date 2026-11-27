import json
from pathlib import Path

from experiments.expkit.gate import stage1
from experiments.runners import common


def test_check_stage1_run_missing_reported(tmp_path):
    runs = tmp_path / "runs"; runs.mkdir()
    (runs / "Onestep").mkdir(); (runs / "Onestep" / "r1").mkdir()
    (runs / "Onestep" / "r1" / "entities.csv").write_text("entity_id\n", encoding="utf-8")
    res = stage1.check("Stage1-Run", runs_root=runs, scores_root=tmp_path / "scores",
                       indexes_root=tmp_path / "idx", audit_root=tmp_path / "audit",
                       drafting_root=tmp_path / "drafting")
    assert res["ok"] is False
    assert any("Onestep" in m and "r2" in m for m in res["missing"])
    assert any("E4" in m for m in res["missing"])


_COST_ROW = {"stage": "x", "tokens_in": 1, "tokens_out": 1, "calls": 1, "usd": 0.1, "seconds": 1}


def _mk_run(d, system):
    d.mkdir(parents=True)
    (d / "entities.csv").write_text("entity_id\n", encoding="utf-8")
    (d / "relations.csv").write_text(
        "relation_id,subject_id,object_id\n", encoding="utf-8")
    (d / "cost.jsonl").write_text(
        json.dumps({"system": system, **_COST_ROW}) + "\n", encoding="utf-8")


def _mk_ours_run(d, system):
    """一份契约文件齐全的 Ours-* 轮次（经正式写方落盘）：收口检查对 Ours-* 目录按严格口径校验。"""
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
        source_units=[{"unit_id": "chp-7:l1-l2", "text": "Guercino was born in Cento."}])


def _full_stage1_tree(root, e4_suffix=""):
    """按 stage1-manifest.json 枚举造满 Stage1-Run 全目录与 Stage1-Dryrun scores 清单。

    e4_suffix：E4 各轮目录名的后缀。prepare_e4 按协议生成 r<N>-<日期>，故可传 "-20261126" 复现真实命名。
    """
    root = Path(root)
    for sys_, rounds in {"Onestep": 3, "Twostage": 3, "Ours-Full": 3,
                         "GraphRAG": 1, "LightRAG": 1,
                         "Ours-NoAlign": 1, "Ours-NoEvidence": 1, "Ours-NoContext": 1}.items():
        for i in range(1, rounds + 1):
            make = _mk_ours_run if sys_.startswith("Ours-") else _mk_run
            make(root / "runs" / sys_ / f"r{i}", sys_)
    for grp, rounds in (("repeat", 3), ("crossmodel", 1)):
        for i in range(1, rounds + 1):
            d = root / "runs" / "E4" / grp / f"r{i}{e4_suffix}"
            d.mkdir(parents=True)
            for name in ("mentions", "statements", "identity-groups",
                         "relation-candidates"):
                (d / f"{name}.csv").write_text("id\n", encoding="utf-8")
    for tv in ("reflow-p1", "reflow-p2", "headers-p1", "headers-p2",
               "footnotes-p1", "footnotes-p2"):
        _mk_run(root / "runs" / "E4" / "perturb" / tv, "E4-perturb")
    qa_roles = {"ClosedBook": "answer_closed", "BookRAG": "answer_open",
                "KB": "answer_open", "BookPlusKB": "answer_open",
                "GraphRAG": "answer_open", "LightRAG": "answer_open"}
    for cond, role in qa_roles.items():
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
    sd = root / "scores" / "synth-draft"
    sd.mkdir(parents=True)
    (sd / "e1").mkdir()
    (sd / "e1" / "rule_layer.json").write_text("{}", encoding="utf-8")
    (sd / "e1" / "evidence-support.csv").write_text("system\n", encoding="utf-8")
    for cond in qa_roles:
        (sd / "e3" / "judge" / cond).mkdir(parents=True)
        (sd / "e3" / "judge" / cond / "summary.json").write_text(
            "{}", encoding="utf-8")
    for judge in ("judge_a", "judge_b"):
        (sd / "calibration" / judge).mkdir(parents=True)
        (sd / "calibration" / judge / "agreement.json").write_text(
            "{}", encoding="utf-8")
    return root


def test_check_stage1_dryrun_and_all_present(tmp_path):
    runs = _full_stage1_tree(tmp_path)
    res = stage1.check("Stage1-Run", runs_root=runs / "runs", scores_root=runs / "scores",
                       indexes_root=runs / "idx", audit_root=runs / "audit",
                       drafting_root=runs / "drafting")
    assert res["ok"] is True and not res["missing"]
    res2 = stage1.check("Stage1-Dryrun", runs_root=runs / "runs", scores_root=runs / "scores",
                        indexes_root=runs / "idx", audit_root=runs / "audit",
                        drafting_root=runs / "drafting")
    assert res2["ok"] is True and not res2["missing"]


def test_check_stage1_run_accepts_the_dated_e4_run_ids(tmp_path):
    """prepare_e4 按协议把 E4 各轮命名为 r<N>-<日期>；收口门禁须按 r<N> 前缀认领，否则 E4 跑完也收不了口。"""
    runs = _full_stage1_tree(tmp_path, e4_suffix="-20261126")
    res = stage1.check("Stage1-Run", runs_root=runs / "runs", scores_root=runs / "scores",
                       indexes_root=runs / "idx", audit_root=runs / "audit",
                       drafting_root=runs / "drafting")
    assert res["ok"] is True, res["missing"]


def test_check_stage1_run_checks_ours_dirs_strictly(tmp_path):
    """收口检查见到 Ours-* 目录就按严格口径校验：缺旁路表的轮次在收口这一步报出来，不留到评分才被拒。"""
    runs = _full_stage1_tree(tmp_path)
    incomplete = runs / "runs" / "Ours-Full" / "r2"
    for name in ("entity_meta.csv", "relation_meta.csv", "mentions.csv", "source_units.jsonl"):
        (incomplete / name).unlink()

    res = stage1.check("Stage1-Run", runs_root=runs / "runs", scores_root=runs / "scores",
                       indexes_root=runs / "idx", audit_root=runs / "audit",
                       drafting_root=runs / "drafting")

    assert res["ok"] is False
    assert any("Ours-Full/r2" in m and "Ours-* 严格验收模式下必备" in m for m in res["missing"])
    assert not any("Ours-Full/r1" in m or "Ours-No" in m for m in res["missing"])   # 齐全的轮次照常通过
