"""audit_score 的母体一致性防线：审计表里出现 _meta.json 母体计数里没有的层时必须报错，不能悄悄剔除。

背景：2026-11-24 词表升级到 v12 后，审计表的关系层被原地同步字段，_meta.json 的分层计数没有同步，
300 行样本里 26 行所在的层在计数表里不存在，评分器把它们静默剔除后照常给出加权估计。
"""
from __future__ import annotations

import csv
import json

import pytest

from experiments.scoring import audit_score

FIELDS = ["occurrence_id", "origin", "value_supported", "origin_correct"]


def _write_fields_audit(tmp_path, strata_population, *, adjudicated: bool = True):
    d = tmp_path / "audit"
    d.mkdir()
    (d / "_meta.json").write_text(json.dumps(
        {"seed": 20261030, "layers": {"fields": {"strata_population": strata_population}}}), encoding="utf-8")
    mark = "yes" if adjudicated else ""
    with open(d / "fields.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=FIELDS)
        w.writeheader()
        w.writerows([
            {"occurrence_id": "f1", "origin": "book", "value_supported": mark, "origin_correct": mark},
            {"occurrence_id": "f2", "origin": "external", "value_supported": mark, "origin_correct": mark},
        ])
    return d


def test_score_audit_refuses_sampled_stratum_missing_from_population_counts(tmp_path):
    audit_dir = _write_fields_audit(tmp_path, {"book": 900})   # 母体计数过期：缺 external

    with pytest.raises(ValueError, match="external"):
        audit_score.score_audit(audit_dir)


def test_score_audit_refuses_even_before_any_row_is_adjudicated(tmp_path):
    audit_dir = _write_fields_audit(tmp_path, {"book": 900}, adjudicated=False)

    with pytest.raises(ValueError, match="strata_population"):
        audit_score.score_audit(audit_dir)


def test_score_audit_passes_when_every_sampled_stratum_has_a_population_count(tmp_path):
    audit_dir = _write_fields_audit(tmp_path, {"book": 900, "external": 100})

    block = audit_score.score_audit(audit_dir)["layers"]["fields"]["value_supported"]

    assert block["n_adjudicated"] == 2 and block["stratified_rate"] == 1.0
