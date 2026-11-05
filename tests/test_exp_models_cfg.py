import json
import tomllib
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]
CFG = ROOT / "experiments/configs/models.json"
README = ROOT / "experiments/README.md"
PYPROJECT = ROOT / "pyproject.toml"


def test_models_cfg_schema():
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    roles = cfg["roles"]
    for role in ("b01_main", "index_cheap", "match_assist", "embed_unified"):
        entry = roles[role]
        assert entry["provider"] and entry["model"] and entry["base_url"]
        assert entry["api_key_env"]
        assert set(entry["prices"]) == {"in_per_1m", "out_per_1m"}
        assert entry["prices"]["in_per_1m"] >= 0 and entry["prices"]["out_per_1m"] >= 0
    assert cfg["fill_at_freeze"]


def test_fill_at_freeze_entries_frozen():
    # 2026-11-05 冻结：chat 统一 deepseek-flash（¥/1M in/out=2/8）；
    # embed_unified=bge-m3 本机服务（免计费，0.0 即真实价）
    frozen = {
        "roles.b01_main.model": "deepseek-flash",
        "roles.b01_main.prices.in_per_1m": 2.0,
        "roles.b01_main.prices.out_per_1m": 8.0,
        "roles.embed_unified.model": "bge-m3",
        "roles.embed_unified.prices.in_per_1m": 0.0,
        "roles.embed_unified.prices.out_per_1m": 0.0,
    }
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    assert set(cfg["fill_at_freeze"]) == set(frozen)   # 冻结范围不变，防悄悄增删
    for dotted, expected in frozen.items():
        node = cfg
        for part in dotted.split("."):
            node = node[part]
        assert node == expected
    # 无占位残留：钉死后任何字段不得再出现 FILL_FREEZE
    assert "FILL_FREEZE" not in CFG.read_text(encoding="utf-8")


def test_pyproject_extras_parse_as_requirements():
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    for group, reqs in data["project"]["optional-dependencies"].items():
        for req in reqs:
            Requirement(req)  # 非法说明符在此抛 InvalidRequirement（pip 可装性守卫）


def test_readme_mentions_every_api_key_env():
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    readme = README.read_text(encoding="utf-8")
    for entry in cfg["roles"].values():
        assert entry["api_key_env"] in readme
