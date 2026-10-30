import csv
import json
import os
import subprocess
import sys
from pathlib import Path


def _write(p: Path, header, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=header)
        w.writeheader(); w.writerows(rows)


def _write_run(run: Path, cost_system: str = "S-Full") -> None:
    _write(run / "entities.csv", ["entity_id", "name", "type"],
           [{"entity_id": "s1", "name": "Guercino", "type": "person"},
            {"entity_id": "s2", "name": "Altarpiece", "type": "work"}])
    _write(run / "relations.csv",
           ["relation_id", "subject_id", "object_id", "predicate", "direction", "origin"],
           [{"relation_id": "sr1", "subject_id": "s1", "object_id": "s2",
             "predicate": "created_by", "direction": "->", "origin": "book"}])
    _write(run / "qualifiers.csv", ["relation_id", "qual_key", "qual_value"],
           [{"relation_id": "sr1", "qual_key": "time", "qual_value": "1665"}])
    _write(run / "evidence.csv", ["item_id", "source_file", "source_span"],
           [{"item_id": "sr1", "source_file": "f.md", "source_span": "L1"}])
    (run / "cost.jsonl").write_text(json.dumps(
        {"system": cost_system, "run_id": "r1", "stage": "S2", "tokens_in": 1,
         "tokens_out": 1, "calls": 1, "usd": 0.01, "seconds": 1}) + "\n", encoding="utf-8")


def _write_gold(gold: Path) -> None:
    _write(gold / "G-ENT.csv", ["gold_id", "type"],
           [{"gold_id": "g1", "type": "person"}, {"gold_id": "g2", "type": "work"}])
    _write(gold / "G-REL.csv", ["id", "subj", "obj", "pred", "dir"],
           [{"id": "gr1", "subj": "g1", "obj": "g2", "pred": "created_by", "dir": "->"}])
    _write(gold / "entity_matches.csv", ["gold_id", "sys_id", "match_type", "confirmed"],
           [{"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confirmed": "true"},
            {"gold_id": "g2", "sys_id": "s2", "match_type": "exact", "confirmed": "true"}])


def _run_cli(tmp_path: Path, gold: Path):
    out = tmp_path / "scores" / "fixture"
    # 子进程 stderr 编码钉死为 UTF-8（避免宿主 locale 如 GBK 下中文报错信息乱码），父进程同口径解码
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    r = subprocess.run([sys.executable, "-m", "experiments.scoring.rule_layer",
                        "--runs", str(tmp_path / "runs"), "--gold", str(gold),
                        "--out", str(out)], capture_output=True, encoding="utf-8", env=env)
    return r, out


def test_rule_layer_end_to_end(tmp_path):
    _write_run(tmp_path / "runs" / "S-Full" / "r1")
    gold = tmp_path / "gold" / "fixture"
    _write_gold(gold)
    r, out = _run_cli(tmp_path, gold)
    assert r.returncode == 0, r.stderr
    data = json.loads((out / "rule_layer.json").read_text(encoding="utf-8"))
    block = data["S-Full"]["r1"]
    assert block["entity"]["tp"] == 2          # 两端点都有映射与类型
    assert block["relation"]["strict"]["tp"] == 1
    assert block["cost"]["usd"] == 0.01
    assert "qualification" not in block          # gold 无限定列：不写貌似真实的占位值
    assert "evidence_localization" not in block  # span_resolver 为桩：不写
    md = (out / "summary.md").read_text(encoding="utf-8")
    assert "S-Full" in md and "| metric" in md


def test_rule_layer_keeps_every_run(tmp_path):
    _write_run(tmp_path / "runs" / "S-Full" / "r1")
    _write_run(tmp_path / "runs" / "S-Full" / "r2")
    gold = tmp_path / "gold" / "fixture"
    _write_gold(gold)
    r, out = _run_cli(tmp_path, gold)
    assert r.returncode == 0, r.stderr
    data = json.loads((out / "rule_layer.json").read_text(encoding="utf-8"))
    assert data["S-Full"]["r1"]["entity"]["tp"] == 2
    assert data["S-Full"]["r2"]["entity"]["tp"] == 2   # 钉住不做 last-run-wins


def test_rule_layer_cost_system_mismatch_rejected(tmp_path):
    _write_run(tmp_path / "runs" / "S-Full" / "r1", cost_system="WRONG")
    gold = tmp_path / "gold" / "fixture"
    _write_gold(gold)
    r, _ = _run_cli(tmp_path, gold)
    assert r.returncode != 0
    assert "不一致" in r.stderr


def test_rule_layer_missing_entities_rejected(tmp_path):
    run = tmp_path / "runs" / "S-Full" / "r1"
    _write_run(run)
    (run / "entities.csv").unlink()
    gold = tmp_path / "gold" / "fixture"
    _write_gold(gold)
    r, _ = _run_cli(tmp_path, gold)
    assert r.returncode != 0
    assert "entities.csv" in r.stderr
