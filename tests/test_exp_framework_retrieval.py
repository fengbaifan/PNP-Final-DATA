import pytest

from experiments.runners.frameworks import framework_retrieval as fr


def test_make_lightrag_context_invokes_only_need_context(tmp_path, monkeypatch):
    # Step 0 实测修正：lightrag-hku 1.5.7 无 only_prompt 字段，
    # 真实字段为 only_need_context / only_need_prompt（计划假设按此调整）
    calls = {}

    class FakeRag:
        def query(self, query, param=None):
            calls["query"], calls["only_need_context"] = query, param.only_need_context
            return "检索上下文：<context>"

    mk = fr.make_lightrag_context(tmp_path, rag=FakeRag())
    out = mk("谁创作了祭坛画？")
    assert out == "检索上下文：<context>"
    assert calls["query"] == "谁创作了祭坛画？" and calls["only_need_context"] is True


def test_make_graphrag_context_reads_local_context(tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "_graphrag_local_context",
                        lambda query, index_dir: "GR 上下文")
    mk = fr.make_graphrag_context(tmp_path / "idx")
    assert mk("q") == "GR 上下文"


def test_lightrag_query_context_sends_the_sampling_settings(tmp_path, monkeypatch):
    """E3 的 LightRAG 条件在检索前要调一次模型抽关键词；这次调用同样带上温度与思考开关。"""
    import asyncio
    import numpy as np
    import lightrag
    import lightrag.llm.openai as lightrag_openai

    seen: dict = {}

    class FakeRag:
        def __init__(self, **kwargs):
            seen.update(kwargs)

        async def initialize_storages(self):
            pass

    async def fake_complete(model, prompt, **kwargs):
        seen["complete_kwargs"] = kwargs
        return "{}"

    class FakeEmbed:
        @staticmethod
        async def func(texts, model, base_url, api_key, **kw):
            return np.zeros((len(texts), 3))

    monkeypatch.setattr(lightrag, "LightRAG", FakeRag)
    monkeypatch.setattr(lightrag_openai, "openai_complete_if_cache", fake_complete)
    monkeypatch.setattr(lightrag_openai, "openai_embed", FakeEmbed)
    monkeypatch.setenv("LIGHTRAG_DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("EMB_API_KEY", "sk-test")

    fr._build_lightrag(tmp_path)
    asyncio.run(seen["llm_model_func"]("谁创作了祭坛画？"))

    assert seen["complete_kwargs"]["temperature"] == 0.0
    assert seen["complete_kwargs"]["extra_body"] == {"thinking": {"type": "disabled"}}


def test_context_errors_are_raised_not_swallowed(tmp_path):
    def boom(query, param=None):
        raise RuntimeError("索引缺失")
    mk = fr.make_lightrag_context(tmp_path, rag=boom)
    with pytest.raises(RuntimeError, match="索引缺失"):
        mk("q")
