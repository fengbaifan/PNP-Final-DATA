"""运行产物的打包校验（协议见 experiments/protocols/agent-runs.md）。

validate(run_dir, strict_ours=False) 检查 data/runs/<system>/<run_id>/ 布局的可打包性：
errors 即 Stage1-Run 打包阻断，warnings 不阻断。与指标层的分工：

- 关系端点未在 entities.csv 声明 → 仅 warnings。幻觉端点的最终裁决属
  rule_layer 的 hallucinated_endpoint_rate（grounded = 金标实体 ∪ run 自声明
  实体，Oneshot/Twostage 幽灵口径同源），打包期不替指标层执法，只提示。
- qualifiers/evidence 引用不存在的 relation_id → errors：结构性损坏（行无法
  归属），与幻觉不同属打包阻断。
- external_provenance.jsonl 存在时，强制校验必填键（prov_id/target_id/source_name/
  url_or_id/accessed_date/excerpt_quote/sha256）、sha256 与 excerpt_quote 是否对得上、
  prov_id 唯一性与 target_id 外键引用；entity_meta / relation_meta 的 prov_ids 非空时
  强制校验引用到的 prov_id 存在。
- strict_ours=True（专供 Ours-* 沙箱运行验收）：额外强制 entity_meta.csv、
  relation_meta.csv、mentions.csv、source_units.jsonl 齐备；origin!='external' 的
  书内关系在 relation_meta.csv 中、书内实体在 entity_meta.csv 中都必须有行并提供
  非空 source_units（段落锚点；评分层对缺锚点的 Ours-* 产物直接拒评，门禁须先拦下）；一切 origin=='external'
  的实体与关系必须 100% 绑定 external_provenance.jsonl 快照记录。source_units.jsonl
  登记每个段的 unit_id 与逐字原文 text，entity_meta / relation_meta 的 source_units
  与 mentions 的 segment_id 必须引用其中的段：评分层按段原文判定窗口归属、不按段 ID
  （Ours-* 段 ID 取自整章文件，与金标窗口取自分节文件的段 ID 不重合），缺这张表时
  合规产物会在窗口投影里被清零。
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

from experiments.expkit.freeze import inputs
from experiments.expkit.runtime.cost import NUM

REQUIRED_CSV = {
    "entities.csv": ("entity_id",),
    "relations.csv": ("relation_id", "subject_id", "object_id"),
    "qualifiers.csv": ("relation_id", "qual_key"),
    "evidence.csv": ("item_id",),
    "entity_meta.csv": ("entity_id",),
    "relation_meta.csv": ("relation_id",),
    "mentions.csv": ("mention_id", "entity_id", "segment_id", "surface_form"),
}

EXTERNAL_PROV_KEYS = (
    "prov_id",
    "target_id",
    "source_name",
    "url_or_id",
    "accessed_date",
    "excerpt_quote",
    "sha256",   # 须为 excerpt_quote 的 UTF-8 哈希，见 validate 内的校验
)


def _is_external(val: object) -> bool:
    return str(val or "").strip().lower() == "external"


def _split_ids(val: object) -> list[str]:
    return [x.strip() for x in str(val or "").split(";") if x.strip()]


def _read_csv(path: Path, name: str, errors: list[str]) -> list[dict] | None:
    """读 CSV；缺失返回 None（调用方按可选/必备自行记错），坏行记 errors。"""
    if not path.exists():
        return None
    try:
        rows = inputs.read_csv_rows(path)
    except Exception as exc:  # 编码/句法坏文件：报文件名，不让异常穿透
        errors.append(f"{name}: 无法解析（{exc}）")
        return []
    for i, row in enumerate(rows, start=2):  # 表头占第 1 行
        for col in REQUIRED_CSV[name]:
            if row.get(col) is None or str(row.get(col, "")).strip() == "":
                errors.append(f"{name}: 第 {i} 行缺 {col} 列（行内容 {row}）")
    return rows


def validate(run_dir: Path, *, strict_ours: bool = False) -> dict[str, list[str]]:
    """校验单个 run 目录，返回 {"errors": [...], "warnings": [...]}。"""
    errors: list[str] = []
    warnings: list[str] = []
    run_dir = Path(run_dir)
    system = run_dir.parent.name

    ent_rows = _read_csv(run_dir / "entities.csv", "entities.csv", errors)
    if ent_rows is None:
        errors.append("entities.csv: 缺失（runs 布局必备）")
    rel_rows = _read_csv(run_dir / "relations.csv", "relations.csv", errors)
    if rel_rows is None:
        errors.append("relations.csv: 缺失（runs 布局必备）")

    entity_ids: set[str] = set()
    if ent_rows:
        for row in ent_rows:
            eid = row.get("entity_id")
            if not eid:
                continue
            if eid in entity_ids:
                errors.append(f"entities.csv: entity_id 重复：{eid}")
            entity_ids.add(eid)

    relation_ids: set[str] = set()
    if rel_rows:
        for row in rel_rows:
            rid = row.get("relation_id")
            if not rid:
                continue
            if rid in relation_ids:
                errors.append(f"relations.csv: relation_id 重复：{rid}")
            relation_ids.add(rid)
        if ent_rows:
            for row in rel_rows:
                rid = row.get("relation_id") or "?"
                for col in ("subject_id", "object_id"):
                    ep = row.get(col)
                    if ep and ep not in entity_ids:
                        warnings.append(
                            f"relations.csv 行 {rid}: 端点 {ep}（{col}）"
                            "未在 entities.csv 声明——幻觉端点由指标层裁决，不阻断打包")

    qual_rows = _read_csv(run_dir / "qualifiers.csv", "qualifiers.csv", errors)
    if qual_rows and rel_rows is not None:
        for row in qual_rows:
            rid = row.get("relation_id") or "?"
            if rid not in relation_ids:
                errors.append(f"qualifiers.csv 行 {rid}/{row.get('qual_key')}: "
                              f"引用不存在的 relation_id {rid}")

    ev_path = run_dir / "evidence.csv"
    ev_rows = _read_csv(ev_path, "evidence.csv", errors)
    if ev_rows is None:
        if strict_ours and system != "Ours-NoEvidence":
            errors.append(f"evidence.csv: {system} 严格验收模式下必备")
        else:
            warnings.append("evidence.csv: 缺失（协议第 3 条：除 Ours-NoEvidence 外"
                            "应提供；此处仅提示，不阻断）")
    elif rel_rows is not None:
        for row in ev_rows:
            iid = row.get("item_id") or "?"
            if iid not in relation_ids:
                errors.append(f"evidence.csv 行 {iid}: item_id 引用"
                              f"不存在的 relation_id {iid}")

    em_rows = _read_csv(run_dir / "entity_meta.csv", "entity_meta.csv", errors)
    if em_rows and ent_rows is not None:
        for row in em_rows:
            eid = row.get("entity_id") or "?"
            if eid not in entity_ids:
                errors.append(f"entity_meta.csv 行 {eid}: 引用不存在的 entity_id {eid}")

    rm_rows = _read_csv(run_dir / "relation_meta.csv", "relation_meta.csv", errors)
    if rm_rows and rel_rows is not None:
        for row in rm_rows:
            rid = row.get("relation_id") or "?"
            if rid not in relation_ids:
                errors.append(f"relation_meta.csv 行 {rid}: 引用不存在的 relation_id {rid}")

    m_rows = _read_csv(run_dir / "mentions.csv", "mentions.csv", errors)
    if m_rows and ent_rows is not None:
        for row in m_rows:
            eid = row.get("entity_id") or "?"
            if eid not in entity_ids:
                errors.append(f"mentions.csv 行 {row.get('mention_id')}: 引用不存在的 entity_id {eid}")

    # 分块/分段溯源旁路表：评分层按每个来源单元的原文判定它是否落在金标窗口内，不按单元 ID。
    # 逐行结构检查只在 Ours-* 严格口径下做，四基线的非严格校验口径不变。
    su_rows: list[dict] | None = None
    unit_ids: set[str] = set()
    su_path = run_dir / "source_units.jsonl"
    if su_path.exists():
        try:
            su_rows = inputs.read_jsonl(su_path)
        except Exception as exc:
            su_rows = []
            errors.append(f"source_units.jsonl: 无法解析（{exc}）")
        for idx, u in enumerate(su_rows, start=1):
            uid = str(u.get("unit_id") or "").strip()
            if not uid or not str(u.get("text") or "").strip():
                if strict_ours:
                    errors.append(f"source_units.jsonl 第 {idx} 行缺 unit_id 或 text")
                continue
            if uid in unit_ids and strict_ours:
                errors.append(f"source_units.jsonl: unit_id 重复：{uid}")
            unit_ids.add(uid)

    # 外部来源可复现快照清册校验
    prov_path = run_dir / "external_provenance.jsonl"
    prov_ids: set[str] = set()
    prov_targets: set[str] = set()
    if prov_path.exists():
        try:
            prov_rows = inputs.read_jsonl(prov_path)
        except Exception as exc:
            prov_rows = []
            errors.append(f"external_provenance.jsonl: 无法解析（{exc}）")
        valid_targets = entity_ids | relation_ids
        for idx, rec in enumerate(prov_rows, start=1):
            missing_p = [k for k in EXTERNAL_PROV_KEYS if not str(rec.get(k) or "").strip()]
            if missing_p:
                errors.append(f"external_provenance.jsonl 第 {idx} 行缺必填键 {', '.join(missing_p)}")
                continue
            pid = str(rec["prov_id"]).strip()
            tid = str(rec["target_id"]).strip()
            if pid in prov_ids:
                errors.append(f"external_provenance.jsonl: prov_id 重复：{pid}")
            prov_ids.add(pid)
            prov_targets.add(tid)
            # 校验码须与引文对得上（协议规定 sha256 为 excerpt_quote 的 UTF-8 哈希），否则该字段
            # 只是占位值。引文带不带首尾空白两种取法都认——代理常对去掉首尾空白的引文取哈希。
            quote = str(rec["excerpt_quote"])
            digests = {hashlib.sha256(q.encode("utf-8")).hexdigest() for q in (quote, quote.strip())}
            if str(rec["sha256"]).strip().lower() not in digests:
                errors.append(
                    f"external_provenance.jsonl 行 {pid}: sha256 与 excerpt_quote 对不上"
                    "（应为 hashlib.sha256(excerpt_quote.encode('utf-8')).hexdigest()）"
                )
            if (ent_rows is not None and rel_rows is not None) and tid not in valid_targets:
                errors.append(
                    f"external_provenance.jsonl 行 {pid}: target_id {tid!r} "
                    "未在 entities.csv 或 relations.csv 声明"
                )

    for tbl_name, id_col, meta_rows in (
        ("entity_meta.csv", "entity_id", em_rows or []),
        ("relation_meta.csv", "relation_id", rm_rows or []),
    ):
        for row in meta_rows:
            pids = _split_ids(row.get("prov_ids"))
            if pids and not prov_path.exists():
                errors.append(f"{tbl_name} 行 {row.get(id_col)}: 引用 prov_ids={pids} 但缺 external_provenance.jsonl")
            else:
                for pid in pids:
                    if pid not in prov_ids:
                        errors.append(
                            f"{tbl_name} 行 {row.get(id_col)}: 引用不存在的 prov_id {pid!r}"
                        )

    em_by_id = {r["entity_id"]: r for r in (em_rows or []) if r.get("entity_id")}
    rm_by_id = {r["relation_id"]: r for r in (rm_rows or []) if r.get("relation_id")}
    ext_eids = {
        r["entity_id"] for r in (ent_rows or [])
        if r.get("entity_id") and (
            _is_external(r.get("origin")) or _is_external(em_by_id.get(r["entity_id"], {}).get("origin"))
        )
    }
    ext_rids = {
        r["relation_id"] for r in (rel_rows or [])
        if r.get("relation_id") and (
            _is_external(r.get("origin")) or _is_external(rm_by_id.get(r["relation_id"], {}).get("origin"))
        )
    }
    if ext_eids or ext_rids:
        unbacked_ext = []
        for eid in sorted(ext_eids):
            pids = _split_ids(em_by_id.get(eid, {}).get("prov_ids"))
            if eid not in prov_targets and not (pids and all(p in prov_ids for p in pids)):
                unbacked_ext.append(f"entity:{eid}")
        for rid in sorted(ext_rids):
            pids = _split_ids(rm_by_id.get(rid, {}).get("prov_ids"))
            if rid not in prov_targets and not (pids and all(p in prov_ids for p in pids)):
                unbacked_ext.append(f"relation:{rid}")
        if unbacked_ext:
            msg = (f"存在未绑定 external_provenance.jsonl 快照的 external 对象"
                   f"（共 {len(unbacked_ext)} 项，示例：{', '.join(unbacked_ext[:5])}）")
            if strict_ours:
                errors.append(msg)
            else:
                warnings.append(msg)

    if strict_ours:
        for req_sidecar, loaded in (
            ("entity_meta.csv", em_rows),
            ("relation_meta.csv", rm_rows),
            ("mentions.csv", m_rows),
        ):
            if loaded is None:
                errors.append(f"{req_sidecar}: Ours-* 严格验收模式下必备")
        if su_rows is None:
            errors.append("source_units.jsonl: Ours-* 严格验收模式下必备"
                          "（评分层按段原文判定窗口归属，不按段 ID）")
        elif not su_rows:
            errors.append("source_units.jsonl: 为空——须登记 S0 切出的每一段（unit_id 与逐字原文 text）")
        else:
            for tbl_name, id_col, col, rows_ in (
                ("entity_meta.csv", "entity_id", "source_units", em_rows or []),
                ("relation_meta.csv", "relation_id", "source_units", rm_rows or []),
                ("mentions.csv", "mention_id", "segment_id", m_rows or []),
            ):
                for row in rows_:
                    missing = [x for x in _split_ids(row.get(col)) if x not in unit_ids]
                    if missing:
                        errors.append(
                            f"{tbl_name} 行 {row.get(id_col)}: {col} 引用了 "
                            f"source_units.jsonl 中不存在的段 {missing}"
                        )
        # 段落锚点是评分层判定窗口归属的依据：书内实体与书内关系一样必须登记，
        # 与 window_scope 的拒评规则同口径（“无证据”消融只免行级证据，不免段落锚点）
        if ent_rows is not None:
            for eid in sorted(entity_ids - ext_eids):
                em = em_by_id.get(eid)
                if em is None:
                    errors.append(f"entity_meta.csv: 书内实体 {eid} 没有行，缺段级溯源 source_units")
                elif not _split_ids(em.get("source_units")):
                    errors.append(f"entity_meta.csv: 书内实体 {eid} 缺少段级溯源 source_units")
        if rel_rows and rm_rows is not None:
            for r in rel_rows:
                rid = r.get("relation_id")
                if not rid or rid in ext_rids:
                    continue
                rm = rm_by_id.get(rid)
                if rm is None or not _split_ids(rm.get("source_units")):
                    errors.append(
                        f"relation_meta.csv: 书内关系 {rid} 缺少原书段级溯源 source_units"
                    )
        if ev_rows and ext_rids:
            leaked_ev = [e.get("item_id") for e in ev_rows if e.get("item_id") in ext_rids]
            if leaked_ev:
                errors.append(
                    f"evidence.csv: 含 origin=external 关系 {leaked_ev[:5]}——"
                    "外部证据应落 external_provenance.jsonl 并由 relation_meta.prov_ids 绑定，"
                    "避免污染书内行号定位率分母"
                )

    cost_path = run_dir / "cost.jsonl"
    if not cost_path.exists():
        errors.append("cost.jsonl: 缺失（runs 布局必备）")
    else:
        try:
            cost_rows = inputs.read_jsonl(cost_path)
        except Exception as exc:
            cost_rows = []
            errors.append(f"cost.jsonl: 无法解析（{exc}）")
        for row in cost_rows:
            where = f"cost.jsonl 行 stage={row.get('stage')!r}"
            if row.get("system") != system:
                errors.append(f"{where}: system={row.get('system')!r} 与目录名 "
                              f"{system!r} 不一致")
            if not row.get("stage"):
                errors.append(f"{where}: 缺 stage（cost.aggregate 行契约）")
            missing = [k for k in NUM if k not in row]
            if missing:
                errors.append(f"{where}: 缺 NUM 键 {', '.join(missing)}")

    return {"errors": errors, "warnings": warnings}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="校验单个 run 目录布局与溯源契约")
    ap.add_argument("run_dir", help="待验 run 目录路径（如 experiments/data/runs/Ours-Full/r1-20261126）")
    ap.add_argument("--strict-ours", action="store_true",
                    help="启用 Ours-* 严格验收门槛（强制旁路表与带原文的段表、书内边段级溯源与外部快照闭合）")
    args = ap.parse_args(argv)
    res = validate(Path(args.run_dir), strict_ours=args.strict_ours)
    for w in res["warnings"]:
        print(f"WARN  {w}")
    for e in res["errors"]:
        print(f"ERROR {e}")
    print(f"runpack validate ({args.run_dir}): errors={len(res['errors'])} warnings={len(res['warnings'])}")
    raise SystemExit(1 if res["errors"] else 0)


if __name__ == "__main__":
    main()
