"""E3 裁判评分编排：多跳正确率（GEval 判分）、限定保留、无据断言、引证有效 +
双裁判分歧队列。

另含 E1 侧两件：score_e1（证据支持率批量）与 map_predicates（自由谓词→
受控谓词映射日志；宽松 F1 消费接线在 Stage1-Dryrun 编排补上）。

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
              resolver=None):
        """真实路径：models.json 角色 → ChatClient → JudgeLLM → 全套指标。"""
        from experiments.expkit.freeze import inputs
        from experiments.expkit.runtime import llm
        models = llm.load_models(models_path)
        client = llm.client_for_role(models, name)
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


def score_e1(runs_root, systems: list[str], metric, resolver, out_dir) -> list[dict]:
    """E1 证据支持率批量：对每个系统的全部 run 汇总 evidence 逐条裁判。

    - evidence.csv 缺失（四基线 无证据绑定）→ 该系统 n=0 行，note 标
      “evidence N/A（该系统无证据绑定）”；
    - 事实重建 = “{subj_name} {predicate} {obj_name}”（名称取该 run
      entities.csv；缺失回退 entity_id）；
    - span_text 经 resolver（None 时由 metric 记“span 不可解析”计 0）；
    - 输出/续写 evidence-support.csv（system/n/rate/wilson_lo/wilson_hi/note，
      已有系统的行被同系统新结果替换，跨调用按系统累积）。
    """
    from experiments.expkit.analysis.stats import wilson_ci

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    csv_path = out / "evidence-support.csv"
    fieldnames = ["system", "n", "rate", "wilson_lo", "wilson_hi", "note"]
    merged: dict[str, dict] = {}
    if csv_path.exists():
        with open(csv_path, encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                merged[r["system"]] = r

    runs_root = Path(runs_root)
    for system in systems:
        scores: list[int] = []
        saw_evidence = False
        for run in sorted(p for p in (runs_root / system).glob("*") if p.is_dir()):
            ev_path = run / "evidence.csv"
            if not ev_path.exists():
                continue
            saw_evidence = True
            names = {}
            ent = run / "entities.csv"
            if ent.exists():
                with open(ent, encoding="utf-8-sig", newline="") as fh:
                    names = {r["entity_id"]: r.get("name") or r["entity_id"]
                             for r in csv.DictReader(fh)}
            rels = {}
            with open(run / "relations.csv", encoding="utf-8-sig", newline="") as fh:
                rels = {r["relation_id"]: r for r in csv.DictReader(fh)}
            with open(ev_path, encoding="utf-8-sig", newline="") as fh:
                for ev in csv.DictReader(fh):
                    rel = rels.get(ev.get("item_id"))
                    if rel is None:
                        continue
                    fact = " ".join([
                        names.get(rel.get("subject_id"), rel.get("subject_id") or ""),
                        rel.get("predicate") or "",
                        names.get(rel.get("object_id"), rel.get("object_id") or "")])
                    span = resolver(ev.get("source_file"), ev.get("source_span"))
                    r = metric.measure(fact, span)
                    if r.get("score") is not None:
                        scores.append(int(r["score"]))
        n = len(scores)
        k = sum(scores)
        merged[system] = {
            "system": system, "n": str(n),
            "rate": str(round(k / n, 4)) if n else "",
            "wilson_lo": f"{wilson_ci(k, n)[0]:.4f}" if n else "",
            "wilson_hi": f"{wilson_ci(k, n)[1]:.4f}" if n else "",
            "note": "" if saw_evidence or n
                    else "evidence N/A（该系统无证据绑定）"}

    rows = [merged[s] for s in sorted(merged)]
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)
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
             out_dir, conditions: list[str], dispute_gap: float = 0.5) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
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
                             "gap": round(gap, 4)})

    with open(out / "disputes.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=["judge_a", "judge_b", "condition",
                                           "question_id", "metric",
                                           "score_a", "score_b", "gap"])
        w.writeheader(); w.writerows(disputes)
    (out / "judgements.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in judg_rows),
        encoding="utf-8")
    (out / "judge-cost.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in cost_rows),
        encoding="utf-8")

    summary: dict = {}
    for cond in conditions:
        cond_rows = [r for r in judg_rows if r["condition"] == cond]
        block: dict = {}
        for metric in sorted({r["metric"] for r in cond_rows}):
            vals = [r["score"] for r in cond_rows
                    if r["metric"] == metric and r["score"] is not None]
            block[metric] = {"n": len(vals),
                             "mean": (sum(vals) / len(vals)) if vals else None}
        block["skipped"] = {
            "faithfulness": skips["faithfulness_empty_context"],
            "reason": "无上下文，语义退化（ANALYSIS-PLAN 披露；ClosedBook 为其特例）"}
        block["notes"] = notes
        summary[cond] = block
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main() -> None:
    import argparse

    from experiments.expkit.freeze import inputs
    ap = argparse.ArgumentParser(description="E3 裁判评分（多跳 GEval/限定/忠实/引证+双裁判）")
    ap.add_argument("--answers", required=True, help="<run>/answers.csv（带 condition 列）")
    ap.add_argument("--contexts", help="<run>/contexts.jsonl")
    ap.add_argument("--qa", required=True, help="qa.jsonl（金标题集）")
    ap.add_argument("--out", required=True, help="输出目录（如 experiments/data/output/scores/<v>/e3/judge）")
    ap.add_argument("--judges", default="judge_a,judge_b")
    ap.add_argument("--config", default="experiments/configs/judges.json")
    args = ap.parse_args()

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

    judges = [JudgeRuntime.build(name=n) for n in args.judges.split(",")]
    summary = score_e3(answers=answers, qa=qa_map, contexts=contexts,
                       judges=judges, out_dir=args.out, conditions=conditions,
                       dispute_gap=cfg.get("dispute_score_gap", 0.5))
    print(f"judge summary written: {Path(args.out) / 'summary.json'}")


if __name__ == "__main__":
    main()
