"""从 scores JSON 生成 markdown 摘要表（论文表图由 data/output/reports/ 再加工）。"""
from __future__ import annotations


def render_summary(results: dict) -> str:
    lines = ["| system | run | metric | value |", "|---|---|---|---|"]
    for system, runs in sorted(results.items()):
        for run_id, block in sorted(runs.items()):
            for key, val in sorted(block.items()):
                lines.append(f"| {system} | {run_id} | {key} | `{val}` |")
    return "\n".join(lines) + "\n"


def render_e3(judge_summary: dict, rule_summary: dict | None = None) -> str:
    """E3 条件×指标草表：裁判 mean/n 行 + 规则层 rate 行 + skipped 注。

    judge_summary 形如 judge_layer summary 的条件分块（{COND: {metric: {n, mean},
    skipped: {metric: n}}}）；rule_summary 键与 qa_rule.score_rows 真实产出对齐
    （{COND: {qtype: {rate, n, ...}}}）。
    """
    lines = ["# E3 草表（Stage1-Dryrun 验证用，数字不进论文）", "",
             "| 条件 | 指标 | mean/rate | n |", "|---|---|---|---|"]
    for cond in sorted(set(judge_summary) | set(rule_summary or {})):
        for metric, v in sorted((judge_summary.get(cond) or {}).items()):
            if metric == "skipped" or not isinstance(v, dict):
                continue
            lines.append(f"| {cond} | {metric} | {v.get('mean')} | {v.get('n')} |")
        for qtype, v in sorted((rule_summary.get(cond) or {}).items()
                               if rule_summary else []):
            if isinstance(v, dict):
                lines.append(f"| {cond} | {qtype}（规则） | {v.get('rate')} | {v.get('n')} |")
    skipped_notes = [f"{cond}/{metric}={n}" for cond, block in sorted(judge_summary.items())
                     for metric, n in sorted((block.get("skipped") or {}).items())]
    if skipped_notes:
        lines += ["", "skipped（空上下文等）：" + "、".join(skipped_notes)]
    return "\n".join(lines) + "\n"


def render_e4(stability: dict) -> str:
    """E4 稳定性草表：四集 mean/min Jaccard + 成本 mean/std（稳定≠正确）。"""
    lines = ["# E4 稳定性草表（稳定≠正确）", "",
             "| 集合 | mean Jaccard | min Jaccard |", "|---|---|---|"]
    for artifact, v in stability.items():
        if artifact == "cost" or not isinstance(v, dict):
            continue
        lines.append(f"| {artifact} | {v.get('mean')} | {v.get('min')} |")
    c = stability.get("cost") or {}
    if c:
        lines += ["", f"成本：n={c.get('n')}，mean={c.get('mean')}，std={c.get('std')}"]
    return "\n".join(lines) + "\n"
