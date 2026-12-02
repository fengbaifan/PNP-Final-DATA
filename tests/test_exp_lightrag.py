import csv
import json

import pytest

from experiments.runners.frameworks import lightrag_runner


def test_adapt_entities_with_type_passthrough():
    # 与 B2 不同：LightRAG 实体带 entity_type 时透传到 type 列（B3 口径差异
    # 如实保留——框架自带 entity_type 抽取，透传是诚实呈现；评分侧免类型
    # 口径已覆盖此差异）。
    entities = [{"id": "e1", "name": "Guercino", "type": "person"},
                {"id": "e2", "name": "Altarpiece", "type": ""}]
    edges = [{"id": "r1", "source": "e1", "target": "e2",
              "predicate": "painted for", "weight": 3.0}]
    ents, rels = lightrag_runner.adapt(entities, edges)
    assert ents[0] == {"entity_id": "e1", "name": "Guercino", "type": "person"}
    assert ents[1] == {"entity_id": "e2", "name": "Altarpiece", "type": ""}
    assert rels[0]["predicate"] == "painted for" and rels[0]["direction"] == "->"
    assert rels[0]["origin"] == "framework"


def test_adapt_duplicate_entity_id_raises():
    # 框架产物 id 重复（数据损坏信号）——如实报错而非静默丢行/覆盖。
    with pytest.raises(ValueError, match="e1"):
        lightrag_runner.adapt([{"id": "e1", "name": "A", "type": "person"},
                           {"id": "e1", "name": "B", "type": "person"}], [])


def test_run_with_mocked_index_writes_b3_layout(tmp_path, monkeypatch):
    # 框架层真实调用留待 Task 14 冒烟：这里 mock _build_index 返回框架形
    # 产物，验证 run() 的 adapt → runs 布局写盘与如实用量口径（mock 未写
    # usage.json 时 cost 兜底 0+note）。
    entities = [{"id": "Guercino", "name": "Guercino", "type": "person"},
                {"id": "Cento", "name": "Cento", "type": "location"}]
    edges = [{"id": "Cento-Guercino", "source": "Guercino", "target": "Cento",
              "predicate": "born in", "weight": 1.0}]
    monkeypatch.setattr(
        lightrag_runner, "_build_index",
        lambda text, workdir, models_cfg: (entities, edges))
    run_dir = lightrag_runner.run(chapter_text="CH7 TEXT", out_root=tmp_path,
                              run_id="r1", workdir=tmp_path / "work")
    assert run_dir == tmp_path / "LightRAG" / "r1"
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert [e["entity_id"] for e in ents] == ["Guercino", "Cento"]
    assert ents[0]["type"] == "person"            # B3 entity_type 透传口径
    rels = list(csv.DictReader(open(run_dir / "relations.csv", encoding="utf-8-sig")))
    assert rels[0] == {"relation_id": "Cento-Guercino", "subject_id": "Guercino",
                       "object_id": "Cento", "predicate": "born in",
                       "direction": "->", "origin": "framework"}
    assert not (run_dir / "qualifiers.csv").exists()       # B3 无 qualifiers
    assert not (run_dir / "evidence.csv").exists()         # 证据指标 N/A（spec §5.1）
    cost = [json.loads(x) for x in
            (run_dir / "cost.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(cost) == 1 and cost[0]["system"] == "LightRAG"
    assert cost[0]["tokens_in"] == 0 and cost[0]["usd"] == 0.0
    assert cost[0]["note"] == "framework-reported-unavailable"  # 拿不到时如实记 0


def test_extract_cost_reads_usage_json(tmp_path):
    # usage.json 是 _build_index 落盘的框架自报用量（token_tracker 聚合）：
    # llm/embed 各一行，usd 按 models.json 角色价格换算，墙钟秒记首行。
    usage = {"llm": {"prompt_tokens": 1000, "completion_tokens": 500,
                     "calls": 3},
             "embed": {"prompt_tokens": 200, "completion_tokens": 0,
                       "calls": 2}}
    (tmp_path / "usage.json").write_text(json.dumps(usage), encoding="utf-8")
    rows = lightrag_runner._extract_cost(tmp_path, _CFG, run_id="r1", seconds=12.5)
    assert [r["stage"] for r in rows] == ["index-llm", "index-embed"]
    assert rows[0]["tokens_in"] == 1000 and rows[0]["tokens_out"] == 500
    assert rows[0]["calls"] == 3
    assert rows[0]["usd"] == round(1000 / 1e6 * 2.0 + 500 / 1e6 * 8.0, 8)
    assert rows[1]["tokens_in"] == 200 and rows[1]["tokens_out"] == 0
    assert rows[1]["usd"] == round(200 / 1e6 * 0.5, 8)
    assert rows[0]["seconds"] == 12.5 and rows[1]["seconds"] == 0.0


_CFG = {"roles": {
    "lightrag_index": {"provider": "deepseek",
                 "base_url": "https://api.deepseek.com/v1",
                 "api_key_env": "LIGHTRAG_DEEPSEEK_API_KEY", "model": "deepseek-chat",
                 "prices": {"in_per_1m": 2.0, "out_per_1m": 8.0}},
    "embed_unified": {"provider": "glm",
                      "base_url": "https://open.bigmodel.cn/api/paas/v4",
                      "api_key_env": "GLM_API_KEY", "model": "embedding-3",
                      "prices": {"in_per_1m": 0.5, "out_per_1m": 0.0}}}}


def test_build_index_guards_fill_freeze_and_missing_env(tmp_path, monkeypatch):
    # 占位模型不得进真实索引；缺密钥环境变量预检（B2/B3 共用 common.check_models）。
    monkeypatch.setenv("LIGHTRAG_DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("GLM_API_KEY", "sk-test")
    bad = {"roles": {"lightrag_index": _CFG["roles"]["lightrag_index"],
                     "embed_unified": dict(_CFG["roles"]["embed_unified"],
                                           model="FILL_FREEZE")}}
    with pytest.raises(ValueError, match="FILL_FREEZE"):
        lightrag_runner._build_index("text", tmp_path / "w", bad)
    monkeypatch.delenv("GLM_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GLM_API_KEY"):
        lightrag_runner._build_index("text", tmp_path / "w", _CFG)


def test_send_dimensions_three_states():
    # 三态：缺省 False / 显式 false / true。send_dimensions 仅对支持
    # Matryoshka 的 embedding 端点（如 GLM embedding-3）置 true；本机 vLLM
    # bge-m3 非 Matryoshka，dimensions 必须不传（2026-11-05 实测 400：
    # "does not support Matryoshka embeddings; dimensions must be unset"），
    # 缺省 False 即不注入 dimensions 参数。
    assert lightrag_runner._send_dimensions({}) is False
    assert lightrag_runner._send_dimensions({"send_dimensions": False}) is False
    assert lightrag_runner._send_dimensions({"send_dimensions": True}) is True


def test_token_tracker_dump_contract():
    # dump() 的键 = usage.json 的键 = _extract_cost 读取的键——写读双方
    # 契约钉死，防任一侧漂移后静默读零（lightrag 适配器回调的计数键：
    # prompt/completion_tokens；embed 侧只回 prompt/total，completion 缺省 0）。
    t = lightrag_runner._TokenTracker()
    assert t.dump() == {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0}
    t.add_usage({"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15})
    t.add_usage({"prompt_tokens": 1, "completion_tokens": 2})   # total 可缺席
    assert t.dump() == {"prompt_tokens": 11, "completion_tokens": 7, "calls": 2}


def test_entity_types_guidance_replaces_builtin_vocab():
    # 2026-11-20 词表对齐（spec §5.2）：指导文本 = 框架原生句式 + 九类纯
    # 标签（与 B2/B1 同源 common.ENTITY_TYPE_LABELS），内置 11 类默认词表
    # 不得残留；框架对 addon_params 该键做非空校验，空值会 ValueError。
    from experiments.runners import common
    g = common.entity_types_guidance()
    assert g.startswith("Classify each entity using one of the following types.")
    assert "use `Other`" in g
    for label in common.ENTITY_TYPE_LABELS:
        assert f"- {label}" in g
    for builtin in ("Creature", "Concept", "Method", "Content", "Data",
                    "Artifact", "NaturalObject"):
        assert builtin not in g                     # 内置默认词表已替换


def test_build_index_injects_entity_types_guidance(tmp_path, monkeypatch):
    # 注入契约：LightRAG 构造必须收到 addon_params["entity_types_guidance"]
    # 且值为 common.entity_types_guidance()（漏传即回落内置 11 类默认——
    # 词表对齐静默失效，属装置缺陷而非框架行为）。FakeRAG 复刻 _index 的
    # 最小交互面（initialize/ainsert/doc_status/导出/finalize）。
    import types
    import lightrag
    from experiments.runners import common

    async def _empty_kg(_sel):
        return types.SimpleNamespace(is_truncated=False, nodes=[], edges=[])

    captured: dict = {}

    class FakeRAG:
        def __init__(self, **kwargs):
            captured.update(kwargs)

            async def _no_failed(statuses, strict=True):
                return {}

            self.doc_status = types.SimpleNamespace(
                get_docs_by_statuses=_no_failed)
            self.chunk_entity_relation_graph = types.SimpleNamespace(
                get_knowledge_graph=_empty_kg)

        async def initialize_storages(self):
            pass

        async def ainsert(self, text):
            pass

        async def finalize_storages(self):
            pass

    monkeypatch.setattr(lightrag, "LightRAG", FakeRAG)
    monkeypatch.setenv("LIGHTRAG_DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("GLM_API_KEY", "sk-test")
    cfg = {"roles": {"lightrag_index": _CFG["roles"]["lightrag_index"],
                     "embed_unified": dict(_CFG["roles"]["embed_unified"],
                                           embedding_dim=2048)}}  # 跳过维度探针
    entities, edges = lightrag_runner._build_index("CH7", tmp_path / "w", cfg)
    assert entities == [] and edges == []          # 空图是如实的 fake 产物
    assert captured["addon_params"]["entity_types_guidance"] == \
        common.entity_types_guidance()
    assert captured["max_graph_nodes"] == 100000    # 既有参数不受注入影响


def test_build_index_passes_sampling_to_every_model_call(tmp_path, monkeypatch):
    """运行器此前只在运行记录里写“温度 0、关思考”，从没交给框架。LightRAG 的模型函数由运行器提供，
    交给它的参数会被原样并入对服务端的请求，所以采样参数必须在这里下发。"""
    import asyncio
    import types
    import lightrag
    import lightrag.llm.openai as lightrag_openai

    async def _empty_kg(_sel):
        return types.SimpleNamespace(is_truncated=False, nodes=[], edges=[])

    async def _no_failed(statuses, strict=True):
        return {}

    captured: dict = {}
    calls: list[dict] = []

    class FakeRAG:
        def __init__(self, **kwargs):
            captured.update(kwargs)
            self.doc_status = types.SimpleNamespace(get_docs_by_statuses=_no_failed)
            self.chunk_entity_relation_graph = types.SimpleNamespace(get_knowledge_graph=_empty_kg)

        async def initialize_storages(self):
            pass

        async def ainsert(self, text):
            pass

        async def finalize_storages(self):
            pass

    async def fake_complete(model, prompt, **kwargs):
        calls.append(kwargs)
        return "{}"

    monkeypatch.setattr(lightrag, "LightRAG", FakeRAG)
    monkeypatch.setattr(lightrag_openai, "openai_complete_if_cache", fake_complete)
    monkeypatch.setenv("LIGHTRAG_DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("GLM_API_KEY", "sk-test")
    cfg = {"roles": {"lightrag_index": dict(_CFG["roles"]["lightrag_index"], thinking="disabled"),
                     "embed_unified": dict(_CFG["roles"]["embed_unified"], embedding_dim=2048)}}
    lightrag_runner._build_index("CH7", tmp_path / "w", cfg)

    asyncio.run(captured["llm_model_func"]("抽取"))
    assert {"temperature": 0.0, "extra_body": {"thinking": {"type": "disabled"}}}.items() <= calls[0].items()


def test_run_meta_says_the_sampling_went_through_the_framework(tmp_path, monkeypatch):
    """经框架下发的采样设置，运行记录要照实说是经框架下发的。"""
    monkeypatch.setattr(lightrag_runner, "_build_index", lambda text, workdir, models_cfg: ([], []))
    run_dir = lightrag_runner.run(chapter_text="CH7 TEXT", out_root=tmp_path,
                                  run_id="r1", workdir=tmp_path / "w")
    meta = json.loads((run_dir / "_meta.json").read_text(encoding="utf-8"))
    assert meta["temperature"] == 0.0 and meta["thinking"] == "disabled"
    assert "框架" in meta["temperature_note"]


def test_run_meta_records_the_framework_version_declared_in_the_config(tmp_path, monkeypatch):
    """运行记录里的框架版本取自 configs/frameworks.json：读错了键，记录里就一直是空的。"""
    from pathlib import Path
    monkeypatch.setattr(lightrag_runner, "_build_index", lambda text, workdir, models_cfg: ([], []))
    run_dir = lightrag_runner.run(chapter_text="CH7 TEXT", out_root=tmp_path,
                                  run_id="r1", workdir=tmp_path / "w")
    meta = json.loads((run_dir / "_meta.json").read_text(encoding="utf-8"))
    declared = json.loads(Path("experiments/configs/frameworks.json").read_text(encoding="utf-8"))
    assert declared["lightrag"] and meta["framework_version"] == declared["lightrag"]


def test_reset_workdir_refuses_foreign_directory(tmp_path):
    # 护栏：非空且无 LightRAG 工件特征、也不在默认工作根下——拒绝清空。
    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "important.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="拒绝清空"):
        lightrag_runner._reset_workdir(foreign)
    assert (foreign / "important.txt").exists()   # 未被误删


def test_reset_workdir_accepts_empty_signature_and_default_root(tmp_path,
                                                                monkeypatch):
    # 空目录、含上一轮工件特征的目录、默认工作根之下——都允许清空重建。
    empty = tmp_path / "empty"
    empty.mkdir()
    lightrag_runner._reset_workdir(empty)
    assert empty.is_dir() and not list(empty.iterdir())

    sig = tmp_path / "sig"
    sig.mkdir()
    (sig / "graph_chunk_entity_relation.graphml").write_text("x", encoding="utf-8")
    (sig / "unrelated.txt").write_text("y", encoding="utf-8")
    lightrag_runner._reset_workdir(sig)
    assert sig.is_dir() and not list(sig.iterdir())

    monkeypatch.setattr(lightrag_runner, "_DEFAULT_WORK_ROOT", tmp_path / "workroot")
    sub = tmp_path / "workroot" / "r1"
    sub.mkdir(parents=True)
    (sub / "anything.bin").write_text("z", encoding="utf-8")
    lightrag_runner._reset_workdir(sub)
    assert sub.is_dir() and not list(sub.iterdir())
