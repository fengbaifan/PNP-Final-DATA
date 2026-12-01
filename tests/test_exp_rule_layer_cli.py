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


def _write_run(run: Path, cost_system: str = "Ours-Full", source_span: str = "L1") -> None:
    _write(run / "entities.csv", ["entity_id", "name", "type"],
           [{"entity_id": "s1", "name": "Guercino", "type": "person"},
            {"entity_id": "s2", "name": "Altarpiece", "type": "work"}])
    _write(run / "relations.csv",
           ["relation_id", "subject_id", "object_id", "predicate", "direction", "origin"],
           [{"relation_id": "sr1", "subject_id": "s1", "object_id": "s2",
             "predicate": "created_by", "direction": "->", "origin": "book"}])
    _write(run / "qualifiers.csv", ["relation_id", "qual_key", "qual_value"],
           [{"relation_id": "sr1", "qual_key": "time", "qual_value": "1665"}])
    # source_file 用纯相对名（make_resolver 拒绝带 : 的路径），与 _write_sources 的 a.md 对齐
    _write(run / "evidence.csv", ["item_id", "source_file", "source_span"],
           [{"item_id": "sr1", "source_file": "a.md", "source_span": source_span}])
    (run / "cost.jsonl").write_text(json.dumps(
        {"system": cost_system, "run_id": "r1", "stage": "S2", "tokens_in": 1,
         "tokens_out": 1, "calls": 1, "usd": 0.01, "seconds": 1}) + "\n", encoding="utf-8")


def _write_gold(gold: Path) -> None:
    _write(gold / "entities.csv", ["gold_id", "type"],
           [{"gold_id": "g1", "type": "person"}, {"gold_id": "g2", "type": "work"}])
    _write(gold / "relations.csv", ["id", "subj", "obj", "pred", "dir"],
           [{"id": "gr1", "subj": "g1", "obj": "g2", "pred": "created_by", "dir": "->"}])
    _write(gold / "entity_matches.csv", ["gold_id", "sys_id", "match_type", "confirmed"],
           [{"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confirmed": "true"},
            {"gold_id": "g2", "sys_id": "s2", "match_type": "exact", "confirmed": "true"}])


def _write_sources(sources: Path) -> None:
    sources.mkdir(parents=True, exist_ok=True)
    (sources / "a.md").write_text(
        "Guercino painted the altarpiece.\nClement XI commissioned the medallion.\n",
        encoding="utf-8")


def _run_cli(tmp_path: Path, gold: Path, sources: Path | None = None):
    out = tmp_path / "scores" / "fixture"
    # 子进程 stderr 编码钉死为 UTF-8（避免宿主 locale 如 GBK 下中文报错信息乱码），父进程同口径解码
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    cmd = [sys.executable, "-m", "experiments.scoring.rule_layer",
           "--runs", str(tmp_path / "glm"), "--gold", str(gold), "--out", str(out)]
    if sources is not None:
        cmd += ["--sources", str(sources)]
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", env=env)
    return r, out


def test_rule_layer_end_to_end(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1")
    gold = tmp_path / "gold" / "fixture"
    _write_gold(gold)
    r, out = _run_cli(tmp_path, gold)
    assert r.returncode == 0, r.stderr
    data = json.loads((out / "rule_layer.json").read_text(encoding="utf-8"))
    block = data["Ours-Full"]["r1"]
    assert block["entity"]["tp"] == 2          # 两端点都有映射与类型
    assert block["relation"]["strict"]["tp"] == 1
    assert block["cost"]["usd"] == 0.01
    assert "qualification" not in block          # gold 无限定列：不写貌似真实的占位值
    assert "evidence_localization" not in block  # 未传 --sources：span_resolver=None（桩），不写
    # 给人看的是实体表与关系表；逐项指标的机器可读结果只在 rule_layer.json，不再另出一份原始转储
    assert (out / "entities_e1.md").is_file() and (out / "relations_d2.md").is_file()
    assert not (out / "summary.md").exists()


def test_rule_layer_sources_localizes_evidence(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1")
    gold = tmp_path / "gold" / "fixture"
    _write_gold(gold)
    sources = tmp_path / "sources"
    _write_sources(sources)
    r, out = _run_cli(tmp_path, gold, sources=sources)
    assert r.returncode == 0, r.stderr
    data = json.loads((out / "rule_layer.json").read_text(encoding="utf-8"))
    loc = data["Ours-Full"]["r1"]["evidence_localization"]
    assert loc["localized"] == 1 and loc["total"] == 1  # 真实解析器：a.md L1 可解析
    assert loc["rate"] == 1.0


def test_rule_layer_sources_unresolvable_span_rate_zero(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1", source_span="无行号")
    gold = tmp_path / "gold" / "fixture"
    _write_gold(gold)
    sources = tmp_path / "sources"
    _write_sources(sources)
    r, out = _run_cli(tmp_path, gold, sources=sources)
    assert r.returncode == 0, r.stderr
    data = json.loads((out / "rule_layer.json").read_text(encoding="utf-8"))
    loc = data["Ours-Full"]["r1"]["evidence_localization"]
    assert loc["localized"] == 0 and loc["total"] == 1
    assert loc["rate"] == 0.0  # 真实解析器下跨度不可解析的合法 0（键仍输出）


def test_rule_layer_sources_dir_must_exist(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1")
    gold = tmp_path / "gold" / "fixture"
    _write_gold(gold)
    r, _ = _run_cli(tmp_path, gold, sources=tmp_path / "no-such-dir")
    assert r.returncode != 0        # 错路径不许静默降级成 rate 0.0
    assert "不存在" in r.stderr


def test_rule_layer_keeps_every_run(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1")
    _write_run(tmp_path / "glm" / "Ours-Full" / "r2")
    gold = tmp_path / "gold" / "fixture"
    _write_gold(gold)
    r, out = _run_cli(tmp_path, gold)
    assert r.returncode == 0, r.stderr
    data = json.loads((out / "rule_layer.json").read_text(encoding="utf-8"))
    assert data["Ours-Full"]["r1"]["entity"]["tp"] == 2
    assert data["Ours-Full"]["r2"]["entity"]["tp"] == 2   # 钉住不做 last-run-wins


def test_rule_layer_cost_system_mismatch_rejected(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1", cost_system="WRONG")
    gold = tmp_path / "gold" / "fixture"
    _write_gold(gold)
    r, _ = _run_cli(tmp_path, gold)
    assert r.returncode != 0
    assert "不一致" in r.stderr


def test_rule_layer_missing_entities_rejected(tmp_path):
    run = tmp_path / "glm" / "Ours-Full" / "r1"
    _write_run(run)
    (run / "entities.csv").unlink()
    gold = tmp_path / "gold" / "fixture"
    _write_gold(gold)
    r, _ = _run_cli(tmp_path, gold)
    assert r.returncode != 0
    assert "entities.csv" in r.stderr


# —— 计划 4 Task 10：grounded 精化（悬置决策①）单元式用例 ——

def _mk_unit_run(tmp_path, entities, relations):
    """单元式 run 目录（不走 CLI 子进程）：gold dict 形状参照 rule_layer.main
    组装——{"entities": {id: row}, "relations": [...], "matches": [...]}。"""
    run = tmp_path / "glm" / "Ours-Full" / "r1"
    _write(run / "entities.csv", ["entity_id", "name", "type"],
           [{"entity_id": eid, "name": name, "type": typ}
            for eid, name, typ in entities])
    _write(run / "relations.csv",
           ["relation_id", "subject_id", "object_id", "predicate", "direction", "origin"],
           [{"relation_id": rid, "subject_id": s, "object_id": o, "predicate": p,
             "direction": "->", "origin": "book"} for rid, s, o, p in relations])
    (run / "cost.jsonl").write_text(json.dumps(
        {"system": "Ours-Full", "stage": "S2", "tokens_in": 1, "tokens_out": 1,
         "calls": 1, "usd": 0.01, "seconds": 1}) + "\n", encoding="utf-8")
    return run


def _unit_gold(*gold_ids):
    return {"entities": {gid: {"gold_id": gid, "type": "person"} for gid in gold_ids},
            "relations": [], "matches": []}


def test_grounded_refine(tmp_path):
    # ghost 实体名不见于章文本：refined 口径计幻觉端点；raw 口径仍 0
    from experiments.scoring import rule_layer
    # 另放一个有已确认配对的真实实体：一轮有系统实体却没有配对落进来，score_run 会拒评
    run = _mk_unit_run(tmp_path, entities=[("units/ghost", "不存在的名字", "person"),
                                           ("units/real", "某真实人物", "person")],
                       relations=[("r1", "units/ghost", "units/real", "cites")])
    texts = ["某真实人物在罗马活动。"]
    gold = _unit_gold("units/real")
    gold["matches"] = [{"gold_id": "units/real", "sys_id": "units/real", "confirmed": "true"}]
    res = rule_layer.score_run(run, gold, grounded_texts=texts)
    assert res["hallucinated_endpoints"]["rate"] == 0.0
    assert res["hallucinated_endpoints_refined"]["rate"] == 1.0


def test_rule_layer_missing_entity_matches_rejected(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1")
    gold = tmp_path / "gold" / "fixture"
    _write_gold(gold)
    (gold / "entity_matches.csv").unlink()
    r, _ = _run_cli(tmp_path, gold)
    assert r.returncode != 0
    assert "entity_matches.csv" in r.stderr


def test_rule_layer_unconfirmed_matches_rejected(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1")
    gold = tmp_path / "gold" / "fixture"
    _write_gold(gold)
    _write(
        gold / "entity_matches.csv",
        ["gold_id", "sys_id", "match_type", "confirmed"],
        [{"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confirmed": ""}],
    )
    r, _ = _run_cli(tmp_path, gold)
    assert r.returncode != 0
    assert "confirmed" in r.stderr


def test_rule_layer_predicates_and_json_string_qualifiers(tmp_path):
    _write_run(tmp_path / "glm" / "Ours-Full" / "r1")
    gold = tmp_path / "gold" / "fixture"
    _write(gold / "entities.csv", ["gold_id", "type"],
           [{"gold_id": "g1", "type": "person"}, {"gold_id": "g2", "type": "work"}])
    _write(
        gold / "relations.csv",
        ["id", "subj", "obj", "pred", "dir", "qualifiers"],
        [{"id": "gr1", "subj": "g1", "obj": "g2", "pred": "created_by", "dir": "->",
          "qualifiers": json.dumps({"time": "1665"})}],
    )
    _write(
        gold / "entity_matches.csv",
        ["system", "run_id", "gold_id", "sys_id", "match_type", "confirmed"],
        [
            {"system": "Ours-Full", "run_id": "r1", "gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confirmed": "true"},
            {"system": "Ours-Full", "run_id": "r1", "gold_id": "g2", "sys_id": "s2", "match_type": "exact", "confirmed": "true"},
        ],
    )
    pred_json = tmp_path / "predicates.json"
    pred_json.write_text(json.dumps({
        "version": 12,
        "domain_range": {
            "created_by": {"domain": ["work"], "range": ["person"], "symmetric": False},
            "friend_of": {"domain": ["person"], "range": ["person"], "symmetric": True},
        },
        "compat_groups": {"creation": ["created_by", "authored_by"]},
    }), encoding="utf-8")

    out = tmp_path / "scores" / "pred"
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    cmd = [
        sys.executable, "-m", "experiments.scoring.rule_layer",
        "--runs", str(tmp_path / "glm"),
        "--gold", str(gold),
        "--out", str(out),
        "--predicates", str(pred_json),
    ]
    r = subprocess.run(cmd, capture_output=True, encoding="utf-8", env=env)
    assert r.returncode == 0, r.stderr
    data = json.loads((out / "rule_layer.json").read_text(encoding="utf-8"))
    blk = data["Ours-Full"]["r1"]
    assert blk["relation"]["strict"]["tp"] == 1
    assert blk["qualification"]["overall"] == 1.0
    assert blk["qualification"]["scope_dim"] == 1.0


def test_rule_layer_scoped_matches_do_not_bleed_across_rounds(tmp_path):
    # r1 与 r2 拥有完全相同的实体 ID 集合 {s1, s2}，但 r2 仅确认 s2->g2（s1 为误报）
    _write_run(tmp_path / "glm" / "Onestep" / "r1", cost_system="Onestep")
    _write_run(tmp_path / "glm" / "Onestep" / "r2", cost_system="Onestep")
    gold = tmp_path / "gold" / "scoped"
    _write(gold / "entities.csv", ["gold_id", "type"],
           [{"gold_id": "g1", "type": "person"}, {"gold_id": "g2", "type": "work"}])
    _write(gold / "relations.csv", ["id", "subj", "obj", "pred", "dir"],
           [{"id": "gr1", "subj": "g1", "obj": "g2", "pred": "created_by", "dir": "->"}])
    _write(
        gold / "entity_matches.csv",
        ["system", "run_id", "gold_id", "sys_id", "match_type", "confirmed"],
        [
            {"system": "Onestep", "run_id": "r1", "gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confirmed": "true"},
            {"system": "Onestep", "run_id": "r1", "gold_id": "g2", "sys_id": "s2", "match_type": "exact", "confirmed": "true"},
            {"system": "Onestep", "run_id": "r2", "gold_id": "g2", "sys_id": "s2", "match_type": "exact", "confirmed": "true"},
        ],
    )
    r, out = _run_cli(tmp_path, gold)
    assert r.returncode == 0, r.stderr
    data = json.loads((out / "rule_layer.json").read_text(encoding="utf-8"))
    assert data["Onestep"]["r1"]["entity"]["tp"] == 2
    assert data["Onestep"]["r2"]["entity"]["tp"] == 1
    assert data["Onestep"]["r2"]["entity"]["fp"] == 1
    assert data["Onestep"]["r2"]["relation"]["endpoint_pair"]["tp"] == 0
    assert data["Onestep"]["r2"]["relation"]["strict"] is None   # 6.D2：无词表基线三元组显式置 None（n/a）

    # 新增未对齐的 r3 时必须显式报错，不能静默算 0
    _write_run(tmp_path / "glm" / "Onestep" / "r3", cost_system="Onestep")
    r_bad, _ = _run_cli(tmp_path, gold)
    assert r_bad.returncode != 0
    assert "Onestep/r3" in r_bad.stderr


def test_rule_layer_refuses_a_round_whose_candidates_are_all_unconfirmed(tmp_path):
    # Onestep r2 在匹配表里有候选，但没有一条确认：不能把它算成 tp=0 照常出分
    _write_run(tmp_path / "glm" / "Onestep" / "r1", cost_system="Onestep")
    _write_run(tmp_path / "glm" / "Onestep" / "r2", cost_system="Onestep")
    gold = tmp_path / "gold" / "scoped"
    _write(gold / "entities.csv", ["gold_id", "type"],
           [{"gold_id": "g1", "type": "person"}, {"gold_id": "g2", "type": "work"}])
    _write(gold / "relations.csv", ["id", "subj", "obj", "pred", "dir"],
           [{"id": "gr1", "subj": "g1", "obj": "g2", "pred": "created_by", "dir": "->"}])
    _write(
        gold / "entity_matches.csv",
        ["system", "run_id", "gold_id", "sys_id", "match_type", "confirmed"],
        [
            {"system": "Onestep", "run_id": "r1", "gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confirmed": "true"},
            {"system": "Onestep", "run_id": "r1", "gold_id": "g2", "sys_id": "s2", "match_type": "exact", "confirmed": "true"},
            {"system": "Onestep", "run_id": "r2", "gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confirmed": ""},
            {"system": "Onestep", "run_id": "r2", "gold_id": "g2", "sys_id": "s2", "match_type": "exact", "confirmed": ""},
        ],
    )
    r, _ = _run_cli(tmp_path, gold)
    assert r.returncode != 0
    assert "Onestep/r2" in r.stderr


def test_rule_layer_writes_relations_d2_and_gates_schema_free_vs_contract(tmp_path):
    _write_run(tmp_path / "glm" / "GraphRAG" / "r1", cost_system="GraphRAG")
    _write_run(tmp_path / "glm" / "SingleShot-Contract" / "r1", cost_system="SingleShot-Contract")
    gold = tmp_path / "gold" / "d2"
    _write(gold / "entities.csv", ["gold_id", "type"],
           [{"gold_id": "g1", "type": "person"}, {"gold_id": "g2", "type": "work"}])
    _write(gold / "relations.csv", ["id", "subj", "obj", "pred", "dir"],
           [{"id": "gr1", "subj": "g1", "obj": "g2", "pred": "created_by", "dir": "->"}])
    _write(
        gold / "entity_matches.csv",
        ["system", "run_id", "gold_id", "sys_id", "match_type", "confirmed"],
        [
            {"system": "GraphRAG", "run_id": "r1", "gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confirmed": "true"},
            {"system": "GraphRAG", "run_id": "r1", "gold_id": "g2", "sys_id": "s2", "match_type": "exact", "confirmed": "true"},
            {"system": "SingleShot-Contract", "run_id": "r1", "gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confirmed": "true"},
            {"system": "SingleShot-Contract", "run_id": "r1", "gold_id": "g2", "sys_id": "s2", "match_type": "exact", "confirmed": "true"},
        ],
    )
    r, out = _run_cli(tmp_path, gold)
    assert r.returncode == 0, r.stderr
    data = json.loads((out / "rule_layer.json").read_text(encoding="utf-8"))
    assert data["GraphRAG"]["r1"]["relation"]["triplet_applicable"] is False
    assert data["GraphRAG"]["r1"]["relation"]["strict"] is None
    assert data["GraphRAG"]["r1"]["relation"]["endpoint_pair"]["tp"] == 1
    assert data["SingleShot-Contract"]["r1"]["relation"]["triplet_applicable"] is True
    assert data["SingleShot-Contract"]["r1"]["relation"]["strict"]["tp"] == 1

    d2_md = (out / "relations_d2.md").read_text(encoding="utf-8")
    assert "GraphRAG" in d2_md and "n/a（未使用受控词表）" in d2_md
    assert "SingleShot-Contract" in d2_md
