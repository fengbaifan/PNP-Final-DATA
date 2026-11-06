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


def test_fill_at_freeze_entries_still_pending():
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    for dotted in cfg["fill_at_freeze"]:
        node = cfg
        for part in dotted.split("."):
            node = node[part]
        # 待钉哨兵：模型名为 "FILL_FREEZE"；价格为占位 0.0（钉死后本测试随之更新）
        assert node == "FILL_FREEZE" or node == 0.0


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
