"""B1 两阶段基线：分块 → 实体抽取 → 关系抽取（spec §5.1 系统定义、§5.2 公平性）。

与 B0 的差异有两层：
1. 输入处理：全章按固定字符窗切块（chunk_text，无语义感知）。块边界与 B0 的
   全章单发同属输入处理差异，而非语义规则差异；评分与成本计量口径保持一致。
2. 流程与词表：每块两阶段（先实体、后关系）。实体提示注入九类词表，关系提示
   注入累计实体表（到本块为止的全部已声明实体，过滤幽灵——幽灵是运行器补的
   参照完整性产物、非模型声明实体，防"提示让模型照抄笔误名"）与受控谓词表
   （configs/predicates.json，与 S-Full 相同——公平性控制：排除"词汇
   handicap"）。第二阶段见累计实体表是两阶段流水线常规做法，修复了"仅复现
   实体的块不抽关系"的召回抑制（书章主角贯穿全章是常态）。但无阶段流水线、
   无证据绑定、无对齐阶段；实体去重只按名称（casefold 大小写不敏感，类型
   保留首见），关系行按 (subject_id, object_id, predicate, direction)
   完全一致去重（保留首见——跨块重复关系是常态，与名称级去重定位一致，且
   避免 v1 评分器按行计 tp 导致宽松召回 >1.0），不做身份对齐。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments.expkit.runtime import jsonio, llm
from experiments.expkit.match.predicates import load as load_predicate_table
from experiments.runners import common

_CONFIGS = Path(__file__).resolve().parents[1] / "configs"
_PROMPTS_DIR = _CONFIGS / "prompts"
_PREDICATES_JSON = _CONFIGS / "predicates.json"
_MODELS_CFG = _CONFIGS / "models.json"


def chunk_text(text: str, chunk_chars: int) -> list[str]:
    """按固定字符窗切块：不重叠、末块可短；chunk_chars 非正抛 ValueError。

    纯字符窗、无语义感知（可能在句/段中间截断）——这是 B1 刻意的输入处理
    口径，与 B0 全章单发的差异同属输入处理维度，docstring 见模块头。
    """
    if chunk_chars <= 0:
        raise ValueError(f"chunk_chars 须为正整数：{chunk_chars}")
    return [text[i:i + chunk_chars] for i in range(0, len(text), chunk_chars)]


def _flush_cost(run_dir: Path, row: dict) -> None:
    """成本行即时落盘（append）——r2 教训：收尾才写盘会在中途崩溃时把
    全部已扣费记录随进程丢失（当日约 2.5 小时成本无留痕）。收尾
    write_run_dir 以相同内容重写 cost.jsonl，最终文件与流式一致。
    """
    with open(run_dir / "cost.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _dump_raw(run_dir: Path, tag: str, stage: str, attempt: int, text: str) -> None:
    """原始响应留痕 raw/<块>-<阶段>[-retry].txt——单次输出量审计用
    （2026-11-21 r1 实测 175 万输出 tokens 无法逐字核对账单后增设）。
    """
    (run_dir / "raw").mkdir(exist_ok=True)
    suffix = "" if attempt == 1 else "-retry"
    (run_dir / "raw" / f"{tag}-{stage}{suffix}.txt").write_text(text, encoding="utf-8")


def _chat_parse(client, messages: list[dict], run_dir: Path, run_id: str,
                stage: str, tag: str, ctx: str, cost_rows: list[dict]) -> dict:
    """单次调用+解析；退化响应（空串/不可解析 JSON）同提示重试一次。

    2026-11-21 增设：当日 r2 第 43 块关系空响应击穿整轮（约 2.5 小时成本
    随进程丢失）后补的护栏，语义与 B0 的 oneshot-retry 同源——temp=0 下
    供应商侧非比特确定，退化输出换一次采样可能自愈；两次调用的成本行均
    进 cost.jsonl（第二次 stage 带 -retry 后缀），不静默。重试仍失败则如实
    抛错保可诊断性；可解析但字段类型不对（截断/格式崩坏类，同提示重试
    无益）不经本层，由 require_list 照旧抛错。
    每次调用完成即 _flush_cost 落盘、_dump_raw 留痕（同为 r2 教训，不改
    变抽取语义）。
    """
    for attempt in (1, 2):
        with jsonio.Timer() as t:
            text, usage = client.chat(messages)
        row = client.cost_row(
            usage, system="B1", run_id=run_id,
            stage=stage if attempt == 1 else f"{stage}-retry",
            seconds=t.seconds)
        cost_rows.append(row)
        _flush_cost(run_dir, row)
        _dump_raw(run_dir, tag, stage, attempt, text)
        try:
            return common.parse_object(text, "B1", ctx)
        except ValueError:
            if attempt == 2:
                raise


def run(chapter_text: str, client, out_root: Path, run_id: str,
        chunk_chars: int = 10000, predicates: list[str] | None = None,
        prompts_dir: Path | None = None) -> Path:
    """两阶段分块抽取，写 experiments/data/runs/B1/<run_id> 布局；返回 run 目录。

    chunk 边界为纯字符窗（无语义感知），与 B0 全章单发同属输入处理差异而
    非语义差异。predicates 缺省时从 configs/predicates.json 经
    predicates.load 取表键（与 S-Full 相同的受控谓词表）。第二阶段注入
    累计实体表——到本块为止的全部已声明实体（含本块新增，保持声明顺序；
    幽灵实体不进表：运行器补的参照完整性产物而非模型声明实体，防"提示让
    模型照抄笔误名"），这是两阶段流水线的常规做法，修复了"仅复现已知
    实体的块不抽关系"的召回抑制。仅当累计实体表为空（全程零实体）时跳过
    关系调用。关系行按 (subject_id, object_id, predicate, direction)
    完全一致去重、保留首见——跨块重复关系是常态，去重与 B1 名称级去重
    定位一致，且避免 v1 评分器按行计 tp 导致宽松召回 >1.0。
    预算数学（供调 --chunk-chars 者权衡）：块数=⌈len/chunk_chars⌉（两章
    合一 154,395 字符、默认 10000 下 ≈ 16 块/32 次调用）。2026-11-21
    用户裁决由 3000 调大（同日思考禁用裁决见 models.json comment：B0–B3
    角色统一 thinking=disabled）。当日归因已由诊断修正：3000 窗 r1
    （52 块/104 次调用）单轮 ¥14.75 ≈ 44×B0 的 ~95% 是思考 tokens 计费
    ——deepseek-flash 默认思考，completion_tokens 含 reasoning_content
    而客户端只读 content（.work/diag_b1_output.py 实测：可见输出健康
    紧凑，33 实体/1,349 字符 vs 计费 9,066 tokens；r2 第 43 块空响应=
    思考耗尽产出空 content）。关思考后块窗对成本影响变小，维持 10000
    旨在减少调用数与累计实体表注入（后者仍随块数×实体数二次增长，3000
    窗实测实体数达 1376）。旧 r1 封存 runs/B1/_pilot-3000chars-20261121
    不入正式产物。单次调用无上下文窗风险，超量纯属成本项。
    每次调用一行 cost（stage 为 entities/relations，system 为 B1），且
    调用完成即落盘、原始响应存 raw/——r2 崩溃丢账教训，见 _chat_parse。
    """
    if predicates is None:
        predicates = sorted(load_predicate_table(_PREDICATES_JSON))
    pdir = Path(prompts_dir) if prompts_dir is not None else _PROMPTS_DIR
    ent_tmpl = (pdir / "b1_entities.md").read_text(encoding="utf-8")
    rel_tmpl = (pdir / "b1_relations.md").read_text(encoding="utf-8")

    # 提前建 run 目录：cost/raw 逐调用落盘（_flush_cost/_dump_raw）需要在
    # 收尾 write_run_dir 之前就有落点。
    run_dir = out_root / "B1" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    chunks = chunk_text(chapter_text, chunk_chars)
    cost_rows: list[dict] = []
    entities: list[dict] = []
    relations: list[dict] = []
    qualifiers: list[dict] = []
    seen_rels: set[tuple[str, str, str, str]] = set()    # 四元组完全一致去重（保留首见）
    ghost_ids: set[str] = set()                          # 幽灵实体 id（不进 {ENTITIES}）

    # 名称→id 表：键为名称 casefold（Unicode 大小写不敏感去重——德语 ß 等
    # 艺术史语料合理场景，类型保留首见——B1 只做名称级去重，不做身份对齐）；
    # 同 slug 冲突时 -2、-3 递增（同 B0）。
    name_to_id: dict[str, str] = {}
    used_ids: set[str] = set()

    def _alloc_id(name, key) -> str:
        base = common.slugify(name)
        eid, k = base, 2
        while eid in used_ids:
            eid = f"{base}-{k}"
            k += 1
        used_ids.add(eid)
        name_to_id[key] = eid
        return eid

    for ci, chunk in enumerate(chunks, 1):
        # 阶段一：本块实体（九类词表提示）
        ctx = f"第{ci}块实体"
        data = _chat_parse(
            client, [{"role": "user", "content": ent_tmpl.replace("{CHUNK}", chunk)}],
            run_dir, run_id, "entities", f"chunk{ci:03d}", ctx, cost_rows)
        for e in common.require_list(data, "entities", "B1", ctx):
            name = str(e.get("name", ""))
            key = name.casefold()
            if key in name_to_id:
                continue                       # 跨块/块内同名去重，类型保留首见
            etype = str(e.get("type", ""))
            entities.append({"entity_id": _alloc_id(name, key),
                             "name": name, "type": etype})
        if not entities:
            continue                # 累计实体表为空（仅全程零实体时触发），省一次空调用

        # 阶段二：本块关系（注入累计实体表 + 受控谓词表）。累计表=到本块为止
        # 全部已声明实体（含本块新增，保持声明顺序）——第二阶段见累计实体表是
        # 两阶段流水线常规做法，修复了"仅复现已知实体的块不抽关系"的召回抑制
        # （书章主角贯穿全章是常态）；幽灵实体（运行器补的参照完整性产物，
        # type 恒空）不进表：非模型声明实体，防"提示让模型照抄笔误名"。
        entity_table = "\n".join(f'{e["name"]} ({e["type"]})' for e in entities
                                 if e["entity_id"] not in ghost_ids)
        content = (rel_tmpl.replace("{CHUNK}", chunk)
                   .replace("{ENTITIES}", entity_table)
                   .replace("{PREDICATES}", ", ".join(predicates)))
        ctx = f"第{ci}块关系"
        data = _chat_parse(client, [{"role": "user", "content": content}],
                           run_dir, run_id, "relations", f"chunk{ci:03d}", ctx, cost_rows)
        for r in common.require_list(data, "relations", "B1", ctx):
            # 端点经名称表映射（casefold 不区分大小写）；名称表未含的（模型
            # 笔误）建幽灵实体并补进 entities，保证 relations 端点都有声明
            # 实体（同 B0 口径：本运行器为未声明端点自动补幽灵实体，
            # hallucinated_endpoint_rate 在 grounded=gold∪run声明 口径下
            # 结构性为 0，幻觉信号由实体侧 fp/spurious 承载）。
            for endpoint in (r.get("subject"), r.get("object")):
                if str(endpoint).casefold() not in name_to_id:
                    gid = _alloc_id(str(endpoint), str(endpoint).casefold())
                    entities.append({"entity_id": gid,
                                     "name": str(endpoint), "type": ""})
                    ghost_ids.add(gid)
            # 关系行按 (subject_id, object_id, predicate, direction) 完全一致
            # 去重、保留首见——跨块重复关系是常态；rid 在去重判定后编号，
            # 保证 rel id 连续无空洞。
            predicate = str(r.get("predicate", ""))
            rel_key = (name_to_id[str(r.get("subject")).casefold()],
                       name_to_id[str(r.get("object")).casefold()],
                       predicate, "->")
            if rel_key in seen_rels:
                continue
            seen_rels.add(rel_key)
            rid = f"rel-{len(relations) + 1:04d}"
            relations.append({"relation_id": rid,
                              "subject_id": rel_key[0],
                              "object_id": rel_key[1],
                              # predicate 不在受控表内照录不删（宽松/严格评分口径处理）
                              "predicate": predicate,
                              "direction": "->", "origin": "book"})
            quals = r.get("qualifiers")
            if quals is None:
                quals = {}
            if not isinstance(quals, dict):
                raise ValueError(f"B1 {ctx}输出 relation {rid} 的 qualifiers 非对象"
                                 f"（{type(quals).__name__}）：{str(quals)[:80]!r}")
            for k, v in quals.items():
                qualifiers.append({"relation_id": rid, "qual_key": k,
                                   "qual_value": str(v)})

    return common.write_run_dir(run_dir, entities, relations,
                                qualifiers, [], cost_rows)


def main() -> None:
    ap = argparse.ArgumentParser(description="B1 两阶段基线：分块实体→关系抽取")
    ap.add_argument("--chapter", type=int, required=True, help="章号（如 7）")
    ap.add_argument("--run-id", default="r1")
    ap.add_argument("--out-root", default="experiments/data/runs",
                    help="runs 根目录（cwd 相对路径）")
    ap.add_argument("--chunk-chars", type=int, default=10000,
                    help="分块字符窗大小（默认 10000，2026-11-21 由 3000 调大，"
                         "纯字符窗无语义感知；预算见 run 文档串）")
    args = ap.parse_args()
    common.verify_inputs_manifest()    # CLI 预检：输入漂移显式失败（终审 Issue 6）
    models = llm.load_models(_MODELS_CFG)
    client = llm.client_for_role(models, "b1_main")           # 模型已冻结（2f3b85eb）；构造时自动装载 .env 密钥
    chapter_text = common.load_chapter_text(args.chapter)
    run_dir = run(chapter_text=chapter_text, client=client,
                  out_root=Path(args.out_root), run_id=args.run_id,
                  chunk_chars=args.chunk_chars)
    print(f"B1 done: chapter {args.chapter} run {args.run_id} -> {run_dir} "
          f"({len(chunk_text(chapter_text, args.chunk_chars))} chunks)")


if __name__ == "__main__":
    main()
