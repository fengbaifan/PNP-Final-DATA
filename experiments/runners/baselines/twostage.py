"""Twostage 两阶段基线：分块 → 实体抽取 → 关系抽取（spec §5.1 系统定义、§5.2 公平性）。"""
from __future__ import annotations

import json
from pathlib import Path

from experiments.expkit.match.predicates import prompt_glossary_lines
from experiments.expkit.runtime import jsonio
from experiments.runners import common
from experiments.runners.baselines import postprocess

SYSTEM_NAME = "Twostage"
DEFAULT_ROLE = "twostage_main"

_CONFIGS = Path(__file__).resolve().parents[2] / "configs"
_PROMPTS_DIR = _CONFIGS / "prompts"
_PREDICATES_JSON = _CONFIGS / "predicates.json"
_MODELS_CFG = _CONFIGS / "models.json"


def chunk_text(text: str, chunk_chars: int) -> list[str]:
    """按固定字符窗切块：不重叠、末块可短；chunk_chars 非正抛 ValueError。"""
    if chunk_chars <= 0:
        raise ValueError(f"chunk_chars 须为正整数：{chunk_chars}")
    return [text[i:i + chunk_chars] for i in range(0, len(text), chunk_chars)]


def _flush_cost(run_dir: Path, row: dict) -> None:
    with open(run_dir / "cost.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _dump_raw(run_dir: Path, tag: str, stage: str, attempt: int, text: str) -> None:
    (run_dir / "raw").mkdir(exist_ok=True)
    suffix = "" if attempt == 1 else "-retry"
    (run_dir / "raw" / f"{tag}-{stage}{suffix}.txt").write_text(text, encoding="utf-8")


def _chat_parse(
    client,
    messages: list[dict],
    run_dir: Path,
    run_id: str,
    stage: str,
    tag: str,
    ctx: str,
    cost_rows: list[dict],
) -> dict:
    for attempt in (1, 2):
        with jsonio.Timer() as t:
            text, usage = client.chat(messages)
        row = client.cost_row(
            usage,
            system=SYSTEM_NAME,
            run_id=run_id,
            stage=stage if attempt == 1 else f"{stage}-retry",
            seconds=t.seconds,
        )
        cost_rows.append(row)
        _flush_cost(run_dir, row)
        _dump_raw(run_dir, tag, stage, attempt, text)
        try:
            return common.parse_object(text, SYSTEM_NAME, ctx)
        except ValueError:
            if attempt == 2:
                raise
    raise RuntimeError("unreachable")


def run(
    chapter_text: str,
    client,
    out_root: Path,
    run_id: str,
    chunk_chars: int = 10000,
    predicates: list[str] | None = None,
    prompts_dir: Path | None = None,
    *,
    role: str | None = None,
    role_cfg: dict | None = None,
    limit_chunks: int | None = None,
    dump_prompts_dir: Path | str | None = None,
) -> Path:
    """两阶段分块抽取，写 <out_root>/Twostage/<run_id> 布局；返回 run 目录。"""
    if predicates is None:
        predicates_block = prompt_glossary_lines(_PREDICATES_JSON, lang="zh")
    else:
        predicates_block = ", ".join(predicates)
    pdir = Path(prompts_dir) if prompts_dir is not None else _PROMPTS_DIR
    ent_tmpl = (pdir / "twostage_entities.md").read_text(encoding="utf-8")
    rel_tmpl = (pdir / "twostage_relations.md").read_text(encoding="utf-8")

    run_dir = Path(out_root) / SYSTEM_NAME / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    # 若同一目录续跑，先清空流式追加的旧 cost.jsonl，结束由 write_run_dir 完整落盘
    (run_dir / "cost.jsonl").unlink(missing_ok=True)

    chunks = chunk_text(chapter_text, chunk_chars)
    if limit_chunks is not None and limit_chunks > 0:
        chunks = chunks[:limit_chunks]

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
    asm = postprocess.EntityRelationAssembler(
        SYSTEM_NAME, dedup_entities=True, dedup_relations=True
    )

    dp_dir = Path(dump_prompts_dir) if dump_prompts_dir is not None else None
    if dp_dir is not None:
        dp_dir.mkdir(parents=True, exist_ok=True)

    for ci, chunk in enumerate(chunks, 1):
        unit_id = f"chunk{ci:03d}"
        ctx = f"第{ci}块实体"
        ent_prompt = ent_tmpl.replace("{CHUNK}", chunk)
        if dp_dir is not None:
            (dp_dir / f"{unit_id}-entities.prompt.txt").write_text(ent_prompt, encoding="utf-8")
        data = _chat_parse(
            client, [{"role": "user", "content": ent_prompt}],
            run_dir, run_id, "entities", unit_id, ctx, cost_rows,
        )
        for e in common.require_list(data, "entities", SYSTEM_NAME, ctx, fields=("name",)):
            asm.add_declared_entity(e, unit_id=unit_id)
        if not asm.entities:
            continue

        entity_table = "\n".join(
            f'{e["name"]} ({e["type"]})'
            for e in asm.entities
            if e["entity_id"] not in asm.ghost_ids
        )
        rel_prompt = (
            rel_tmpl.replace("{CHUNK}", chunk)
            .replace("{ENTITIES}", entity_table)
            .replace("{PREDICATES}", predicates_block)
        )
        if dp_dir is not None:
            (dp_dir / f"{unit_id}-relations.prompt.txt").write_text(rel_prompt, encoding="utf-8")
        ctx = f"第{ci}块关系"
        data = _chat_parse(
            client, [{"role": "user", "content": rel_prompt}],
            run_dir, run_id, "relations", unit_id, ctx, cost_rows,
        )
        for r in common.require_list(data, "relations", SYSTEM_NAME, ctx, fields=("subject", "object", "predicate")):
            asm.add_relation(r, unit_id=unit_id, ctx=ctx)

    entity_meta, relation_meta = asm.build_meta_tables()
    out = common.write_run_dir(
        run_dir,
        asm.entities,
        asm.relations,
        asm.qualifiers,
        [],
        cost_rows,
        entity_meta=entity_meta,
        relation_meta=relation_meta,
        source_units=source_units,
    )
    eff_cfg = role_cfg or getattr(client, "cfg", None)
    extra = {"chunk_chars": chunk_chars}
    if limit_chunks is not None:
        extra["limit_chunks"] = limit_chunks
    common.write_run_meta(
        out,
        system=SYSTEM_NAME,
        run_id=run_id,
        role=role,
        role_cfg=eff_cfg if isinstance(eff_cfg, dict) else None,
        sampling=common.client_sampling(client, eff_cfg if isinstance(eff_cfg, dict) else None),
        prompt_paths=[pdir / "twostage_entities.md", pdir / "twostage_relations.md"],
        extra=extra,
    )
    return out


def main(argv: list[str] | None = None) -> None:
    ap = postprocess.build_baseline_argparser(
        "Twostage 两阶段基线：分块实体→关系抽取", default_role=DEFAULT_ROLE
    )
    ap.add_argument("--chunk-chars", type=int, default=10000,
                    help="分块字符窗大小（默认 10000，纯字符窗无语义感知）")
    ap.add_argument("--limit-chunks", type=int, default=None,
                    help="Debug 开关：仅运行前 N 个分块，快速核验抽取与提示词")
    args = ap.parse_args(argv)
    chapter_text, client, role_cfg = postprocess.prepare_baseline_runtime(
        ap, args, system_name=SYSTEM_NAME, models_cfg_path=_MODELS_CFG
    )
    run_dir = run(
        chapter_text=chapter_text,
        client=client,
        out_root=Path(args.out_root),
        run_id=args.run_id,
        chunk_chars=args.chunk_chars,
        role=args.role,
        role_cfg=role_cfg,
        limit_chunks=args.limit_chunks,
        dump_prompts_dir=args.dump_prompts,
    )
    n_chunks = len(chunk_text(chapter_text, args.chunk_chars))
    if args.limit_chunks:
        n_chunks = min(n_chunks, args.limit_chunks)
    print(f"{SYSTEM_NAME} done: role={args.role} run={args.run_id} -> {run_dir} ({n_chunks} chunks)")


if __name__ == "__main__":
    main()
