import csv
import json

import pytest

from experiments.runners import b2_graphrag


def test_adapt_artifacts_to_runs_layout():
    entities = [{"id": "e1", "name": "Guercino", "type": " Painter"},
                {"id": "e2", "name": "Altarpiece", "type": ""}]
    edges = [{"id": "r1", "source": "e1", "target": "e2",
              "predicate": "painted for", "weight": 3.0}]
    ents, rels = b2_graphrag.adapt(entities, edges)
    assert ents[0] == {"entity_id": "e1", "name": "Guercino", "type": ""}
    assert ents[1] == {"entity_id": "e2", "name": "Altarpiece", "type": ""}
    assert rels[0]["relation_id"] == "r1" and rels[0]["subject_id"] == "e1"
    assert rels[0]["predicate"] == "painted for" and rels[0]["direction"] == "->"
    assert rels[0]["origin"] == "framework"


def test_adapt_duplicate_entity_id_raises():
    # 框架产物 id 重复（数据损坏信号）——如实报错而非静默丢行/覆盖。
    with pytest.raises(ValueError, match="e1"):
        b2_graphrag.adapt([{"id": "e1", "name": "A"}, {"id": "e1", "name": "B"}], [])


def test_run_with_mocked_index_writes_b2_layout(tmp_path, monkeypatch):
    # 框架层真实调用留待 Task 14 冒烟：这里 mock _build_index 返回框架形
    # 产物，验证 run() 的 adapt → runs 布局写盘与如实用量口径。
    entities = [{"id": "g1", "name": "Guercino", "type": "person"},
                {"id": "g2", "name": "Cento", "type": "place"}]
    edges = [{"id": "r1", "source": "g1", "target": "g2",
              "predicate": "born in", "weight": 2.0}]
    monkeypatch.setattr(
        b2_graphrag, "_build_index",
        lambda text, workdir, models_cfg: (entities, edges))
    run_dir = b2_graphrag.run(chapter_text="CH7 TEXT", out_root=tmp_path,
                              run_id="r1", workdir=tmp_path / "work")
    assert run_dir == tmp_path / "B2" / "r1"
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert [e["entity_id"] for e in ents] == ["g1", "g2"]
    assert all(e["type"] == "" for e in ents)              # B2 免类型口径
    rels = list(csv.DictReader(open(run_dir / "relations.csv", encoding="utf-8-sig")))
    assert rels[0] == {"relation_id": "r1", "subject_id": "g1", "object_id": "g2",
                       "predicate": "born in", "direction": "->",
                       "origin": "framework"}
    assert not (run_dir / "qualifiers.csv").exists()       # B2 无 qualifiers
    assert not (run_dir / "evidence.csv").exists()         # 证据指标 N/A（spec §5.1）
    cost = [json.loads(x) for x in
            (run_dir / "cost.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(cost) == 1 and cost[0]["system"] == "B2"
    assert cost[0]["tokens_in"] == 0 and cost[0]["usd"] == 0.0
    assert cost[0]["note"] == "framework-reported-unavailable"  # 拿不到时如实记 0


_CFG = {"roles": {
    "index_cheap": {"provider": "deepseek",
                    "base_url": "https://api.deepseek.com/v1",
                    "api_key_env": "DEEPSEEK_API_KEY", "model": "deepseek-chat",
                    "prices": {"in_per_1m": 2.0, "out_per_1m": 8.0}},
    "embed_unified": {"provider": "glm",
                      "base_url": "https://open.bigmodel.cn/api/paas/v4",
                      "api_key_env": "GLM_API_KEY", "model": "embedding-3",
                      "prices": {"in_per_1m": 0.5, "out_per_1m": 0.0}}}}


def test_write_settings_wires_models_cfg(tmp_path, monkeypatch):
    # 生成的 settings.yaml 须含 graphrag 3.3.0 的接线关键字段：两模型节用
    # 默认 id（自动接线各工作流）、${ENV} 密钥占位、api_base 指向各自端点、
    # metrics.writer=file（自报用量 jsonl）。
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("GLM_API_KEY", "sk-test")
    b2_graphrag._write_settings(tmp_path, _CFG)
    text = (tmp_path / "settings.yaml").read_text(encoding="utf-8")
    assert "default_completion_model:" in text          # 默认 id（接线 extract_graph 等）
    assert "default_embedding_model:" in text           # 默认 id（接线 embed_text）
    assert "model: deepseek-chat" in text               # index_cheap 角色
    assert "model: embedding-3" in text                 # embed_unified 角色
    assert "api_key: ${DEEPSEEK_API_KEY}" in text       # 密钥只经环境变量
    assert "api_key: ${GLM_API_KEY}" in text
    assert "api_base: https://api.deepseek.com/v1" in text
    assert "api_base: https://open.bigmodel.cn/api/paas/v4" in text
    assert "writer: file" in text                       # 自报用量落 metrics/*.jsonl


def test_write_settings_guards_fill_freeze_and_missing_env(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("GLM_API_KEY", "sk-test")
    bad = {"roles": {"index_cheap": _CFG["roles"]["index_cheap"],
                     "embed_unified": dict(_CFG["roles"]["embed_unified"],
                                           model="FILL_FREEZE")}}
    with pytest.raises(ValueError, match="FILL_FREEZE"):   # 占位模型不得进真实索引
        b2_graphrag._write_settings(tmp_path, bad)
    monkeypatch.delenv("GLM_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GLM_API_KEY"):   # 缺密钥环境变量预检
        b2_graphrag._write_settings(tmp_path, _CFG)
