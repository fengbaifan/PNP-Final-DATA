"""脚本化基线共享后处理与 CLI 参数基础设施。

收敛 Onestep / SingleShot-Contract / Twostage 三处重复的：
1. 实体 slug ID 分配、可选大小写不敏感去重、提及别名与块/段溯源累计；
2. 关系未声明端点自动补齐幽灵实体（ghost entity，标记 `ghost_ids` 以隔离后续提示注入）；
3. 关系去重与 `qualifiers` 对象类型校验；
4. 统一基线 CLI 参数（`--chapter` / `--chapters` / `--run-id` / `--role` /
   `--require-pinned-snapshot` / `--out-root` / `--no-cache` / `--dump-prompts`）。
"""
from __future__ import annotations

import argparse
from pathlib import Path

from experiments.expkit.runtime import llm
from experiments.runners import common

MODELS_CFG = Path(__file__).resolve().parents[2] / "configs" / "models.json"


class EntityRelationAssembler:
    """统一组装基线产出的 entities / relations / qualifiers / entity_meta / relation_meta。

    `dedup_entities=False`（Onestep 口径）：同名不同行各自独立分配 `venice`、`venice-2`；
    `dedup_entities=True`（SingleShot-Contract / Twostage 口径）：按 `name.casefold()` 合并同指并累积别名与源块。
    """

    def __init__(self, system: str, *, dedup_entities: bool, dedup_relations: bool):
        self.system = system
        self.dedup_entities = dedup_entities
        self.dedup_relations = dedup_relations

        self.entities: list[dict] = []
        self.relations: list[dict] = []
        self.qualifiers: list[dict] = []
        self.ghost_ids: set[str] = set()

        self._used_ids: set[str] = set()
        self._key_to_id: dict[str, str] = {}
        self.ent_aliases: dict[str, list[str]] = {}
        self.ent_units: dict[str, list[str]] = {}
        self.rel_units: dict[str, list[str]] = {}
        self._seen_rels: dict[tuple[str, str, str, str], str] = {}

    def _lookup_key(self, name: object) -> str:
        s = str(name if name is not None else "")
        return s.casefold() if self.dedup_entities else s

    def _alloc_id(self, name: object, key: str) -> str:
        base = common.slugify(str(name if name is not None else ""))
        eid, k = base, 2
        while eid in self._used_ids:
            eid = f"{base}-{k}"
            k += 1
        self._used_ids.add(eid)
        self._key_to_id[key] = eid
        self.ent_aliases.setdefault(eid, [])
        self.ent_units.setdefault(eid, [])
        return eid

    def record_unit_and_aliases(self, eid: str, unit_id: str | None, names: list[str]) -> None:
        if unit_id and unit_id not in self.ent_units[eid]:
            self.ent_units[eid].append(unit_id)
        for nm in names:
            clean = str(nm or "").strip()
            if clean and clean not in self.ent_aliases[eid]:
                self.ent_aliases[eid].append(clean)

    def add_declared_entity(self, raw_ent: dict, *, unit_id: str | None = None) -> str:
        name_val = raw_ent.get("name")
        name_str = str(name_val if name_val is not None else "")
        etype = str(raw_ent.get("type", ""))
        raw_m = raw_ent.get("mentions") if isinstance(raw_ent.get("mentions"), list) else []
        m_strs = [name_str] + [str(x).strip() for x in raw_m if str(x).strip()]
        key = self._lookup_key(name_val)

        if self.dedup_entities and key in self._key_to_id:
            eid = self._key_to_id[key]
            self.record_unit_and_aliases(eid, unit_id, m_strs)
            return eid

        eid = self._alloc_id(name_val, key)
        self.entities.append({"entity_id": eid, "name": name_str, "type": etype})
        self.record_unit_and_aliases(eid, unit_id, m_strs)
        return eid

    def ensure_endpoint(self, endpoint: object, *, unit_id: str | None = None) -> str:
        key = self._lookup_key(endpoint)
        if key not in self._key_to_id:
            ep_str = str(endpoint if endpoint is not None else "")
            gid = self._alloc_id(endpoint, key)
            self.entities.append({"entity_id": gid, "name": ep_str, "type": ""})
            self.ghost_ids.add(gid)
        eid = self._key_to_id[key]
        self.record_unit_and_aliases(eid, unit_id, [str(endpoint if endpoint is not None else "")])
        return eid

    def add_relation(
        self,
        raw_rel: dict,
        *,
        unit_id: str | None = None,
        ctx: str = "",
        skip_blank_qualifiers: bool = False,
    ) -> str | None:
        subj_id = self.ensure_endpoint(raw_rel.get("subject"), unit_id=unit_id)
        obj_id = self.ensure_endpoint(raw_rel.get("object"), unit_id=unit_id)
        predicate = str(raw_rel.get("predicate", ""))
        rel_key = (subj_id, obj_id, predicate, "->")

        if self.dedup_relations and rel_key in self._seen_rels:
            rid_existing = self._seen_rels[rel_key]
            if unit_id and unit_id not in self.rel_units[rid_existing]:
                self.rel_units[rid_existing].append(unit_id)
            return None

        rid = f"rel-{len(self.relations) + 1:04d}"
        self._seen_rels[rel_key] = rid
        self.rel_units[rid] = [unit_id] if unit_id else []
        self.relations.append({
            "relation_id": rid,
            "subject_id": subj_id,
            "object_id": obj_id,
            "predicate": predicate,
            "direction": "->",
            "origin": "book",
        })

        quals = raw_rel.get("qualifiers")
        if quals is None:
            quals = {}
        if not isinstance(quals, dict):
            prefix = f"{self.system} {ctx}".strip()
            raise ValueError(
                f"{prefix}输出 relation {rid} 的 qualifiers 非对象"
                f"（{type(quals).__name__}）：{str(quals)[:80]!r}"
            )
        for k, v in quals.items():
            v_str = str(v)
            if skip_blank_qualifiers and not v_str.strip():
                continue
            self.qualifiers.append({
                "relation_id": rid,
                "qual_key": str(k),
                "qual_value": v_str,
            })
        return rid

    def build_meta_tables(self, *, default_unit_id: str | None = None) -> tuple[list[dict], list[dict]]:
        entity_meta = [
            {
                "entity_id": e["entity_id"],
                "name_en": e["name"],
                "name_zh": "",
                "aliases": "; ".join(self.ent_aliases.get(e["entity_id"], [])),
                "source_units": (
                    default_unit_id
                    if default_unit_id is not None
                    else ";".join(self.ent_units.get(e["entity_id"], []))
                ),
                "description": "",
            }
            for e in self.entities
        ]
        relation_meta = [
            {
                "relation_id": r["relation_id"],
                "undirected": "false",
                "source_units": (
                    default_unit_id
                    if default_unit_id is not None
                    else ";".join(self.rel_units.get(r["relation_id"], []))
                ),
                "description": "",
            }
            for r in self.relations
        ]
        return entity_meta, relation_meta


def build_baseline_argparser(description: str, *, default_role: str) -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=description)
    ap.add_argument("--chapter", type=int, help="单章号（冒烟/排查用；正式两章合一请用 --chapters 7,15）")
    ap.add_argument("--chapters", default=None, help="逗号分隔多章合一运行（如 7,15）")
    ap.add_argument("--run-id", default="r1")
    ap.add_argument("--role", default=default_role, help=f"models.json 角色名（默认 {default_role}）")
    ap.add_argument("--require-pinned-snapshot", action="store_true",
                    help="Stage2 正式双模型跑批门禁：要求角色 snapshot_id 已声明确切版本")
    ap.add_argument("--out-root", default="experiments/data/runs",
                    help="runs 根目录（双模型分层时传 experiments/data/runs/<deepseek|glm>）")
    ap.add_argument("--no-cache", action="store_true",
                    help="禁用本地 SQLite 请求级断点缓存（默认按 system:role:run_id 隔离启用）")
    ap.add_argument("--dump-prompts", default=None,
                    help="Debug 开关：将渲染后的完整提示词落盘到指定目录，便于排查模板与注入词表")
    return ap


def prepare_baseline_runtime(
    ap: argparse.ArgumentParser,
    args: argparse.Namespace,
    *,
    system_name: str,
    models_cfg_path: Path = MODELS_CFG,
) -> tuple[str, object, dict]:
    if args.chapter is None and not args.chapters:
        ap.error("须指定 --chapter 或 --chapters（如 --chapters 7,15）")
    common.verify_inputs_manifest()
    models = llm.load_models(models_cfg_path)
    role_cfg = common.check_models(
        models,
        (args.role,),
        system_name,
        require_pinned_snapshot=args.require_pinned_snapshot,
    )[args.role]
    ns = None if args.no_cache else f"runner:{system_name}:{args.role}:{args.run_id}"
    client = llm.client_for_role(models, args.role, cache_namespace=ns)
    if args.chapters:
        ch_nums = [int(x.strip()) for x in args.chapters.split(",") if x.strip()]
        chapter_text = "\n\n".join(common.load_chapter_text(c) for c in ch_nums)
    else:
        chapter_text = common.load_chapter_text(args.chapter)
    return chapter_text, client, role_cfg
