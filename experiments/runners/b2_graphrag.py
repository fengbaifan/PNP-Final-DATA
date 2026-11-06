"""B2 GraphRAG 框架基线：官方 CLI 索引 → 产物适配为 runs 布局（spec §5.1）。

两层结构：
- adapt()：框架产物行 → runs 布局行的纯适配，无框架依赖，离线可测
  （tests/test_exp_b2.py 只测这层与 run 编排；框架层真实调用在 Task 14 冒烟，
  届时 models.json 的 embed_unified 占位值已冻结）。
- _build_index()：对照已安装 graphrag 3.3.0 实装（本机 site-packages 源码逐一
  核实，见各处"graphrag 3.3.0:"注释），官方 CLI 路线：代码生成 settings.yaml
  → subprocess 调 `python -m graphrag index --root <workdir>` → 读
  output/entities.parquet / relationships.parquet。

B2 指标适配口径（spec §5.1 已声明的预期，勿在评分侧补挂）：
- 实体免类型：type 恒空串（框架的 entity_types 体系与九类词表不可比）；
- 关系仅宽松 F1：谓词 freeform（取框架关系行的 description 字段原样，
  由裁判层映射），不做受控谓词表过滤；
- 证据指标 N/A：框架索引不产出章节行级证据绑定，evidence 恒空。

索引工作目录默认 experiments/.work/b2/<run_id>（.gitignore 忽略，产物大：
LLM 缓存、lancedb 向量库、parquet 等），runs 布局产物照常写 experiments/runs。
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

from experiments.expkit import jsonio, llm
from experiments.runners import common

_CONFIGS = Path(__file__).resolve().parents[1] / "configs"
_MODELS_CFG = _CONFIGS / "models.json"
_DEFAULT_WORK_ROOT = Path("experiments/.work/b2")   # cwd 相对，gitignored

_CHAT_ROLE = "index_cheap"        # 框架索引的 chat 模型（图抽取/描述摘要/社区报告）
_EMBED_ROLE = "embed_unified"     # 框架索引的 embedding 模型（spec C2 统一 embedder）


def adapt(entities: list[dict], edges: list[dict]) -> tuple[list[dict], list[dict]]:
    """框架产物行 → runs 布局行：(entities_rows, relations_rows)。

    - entity_id：框架 id 透传（str() 归一，防 numpy/pyarrow 标量类型）；
    - name：框架原名原样；type 恒 ""（B2 免类型口径，spec §5.1）；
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
                         "type": ""})
    rel_rows: list[dict] = []
    for r in edges:
        rel_rows.append({"relation_id": str(r.get("id", "")),
                         "subject_id": str(r.get("source", "")),
                         "object_id": str(r.get("target", "")),
                         "predicate": str(r.get("predicate", "")),
                         "direction": "->", "origin": "framework"})
    return ent_rows, rel_rows


def _write_settings(workdir: Path, models_cfg: dict) -> None:
    """从 models_cfg 生成 workdir/settings.yaml（chat=index_cheap、embed=embed_unified）。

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
    """
    chat = models_cfg["roles"][_CHAT_ROLE]
    embed = models_cfg["roles"][_EMBED_ROLE]
    # FILL_FREEZE/密钥环境变量守卫（B2/B3 共用实现，见 common.check_models）
    common.check_models(models_cfg, (_CHAT_ROLE, _EMBED_ROLE), "B2")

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
    )
    (workdir / "settings.yaml").write_text(settings, encoding="utf-8")


def _build_index(chapter_text: str, workdir: Path,
                 models_cfg: dict) -> tuple[list[dict], list[dict]]:
    """官方 CLI 索引一章文本，返回框架形产物 (entities, edges)。

    graphrag 3.3.0 路线（本函数不在本任务测试中真实调用，Task 14 冒烟）：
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
    _write_settings(workdir, models_cfg)
    # workdir 复用防陈旧污染：清掉上一轮的用量记录与索引产物（否则旧 metrics
    # 会被 _extract_cost 计入本次、旧 parquet 会在失败路径被误读）；保留
    # cache/——LLM 缓存复用正是索引工作目录常驻的经济学理由。
    shutil.rmtree(workdir / "metrics", ignore_errors=True)
    shutil.rmtree(workdir / "output", ignore_errors=True)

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
    if proc.returncode != 0:
        raise RuntimeError(
            f"graphrag index 失败（exit={proc.returncode}）：\n"
            f"{proc.stdout[-2000:]}\n{proc.stderr[-2000:]}")

    # pandas 来自 graphrag 依赖链（graphrag/api/index.py 自身 import pandas）
    import pandas as pd  # noqa: PIC001 框架依赖链，见 docstring

    out = workdir / "output"               # graphrag 3.3.0: 标准索引直接写 output/
                                            # （无时间戳子目录，仅 update 索引带时间戳）
    ent_df = pd.read_parquet(out / "entities.parquet")
    rel_df = pd.read_parquet(out / "relationships.parquet")

    # 实体：finalize_entities 按 title 去重后分配 uuid id（operations/
    # finalize_entities.py）——id 透传、title 即框架原名。
    entities = [{"id": str(row["id"]), "name": str(row["title"])}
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
    return entities, edges


def _extract_cost(workdir: Path, models_cfg: dict, run_id: str,
                  seconds: float) -> list[dict]:
    """读框架自报用量（workdir/metrics/*.jsonl）聚合为 cost 行。

    graphrag 3.3.0：metrics.writer=file 时每模型实例在进程退出时写一条汇总
    记录 {"id": "provider/model", "metrics": {prompt_tokens, completion_tokens,
    total_tokens, successful_response_count, …}}（memory_metrics_store.py 的
    atexit → file_metrics_writer.py）。usd 按 models.json 角色价格换算
    （项目口径；litellm 成本注册表不含 GLM 占位模型，不作依据）。
    记录 id 的模型名匹配 index_cheap → 记为 index-llm，匹配 embed_unified →
    index-embed。拿不到任何用量记录时如实记 0 并加 note（不虚报）。
    seconds 为框架索引墙钟时间，只记在首行（避免按行求和时重复计）。
    """
    chat = models_cfg["roles"][_CHAT_ROLE]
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
                rows.append({"system": "B2", "run_id": run_id, "stage": stage,
                             "tokens_in": tokens_in, "tokens_out": tokens_out,
                             "calls": calls, "usd": round(usd, 8),
                             "seconds": 0.0, "note": "framework-metrics-jsonl"})
    if not rows:                                   # 框架未产出可用量记录——如实记 0
        return [{"system": "B2", "run_id": run_id, "stage": "index",
                 "tokens_in": 0, "tokens_out": 0, "calls": 0, "usd": 0.0,
                 "seconds": round(seconds, 3),
                 "note": "framework-reported-unavailable"}]
    rows[0]["seconds"] = round(seconds, 3)         # 墙钟时间只计首行
    return rows


def run(chapter_text: str, out_root: Path, run_id: str,
        workdir: Path | str | None = None, models_cfg: dict | None = None) -> Path:
    """框架索引 → adapt → 写 runs/B2/<run_id>；返回 run 目录。

    B2 适配口径见模块 docstring（实体免类型、谓词 freeform、证据 N/A）；
    qualifiers 恒空（框架无 qualifier 概念）。workdir 缺省
    experiments/.work/b2/<run_id>（gitignored；索引含 LLM 缓存/向量库/parquet
    大产物，不入库，runs 布局产物才入库）。真实 API 冒烟在 Task 14。
    """
    if models_cfg is None:
        models_cfg = llm.load_models(_MODELS_CFG)
    if workdir is None:
        workdir = _DEFAULT_WORK_ROOT / run_id
    workdir = Path(workdir).resolve()      # 与 _build_index 的 --root 同一绝对路径
    with jsonio.Timer() as t:
        entities, edges = _build_index(chapter_text, workdir, models_cfg)
    ents, rels = adapt(entities, edges)
    cost_rows = _extract_cost(workdir, models_cfg, run_id=run_id,
                              seconds=t.seconds)
    return common.write_run_dir(Path(out_root) / "B2" / run_id, ents, rels,
                                [], [], cost_rows)


def main() -> None:
    ap = argparse.ArgumentParser(description="B2 GraphRAG 框架基线：官方 CLI 索引+适配")
    ap.add_argument("--chapter", type=int, required=True, help="章号（如 7）")
    ap.add_argument("--run-id", default="r1")
    ap.add_argument("--out-root", default="experiments/runs",
                    help="runs 根目录（cwd 相对路径）")
    ap.add_argument("--workdir", default=None,
                    help="索引工作目录（默认 experiments/.work/b2/<run_id>，"
                         "gitignored：框架产物大，不入库）")
    args = ap.parse_args()
    models = llm.load_models(_MODELS_CFG)
    chapter_text = common.load_chapter_text(args.chapter)
    run_dir = run(chapter_text=chapter_text, out_root=Path(args.out_root),
                  run_id=args.run_id, workdir=args.workdir, models_cfg=models)
    print(f"B2 done: chapter {args.chapter} run {args.run_id} -> {run_dir}")


if __name__ == "__main__":
    main()
