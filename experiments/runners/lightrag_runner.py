"""LightRAG 框架基线：库调用索引 → 产物适配为 runs 布局（spec §5.1）。

两层结构：
- adapt()：框架产物行 → runs 布局行的纯适配，无框架依赖，离线可测
  （tests/test_exp_lightrag.py 只测这层与 run 编排；框架层真实调用冒烟见 runners/smoke.md）。
- _build_index()：对照已安装 lightrag-hku 1.5.7 实装（本机 site-packages
  源码逐一核实，见各处"lightrag-hku 1.5.7:"注释），Python API 路线（与
  GraphRAG 的 CLI 路线不同）：LightRAG(working_dir=…, addon_params=九类标签
  指导, llm_model_func=…, embedding_func=…) → initialize_storages →
  ainsert(全章文本) → finalize_storages → get_knowledge_graph 导出实体/关系。

LightRAG 指标适配口径（spec §5.1 与 Schema v3 双轨评测）：
- 实体透传 entity_type：LightRAG 自带 entity_type 抽取，透传到 type 列
  是诚实呈现；经 addon_params["entity_types_guidance"] 注入
  九类纯标签（common.entity_types_guidance()，整体替换内置 11 类默认
  指导——传入即替换不叠加，prompt.py resolve_entity_extraction_prompt_
  profile），与 GraphRAG/Twostage 同目标词表（spec §5.2）；评分侧同报严格（类型一致）与
  宽松（免类型）双口径实体 F1（GraphRAG/LightRAG 均透传各自框架产出的类型）；
- 关系仅宽松 F1：谓词 freeform（取框架关系行的 keywords 字段原样——
  LightRAG 的谓词类似物，空则退 description），由裁判层映射，不做
  受控谓词表过滤；
- 证据指标 N/A：框架索引不产出章节行级证据绑定，evidence 恒空。

索引工作目录默认 experiments/.work/lightrag/<run_id>（.gitignore 忽略，产物
大：LLM 缓存、nano-vectordb、graphml 等），runs 布局产物照常写
experiments/data/runs。每次索引前整个重建 workdir（_reset_workdir：带工件
特征护栏防误删无关目录）：LightRAG 是库调用非 CLI，缓存/向量库/图全在
同一目录，无 GraphRAG 那种可单独保留的 cache/——防陈旧产物混入新成本，宁可
每轮全价重索引（成本如实入 cost 行）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import shutil
from functools import partial
from pathlib import Path

from experiments.expkit import run_bundle
from experiments.expkit.runtime import jsonio, llm
from experiments.runners import common

_CONFIGS = Path(__file__).resolve().parents[1] / "configs"
_MODELS_CFG = _CONFIGS / "models.json"
_DEFAULT_WORK_ROOT = Path("experiments/.work/lightrag")   # cwd 相对，gitignored

_CHAT_ROLE = "lightrag_index"     # 框架索引的 chat 模型（实体/关系抽取）
_EMBED_ROLE = "embed_unified"     # 框架索引的 embedding 模型（统一 embedder）


def adapt(entities: list[dict], edges: list[dict]) -> tuple[list[dict], list[dict]]:
    """框架产物行 → runs 布局行：(entities_rows, relations_rows)。

    - entity_id：框架 id 透传（str() 归一）；name：框架原名原样；
    - type：entity_type 存在时透传（与 GraphRAG 一致，见模块 docstring），
      框架行缺 type 键时恒 ""；
    - relation_id/端点 id：同上透传；谓词取框架 keywords 原样（freeform）；
    - direction 恒 "->"（框架关系无方向语义）；origin 恒 "framework"；
    - weight 等附加列丢弃；重复实体 id 抛 ValueError（数据损坏如实报）。
    """
    seen: set[str] = set()
    ent_rows: list[dict] = []
    for e in entities:
        eid = str(e.get("id", ""))
        if eid in seen:
            raise ValueError(f"框架实体 id 重复：{eid!r}")
        seen.add(eid)
        ent_rows.append({"entity_id": eid, "name": str(e.get("name", "")),
                         "type": str(e.get("type", ""))})
    rel_rows: list[dict] = []
    for r in edges:
        rel_rows.append({"relation_id": str(r.get("id", "")),
                         "subject_id": str(r.get("source", "")),
                         "object_id": str(r.get("target", "")),
                         "predicate": str(r.get("predicate", "")),
                         "direction": "->", "origin": "framework"})
    return ent_rows, rel_rows


def _release_lightrag_log() -> None:
    """关闭并清空 "lightrag" logger 的全部 handler。

    lightrag-hku 1.5.7 的 setup_logger 换新 handlers 时不 close 旧的
    （utils.py 里 handlers=[] 直接赋值），RotatingFileHandler 句柄在
    Windows 上会锁住 workdir/lightrag.log，令下一轮 workdir 重建的
    rmtree 报 WinError 32——本函数在每个 _build_index 出口显式关闭。
    """
    lg = logging.getLogger("lightrag")
    for h in list(lg.handlers):
        h.close()
    lg.handlers = []


class _TokenTracker:
    """token_tracker 协议的最小实现：累加各次调用的 API 自报用量。

    lightrag-hku 1.5.7 依据：llm/openai.py 的 openai_complete_if_cache 与
    openai_embed 均接受 token_tracker 形参，API 响应带 usage 时调用其
    add_usage(dict)（complete 报 prompt/completion/total_tokens，embed 报
    prompt/total_tokens）。add_usage 只在事件循环线程内被调，无需加锁。
    """

    def __init__(self) -> None:
        self.prompt_tokens = 0
        self.completion_tokens = 0
        self.calls = 0

    def add_usage(self, counts: dict) -> None:
        self.prompt_tokens += int(counts.get("prompt_tokens") or 0)
        self.completion_tokens += int(counts.get("completion_tokens") or 0)
        self.calls += 1

    def dump(self) -> dict:
        return {"prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "calls": self.calls}


# workdir 工件特征：目录含任一即视为上一轮 LightRAG 索引产物（lightrag-hku
# 1.5.7 落盘文件名，见 kg/networkx_impl.py graph_{namespace}.graphml 与
# kg/json_kv_impl.py kv_store_{namespace}.json 等），_reset_workdir 据此放行清空。
_WORKDIR_SIGNATURES = ("graph_chunk_entity_relation.graphml", "usage.json",
                      "lightrag.log", "kv_store_full_docs.json",
                      "vdb_entities.json")


def _reset_workdir(workdir: Path) -> None:
    """清空重建 workdir，带护栏防误删任意目录。

    仅当目录满足下列之一才允许清空：不存在（直接新建）、为空、含
    LightRAG 工件特征（_WORKDIR_SIGNATURES，上一轮索引产物）、或位于
    默认工作根 experiments/.work/b3 之下；否则抛 ValueError——用户
    --workdir 指错到有无关文件的目录时如实拒绝，而非静默 rmtree。
    """
    workdir = Path(workdir)
    if not workdir.exists():
        workdir.mkdir(parents=True)
        return
    under_default = _DEFAULT_WORK_ROOT.resolve() in workdir.resolve().parents
    has_signature = any((workdir / s).exists() for s in _WORKDIR_SIGNATURES)
    is_empty = not any(workdir.iterdir())
    if not (under_default or has_signature or is_empty):
        raise ValueError(
            f"workdir {workdir} 非空且无 LightRAG 工件特征（也不在默认工作根 "
            f"{_DEFAULT_WORK_ROOT} 下）——拒绝清空，防误删无关目录")
    shutil.rmtree(workdir)
    workdir.mkdir(parents=True)


def _send_dimensions(embed_cfg: dict) -> bool:
    """embed 角色配置 send_dimensions 键（缺省 False）→ EmbeddingFunc 是否
    向 API 传 dimensions 参数。

    send_dimensions 仅对支持 Matryoshka 的 embedding 端点（如 GLM
    embedding-3）置 true；本机 vLLM bge-m3 非 Matryoshka，带 dimensions 每次批量
    embed 都 400："Model 'bge-m3' does not support Matryoshka embeddings;
    dimensions must be unset"（2026-11-05 实测）。缺省 False 即 dimensions
    恒不传，对一切 OpenAI 兼容端点安全（lightrag-hku 1.5.7：send_dimensions=True
    时 EmbeddingFunc.__call__ 注入 kwargs["embedding_dim"]，openai_embed 把它放进
    API dimensions 参数）。探针路径（openai_embed.func 直调、不传
    embedding_dim）不受本开关影响。
    """
    return bool(embed_cfg.get("send_dimensions", False))


def _build_index(chapter_text: str, workdir: Path,
                 models_cfg: dict, chat_role: str = _CHAT_ROLE) -> tuple[list[dict], list[dict]]:
    """库调用索引一章文本，返回框架形产物 (entities, edges)。

    仅限 CLI/脚本等无事件循环的同步上下文调用：内部 asyncio.run 要求
    调用线程无运行中的事件循环，Jupyter 等已在循环内的环境会 RuntimeError
    （同 lightrag 自家同步包装 _run_sync 的限制），须改用 ainsert 系
    异步入口自行编排。
    lightrag-hku 1.5.7 路线（本函数不在装置测试中真实调用，冒烟记录见 runners/smoke.md；
    全部接口经本机 site-packages 源码 + mock 探针实测核实）：
    1. 重建 workdir（_reset_workdir：无 CLI、无分目录，全量重建防陈旧，
       带工件特征护栏防误删无关目录）。
    2. LightRAG(working_dir=…, llm_model_func=…, embedding_func=…)：
       存储默认即 NetworkX 图 + JsonKV + NanoVectorDB（构造参数
       kv_storage/graph_storage 默认值），无需外部服务；
       llm_model_func 用 lightrag.llm.openai.openai_complete_if_cache 的
       服务端同款包装（api/lightrag_server.py create_optimized_
       openai_llm_func：async (prompt, system_prompt, history_messages,
       **kwargs) -> str，base_url/api_key 经 kwargs 注入——OpenAI 兼容端点
       [DeepSeek/GLM 的 /v1] 即可对接）；embedding_func 注意 openai_embed
       出厂即 @wrap_embedding_func_with_attrs(embedding_dim=1536) 装饰过的
       EmbeddingFunc（llm/openai.py），直接调用或 partial 再包一层都会经
       其 __call__ 按 1536 校验维度——非 1536 维端点（如 GLM embedding-3
       默认 2048）直接 ValueError。两处一律取解包的原始函数
       openai_embed.func（EmbeddingFunc 文档自述的 ❌ partial(ollama_embed)
       /✅ partial(ollama_embed.func) 模式，lightrag 服务端同款解包）；
       embedding_dim 必填：models.json 可选 embedding_dim 键，缺省对端点
       发一条探针 embed 实测维度（计入 tracker 用量，不臆造维度值；探针
       路径 openai_embed.func 直调、不传 embedding_dim，不受 dimensions
       影响）。send_dimensions 由 _send_dimensions(embed) 决定（embed 角色
       send_dimensions 键，缺省 False）：仅对支持 Matryoshka 的端点（如
       GLM embedding-3）置 true，把该 dim 钉进 API dimensions 参数——后续
       批量 embed 与探针实测严格一致；本机 vLLM bge-m3 非 Matryoshka，
       dimensions 必须不传（2026-11-05 实测：带 dimensions=1024 即 400，
       "Model 'bge-m3' does not support Matryoshka embeddings; dimensions
       must be unset"）。
       max_graph_nodes 抬高到 100000：get_knowledge_graph("*") 的导出上限
       默认 1000（kg/networkx_impl.py），单章实体量远低于此但如实放行。
    3. ainsert 前必须显式 await initialize_storages()（不调则
       PipelineNotInitializedError——与旧版 README 的"直接 insert"模式
       不同，1.5.7 SDK 需自管存储生命周期），全流程包在一个 asyncio.run
       里，finally 中 finalize_storages() 落盘。ainsert 会吞掉单文档抽取
       失败（只记 ERROR 日志、doc_status 标 failed），故其后必查
       doc_status 的 FAILED 状态并如实抛错——空图不得冒充成功产物。
    4. 导出在 finalize_storages() 之前：get_knowledge_graph 经
       NetworkXStorage._get_graph 读内存驻留的 _graph（写入路径即改内存
       图，finalize 只负责落盘 graphml 与关存储；kg/networkx_impl.py），
       不依赖 finalize 的落盘时序。nodes[].properties 含 entity_type/
       description、edges[].properties 含 keywords/description/weight；
       节点 id 即实体名、边端点同名（框架以名为键）；边端点经字母序
       规范化且关系无方向语义（direction 恒 "->"）。is_truncated 为真
       则抛错（导出被截断是产物不完整，如实报）。
    5. token 用量：两个 _TokenTracker 分别注入 complete/embed 适配器（见
       _TokenTracker docstring）；usage.json 的写入在外层 finally——
       ainsert 中途失败或导出截断 raise 时，已花费的 token 照样落盘
       供事后核对，不随异常丢失。
    """
    checked = common.check_models(models_cfg, (chat_role, _EMBED_ROLE), "LightRAG")
    chat, embed = checked[chat_role], checked[_EMBED_ROLE]

    # 库调用非 CLI：workdir 全量重建（graphml/vdb/llm 缓存混在同一目录，
    # 无法像 GraphRAG 那样只清 metrics+output 而保留 cache/；护栏见 _reset_workdir）。
    workdir = Path(workdir).resolve()
    _reset_workdir(workdir)

    # lightrag-hku 1.5.7: 构造参数 log_level/log_file_path 已弃用，改用
    # lightrag.utils.setup_logger（日志落 workdir 供冒烟排查，控制台降噪）。
    # 注意其实现是 handlers=[] 直接换新且不 close 旧文件句柄（utils.py
    # setup_logger）——Windows 上句柄不关会锁住 lightrag.log，使下一轮
    # workdir 重建的 rmtree 失败；故本函数出口处显式 close（见 finally）。
    from lightrag.utils import setup_logger
    setup_logger("lightrag", level="WARNING",
                 log_file_path=str(workdir / "lightrag.log"))

    llm_tracker = _TokenTracker()
    embed_tracker = _TokenTracker()

    async def _index() -> tuple[list[dict], list[dict]]:
        # lightrag-hku 1.5.7: OpenAI 兼容 LLM 注入（服务端同款包装见
        # docstring 第 2 点）；token_tracker 是适配器的一等形参。
        from lightrag import LightRAG
        from lightrag.llm.openai import openai_complete_if_cache, openai_embed
        from lightrag.utils import EmbeddingFunc

        async def llm_func(prompt, system_prompt=None, history_messages=None,
                           **kwargs):
            return await openai_complete_if_cache(
                chat["model"], prompt, system_prompt=system_prompt,
                history_messages=history_messages or [],
                base_url=chat["base_url"],
                api_key=os.environ[chat["api_key_env"]],
                token_tracker=llm_tracker, **kwargs)

        dim = embed.get("embedding_dim")
        if not dim:
            # 探针实测维度（一次 1 token 级 embed，用量如实入 tracker）：
            # embedding-3 等模型支持多维度输出，不臆造。注意经 .func 解包
            # 调原始函数——直接 await openai_embed(…) 会走其出厂装饰的
            # EmbeddingFunc.__call__ 并按硬编码 1536 校验维度（见 docstring
            # 第 2 点），非 1536 维端点当场 ValueError。
            probe = await openai_embed.func(
                texts=["dimension probe"], model=embed["model"],
                base_url=embed["base_url"],
                api_key=os.environ[embed["api_key_env"]],
                token_tracker=embed_tracker)
            dim = int(probe.shape[1])

        rag = LightRAG(
            working_dir=str(workdir),
            # 九类标签词表（2026-11-20，与 GraphRAG/Twostage 同目标词表，spec §5.2）：
            # addon_params 是构造 InitVar（lightrag.py），entity_types_
            # guidance 传入即整体替换内置 11 类默认指导文本，填入抽取
            # prompt 唯一槽位 {entity_types_guidance}；句式与标签来源见
            # common.entity_types_guidance() docstring。
            addon_params={"entity_types_guidance":
                         common.entity_types_guidance()},
            llm_model_func=llm_func,
            # func 用解包的 openai_embed.func（❌/✅ 模式依据见 docstring 第
            # 2 点）；探测到的 dim 钉进本层 EmbeddingFunc（全程一个维度
            # 来源）；send_dimensions 由 _send_dimensions(embed) 决定——仅
            # Matryoshka 端点（如 GLM embedding-3）置 true，本机 vLLM bge-m3
            # 非 Matryoshka：传 dimensions 参数即 400（2026-11-05 实测，
            # "does not support Matryoshka embeddings; dimensions must be
            # unset"），缺省 False 恒不传。探针路径不传 embedding_dim，不受影响。
            embedding_func=EmbeddingFunc(
                embedding_dim=int(dim), max_token_size=8192,
                send_dimensions=_send_dimensions(embed),
                func=partial(openai_embed.func, model=embed["model"],
                             base_url=embed["base_url"],
                             api_key=os.environ[embed["api_key_env"]],
                             token_tracker=embed_tracker)),
            max_graph_nodes=100000)
        await rag.initialize_storages()   # 1.5.7 SDK 必需（见 docstring 第 3 点）
        try:
            await rag.ainsert(chapter_text)
            # lightrag-hku 1.5.7: ainsert 会吞掉单文档抽取失败（pipeline 只
            # 记 ERROR 日志、doc_status 标 failed，返回 track_id 不带失败
            # 信号）——空图不是如实产物，主动查 FAILED 状态如实抛错。
            from lightrag.base import DocStatus
            failed = await rag.doc_status.get_docs_by_statuses(
                [DocStatus.FAILED], strict=True)
            if failed:
                raise RuntimeError(
                    f"LightRAG 文档处理失败（doc_status=FAILED，共 {len(failed)} 篇）："
                    f"{sorted(failed)[:3]}——空产物不得写入 runs，排查 API/配额后重试")
            # 导出在 finalize 之前：读 NetworkXStorage 内存驻留图，不依赖
            # finalize 落盘时序（依据见 docstring 第 4 点）。
            kg = await rag.chunk_entity_relation_graph.get_knowledge_graph("*")
            if kg.is_truncated:
                raise RuntimeError("get_knowledge_graph 导出被截断（is_truncated）"
                                   "——提高 max_graph_nodes 后重试，勿用不完整产物")
            entities = [{"id": str(n.id), "name": str(n.id),
                         "type": str(n.properties.get("entity_type") or "")}
                        for n in kg.nodes]
            edges = []
            for e in kg.edges:
                p = e.properties or {}
                # 谓词 freeform：keywords 是 LightRAG 的谓词类似物，空则退
                # description（两条都是框架自产文本，原样透传）。
                predicate = str(p.get("keywords") or p.get("description") or "")
                edges.append({"id": str(e.id), "source": str(e.source),
                              "target": str(e.target), "predicate": predicate})
        finally:
            await rag.finalize_storages()
        # 导出为空也是如实产物（一章抽不出实体）——交上层口径处理。
        return entities, edges

    try:
        entities, edges = asyncio.run(_index())
    finally:
        # usage.json 在 finally 落盘：ainsert 中途失败/导出截断 raise 时，
        # 已产生的 API 用量照样留档供事后核对（I2：失败路径不丢成本记录）。
        (workdir / "usage.json").write_text(json.dumps(
            {"llm": llm_tracker.dump(), "embed": embed_tracker.dump()},
            ensure_ascii=False), encoding="utf-8")
        _release_lightrag_log()   # 关文件句柄，防锁住已删/将删的 workdir 日志
        # lightrag-hku 1.5.7: JsonKVStorage 的内存态挂在进程级 shared_dicts
        # （按 namespace+workspace 键，与 working_dir 无关，kg/shared_storage.py
        # 与 json_kv_impl.py）——同进程二次构建即使 workdir 已重建也会读到
        # 上一轮的 doc_status/LLM 缓存而跳过抽取。收尾调用其公开清理入口
        # finalize_share_data() 复位进程级共享态，使同进程重跑等价于新进程。
        from lightrag.kg.shared_storage import finalize_share_data
        finalize_share_data()
    return entities, edges


def _extract_cost(workdir: Path, models_cfg: dict, run_id: str,
                  seconds: float, chat_role: str = _CHAT_ROLE) -> list[dict]:
    """读框架自报用量（workdir/usage.json）聚合为 cost 行。

    usage.json 由 _build_index 从两个 _TokenTracker 落盘（数据来自 API
    响应的 usage 字段，经 lightrag openai 适配器回调，见 _TokenTracker）。
    llm → index-llm（lightrag_index 价格）、embed → index-embed（embed_unified
    价格，embed 无 completion_tokens）。拿不到 usage.json 或全零时如实记 0
    并加 note（不虚报）。seconds 为索引墙钟时间，只记在首行。
    """
    chat = models_cfg["roles"][chat_role]
    embed = models_cfg["roles"][_EMBED_ROLE]
    usage: dict = {}
    usage_file = Path(workdir) / "usage.json"
    if usage_file.is_file():
        try:
            usage = json.loads(usage_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            usage = {}                 # 不得炸掉已成功索引的产物写盘
    rows: list[dict] = []
    for stage, role in (("index-llm", chat), ("index-embed", embed)):
        u = usage.get(stage.removeprefix("index-"), {})
        tokens_in = int(u.get("prompt_tokens", 0))
        tokens_out = int(u.get("completion_tokens", 0))
        if not (tokens_in or tokens_out or u.get("calls")):
            continue                          # 该侧无调用（全缓存/未触发）
        usd = (tokens_in / 1e6 * role["prices"]["in_per_1m"]
               + tokens_out / 1e6 * role["prices"]["out_per_1m"])
        amt = round(usd, 8)
        rows.append({"system": "LightRAG", "run_id": run_id, "stage": stage,
                     "tokens_in": tokens_in, "tokens_out": tokens_out,
                     "calls": int(u.get("calls", 0)), "usd": amt, "cny": amt, "currency": "CNY",
                     "seconds": 0.0, "note": "token-tracker-usage-json"})
    if not rows:                                   # 框架未产出可用量记录——如实记 0
        return [{"system": "LightRAG", "run_id": run_id, "stage": "index",
                 "tokens_in": 0, "tokens_out": 0, "calls": 0, "usd": 0.0,
                 "cny": 0.0, "currency": "CNY",
                 "seconds": round(seconds, 3),
                 "note": "framework-reported-unavailable"}]
    rows[0]["seconds"] = round(seconds, 3)         # 墙钟时间只计首行
    return rows


def reproject_workdir(workdir: Path | str, run_dir: Path | str) -> dict:
    """零 API 成本离线补投：从已完成的 LightRAG workdir 提取 kv_store_text_chunks.json、
    kv_store_entity_chunks.json、kv_store_relation_chunks.json 与 graphml 描述，
    为既有 runs/LightRAG/<run_id> 补写旁路溯源表 entity_meta.csv / relation_meta.csv（标 undirected=true）
    / source_units.jsonl，不动既有 entities.csv / relations.csv / cost.jsonl。"""
    import csv as _csv
    import xml.etree.ElementTree as ET

    workdir = Path(workdir).resolve()
    run_dir = Path(run_dir)
    tc_path = workdir / "kv_store_text_chunks.json"
    if not tc_path.is_file() or not (run_dir / "entities.csv").is_file():
        return {"reprojected": False, "reason": "missing kv_store_text_chunks or entities.csv"}

    text_chunks = json.loads(tc_path.read_text(encoding="utf-8"))
    ent_chunks = (
        json.loads((workdir / "kv_store_entity_chunks.json").read_text(encoding="utf-8"))
        if (workdir / "kv_store_entity_chunks.json").is_file() else {}
    )
    rel_chunks = (
        json.loads((workdir / "kv_store_relation_chunks.json").read_text(encoding="utf-8"))
        if (workdir / "kv_store_relation_chunks.json").is_file() else {}
    )

    # 从 graphml 提取实体与关系的完整 description（供事实保留评分）
    ent_desc: dict[str, str] = {}
    rel_desc: dict[tuple[str, str], str] = {}
    gml_path = workdir / "graph_chunk_entity_relation.graphml"
    if gml_path.is_file():
        tree = ET.parse(gml_path)
        root = tree.getroot()
        ns = {"g": "http://graphml.graphdrawing.org/xmlns"}
        key_names = {
            k.attrib["id"]: k.attrib.get("attr.name", "")
            for k in root.findall("g:key", ns)
        }
        for node in root.findall(".//g:node", ns):
            nid = node.attrib.get("id", "")
            for d in node.findall("g:data", ns):
                if key_names.get(d.attrib.get("key", "")) == "description" and d.text:
                    ent_desc[nid] = d.text.strip()
        for edge in root.findall(".//g:edge", ns):
            s, t = edge.attrib.get("source", ""), edge.attrib.get("target", "")
            for d in edge.findall("g:data", ns):
                if key_names.get(d.attrib.get("key", "")) == "description" and d.text:
                    rel_desc[(s, t)] = d.text.strip()
                    rel_desc[(t, s)] = d.text.strip()

    with open(run_dir / "entities.csv", encoding="utf-8-sig", newline="") as fh:
        ents = list(_csv.DictReader(fh))
    with open(run_dir / "relations.csv", encoding="utf-8-sig", newline="") as fh:
        rels = list(_csv.DictReader(fh))

    entity_meta = []
    for e in ents:
        eid = e["entity_id"]
        cids = (ent_chunks.get(eid) or {}).get("chunk_ids") or []
        entity_meta.append({
            "entity_id": eid,
            "name_en": e.get("name", ""),
            "name_zh": "",
            "aliases": "",
            "source_units": ";".join(str(x) for x in cids),
            "description": ent_desc.get(eid, ""),
        })

    relation_meta = []
    for r in rels:
        rid = r["relation_id"]
        s, o = r["subject_id"], r["object_id"]
        rec = rel_chunks.get(f"{s}<SEP>{o}") or rel_chunks.get(f"{o}<SEP>{s}") or {}
        cids = rec.get("chunk_ids") or []
        relation_meta.append({
            "relation_id": rid,
            "undirected": "true",
            "source_units": ";".join(str(x) for x in cids),
            "description": rel_desc.get((s, o), r.get("predicate", "")),
        })

    source_units = [
        {
            "unit_id": cid,
            "order": info.get("chunk_order_index", 0),
            "text": str(info.get("content", "")),
        }
        for cid, info in sorted(
            text_chunks.items(), key=lambda kv: int(kv[1].get("chunk_order_index", 0))
        )
    ]

    with open(run_dir / run_bundle.ENTITY_META_FILE, "w", newline="", encoding="utf-8") as fh:
        w = _csv.DictWriter(fh, fieldnames=list(run_bundle.COLUMNS[run_bundle.ENTITY_META_FILE]))
        w.writeheader()
        w.writerows(entity_meta)
    with open(run_dir / run_bundle.RELATION_META_FILE, "w", newline="", encoding="utf-8") as fh:
        w = _csv.DictWriter(fh, fieldnames=list(run_bundle.COLUMNS[run_bundle.RELATION_META_FILE]))
        w.writeheader()
        w.writerows(relation_meta)
    with open(run_dir / run_bundle.SOURCE_UNITS_FILE, "w", encoding="utf-8") as fh:
        for u in source_units:
            fh.write(json.dumps(u, ensure_ascii=False) + "\n")
    return {
        "reprojected": True,
        "entities": len(entity_meta),
        "relations": len(relation_meta),
        "source_units": len(source_units),
    }


def run(chapter_text: str, out_root: Path, run_id: str,
        workdir: Path | str | None = None, models_cfg: dict | None = None,
        *, role: str = _CHAT_ROLE, require_pinned_snapshot: bool = False) -> Path:
    """框架索引 → adapt → 写 experiments/data/runs/LightRAG/<run_id>；返回 run 目录。"""
    if models_cfg is None:
        models_cfg = llm.load_models(_MODELS_CFG)
    if require_pinned_snapshot:
        common.check_models(models_cfg, (role,), "LightRAG", require_pinned_snapshot=True)
    if workdir is None:
        workdir = _DEFAULT_WORK_ROOT / run_id
    workdir = Path(workdir).resolve()
    with jsonio.Timer() as t:
        try:
            entities, edges = _build_index(chapter_text, workdir, models_cfg, chat_role=role)
        except TypeError:
            entities, edges = _build_index(chapter_text, workdir, models_cfg)
    ents, rels = adapt(entities, edges)
    cost_rows = _extract_cost(workdir, models_cfg, run_id=run_id,
                              seconds=t.seconds, chat_role=role)
    out_run_dir = common.write_run_dir(Path(out_root) / "LightRAG" / run_id, ents, rels,
                                       [], [], cost_rows)
    reproject_workdir(workdir, out_run_dir)
    fw_cfg = (
        json.loads((_CONFIGS / "frameworks.json").read_text(encoding="utf-8"))
        if (_CONFIGS / "frameworks.json").is_file() else {}
    )
    common.write_run_meta(
        out_run_dir, system="LightRAG", run_id=run_id,
        role=role, role_cfg=models_cfg.get("roles", {}).get(role),
        extra={"framework": "lightrag-hku", "framework_version": fw_cfg.get("lightrag_hku", "")},
    )
    return out_run_dir


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="LightRAG 框架基线：库调用索引+适配")
    ap.add_argument("--chapter", type=int, help="章号（如 7；正式两章合一请用 --chapters 7,15）")
    ap.add_argument("--chapters", default=None, help="逗号分隔多章合一运行（如 7,15）")
    ap.add_argument("--run-id", default="r1")
    ap.add_argument("--role", default=_CHAT_ROLE,
                    help=f"models.json 角色名（默认 {_CHAT_ROLE}；GLM 轨传 lightrag_glm）")
    ap.add_argument("--require-pinned-snapshot", action="store_true",
                    help="Stage2 正式双模型跑批门禁：要求角色 snapshot_id 已钉死具体版本")
    ap.add_argument("--out-root", default="experiments/data/runs",
                    help="runs 根目录（双模型分层时传 experiments/data/runs/<deepseek|glm>）")
    ap.add_argument("--workdir", default=None,
                    help="索引工作目录（默认 experiments/.work/lightrag/<run_id>，"
                         "gitignored：框架产物大，不入库）")
    args = ap.parse_args(argv)
    if args.chapter is None and not args.chapters:
        ap.error("须指定 --chapter 或 --chapters（如 --chapters 7,15）")
    common.verify_inputs_manifest()
    models = llm.load_models(_MODELS_CFG)
    if args.chapters:
        ch_nums = [int(x.strip()) for x in args.chapters.split(",") if x.strip()]
        chapter_text = "\n\n".join(common.load_chapter_text(c) for c in ch_nums)
    else:
        chapter_text = common.load_chapter_text(args.chapter)
    run_dir = run(chapter_text=chapter_text, out_root=Path(args.out_root),
                  run_id=args.run_id, workdir=args.workdir, models_cfg=models,
                  role=args.role, require_pinned_snapshot=args.require_pinned_snapshot)
    print(f"LightRAG done: role={args.role} run={args.run_id} -> {run_dir}")


if __name__ == "__main__":
    main()
