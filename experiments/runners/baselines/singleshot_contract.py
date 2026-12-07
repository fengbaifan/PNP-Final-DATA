"""SingleShot-Contract 同契约单发基线（审查决策 6.D1 闭合交互形态与契约不对称缺口）。

定位与命名约束：
- 是一条"拿到完整词表与语境边界契约的单发基线"，不接 S0–S7 多阶段流水线与外部检索，
  严格命名为 `SingleShot-Contract`（严禁命名为 `Ours-SingleShot`）。
- 与 `Onestep` 相比：同样单次全章调用，但提示词注入完整的九类语境边界规则、v12 81 个单向规范谓词表
  及双维限定契约，消除词汇与类型定义不对称；
- 与 `Ours-Full` / `Ours-2Stage` 相比：同模型、同词表与边界规则，唯独没有多轮工具交互与分阶段状态交接。
"""
from __future__ import annotations

from pathlib import Path

from experiments.expkit.match.predicates import prompt_glossary_lines
from experiments.expkit.runtime import jsonio
from experiments.runners import common
from experiments.runners.baselines import postprocess

SYSTEM_NAME = "SingleShot-Contract"
DEFAULT_ROLE = "singleshot_contract_main"

_CONFIGS = Path(__file__).resolve().parents[2] / "configs"
PROMPT = _CONFIGS / "prompts" / "singleshot_contract.md"
_PREDICATES_JSON = _CONFIGS / "predicates.json"
_MODELS_CFG = _CONFIGS / "models.json"


def run(
    chapter_text: str,
    client,
    out_root: Path,
    run_id: str,
    prompt_path: Path = PROMPT,
    predicates: list[str] | None = None,
    *,
    role: str | None = None,
    role_cfg: dict | None = None,
    dump_prompts_dir: Path | str | None = None,
) -> Path:
    """单提示全章同契约抽取，写 <out_root>/SingleShot-Contract/<run_id>/；返回 run 目录。"""
    if predicates is None:
        predicates_block = prompt_glossary_lines(_PREDICATES_JSON, lang="zh")
    else:
        predicates_block = ", ".join(predicates)

    tmpl = Path(prompt_path).read_text(encoding="utf-8")
    content = (
        tmpl.replace("{PREDICATES}", predicates_block)
        .replace("{CHAPTER_TEXT}", chapter_text)
    )
    if dump_prompts_dir is not None:
        dp = Path(dump_prompts_dir)
        dp.mkdir(parents=True, exist_ok=True)
        (dp / f"singleshot-contract-{run_id}.prompt.txt").write_text(content, encoding="utf-8")

    messages = [{"role": "user", "content": content}]
    cost_rows: list[dict] = []
    ents_raw: list = []
    rels_raw: list = []
    for stage in ("singleshot_contract", "singleshot_contract-retry"):
        with jsonio.Timer() as t:
            text, usage = client.chat(messages)
        cost_rows.append(
            client.cost_row(usage, system=SYSTEM_NAME, run_id=run_id, stage=stage, seconds=t.seconds)
        )
        data = common.parse_object(text, SYSTEM_NAME)
        ents_raw = common.require_list(data, "entities", SYSTEM_NAME, fields=("name",))
        rels_raw = common.require_list(data, "relations", SYSTEM_NAME, fields=("subject", "object", "predicate"))
        if ents_raw or rels_raw:
            break
    else:
        raise ValueError(f"{SYSTEM_NAME} 空结果（两次调用 entities/relations 均为空）")

    asm = postprocess.EntityRelationAssembler(
        SYSTEM_NAME, dedup_entities=True, dedup_relations=True
    )
    for e in ents_raw:
        asm.add_declared_entity(e, unit_id="full_chapter")
    for r in rels_raw:
        asm.add_relation(r, unit_id="full_chapter", skip_blank_qualifiers=True)

    source_units = [{"unit_id": "full_chapter", "text": chapter_text}]
    entity_meta, relation_meta = asm.build_meta_tables(default_unit_id="full_chapter")
    run_dir = common.write_run_dir(
        Path(out_root) / SYSTEM_NAME / run_id,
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
    common.write_run_meta(
        run_dir,
        system=SYSTEM_NAME,
        run_id=run_id,
        role=role,
        role_cfg=eff_cfg if isinstance(eff_cfg, dict) else None,
        sampling=common.client_sampling(client, eff_cfg if isinstance(eff_cfg, dict) else None),
        prompt_paths=[Path(prompt_path)],
    )
    return run_dir


def main(argv: list[str] | None = None) -> None:
    ap = postprocess.build_baseline_argparser(
        "SingleShot-Contract 同契约单发基线：单提示注入完整词表与语境边界抽取",
        default_role=DEFAULT_ROLE,
    )
    args = ap.parse_args(argv)
    chapter_text, client, role_cfg = postprocess.prepare_baseline_runtime(
        ap, args, system_name=SYSTEM_NAME, models_cfg_path=_MODELS_CFG
    )
    run_dir = run(
        chapter_text=chapter_text,
        client=client,
        out_root=Path(args.out_root),
        run_id=args.run_id,
        role=args.role,
        role_cfg=role_cfg,
        dump_prompts_dir=args.dump_prompts,
    )
    print(f"{SYSTEM_NAME} done: role={args.role} run={args.run_id} -> {run_dir}")


if __name__ == "__main__":
    main()
