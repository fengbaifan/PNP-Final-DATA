"""E2 建成知识库五层抽样审计评分器（spec §6.1–6.2 + 路线 2 双源污染闭环）。

读取人工审定后的 `experiments/data/audit/{entities,statements,relations,decisions,fields}.csv`
与抽样元数据 `_meta.json`（含全库各层母体分布 `strata_population`），确定性输出：
1. 各层各项指标的样本精确比例 + Wilson 95% 置信区间；
2. 基于母体分层权重的无偏总体估计（Stratified Horvitz–Thompson / Cochran 分层估计量 + 有限母体校正方差），
   消除 `decisions`（固定配额 conflict=8）与 `fields`（固定配额 book=150, external=100）非等概抽样偏差；
3. `relations` 与 `fields` 层的 `origin=book` vs `origin=external` 分口径独立准确率，以及
   `fields.origin_correct` 跨源零污染率（直接验证论文贡献三：外部补足不污染书内口径）。
4. 防线：审计表里有行所属的层在 `_meta.json` 的 `strata_population` 中没有计数时直接报错——审计表与
   母体计数必须同源；知识表变化后应重新生成审计表，而不是修补计数。
"""
from __future__ import annotations

import argparse
import json
import math
from collections import defaultdict
from pathlib import Path

from experiments.expkit.analysis import reportgen, stats
from experiments.expkit.freeze import inputs

DEFAULT_LAYERS_CFG = Path(__file__).resolve().parents[1] / "configs" / "layers.json"


def _norm(v: object) -> str:
    return str(v or "").strip().lower()


def _strata_key(row: dict, strata_cols: list[str]) -> str:
    return "|".join(str(row.get(c, "?")) for c in strata_cols)


def _metric_stat(
    rows: list[dict],
    eval_fn,
    *,
    strata_cols: list[str] | None = None,
    strata_pop: dict[str, int] | None = None,
) -> dict:
    """计算单项指标的未加权样本统计（含 Wilson 95% CI）及可选分层加权母体估计。

    eval_fn(row) -> float | None：返回 None 表示该行未审定或不适用（如 qualifiers_ok=='na'），不进分母；
    返回 0.0 / 0.5 / 1.0 计入分母。
    """
    scored: list[tuple[str, float]] = []
    for r in rows:
        val = eval_fn(r)
        if val is None:
            continue
        sk = _strata_key(r, strata_cols) if strata_cols else "_"
        scored.append((sk, float(val)))

    if strata_cols and strata_pop:
        # 审计表与母体计数必须同源：样本里有层在 strata_population 中没有计数（典型原因是知识表已变而
        # _meta.json 未随表重新生成），加权估计会把这些行悄悄剔除后照常出数，所以不论是否已裁定一律报错。
        row_keys = [_strata_key(r, strata_cols) for r in rows]
        orphan = sorted({k for k in row_keys if strata_pop.get(k, 0) <= 0})
        if orphan:
            raise ValueError(
                f"审计表有 {sum(1 for k in row_keys if strata_pop.get(k, 0) <= 0)} 行所属的层在 _meta.json 的 "
                f"strata_population 里没有计数：{orphan[:8]}。审计表与母体计数不同源，分层加权估计不可用；"
                "请按当前知识表重新生成审计表（expkit.audit.sheets.build_sheets，同 seed），不要手工修补计数。")

    n = len(scored)
    if n == 0:
        return {
            "n_adjudicated": 0,
            "n_total_rows": len(rows),
            "pending_adjudication": True,
            "sample_rate": None,
            "wilson95": None,
            "stratified_rate": None,
            "stratified_ci95": None,
        }

    vals = [v for _, v in scored]
    raw_sum = sum(vals)
    sample_rate = raw_sum / n
    is_binary = all(v in (0.0, 1.0) for v in vals)
    w_ci = list(stats.wilson_ci(int(round(raw_sum)), n)) if is_binary else None

    strat_rate = None
    strat_ci = None
    if strata_cols and strata_pop:
        by_stratum: dict[str, list[float]] = defaultdict(list)
        for sk, v in scored:
            by_stratum[sk].append(v)
        covered_pop = sum(strata_pop.get(sk, 0) for sk in by_stratum if strata_pop.get(sk, 0) > 0)
        if covered_pop > 0:
            weighted_mean = 0.0
            var_sum = 0.0
            for sk, s_vals in by_stratum.items():
                nh_pop = strata_pop.get(sk, 0)
                if nh_pop <= 0:
                    continue
                mh = len(s_vals)
                wh = nh_pop / covered_pop
                yh = sum(s_vals) / mh
                weighted_mean += wh * yh
                if mh > 1 and nh_pop > 1:
                    fpc = max(0.0, 1.0 - (mh / nh_pop))
                    s2 = sum((x - yh) ** 2 for x in s_vals) / (mh - 1)
                    var_sum += (wh ** 2) * fpc * (s2 / mh)
            strat_rate = round(weighted_mean, 6)
            se = math.sqrt(max(0.0, var_sum))
            strat_ci = [
                round(max(0.0, weighted_mean - 1.959964 * se), 6),
                round(min(1.0, weighted_mean + 1.959964 * se), 6),
            ]

    return {
        "n_adjudicated": n,
        "n_total_rows": len(rows),
        "pending_adjudication": n < len(rows),
        "positive_sum": round(raw_sum, 4),
        "sample_rate": round(sample_rate, 6),
        "wilson95": [round(x, 6) for x in w_ci] if w_ci else None,
        "stratified_rate": strat_rate,
        "stratified_ci95": strat_ci,
    }


def _ok_wrong(col: str):
    def _fn(r: dict) -> float | None:
        v = _norm(r.get(col))
        if v == "ok":
            return 1.0
        if v == "wrong":
            return 0.0
        return None
    return _fn


def _yes_no(col: str):
    def _fn(r: dict) -> float | None:
        v = _norm(r.get(col))
        if v == "yes":
            return 1.0
        if v == "no":
            return 0.0
        return None
    return _fn


def score_audit(audit_dir: Path | str, layers_cfg_path: Path | str = DEFAULT_LAYERS_CFG) -> dict:
    """汇总 E2 五层抽样审计结果与 book/external 双源分口径统计。"""
    adir = Path(audit_dir)
    lcfg = json.loads(Path(layers_cfg_path).read_text(encoding="utf-8"))["layers"]
    meta_path = adir / "_meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {"layers": {}}

    def _load_layer(name: str) -> tuple[list[dict], list[str], dict[str, int]]:
        csv_p = adir / f"{name}.csv"
        rows = inputs.read_csv_rows(csv_p) if csv_p.exists() else []
        if lcfg.get(name, {}).get("derive_chapter_from") and rows and "chapter" not in rows[0]:
            import re
            col = lcfg[name]["derive_chapter_from"]
            for r in rows:
                m = re.match(r"^chp-(\d+)", str(r.get(col, "")))
                r["chapter"] = str(int(m.group(1))) if m else "?"
        strata_cols = lcfg.get(name, {}).get("strata", [])
        strata_pop = (meta.get("layers", {}).get(name, {}) or {}).get("strata_population", {})
        return rows, strata_cols, strata_pop

    out: dict = {"seed": meta.get("seed"), "layers": {}, "origin_split": {}}

    # 1) entities（含 6.D3 建成库边界错误 merge / split 描述性占比，报 Wilson CI 与分层加权率，不作跨系统比较）
    e_rows, e_sc, e_pop = _load_layer("entities")
    out["layers"]["entities"] = {
        "type_ok": _metric_stat(e_rows, _ok_wrong("type_ok"), strata_cols=e_sc, strata_pop=e_pop),
        "boundary_ok": _metric_stat(
            e_rows,
            lambda r: 1.0 if _norm(r.get("boundary_verdict")) == "ok"
            else (0.0 if _norm(r.get("boundary_verdict")) in ("merge", "split") else None),
            strata_cols=e_sc, strata_pop=e_pop,
        ),
        "boundary_merge_error": _metric_stat(
            e_rows,
            lambda r: 1.0 if _norm(r.get("boundary_verdict")) == "merge"
            else (0.0 if _norm(r.get("boundary_verdict")) in ("ok", "split") else None),
            strata_cols=e_sc, strata_pop=e_pop,
        ),
        "boundary_split_error": _metric_stat(
            e_rows,
            lambda r: 1.0 if _norm(r.get("boundary_verdict")) == "split"
            else (0.0 if _norm(r.get("boundary_verdict")) in ("ok", "merge") else None),
            strata_cols=e_sc, strata_pop=e_pop,
        ),
        "entity_strict_ok": _metric_stat(
            e_rows,
            lambda r: (
                1.0 if (_norm(r.get("type_ok")) == "ok" and _norm(r.get("boundary_verdict")) == "ok")
                else (
                    0.0 if (
                        _norm(r.get("type_ok")) in ("ok", "wrong")
                        and _norm(r.get("boundary_verdict")) in ("ok", "merge", "split")
                    ) else None
                )
            ),
            strata_cols=e_sc, strata_pop=e_pop,
        ),
    }

    # 2) statements
    s_rows, s_sc, s_pop = _load_layer("statements")
    out["layers"]["statements"] = {
        "claim_faithful_strict": _metric_stat(
            s_rows,
            lambda r: 1.0 if _norm(r.get("claim_faithful")) == "yes"
            else (0.0 if _norm(r.get("claim_faithful")) in ("no", "partial") else None),
            strata_cols=s_sc, strata_pop=s_pop,
        ),
        "claim_faithful_graded": _metric_stat(
            s_rows,
            lambda r: 1.0 if _norm(r.get("claim_faithful")) == "yes"
            else (0.5 if _norm(r.get("claim_faithful")) == "partial"
                  else (0.0 if _norm(r.get("claim_faithful")) == "no" else None)),
            strata_cols=s_sc, strata_pop=s_pop,
        ),
        "qualifiers_ok": _metric_stat(s_rows, _ok_wrong("qualifiers_ok"), strata_cols=s_sc, strata_pop=s_pop),
        "span_ok": _metric_stat(s_rows, _ok_wrong("span_ok"), strata_cols=s_sc, strata_pop=s_pop),
    }

    # 3) relations（含 book vs external 分口径）
    r_rows, r_sc, r_pop = _load_layer("relations")

    def _rel_block(sub_rows: list[dict], pop_map: dict[str, int] | None) -> dict:
        return {
            "verdict_accept": _metric_stat(
                sub_rows,
                lambda r: 1.0 if _norm(r.get("verdict")) == "accept"
                else (0.0 if _norm(r.get("verdict")) in ("fix", "reject") else None),
                strata_cols=r_sc, strata_pop=pop_map,
            ),
            "verdict_accept_or_fix": _metric_stat(
                sub_rows,
                lambda r: 1.0 if _norm(r.get("verdict")) in ("accept", "fix")
                else (0.0 if _norm(r.get("verdict")) == "reject" else None),
                strata_cols=r_sc, strata_pop=pop_map,
            ),
            "endpoints_ok": _metric_stat(sub_rows, _ok_wrong("endpoints_ok"), strata_cols=r_sc, strata_pop=pop_map),
            "predicate_ok": _metric_stat(sub_rows, _ok_wrong("predicate_ok"), strata_cols=r_sc, strata_pop=pop_map),
            "direction_ok": _metric_stat(sub_rows, _ok_wrong("direction_ok"), strata_cols=r_sc, strata_pop=pop_map),
            "qualifiers_ok": _metric_stat(sub_rows, _ok_wrong("qualifiers_ok"), strata_cols=r_sc, strata_pop=pop_map),
            "evidence_ok": _metric_stat(sub_rows, _ok_wrong("evidence_ok"), strata_cols=r_sc, strata_pop=pop_map),
        }

    out["layers"]["relations"] = _rel_block(r_rows, r_pop)
    out["origin_split"]["relations"] = {
        orig: _rel_block(
            [r for r in r_rows if _norm(r.get("origin")) == orig],
            {k: v for k, v in r_pop.items() if k.endswith(f"|{orig}")},
        )
        for orig in ("book", "external")
    }

    # 4) decisions（含 same/new/conflict 子层）
    d_rows, d_sc, d_pop = _load_layer("decisions")
    out["layers"]["decisions"] = {
        "verdict_agree": _metric_stat(
            d_rows,
            lambda r: 1.0 if _norm(r.get("verdict")) == "agree"
            else (0.0 if _norm(r.get("verdict")) == "disagree" else None),
            strata_cols=d_sc, strata_pop=d_pop,
        ),
        "identity_ok": _metric_stat(d_rows, _ok_wrong("identity_ok"), strata_cols=d_sc, strata_pop=d_pop),
        "by_decision": {
            dec: _metric_stat(
                [r for r in d_rows if _norm(r.get("decision")) == dec],
                lambda r: 1.0 if _norm(r.get("verdict")) == "agree"
                else (0.0 if _norm(r.get("verdict")) == "disagree" else None),
            )
            for dec in ("same", "new", "conflict")
        },
    }

    # 5) fields（含 book vs external 支持率与跨源零污染率 origin_correct）
    f_rows, f_sc, f_pop = _load_layer("fields")

    def _fld_block(sub_rows: list[dict], pop_map: dict[str, int] | None = None) -> dict:
        return {
            "value_supported": _metric_stat(sub_rows, _yes_no("value_supported"), strata_cols=f_sc, strata_pop=pop_map),
            "origin_correct": _metric_stat(sub_rows, _yes_no("origin_correct"), strata_cols=f_sc, strata_pop=pop_map),
        }

    out["layers"]["fields"] = _fld_block(f_rows, f_pop)
    out["origin_split"]["fields"] = {
        orig: _fld_block([r for r in f_rows if _norm(r.get("origin")) == orig])
        for orig in ("book", "external")
    }
    return out


def write_outputs(summary: dict, out_dir: Path | str) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "audit_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (out / "audit_summary.md").write_text(reportgen.render_e2(summary), encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="E2 建成知识库五层抽样审计统计与双源零污染评分器")
    ap.add_argument("--audit", default="experiments/data/audit", help="审计表目录")
    ap.add_argument("--layers", default=str(DEFAULT_LAYERS_CFG), help="层规格配置文件")
    ap.add_argument("--out", required=True, help="输出目录（如 experiments/data/output/scores/adjudicated/e2）")
    args = ap.parse_args(argv)
    summary = score_audit(args.audit, args.layers)
    write_outputs(summary, args.out)
    print(f"E2 audit summary written: {Path(args.out) / 'audit_summary.json'}")


if __name__ == "__main__":
    main()
