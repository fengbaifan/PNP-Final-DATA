import json

from experiments.expkit.gate import runpack
def _write_run(run, entities=True, relations=True, qualifiers=None,
               cost_system=None, ghost_endpoint=False, bad_qual_ref=False,
               evidence=True, cost_drop=()):
    run.mkdir(parents=True, exist_ok=True)
    import csv

    def w(name, header, rows):
        with open(run / name, "w", newline="", encoding="utf-8") as fh:
            cw = csv.DictWriter(fh, fieldnames=header)
            cw.writeheader(); cw.writerows(rows)

    if entities:
        w("entities.csv", ["entity_id", "name", "type"],
          [{"entity_id": "e1", "name": "A", "type": "person"}])
    if relations:
        rows = [{"relation_id": "r1", "subject_id": "e1",
                 "object_id": "e2" if ghost_endpoint else "e1",
                 "predicate": "p", "direction": "->", "origin": "book"}]
        w("relations.csv", ["relation_id", "subject_id", "object_id", "predicate",
                            "direction", "origin"], rows)
    if qualifiers is not None:
        w("qualifiers.csv", ["relation_id", "qual_key", "qual_value"], qualifiers)
    if evidence:
        # runs 布局的 evidence.csv 外键列是 item_id（同 runners/common.write_run_dir）；
        # 默认写一行合法引用，各场景继承——缺失 evidence 的 warning 口径见 runpack docstring。
        w("evidence.csv", ["item_id", "source_file", "source_span"],
          [{"item_id": "r1", "source_file": "02-sources/02-Markdown/07_CHP-7.md",
            "source_span": "L10-L12"}])
    if cost_system:
        cost_row = {"system": cost_system, "run_id": run.name, "stage": "S2",
                    "tokens_in": 1, "tokens_out": 1, "calls": 1, "usd": 0.001,
                    "seconds": 1}
        for k in cost_drop:
            cost_row.pop(k, None)
        (run / "cost.jsonl").write_text(json.dumps(cost_row) + "\n",
                                        encoding="utf-8")


def test_validate_ok(tmp_path):
    run = tmp_path / "Ours-Full" / "r1"
    _write_run(run, qualifiers=[{"relation_id": "r1", "qual_key": "time",
                                 "qual_value": "1665"}], cost_system="Ours-Full")
    res = runpack.validate(run)
    assert res["errors"] == []
    assert res["warnings"] == []                    # ghost_endpoint=False → 无警告


def test_missing_core_files_error(tmp_path):
    run = tmp_path / "Ours-Full" / "r1"
    _write_run(run, entities=False)
    res = runpack.validate(run)
    assert any("entities.csv" in e for e in res["errors"])


def test_cost_system_mismatch_error(tmp_path):
    run = tmp_path / "Ours-Full" / "r1"
    _write_run(run, cost_system="WRONG")
    res = runpack.validate(run)
    assert any("system" in e for e in res["errors"])


def test_qualifier_bad_reference_error(tmp_path):
    run = tmp_path / "Ours-Full" / "r1"
    _write_run(run, qualifiers=[{"relation_id": "nope", "qual_key": "time",
                                 "qual_value": "1665"}], cost_system="Ours-Full")
    res = runpack.validate(run)
    assert any("qualifiers" in e for e in res["errors"])


def test_ghost_endpoint_warning_not_error(tmp_path):
    run = tmp_path / "Ours-Full" / "r1"
    _write_run(run, ghost_endpoint=True, cost_system="Ours-Full")
    res = runpack.validate(run)
    assert res["errors"] == []
    assert any("e2" in w for w in res["warnings"])  # 未声明端点=警告（幻觉指标职责）


def test_evidence_missing_single_warning(tmp_path):
    # Ours-NoEvidence（属预期）与 B0（无证据绑定）两个场景：evidence.csv 缺失
    # 都只记恰 1 条 warning、零 error（runpack 裁决口径：不按系统名特判）。
    for system in ("Ours-NoEvidence", "Oneshot"):
        run = tmp_path / system / "r1-20261101"
        _write_run(run, evidence=False, cost_system=system)
        res = runpack.validate(run)
        assert res["errors"] == [], system
        assert len(res["warnings"]) == 1, system
        assert "evidence.csv" in res["warnings"][0], system


def test_cost_row_missing_num_key_error(tmp_path):
    run = tmp_path / "Ours-Full" / "r1"
    _write_run(run, cost_system="Ours-Full", cost_drop=("usd",))
    res = runpack.validate(run)
    assert any("NUM" in e and "usd" in e for e in res["errors"])
