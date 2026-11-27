"""SingleShot-Contract 同契约单发基线（审查决策 6.D1 闭合交互形态与契约不对称缺口）。

定位与命名约束（见 reviews/2026-11-26-experiment-design-review.md §6.D1）：
- 是一条"拿到完整词表与语境边界契约的单发基线"，不接 S0–S7 多阶段流水线与外部检索，
  故严格命名为 `SingleShot-Contract`（严禁命名为 `Ours-SingleShot` 以免误导读者视作本系统简化版）。
- 与 `Onestep` 相比：同样单次全章调用，但提示词注入完整的九类语境边界规则、v12 59 个单向规范谓词表
  （含 domain->range 签名与释义）及双维限定契约，消除词汇与类型定义不对称；
- 与 `Ours-Full` / `Ours-2Stage` 相比：同模型（默认 `glm-5.3` `singleshot_contract_main`）、同词表与边界规则，
  唯独没有多轮工具交互与分阶段状态交接，用于单独分离测量"多轮 Agent 交互 + 分阶段拆解"是否必要。
"""
from __future__ import annotations

import argparse
from pathlib import Path

from experiments.expkit.match.predicates import prompt_glossary_lines
from experiments.expkit.runtime import jsonio, llm
from experiments.runners import common

SYSTEM_NAME = "SingleShot-Contract"
DEFAULT_ROLE = "singleshot_contract_main"

_CONFIGS = Path(__file__).resolve().parents[1] / "configs"
PROMPT = _CONFIGS / "prompts" / "singleshot_contract.md"
_PREDICATES_JSON = _CONFIGS / "predicates.json"
_MODELS_CFG = _CONFIGS / "models.json"


def run(chapter_text: str, client, out_root: Path, run_id: str,
        prompt_path: Path = PROMPT, predicates: list[str] | None = None,
        *, role: str | None = None, role_cfg: dict | None = None) -> Path:
    """单提示全章同契约抽取，写 <out_root>/SingleShot-Contract/<run_id>/；返回 run 目录。"""
    if predicates is None:
        predicates_block = prompt_glossary_lines(_PREDICATES_JSON, lang="zh")
    else:
        predicates_block = ", ".join(predicates)

    tmpl = Path(prompt_path).read_text(encoding="utf-8")
    content = (tmpl.replace("{PREDICATES}", predicates_block)
               .replace("{CHAPTER_TEXT}", chapter_text))
    messages = [{"role": "user", "content": content}]

    cost_rows: list[dict] = []
    ents_raw: list = []
    rels_raw: list = []
    for stage in ("singleshot_contract", "singleshot_contract-retry"):
        with jsonio.Timer() as t:
            text, usage = client.chat(messages)
        cost_rows.append(client.cost_row(usage, system=SYSTEM_NAME, run_id=run_id,
                                         stage=stage, seconds=t.seconds))
        data = common.parse_object(text, SYSTEM_NAME)
        ents_raw = common.require_list(data, "entities", SYSTEM_NAME)
        rels_raw = common.require_list(data, "relations", SYSTEM_NAME)
        if ents_raw or rels_raw:
            break
    else:
        raise ValueError(f"{SYSTEM_NAME} 空结果（两次调用 entities/relations 均为空）")

    name_to_id: dict[str, str] = {}
    used_ids: set[str] = set()
    ent_aliases: dict[str, list[str]] = {}

    def _alloc_id(name: str, key: str) -> str:
        base = common.slugify(name)
        eid, k = base, 2
        while eid in used_ids:
            eid = f"{base}-{k}"
            k += 1
        name_to_id[key] = eid
        used_ids.add(eid)
        ent_aliases.setdefault(eid, [])
        return eid

    entities: list[dict] = []
    for e in ents_raw:
        name = str(e.get("name", ""))
        key = name.casefold()
        raw_m = e.get("mentions") if isinstance(e.get("mentions"), list) else []
        m_strs = [name] + [str(x).strip() for x in raw_m if str(x).strip()]
        if key in name_to_id:
            eid = name_to_id[key]
        else:
            eid = _alloc_id(name, key)
            entities.append({"entity_id": eid, "name": name, "type": str(e.get("type", ""))})
        for nm in m_strs:
            if nm and nm not in ent_aliases[eid]:
                ent_aliases[eid].append(nm)

    relations: list[dict] = []
    qualifiers: list[dict] = []
    seen_rels: set[tuple[str, str, str, str]] = set()
    for r in rels_raw:
        for endpoint in (r.get("subject"), r.get("object")):
            ep_str = str(endpoint)
            if ep_str.casefold() not in name_to_id:
                gid = _alloc_id(ep_str, ep_str.casefold())
                entities.append({"entity_id": gid, "name": ep_str, "type": ""})
                ent_aliases[gid].append(ep_str)
        subj_id = name_to_id[str(r.get("subject")).casefold()]
        obj_id = name_to_id[str(r.get("object")).casefold()]
        predicate = str(r.get("predicate", ""))
        rel_key = (subj_id, obj_id, predicate, "->")
        if rel_key in seen_rels:
            continue
        seen_rels.add(rel_key)
        rid = f"rel-{len(relations) + 1:04d}"
        relations.append({
            "relation_id": rid,
            "subject_id": subj_id,
            "object_id": obj_id,
            "predicate": predicate,
            "direction": "->",
            "origin": "book",
        })
        quals = r.get("qualifiers")
        if quals is None:
            quals = {}
        if not isinstance(quals, dict):
            raise ValueError(f"{SYSTEM_NAME} 输出 relation {rid} 的 qualifiers 非对象"
                             f"（{type(quals).__name__}）：{str(quals)[:80]!r}")
        for k, v in quals.items():
            if str(v).strip():
                qualifiers.append({"relation_id": rid, "qual_key": str(k), "qual_value": str(v)})

    source_units = [{"unit_id": "full_chapter", "text": chapter_text}]
    entity_meta = [
        {
            "entity_id": e["entity_id"],
            "name_en": e["name"],
            "name_zh": "",
            "aliases": "; ".join(ent_aliases.get(e["entity_id"], [])),
            "source_units": "full_chapter",
            "description": "",
        }
        for e in entities
    ]
    relation_meta = [
        {
            "relation_id": r["relation_id"],
            "undirected": "false",
            "source_units": "full_chapter",
            "description": "",
        }
        for r in relations
    ]
    run_dir = common.write_run_dir(
        Path(out_root) / SYSTEM_NAME / run_id,
        entities, relations, qualifiers, [], cost_rows,
        entity_meta=entity_meta, relation_meta=relation_meta, source_units=source_units,
    )
    eff_cfg = role_cfg or getattr(client, "cfg", None)
    common.write_run_meta(
        run_dir, system=SYSTEM_NAME, run_id=run_id,
        role=role, role_cfg=eff_cfg if isinstance(eff_cfg, dict) else None,
        prompt_paths=[Path(prompt_path)],
    )
    return run_dir


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="SingleShot-Contract 同契约单发基线：单提示注入完整词表与语境边界抽取")
    ap.add_argument("--chapter", type=int, help="单章号（冒烟/排查用；正式运行请用 --chapters 7,15）")
    ap.add_argument("--chapters", default=None, help="逗号分隔多章合一运行（如 7,15）")
    ap.add_argument("--run-id", default="r1")
    ap.add_argument("--role", default=DEFAULT_ROLE, help=f"models.json 角色名（默认 {DEFAULT_ROLE}）")
    ap.add_argument("--require-pinned-snapshot", action="store_true",
                    help="Stage2 正式双模型跑批门禁：要求角色 snapshot_id 已钉死具体版本")
    ap.add_argument("--out-root", default="experiments/data/runs",
                    help="runs 根目录（双模型分层时传 experiments/data/runs/<deepseek|glm>）")
    args = ap.parse_args(argv)
    if args.chapter is None and not args.chapters:
        ap.error("须指定 --chapter 或 --chapters（如 --chapters 7,15）")
    common.verify_inputs_manifest()
    models = llm.load_models(_MODELS_CFG)
    role_cfg = common.check_models(
        models, (args.role,), SYSTEM_NAME,
        require_pinned_snapshot=args.require_pinned_snapshot,
    )[args.role]
    client = llm.client_for_role(models, args.role)
    if args.chapters:
        ch_nums = [int(x.strip()) for x in args.chapters.split(",") if x.strip()]
        chapter_text = "\n\n".join(common.load_chapter_text(c) for c in ch_nums)
    else:
        chapter_text = common.load_chapter_text(args.chapter)
    run_dir = run(
        chapter_text=chapter_text, client=client,
        out_root=Path(args.out_root), run_id=args.run_id,
        role=args.role, role_cfg=role_cfg,
    )
    print(f"{SYSTEM_NAME} done: role={args.role} run={args.run_id} -> {run_dir}")


if __name__ == "__main__":
    main()
