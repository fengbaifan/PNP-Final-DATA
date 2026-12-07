"""裁判校准装置：人机吻合率（Stage1-Run 门槛，Stage1-Dryrun 前复测通过）。

校准题集格式（本 docstring 与 tests/fixtures/calibration-set-example.jsonl
双重记录；真题集约 50 条由 cli_synth calibration 抽出：事实保留一档取自金标断言，
其余几档取自 E2 审计的双模型一致项与问答集）：

    每行一个 JSON 对象：
    {"item_id": "…",
     "metric_type": "evidence_support|citation_validity|qualifier_preservation|multi_hop_correctness|fact_retention",
     "payload": <按对应指标 measure 入参组织的字典>,
     "human_verdict": {"score": 0|1, "note": "…"}}

payload 按 metric_type：
- evidence_support: {"fact", "span_text"}
- citation_validity: {"answer", "citations": [{"n", "source_file", "source_span"}]}
- qualifier_preservation: {"answer", "qualifiers": ["k=v", …]}
- multi_hop_correctness: {"question", "gold_answer", "actual_output"}
- fact_retention: {"statement": 一条金标断言（主宾带 `_subject_name`、`_object_name`）, "subgraph_context": 系统子图上下文}

中英混合（中文问题 + 英文证据）必须覆盖。裁判侧统一入口
JudgeRuntime.run_metric（judge_layer），按 metric_type 分派。
"""
from __future__ import annotations

import json
from pathlib import Path


def _binarize(score) -> int | None:
    if score is None:
        return None
    return 1 if score >= 0.5 else 0


def calibrate(items: list[dict], judge, judge_name: str, threshold: float,
              out_dir) -> dict:
    """逐条 run_metric 与 human_verdict 比对（0/1 裁决），落报告并返回汇总。

    score 为 None 的条目（指标不适用）不计入分母，逐条表中如实标注。
    未达标 guidance 指向 rubric/裁判模型修正，复测后再进 Stage1-Dryrun。
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows, agree_n, n = [], 0, 0
    by_type: dict[str, dict] = {}
    for item in items:
        res = judge.run_metric(item["metric_type"], item["payload"])
        js = _binarize(res.get("score"))
        hv = int(item["human_verdict"]["score"])
        if js is None:
            ok = None
        else:
            ok = js == hv
            n += 1
            agree_n += int(ok)
            t = by_type.setdefault(item["metric_type"], {"n": 0, "agree": 0})
            t["n"] += 1
            t["agree"] += int(ok)
        rows.append({"item_id": item["item_id"],
                     "metric_type": item["metric_type"],
                     "human": hv, "judge_score": res.get("score"),
                     "judge": js, "agree": ok,
                     "reason": str(res.get("reason", ""))[:200]})
    agreement = agree_n / n if n else 0.0
    passed = agreement >= threshold
    summary = {
        "judge": judge_name, "threshold": threshold,
        "agreement": agreement, "pass": passed, "n": n,
        "by_metric_type": {k: {"n": v["n"], "agreement": v["agree"] / v["n"]}
                           for k, v in by_type.items()},
        "guidance": "" if passed else (
            "建议改 rubric 或更换裁判模型（spec §7.3），复测通过后再进 Stage1-Dryrun"),
    }
    (out / "agreement.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    lines = [f"# 裁判校准报告 — {judge_name}", "",
             f"- 吻合率：{agreement:.4f}（门槛 {threshold}，{'通过' if passed else '未通过'}）",
             f"- 有效条目：{n} / {len(items)}（None 裁决不计入）", "",
             "| item | metric | human | judge | 一致 |",
             "|---|---|---|---|---|"]
    for r in rows:
        agree_txt = "—" if r["agree"] is None else ("✓" if r["agree"] else "✗")
        lines.append(f"| {r['item_id']} | {r['metric_type']} | {r['human']} "
                     f"| {r['judge_score']} | {agree_txt} |")
    lines += ["", summary["guidance"]]
    (out / "calibration-report.md").write_text("\n".join(lines), encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> None:
    import argparse

    from experiments.scoring.judge_layer import (
        DEFAULT_JUDGES_CONFIG, JudgeRuntime, load_judges_config,
    )

    ap = argparse.ArgumentParser(description="裁判校准（人机吻合率，Stage1-Run 门槛）")
    ap.add_argument("--set", required=True, dest="set_path",
                    help="校准题集 jsonl（expkit.synth.calibration_set 生成）")
    ap.add_argument("--judges", default=None,
                    help="可选：逗号分隔的裁判角色；不传则用 --config 里的 judges")
    ap.add_argument("--config", default=DEFAULT_JUDGES_CONFIG,
                    help="裁判层配置（裁判名单、校准门槛、指标阈值）")
    ap.add_argument("--out", required=True, help="输出目录（如 experiments/data/output/scores/<v>/calibration）")
    args = ap.parse_args(argv)

    cfg = load_judges_config(args.config)
    threshold = cfg["thresholds"]["calibration_agreement"]
    items = [json.loads(x) for x in
             Path(args.set_path).read_text(encoding="utf-8").splitlines() if x]
    names = ([n.strip() for n in args.judges.split(",") if n.strip()]
             if args.judges else cfg["judges"])
    for name in names:
        rt = JudgeRuntime.build(name, thresholds=cfg["thresholds"])
        s = calibrate(items, judge=rt, judge_name=name, threshold=threshold,
                      out_dir=Path(args.out) / name)
        print(f"{name}: agreement={s['agreement']:.4f} "
              f"{'PASS' if s['pass'] else 'FAIL'}")


if __name__ == "__main__":
    main()
