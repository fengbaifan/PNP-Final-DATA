"""Onestep 朴素单发基线：单提示全章抽取（spec §5.1 下界参照）。

无阶段划分、无词表约束：提示不注入谓词表与分类边界规则（那是 Twostage / Ours-Full 的
变量），故 Onestep 结果作为无约束抽取的下界参照。模型输出为单个 JSON 对象
{"entities": [...], "relations": [...]}（对象是主路径，围栏/混杂文本兜底提取）。
"""
from __future__ import annotations

from pathlib import Path

from experiments.expkit.runtime import jsonio
from experiments.runners import common
from experiments.runners.baselines import postprocess

SYSTEM_NAME = "Onestep"
DEFAULT_ROLE = "onestep_main"

_CONFIGS = Path(__file__).resolve().parents[2] / "configs"
PROMPT = _CONFIGS / "prompts" / "onestep.md"
_MODELS_CFG = _CONFIGS / "models.json"


def run(
    chapter_text: str,
    client,
    out_root: Path,
    run_id: str,
    prompt_path: Path = PROMPT,
    *,
    role: str | None = None,
    role_cfg: dict | None = None,
    dump_prompts_dir: Path | str | None = None,
) -> Path:
    """单提示全章抽取，写 <out_root>/Onestep/<run_id> 布局；返回 run 目录。"""
    tmpl = Path(prompt_path).read_text(encoding="utf-8")
    rendered = tmpl.replace("{CHAPTER_TEXT}", chapter_text)
    if dump_prompts_dir is not None:
        dp = Path(dump_prompts_dir)
        dp.mkdir(parents=True, exist_ok=True)
        (dp / f"onestep-{run_id}.prompt.txt").write_text(rendered, encoding="utf-8")

    messages = [{"role": "user", "content": rendered}]
    cost_rows: list[dict] = []
    ents_raw: list = []
    rels_raw: list = []
    for stage in ("onestep", "onestep-retry"):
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
        raise ValueError("Onestep 空结果（两次调用 entities/relations 均为空）")

    asm = postprocess.EntityRelationAssembler(
        SYSTEM_NAME, dedup_entities=False, dedup_relations=False
    )
    for e in ents_raw:
        asm.add_declared_entity(e)
    for r in rels_raw:
        asm.add_relation(r)

    run_dir = common.write_run_dir(
        Path(out_root) / SYSTEM_NAME / run_id,
        asm.entities,
        asm.relations,
        asm.qualifiers,
        [],
        cost_rows,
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
        "Onestep 朴素单发基线：单提示全章抽取", default_role=DEFAULT_ROLE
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
