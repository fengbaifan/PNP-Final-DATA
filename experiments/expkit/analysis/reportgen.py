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


def render_e2(audit_summary: dict) -> str:
    """E2 五层抽样审计与 book/external 分源摘要表。"""
    lines = [
        "# E2 全书建成知识库质量审计摘要",
        "",
        "| 层/分源 | 指标 | 已裁/总样 | 样本率 (Wilson 95% CI) | 分层母体加权率 (95% CI) |",
        "|---|---|---|---|---|",
    ]

    def _fmt_row(scope: str, metric: str, blk: dict) -> str:
        if not isinstance(blk, dict) or "n_adjudicated" not in blk:
            return ""
        n_adj = blk.get("n_adjudicated", 0)
        n_tot = blk.get("n_total_rows", 0)
        sr = blk.get("sample_rate")
        wci = blk.get("wilson95")
        sr_txt = f"{sr:.4f}" + (f" [{wci[0]:.4f}, {wci[1]:.4f}]" if wci else "") if sr is not None else "待审定"
        wt = blk.get("stratified_rate")
        wt_ci = blk.get("stratified_ci95")
        wt_txt = f"{wt:.4f}" + (f" [{wt_ci[0]:.4f}, {wt_ci[1]:.4f}]" if wt_ci else "") if wt is not None else "—"
        return f"| {scope} | {metric} | {n_adj}/{n_tot} | {sr_txt} | {wt_txt} |"

    for layer, metrics_map in (audit_summary.get("layers") or {}).items():
        for mname, mval in metrics_map.items():
            row = _fmt_row(layer, mname, mval)
            if row:
                lines.append(row)
    for layer, splits in (audit_summary.get("origin_split") or {}).items():
        for orig, metrics_map in splits.items():
            for mname, mval in metrics_map.items():
                row = _fmt_row(f"{layer}[origin={orig}]", mname, mval)
                if row:
                    lines.append(row)
    return "\n".join(lines) + "\n"


def render_e4(stability: dict) -> str:
    """E4 稳定性草表：四集 mean/min Jaccard + 成本 mean/std + 可选扰动不变性（稳定≠正确）。"""
    lines = ["# E4 稳定性草表（稳定≠正确）", "",
             "| 集合 | mean Jaccard | min Jaccard |", "|---|---|---|"]
    for artifact, v in stability.items():
        if artifact in ("cost", "perturb_invariance") or not isinstance(v, dict):
            continue
        lines.append(f"| {artifact} | {v.get('mean')} | {v.get('min')} |")
    c = stability.get("cost") or {}
    if c:
        lines += ["", f"成本：n={c.get('n')}，mean={c.get('mean')}，std={c.get('std')}"]
    pi = stability.get("perturb_invariance") or {}
    if pi:
        lines += ["", "| 扰动变体 | entity_matched_fraction | relations_jaccard |", "|---|---|---|"]
        for tv, pv in sorted(pi.items()):
            lines.append(f"| {tv} | {pv.get('entity_matched_fraction')} | {pv.get('relations_jaccard')} |")
    return "\n".join(lines) + "\n"
