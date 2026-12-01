"""6.D1 专项回归测试：SingleShot-Contract 同契约单发基线、运行元数据留痕与 Ours-2Stage 粒度消融。"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from experiments.expkit.eval import window_scope
from experiments.runners.baselines import onestep, singleshot_contract
from experiments.runners.ours import prepare_ours


class FakeClient:
    sampling_channel = "http"        # 直连客户端：会下发采样参数

    def __init__(self, reply: str):
        self.reply = reply
        self.prompts: list[str] = []

    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.prompts.append(messages[0]["content"])
        return self.reply, {"prompt_tokens": 200, "completion_tokens": 80}

    def cost_row(self, usage, system, run_id, stage, seconds):
        return {
            "system": system,
            "run_id": run_id,
            "stage": stage,
            "tokens_in": usage["prompt_tokens"],
            "tokens_out": usage["completion_tokens"],
            "calls": 1,
            "usd": 0.004,
            "seconds": seconds,
        }


def test_singleshot_contract_injects_schema_and_writes_full_bundle(tmp_path: Path):
    payload = json.dumps({
        "entities": [
            {"name": "Saint Petronilla", "type": "work", "mentions": ["Petronilla altarpiece"]},
            {"name": "Guercino", "type": "person", "mentions": ["Giovanni Francesco Barbieri"]},
        ],
        "relations": [
            {
                "subject": "Saint Petronilla",
                "object": "Guercino",
                "predicate": "created_by",
                "qualifiers": {"time": "1623"},
            }
        ],
    })
    fc = FakeClient(payload)
    role_cfg = {
        "provider": "claude-cli",
        "model": "glm-5.3",
        "model_track": "glm",
        "snapshot_id": "glm-5.3-pinned-test",
    }
    run_dir = singleshot_contract.run(
        chapter_text="Guercino painted the Petronilla altarpiece (Saint Petronilla) in 1623.",
        client=fc,
        out_root=tmp_path,
        run_id="r1",
        predicates=["created_by", "commissioned_by"],
        role="singleshot_contract_main",
        role_cfg=role_cfg,
    )
    # 命名红线：必须是 SingleShot-Contract，不得是 Ours-SingleShot
    assert run_dir.parent.name == "SingleShot-Contract"
    assert "Ours-SingleShot" not in str(run_dir)

    # 提示词注入了受控谓词与九类语境边界规则
    prompt = fc.prompts[0]
    assert "created_by" in prompt and "commissioned_by" in prompt
    assert "城市 vs 政体" in prompt and "建筑空间 vs 内部作品" in prompt

    # 产物完整且支持窗口投影
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert len(ents) == 2
    emeta = {r["entity_id"]: r for r in csv.DictReader(open(run_dir / "entity_meta.csv", encoding="utf-8-sig"))}
    assert "Petronilla altarpiece" in emeta["saint-petronilla"]["aliases"]
    meta_json = json.loads((run_dir / "_meta.json").read_text(encoding="utf-8"))
    assert meta_json["role"] == "singleshot_contract_main"
    assert meta_json["snapshot_id"] == "glm-5.3-pinned-test"
    assert "singleshot_contract.md" in meta_json["prompt_sha256"]

    wdir = tmp_path / "windows"
    wdir.mkdir()
    (wdir / "windows-ch7.csv").write_text(
        "segment_id,chapter,source_file,line_start,line_end,text\n"
        'chp-7:s1,7,07.md,1,2,"Guercino painted the Petronilla altarpiece (Saint Petronilla) in 1623."\n',
        encoding="utf-8",
    )
    proj = window_scope.project_run_to_window(run_dir, wdir, chapters=(7,))
    assert len(proj["entities"]) == 2 and len(proj["relations"]) == 1


def test_onestep_writes_run_meta_when_role_given(tmp_path: Path):
    fc = FakeClient(json.dumps({
        "entities": [{"name": "Guercino", "type": "person"}],
        "relations": [],
    }))
    rdir = onestep.run(
        chapter_text="Guercino",
        client=fc,
        out_root=tmp_path / "deepseek",
        run_id="r1",
        role="onestep_main",
        role_cfg={"provider": "deepseek", "model": "deepseek-flash", "snapshot_id": "DeepSeek-V4.1-Flash-1017"},
    )
    meta = json.loads((rdir / "_meta.json").read_text(encoding="utf-8"))
    assert meta["system"] == "Onestep"
    assert meta["snapshot_id"] == "DeepSeek-V4.1-Flash-1017"
    assert "onestep.md" in meta["prompt_sha256"]


def test_prepare_ours_supports_ours_2stage_ablation(tmp_path: Path):
    assert "Ours-2Stage" in prepare_ours.CONDITIONS
    box = tmp_path / "box"
    for sub in ("verify", "enrich", "ingest", "relate"):
        p = box / ".agents" / "skills" / sub
        p.mkdir(parents=True)
        (p / "SKILL.md").write_text(f"# {sub}\n原始规则\n", encoding="utf-8")
    (box / ".agents" / "pipeline.md").write_text("# pipeline\nS0-S7\n", encoding="utf-8")

    trimmed = prepare_ours.apply_trim("Ours-2Stage", box)
    assert len(trimmed) == 5
    assert "不单独执行" in (box / ".agents/skills/verify/SKILL.md").read_text(encoding="utf-8")
    assert "不单独执行" in (box / ".agents/skills/enrich/SKILL.md").read_text(encoding="utf-8")
    assert "Ours-2Stage 消融覆盖" in (box / ".agents/pipeline.md").read_text(encoding="utf-8")
    entry = prepare_ours.agents_md("Ours-2Stage", "r1-20261127")
    assert "不执行独立 S3 外部身份核对与 S5 外部补足" in entry
