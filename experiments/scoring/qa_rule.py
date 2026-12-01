"""E3 规则层评分与配对检验助手。

rows 已含 citations 字段（list[int]，main() 联金标时用正则 \\[(\\d+)\\] 从
answer 提取）；score_rows 只消费不再解析答案文本。
多跳正确性由裁判层 GEval 判（本层 rule_score=None，如实计分母）；
限定题本层只出关键词参考信号，正式判分在裁判层。
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from experiments.expkit import matrix
from experiments.expkit.qa import qa
from experiments.expkit.analysis import stats
QTYPES = ("single", "multi", "qualifier", "unsupported")


def _citations(row) -> list[int]:
    c = row.get("citations") or []
    return [int(x) for x in c] if not isinstance(c, str) else []


def score_rows(rows: list[dict], contexts: dict | None = None,
               resolver=None, *, citation_applicable: bool = True) -> dict:
    summary: dict = {}
    for qtype in QTYPES:
        sub = [r for r in rows if r.get("qtype") == qtype]
        n = len(sub)
        block: dict = {"n": n}
        if qtype == "single":
            correct = 0
            refusal_n = 0
            wrong_n = 0
            for r in sub:
                ans = r.get("answer", "")
                if qa.score_single(ans, r.get("gold_aliases", [])) == 1:
                    correct += 1
                elif qa.is_refusal(ans):
                    refusal_n += 1
                else:
                    wrong_n += 1
            block.update(
                correct=correct,
                rate=correct / n if n else None,
                refusal=refusal_n,
                refusal_rate=refusal_n / n if n else None,
                wrong_answer=wrong_n,
                wrong_answer_rate=wrong_n / n if n else None,
                wilson95=list(stats.wilson_ci(correct, n)) if n else None,
            )
        elif qtype == "multi":
            refusal_n = sum(1 for r in sub if qa.is_refusal(r.get("answer", "")))
            block.update(rule_score=None,
                         refusal=refusal_n,
                         refusal_rate=refusal_n / n if n else None,
                         note="多跳正确性由裁判层 GEval 判，本层计分母与拒答数")
        elif qtype == "qualifier":
            hit = sum(1 for r in sub if _qualifier_all_hit(r))
            refusal_n = sum(1 for r in sub if qa.is_refusal(r.get("answer", "")))
            block.update(all_keyword_hit=hit, rate=hit / n if n else None,
                         refusal=refusal_n,
                         refusal_rate=refusal_n / n if n else None,
                         wilson95=list(stats.wilson_ci(hit, n)) if n else None,
                         note="关键词参考信号，正式判分在裁判层限定保留率")
        elif qtype == "unsupported":
            refusal = sum(1 for r in sub if qa.is_refusal(r.get("answer", "")))
            block.update(refusal=refusal, refusal_rate=refusal / n if n else None,
                         wilson95=list(stats.wilson_ci(refusal, n)) if n else None)
        summary[qtype] = block

    if not citation_applicable:
        # 条件的检索上下文没有逐条来源：引用能否定位到原文无从判断，不计算，也不记成 0
        summary["citation_locatable"] = {"available": False,
                                         "note": "该条件的检索上下文没有逐条来源，引证可定位率不适用"}
    elif contexts is None or resolver is None:
        summary["citation_locatable"] = {"available": False,
                                         "note": "缺 contexts 或 resolver，不伪算"}
    else:
        total = locatable = ext_cites = 0
        for r in rows:
            items = {it["n"]: it for it in contexts.get(r["question_id"], [])}
            for n in _citations(r):
                it = items.get(n)
                if it is None:
                    continue
                ev_list = it.get("evidence") or []
                sf = it.get("source_file") or (ev_list[0].get("source_file", "") if ev_list else "")
                ss = it.get("source_span") or (ev_list[0].get("source_span", "") if ev_list else "")
                if (
                    str(it.get("origin") or "").strip().lower() == "external"
                    or str(sf).startswith(("http://", "https://"))
                ):
                    ext_cites += 1
                    continue
                total += 1
                if resolver(sf, ss) is not None:
                    locatable += 1
        summary["citation_locatable"] = {
            "available": True, "n": total, "locatable": locatable,
            "external_citations": ext_cites,
            "rate": locatable / total if total else None,
            "wilson95": list(stats.wilson_ci(locatable, total)) if total else None}
    return summary


def _qualifier_all_hit(row) -> bool:
    answer = row.get("answer", "")
    expected = row.get("qualifiers_expected") or []
    if not expected:
        return False
    return all(exp.split("=", 1)[-1] and exp.split("=", 1)[-1] in answer
               for exp in expected)


def mcnemar_table(a: dict, b: dict) -> tuple[int, int]:
    """两条件同题对错向量 → (b, c) 不一致计数（供 stats.mcnemar_exact）。

    b = a 对 b 错的题数；c = a 错 b 对的题数。
    """
    keys = set(a) & set(b)
    b_count = sum(1 for k in keys if a[k] == 1 and b[k] == 0)
    c_count = sum(1 for k in keys if a[k] == 0 and b[k] == 1)
    return b_count, c_count


def write_outputs(rows: list[dict], condition: str, answer_role: str, out_dir,
                  contexts: dict | None = None, resolver=None) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    summary = score_rows(rows, contexts=contexts, resolver=resolver,
                         citation_applicable=condition not in matrix.span_degraded_conditions())
    summary["condition"] = condition
    summary["answer_role"] = answer_role
    (out / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    with open(out / "items.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["question_id", "qtype", "answer", "rule_score",
                    "refusal", "citations"])
        for r in rows:
            w.writerow([r.get("question_id"), r.get("qtype"),
                        str(r.get("answer", ""))[:200],
                        (qa.score_single(r.get("answer", ""),
                                         r.get("gold_aliases", []))
                         if r.get("qtype") == "single" else ""),
                        int(qa.is_refusal(r.get("answer", ""))),
                        json.dumps(_citations(r))])


def main(argv: list[str] | None = None) -> None:
    import argparse

    from experiments.expkit import inputs
    ap = argparse.ArgumentParser(description="E3 规则层评分（联金标 + 引用提取）")
    ap.add_argument("--answers", required=True, help="<run>/answers.csv")
    ap.add_argument("--contexts", help="<run>/contexts.jsonl")
    ap.add_argument("--qa", required=True, help="qa.jsonl（金标题集）")
    ap.add_argument("--out", required=True, help="输出根（如 experiments/data/output/scores/<v>/e3/rule）")
    args = ap.parse_args(argv)

    answers_path = Path(args.answers)
    run_meta = json.loads(
        (answers_path.parent / "run.json").read_text(encoding="utf-8"))
    condition = run_meta["condition"]
    answer_role = run_meta["answer_role"]

    gold = {r["question_id"]: r for r in
            (json.loads(x) for x in
             Path(args.qa).read_text(encoding="utf-8").splitlines() if x)}
    rows = []
    for r in inputs.read_csv_rows(answers_path):
        g = gold.get(r["question_id"], {})
        rows.append({"question_id": r["question_id"],
                     "qtype": g.get("qtype", ""),
                     "answer": r["answer"],
                     "gold_aliases": g.get("gold_aliases", []),
                     "qualifiers_expected": g.get("qualifiers_expected", []),
                     "citations": [int(x) for x in
                                   re.findall(r"\[(\d+)\]", r["answer"])]})

    contexts = None
    resolver = None
    ctx_path = Path(args.contexts) if args.contexts else (
        answers_path.parent / "contexts.jsonl")
    if ctx_path.exists():
        contexts = {}
        for line in ctx_path.read_text(encoding="utf-8").splitlines():
            if not line:
                continue
            rec = json.loads(line)
            contexts[rec["question_id"]] = rec.get("items", [])
        from experiments.expkit.analysis import spans
        resolver = spans.make_resolver(inputs.REPO_ROOT)

    out_dir = Path(args.out) / f"{condition}-{answer_role}"
    write_outputs(rows, condition, answer_role, out_dir,
                  contexts=contexts, resolver=resolver)
    print(f"rule summary written: {out_dir / 'summary.json'}")


if __name__ == "__main__":
    main()
