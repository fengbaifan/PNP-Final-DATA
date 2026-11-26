"""E4 扰动不变性的匹配表生成：补上 `stability --perturb-matches-dir` 所需的 `<变体>.csv`。

背景：比较扰动前后的产出，得先把两轮的实体配上对（基线轮的 A = 扰动轮的 A'）。评分命令只会读
现成的匹配表，此前仓库里没有任何命令生成它，照手册走到这一步会卡住。
口径：以基线轮书内实体为金标侧、各扰动变体书内实体为系统侧，离线跑实体对齐（不调 LLM）；
只有名称/别名精确一致的配对自动确认，其余留歧义队列、不进分子，并披露数量。
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from experiments.expkit.stability import perturb_match
from experiments.scoring import stability

ENT_HEADER = ["entity_id", "name", "type"]
REL_HEADER = ["relation_id", "subject_id", "object_id", "predicate", "direction", "origin"]


def _write_csv(path: Path, header: list[str], rows: list[tuple]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)


def _mk_e4(root: Path) -> tuple[Path, Path]:
    """基线轮与一个扰动变体。扰动轮里只有 Andrea Sacchi 的名称逐字不变；Maratta 少了名，Albani 是新出现的。"""
    base = root / "E4" / "repeat" / "r1-20261126"
    per = root / "E4" / "perturb" / "reflow-p1"
    _write_csv(base / "entities.csv", ENT_HEADER,
               [("b1", "Carlo Maratta", "person"), ("b2", "Andrea Sacchi", "person"), ("b3", "Pietro da Cortona", "person")])
    _write_csv(per / "entities.csv", ENT_HEADER,
               [("p1", "Maratta", "person"), ("p2", "Andrea Sacchi", "person"), ("p9", "Francesco Albani", "person")])
    _write_csv(base / "relations.csv", REL_HEADER, [("br1", "b1", "b2", "trained_by", "->", "book")])
    _write_csv(per / "relations.csv", REL_HEADER, [("pr1", "p1", "p2", "trained_by", "->", "book")])
    for d, system in ((base, "E4-repeat"), (per, "E4-perturb")):
        _write_csv(d / "mentions.csv", ["name"], [("Guercino",)])
        _write_csv(d / "statements.csv", ["statement_id"], [("s1",)])
        _write_csv(d / "identity-groups.csv", ["group_key"], [])
        _write_csv(d / "relation-candidates.csv", ["cand_key"], [])
        (d / "cost.jsonl").write_text(json.dumps({"system": system, "usd": 0.1}) + "\n", encoding="utf-8")
    return base, per


def _rows(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def test_builds_one_match_table_per_variant_and_feeds_the_scorer(tmp_path: Path):
    base, per = _mk_e4(tmp_path)
    out = tmp_path / "matches"

    meta = perturb_match.build_perturb_matches(tmp_path / "E4", base, out)

    rows = _rows(out / "reflow-p1.csv")
    confirmed = {r["gold_id"]: r["sys_id"] for r in rows if r["confirmed"] == "true"}
    assert confirmed == {"b2": "p2"}                    # 离线口径：只有名称精确一致的自动确认
    assert all(r["gold_id"] != "b3" for r in rows)      # da Cortona 与 Albani 无缘，不成对
    assert {r["gold_id"] for r in _rows(out / "reflow-p1.ambiguity.csv")} == {"b1"}
    v = meta["variants"]["reflow-p1"]
    assert v["entities_perturbed"] == 3 and v["confirmed"] == 1 and v["retained_1to1"] == 2
    assert v["unconfirmed_fraction_of_retained"] == pytest.approx(0.5)

    inv = stability.invariance(base, per, out / "reflow-p1.csv")
    assert inv["entity_matched_fraction"] == pytest.approx(1 / 3)   # 未确认的不进分子
    assert inv["retained_pairs"] == 2 and inv["unconfirmed_pairs"] == 1


def test_never_overwrites_an_existing_table_unless_forced(tmp_path: Path):
    base, _ = _mk_e4(tmp_path)
    out = tmp_path / "matches"
    perturb_match.build_perturb_matches(tmp_path / "E4", base, out)
    table = out / "reflow-p1.csv"
    table.write_text(table.read_text(encoding="utf-8-sig").replace("true", "TRUE"), encoding="utf-8")   # 人工改过的痕迹

    with pytest.raises(FileExistsError):
        perturb_match.build_perturb_matches(tmp_path / "E4", base, out)
    assert "TRUE" in table.read_text(encoding="utf-8")

    perturb_match.build_perturb_matches(tmp_path / "E4", base, out, overwrite=True)
    assert "TRUE" not in table.read_text(encoding="utf-8")


def test_stability_cli_names_the_variants_whose_match_table_is_missing(tmp_path: Path, capsys):
    base, _ = _mk_e4(tmp_path)

    stability.main(["--runs", str(tmp_path / "E4"), "--out", str(tmp_path / "scores"), "--groups", "repeat/*",
                    "--perturb-baseline", str(base), "--perturb-matches-dir", str(tmp_path / "matches")])

    err = capsys.readouterr().err
    assert "reflow-p1" in err and "perturb_match" in err
    assert json.loads((tmp_path / "scores" / "stability.json").read_text(encoding="utf-8"))["perturb_invariance"] == {}


def test_stability_cli_needs_the_matches_dir_when_a_baseline_is_given(tmp_path: Path):
    base, _ = _mk_e4(tmp_path)
    with pytest.raises(SystemExit):
        stability.main(["--runs", str(tmp_path / "E4"), "--out", str(tmp_path / "scores"), "--groups", "repeat/*",
                        "--perturb-baseline", str(base)])


def test_match_tables_then_scoring_run_end_to_end(tmp_path: Path):
    base, _ = _mk_e4(tmp_path)
    out = tmp_path / "matches"
    perturb_match.build_perturb_matches(tmp_path / "E4", base, out)

    stability.main(["--runs", str(tmp_path / "E4"), "--out", str(tmp_path / "scores"), "--groups", "repeat/*",
                    "--perturb-baseline", str(base), "--perturb-matches-dir", str(out)])

    pinv = json.loads((tmp_path / "scores" / "stability.json").read_text(encoding="utf-8"))["perturb_invariance"]
    assert pinv["reflow-p1"]["entity_matched_fraction"] == pytest.approx(1 / 3)
    assert pinv["reflow-p1"]["unconfirmed_pairs"] == 1
