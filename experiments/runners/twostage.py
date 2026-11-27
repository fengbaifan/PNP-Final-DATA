"""Twostage 两阶段基线：分块 → 实体抽取 → 关系抽取（spec §5.1 系统定义、§5.2 公平性）。

与 Onestep 的差异有两层：
1. 输入处理：全章按固定字符窗切块（chunk_text，无语义感知）。块边界与 Onestep 的
   全章单发同属输入处理差异，而非语义规则差异；评分与成本计量口径保持一致。
2. 流程与词表：每块两阶段（先实体、后关系）。实体提示注入九类词表，关系提示
   注入累计实体表（到本块为止的全部已声明实体，过滤幽灵——幽灵是运行器补的
   参照完整性产物、非模型声明实体，防"提示让模型照抄笔误名"）与受控谓词表
   （configs/predicates.json，与 Ours-Full 相同——公平性控制：排除"词汇
   handicap"）。第二阶段见累计实体表是两阶段流水线常规做法，修复了"仅复现
   实体的块不抽关系"的召回抑制（书章主角贯穿全章是常态）。但无阶段流水线、
   无证据绑定、无对齐阶段；实体去重只按名称（casefold 大小写不敏感，类型
   保留首见），关系行按 (subject_id, object_id, predicate, direction)
   完全一致去重（保留首见），不做身份对齐。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments.expkit.runtime import jsonio, llm
from experiments.expkit.match.predicates import (
    load as load_predicate_table,
    prompt_glossary_lines,
)
from experiments.runners import common

_CONFIGS = Path(__file__).resolve().parents[1] / "configs"
_PROMPTS_DIR = _CONFIGS / "prompts"
_PREDICATES_JSON = _CONFIGS / "predicates.json"
_MODELS_CFG = _CONFIGS / "models.json"


def chunk_text(text: str, chunk_chars: int) -> list[str]:
    """按固定字符窗切块：不重叠、末块可短；chunk_chars 非正抛 ValueError。

    纯字符窗、无语义感知（可能在句/段中间截断）——这是 Twostage 刻意的输入处理
    口径，与 Onestep 全章单发的差异同属输入处理维度，docstring 见模块头。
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
    随进程丢失）后补的护栏，语义与 Onestep 的 onestep-retry 同源——temp=0 下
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
            usage, system="Twostage", run_id=run_id,
            stage=stage if attempt == 1 else f"{stage}-retry",
            seconds=t.seconds)
        cost_rows.append(row)
        _flush_cost(run_dir, row)
        _dump_raw(run_dir, tag, stage, attempt, text)
        try:
            return common.parse_object(text, "Twostage", ctx)
        except ValueError:
            if attempt == 2:
                raise


def run(chapter_text: str, client, out_root: Path, run_id: str,
        chunk_chars: int = 10000, predicates: list[str] | None = None,
        prompts_dir: Path | None = None, *, role: str | None = None,
        role_cfg: dict | None = None) -> Path:
    """两阶段分块抽取，写 experiments/data/runs/Twostage/<run_id> 布局；返回 run 目录。"""
    if predicates is None:
        predicates_block = prompt_glossary_lines(_PREDICATES_JSON, lang="zh")
    else:
        predicates_block = ", ".join(predicates)
    pdir = Path(prompts_dir) if prompts_dir is not None else _PROMPTS_DIR
    ent_tmpl = (pdir / "twostage_entities.md").read_text(encoding="utf-8")
    rel_tmpl = (pdir / "twostage_relations.md").read_text(encoding="utf-8")

    run_dir = out_root / "Twostage" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    chunks = chunk_text(chapter_text, chunk_chars)
    source_units: list[dict] = []
    offset_cursor = 0
    for ci, ch_str in enumerate(chunks, 1):
        source_units.append({
            "unit_id": f"chunk{ci:03d}",
            "start_char": offset_cursor,
            "end_char": offset_cursor + len(ch_str),
            "text": ch_str,
        })
        offset_cursor += len(ch_str)

    cost_rows: list[dict] = []
    entities: list[dict] = []
    relations: list[dict] = []
    qualifiers: list[dict] = []
    seen_rels: set[tuple[str, str, str, str]] = set()
    rel_key_to_rid: dict[tuple[str, str, str, str], str] = {}
    ent_aliases: dict[str, list[str]] = {}
    ent_units: dict[str, list[str]] = {}
    rel_units: dict[str, list[str]] = {}
    ghost_ids: set[str] = set()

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
        ent_aliases.setdefault(eid, [])
        ent_units.setdefault(eid, [])
        return eid

    def _record_ent_unit(eid: str, unit_id: str, extra_names: list[str]) -> None:
        if unit_id not in ent_units[eid]:
            ent_units[eid].append(unit_id)
        for nm in extra_names:
            nm = str(nm or "").strip()
            if nm and nm not in ent_aliases[eid]:
                ent_aliases[eid].append(nm)

    for ci, chunk in enumerate(chunks, 1):
        unit_id = f"chunk{ci:03d}"
        ctx = f"第{ci}块实体"
        data = _chat_parse(
            client, [{"role": "user", "content": ent_tmpl.replace("{CHUNK}", chunk)}],
            run_dir, run_id, "entities", unit_id, ctx, cost_rows)
        for e in common.require_list(data, "entities", "Twostage", ctx):
            name = str(e.get("name", ""))
            key = name.casefold()
            raw_m = e.get("mentions") if isinstance(e.get("mentions"), list) else []
            m_strs = [name] + [str(x) for x in raw_m if str(x).strip()]
            if key in name_to_id:
                _record_ent_unit(name_to_id[key], unit_id, m_strs)
                continue
            etype = str(e.get("type", ""))
            eid = _alloc_id(name, key)
            entities.append({"entity_id": eid, "name": name, "type": etype})
            _record_ent_unit(eid, unit_id, m_strs)
        if not entities:
            continue

        entity_table = "\n".join(f'{e["name"]} ({e["type"]})' for e in entities
                                 if e["entity_id"] not in ghost_ids)
        content = (rel_tmpl.replace("{CHUNK}", chunk)
                   .replace("{ENTITIES}", entity_table)
                   .replace("{PREDICATES}", predicates_block))
        ctx = f"第{ci}块关系"
        data = _chat_parse(client, [{"role": "user", "content": content}],
                           run_dir, run_id, "relations", unit_id, ctx, cost_rows)
        for r in common.require_list(data, "relations", "Twostage", ctx):
            for endpoint in (r.get("subject"), r.get("object")):
                ep_str = str(endpoint)
                if ep_str.casefold() not in name_to_id:
                    gid = _alloc_id(ep_str, ep_str.casefold())
                    entities.append({"entity_id": gid, "name": ep_str, "type": ""})
                    ghost_ids.add(gid)
                _record_ent_unit(name_to_id[ep_str.casefold()], unit_id, [ep_str])
            predicate = str(r.get("predicate", ""))
            rel_key = (name_to_id[str(r.get("subject")).casefold()],
                       name_to_id[str(r.get("object")).casefold()],
                       predicate, "->")
            if rel_key in seen_rels:
                rid_existing = rel_key_to_rid[rel_key]
                if unit_id not in rel_units[rid_existing]:
                    rel_units[rid_existing].append(unit_id)
                continue
            seen_rels.add(rel_key)
            rid = f"rel-{len(relations) + 1:04d}"
            rel_key_to_rid[rel_key] = rid
            rel_units[rid] = [unit_id]
            relations.append({"relation_id": rid,
                              "subject_id": rel_key[0],
                              "object_id": rel_key[1],
                              "predicate": predicate,
                              "direction": "->", "origin": "book"})
            quals = r.get("qualifiers")
            if quals is None:
                quals = {}
            if not isinstance(quals, dict):
                raise ValueError(f"Twostage {ctx}输出 relation {rid} 的 qualifiers 非对象"
                                 f"（{type(quals).__name__}）：{str(quals)[:80]!r}")
            for k, v in quals.items():
                qualifiers.append({"relation_id": rid, "qual_key": k,
                                   "qual_value": str(v)})

    entity_meta = [
        {
            "entity_id": e["entity_id"],
            "name_en": e["name"],
            "name_zh": "",
            "aliases": "; ".join(ent_aliases.get(e["entity_id"], [])),
            "source_units": ";".join(ent_units.get(e["entity_id"], [])),
            "description": "",
        }
        for e in entities
    ]
    relation_meta = [
        {
            "relation_id": r["relation_id"],
            "undirected": "false",
            "source_units": ";".join(rel_units.get(r["relation_id"], [])),
            "description": "",
        }
        for r in relations
    ]
    out = common.write_run_dir(
        run_dir, entities, relations, qualifiers, [], cost_rows,
        entity_meta=entity_meta, relation_meta=relation_meta, source_units=source_units,
    )
    eff_cfg = role_cfg or getattr(client, "cfg", None)
    common.write_run_meta(
        out, system="Twostage", run_id=run_id,
        role=role, role_cfg=eff_cfg if isinstance(eff_cfg, dict) else None,
        prompt_paths=[pdir / "twostage_entities.md", pdir / "twostage_relations.md"],
        extra={"chunk_chars": chunk_chars},
    )
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="Twostage 两阶段基线：分块实体→关系抽取")
    ap.add_argument("--chapter", type=int, help="章号（如 7；正式两章合一请用 --chapters 7,15）")
    ap.add_argument("--chapters", default=None, help="逗号分隔多章合一运行（如 7,15）")
    ap.add_argument("--run-id", default="r1")
    ap.add_argument("--role", default="twostage_main",
                    help="models.json 角色名（默认 twostage_main；GLM 轨传 twostage_glm）")
    ap.add_argument("--require-pinned-snapshot", action="store_true",
                    help="Stage2 正式双模型跑批门禁：要求角色 snapshot_id 已钉死具体版本")
    ap.add_argument("--out-root", default="experiments/data/runs",
                    help="runs 根目录（双模型分层时传 experiments/data/runs/<deepseek|glm>）")
    ap.add_argument("--chunk-chars", type=int, default=10000,
                    help="分块字符窗大小（默认 10000，纯字符窗无语义感知）")
    args = ap.parse_args(argv)
    if args.chapter is None and not args.chapters:
        ap.error("须指定 --chapter 或 --chapters（如 --chapters 7,15）")
    common.verify_inputs_manifest()
    models = llm.load_models(_MODELS_CFG)
    role_cfg = common.check_models(
        models, (args.role,), "Twostage",
        require_pinned_snapshot=args.require_pinned_snapshot,
    )[args.role]
    client = llm.client_for_role(models, args.role)
    if args.chapters:
        ch_nums = [int(x.strip()) for x in args.chapters.split(",") if x.strip()]
        chapter_text = "\n\n".join(common.load_chapter_text(c) for c in ch_nums)
    else:
        chapter_text = common.load_chapter_text(args.chapter)
    run_dir = run(chapter_text=chapter_text, client=client,
                  out_root=Path(args.out_root), run_id=args.run_id,
                  chunk_chars=args.chunk_chars, role=args.role, role_cfg=role_cfg)
    print(f"Twostage done: role={args.role} run={args.run_id} -> {run_dir} "
          f"({len(chunk_text(chapter_text, args.chunk_chars))} chunks)")


if __name__ == "__main__":
    main()
