"""入库的审计抽样表必须是当前生成器配置的产物：裁决列、行数、分组都与 configs/layers.json 和 _meta.json 对得上。

审计目录被 .gitignore 忽略，表与配置的漂移不会出现在 git status 里，只能靠测试发现。本测试读取入库的审计表，
须与重抽后的审计表一同提交。
"""
from __future__ import annotations

import csv
import json

from experiments.expkit.audit import sheets
from experiments.expkit.freeze import inputs

CONFIGS = inputs.REPO_ROOT / "experiments" / "configs"
AUDIT = inputs.REPO_ROOT / "experiments" / "data" / "audit"


def test_committed_audit_sheets_match_their_generator_config():
    layers = json.loads((CONFIGS / "layers.json").read_text(encoding="utf-8"))["layers"]
    meta = json.loads((AUDIT / "_meta.json").read_text(encoding="utf-8"))

    for name, spec in layers.items():
        with open(AUDIT / f"{name}.csv", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            header = list(reader.fieldnames or [])
            rows = list(reader)
        assert header[-len(spec["adjudication_fields"]):] == spec["adjudication_fields"], name
        assert len(rows) == spec["n"] == meta["layers"][name]["sampled"], name
        population = meta["layers"][name]["strata_population"]
        sampled = {sheets._strata_key(r, spec["strata"]) for r in rows} if spec["strata"] else set()
        assert sampled <= set(population), name
