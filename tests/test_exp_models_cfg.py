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
    for role in ("b0_main", "b1_main", "b2_index", "b3_index", "match_assist",
                 "embed_unified", "rerank_unified"):
        entry = roles[role]
        assert entry["provider"] and entry["model"] and entry["base_url"]
        assert entry["api_key_env"]
        assert set(entry["prices"]) == {"in_per_1m", "out_per_1m"}
        assert entry["prices"]["in_per_1m"] >= 0 and entry["prices"]["out_per_1m"] >= 0
    for role in ("judge_a", "judge_b", "answer_open", "answer_closed", "draft_b"):
        entry = roles[role]
        assert entry["provider"] in ("claude-cli", "agy-cli")
        assert entry["cli"] and entry["model"]
        assert "base_url" not in entry and "api_key_env" not in entry
        assert set(entry["prices"]) == {"in_per_1m", "out_per_1m"}
        assert entry["prices"]["in_per_1m"] >= 0 and entry["prices"]["out_per_1m"] >= 0
    assert cfg["fill_at_freeze"]


def test_models_cfg_qa_judge_roles():
    # 2026-11-24 用户决定：
    # - answer_open / answer_closed 经 claude -p 执行 glm-5.3（同 draft_b）
    # - judge_a 经 claude -p 执行 glm-5.4；judge_b 经 agy -p 执行 gemini-4-hydrogen（异源双裁判）
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    roles = cfg["roles"]
    for role in ("answer_open", "answer_closed"):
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


def test_models_cfg_phase0_roles():
    # 2026-11-06 计划 4：合成草稿双模型与 E4 跨模型占位（唯一切换点=roles）
    # 2026-11-21：draft_b 通道改本机 claude -p（--bare 零工具无头，模型 glm-5.3，
    # 认证走本机 claude 用户配置，无 api_key_env/base_url；prices 同日补价
    # ¥/1M in/out=8/28）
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
    # 2026-11-05 冻结：chat 统一 deepseek-flash（¥/1M in/out=2/8）；
    # embed_unified=bge-m3 本机服务（免计费，0.0 即真实价）。
    # 2026-11-06 计划 3 增补：judge/answer 四角色占位同价（切换点=roles，
    # 终评前用户确认目标矩阵后仅改本文件并重冻结）
    # 2026-11-06 计划 4 增补：合成草稿双模型与 E4 跨模型占位同价
    # 2026-11-20 拆分：b01_main 拆 b0_main/b1_main（B0–B3 各绑独立密钥环境
    # 变量，模型与价格不变）；index_cheap 拆 b2_index/b3_index 沿袭原
    # index_cheap 不入冻结清单的口径
    # 2026-11-21 增补：draft_b 通道改 claude -p（模型即钉 glm-5.3；prices
    # 同日补价 ¥/1M in/out=8/28）
    frozen = {
        "roles.b0_main.model": "deepseek-flash",
        "roles.b0_main.prices.in_per_1m": 2.0,
        "roles.b0_main.prices.out_per_1m": 8.0,
        "roles.b1_main.model": "deepseek-flash",
        "roles.b1_main.prices.in_per_1m": 2.0,
        "roles.b1_main.prices.out_per_1m": 8.0,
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
    # 2026-11-21 起 draft_b 走本机 claude 认证（无 api_key_env），其余照查
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    readme = README.read_text(encoding="utf-8")
    for entry in cfg["roles"].values():
        if entry.get("api_key_env"):
            assert entry["api_key_env"] in readme
