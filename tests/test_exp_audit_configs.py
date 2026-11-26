"""审计抽样表的配置一致性：生成器写出的裁决列必须与预标注要填的字段是同一套。

背景：2026-11-19 金标术语收窄后，实体层的裁决字段在 preannotate.json 里由 gold_entity 改为 merge_target，
layers.json 没有同步；2026-11-26 按现行知识表重抽审计表时暴露。入库审计表与生成器配置是否一致，
另见 test_exp_audit_sheets_committed.py。
"""
from __future__ import annotations

import json

from experiments.expkit.freeze import inputs

CONFIGS = inputs.REPO_ROOT / "experiments" / "configs"


def test_sheet_adjudication_columns_match_preannotation_fields_for_every_layer():
    layers = json.loads((CONFIGS / "layers.json").read_text(encoding="utf-8"))["layers"]
    pre = json.loads((CONFIGS / "preannotate.json").read_text(encoding="utf-8"))

    for name, spec in layers.items():
        assert set(spec["adjudication_fields"]) == set(pre[name]), name
