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
    for role in ("judge_a", "judge_b", "answer_open", "answer_closed", "annot_b", "ours_main"):
        entry = roles[role]
        assert entry["provider"] in ("claude-cli", "agy-cli")
        assert entry["cli"] and entry["model"]
        assert "base_url" not in entry and "api_key_env" not in entry
        assert set(entry["prices"]) == {"in_per_1m", "out_per_1m"}
        assert entry["prices"]["in_per_1m"] >= 0 and entry["prices"]["out_per_1m"] >= 0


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


def test_models_cfg_annotator_roles():
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    assert "e4_cross" not in cfg["roles"]
    assert "d1_matrix" not in cfg
    r = cfg["roles"]["annot_a"]
    assert r["model"] == "deepseek-flash"
    assert r["api_key_env"] == "DEEPSEEK_API_KEY"
    assert r["prices"]["in_per_1m"] == 2.0
    db = cfg["roles"]["annot_b"]
    assert db["provider"] == "claude-cli" and db["model"] == "glm-5.3"
    assert "api_key_env" not in db and "base_url" not in db
    assert db["prices"] == {"in_per_1m": 8.0, "out_per_1m": 28.0}


def test_judges_cfg_is_complete_and_names_judges_from_two_different_providers():
    """仓库里的裁判配置：每个键都有代码读、必填项齐全（读取器把关），名单里的裁判都在 models.json 里且来自两家。"""
    from experiments.scoring import judge_layer

    cfg = judge_layer.load_judges_config("experiments/configs/judges.json")
    roles = json.loads(CFG.read_text(encoding="utf-8"))["roles"]
    assert all(judge in roles for judge in cfg["judges"])
    assert len(cfg["judges"]) == 2 and len({roles[judge]["provider"] for judge in cfg["judges"]}) == 2


def test_every_role_has_a_real_model_and_price():
    """models.json 里没有占位值：每个角色都写明了模型与两项单价。迭代期不钉版本，也就没有“冻结时才填”的值。"""
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    for name, entry in cfg["roles"].items():
        assert entry["model"] and "FILL" not in str(entry["model"]), name
        assert all(entry["prices"][k] is not None for k in ("in_per_1m", "out_per_1m")), name


def test_framework_versions_agree_with_the_pins_that_install_them():
    """写进运行记录的框架版本（frameworks.json）要和实际安装的钉定（pyproject.toml）是同一个数：两处手写，改了一处没改另一处就报错。"""
    data = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    pins = {}
    for req in data["project"]["optional-dependencies"]["frameworks"]:
        parsed = Requirement(req)
        pins[parsed.name] = next(iter(parsed.specifier)).version
    declared = json.loads((ROOT / "experiments/configs/frameworks.json").read_text(encoding="utf-8"))
    assert declared["graphrag"] == pins["graphrag"] and declared["lightrag"] == pins["lightrag-hku"]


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
    from experiments.expkit import matrix
    from experiments.runners import common
    import pytest

    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    systems = matrix.load_systems()
    assert set(matrix.known_tracks()) == {"deepseek", "glm"}
    main_sys = {
        name for name, spec in systems.items()
        if any(ts.in_main_table for ts in spec.tracks.values())
    }
    assert main_sys == {"Onestep", "Twostage", "GraphRAG", "LightRAG", "Ours-Full"}
    for sys_name, spec in systems.items():
        for track_name, tspec in spec.tracks.items():
            assert tspec.role in cfg["roles"], f"{track_name}/{sys_name} -> {tspec.role}"
            assert cfg["roles"][tspec.role]["model_track"] == track_name

    assert systems["SingleShot-Contract"].tracks["glm"].role == "singleshot_contract_main"
    assert "Ours-2Stage" in systems

    monkeypatch.setenv("ONESTEP_DEEPSEEK_API_KEY", "dummy-key")
    monkeypatch.setenv("GLM_API_KEY", "dummy-key")
    checked = common.check_models(cfg, ("onestep_main",), "Onestep", require_pinned_snapshot=True)
    assert checked["onestep_main"]["snapshot_id"] == "DeepSeek-V4.1-Flash-1017"

    glm_roles = tuple(
        spec.tracks["glm"].role for spec in systems.values() if "glm" in spec.tracks
    )
    passed = common.check_models(cfg, glm_roles, "GLM", require_pinned_snapshot=True)
    assert all(passed[r]["snapshot_id"] == "glm-5.3" for r in glm_roles)

    bad = json.loads(json.dumps(cfg))
    bad["roles"]["singleshot_contract_main"]["snapshot_id"] = "UNPINNED_ALIAS:glm-5.3"
    with pytest.raises(ValueError, match="snapshot_id"):
        common.check_models(bad, ("singleshot_contract_main",), "SingleShot-Contract",
                            require_pinned_snapshot=True)


def _participant_roles() -> set[str]:
    from experiments.expkit import matrix

    roles: set[str] = set()
    for spec in matrix.load_systems().values():
        for ts in spec.tracks.values():
            roles.add(ts.role)
    return roles


def test_answering_roles_declare_their_model_version():
    """E3 的作答角色与其他参评角色同一要求：写明版本代号，正式运行的模型检查才拦得住换了版本。"""
    from experiments.runners import common
    models = json.loads(CFG.read_text(encoding="utf-8"))
    passed = common.check_models(models, ("answer_open", "answer_closed"), "E3 问答",
                                 require_pinned_snapshot=True)
    assert passed["answer_open"]["snapshot_id"] == "glm-5.3"
    assert passed["answer_closed"]["snapshot_id"] == "glm-5.3"


def test_thinking_policy_is_channel_uniform():
    """通道级 thinking 裁定（2026-11-28）：走 CLI 的参评系统保持默认（不注入），
    走 API 的一律 disabled。GraphRAG/LightRAG 只能走 API，属结构性通道差异。"""
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    for role in sorted(_participant_roles()):
        entry = cfg["roles"][role]
        if entry["provider"] in ("claude-cli", "agy-cli"):
            assert "thinking" not in entry, f"CLI 角色 {role} 不得注入 thinking（应保持通道默认）"
        else:
            assert entry.get("thinking") == "disabled", f"API 角色 {role} 须统一禁用 thinking"


def test_deepseek_roles_share_api_model_id():
    """版本只由 snapshot_id 表达；model 必须是提供方接受的 id。

    DeepSeek 端点 /v1/models 只返回 deepseek-flash / deepseek-v4-pro，
    把版本串 DeepSeek-V4.1-Flash-1017 填进 model 会被拒（2026-11-28 修正）。
    """
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    ids = {r["model"] for r in cfg["roles"].values() if r.get("provider") == "deepseek"}
    assert ids == {"deepseek-flash"}
