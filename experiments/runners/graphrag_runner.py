"""GraphRAG 框架基线：官方 CLI 索引 → 产物适配为 runs 布局（spec §5.1）。

两层结构：
- adapt()：框架产物行 → runs 布局行的纯适配，无框架依赖，离线可测
  （tests/test_exp_graphrag.py 只测这层与 run 编排；框架层真实调用冒烟见 runners/smoke.md）。
- _build_index()：对照已安装 graphrag 3.3.0 实装（本机 site-packages 源码逐一
  核实，见各处"graphrag 3.3.0:"注释），官方 CLI 路线：代码生成 settings.yaml
  → subprocess 调 `python -m graphrag index --root <workdir>` → 读
  output/entities.parquet / relationships.parquet。

GraphRAG 指标适配口径（spec §5.1 与 Schema v3 双轨评测）：
- 实体透传九类标签：索引经 _write_settings 注入九类纯标签对齐目标
  词表（GraphRAG 3.3.0 在 entities.parquet 中大写落盘，如 PERSON/WORK）；导出时
  strip().lower() 归一透传至 entities.csv 的 type 列（与 LightRAG 透传一致），同时参与
  严格（类型一致）与宽松（免类型）实体 F1 双口径评测；
- 关系仅宽松 F1：谓词 freeform（取框架关系行的 description 字段原样，
  由裁判层映射），不做受控谓词表过滤；
- 证据指标 N/A：框架索引不产出章节行级证据绑定，evidence 恒空。

社区报告链失败的受控容忍（产物边界=finalize_graph）：社区报告不在 GraphRAG 计分口径内（只消费
entities/relationships parquet），而 graphrag 3.3.0 的 create_community_reports
在 DeepSeek 上确定性失败（community_reports_extractor.py:84 硬编码
response_format=<pydantic>，litellm 无条件转 json_schema(strict) 型，不受
enable_json_schema_validation 控制；json_object 型可用但配置层无切换开关），
失败后下游 KeyError('community')、CLI exit=1，此时 finalize_graph 产物已完整
落盘。_build_index 对"全部 ERROR 条目可归因社区报告链 + 两张 parquet 在"的
exit≠0 受控容忍并全程披露（index.log 标记行 + cost 行 note），其余失败照旧
抛错。

索引工作目录默认 experiments/.work/graphrag/<run_id>（.gitignore 忽略，产物大：
LLM 缓存、lancedb 向量库、parquet 等），runs 布局产物照常写 experiments/data/runs。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

from experiments.expkit import run_bundle
from experiments.expkit.runtime import jsonio, llm
from experiments.runners import common

_CONFIGS = Path(__file__).resolve().parents[1] / "configs"
_MODELS_CFG = _CONFIGS / "models.json"
_DEFAULT_WORK_ROOT = Path("experiments/.work/graphrag")   # cwd 相对，gitignored

_CHAT_ROLE = "graphrag_index"     # 框架索引的 chat 模型（图抽取/描述摘要/社区报告）
_EMBED_ROLE = "embed_unified"     # 框架索引的 embedding 模型（统一 embedder）


def _norm_type(val) -> str:
    """框架 entity_type 归一：GraphRAG 3.3.0 内部将类型转大写（如 PERSON/WORK），
    导出时 strip + lower 对齐项目九类小写标签；None/NaN 归一为空串。"""
    if val is None or val != val:
        return ""
    return str(val).strip().lower()


def adapt(entities: list[dict], edges: list[dict]) -> tuple[list[dict], list[dict]]:
    """框架产物行 → runs 布局行：(entities_rows, relations_rows)。

    - entity_id：框架 id 透传（str() 归一，防 numpy/pyarrow 标量类型）；
    - name：框架原名原样；type：框架 entity_type 经小写去空白归一后透传；
    - relation_id/端点 id：同上透传；谓词取框架描述字段原样（freeform）；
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
                         "type": _norm_type(e.get("type"))})
    rel_rows: list[dict] = []
    for r in edges:
        rel_rows.append({"relation_id": str(r.get("id", "")),
                         "subject_id": str(r.get("source", "")),
                         "object_id": str(r.get("target", "")),
                         "predicate": str(r.get("predicate", "")),
                         "direction": "->", "origin": "framework"})
    return ent_rows, rel_rows


def _write_settings(workdir: Path, models_cfg: dict,
                    chat_role: str = _CHAT_ROLE) -> None:
    """从 models_cfg 生成 workdir/settings.yaml（chat=graphrag_index、embed=embed_unified）。

    graphrag 3.3.0 依据：
    - 字段结构照官方 init 模板 graphrag/config/init_content.py（INIT_YAML）：
      completion_models/embedding_models 两节，条目键恰好用默认 id
      default_completion_model/default_embedding_model（config/defaults.py，
      DEFAULT_*_MODEL_ID）——extract_graph/embed_text 等工作流按
      completion_model_id/embedding_model_id 引用这两个默认 id，无需逐工作流点名。
    - 条目字段为 graphrag_llm/config/model_config.py 的 ModelConfig：
      model_provider/model/auth_method/api_key/api_base/metrics；调用时拼成
      litellm 的 model=f"{provider}/{model}" 并透传 api_base/api_key
      （graphrag_llm/completion/lite_llm_completion.py），OpenAI 兼容端点
      （DeepSeek/GLM 的 /v1）走 model_provider: openai + api_base 路线。
    - api_key 用 ${ENV} 占位：加载时 Template.substitute(os.environ)
      （graphrag_common/config/load_config.py），密钥只留在环境变量、不落盘。
    - metrics.writer=file 让每个模型实例把用量汇总 jsonl 写到 workdir/metrics/
      （graphrag_llm/metrics/file_metrics_writer.py；进程退出时经 atexit 落盘，
      记录 id="provider/model" 与 prompt_tokens/completion_tokens/…），
      供 _extract_cost 读取——框架自报用量的机器可读来源。
    - extract_graph.entity_types 显式写出九类纯标签（common.ENTITY_TYPE_LABELS，
      2026-11-20 对齐）：graphrag 3.3.0 该字段默认
      ["organization","person","geo","event"]（config/defaults.py
      ExtractGraphDefaults），注入抽取 prompt 槽位 "- entity_type: One of
      the following types: [{entity_types}]"（prompts/index/extract_graph.py
      GRAPH_EXTRACTION_PROMPT）。显式写出即整体替换默认词表（与 Twostage 同目标
      词表，排除词汇 handicap，spec §5.2）；prompt 其余部分（含 few-shot）
      保持框架原生。
    """
    chat = models_cfg["roles"][chat_role]
    embed = models_cfg["roles"][_EMBED_ROLE]
    # FILL_FREEZE/密钥环境变量守卫（GraphRAG/LightRAG 共用实现，见 common.check_models）
    common.check_models(models_cfg, (chat_role, _EMBED_ROLE), "GraphRAG")

    def _model_block(cfg: dict) -> str:
        return (
            "    model_provider: openai\n"
            f"    model: {cfg['model']}\n"
            "    auth_method: api_key\n"
            f"    api_key: ${{{cfg['api_key_env']}}}\n"
            f"    api_base: {cfg['base_url']}\n"
            "    retry:\n"
            "      type: exponential_backoff\n"
            "    metrics:\n"
            "      writer: file\n"
            '      base_dir: "metrics"\n'
        )

    settings = (
        f"completion_models:\n  default_completion_model:\n{_model_block(chat)}"
        f"embedding_models:\n  default_embedding_model:\n{_model_block(embed)}"
        # input.type 默认即 text（graphrag/config/defaults.py InputDefaults）；
        # 存储默认 file + input/output/logs/cache 相对根目录（load_config 时
        # os.chdir 到 root，相对路径即落 workdir 内）。显式写出 input.type
        # 与 metrics 目录是自文档化，其余走默认。
        "input:\n  type: text\n"
        # 九类标签词表（2026-11-20，理由见 docstring）——逐条列表项写出。
        "extract_graph:\n  entity_types:\n"
        + "".join(f"    - {t}\n" for t in common.ENTITY_TYPE_LABELS)
    )
    (workdir / "settings.yaml").write_text(settings, encoding="utf-8")


# —— 社区报告链失败的 ERROR 归因（受控容忍的判定核心）——
#
# 归因按工作流归属，不按错误消息文本匹配（容忍原因不限 response_format，
# 限流耗尽等同样容忍；匹配键是模块/工作流标识，不是错误内容）：
# - 直接归因：ERROR 条目（ERROR 行 + 到下一 ERROR 行为止的 traceback 上下文，
#   异步任务的 WARNING 行可能交错其中）含社区报告链标识——模块/工作流名
#   （community_reports_extractor / summarize_communities /
#   create_community_reports）或下游连带的 KeyError('community')。
# - 传播归因：请求中间件层（graphrag_llm.middleware.with_logging）先于调用方
#   记录同一异常，其 traceback 只含请求栈帧（litellm/openai/graphrag_llm
#   middleware），不含任何 graphrag\index\ 帧——工作流归属由紧随其后的调用方
#   ERROR 条目给出，且须两条目末尾异常行逐字相同（同一异常实例向上传播的
#   因果绑定，非消息内容分类）。真实失败日志（smoke-b2-3000）即此形态：
#   with_logging → community_reports_extractor → summarize_communities 三连。
# - 含 graphrag\index\ 帧但非社区报告链（如 extract_graph）的条目、绑不上
#   调用方的请求级条目、无 traceback 佐证的条目，一律归因失败 → 不得容忍。
_COMMUNITY_MARKERS = ("community_reports_extractor", "summarize_communities",
                      "create_community_reports", "KeyError: 'community'")
_INDEX_FRAME_RE = re.compile(r"graphrag[\\/]index[\\/]")
# traceback 末尾异常行形如 "litellm.exceptions.BadRequestError: …" / "KeyError: '…'"
# （列首、无缩进、标识符后跟冒号；时间戳行以数字开头、File/代码行有缩进，均不匹配）
_EXC_LINE_RE = re.compile(r"^[A-Za-z_][\w.]*:\s")


def _error_entries(log_text: str) -> list[str]:
    """引擎日志切分为 ERROR 条目：每条 = ERROR 行 + 到下一 ERROR 行为止的
    全部 traceback 上下文（条目边界只认 " - ERROR - " 行）。"""
    lines = log_text.splitlines()
    starts = [i for i, ln in enumerate(lines) if " - ERROR - " in ln]
    return ["\n".join(lines[a: starts[k + 1] if k + 1 < len(starts) else len(lines)])
            for k, a in enumerate(starts)]


def _last_exc_line(entry: str) -> str | None:
    """条目 traceback 的末尾异常行（异常链最外层）；无则 None。"""
    for ln in reversed(entry.splitlines()):
        if _EXC_LINE_RE.match(ln):
            return ln
    return None


def _tolerable_community_failure(log_text: str) -> int | None:
    """全部 ERROR 条目均可归因社区报告链 → 返回归因条数；否则 None。

    无任何 ERROR 条目时返回 None（exit≠0 但无日志可归因，不属可容忍形态，
    保守失败）。返回条数用于 index.log 标记行与 cost note 的披露。"""
    entries = _error_entries(log_text)
    if not entries:
        return None
    attributed = [any(m in e for m in _COMMUNITY_MARKERS) for e in entries]
    for i, entry in enumerate(entries):
        if attributed[i] or _INDEX_FRAME_RE.search(entry):
            continue        # 已直接归因，或含其他索引工作流帧（不可容忍信号）
        # 请求级条目：紧随其后的调用方条目直接归因社区链 + 末尾异常行逐字
        # 相同（同一异常的传播绑定）才随之归因。
        if (i + 1 < len(entries) and attributed[i + 1]
                and (exc := _last_exc_line(entry)) is not None
                and exc in entries[i + 1]):
            attributed[i] = True
    return len(entries) if all(attributed) else None


def _build_index(chapter_text: str, workdir: Path,
                 models_cfg: dict, chat_role: str = _CHAT_ROLE) -> tuple[list[dict], list[dict], str | None]:
    """官方 CLI 索引一章文本，返回 (entities, edges, notes)。

    notes 为 None（正常）或受控容忍披露文本（社区报告链失败但产物边界
    finalize_graph 已达成，见模块 docstring 与 _tolerable_community_failure）。

    graphrag 3.3.0 路线（本函数不在装置测试中真实调用，冒烟记录见 runners/smoke.md）：
    1. workdir/input/chapter.txt 放全章文本（input.type=text 时框架默认
       扫描 input/ 下 *.txt，file_pattern 默认见 graphrag_input）。
    2. settings.yaml 由 _write_settings 从 models_cfg 生成；不跑 `graphrag
       init`：init 只是写同一份模板 settings + 提示词文件，而 prompt 配置为
       None 时各工作流用内置提示词常量（extract_graph_config.py
       resolved_prompts → GRAPH_EXTRACTION_PROMPT），无脚手架依赖。
    3. subprocess 调 `python -m graphrag index --root <workdir>`
       （CLI 子命令见 graphrag/cli/main.py；标准法全 LLM 索引为默认 method）。
    4. 读 workdir/output/entities.parquet 与 relationships.parquet
       （finalize_graph 工作流经 parquet 表提供者写这两张表，文件名
       {table}.parquet 见 graphrag_storage/tables/parquet_table_provider.py；
       列名见 graphrag/data_model/schemas.py ENTITIES_FINAL_COLUMNS
       [id,title,type,description,…] 与 RELATIONSHIPS_FINAL_COLUMNS
       [id,source,target,description,weight,…]）。
    pandas/pyarrow 为 graphrag 自带依赖链，import 放函数内并就近注明。
    """
    workdir = Path(workdir).resolve()      # --root 与 cwd 都用绝对路径（相对
    # 路径在 cwd=workdir 下会自我失效，CLI 会报 root 不存在）
    input_dir = workdir / "input"          # graphrag 3.3.0: input_storage 默认 file+input/
    input_dir.mkdir(parents=True, exist_ok=True)
    (input_dir / "chapter.txt").write_text(chapter_text, encoding="utf-8")
    _write_settings(workdir, models_cfg, chat_role=chat_role)
    # workdir 复用防陈旧污染：清掉上一轮的用量记录、索引产物与引擎日志
    # （否则旧 metrics 会被 _extract_cost 计入本次、旧 parquet 会在失败路径
    # 被误读、旧 logs 的 ERROR 会污染失败归因）；保留 cache/——LLM 缓存复用
    # 正是索引工作目录常驻的经济学理由。
    shutil.rmtree(workdir / "metrics", ignore_errors=True)
    shutil.rmtree(workdir / "output", ignore_errors=True)
    shutil.rmtree(workdir / "logs", ignore_errors=True)

    # graphrag 3.3.0 CLI: `graphrag index --root <dir>`（此处用 sys.executable -m
    # 保证与当前解释器同环境；控制台脚本 graphrag.exe 不一定在 PATH）。
    # 2 小时上限防挂死（全 LLM 标准法单章量级远低于此）；stdout/stderr 追加
    # 落 workdir/index.log（冒烟时可 tail 观察进度；本进程侧仍整体捕获）。
    cmd = [sys.executable, "-m", "graphrag", "index", "--root", str(workdir)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace",
                              cwd=str(workdir), timeout=7200)
    except subprocess.TimeoutExpired as exc:
        def _s(x):                                         # text=True 下此异常的
            return x.decode("utf-8", "replace") if isinstance(x, bytes) else (x or "")
        partial = _s(exc.stdout) + _s(exc.stderr)
        with open(workdir / "index.log", "a", encoding="utf-8") as fh:
            fh.write(partial)
        raise RuntimeError(
            f"graphrag index 超时（>7200s）已中断。部分输出（尾部）：\n"
            f"{partial[-2000:]}") from exc
    with open(workdir / "index.log", "a", encoding="utf-8") as fh:
        fh.write(proc.stdout or "")
        fh.write(proc.stderr or "")
    out = workdir / "output"               # graphrag 3.3.0: 标准索引直接写 output/
                                            # （无时间戳子目录，仅 update 索引带时间戳）
    notes: str | None = None
    if proc.returncode != 0:
        # 受控容忍判定（模块 docstring）：先扫框架引擎日志（结构化 ERROR +
        # traceback，归因依据），不存在再退回我们落盘的 index.log。
        log_text = ""
        for log_path in (workdir / "logs" / "indexing-engine.log",
                         workdir / "index.log"):
            if log_path.is_file():
                log_text = log_path.read_text(encoding="utf-8", errors="replace")
                break
        attributed = _tolerable_community_failure(log_text) if log_text else None
        parquets_ready = ((out / "entities.parquet").is_file()
                          and (out / "relationships.parquet").is_file())
        if attributed is not None and parquets_ready:
            # 容忍但禁止静默：workdir/index.log 显式标记行 + notes 通道（经
            # run() 并入首条 cost 行）双披露；产物边界理由与失败原因无关。
            marker = ("TOLERATED: community-reports failure, "
                      "artifact boundary=finalize_graph "
                      f"({attributed} errors attributed to community-reports "
                      f"chain, exit={proc.returncode})")
            log_file = workdir / "index.log"
            stale = log_file.read_bytes().endswith(b"\n") if log_file.is_file() else True
            with open(log_file, "a", encoding="utf-8") as fh:
                fh.write(("" if stale else "\n") + marker + "\n")
            notes = f"community-reports failure ({attributed} errors attributed)"
        else:
            raise RuntimeError(
                f"graphrag index 失败（exit={proc.returncode}）：\n"
                f"{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}")

    # pandas 来自 graphrag 依赖链（graphrag/api/index.py 自身 import pandas）
    import pandas as pd  # noqa: PIC001 框架依赖链，见 docstring

    ent_df = pd.read_parquet(out / "entities.parquet")
    rel_df = pd.read_parquet(out / "relationships.parquet")

    # 实体：finalize_entities 按 title 去重后分配 uuid id（operations/
    # finalize_entities.py）——id 透传、title 即框架原名、type 归一小写透传。
    entities = [{"id": str(row["id"]), "name": str(row["title"]),
                 "type": _norm_type(row.get("type"))}
                for _, row in ent_df.iterrows()]
    # 关系端点是实体 title 而非 id（finalize_graph._build_degree_map 以
    # title 对齐 source/target），这里经 title→id 表解析成实体 id 后交 adapt。
    title_to_id = {e["name"]: e["id"] for e in entities}
    edges = []
    for _, row in rel_df.iterrows():
        src, tgt = str(row["source"]), str(row["target"])
        for endpoint in (src, tgt):
            if endpoint not in title_to_id:
                raise ValueError(f"框架关系端点 {endpoint!r} 无对应实体"
                                 "（title→id 解析失败，产物不一致）")
        # 谓词 freeform：取框架 summarize_descriptions 产物 description 原样
        # （parquet 可空列可能给出 None/NaN——NaN 为真值，须显式判 d != d）。
        desc = row["description"]
        predicate = "" if desc is None or desc != desc else str(desc)
        edges.append({"id": str(row["id"]), "source": title_to_id[src],
                      "target": title_to_id[tgt], "predicate": predicate})
    return entities, edges, notes


def _extract_cost(workdir: Path, models_cfg: dict, run_id: str,
                  seconds: float, chat_role: str = _CHAT_ROLE) -> list[dict]:
    """读框架自报用量（workdir/metrics/*.jsonl）聚合为 cost 行。

    graphrag 3.3.0：metrics.writer=file 时每模型实例在进程退出时写一条汇总
    记录 {"id": "provider/model", "metrics": {prompt_tokens, completion_tokens,
    total_tokens, successful_response_count, …}}（memory_metrics_store.py 的
    atexit → file_metrics_writer.py）。usd 按 models.json 角色价格换算
    （项目口径；litellm 成本注册表不含 GLM 占位模型，不作依据）。
    记录 id 的模型名匹配 graphrag_index → 记为 index-llm，匹配 embed_unified →
    index-embed。拿不到任何用量记录时如实记 0 并加 note（不虚报）。
    seconds 为框架索引墙钟时间，只记在首行（避免按行求和时重复计）。
    """
    chat = models_cfg["roles"][chat_role]
    embed = models_cfg["roles"][_EMBED_ROLE]
    rows: list[dict] = []
    metrics_dir = Path(workdir) / "metrics"
    if metrics_dir.is_dir():
        for f in sorted(metrics_dir.glob("*.jsonl")):
            for line in f.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue          # atexit 截断行等：不得炸掉已成功索引的产物写盘
                m = rec.get("metrics") or {}
                if not any(m.get(k) for k in ("prompt_tokens", "completion_tokens",
                                              "attempted_request_count",
                                              "successful_response_count")):
                    continue                       # 空汇总（该实例未发请求），无信息量
                model_name = str(rec.get("id", "")).split("/", 1)[-1]
                if model_name == str(chat["model"]):
                    role, stage = chat, "index-llm"
                elif model_name == str(embed["model"]):
                    role, stage = embed, "index-embed"
                else:
                    role, stage = None, "index-unknown"
                prices = role["prices"] if role else {"in_per_1m": 0.0,
                                                      "out_per_1m": 0.0}
                tokens_in = int(m.get("prompt_tokens", 0))
                tokens_out = int(m.get("completion_tokens", 0))
                usd = (tokens_in / 1e6 * prices["in_per_1m"]
                       + tokens_out / 1e6 * prices["out_per_1m"])
                calls = int(m.get("successful_response_count",
                                  m.get("attempted_request_count", 0)))
                amt = round(usd, 8)
                rows.append({"system": "GraphRAG", "run_id": run_id, "stage": stage,
                             "tokens_in": tokens_in, "tokens_out": tokens_out,
                             "calls": calls, "usd": amt, "cny": amt, "currency": "CNY",
                             "seconds": 0.0, "note": "framework-metrics-jsonl"})
    if not rows:                                   # 框架未产出可用量记录——如实记 0
        return [{"system": "GraphRAG", "run_id": run_id, "stage": "index",
                 "tokens_in": 0, "tokens_out": 0, "calls": 0, "usd": 0.0,
                 "cny": 0.0, "currency": "CNY",
                 "seconds": round(seconds, 3),
                 "note": "framework-reported-unavailable"}]
    rows[0]["seconds"] = round(seconds, 3)         # 墙钟时间只计首行
    return rows


def reproject_workdir(workdir: Path | str, run_dir: Path | str) -> dict:
    """零 API 成本离线补投：从已完成的 graphrag workdir/output/*.parquet 提取
    entity_type、text_unit_ids 与描述信息，为既有 runs/GraphRAG/<run_id> 回填
    entities.csv 的小写 type 列并写入旁路溯源表 entity_meta.csv /
    relation_meta.csv（标 undirected=true）/ source_units.jsonl，
    不动既有 entities.csv 的 id/name 与行序、relations.csv 及 cost.jsonl。"""
    import csv as _csv
    import pandas as pd

    workdir = Path(workdir).resolve()
    run_dir = Path(run_dir)
    out = workdir / "output"
    if not ((out / "entities.parquet").is_file() and (out / "relationships.parquet").is_file()):
        return {"reprojected": False, "reason": "missing parquet"}

    ent_df = pd.read_parquet(out / "entities.parquet")
    rel_df = pd.read_parquet(out / "relationships.parquet")

    def _to_id_list(val) -> list[str]:
        if val is None:
            return []
        if hasattr(val, "tolist"):
            val = val.tolist()
        if isinstance(val, (list, tuple)):
            return [str(x) for x in val if str(x).strip()]
        return [str(val)] if str(val).strip() else []

    def _clean_str(val) -> str:
        if val is None or val != val:
            return ""
        return str(val).strip()

    id_to_type: dict[str, str] = {}
    entity_meta = []
    for _, row in ent_df.iterrows():
        eid = str(row["id"])
        id_to_type[eid] = _norm_type(row.get("type"))
        t_units = _to_id_list(row.get("text_unit_ids"))
        entity_meta.append({
            "entity_id": eid,
            "name_en": _clean_str(row.get("title")),
            "name_zh": "",
            "aliases": "",
            "source_units": ";".join(t_units),
            "description": _clean_str(row.get("description")),
        })

    relation_meta = []
    for _, row in rel_df.iterrows():
        t_units = _to_id_list(row.get("text_unit_ids"))
        relation_meta.append({
            "relation_id": str(row["id"]),
            "undirected": "true",
            "source_units": ";".join(t_units),
            "description": _clean_str(row.get("description")),
        })

    source_units = []
    if (out / "text_units.parquet").is_file():
        tu_df = pd.read_parquet(out / "text_units.parquet")
        for _, row in tu_df.iterrows():
            source_units.append({
                "unit_id": str(row["id"]),
                "text": _clean_str(row.get("text")),
            })

    run_dir.mkdir(parents=True, exist_ok=True)
    types_backfilled = 0
    ent_csv = run_dir / "entities.csv"
    if ent_csv.is_file():
        with open(ent_csv, encoding="utf-8-sig", newline="") as fh:
            existing_ents = list(_csv.DictReader(fh))
        updated_ents = []
        for row in existing_ents:
            eid = str(row.get("entity_id", ""))
            new_type = id_to_type.get(eid, _norm_type(row.get("type")))
            if row.get("type", "") != new_type:
                types_backfilled += 1
            updated_ents.append({
                "entity_id": eid,
                "name": row.get("name", ""),
                "type": new_type,
            })
        with open(ent_csv, "w", newline="", encoding="utf-8") as fh:
            w = _csv.DictWriter(fh, fieldnames=["entity_id", "name", "type"])
            w.writeheader()
            w.writerows(updated_ents)

    with open(run_dir / run_bundle.ENTITY_META_FILE, "w", newline="", encoding="utf-8") as fh:
        w = _csv.DictWriter(fh, fieldnames=list(run_bundle.COLUMNS[run_bundle.ENTITY_META_FILE]))
        w.writeheader()
        w.writerows(entity_meta)
    with open(run_dir / run_bundle.RELATION_META_FILE, "w", newline="", encoding="utf-8") as fh:
        w = _csv.DictWriter(fh, fieldnames=list(run_bundle.COLUMNS[run_bundle.RELATION_META_FILE]))
        w.writeheader()
        w.writerows(relation_meta)
    if source_units:
        with open(run_dir / run_bundle.SOURCE_UNITS_FILE, "w", encoding="utf-8") as fh:
            for u in source_units:
                fh.write(json.dumps(u, ensure_ascii=False) + "\n")
    return {
        "reprojected": True,
        "entities": len(entity_meta),
        "types_backfilled": types_backfilled,
        "relations": len(relation_meta),
        "source_units": len(source_units),
    }


def run(chapter_text: str, out_root: Path, run_id: str,
        workdir: Path | str | None = None, models_cfg: dict | None = None,
        *, role: str = _CHAT_ROLE, require_pinned_snapshot: bool = False) -> Path:
    """框架索引 → adapt → 写 experiments/data/runs/GraphRAG/<run_id>；返回 run 目录。"""
    if models_cfg is None:
        models_cfg = llm.load_models(_MODELS_CFG)
    if require_pinned_snapshot:
        common.check_models(models_cfg, (role,), "GraphRAG", require_pinned_snapshot=True)
    if workdir is None:
        workdir = _DEFAULT_WORK_ROOT / run_id
    workdir = Path(workdir).resolve()
    with jsonio.Timer() as t:
        try:
            entities, edges, notes = _build_index(chapter_text, workdir, models_cfg, chat_role=role)
        except TypeError:
            entities, edges, notes = _build_index(chapter_text, workdir, models_cfg)
    ents, rels = adapt(entities, edges)
    cost_rows = _extract_cost(workdir, models_cfg, run_id=run_id,
                              seconds=t.seconds, chat_role=role)
    if notes:
        cost_rows[0]["note"] += f"; tolerated: {notes}"
    out_run_dir = common.write_run_dir(Path(out_root) / "GraphRAG" / run_id, ents, rels,
                                       [], [], cost_rows)
    reproject_workdir(workdir, out_run_dir)
    fw_cfg = (
        json.loads((_CONFIGS / "frameworks.json").read_text(encoding="utf-8"))
        if (_CONFIGS / "frameworks.json").is_file() else {}
    )
    common.write_run_meta(
        out_run_dir, system="GraphRAG", run_id=run_id,
        role=role, role_cfg=models_cfg.get("roles", {}).get(role),
        extra={"framework": "graphrag", "framework_version": fw_cfg.get("graphrag", "")},
    )
    return out_run_dir


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="GraphRAG 框架基线：官方 CLI 索引+适配")
    ap.add_argument("--chapter", type=int, help="章号（如 7；正式两章合一请用 --chapters 7,15）")
    ap.add_argument("--chapters", default=None, help="逗号分隔多章合一运行（如 7,15）")
    ap.add_argument("--run-id", default="r1")
    ap.add_argument("--role", default=_CHAT_ROLE,
                    help=f"models.json 角色名（默认 {_CHAT_ROLE}；GLM 轨传 graphrag_glm）")
    ap.add_argument("--require-pinned-snapshot", action="store_true",
                    help="Stage2 正式双模型跑批门禁：要求角色 snapshot_id 已钉死具体版本")
    ap.add_argument("--out-root", default="experiments/data/runs",
                    help="runs 根目录（双模型分层时传 experiments/data/runs/<deepseek|glm>）")
    ap.add_argument("--workdir", default=None,
                    help="索引工作目录（默认 experiments/.work/graphrag/<run_id>，"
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
    print(f"GraphRAG done: role={args.role} run={args.run_id} -> {run_dir}")


if __name__ == "__main__":
    main()
