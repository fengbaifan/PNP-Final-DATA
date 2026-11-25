"""S-* 代理运行产物的打包校验（协议见 experiments/protocols/agent-runs.md）。

validate(run_dir) 检查 data/runs/<system>/<run_id>/ 布局的可打包性：errors 即
Phase 0b 打包阻断，warnings 不阻断。与指标层的分工：

- 关系端点未在 entities.csv 声明 → 仅 warnings。幻觉端点的最终裁决属
  rule_layer 的 hallucinated_endpoint_rate（grounded = 金标实体 ∪ run 自声明
  实体，B0/B1 幽灵口径同源），打包期不替指标层执法，只提示。
- qualifiers/evidence 引用不存在的 relation_id → errors：结构性损坏（行无法
  归属），与幻觉不同属打包阻断。

evidence.csv 的裁决口径（以 tests/test_exp_runpack.py 为准）：缺失对一切系统名
仅记一次 warning（协议上除 S-NoEvidence 外应提供；S−Evidence 消融的目录名约定
为 S-NoEvidence，避免 "S- 前缀但 evidence 必缺" 的特判），存在时校验其 item_id
引用（runs 布局外键列同 runners/common.write_run_dir）。

cost 行的 system 必须等于 run 目录的父目录名（与 rule_layer.score_run 内 cost
守卫同口径，此处提前到打包期拦截）；stage 与五个 NUM 键必备——严于
cost.aggregate（后者缺键计 0）。复用 inputs.read_csv_rows/read_jsonl，
消息含文件名与行内 id（实体/关系 id、stage 等）便于定位。
"""
from __future__ import annotations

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


def validate(run_dir: Path) -> dict[str, list[str]]:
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
                continue  # 缺 id 已在 _read_csv 记 errors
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
        # 端点未声明：仅警告（幻觉指标职责，见模块 docstring 与 B0/B1 口径）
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
    # relations.csv 缺失时不做引用误报；坏（不可解析）时仍会发出冗余引用错误
    # ——parse 错误本身已阻断打包，冗余无害（不用真值守卫：空 relations 会被放过）。
    if qual_rows and rel_rows is not None:
        for row in qual_rows:
            rid = row.get("relation_id") or "?"
            if rid not in relation_ids:
                errors.append(f"qualifiers.csv 行 {rid}/{row.get('qual_key')}: "
                              f"引用不存在的 relation_id {rid}")

    ev_path = run_dir / "evidence.csv"
    ev_rows = _read_csv(ev_path, "evidence.csv", errors)
    if ev_rows is None:
        warnings.append("evidence.csv: 缺失（协议第 3 条：除 S-NoEvidence 外"
                        "应提供；此处仅提示，不阻断）")
    elif rel_rows is not None:  # 守卫口径同上（缺失不误报；坏文件冗余无害）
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
