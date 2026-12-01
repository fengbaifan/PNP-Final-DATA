"""从 scores JSON 生成 markdown 摘要表（论文表图由 data/output/reports/ 再加工）。"""
from __future__ import annotations


def render_summary(results: dict) -> str:
    lines = ["| system | run | metric | value |", "|---|---|---|---|"]
    for system, runs in sorted(results.items()):
        for run_id, block in sorted(runs.items()):
            for key, val in sorted(block.items()):
                lines.append(f"| {system} | {run_id} | {key} | `{val}` |")
    return "\n".join(lines) + "\n"


def _fmt_f(val: float | None) -> str:
    return f"{val:.4f}" if isinstance(val, (int, float)) else "—"


def render_e1_entities(results: dict) -> str:
    """渲染可读的 E1 实体轨评分报告（严格簇 P/R/F1、免类型宽松簇 P/R/F1、类型错误数与 CNY 成本）。"""
    lines = [
        "# E1 实体轨与成本评分报告",
        "",
        "| 系统 | 轮次 | 严格 TP/FP/FN | 类型不符 | 严格 P | 严格 R | 严格 F1 | 宽松 P | 宽松 R | 宽松 F1 | 幻觉端点率(raw) | 成本 (CNY) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for system, runs in sorted(results.items()):
        for run_id, block in sorted(runs.items()):
            ent = block.get("entity") or {}
            rel_ent = ent.get("relaxed") or {}
            hal = (block.get("hallucinated_endpoints") or {}).get("rate")
            c_blk = block.get("cost") or {}
            cny = c_blk.get("cny", c_blk.get("usd"))
            cny_txt = f"¥{cny:.4f}" if isinstance(cny, (int, float)) else "—"
            lines.append(
                f"| {system} | {run_id} "
                f"| {ent.get('tp', 0)}/{ent.get('fp', 0)}/{ent.get('fn', 0)} "
                f"| {ent.get('type_errors', 0)} "
                f"| {_fmt_f(ent.get('precision'))} | {_fmt_f(ent.get('recall'))} | {_fmt_f(ent.get('f1'))} "
                f"| {_fmt_f(rel_ent.get('precision'))} | {_fmt_f(rel_ent.get('recall'))} | {_fmt_f(rel_ent.get('f1'))} "
                f"| {_fmt_f(hal)} | {cny_txt} |"
            )
    return "\n".join(lines) + "\n"


def render_e1_relations(results: dict) -> str:
    """按 2026-11-27 审查决策 6.D2 + M1 渲染 E1 关系轨四部分表格：
    1) 主表：前置端点对匹配率 + 无向端点对 P / R / F1（谓词无关，全部系统参与，P 与 R 分列；
       P 的分母是系统去重后的端点对数，同一对实体的多条谓词边只算一对）；
    2) 补充表：同契约三元组 P / R / F1（未提供受控词表的系统显式标 `n/a（未使用受控词表）`，绝不写 `0.00`）；
    3) 结构属性栏：关系条数、端点对数、每对平均边数、不同谓词写法数、关系类型复用率、词表覆盖率、
       字面 `unmapped` 占比（只解释不计分）；
    4) 附录诊断：两端均对齐子集条件三元组 F1 与未命中原因分解。
    """
    main_lines = [
        "# E1 关系轨评分报告（6.D2 口径：端点对主表 + 同契约三元组 + 结构属性）",
        "",
        "## 1. 主表：前置端点匹配率与无向端点对 P / R / F1（谓词无关，全系统可比）",
        "",
        "| 系统 | 轮次 | 金标端点对匹配率 | 系统端点对数 | 端点对 TP | 端点对 P | 端点对 R | 端点对 F1 | 两端已对齐条件 R |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    trip_lines = [
        "",
        "## 2. 补充表：三元组 P / R / F1（仅限接受受控词表契约的条件）",
        "",
        "| 系统 | 轮次 | 严格 P | 严格 R | 严格 F1 | 宽松 P | 宽松 R | 宽松 F1 | 两端已对齐严格 F1 | 两端已对齐宽松 F1 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    struct_lines = [
        "",
        "## 3. 结构有效性属性栏（仅解释图谱形态，不作准确率计分或排序）",
        "",
        "| 系统 | 轮次 | 词表契约状态 | 关系条数 | 端点对数 | 每对平均边数 | 谓词写法数 | 关系类型复用率 | 受控词表覆盖率 | 字面 `unmapped` 占比 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    diag_lines = [
        "",
        "## 4. 附录：误差归因诊断（金标关系未命中原因分解）",
        "",
        "| 系统 | 轮次 | 端点未对齐 | 已对齐三元组总数 | 严格命中 | 仅宽松命中 | 谓词/方向不符 | 已对齐但无边 |",
        "|---|---|---|---|---|---|---|---|",
    ]

    for system, runs in sorted(results.items()):
        for run_id, block in sorted(runs.items()):
            rel = block.get("relation") or {}
            ea = rel.get("endpoint_alignment") or {}
            ep = rel.get("endpoint_pair") or {}
            sv = rel.get("structural_validity") or {}
            attr = rel.get("error_attribution") or {}

            main_lines.append(
                f"| {system} | {run_id} "
                f"| {_fmt_f(ea.get('gold_pair_align_rate'))} ({ea.get('gold_unique_pairs_aligned', 0)}/{ea.get('gold_unique_pairs_total', 0)}) "
                f"| {ep.get('sys_pairs_total', 0)} "
                f"| {ep.get('tp', 0)} "
                f"| {_fmt_f(ep.get('precision'))} "
                f"| {_fmt_f(ep.get('recall'))} "
                f"| {_fmt_f(ep.get('f1'))} "
                f"| {_fmt_f(ep.get('recall_given_aligned'))} |"
            )

            if rel.get("triplet_applicable", True) and rel.get("strict") is not None:
                st = rel["strict"]
                le = rel["lenient"]
                at = rel.get("aligned_triplet") or {}
                at_st = (at.get("strict") or {}).get("f1")
                at_le = (at.get("lenient") or {}).get("f1")
                trip_lines.append(
                    f"| {system} | {run_id} "
                    f"| {_fmt_f(st.get('precision'))} | {_fmt_f(st.get('recall'))} | {_fmt_f(st.get('f1'))} "
                    f"| {_fmt_f(le.get('precision'))} | {_fmt_f(le.get('recall'))} | {_fmt_f(le.get('f1'))} "
                    f"| {_fmt_f(at_st)} | {_fmt_f(at_le)} |"
                )
            else:
                na = rel.get("triplet_na_reason") or "n/a（未使用受控词表）"
                trip_lines.append(
                    f"| {system} | {run_id} | {na} | {na} | {na} | {na} | {na} | {na} | {na} | {na} |"
                )

            cov = sv.get("vocab_coverage_rate")
            if cov is None:
                cov_txt = "—"
            elif not rel.get("schema_constrained", True):
                cov_txt = f"n/a（未使用受控词表；字面重合 {cov:.1%}）"
            else:
                cov_txt = f"{cov:.1%} ({sv.get('in_vocab_count', 0)}/{sv.get('total_relations', 0)})"

            unmap_rate = sv.get("literal_unmapped_rate")
            unmap_txt = (
                f"{unmap_rate:.1%} ({sv.get('literal_unmapped_count', 0)})"
                if isinstance(unmap_rate, (int, float)) else "—"
            )
            reuse = sv.get("predicate_reuse_ratio")
            reuse_txt = f"{reuse:.2f}x" if isinstance(reuse, (int, float)) else "—"
            edges = ep.get("edges_per_pair")
            edges_txt = f"{edges:.2f}x" if isinstance(edges, (int, float)) else "—"
            struct_lines.append(
                f"| {system} | {run_id} | {sv.get('schema_status', '')} "
                f"| {sv.get('total_relations', 0)} | {ep.get('sys_pairs_total', 0)} | {edges_txt} "
                f"| {sv.get('unique_predicates', 0)} "
                f"| {reuse_txt} | {cov_txt} | {unmap_txt} |"
            )

            if rel.get("schema_constrained", True):
                diag_lines.append(
                    f"| {system} | {run_id} | {attr.get('endpoint_unaligned', 0)} "
                    f"| {attr.get('aligned_triplets_total', 0)} "
                    f"| {attr.get('matched_strict', 0)} "
                    f"| {attr.get('matched_lenient_only', 0)} "
                    f"| {attr.get('wrong_predicate_or_direction', 0)} "
                    f"| {attr.get('missing_edge', 0)} |"
                )
            else:
                diag_lines.append(
                    f"| {system} | {run_id} | {attr.get('endpoint_unaligned', 0)} "
                    f"| {attr.get('aligned_triplets_total', 0)} "
                    f"| n/a | n/a | n/a（有端点边 {attr.get('has_endpoint_edge', 0)}） "
                    f"| {attr.get('missing_edge', 0)} |"
                )

    return "\n".join(main_lines + trip_lines + struct_lines + diag_lines) + "\n"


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
