"""E3 裁判评分编排：多跳正确率（GEval 判分）、限定保留、无据断言、引证有效 +
双裁判分歧队列。

另含 E1 侧证据支持率批量（`score_e1`）；原 `map_predicates` 自由谓词映射入口按 2026-11-27
审查决策 6.D2 退出正式评分链（主表改用谓词无关端点对、三元组仅限同契约条件，避免把判官映射误差
混入被测系统得分），仅保留作离线探索诊断。

编排口径（与 ANALYSIS-PLAN 披露一致）：
- single/unsupported 的正确性与拒答以规则层为准（judgements 不产生行）；
- faithfulness 对**上下文 items 为空**的题一律跳过（ClosedBook 为其特例；
  空上下文语义退化），summary 标 skipped；
- citation_validity 仅当答案有引用标记**且**该题上下文非空时判；
  GraphRAG/LightRAG 框架上下文无逐条 span——上下文条目整体作为被引对象，
  口径记入 summary note；
- 分歧：同 (condition, question_id, metric) 双裁判 |Δscore| > gap 或
  0/1 布尔翻转 → disputes.csv（Stage1-Dryrun 只记录不消耗人工，Stage2-Eval 统一处理）。

真实路径：JudgeRuntime.build 经 models.json 角色构造 JudgeLLM 及全套指标；
离线/测试路径：直接注入工厂与指标（不触 DeepEval 真调用）。
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

MULTI_EVALUATION_STEPS = [
    "判断答案是否给出了与金标等价的中间实体或链路（语义等价即可，不要求措辞一致）",
    "答案只对语义正确性负责；语言、详略与格式差异不影响评分",
    "完全等价给 1 分；部分正确（如只给出链路一侧）给 0.5 分；错误或未答给 0 分",
]


class JudgeRuntime:
    """一个裁判的全部依赖（真实构造或离线注入）。"""

    def __init__(self, name: str, chat_client=None,
                 multihop_factory=None, faith_factory=None,
                 qualifier_metric=None, citation_metric=None,
                 evidence_metric=None, fact_retention_metric=None,
                 evidence_resolver=None):
        self.name = name
        self.evidence_resolver = evidence_resolver
        self.cost_sink: list[dict] = []
        self.judge_llm = None
        if chat_client is not None:
            from experiments.scoring import judges as judges_mod
            self.judge_llm = judges_mod.JudgeLLM(chat_client,
                                                 cost_sink=self.cost_sink)
        if self.judge_llm is not None:
            from experiments.scoring import judge_metrics as jm
            from experiments.scoring import fact_retention as fr
            if qualifier_metric is None:
                qualifier_metric = jm.QualifierPreservationMetric(self.judge_llm)
            if evidence_metric is None:
                evidence_metric = jm.EvidenceSupportMetric(self.judge_llm)
            if citation_metric is None:
                citation_metric = jm.CitationValidityMetric(
                    self.judge_llm, evidence_resolver)
            if fact_retention_metric is None:
                fact_retention_metric = fr.FactRetentionMetric(self.judge_llm)
            if multihop_factory is None:
                multihop_factory = self._real_multihop_factory
            if faith_factory is None:
                faith_factory = self._real_faith_factory
        self.multihop_factory = multihop_factory
        self.faith_factory = faith_factory
        self.qualifier_metric = qualifier_metric
        self.citation_metric = citation_metric
        self.evidence_metric = evidence_metric
        self.fact_retention_metric = fact_retention_metric

    def _real_multihop_factory(self):
        from deepeval.metrics import GEval
        from deepeval.test_case import SingleTurnParams
        return GEval(
            name="multi_hop_correctness",
            evaluation_params=[SingleTurnParams.INPUT,
                               SingleTurnParams.EXPECTED_OUTPUT,
                               SingleTurnParams.ACTUAL_OUTPUT],
            evaluation_steps=MULTI_EVALUATION_STEPS,
            model=self.judge_llm, threshold=0.5, async_mode=False)

    def _real_faith_factory(self):
        from deepeval.metrics import FaithfulnessMetric
        return FaithfulnessMetric(model=self.judge_llm, threshold=0.5,
                                  async_mode=False)

    @classmethod
    def build(cls, name: str, models_path="experiments/configs/models.json",
              resolver=None, *, cache_namespace: str | None = None):
        """真实路径：models.json 角色 → ChatClient → JudgeLLM → 全套指标。"""
        from experiments.expkit.freeze import inputs
        from experiments.expkit.runtime import llm
        models = llm.load_models(models_path)
        client = llm.client_for_role(models, name, cache_namespace=cache_namespace)
        if resolver is None:
            from experiments.expkit.analysis import spans
            resolver = spans.make_resolver(inputs.REPO_ROOT)
        return cls(name=name, chat_client=client, evidence_resolver=resolver)

    def run_metric(self, metric_type: str, payload: dict) -> dict:
        """校准题集统一分派入口（judge_calibration 用；payload 即 measure 入参）。"""
        if metric_type == "evidence_support":
            return self.evidence_metric.measure(payload["fact"],
                                                payload.get("span_text"))
        if metric_type == "citation_validity":
            return self.citation_metric.measure(payload["answer"],
                                                payload.get("citations", []))
        if metric_type == "qualifier_preservation":
            return self.qualifier_metric.measure(payload["answer"],
                                                 payload.get("qualifiers", []))
        if metric_type == "fact_retention":
            return self.fact_retention_metric.measure(
                payload["statement"], payload.get("subgraph_context"))
        if metric_type == "multi_hop_correctness":
            from deepeval.test_case import LLMTestCase
            m = self.multihop_factory()
            m.measure(LLMTestCase(input=payload.get("question", ""),
                                  expected_output=payload.get("gold_answer", ""),
                                  actual_output=payload.get("actual_output", "")))
            return {"score": float(m.score),
                    "reason": str(getattr(m, "reason", ""))[:200]}
        raise ValueError(f"未知 metric_type: {metric_type}")


def _cited_numbers(answer: str) -> list[int]:
    return [int(x) for x in re.findall(r"\[(\d+)\]", str(answer))]


PREDICATE_MAP_PROMPT = (Path(__file__).resolve().parents[1] / "configs"
                        / "prompts" / "judge_predicate_map.md")


def score_e1(
    runs_root,
    systems: list[str],
    metric,
    resolver,
    out_dir,
    *,
    windows_dir: Path | str | None = None,
    judges: list | None = None,
) -> list[dict]:
    """E1 证据支持率批量：对每个系统的评定集书内关系（排除 origin='external'，可选窗口裁剪）汇总裁判。

    - 支持单 `metric`（兼容既有单测）或双裁判 `judges` 列表（M7：同跑双异源裁判，输出分裁判
      `evidence-support-by-judge.csv` 与分歧队列 `evidence-disputes.csv`，避免仅用同族 `judge_a`）；
    - evidence.csv 缺失（四基线 / Ours-NoEvidence 无证据绑定）→ 该系统 n=0 行，note 标
      “evidence N/A（该系统无证据绑定）”。
    """
    from experiments.expkit import run_bundle
    from experiments.expkit.analysis.stats import wilson_ci
    from experiments.expkit.eval import window_scope

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    csv_path = out / "evidence-support.csv"
    fieldnames = ["system", "n", "rate", "wilson_lo", "wilson_hi", "note"]
    merged: dict[str, dict] = {}
    if csv_path.exists():
        with open(csv_path, encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                merged[r["system"]] = r

    if judges:
        judge_metrics = [(getattr(j, "name", f"judge_{idx}"), j.evidence_metric) for idx, j in enumerate(judges)]
    else:
        judge_metrics = [("primary", metric)]

    by_judge_rows: list[dict] = []
    dispute_rows: list[dict] = []

    runs_root = Path(runs_root)
    for system in systems:
        per_judge_scores: dict[str, list[int]] = {jname: [] for jname, _ in judge_metrics}
        item_scores: list[float] = []
        saw_evidence = False
        sys_dir = runs_root / system
        run_dirs = sorted(p for p in sys_dir.glob("*") if p.is_dir() and not p.name.startswith("_")) if sys_dir.is_dir() else []
        for run in run_dirs:
            if not (run / run_bundle.EVIDENCE_FILE).is_file():
                continue
            saw_evidence = True
            b = run_bundle.load_run_bundle(run)
            if b is None:      # 有证据表却连 entities.csv 都没有：无从重建事实，照旧只记“见过证据表”
                names, rels, evidence_rows = {}, {}, []
            else:
                if windows_dir is not None:
                    proj = window_scope.project_run_to_window(run, windows_dir, write_membership=False)
                else:
                    proj = window_scope.filter_book_run(run)
                names = {eid: (r.get("name") or eid) for eid, r in proj["entities"].items()}
                rels = {r["relation_id"]: r for r in proj["relations"]}
                evidence_rows = b.evidence
            for ev in evidence_rows:
                rel = rels.get(ev.get("item_id"))
                if rel is None:
                    continue
                fact = " ".join([
                    names.get(rel.get("subject_id"), rel.get("subject_id") or ""),
                    rel.get("predicate") or "",
                    names.get(rel.get("object_id"), rel.get("object_id") or "")])
                span = resolver(ev.get("source_file"), ev.get("source_span"))
                cur_j: list[tuple[str, int]] = []
                for jname, jm in judge_metrics:
                    r = jm.measure(fact, span)
                    if r.get("score") is not None:
                        sc = int(r["score"])
                        per_judge_scores[jname].append(sc)
                        cur_j.append((jname, sc))
                if cur_j:
                    if len(cur_j) >= 2 and len({sc for _, sc in cur_j}) > 1:
                        dispute_rows.append({
                            "system": system,
                            "run_id": run.name,
                            "item_id": ev.get("item_id", ""),
                            "judge_a": cur_j[0][0],
                            "score_a": cur_j[0][1],
                            "judge_b": cur_j[1][0],
                            "score_b": cur_j[1][1],
                            "human_score": "",
                        })
                    item_scores.append(sum(sc for _, sc in cur_j) / len(cur_j))

        n = len(item_scores)
        k_sum = sum(item_scores)
        k_int = int(round(k_sum))
        merged[system] = {
            "system": system, "n": str(n),
            "rate": str(round(k_sum / n, 4)) if n else "",
            "wilson_lo": f"{wilson_ci(k_int, n)[0]:.4f}" if n else "",
            "wilson_hi": f"{wilson_ci(k_int, n)[1]:.4f}" if n else "",
            "note": "" if saw_evidence or n
                    else "evidence N/A（该系统无证据绑定）"}
        if judges:
            for jname, _ in judge_metrics:
                jsc = per_judge_scores[jname]
                jn, jk = len(jsc), sum(jsc)
                by_judge_rows.append({
                    "system": system,
                    "judge": jname,
                    "n": str(jn),
                    "rate": str(round(jk / jn, 4)) if jn else "",
                    "wilson_lo": f"{wilson_ci(jk, jn)[0]:.4f}" if jn else "",
                    "wilson_hi": f"{wilson_ci(jk, jn)[1]:.4f}" if jn else "",
                })

    rows = [merged[s] for s in sorted(merged)]
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)
    if judges:
        with open(out / "evidence-support-by-judge.csv", "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=["system", "judge", "n", "rate", "wilson_lo", "wilson_hi"])
            w.writeheader()
            w.writerows(by_judge_rows)
        with open(out / "evidence-disputes.csv", "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(
                fh,
                fieldnames=["system", "run_id", "item_id", "judge_a", "score_a", "judge_b", "score_b", "human_score"],
            )
            w.writeheader()
            w.writerows(dispute_rows)
    return rows


def map_predicates(predicates: list[str], candidates: list[str], judge, cache: dict):
    """自由谓词 → 受控谓词映射（dictinct 判一次，缓存命中不重判）。

    judge(pred, candidates) -> 受控谓词或 None；真实路径用
    predicate_map_judge（读 judge_predicate_map.md 模板）。
    本函数只返回映射；调用方落 predicate-map.csv
    （system_predicate/controlled/verdict）。
    """
    out: dict[str, str | None] = {}
    for p in predicates:
        if p not in cache:
            cache[p] = judge(p, candidates)
        out[p] = cache[p]
    return out


def predicate_map_judge(judge_llm):
    """真实路径谓词映射裁判：模板填充 → judge.chat → JSON 解析。"""
    tpl = PREDICATE_MAP_PROMPT.read_text(encoding="utf-8")

    def _judge(pred, candidates):
        from experiments.scoring.judges import extract_json
        prompt = (tpl.replace("{PREDICATE}", str(pred))
                  .replace("{CANDIDATES}", json.dumps(list(candidates),
                                                      ensure_ascii=False)))
        text, _ = judge_llm.chat([{"role": "user", "content": prompt}])
        v = extract_json(text).get("controlled")
        return v if v in candidates else None   # 越表输出按 null 处理，不强行归并

    return _judge


def score_e3(answers: list[dict], qa: dict, contexts: dict, judges: list,
             out_dir, conditions: list[str], dispute_gap: float = 0.5,
             *, resolved_disputes: dict[tuple[str, str, str], float] | None = None) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    resolved_disputes = resolved_disputes or {}
    judg_rows: list[dict] = []
    cost_rows: list[dict] = []
    skips: dict[str, int] = {"faithfulness_empty_context": 0}
    notes: list[str] = []

    for j in judges:
        for a in answers:
            cond = a.get("condition")
            if cond not in conditions:
                continue
            qid, qtype = a["question_id"], a.get("qtype")
            gold = qa.get(qid, {})
            ctx_items = contexts.get(qid, []) or []

            if qtype == "multi":
                from deepeval.test_case import LLMTestCase
                m = j.multihop_factory()
                case = LLMTestCase(input=gold.get("question", ""),
                                   expected_output=gold.get("gold_answer", ""),
                                   actual_output=a.get("answer", ""))
                m.measure(case)
                judg_rows.append({"judge": j.name, "condition": cond,
                                  "question_id": qid, "metric": "multi_hop_correctness",
                                  "score": float(m.score),
                                  "reason": str(getattr(m, "reason", ""))[:500]})
            elif qtype == "qualifier":
                r = j.qualifier_metric.measure(a.get("answer", ""),
                                               gold.get("qualifiers_expected", []))
                judg_rows.append({"judge": j.name, "condition": cond,
                                  "question_id": qid,
                                  "metric": "qualifier_preservation",
                                  "score": r.get("score"),
                                  "reason": ""})
            # single / unsupported：规则层判，不产生裁判行

            if ctx_items:
                from deepeval.test_case import LLMTestCase
                fm = j.faith_factory()
                case = LLMTestCase(
                    input=gold.get("question", ""),
                    actual_output=a.get("answer", ""),
                    retrieval_context=[it.get("text", "") for it in ctx_items])
                fm.measure(case)
                judg_rows.append({"judge": j.name, "condition": cond,
                                  "question_id": qid, "metric": "faithfulness",
                                  "score": float(fm.score),
                                  "reason": str(getattr(fm, "reason", ""))[:500]})
            else:
                skips["faithfulness_empty_context"] += 1

            cites = _cited_numbers(a.get("answer", ""))
            if cites and ctx_items:
                if j.citation_metric is None:
                    notes.append(f"{j.name}: citation_metric 未配置，跳过引证判定")
                else:
                    items_by_n = {it.get("n"): it for it in ctx_items}
                    cited = [items_by_n.get(n) for n in cites
                             if items_by_n.get(n) is not None]
                    if cited:
                        r = j.citation_metric.measure(a.get("answer", ""), cited)
                        judg_rows.append({"judge": j.name, "condition": cond,
                                          "question_id": qid,
                                          "metric": "citation_validity",
                                          "score": r.get("score"), "reason": ""})
        cost_rows.extend(getattr(j, "cost_sink", []) or [])

    # 分歧队列：同 (condition, question_id, metric) 双裁判不一致
    grouped: dict[tuple, list[dict]] = {}
    for r in judg_rows:
        grouped.setdefault((r["condition"], r["question_id"], r["metric"]),
                           []).append(r)
    disputes = []
    for (cond, qid, metric), rows in sorted(grouped.items()):
        if len(rows) < 2:
            continue
        s = [r["score"] for r in rows if r["score"] is not None]
        if len(s) < 2:
            continue
        gap = abs(s[0] - s[1])
        flipped = ({round(x) for x in s if x in (0, 0.0, 1, 1.0)} == {0, 1})
        if gap > dispute_gap or flipped:
            disputes.append({"judge_a": rows[0]["judge"],
                             "judge_b": rows[1]["judge"],
                             "condition": cond, "question_id": qid,
                             "metric": metric, "score_a": s[0], "score_b": s[1],
                             "gap": round(gap, 4), "human_score": ""})

    with open(out / "disputes.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=["judge_a", "judge_b", "condition",
                                           "question_id", "metric",
                                           "score_a", "score_b", "gap", "human_score"])
        w.writeheader(); w.writerows(disputes)
    (out / "judgements.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in judg_rows),
        encoding="utf-8")
    (out / "judge-cost.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in cost_rows),
        encoding="utf-8")

    dispute_keys = {(d["condition"], d["question_id"], d["metric"]) for d in disputes}
    summary: dict = {}
    for cond in conditions:
        cond_rows = [r for r in judg_rows if r["condition"] == cond]
        block: dict = {}
        by_judge: dict[str, dict] = {}
        for j in judges:
            j_block: dict = {}
            for metric in sorted({r["metric"] for r in cond_rows if r["judge"] == j.name}):
                j_vals = [float(r["score"]) for r in cond_rows
                          if r["judge"] == j.name and r["metric"] == metric and r["score"] is not None]
                j_block[metric] = {"n": len(j_vals),
                                   "mean": (sum(j_vals) / len(j_vals)) if j_vals else None}
            by_judge[j.name] = j_block

        for metric in sorted({r["metric"] for r in cond_rows}):
            # M7：按题目聚合——若已提供人工分歧裁决则采用人工分，否则按题取均值并显式记录未裁决分歧数
            by_qid: dict[str, list[float]] = {}
            for r in cond_rows:
                if r["metric"] == metric and r["score"] is not None:
                    by_qid.setdefault(r["question_id"], []).append(float(r["score"]))
            item_vals: list[float] = []
            unresolved_n = 0
            for qid, q_scores in sorted(by_qid.items()):
                dkey = (cond, qid, metric)
                if dkey in resolved_disputes:
                    item_vals.append(float(resolved_disputes[dkey]))
                else:
                    if dkey in dispute_keys:
                        unresolved_n += 1
                    item_vals.append(sum(q_scores) / len(q_scores))
            block[metric] = {
                "n": len(item_vals),
                "mean": (sum(item_vals) / len(item_vals)) if item_vals else None,
                "unresolved_disputes": unresolved_n,
            }
        block["by_judge"] = by_judge
        block["skipped"] = {
            "faithfulness": skips["faithfulness_empty_context"] // max(1, len(judges)),
            "reason": "无上下文，语义退化（ANALYSIS-PLAN 披露；ClosedBook 为其特例）"}
        block["notes"] = notes
        summary[cond] = block
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> None:
    import argparse

    from experiments.expkit.analysis import spans
    from experiments.expkit.freeze import inputs
    ap = argparse.ArgumentParser(description="裁判层评分入口（E3 问答 / E1 证据支持率 / 自由谓词映射）")
    ap.add_argument("--mode", choices=("e3", "e1", "map-predicates"), default="e3",
                    help="评分模式：e3（默认，兼容旧无 --mode 调用）/ e1（证据支持率）/ map-predicates（自由谓词映射）")
    ap.add_argument("--answers", help="<run>/answers.csv（mode=e3 必填）")
    ap.add_argument("--contexts", help="<run>/contexts.jsonl（mode=e3 可选）")
    ap.add_argument("--qa", help="qa.jsonl（mode=e3 必填）")
    ap.add_argument("--runs", default="experiments/data/runs", help="运行根目录（mode=e1|map-predicates）")
    ap.add_argument("--systems", default=None, help="逗号分隔系统名（mode=e1|map-predicates，缺省扫描 runs 目录）")
    ap.add_argument("--tracks", default=None, help="可选：逗号分隔模型轨过滤（如 deepseek,glm）")
    ap.add_argument("--limit", type=int, default=None, help="Debug 开关：仅评测前 N 条作答")
    ap.add_argument("--no-cache", action="store_true", help="禁用裁判调用的 SQLite 断点续跑缓存")
    ap.add_argument("--windows", default=None, help="可选：37 段窗口目录（mode=e1|map-predicates 启用窗口裁剪）")
    ap.add_argument("--sources", default=None, help="源文解析根目录（mode=e1 缺省为仓库根）")
    ap.add_argument("--predicates", default="experiments/configs/predicates.json",
                    help="受控谓词配置（mode=map-predicates）")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--judges", default="judge_a,judge_b")
    ap.add_argument("--models", default="experiments/configs/models.json")
    ap.add_argument("--config", default="experiments/configs/judges.json")
    ap.add_argument("--resolved-disputes", default=None,
                    help="可选：已人工填妥 human_score 的 disputes.csv 路径（消除 0/1 静默折中）")
    args = ap.parse_args(argv)

    def _build_judges(j_names: list[str], resolver=None, ns_prefix: str = "judge") -> list[JudgeRuntime]:
        rts = [JudgeRuntime.build(name=jn, models_path=args.models, resolver=resolver) for jn in j_names]
        if not args.no_cache:
            from experiments.expkit.runtime import cache as cache_mod
            for rt in rts:
                if getattr(rt, "judge_llm", None) is not None:
                    rt.judge_llm.client = cache_mod.wrap_client(
                        rt.judge_llm.client, namespace=f"{ns_prefix}:{rt.name}"
                    )
        return rts

    if args.mode == "e1":
        from experiments.expkit import run_bundle
        runs_root = Path(args.runs)
        sys_filter = {s.strip() for s in args.systems.split(",") if s.strip()} if args.systems else None
        trk_filter = {t.strip() for t in args.tracks.split(",") if t.strip()} if args.tracks else None
        refs, multi_track = run_bundle.iter_e1_runs(
            runs_root, systems=sys_filter, tracks=trk_filter, strict_rounds=True
        )
        if not refs and not args.systems:
            raise ValueError(f"在 {runs_root} 下未找到任何有效运行轮次（entities.csv）")
        sys_list = sorted({ref.system_key(multi_track) for ref in refs}) if refs else sorted(sys_filter or ())
        base_src = Path(args.sources) if args.sources else inputs.REPO_ROOT
        resolver = spans.make_resolver(base_src)
        j_names = [n.strip() for n in args.judges.split(",") if n.strip()]
        rts = _build_judges(j_names, resolver=resolver, ns_prefix="judge:e1")
        rows = score_e1(
            runs_root=runs_root,
            systems=sys_list,
            metric=rts[0].evidence_metric,
            resolver=resolver,
            out_dir=args.out,
            windows_dir=args.windows,
            judges=rts if len(rts) > 1 else None,
        )
        all_cost = [c for rt in rts for c in (rt.cost_sink or ())]
        if all_cost:
            (Path(args.out) / "judge-cost-e1.jsonl").write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in all_cost),
                encoding="utf-8",
            )
        print(f"e1 evidence-support written ({len(rows)} systems): {Path(args.out) / 'evidence-support.csv'}")
        return

    if args.mode == "map-predicates":
        from experiments.expkit.eval import window_scope
        from experiments.expkit.match import predicates as pred_mod
        raw_p = pred_mod.load_raw(args.predicates)
        controlled = sorted((raw_p.get("domain_range") or {}).keys())
        runs_root = Path(args.runs)
        sys_list = (
            [s.strip() for s in args.systems.split(",") if s.strip()]
            if args.systems else ["GraphRAG", "LightRAG"]
        )
        free_preds: list[str] = []
        for s in sys_list:
            sdir = runs_root / s
            if not sdir.is_dir():
                continue
            for rdir in sorted(p for p in sdir.iterdir() if p.is_dir() and not p.name.startswith("_")):
                rels = (
                    window_scope.project_run_to_window(rdir, args.windows, write_membership=False)["relations"]
                    if args.windows else window_scope.filter_book_run(rdir)["relations"]   # 全章口径：只留书内关系
                )
                for r in rels:
                    p = str(r.get("predicate") or "").strip()
                    if p and p not in controlled:
                        free_preds.append(p)
        first_judge = args.judges.split(",")[0].strip()
        rt = JudgeRuntime.build(name=first_judge, models_path=args.models)
        cache: dict = {}
        mapped = map_predicates(sorted(set(free_preds)), controlled, predicate_map_judge(rt.judge_llm), cache)
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        with open(out / "predicate-map.csv", "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=["system_predicate", "controlled", "verdict"])
            w.writeheader()
            for sp, cp in sorted(mapped.items()):
                w.writerow({
                    "system_predicate": sp,
                    "controlled": cp or "",
                    "verdict": "mapped" if cp else "unmapped",
                })
        if rt.cost_sink:
            (out / "judge-cost-predmap.jsonl").write_text(
                "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rt.cost_sink),
                encoding="utf-8",
            )
        print(f"predicate-map written ({len(mapped)} predicates): {out / 'predicate-map.csv'}")
        return

    if not args.answers or not args.qa:
        ap.error("mode=e3 需要 --answers 与 --qa")
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    answers_path = Path(args.answers)
    run_meta = json.loads(
        (answers_path.parent / "run.json").read_text(encoding="utf-8"))
    conditions = [run_meta["condition"]]

    qa_rows = [json.loads(x) for x in
               Path(args.qa).read_text(encoding="utf-8").splitlines() if x]
    answers = []
    for r in inputs.read_csv_rows(answers_path):
        g = next((q for q in qa_rows if q["question_id"] == r["question_id"]), {})
        answers.append({"question_id": r["question_id"],
                        "qtype": g.get("qtype", ""),
                        "condition": r["condition"],
                        "answer": r["answer"]})
    qa_map = {q["question_id"]: q for q in qa_rows}

    contexts: dict = {}
    ctx_path = Path(args.contexts) if args.contexts else (
        answers_path.parent / "contexts.jsonl")
    for line in ctx_path.read_text(encoding="utf-8").splitlines():
        if line:
            rec = json.loads(line)
            contexts[rec["question_id"]] = rec.get("items", [])

    resolved_map: dict[tuple[str, str, str], float] = {}
    if args.resolved_disputes and Path(args.resolved_disputes).is_file():
        for drow in inputs.read_csv_rows(Path(args.resolved_disputes)):
            hs = str(drow.get("human_score") or "").strip()
            if hs:
                resolved_map[(drow["condition"], drow["question_id"], drow["metric"])] = float(hs)

    if args.limit is not None and args.limit > 0:
        answers = answers[: args.limit]
    judges = _build_judges(
        [n.strip() for n in args.judges.split(",") if n.strip()],
        ns_prefix="judge:e3",
    )
    score_e3(answers=answers, qa=qa_map, contexts=contexts,
             judges=judges, out_dir=args.out, conditions=conditions,
             dispute_gap=cfg.get("dispute_score_gap", 0.5),
             resolved_disputes=resolved_map)
    print(f"judge summary written: {Path(args.out) / 'summary.json'}")


if __name__ == "__main__":
    main()
