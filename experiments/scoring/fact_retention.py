"""事实保留评分（架构中立的原子事实保留率与认识论保真率）评分器（spec 2026-11-24 §3.4，规格里称 Track B）。

参考 MINE (2025) / KGGen 评测范式：
以金标的原子断言（`kind` 为 relation 或 attribute）为单位，
在参评系统的窗口子图中提取对应实体的 1-hop 邻域（含节点描述与关联边描述/限定），
评估跨范式系统（GraphRAG / LightRAG 节点描述、Onestep/Twostage 三元组、Ours-*受控边+属性表）对原书事实的
信息保留率（`entailment` ∈ {0, 0.5, 1}）与认识论保真率（否定/情态/归因是否被压扁或反转）。
全部断言都评，包括原文否定的、未实现的设想与转述：专门看系统有没有保住这些标记。
金标实体是跨页的簇，可以跨章，所以每条断言用它所在章的配对（`pairs_for_statement`）把端点映射到系统实体。
当核心实体均未命中系统窗口子图时自动判 0 分，零裁判 API 开销。
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
from pathlib import Path

from pydantic import BaseModel, field_validator

from experiments.expkit.gold import is_marked_epistemic, plain_modality
from experiments.expkit.text_windows import chapter_of
from experiments.scoring.judges import extract_json

PROMPT_PATH = Path(__file__).resolve().parents[1] / "configs" / "prompts" / "judge_fact_retention.md"
_TOKEN_RE = re.compile(r"[0-9A-Za-z\u00C0-\u024F\u4e00-\u9fff]{3,}")


class FactRetentionVerdict(BaseModel):
    entailment: float
    fact_present: bool | None = None
    epistemic_preserved: bool | None = None
    reason: str

    @field_validator("entailment")
    @classmethod
    def _check_entailment(cls, v: float) -> float:
        fv = float(v)
        if fv not in (0.0, 0.5, 1.0):
            raise ValueError(f"entailment 须为 0 / 0.5 / 1，收到: {v!r}")
        return fv


def pairs_for_statement(g2s_by_chapter: dict, statement: dict) -> dict[str, str]:
    """一条断言所在章的配对（金标实体编号 → 系统实体编号）。只有一组（键是 None）时就用那一组。"""
    if None in g2s_by_chapter or not statement.get("id"):
        return g2s_by_chapter.get(None, {})
    page = str(statement["id"]).split(":")[0]
    return g2s_by_chapter.get(chapter_of(page) if re.fullmatch(r"c\d+-\d+", page) else None, {})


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
                "fact_present": False,
                "epistemic_preserved": False if marked else None,
                "auto_zero": True,
                "reason": "核心实体未命中系统子图",
            }
        relation = statement.get("kind") == "relation"
        subject = statement.get("_subject_name") or str(statement.get("subject", ""))
        object_ = (statement.get("_object_name") if relation else None) or str(statement.get("object", ""))
        slots = f"subj={subject}, pred={statement.get('predicate', '')}, obj={object_}"
        qualifiers = statement.get("qualifiers") or {}
        prompt = (
            self._tpl.replace("{FACT_TEXT}", str(statement.get("evidence", {}).get("quote") or ""))
            .replace("{FACT_SLOTS}", slots)
            .replace("{POLARITY}", str(qualifiers.get("polarity") or "affirmed"))
            .replace("{MODALITY}", plain_modality(qualifiers.get("modality")))
            .replace("{ATTRIBUTION}", str(qualifiers.get("attribution") or ""))
            .replace("{QUALIFIERS}", json.dumps(qualifiers, ensure_ascii=False))
            .replace("{SUBGRAPH_CONTEXT}", subgraph_context.strip())
        )
        text, _ = self.judge.chat([{"role": "user", "content": prompt}])
        v = FactRetentionVerdict.model_validate(extract_json(text))
        ent = float(v.entailment)
        present = bool(v.fact_present) if v.fact_present is not None else (ent > 0.0)
        ep = bool(v.epistemic_preserved) if marked and v.epistemic_preserved is not None else (
            False if marked else None
        )
        return {
            "metric": self.name,
            "score": ent,
            "fact_present": present,
            "epistemic_preserved": ep,
            "auto_zero": False,
            "reason": v.reason,
        }


def _content_tokens(text: str) -> set[str]:
    return {m.group(0).casefold() for m in _TOKEN_RE.finditer(str(text or ""))}


def statement_neighborhood(
    statement: dict,
    g2s: dict[str, str],
    sys_entities: dict[str, dict],
    sys_relations: list[dict],
    entity_meta: dict[str, dict] | None = None,
    relation_meta: dict[str, dict] | None = None,
    *,
    include_descriptions: bool = True,
) -> dict | None:
    """一条原子事实的端点在系统窗口子图中的 1-hop 邻域，扫描一遍系统关系得到；端点都没配上时返回 None。

    返回的邻域里有节点行、直连边（已按 SHA-256 键排序）和各目标节点的单端关联边候选。候选已排好序，
    所以按不同的单端边上限取上下文只是取前几条（见 `render_statement_context`），不必每个上限再扫一遍。

    排序规则（M5 相关性与确定性选边：消除 CSV 文件顺序截断对高产出系统的负向偏差，且不使用受控词表防契约偏见）：
    优先保留另一端实体名或边文本与原书断言的证据引文共享实词 token 的边，再按确定性 SHA-256 键排序
    （与输入文件行序无关）。
    """
    entity_meta = entity_meta or {}
    relation_meta = relation_meta or {}

    kind = str(statement.get("kind") or "relation").strip()
    matched_sids: list[str] = []
    subj_sid = g2s.get(str(statement.get("subject", "")))
    if subj_sid and subj_sid in sys_entities:
        matched_sids.append(subj_sid)
    if kind == "relation":
        obj_sid = g2s.get(str(statement.get("object", "")))
        if obj_sid and obj_sid in sys_entities and obj_sid not in matched_sids:
            matched_sids.append(obj_sid)
    if not matched_sids:
        return None

    node_lines: list[str] = []
    for sid in matched_sids:
        ent = sys_entities[sid]
        meta = entity_meta.get(sid, {})
        desc = str(meta.get("description") or "").strip() if include_descriptions else ""
        aliases = str(meta.get("aliases") or "").strip()
        node_line = f"[节点] {sid}: {ent.get('name', '')} (type={ent.get('type', '')})"
        if aliases:
            node_line += f" | aliases={aliases}"
        if desc:
            node_line += f" | desc={desc}"
        node_lines.append(node_line)

    target_set = set(matched_sids)
    stmt_tokens = _content_tokens(
        f"{statement.get('evidence', {}).get('quote') or ''} {statement.get('object') or ''}"
    )

    direct_rels: list[tuple[str, dict]] = []
    per_node_cands: dict[str, list[tuple[int, str, dict]]] = {sid: [] for sid in matched_sids}
    incident_total = 0

    for r in sys_relations:
        s_id, o_id = r.get("subject_id", ""), r.get("object_id", "")
        in_s, in_o = (s_id in target_set), (o_id in target_set)
        if not in_s and not in_o:
            continue
        incident_total += 1
        rid = str(r.get("relation_id", ""))
        s_name = str(sys_entities.get(s_id, {}).get("name", s_id))
        o_name = str(sys_entities.get(o_id, {}).get("name", o_id))
        pred = str(r.get("predicate", ""))
        tie_hash = hashlib.sha256(f"{s_name}|{pred}|{o_name}|{rid}".encode("utf-8")).hexdigest()
        if in_s and in_o:
            direct_rels.append((tie_hash, r))
        else:
            anchor = s_id if in_s else o_id
            peer_name = o_name if in_s else s_name
            rdesc = str(relation_meta.get(rid, {}).get("description") or "") if include_descriptions else ""
            cand_tokens = _content_tokens(f"{peer_name} {pred} {rdesc}")
            overlap = len(stmt_tokens & cand_tokens) if stmt_tokens else 0
            per_node_cands[anchor].append((-overlap, tie_hash, r))

    direct_rels.sort(key=lambda x: x[0])
    return {
        "nodes": matched_sids,
        "node_lines": node_lines,
        "direct": [r for _, r in direct_rels],
        "ranked": {sid: [r for _, _, r in sorted(per_node_cands[sid], key=lambda x: (x[0], x[1]))]
                   for sid in matched_sids},
        "incident_total": incident_total,
    }


def render_statement_context(
    neighborhood: dict | None,
    max_edges_per_node: int,
    sys_entities: dict[str, dict],
    relation_meta: dict[str, dict] | None = None,
    sys_qualifiers: dict[str, dict] | None = None,
    *,
    include_descriptions: bool = True,
    stats_out: dict | None = None,
) -> str | None:
    """把邻域渲染成给裁判看的上下文文本；`neighborhood` 为 None（端点都没配上）时返回 None。

    选边：两端都在目标集合里的直连边 100% 保底保留，绝不截断；单端关联边按目标节点各自独立配额
    （`max_edges_per_node`）从排好序的候选里取前几条。
    """
    relation_meta = relation_meta or {}
    sys_qualifiers = sys_qualifiers or {}
    if neighborhood is None:
        if stats_out is not None:
            stats_out.update(direct_edges=0, selected_edges=0, total_incident_edges=0, truncated_edges=0)
        return None

    chosen_rels: list[dict] = list(neighborhood["direct"])
    chosen_keys: set[int] = {id(r) for r in chosen_rels}
    if max_edges_per_node > 0:
        for sid in neighborhood["nodes"]:
            taken = 0
            for r in neighborhood["ranked"][sid]:
                if id(r) in chosen_keys:
                    continue
                chosen_rels.append(r)
                chosen_keys.add(id(r))
                taken += 1
                if taken >= max_edges_per_node:
                    break

    lines: list[str] = list(neighborhood["node_lines"])
    for r in chosen_rels:
        s_id, o_id = r.get("subject_id", ""), r.get("object_id", "")
        rid = r.get("relation_id", "")
        rmeta = relation_meta.get(rid, {})
        s_name = sys_entities.get(s_id, {}).get("name", s_id)
        o_name = sys_entities.get(o_id, {}).get("name", o_id)
        pred = r.get("predicate", "")
        rdesc = str(rmeta.get("description") or "").strip() if include_descriptions else ""
        quals = sys_qualifiers.get(rid) or {}
        edge_line = f"[边] {s_name} --[{pred}]--> {o_name}"
        if quals:
            edge_line += f" | qualifiers={json.dumps(quals, ensure_ascii=False)}"
        if rdesc:
            edge_line += f" | desc={rdesc}"
        lines.append(edge_line)

    if stats_out is not None:
        stats_out.update(
            direct_edges=len(neighborhood["direct"]),
            selected_edges=len(chosen_rels),
            total_incident_edges=neighborhood["incident_total"],
            truncated_edges=max(0, neighborhood["incident_total"] - len(chosen_rels)),
        )
    return "\n".join(lines)


def _aggregate_verdict_rows(rows: list[dict]) -> dict:
    """对单裁判或聚合后的逐断言结果汇总事实保留率、带标记事实保留率与条件认识论保真率（M4）。"""
    n_stmt = len(rows)
    fact_rate = (sum(float(r["score"]) for r in rows) / n_stmt) if n_stmt else 0.0
    marked_rows = [r for r in rows if r.get("epistemic_preserved") is not None]
    n_marked = len(marked_rows)
    # M4 拆分：带标记事实在子图中被提及/触达（fact_present=True 或 score>0）的子集 vs 完全沉默漏抽
    present_marked = [
        r for r in marked_rows
        if bool(r.get("fact_present")) or float(r.get("score", 0.0)) > 0.0
    ]
    n_marked_present = len(present_marked)
    marked_retention = (n_marked_present / n_marked) if n_marked else None
    cond_ep_fidelity = (
        sum(float(r["epistemic_val"]) for r in present_marked) / n_marked_present
        if n_marked_present else None
    )
    e2e_ep_fidelity = (
        sum(float(r["epistemic_val"]) for r in marked_rows) / n_marked
        if n_marked else None
    )
    by_kind: dict[str, dict] = {}
    for kname in ("relation", "attribute"):
        k_rows = [r for r in rows if r.get("kind") == kname]
        if k_rows:
            by_kind[kname] = {
                "n_statements": len(k_rows),
                "fact_retention_rate": sum(float(r["score"]) for r in k_rows) / len(k_rows),
            }
    return {
        "n_statements": n_stmt,
        "fact_retention_rate": fact_rate,
        "by_kind": by_kind,
        "n_epistemic_marked": n_marked,
        "n_epistemic_present": n_marked_present,
        "marked_fact_retention_rate": marked_retention,
        "conditional_epistemic_fidelity_rate": cond_ep_fidelity,
        "epistemic_fidelity_rate": e2e_ep_fidelity,
    }


def score_fact_retention(
    statements: list[dict],
    systems_subgraphs: dict[str, dict],
    judges: list,
    out_dir: Path | str,
    *,
    dispute_gap: float,
    max_edges_per_node: int = 12,
    include_descriptions: bool = True,
    resolved_disputes: dict[tuple[str, str], dict] | None = None,
    names: dict[str, str] | None = None,
    summary_filename: str = "fact-retention-summary.json",
    _verdict_cache: dict[tuple[str, str, str | None], dict] | None = None,
) -> dict:
    """对多系统批量运行事实保留评分（原子事实保留率与认识论保真率）的双裁判评分。

    - M3：支持 `include_descriptions=False`（纯结构版主表 a）与 `True`（含描述完整版上限参照 b），
      双跑时通过 `_verdict_cache` 对上下文无变化的条目零成本复用判分；
    - M4：同时输出带标记事实保留率 `marked_fact_retention_rate`、条件认识论保真率
      `conditional_epistemic_fidelity_rate`（仅在已触达子集上评估未扭曲率，不把沉默当扭曲）
      及端到端 `epistemic_fidelity_rate`；
    - M5：邻域选边保底直连边并记录 `truncated_statements` 与边上限 `8/12/24` 上下文不变比例；
    - M7：输出 `by_judge` 分裁判独立得分，支持传入人工裁决 `resolved_disputes` 消除 0/1 静默折中。
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    resolved_disputes = resolved_disputes or {}

    # 全部断言都评；给裁判看的主语、宾语用金标实体的名称，不用编号
    names = names or {}
    eval_stmts = [{
        **s, "_subject_name": names.get(s["subject"], s["subject"]),
        "_object_name": names.get(s["object"], s["object"]) if s["kind"] == "relation" else s["object"],
    } for s in statements]
    stmt_kind_by_id = {str(s["id"]): str(s["kind"]) for s in eval_stmts}

    metrics_by_judge = []
    for j in judges:
        m = getattr(j, "fact_retention_metric", None)
        if m is None:
            m = FactRetentionMetric(getattr(j, "judge_llm", j))
        metrics_by_judge.append((getattr(j, "name", "judge"), m, j))

    judg_rows: list[dict] = []
    trunc_stats_by_sys: dict[str, dict] = {}
    cache_reused_by_sys: dict[str, int] = {}
    for sys_name, sg in sorted(systems_subgraphs.items()):
        truncated_stmts = 0
        cap_unchanged_8_24 = 0
        sys_reused = 0
        def render(neighborhood: dict | None, cap: int, stats_out: dict | None = None) -> str | None:
            return render_statement_context(
                neighborhood, cap, sg.get("entities", {}), sg.get("relation_meta"), sg.get("qualifiers"),
                include_descriptions=include_descriptions, stats_out=stats_out,
            )

        for idx, stmt in enumerate(eval_stmts):
            sid = str(stmt["id"])
            st_meta: dict = {}
            # 邻域只扫一遍；正式评分用 max_edges_per_node，8 与 24 两个上限只用来报“上限不变率”
            neighborhood = statement_neighborhood(
                stmt, pairs_for_statement(sg.get("g2s", {}), stmt), sg.get("entities", {}), sg.get("relations", []),
                sg.get("entity_meta"), sg.get("relation_meta"), include_descriptions=include_descriptions,
            )
            ctx = render(neighborhood, max_edges_per_node, st_meta)
            if st_meta.get("truncated_edges", 0) > 0:
                truncated_stmts += 1
            if all(render(neighborhood, cap) == ctx for cap in sorted({8, 24} - {max_edges_per_node})):
                cap_unchanged_8_24 += 1

            for jname, metric, _ in metrics_by_judge:
                ckey = (jname, sid, ctx)
                if _verdict_cache is not None and ckey in _verdict_cache:
                    res = _verdict_cache[ckey]
                    sys_reused += 1
                else:
                    res = metric.measure(stmt, ctx)
                    if _verdict_cache is not None:
                        _verdict_cache[ckey] = res
                judg_rows.append({
                    "judge": jname,
                    "system": sys_name,
                    "statement_id": sid,
                    "kind": stmt_kind_by_id[sid],
                    "score": res["score"],
                    "fact_present": res.get("fact_present", float(res["score"]) > 0.0),
                    "epistemic_preserved": res["epistemic_preserved"],
                    "auto_zero": res["auto_zero"],
                    "reason": res["reason"],
                })
        cache_reused_by_sys[sys_name] = sys_reused
        trunc_stats_by_sys[sys_name] = {
            "max_edges_per_node": max_edges_per_node,
            "include_descriptions": include_descriptions,
            "truncated_statements": truncated_stmts,
            "cap_8_12_24_identical_context_rate": (
                cap_unchanged_8_24 / len(eval_stmts) if eval_stmts else 1.0
            ),
        }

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
                "human_score": "",
                "human_epistemic": "",
            })

    with open(out / "fact-disputes.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=["judge_a", "judge_b", "system", "statement_id",
                        "score_a", "score_b", "epistemic_a", "epistemic_b", "gap",
                        "human_score", "human_epistemic"],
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

    dispute_keys = {(d["system"], d["statement_id"]) for d in disputes}
    summary: dict[str, dict] = {}
    for sys_name in sorted(systems_subgraphs):
        s_rows = [r for r in judg_rows if r["system"] == sys_name]
        by_stmt: dict[str, list[dict]] = {}
        for r in s_rows:
            by_stmt.setdefault(r["statement_id"], []).append(r)

        merged_stmt_rows: list[dict] = []
        unresolved_n = 0
        for sid, rs in by_stmt.items():
            human = resolved_disputes.get((sys_name, sid))
            has_ep = any(x["epistemic_preserved"] is not None for x in rs)
            if human is not None and human.get("score") is not None:
                sc = float(human["score"])
                fp = sc > 0.0 or any(bool(x.get("fact_present")) for x in rs)
                ep_val = (
                    (1.0 if human["epistemic"] else 0.0)
                    if (has_ep and human.get("epistemic") is not None)
                    else (
                        sum(1.0 if x["epistemic_preserved"] else 0.0 for x in rs) / len(rs)
                        if has_ep else None
                    )
                )
            else:
                if (sys_name, sid) in dispute_keys:
                    unresolved_n += 1
                sc = sum(float(x["score"]) for x in rs) / len(rs)
                fp = any(bool(x.get("fact_present")) for x in rs) or sc > 0.0
                ep_val = (
                    sum(1.0 if x["epistemic_preserved"] else 0.0 for x in rs) / len(rs)
                    if has_ep else None
                )
            merged_stmt_rows.append({
                "statement_id": sid,
                "kind": stmt_kind_by_id[sid],
                "score": sc,
                "fact_present": fp,
                "epistemic_preserved": ep_val,
                "epistemic_val": ep_val,
            })

        agg_blk = _aggregate_verdict_rows(merged_stmt_rows)
        by_judge_blk: dict[str, dict] = {}
        for jname, _, _ in metrics_by_judge:
            j_rows = [
                {
                    "statement_id": r["statement_id"],
                    "kind": r["kind"],
                    "score": float(r["score"]),
                    "fact_present": bool(r.get("fact_present")) or float(r["score"]) > 0.0,
                    "epistemic_preserved": r["epistemic_preserved"],
                    "epistemic_val": (1.0 if r["epistemic_preserved"] else 0.0)
                    if r["epistemic_preserved"] is not None else None,
                }
                for r in s_rows if r["judge"] == jname
            ]
            by_judge_blk[jname] = _aggregate_verdict_rows(j_rows)

        auto_zeros = sum(1 for rs in by_stmt.values() if all(x["auto_zero"] for x in rs))
        summary[sys_name] = {
            **agg_blk,
            "include_descriptions": include_descriptions,
            "auto_zero_statements": auto_zeros,
            "disputes": sum(1 for d in disputes if d["system"] == sys_name),
            "unresolved_disputes": unresolved_n,
            "cache_reused_calls": cache_reused_by_sys.get(sys_name, 0),
            "by_judge": by_judge_blk,
            "neighborhood_truncation": trunc_stats_by_sys.get(sys_name, {}),
        }

    (out / summary_filename).write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return summary


def score_fact_retention_dual(
    statements: list[dict],
    systems_subgraphs: dict[str, dict],
    judges: list,
    out_dir: Path | str,
    *,
    dispute_gap: float,
    max_edges_per_node: int = 12,
    resolved_disputes: dict[tuple[str, str], dict] | None = None,
    names: dict[str, str] | None = None,
) -> dict:
    """M3 双版对照评分：同时产出 (a) 纯结构版（禁用节点/边描述，主表）与 (b) 完整版（上限参照）。

    对无描述字段的系统（Onestep / Twostage / SingleShot-Contract）及无描述节点，`_verdict_cache`
    自动实现 100% 判分复用，零额外裁判 API 调用开销。
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cache: dict[tuple[str, str, str | None], dict] = {}
    struct_dir = out / "structure_only"
    struct_summary = score_fact_retention(
        statements,
        systems_subgraphs,
        judges,
        struct_dir,
        dispute_gap=dispute_gap,
        max_edges_per_node=max_edges_per_node,
        include_descriptions=False,
        resolved_disputes=resolved_disputes,
        names=names,
        summary_filename="fact-retention-structure-only.json",
        _verdict_cache=cache,
    )
    (out / "fact-retention-structure-only.json").write_text(
        (struct_dir / "fact-retention-structure-only.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    full_summary = score_fact_retention(
        statements,
        systems_subgraphs,
        judges,
        out,
        dispute_gap=dispute_gap,
        max_edges_per_node=max_edges_per_node,
        include_descriptions=True,
        resolved_disputes=resolved_disputes,
        names=names,
        summary_filename="fact-retention-full.json",
        _verdict_cache=cache,
    )
    combined: dict[str, dict] = {}
    for sys_name in sorted(systems_subgraphs):
        st_blk = struct_summary[sys_name]
        fl_blk = full_summary[sys_name]
        combined[sys_name] = {
            **st_blk,
            "primary_mode": "structure_only",
            "structure_only": st_blk,
            "full_subgraph": fl_blk,
            "description_gain": round(
                float(fl_blk["fact_retention_rate"]) - float(st_blk["fact_retention_rate"]), 6
            ),
        }
    (out / "fact-retention-summary.json").write_text(
        json.dumps(combined, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return combined


def main(argv: list[str] | None = None) -> None:
    import argparse
    from experiments.expkit import run_bundle
    from experiments.expkit.eval import window_scope
    from experiments.expkit.gold import load_gold
    from experiments.expkit.match import match_table
    from experiments.expkit.match.match_table import load_matches
    from experiments.scoring import judge_layer

    ap = argparse.ArgumentParser(description="E1 事实保留评分（原子事实保留率与认识论保真率）CLI")
    ap.add_argument("--runs", required=True, help="运行根目录（如 experiments/data/runs）")
    ap.add_argument("--gold", required=True, help="金标目录（entities.jsonl、statements.jsonl 与 entity_matches.csv）")
    ap.add_argument("--windows", default=None, help="窗口目录（启用纯书内窗口子图投影；逐章取配对）")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--judges", default=None, help="可选：逗号分隔裁判角色；不传则用 --config 里的 judges")
    ap.add_argument("--models", default="experiments/configs/models.json")
    ap.add_argument("--config", default=judge_layer.DEFAULT_JUDGES_CONFIG,
                    help="裁判层配置（裁判名单、指标阈值、分歧间隔）")
    ap.add_argument("--systems", default=None, help="可选：逗号分隔参评系统过滤")
    ap.add_argument("--tracks", default=None, help="可选：逗号分隔模型轨过滤（如 deepseek,glm）")
    ap.add_argument("--limit", type=int, default=None, help="Debug 开关：仅评测前 N 条断言，快速调优排查")
    ap.add_argument("--no-cache", action="store_true", help="禁用裁判调用的 SQLite 断点续跑缓存")
    ap.add_argument("--max-edges-per-node", type=int, default=12, help="每目标节点单端关联边上限（默认 12，直连边不截断）")
    ap.add_argument("--context-mode", choices=["full", "structure-only", "both"], default="full",
                    help="M3 子图上下文模式：structure-only（仅结构版主表 a）、full（含描述完整版 b）、both（双版同出且无描述条目零成本复用判分）")
    ap.add_argument("--resolved-disputes", default=None, help="可选：已人工填妥 human_score 的 fact-disputes.csv")
    args = ap.parse_args(argv)

    gold_dir = Path(args.gold)
    gold = load_gold(gold_dir)
    stmts = list(gold.statements)
    if args.limit is not None and args.limit > 0:
        stmts = stmts[: args.limit]
    names = {entity["id"]: entity["name"] for entity in gold.entities}
    matches = load_matches(gold_dir)
    if not matches and not (gold_dir / "entity_matches.csv").exists():
        raise FileNotFoundError(f"核心文件缺失：{gold_dir / 'entity_matches.csv'}")

    resolved_map: dict[tuple[str, str], dict] = {}
    if args.resolved_disputes and Path(args.resolved_disputes).is_file():
        for drow in inputs.read_csv_rows(Path(args.resolved_disputes)):
            hs = str(drow.get("human_score") or "").strip()
            he = str(drow.get("human_epistemic") or "").strip().lower()
            if hs:
                ep_bool = (True if he in ("true", "1", "yes") else (False if he in ("false", "0", "no") else None))
                resolved_map[(drow["system"], drow["statement_id"])] = {
                    "score": float(hs),
                    "epistemic": ep_bool,
                }

    sys_filter = {x.strip() for x in args.systems.split(",") if x.strip()} if args.systems else None
    trk_filter = {x.strip() for x in args.tracks.split(",") if x.strip()} if args.tracks else None
    runs_root = Path(args.runs)
    run_refs, multi_track = run_bundle.iter_e1_runs(
        runs_root, systems=sys_filter, tracks=trk_filter, strict_rounds=False
    )
    if not run_refs:
        raise ValueError(
            f"在 {runs_root} 下未找到任何有效运行轮次（entities.csv）；请检查目录层级或 --systems/--tracks 过滤条件"
        )
    subgraphs: dict[str, dict] = {}
    for ref in run_refs:
        rdir = ref.run_dir
        b = run_bundle.load_run_bundle(rdir)   # 限定表重复键、文件读不动，在打开运行产物时报错
        # 金标实体可以跨章：带了窗口目录就逐章取配对，每条断言用它所在章的那一份；否则只有一组
        if args.windows:
            g2s_by_chapter: dict = {}
            for chapter in gold.chapters:
                proj_ch = window_scope.project_run_to_window(rdir, args.windows, chapters=(chapter,))
                pairs_ch = match_table.confirmed_pairs_for_run(
                    matches, ref.system, ref.run_id, proj_ch["entities"], track=ref.track,
                    gold_entities={entity["id"] for entity in gold.entities_in(chapter)},
                    chapter=chapter, allow_empty_landed=True)
                g2s_by_chapter[chapter] = {m["gold_id"]: m["sys_id"] for m in pairs_ch}
            proj = window_scope.project_run_to_window(rdir, args.windows)
            if proj["entities"] and not any(g2s_by_chapter.values()):
                # 这一轮没有已确认配对落进评测范围：按单组口径再取一次，让取配对的函数照常拒评并点名轮次
                match_table.confirmed_pairs_for_run(
                    matches, ref.system, ref.run_id, proj["entities"], track=ref.track,
                    gold_entities={entity["id"] for entity in gold.entities})
        else:
            proj = window_scope.filter_book_run(rdir)
            pairs = match_table.confirmed_pairs_for_run(
                matches, ref.system, ref.run_id, proj["entities"], track=ref.track)
            g2s_by_chapter = {None: {m["gold_id"]: m["sys_id"] for m in pairs}}
        subgraphs[ref.round_key(multi_track)] = {
            "g2s": g2s_by_chapter,
            "entities": proj["entities"],
            "relations": proj["relations"],
            "entity_meta": proj["entity_meta"],
            "relation_meta": proj["relation_meta"],
            "qualifiers": b.qualifiers,
        }

    cfg = judge_layer.load_judges_config(args.config)
    judges = []
    for jname in ([n.strip() for n in args.judges.split(",") if n.strip()]
                  if args.judges else cfg["judges"]):
        rt = judge_layer.JudgeRuntime.build(name=jname, models_path=args.models,
                                            thresholds=cfg["thresholds"])
        if not args.no_cache and getattr(rt, "judge_llm", None) is not None:
            from experiments.expkit.runtime import cache as cache_mod
            rt.judge_llm.client = cache_mod.wrap_client(
                rt.judge_llm.client, namespace=f"judge:fact_retention:{jname}"
            )
        judges.append(rt)
    if args.context_mode == "both":
        score_fact_retention_dual(
            stmts, subgraphs, judges, args.out,
            dispute_gap=cfg["dispute_score_gap"],
            max_edges_per_node=args.max_edges_per_node,
            resolved_disputes=resolved_map,
            names=names,
        )
    else:
        score_fact_retention(
            stmts, subgraphs, judges, args.out,
            dispute_gap=cfg["dispute_score_gap"],
            max_edges_per_node=args.max_edges_per_node,
            include_descriptions=(args.context_mode == "full"),
            resolved_disputes=resolved_map,
            names=names,
        )
    print(f"fact-retention summary written: {Path(args.out) / 'fact-retention-summary.json'}")


if __name__ == "__main__":
    main()
