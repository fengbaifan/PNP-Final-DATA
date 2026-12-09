"""裁判校准题集构建（spec §7.3/§4.2）：抽约 50 道题，同一批由人和判卷 AI 各判一遍，
吻合率不足 85% 则判卷 AI 不能上岗（由 scoring.judge_calibration 比对）。

human_verdict 留空（score=None），由人前置裁决填 0/1 后再喂 scoring.judge_calibration。本装置只产题目与校验格式。
各档取题：
- fact_retention ← 一个金标目录的 `statements.jsonl`（命令行 `--gold`，缺省是空跑草稿 `experiments/data/drafting/synth-draft`）：
  给裁判的陈述就是那条金标断言（原句、主宾名称、谓词、限定），与评分时 fact_retention.FactRetentionMetric 读的两个入参同形。
  系统子图上下文是人造的，写法同评分时渲染的格式（节点行、边行），正负相间：偶数条保留了这条事实；奇数条是负例，
  带认识论标记的断言把标记抹掉、照写成肯定的边（看裁判识不识得语气反转），其余的换成另一条断言的边或原句（事实缺失）；
- evidence_support ← merged-relations 一致且 verdict=accept 行：
  fact=f"{subj} {pred} {obj}"、span_text 默认 ""（真实题集生成时传 resolver 填）；
- qualifier_preservation ← merged-statements qualifiers 非空行：
  answer=original_quote、qualifiers=split("；")；
- multi_hop_correctness ← qa.jsonl qtype=multi 行：question/gold_answer/actual_output=
  gold_answer（装置自评用；真题集 Stage1-Dryrun 时换系统答案）；
- citation_validity ← merged-statements span 可解析行：answer=original_quote、
  citations=[{n:1, source_file, source_span}]（同文件内逐行）。

`merged-relations.csv`、`merged-statements.csv` 是 E2 审计两张预裁决表比对后的一致项（expkit.audit.diff 写出）。
配额缺省 fact_retention 12 / evidence_support 14 / qualifier_preservation 8 / citation_validity 8 /
multi_hop_correctness 8 = 50；不足如实缩，meta 记 requested/actual。每行格式 = judge_calibration 消费口径：
{"item_id"（必填、层内唯一）, "metric_type", "payload", "human_verdict": {"score": None, "note": ""}}
——与 tests/fixtures/calibration-set-example.jsonl 同构。
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from experiments.expkit.gold import Gold, is_marked_epistemic, load_gold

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
    """双模型一致项：disagree_fields 为空（diff.diff_audit 口径）。"""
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


def _node_line(sid: str, entity: dict) -> str:
    return f"[节点] {sid}: {entity['name']} (type={entity['type']})"


def _toy_subgraph(statement: dict, other: dict | None, gold: Gold) -> str:
    """给一条校准题配一段人造的系统子图上下文，写法同评分时 fact_retention.render_statement_context 渲染的格式。

    `other` 为空：系统子图保留了这条事实——主语节点的描述带着原句，关系断言另有这条边（带它的限定）。
    给了 `other`：事实没保住的负例。带认识论标记的关系断言把标记抹掉、照写成肯定的边（语气反转）；
    其余的把边换成 `other` 那条断言的谓词与宾语，属性断言把节点描述换成 `other` 的原句（事实缺失）。
    """
    subject, qualifiers = gold.entity(statement["subject"]), statement["qualifiers"]
    subject_line = _node_line("s1", subject)
    relation = statement["kind"] == "relation"
    object_name = gold.entity(statement["object"])["name"] if relation else str(statement["object"])
    if other is None:
        lines = [f"{subject_line} | desc={statement['evidence']['quote']}"]
        if relation:
            edge = f"[边] {subject['name']} --[{statement['predicate']}]--> {object_name}"
            if qualifiers:
                edge += f" | qualifiers={json.dumps(qualifiers, ensure_ascii=False)}"
            lines.append(edge)
        return "\n".join(lines)
    if not relation:
        return f"{subject_line} | desc={other['evidence']['quote']}"
    object_line = _node_line("s2", gold.entity(statement["object"]))
    if is_marked_epistemic(statement):          # 语气反转：标记抹掉，照写成肯定的边
        edge = f"[边] {subject['name']} --[{statement['predicate']}]--> {object_name}"
        return f"{subject_line}\n{object_line}\n{edge}"
    other_name = gold.entity(other["object"])["name"] if other["kind"] == "relation" else str(other["object"])
    edge = f"[边] {subject['name']} --[{other['predicate']}]--> {other_name}"
    return f"{subject_line}\n{object_line}\n{edge}"


def _fact_retention_items(statements: list[dict], quota: int, gold: Gold) -> list[dict]:
    """前 `quota` 条金标断言各出一道题，子图上下文正负相间；负例要另一条说得不一样的断言来顶替，找不到就出正例。"""
    items: list[dict] = []
    for idx, statement in enumerate(statements[:quota]):
        says = (statement["predicate"], str(statement["object"]))
        other = next(
            (s for s in statements[idx + 1:] + statements[:idx] if (s["predicate"], str(s["object"])) != says),
            None) if idx % 2 == 1 else None
        payload = dict(statement, _subject_name=gold.entity(statement["subject"])["name"])
        if statement["kind"] == "relation":
            payload["_object_name"] = gold.entity(statement["object"])["name"]
        items.append({
            "item_id": f"cal-fr-{idx + 1:03d}",
            "metric_type": "fact_retention",
            "payload": {"statement": payload, "subgraph_context": _toy_subgraph(statement, other, gold)},
            "human_verdict": {"score": None, "note": ""},
        })
    return items


def build_calibration_set(
    merged_dir,
    qa,
    out,
    quotas=None,
    resolver=None,
    *,
    qa_answers: dict[str, str] | None = None,
    gold_dir=None,
) -> Path:
    """按配额抽候选写 JSONL；quota 未列的 metric_type 不抽（配额 0）。

    - `fact_retention` 一档从 `gold_dir` 的 `statements.jsonl` 取（空跑草稿金标）：配额不为 0 就必须给 `gold_dir`，
      目录或表不在即报错点名，不悄悄少一档。
    - `evidence_support` 支持标准 `(source_file, source_span)` 解析器填入真实原文，并在有 `reject` 行或
      解析器就绪时混入错配负例。
    - `multi_hop_correctness` 支持注入真实系统作答 `qa_answers`，无注入且题数 ≥ 2 时自动构造半数负例/干扰答复，
      杜绝全部 `actual_output == gold_answer` 自评恒对的校准盲区。
    """
    merged_dir, qa, out = Path(merged_dir), Path(qa), Path(out)
    quotas = dict(DEFAULT_QUOTAS if quotas is None else quotas)
    qa_answers = qa_answers or {}
    items: list[dict] = []

    if quotas.get("fact_retention"):
        if gold_dir is None:
            raise ValueError("事实保留这一档从金标目录的 statements.jsonl 取题，须给 gold_dir"
                             "（命令行用 --gold，缺省是空跑草稿目录 experiments/data/drafting/synth-draft）")
        gold = load_gold(Path(gold_dir))          # 目录或哪张表不在：报错点名，不悄悄少一档
        items += _fact_retention_items(list(gold.statements), quotas["fact_retention"], gold)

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


def main(argv: list[str] | None = None) -> None:
    import argparse

    from experiments.expkit import inputs
    from experiments.expkit.analysis import spans
    from experiments.expkit.gold import DEFAULT_GOLD_BY_VERSION

    ap = argparse.ArgumentParser(
        prog="python -m experiments.scoring.calibration_set",
        description="生成裁判校准题集约 50 条（离线；人填 human_verdict.score 后交 scoring.judge_calibration）",
    )
    ap.add_argument("--merged", required=True,
                    help="E2 审计两份预裁决表比对后的目录（含 merged-relations.csv、merged-statements.csv）")
    ap.add_argument("--qa", required=True, help="qa.jsonl 路径")
    ap.add_argument("--gold", default=DEFAULT_GOLD_BY_VERSION["synth-draft"],
                    help="事实保留一档取题的金标目录（缺省：空跑草稿 experiments/data/drafting/synth-draft）")
    ap.add_argument("--out", required=True, help="题集输出路径（calibration-set.jsonl）")
    ap.add_argument("--sources", default=None, help="原书解析根目录（默认仓库根，用于填充证据跨度原文）")
    ap.add_argument("--answers", default=None, help="可选：真实 QA answers.csv 路径（填充多跳题待评答案）")
    args = ap.parse_args(argv)

    src_root = Path(args.sources) if args.sources else inputs.REPO_ROOT
    resolver = spans.make_resolver(src_root)
    qa_ans_map: dict[str, str] = {}
    if args.answers and Path(args.answers).is_file():
        for r in inputs.read_csv_rows(Path(args.answers)):
            if r.get("question_id") and r.get("answer"):
                qa_ans_map[r["question_id"]] = r["answer"]
    out = build_calibration_set(
        args.merged, args.qa, args.out, resolver=resolver, qa_answers=qa_ans_map or None, gold_dir=args.gold
    )
    meta = json.loads((Path(out).parent / "calibration-meta.json").read_text(encoding="utf-8"))
    print(f"OK {out}：{meta['actual']}（requested={meta['requested']}）")
    print("自查：逐条填 human_verdict.score（0/1）后喂 scoring.judge_calibration --set")


if __name__ == "__main__":
    main()
