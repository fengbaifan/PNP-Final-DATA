"""GraphRAG / LightRAG 框架检索上下文适配器（只取检索上下文，不取框架作答）。

接口假设核实记录（对照已装版本逐项实测）：

lightrag-hku 1.5.7：
- 计划假设的 QueryParam(only_prompt=True) **不存在**；真实字段为
  only_need_context / only_need_prompt（base.py QueryParam 文档字符串）。
  本适配器用 only_need_context=True：query() 返回纯检索上下文、不生成作答
  （operate.py：`only_need_context and not only_need_prompt` 分支返回
  QueryResult(content=context_result.context, llm_generated=False)）。
- LightRAG.query 为同步方法（iscoroutinefunction=False）；
  initialize_storages() 仍是 async（构造时 asyncio.run）。
- mix 模式检索前的关键词抽取**会调用 llm_model_func**（only_need_context
  不豁免），故 llm 绑定为真实角色 lightrag_index（随 LightRAG 批密钥；
  框架原生行为，非占位）。
- QueryParam 默认 enable_rerank=True 但本实例未绑 rerank_model_func，
  显式 enable_rerank=False（确定性；如需框架原生重排在 Stage1-Run 前补绑定）。

graphrag 3.3.0：
- LocalSearch 无 build_context；公开入口为 context builder
  LocalSearchMixedContext.build_context(query) → ContextBuilderResult，
  上下文文本在 .context_chunks（str 或 list[str]）。
- build_context 内部调 map_query_to_entities：纯"查询 embed + 实体描述向量
  检索"（无 LLM），因此 GraphRAG 上下文提取零 LLM 成本。
- GraphRAG 索引产物（产物边界=finalize_graph）entities.parquet **无描述嵌入列**、
  无 lancedb 目录 → 实体向量库在装配时用 embed_unified 对实体描述现建
  （本机 bge-m3，免计费）；社区报告缺失 → reports=[]，实体/关系/文本单元
  上下文照常构建（与 GraphRAG 计分口径一致，docs/experiments/runbooks/smoke.md 的修复记录）。
- builder 以 entity.id 键实体字典（self.entities = {entity.id: entity}），
  故向量库文档 id 必须用 entity.id（embedding_vectorstore_key 默认 ID）。
"""
from __future__ import annotations

import asyncio
import os
from functools import partial
from pathlib import Path

from experiments.expkit.runtime import envload
from experiments.runners import common

# ---------------------------------------------------------------- LightRAG

#: LightRAG 检索前抽关键词所用的模型角色。E3 作答的运行记录与模型检查也从这里取，与实际调用保持一致。
#: 它不随模型轨切换（glm 轨的索引也用它抽关键词），这是已知缺陷；写在一处只是让记录如实反映它。
LIGHTRAG_QUERY_ROLE = "lightrag_index"


def make_lightrag_context(workdir, rag=None):
    """返回 callable(query) -> 检索上下文文本；异常照抛（不静默降级）。"""
    base = rag if rag is not None else _build_lightrag(Path(workdir))

    def context(query: str) -> str:
        from lightrag import QueryParam
        param = QueryParam(mode="mix", only_need_context=True,
                           enable_rerank=False)
        # 兼容两种注入：对象（.query 方法，真实 LightRAG）与
        # 裸函数 fn(query, param=)（离线测试的假 rag/异常注入）
        if hasattr(base, "query"):
            return base.query(query, param=param)
        return base(query, param=param)

    return context


def _build_lightrag(workdir: Path):
    from lightrag import LightRAG
    from lightrag.llm.openai import openai_complete_if_cache, openai_embed
    from lightrag.utils import EmbeddingFunc

    from experiments.expkit.runtime import llm as llm_mod
    envload.load_local_env()
    models = llm_mod.load_models("experiments/configs/models.json")
    chat = models["roles"][LIGHTRAG_QUERY_ROLE]  # 关键词抽取用（mix 模式必需，随 LightRAG 批密钥）
    emb = models["roles"]["embed_unified"]

    async def llm_func(prompt, system_prompt=None, history_messages=None, **kw):
        return await openai_complete_if_cache(
            chat["model"], prompt, system_prompt=system_prompt,
            history_messages=history_messages or [],
            base_url=chat["base_url"],
            api_key=os.environ[chat["api_key_env"]],
            **common.framework_call_params(chat), **kw)

    async def _probe_dim():
        v = await openai_embed.func(texts=["dimension probe"], model=emb["model"],
                                    base_url=emb["base_url"],
                                    api_key=os.environ[emb["api_key_env"]])
        return int(v.shape[1])

    dim = int(asyncio.run(_probe_dim()))   # 同 LightRAG：维度探针实测，不臆造
    rag = LightRAG(
        working_dir=str(workdir),
        llm_model_func=llm_func,
        embedding_func=EmbeddingFunc(
            embedding_dim=dim, max_token_size=8192,
            send_dimensions=bool(emb.get("send_dimensions", True)),
            func=partial(openai_embed.func, model=emb["model"],
                         base_url=emb["base_url"],
                         api_key=os.environ[emb["api_key_env"]])),
        max_graph_nodes=100000)
    asyncio.run(rag.initialize_storages())   # 1.5.7 SDK 必需（同 LightRAG docstring 第 3 点）
    return rag


# ---------------------------------------------------------------- GraphRAG graphrag

_GRAPHRAG_CACHE: dict[str, object] = {}


def make_graphrag_context(index_dir):
    """返回 callable(query) -> 本地检索上下文文本；异常照抛。"""

    def context(query: str) -> str:
        return _graphrag_local_context(query, Path(index_dir))

    return context


def _graphrag_local_context(query: str, index_dir: Path) -> str:
    key = str(Path(index_dir).resolve())
    if key not in _GRAPHRAG_CACHE:   # 装配一次（实体描述 embed），跨查询复用
        _GRAPHRAG_CACHE[key] = _build_graphrag(Path(index_dir))
    return _GRAPHRAG_CACHE[key](query)


def _build_graphrag(output_dir: Path):
    import numpy as np
    import pandas as pd
    from graphrag.query.indexer_adapters import (
        read_indexer_entities,
        read_indexer_relationships,
        read_indexer_text_units,
    )
    from graphrag.query.structured_search.local_search.mixed_context import (
        LocalSearchMixedContext,
        get_tokenizer,
    )
    from graphrag_vectors.vector_store import (
        VectorStore,
        VectorStoreDocument,
        VectorStoreSearchResult,
    )

    from experiments.expkit.runtime import embed as embed_mod, llm as llm_mod
    envload.load_local_env()
    models = llm_mod.load_models("experiments/configs/models.json")
    embed_client = embed_mod.EmbedClient(models["roles"]["embed_unified"])

    e_df = pd.read_parquet(output_dir / "entities.parquet")
    r_df = pd.read_parquet(output_dir / "relationships.parquet")
    t_df = pd.read_parquet(output_dir / "text_units.parquet")
    c_path = output_dir / "communities.parquet"
    c_df = pd.read_parquet(c_path) if c_path.exists() else pd.DataFrame()
    entities = read_indexer_entities(e_df, c_df, community_level=2)
    relationships = read_indexer_relationships(r_df)
    text_units = read_indexer_text_units(t_df)
    # GraphRAG 产物边界=finalize_graph：社区报告缺失 → 空列表（如实，非错误）
    reports: list = []

    class _EmbedVectorStore(VectorStore):
        """查询时现建的实体描述向量库（bge-m3，余弦）；仅供 similarity 查询。"""

        def __init__(self, client, ents):
            self.client = client
            self.ids = [str(e.id) for e in ents]
            texts = [f"{e.title}: {e.description}" for e in ents]
            vecs: list[list[float]] = []
            for i in range(0, len(texts), 32):
                v, _ = client.embed(texts[i:i + 32])
                vecs.extend(v)
            m = np.array(vecs, dtype="float32") if vecs else np.zeros((0, 1), "float32")
            norms = np.linalg.norm(m, axis=1, keepdims=True)
            self.matrix = m / np.where(norms == 0, 1.0, norms)

        def connect(self): pass

        def create_index(self, *a, **kw): pass

        def load_documents(self, *a, **kw):
            raise NotImplementedError("查询侧现建向量库，不走 load_documents")

        def insert(self, *a, **kw):
            raise NotImplementedError("只读向量库")

        def update(self, *a, **kw):
            raise NotImplementedError("只读向量库")

        def remove(self, *a, **kw):
            raise NotImplementedError("只读向量库")

        def count(self) -> int:
            return len(self.ids)

        def search_by_id(self, id):
            i = self.ids.index(str(id))
            return VectorStoreDocument(id=str(id), vector=self.matrix[i].tolist())

        def similarity_search_by_vector(self, vector, k=10):
            q = np.array(vector, dtype="float32")
            q = q / (np.linalg.norm(q) or 1.0)
            sims = self.matrix @ q
            order = np.argsort(-sims)[:k]
            return [VectorStoreSearchResult(
                document=VectorStoreDocument(id=self.ids[int(i)],
                                             vector=self.matrix[int(i)].tolist()),
                score=float(sims[int(i)])) for i in order]

        def similarity_search_by_text(self, text, text_embedder=None, k=10):
            # text_embedder 不用：本库自带 embed_unified（同维度同端点）
            vecs, _ = self.client.embed([text])
            return self.similarity_search_by_vector(vecs[0], k=k)

    store = _EmbedVectorStore(embed_client, entities)

    class _StubEmbedder:
        """占位 text_embedder：similarity_search_by_text 自嵌查询，不经过它。"""

        def embedding(self, input):
            raise NotImplementedError("不应被调用（store 自嵌查询向量）")

    builder = LocalSearchMixedContext(
        entities=entities,
        entity_text_embeddings=store,
        text_embedder=_StubEmbedder(),
        text_units=text_units,
        relationships=relationships,
        community_reports=reports,
        covariates={},
        tokenizer=get_tokenizer())

    def run(query: str) -> str:
        result = builder.build_context(query=query)
        chunks = result.context_chunks
        return chunks if isinstance(chunks, str) else "\n\n".join(chunks)

    return run
