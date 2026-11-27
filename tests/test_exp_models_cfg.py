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
    for role in ("onestep_main", "twostage_main", "graphrag_index", "lightrag_index",
                 "match_assist", "embed_unified", "rerank_unified"):
        entry = roles[role]
        assert entry["provider"] and entry["model"] and entry["base_url"]
        assert entry["api_key_env"]
        assert set(entry["prices"]) == {"in_per_1m", "out_per_1m"}
        assert entry["prices"]["in_per_1m"] >= 0 and entry["prices"]["out_per_1m"] >= 0
    for role in ("judge_a", "judge_b", "answer_open", "answer_closed", "draft_b", "ours_main"):
        entry = roles[role]
        assert entry["provider"] in ("claude-cli", "agy-cli")
        assert entry["cli"] and entry["model"]
        assert "base_url" not in entry and "api_key_env" not in entry
        assert set(entry["prices"]) == {"in_per_1m", "out_per_1m"}
        assert entry["prices"]["in_per_1m"] >= 0 and entry["prices"]["out_per_1m"] >= 0
    assert cfg["fill_at_freeze"]


def test_models_cfg_qa_judge_roles():
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    roles = cfg["roles"]
    for role in ("answer_open", "answer_closed", "ours_main"):
        entry = roles[role]
        assert entry["provider"] == "claude-cli" and entry["cli"] == "claude"
        assert entry["model"] == "glm-5.3"
        assert set(entry["prices"]) == {"in_per_1m", "out_per_1m"}
    assert roles["judge_a"]["provider"] == "claude-cli"
    assert roles["judge_a"]["model"] == "glm-5.4"
    assert roles["judge_b"]["provider"] == "agy-cli"
    assert roles["judge_b"]["cli"] == "agy"
    assert roles["judge_b"]["model"] == "gemini-4-hydrogen"
    assert roles["judge_a"]["provider"] != roles["judge_b"]["provider"]
    rr = roles["rerank_unified"]
    assert rr["base_url"].startswith("http://localhost:")
    assert rr["prices"] == {"in_per_1m": 0.0, "out_per_1m": 0.0}


def test_models_cfg_draft_and_cross_roles():
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    for role in ("draft_a", "e4_cross"):
        r = cfg["roles"][role]
        assert r["model"] == "deepseek-flash"
        assert r["api_key_env"] == "DEEPSEEK_API_KEY"
        assert r["prices"]["in_per_1m"] == 2.0
    db = cfg["roles"]["draft_b"]
    assert db["provider"] == "claude-cli" and db["model"] == "glm-5.3"
    assert "api_key_env" not in db and "base_url" not in db
    assert db["prices"] == {"in_per_1m": 8.0, "out_per_1m": 28.0}


def test_judges_cfg_schema():
    cfg = json.loads(Path("experiments/configs/judges.json").read_text(encoding="utf-8"))
    assert cfg["deepeval_version"] and not cfg["deepeval_version"].startswith("FILL")
    assert cfg["judges"] == ["judge_a", "judge_b"]
    assert cfg["temperature"] == 0.0
    assert cfg["thresholds"]["calibration_agreement"] == 0.85
    assert cfg["thresholds"]["faithfulness"] == 0.5
    assert cfg["dispute_score_gap"] == 0.5


def test_fill_at_freeze_entries_frozen():
    frozen = {
        "roles.onestep_main.model": "deepseek-flash",
        "roles.onestep_main.prices.in_per_1m": 2.0,
        "roles.onestep_main.prices.out_per_1m": 8.0,
        "roles.twostage_main.model": "deepseek-flash",
        "roles.twostage_main.prices.in_per_1m": 2.0,
        "roles.twostage_main.prices.out_per_1m": 8.0,
        "roles.embed_unified.model": "bge-m3",
        "roles.embed_unified.prices.in_per_1m": 0.0,
        "roles.embed_unified.prices.out_per_1m": 0.0,
        "roles.judge_a.model": "glm-5.4",
        "roles.judge_a.prices.in_per_1m": 8.0,
        "roles.judge_a.prices.out_per_1m": 28.0,
        "roles.judge_b.model": "gemini-4-hydrogen",
        "roles.judge_b.prices.in_per_1m": 10.8,
        "roles.judge_b.prices.out_per_1m": 54.0,
        "roles.answer_open.model": "glm-5.3",
        "roles.answer_open.prices.in_per_1m": 8.0,
        "roles.answer_open.prices.out_per_1m": 28.0,
        "roles.answer_closed.model": "glm-5.3",
        "roles.answer_closed.prices.in_per_1m": 8.0,
        "roles.answer_closed.prices.out_per_1m": 28.0,
        "roles.draft_a.model": "deepseek-flash",
        "roles.draft_a.prices.in_per_1m": 2.0,
        "roles.draft_a.prices.out_per_1m": 8.0,
        "roles.draft_b.model": "glm-5.3",
        "roles.draft_b.prices.in_per_1m": 8.0,
        "roles.draft_b.prices.out_per_1m": 28.0,
        "roles.e4_cross.model": "deepseek-flash",
        "roles.e4_cross.prices.in_per_1m": 2.0,
        "roles.e4_cross.prices.out_per_1m": 8.0,
    }
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    assert set(cfg["fill_at_freeze"]) == set(frozen)
    for dotted, expected in frozen.items():
        node = cfg
        for part in dotted.split("."):
            node = node[part]
        assert node == expected
    assert "FILL_FREEZE" not in CFG.read_text(encoding="utf-8")


def test_pyproject_extras_parse_as_requirements():
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    for group, reqs in data["project"]["optional-dependencies"].items():
        for req in reqs:
            Requirement(req)


def test_readme_mentions_every_api_key_env():
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    readme = README.read_text(encoding="utf-8")
    for entry in cfg["roles"].values():
        if entry.get("api_key_env"):
            assert entry["api_key_env"] in readme


def test_d1_dual_model_matrix_and_snapshot_guard(monkeypatch):
    from experiments.runners import common
    import pytest

    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    d1 = cfg["d1_matrix"]
    assert d1["formal_main_table"]["stratification"] == "per_model_track_no_cross_model_diff"
    assert set(d1["formal_main_table"]["systems"]) == {
        "Onestep", "Twostage", "GraphRAG", "LightRAG", "Ours-Full"
    }
    tracks = d1["formal_main_table"]["model_tracks"]
    assert set(tracks) == {"deepseek", "glm"}
    for track_name, tspec in tracks.items():
        for sys_name, role_name in tspec["system_roles"].items():
            assert role_name in cfg["roles"], f"{track_name}/{sys_name} -> {role_name}"
            assert cfg["roles"][role_name]["model_track"] == track_name

    abls = d1["formal_ablations_glm_only"]
    assert abls["interaction_bridge_baseline"] == {"SingleShot-Contract": "singleshot_contract_main"}
    assert "Ours-2Stage" in abls["conditions"]

    # 快照门禁：DeepSeek 已钉死具体日期后缀通过，未钉死的 UNPINNED_ALIAS 在正式模式下必须拒绝
    monkeypatch.setenv("ONESTEP_DEEPSEEK_API_KEY", "dummy-key")
    checked = common.check_models(cfg, ("onestep_main",), "Onestep", require_pinned_snapshot=True)
    assert checked["onestep_main"]["snapshot_id"] == "DeepSeek-V4.1-Flash-1017"

    with pytest.raises(ValueError, match="snapshot_id"):
        common.check_models(cfg, ("singleshot_contract_main",), "SingleShot-Contract",
                            require_pinned_snapshot=True)
