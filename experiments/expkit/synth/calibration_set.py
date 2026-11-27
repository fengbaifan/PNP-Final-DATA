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

DEFAULT_QUOTAS = {
    "fact_retention": 12,
    "evidence_support": 14,
    "qualifier_preservation": 8,
    "citation_validity": 8,
    "multi_hop_correctness": 8,
}


def _read_csv(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _agreed(rows: list[dict]) -> list[dict]:
    """双模型一致项：disagree_fields 为空（diff.diff_audit / diff_windows 口径）。"""
    return [r for r in rows if not (r.get("disagree_fields") or "").strip()]


def _resolve_row_span(resolver, row: dict) -> str:
    """兼容单参 `resolver(row)` 与标准双参 `spans.make_resolver` `resolver(source_file, source_span)`。"""
    if resolver is None:
        return ""
    sf = row.get("source_file", "")
    ss = row.get("source_span", "")
    try:
        val = resolver(sf, ss)
    except TypeError:
        val = resolver(row)
    return str(val or "")


def build_calibration_set(
    merged_dir,
    qa,
    out,
    quotas=None,
    resolver=None,
    *,
    qa_answers: dict[str, str] | None = None,
) -> Path:
    """按配额从一致项抽候选写 JSONL；quota 未列的 metric_type 不抽（配额 0）。

    M7 修复：
    1. 默认纳入主表核心指标 `fact_retention`（取自 `merged_dir/windows-ch*/merged-windows-statements.csv`，
       兼顾正例蕴涵子图与负例干扰子图）；
    2. `evidence_support` 支持标准 `(source_file, source_span)` 解析器填入真实原文，并在有 `reject` 行或
       解析器就绪时混入错配负例；
    3. `multi_hop_correctness` 支持注入真实系统作答 `qa_answers`，无注入且题数 ≥ 2 时自动构造半数负例/干扰答复，
       杜绝全部 `actual_output == gold_answer` 自评恒对的校准盲区。
    """
    merged_dir, qa, out = Path(merged_dir), Path(qa), Path(out)
    quotas = dict(DEFAULT_QUOTAS if quotas is None else quotas)
    qa_answers = qa_answers or {}
    items: list[dict] = []

    if quotas.get("fact_retention"):
        q_fr = quotas["fact_retention"]
        win_stmts: list[dict] = []
        for wdir in sorted(merged_dir.glob("windows-ch*")):
            s_csv = wdir / "merged-windows-statements.csv"
            if s_csv.is_file():
                for r in _agreed(_read_csv(s_csv)):
                    if str(r.get("statement_kind") or "relational") in ("relational", "attribute"):
                        win_stmts.append(r)
        for idx, r in enumerate(win_stmts[:q_fr]):
            quote = r.get("text") or r.get("evidence_quote") or ""
            subj = r.get("subj") or "E1"
            pred = r.get("pred") or "related_to"
            obj = r.get("obj") or "E2"
            stmt_payload = {
                "statement_id": f"wstmt-{idx + 1}",
                "statement_kind": r.get("statement_kind") or "relational",
                "quote": quote,
                "subj": subj,
                "pred": pred,
                "obj": obj,
                "polarity": r.get("polarity") or "affirmed",
                "modality": r.get("modality") or "stated",
                "attribution": r.get("attribution") or "",
            }
            # 偶数条构造蕴涵正例子图，奇数条（当样本 ≥ 2 时）构造无关/缺失负例子图以检验判别力
            if len(win_stmts) >= 2 and idx % 2 == 1:
                other = win_stmts[(idx + 1) % len(win_stmts)]
                sub_ctx = (
                    f"[节点] {subj}: {subj}\n"
                    f"[边] {subj} --[{other.get('pred') or 'cites'}]--> {other.get('obj') or ' unrelated '}"
                )
            else:
                sub_ctx = (
                    f"[节点] {subj}: {subj} | desc={quote}\n"
                    f"[边] {subj} --[{pred}]--> {obj}"
                )
            items.append({
                "item_id": f"cal-fr-{idx + 1:03d}",
                "metric_type": "fact_retention",
                "payload": {"statement": stmt_payload, "subgraph_context": sub_ctx},
                "human_verdict": {"score": None, "note": ""},
            })

    if quotas.get("evidence_support"):
        q_ev = quotas["evidence_support"]
        rows = _agreed(_read_csv(merged_dir / "merged-relations.csv")) \
            if (merged_dir / "merged-relations.csv").exists() else []
        acc_rows = [r for r in rows if r.get("verdict") == "accept"]
        rej_rows = [r for r in rows if r.get("verdict") == "reject"]
        picked_ev = (acc_rows[: max(1, q_ev - len(rej_rows[: q_ev // 3]))] + rej_rows[: q_ev // 3])[:q_ev]
        resolved_spans = [_resolve_row_span(resolver, r) for r in picked_ev]
        for idx, (r, sp_txt) in enumerate(zip(picked_ev, resolved_spans)):
            fact = f"{r.get('subject_ku_id', '')} {r.get('predicate', '')} " \
                   f"{r.get('object_ku_id', '')}".strip()
            # 若启用了真实 resolver 且全为 accept、样本数 ≥ 4，则将末 1/4 错配异处原文构造负例
            if (
                resolver is not None
                and not rej_rows
                and len(picked_ev) >= 4
                and idx >= (len(picked_ev) * 3) // 4
            ):
                sp_txt = resolved_spans[(idx + 2) % len(resolved_spans)]
            items.append({"item_id": f"cal-ev-{r.get('relation_id', len(items))}",
                          "metric_type": "evidence_support",
                          "payload": {"fact": fact, "span_text": sp_txt},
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
        multi_rows = [r for r in qrows if r.get("qtype") == "multi"][:quotas["multi_hop_correctness"]]
        for idx, r in enumerate(multi_rows):
            qid = r.get("question_id", "")
            gold_ans = r.get("gold_answer", "")
            if qid in qa_answers:
                act_out = qa_answers[qid]
            elif len(multi_rows) >= 2 and idx % 2 == 1:
                # 无系统真实答案注入时，奇数题用异题答案/拒答作干扰负例，避免全题 gold==actual 自欺
                alt = multi_rows[(idx + 1) % len(multi_rows)].get("gold_answer", "")
                act_out = alt if (alt and alt != gold_ans) else "书中无据。"
            else:
                aliases = r.get("gold_aliases") or []
                act_out = aliases[-1] if len(aliases) > 1 else gold_ans
            items.append({"item_id": f"cal-gm-{qid or len(items)}",
                          "metric_type": "multi_hop_correctness",
                          "payload": {"question": r.get("question", ""),
                                      "gold_answer": gold_ans,
                                      "actual_output": act_out},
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
