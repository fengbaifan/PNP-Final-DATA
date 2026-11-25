"""裁判校准题集构建（spec §7.3/§4.2）：自双模型一致项抽 ~50 条前置裁决
候选——同一批题人和判卷 AI 各判一遍，吻合率不足 85% 则判卷 AI 不能上岗
（consumed by scoring.judge_calibration）。

human_verdict 留空（score=None）——由用户前置裁决填 0/1 后喂
scoring.judge_calibration（Stage1-Dryrun 真实用，本装置只产候选与校验 schema）。
适配器：
- evidence_support ← merged-relations 一致且 verdict=accept 行：
  fact=f"{subj} {pred} {obj}"、span_text 默认 ""（真实题集生成时传 resolver 填）；
- qualifier_preservation ← merged-statements qualifiers 非空行：
  answer=original_quote、qualifiers=split("；")；
- multi_hop_correctness ← qa.jsonl qtype=multi 行：question/gold_answer/actual_output=
  gold_answer（装置自评用；真题集 Stage1-Dryrun 时换系统答案）；
- citation_validity ← merged-statements span 可解析行：answer=original_quote、
  citations=[{n:1, source_file, source_span}]（同文件内逐行）。
配额缺省 evidence_support 20 / qualifier_preservation 10 / citation_validity 10 /
multi_hop_correctness 10 = 50；不足如实缩，
meta 记 requested/actual。每行 schema = judge_calibration 消费口径：
{"item_id"（必填、层内唯一）, "metric_type", "payload", "human_verdict":
{"score": None, "note": ""}}——与 tests/fixtures/calibration-set-example.jsonl
同构。
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

DEFAULT_QUOTAS = {"evidence_support": 20, "qualifier_preservation": 10,
                  "citation_validity": 10, "multi_hop_correctness": 10}


def _read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _agreed(rows: list[dict]) -> list[dict]:
    """双模型一致项：disagree_fields 为空（diff.diff_audit 口径）。"""
    return [r for r in rows if not (r.get("disagree_fields") or "").strip()]


def build_calibration_set(merged_dir, qa, out, quotas=None, resolver=None) -> Path:
    """按配额从一致项抽候选写 JSONL；quota 未列的 metric_type 不抽（配额 0）。"""
    merged_dir, qa, out = Path(merged_dir), Path(qa), Path(out)
    quotas = dict(DEFAULT_QUOTAS if quotas is None else quotas)
    items: list[dict] = []

    if quotas.get("evidence_support"):
        rows = _agreed(_read_csv(merged_dir / "merged-relations.csv")) \
            if (merged_dir / "merged-relations.csv").exists() else []
        for r in [r for r in rows if r.get("verdict") == "accept"][:quotas["evidence_support"]]:
            fact = f"{r.get('subject_ku_id', '')} {r.get('predicate', '')} " \
                   f"{r.get('object_ku_id', '')}".strip()
            span_text = resolver(r) if resolver else ""
            items.append({"item_id": f"cal-ev-{r.get('relation_id', len(items))}",
                          "metric_type": "evidence_support",
                          "payload": {"fact": fact, "span_text": span_text},
                          "human_verdict": {"score": None, "note": ""}})

    stmt_path = merged_dir / "merged-statements.csv"
    stmt_rows = _agreed(_read_csv(stmt_path)) if stmt_path.exists() else []
    if quotas.get("qualifier_preservation"):
        for r in [r for r in stmt_rows if (r.get("qualifiers") or "").strip()][
                :quotas["qualifier_preservation"]]:
            items.append({"item_id": f"cal-ql-{r.get('statement_id', len(items))}",
                          "metric_type": "qualifier_preservation",
                          "payload": {"answer": r.get("original_quote", ""),
                                      "qualifiers": (r.get("qualifiers") or "").split("；")},
                          "human_verdict": {"score": None, "note": ""}})
    if quotas.get("citation_validity"):
        for r in [r for r in stmt_rows if (r.get("source_span") or "").strip()][
                :quotas["citation_validity"]]:
            items.append({"item_id": f"cal-cv-{r.get('statement_id', len(items))}",
                          "metric_type": "citation_validity",
                          "payload": {"answer": r.get("original_quote", ""),
                                      "citations": [{"n": 1,
                                                     "source_file": r.get("source_file", ""),
                                                     "source_span": r.get("source_span", "")}]},
                          "human_verdict": {"score": None, "note": ""}})

    if quotas.get("multi_hop_correctness"):
        with open(qa, encoding="utf-8") as fh:
            qrows = [json.loads(x) for x in fh if x.strip()]
        for r in [r for r in qrows if r.get("qtype") == "multi"][:quotas["multi_hop_correctness"]]:
            items.append({"item_id": f"cal-gm-{r.get('question_id', len(items))}",
                          "metric_type": "multi_hop_correctness",
                          "payload": {"question": r.get("question", ""),
                                      "gold_answer": r.get("gold_answer", ""),
                                      "actual_output": r.get("gold_answer", "")},
                          "human_verdict": {"score": None, "note": ""}})

    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        for it in items:
            fh.write(json.dumps(it, ensure_ascii=False) + "\n")
    meta = {"requested": quotas, "actual": {k: sum(
        1 for it in items if it["metric_type"] == k) for k in quotas}}
    (out.parent / "calibration-meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return out
