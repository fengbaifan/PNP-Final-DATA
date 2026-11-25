"""Track B 架构中立原子事实保留率与认识论保真度评分器（spec 2026-11-24 §3.4 Track B）。

参考 MINE (2025) / KGGen 评测范式：
以金标 Schema v3 的原子事实（`statement_kind` ∈ {relational, attribute}）为单位，
在被评系统的窗口子图中提取对应实体的 1-hop 邻域（含节点描述与关联边描述/限定），
评估跨范式系统（GraphRAG / LightRAG 节点描述、Oneshot/Twostage 三元组、Ours-*受控边+属性表）对原书事实的
信息保留率（`entailment` ∈ {0, 0.5, 1}）与认识论保真度（否定/情态/归因是否被压扁或反转）。
当核心实体均未命中系统窗口子图时自动判 0 分，零裁判 API 开销。
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from pydantic import BaseModel, field_validator

from experiments.scoring.judges import extract_json

PROMPT_PATH = Path(__file__).resolve().parents[1] / "configs" / "prompts" / "judge_fact_retention.md"


class FactRetentionVerdict(BaseModel):
    entailment: float
    epistemic_preserved: bool | None = None
    reason: str

    @field_validator("entailment")
    @classmethod
    def _check_entailment(cls, v: float) -> float:
        fv = float(v)
        if fv not in (0.0, 0.5, 1.0):
            raise ValueError(f"entailment 须为 0 / 0.5 / 1，收到: {v!r}")
        return fv


def is_marked_epistemic(stmt: dict) -> bool:
    pol = str(stmt.get("polarity") or "affirmed").strip().lower()
    mod = str(stmt.get("modality") or "factual").strip().lower()
    attr = str(stmt.get("attribution") or "").strip()
    return (pol != "affirmed") or (mod != "factual") or bool(attr)


class FactRetentionMetric:
    name = "fact_retention"

    def __init__(self, judge, prompt_path: Path | str | None = None):
        self.judge = judge
        p = Path(prompt_path) if prompt_path is not None else PROMPT_PATH
        self._tpl = p.read_text(encoding="utf-8")

    def measure(self, statement: dict, subgraph_context: str | None) -> dict:
        marked = is_marked_epistemic(statement)
        if not subgraph_context or not subgraph_context.strip():
            return {
                "metric": self.name,
                "score": 0.0,
                "epistemic_preserved": False if marked else None,
                "auto_zero": True,
                "reason": "核心实体未命中系统子图",
            }
        slots = f"subj={statement.get('subj', '')}, pred={statement.get('pred', '')}, obj={statement.get('obj', '')}"
        quals = statement.get("qualifiers") or "{}"
        if not isinstance(quals, str):
            quals = json.dumps(quals, ensure_ascii=False)
        prompt = (
            self._tpl.replace("{FACT_TEXT}", str(statement.get("quote") or statement.get("text") or ""))
            .replace("{FACT_SLOTS}", slots)
            .replace("{POLARITY}", str(statement.get("polarity") or "affirmed"))
            .replace("{MODALITY}", str(statement.get("modality") or "factual"))
            .replace("{ATTRIBUTION}", str(statement.get("attribution") or ""))
            .replace("{QUALIFIERS}", quals)
            .replace("{SUBGRAPH_CONTEXT}", subgraph_context.strip())
        )
        text, _ = self.judge.chat([{"role": "user", "content": prompt}])
        v = FactRetentionVerdict.model_validate(extract_json(text))
        ep = bool(v.epistemic_preserved) if marked and v.epistemic_preserved is not None else (
            False if marked else None
        )
        return {
            "metric": self.name,
            "score": float(v.entailment),
            "epistemic_preserved": ep,
            "auto_zero": False,
            "reason": v.reason,
        }


def build_statement_subgraph_context(
    statement: dict,
    g2s: dict[str, str],
    sys_entities: dict[str, dict],
    sys_relations: list[dict],
    entity_meta: dict[str, dict] | None = None,
    relation_meta: dict[str, dict] | None = None,
    sys_qualifiers: dict[str, dict] | None = None,
    max_edges_per_node: int = 12,
) -> str | None:
    """提取目标原子事实端点在系统窗口子图中的 1-hop 节点描述与邻接边文本。
    若金标事实的 subj（及关系型事实的 obj）均未映射到系统实体，返回 None（触发零成本 0 分）。"""
    entity_meta = entity_meta or {}
    relation_meta = relation_meta or {}
    sys_qualifiers = sys_qualifiers or {}

    kind = str(statement.get("statement_kind") or "relational").strip()
    matched_sids: list[str] = []
    subj_sid = g2s.get(str(statement.get("subj", "")))
    if subj_sid and subj_sid in sys_entities:
        matched_sids.append(subj_sid)
    if kind == "relational":
        obj_sid = g2s.get(str(statement.get("obj", "")))
        if obj_sid and obj_sid in sys_entities and obj_sid not in matched_sids:
            matched_sids.append(obj_sid)

    if not matched_sids:
        return None

    lines: list[str] = []
    for sid in matched_sids:
        ent = sys_entities[sid]
        meta = entity_meta.get(sid, {})
        desc = str(meta.get("description") or "").strip()
        aliases = str(meta.get("aliases") or "").strip()
        node_line = f"[节点] {sid}: {ent.get('name', '')} (type={ent.get('type', '')})"
        if aliases:
            node_line += f" | aliases={aliases}"
        if desc:
            node_line += f" | desc={desc}"
        lines.append(node_line)

    target_set = set(matched_sids)
    edge_count = 0
    for r in sys_relations:
        s_id, o_id = r.get("subject_id", ""), r.get("object_id", "")
        if s_id not in target_set and o_id not in target_set:
            continue
        rid = r.get("relation_id", "")
        rmeta = relation_meta.get(rid, {})
        s_name = sys_entities.get(s_id, {}).get("name", s_id)
        o_name = sys_entities.get(o_id, {}).get("name", o_id)
        pred = r.get("predicate", "")
        rdesc = str(rmeta.get("description") or "").strip()
        quals = sys_qualifiers.get(rid) or {}
        edge_line = f"[边] {s_name} --[{pred}]--> {o_name}"
        if quals:
            edge_line += f" | qualifiers={json.dumps(quals, ensure_ascii=False)}"
        if rdesc:
            edge_line += f" | desc={rdesc}"
        lines.append(edge_line)
        edge_count += 1
        if edge_count >= max_edges_per_node * len(matched_sids):
            break

    return "\n".join(lines)


def score_fact_retention(
    statements: list[dict],
    systems_subgraphs: dict[str, dict],
    judges: list,
    out_dir: Path | str,
    dispute_gap: float = 0.5,
) -> dict:
    """对多系统批量运行 Track B 原子事实保留率与认识论保真度双裁判评分。

    `systems_subgraphs[system]` 结构：
      {"g2s": dict, "entities": dict, "relations": list,
       "entity_meta"?: dict, "relation_meta"?: dict, "qualifiers"?: dict}
    `judges` 元素需提供 `.name` 与 `.fact_retention_metric`（或本身具 `.chat`）。
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    eval_stmts = [
        s for s in statements
        if str(s.get("statement_kind") or "relational") in ("relational", "attribute")
    ]

    metrics_by_judge = []
    for j in judges:
        m = getattr(j, "fact_retention_metric", None)
        if m is None:
            m = FactRetentionMetric(getattr(j, "judge_llm", j))
        metrics_by_judge.append((getattr(j, "name", "judge"), m, j))

    judg_rows: list[dict] = []
    for sys_name, sg in sorted(systems_subgraphs.items()):
        for idx, stmt in enumerate(eval_stmts):
            sid = str(stmt.get("statement_id") or stmt.get("id") or f"stmt_{idx}")
            ctx = build_statement_subgraph_context(
                stmt,
                g2s=sg.get("g2s", {}),
                sys_entities=sg.get("entities", {}),
                sys_relations=sg.get("relations", []),
                entity_meta=sg.get("entity_meta"),
                relation_meta=sg.get("relation_meta"),
                sys_qualifiers=sg.get("qualifiers"),
            )
            for jname, metric, _ in metrics_by_judge:
                res = metric.measure(stmt, ctx)
                judg_rows.append({
                    "judge": jname,
                    "system": sys_name,
                    "statement_id": sid,
                    "score": res["score"],
                    "epistemic_preserved": res["epistemic_preserved"],
                    "auto_zero": res["auto_zero"],
                    "reason": res["reason"],
                })

    # 分歧队列
    grouped: dict[tuple[str, str], list[dict]] = {}
    for r in judg_rows:
        grouped.setdefault((r["system"], r["statement_id"]), []).append(r)

    disputes: list[dict] = []
    for (sys_name, sid), rows in sorted(grouped.items()):
        if len(rows) < 2:
            continue
        s0, s1 = float(rows[0]["score"]), float(rows[1]["score"])
        e0, e1 = rows[0]["epistemic_preserved"], rows[1]["epistemic_preserved"]
        gap = abs(s0 - s1)
        ep_conflict = (e0 is not None and e1 is not None and bool(e0) != bool(e1))
        if gap > dispute_gap or ({s0, s1} == {0.0, 1.0}) or ep_conflict:
            disputes.append({
                "judge_a": rows[0]["judge"],
                "judge_b": rows[1]["judge"],
                "system": sys_name,
                "statement_id": sid,
                "score_a": s0,
                "score_b": s1,
                "epistemic_a": e0,
                "epistemic_b": e1,
                "gap": round(gap, 4),
            })

    with open(out / "fact-disputes.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=["judge_a", "judge_b", "system", "statement_id",
                        "score_a", "score_b", "epistemic_a", "epistemic_b", "gap"],
        )
        w.writeheader()
        w.writerows(disputes)

    (out / "fact-judgements.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in judg_rows),
        encoding="utf-8",
    )

    cost_rows: list[dict] = []
    for _, _, j in metrics_by_judge:
        cost_rows.extend(getattr(j, "cost_sink", []) or [])
    (out / "judge-cost.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in cost_rows),
        encoding="utf-8",
    )

    summary: dict[str, dict] = {}
    for sys_name in sorted(systems_subgraphs):
        s_rows = [r for r in judg_rows if r["system"] == sys_name]
        # 按 statement_id 取双裁判均值
        by_stmt: dict[str, list[dict]] = {}
        for r in s_rows:
            by_stmt.setdefault(r["statement_id"], []).append(r)
        stmt_scores = [
            sum(float(x["score"]) for x in rs) / len(rs)
            for rs in by_stmt.values()
        ]
        ep_scores = [
            sum(1.0 if x["epistemic_preserved"] else 0.0 for x in rs) / len(rs)
            for rs in by_stmt.values()
            if any(x["epistemic_preserved"] is not None for x in rs)
        ]
        auto_zeros = sum(1 for rs in by_stmt.values() if all(x["auto_zero"] for x in rs))
        summary[sys_name] = {
            "n_statements": len(by_stmt),
            "fact_retention_rate": (sum(stmt_scores) / len(stmt_scores)) if stmt_scores else 0.0,
            "n_epistemic_marked": len(ep_scores),
            "epistemic_fidelity_rate": (sum(ep_scores) / len(ep_scores)) if ep_scores else None,
            "auto_zero_statements": auto_zeros,
            "disputes": sum(1 for d in disputes if d["system"] == sys_name),
        }

    (out / "fact-retention-summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary
