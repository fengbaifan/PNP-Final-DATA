r"""ESWA 论文正式汇总表、成对统计检验（Bootstrap / McNemar / Holm）与错误诊断单生成器。

打通从分散评分 JSON（`rule_layer.json`、`fact-retention-summary.json`、`evidence-support.csv`、
`e3/rule`、`e3/judge`、`audit_summary.json`）到论文可投稿表格与 Debug 诊断视图的“最后一公里”：

1. 多轮聚合（均值 ± 标准差 + 轮间极差 $\Delta_{\text{noise}}$）并按 `configs/matrix.yaml` 阶梯排序、按模型轨分层；
2. 接线 `expkit.analysis.stats`：
   - E1 各窗口段上的 `paired_cluster_bootstrap` 95% CI 与双侧配对 p 值 + 指标族内 `holm` 步降校正；
   - E3 固定 120 题上的 `mcnemar_exact` 配对检验 + `holm` 校正 + 上下文预算并列披露；
3. M14 消融归因表：自动计算相对 `Ours-Full` 的 $\Delta$ 并判定是否越过 `Ours-Full` 多轮噪声极差门槛；
4. 错误案例诊断单（`error_diagnosis.md`）：拆分实体类型误判、漏抽实体、关系三类未命中（端点未配对 / 漏边 / 谓词不符），
   直接辅助提示词与规则调优。
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
from pathlib import Path

from experiments.expkit import matrix, run_bundle
from experiments.expkit.analysis import metrics, stats
from experiments.expkit.eval import window_scope
from experiments.expkit.freeze import inputs
from experiments.expkit.match import match_table
from experiments.scoring import qa_rule


def _fmt_mean_std(vals: list[float], *, digits: int = 4) -> str:
    if not vals:
        return "—"
    m = statistics.fmean(vals)
    if len(vals) == 1:
        return f"{m:.{digits}f}"
    sd = statistics.stdev(vals)
    return f"{m:.{digits}f} ± {sd:.{digits}f}"


def _fmt_ci(ci: tuple[float, float] | list[float] | None, *, digits: int = 4) -> str:
    if not ci or len(ci) < 2:
        return "—"
    return f"[{ci[0]:.{digits}f}, {ci[1]:.{digits}f}]"


def _fmt_p(p: float | None) -> str:
    if p is None:
        return "—"
    if p < 0.0001:
        return "<0.0001"
    return f"{p:.4f}"


def _split_sys_key(sys_key: str) -> tuple[str, str]:
    if "/" in sys_key:
        trk, sname = sys_key.split("/", 1)
        return trk, sname
    return "", sys_key


def _load_optional_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _load_evidence_support(e1_dir: Path) -> dict[str, dict]:
    p = e1_dir / "evidence-support.csv"
    if not p.is_file():
        return {}
    out: dict[str, dict] = {}
    for r in inputs.read_csv_rows(p):
        rate_s = str(r.get("rate") or "").strip()
        out[r["system"]] = {
            "n": int(r.get("n") or 0),
            "rate": float(rate_s) if rate_s else None,
            "note": r.get("note", ""),
        }
    return out


def aggregate_e1_systems(scores_e1_dir: Path | str) -> list[dict]:
    """聚合 `scores/<version>/e1/` 下多评分器产物，按 (track, matrix.order) 返回系统级汇总行。"""
    e1 = Path(scores_e1_dir)
    rule_data = _load_optional_json(e1 / "rule_layer.json")
    fr_data = _load_optional_json(e1 / "fact-retention-summary.json")
    ev_data = _load_evidence_support(e1)
    sys_specs = matrix.load_systems()

    rows: list[dict] = []
    for sys_key, runs_map in rule_data.items():
        if not isinstance(runs_map, dict) or not runs_map:
            continue
        trk_from_key, base_sys = _split_sys_key(sys_key)
        sample_blk = next(iter(runs_map.values()))
        track = trk_from_key or str(sample_blk.get("track") or "")
        spec = sys_specs.get(base_sys)
        schema_ok = spec.schema_constrained if spec else matrix.is_schema_constrained(base_sys)
        line_ev_ok = spec.line_evidence if spec else matrix.has_line_evidence(base_sys)

        ent_f1s, ent_ps, ent_rs, ent_rel_f1s, type_errs = [], [], [], [], []
        pair_ps, pair_rs, pair_f1s, pair_r_aligned = [], [], [], []
        trip_st_f1s, trip_le_f1s = [], []
        ev_locs, hal_raws, costs_cny = [], [], []
        fr_struct, fr_full, fr_cond_ep = [], [], []

        for rid, blk in sorted(runs_map.items()):
            ent = blk.get("entity") or {}
            ent_ps.append(float(ent.get("precision", 0.0)))
            ent_rs.append(float(ent.get("recall", 0.0)))
            ent_f1s.append(float(ent.get("f1", 0.0)))
            ent_rel_f1s.append(float((ent.get("relaxed") or {}).get("f1", 0.0)))
            type_errs.append(int(ent.get("type_errors", 0)))

            rel = blk.get("relation") or {}
            ep = rel.get("endpoint_pair") or {}
            pair_ps.append(float(ep.get("precision", 0.0)))
            pair_rs.append(float(ep.get("recall", 0.0)))
            pair_f1s.append(float(ep.get("f1", 0.0)))
            pair_r_aligned.append(float(ep.get("recall_given_aligned", 0.0)))

            if schema_ok and rel.get("strict") is not None:
                trip_st_f1s.append(float(rel["strict"].get("f1", 0.0)))
                trip_le_f1s.append(float((rel.get("lenient") or {}).get("f1", 0.0)))

            loc = blk.get("evidence_localization")
            if loc and loc.get("rate") is not None:
                ev_locs.append(float(loc["rate"]))

            hal = blk.get("hallucinated_endpoints")
            if hal and hal.get("rate") is not None:
                hal_raws.append(float(hal["rate"]))

            c_blk = blk.get("cost") or {}
            c_val = c_blk.get("cny", c_blk.get("usd"))
            if isinstance(c_val, (int, float)):
                costs_cny.append(float(c_val))

            fr_blk = fr_data.get(f"{sys_key}/{rid}") or fr_data.get(f"{base_sys}/{rid}")
            if isinstance(fr_blk, dict):
                if "structure_only" in fr_blk:
                    fr_struct.append(float(fr_blk["structure_only"]["fact_retention_rate"]))
                    fr_full.append(float(fr_blk["full_subgraph"]["fact_retention_rate"]))
                elif fr_blk.get("fact_retention_rate") is not None:
                    rate_v = float(fr_blk["fact_retention_rate"])
                    if fr_blk.get("include_descriptions") is False:
                        fr_struct.append(rate_v)
                    else:
                        fr_full.append(rate_v)
                cep = fr_blk.get("conditional_epistemic_fidelity_rate")
                if cep is not None:
                    fr_cond_ep.append(float(cep))

        ev_sup = ev_data.get(sys_key) or ev_data.get(base_sys) or {}
        rows.append({
            "sys_key": sys_key,
            "track": track,
            "system": base_sys,
            "order": spec.order if spec else 999,
            "group": spec.group if spec else "other",
            "schema_constrained": schema_ok,
            "line_evidence": line_ev_ok,
            "n_rounds": len(runs_map),
            "run_ids": sorted(runs_map.keys()),
            "entity_strict_p_vals": ent_ps,
            "entity_strict_r_vals": ent_rs,
            "entity_strict_f1_vals": ent_f1s,
            "entity_strict_f1_mean": statistics.fmean(ent_f1s) if ent_f1s else None,
            "entity_strict_f1_range": (max(ent_f1s) - min(ent_f1s)) if len(ent_f1s) > 1 else 0.0,
            "entity_relaxed_f1_vals": ent_rel_f1s,
            "entity_relaxed_f1_mean": statistics.fmean(ent_rel_f1s) if ent_rel_f1s else None,
            "type_errors_mean": statistics.fmean(type_errs) if type_errs else 0.0,
            "rel_pair_p_vals": pair_ps,
            "rel_pair_r_vals": pair_rs,
            "rel_pair_f1_vals": pair_f1s,
            "rel_pair_f1_mean": statistics.fmean(pair_f1s) if pair_f1s else None,
            "rel_pair_f1_range": (max(pair_f1s) - min(pair_f1s)) if len(pair_f1s) > 1 else 0.0,
            "rel_pair_r_aligned_vals": pair_r_aligned,
            "triplet_strict_f1_vals": trip_st_f1s,
            "triplet_strict_f1_mean": statistics.fmean(trip_st_f1s) if trip_st_f1s else None,
            "triplet_lenient_f1_vals": trip_le_f1s,
            "fact_retention_struct_vals": fr_struct,
            "fact_retention_full_vals": fr_full,
            "cond_epistemic_vals": fr_cond_ep,
            "evidence_loc_vals": ev_locs,
            "evidence_support_rate": ev_sup.get("rate") if line_ev_ok else None,
            "hallucinated_raw_vals": hal_raws,
            "cost_cny_vals": costs_cny,
            "cost_cny_mean": statistics.fmean(costs_cny) if costs_cny else None,
        })

    rows.sort(key=lambda r: (r["track"], r["order"], r["system"]))
    return rows


def compute_segment_bootstrap_stats(
    runs_root: Path | str,
    gold_dir: Path | str,
    windows_dir: Path | str,
    *,
    n_boot: int = 1000,
    seed: int = 20261128,
) -> dict[str, dict]:
    """在 37 个窗口段上执行成对块重采样 Bootstrap（M15），并按指标族做 Holm 多重比较校正。

    取每个系统首轮代表运行（`r1*`）计算 37 段重采样 95% CI，并在同轨内对锚点系统
    （优先 `Ours-Full`，未运行时取排序末位主系统）计算成对差值双侧 p 值与族内 Holm 校正 p 值。
    """
    rroot, gdir, wdir = Path(runs_root), Path(gold_dir), Path(windows_dir)
    if not (rroot.is_dir() and gdir.is_dir() and wdir.is_dir()):
        return {}
    if not ((gdir / "entities.csv").is_file() and (gdir / "relations.csv").is_file() and (gdir / "entity_matches.csv").is_file()):
        return {}

    seg_rows: list[dict] = []
    for p in sorted(wdir.glob("windows-ch*.csv")):
        seg_rows.extend(inputs.read_csv_rows(p))
    if not seg_rows:
        return {}
    seg_ids = [r["segment_id"] for r in seg_rows]
    seg_norm_by_id = {r["segment_id"]: window_scope._norm_space(r.get("text", "")) for r in seg_rows}

    gold_ents = {r["gold_id"]: r for r in inputs.read_csv_rows(gdir / "entities.csv")}
    gold_rels = inputs.read_csv_rows(gdir / "relations.csv")
    gold_matches = inputs.read_csv_rows(gdir / "entity_matches.csv")

    # 金标实体与金标端点对 -> 所属窗口段集合
    gold_ent_segs: dict[str, set[str]] = {}
    for gid, row in gold_ents.items():
        sids = {x.strip() for x in str(row.get("segment_ids") or "").split(";") if x.strip()}
        gold_ent_segs[gid] = sids & set(seg_ids) if sids else set()
    gold_pair_segs: dict[tuple[str, str], set[str]] = {}
    for gr in gold_rels:
        pair = metrics._unordered_pair(gr["subj"], gr["obj"])
        sids = {x.strip() for x in str(gr.get("segment_id") or gr.get("segment_ids") or "").split(";") if x.strip()}
        if not sids:
            sids = gold_ent_segs.get(gr["subj"], set()) | gold_ent_segs.get(gr["obj"], set())
        gold_pair_segs.setdefault(pair, set()).update(sids & set(seg_ids))

    refs, multi_track = run_bundle.iter_e1_runs(rroot, strict_rounds=False)
    rep_refs: dict[str, run_bundle.RunRef] = {}
    for ref in refs:
        sk = ref.system_key(multi_track)
        if sk not in rep_refs:
            rep_refs[sk] = ref

    # 预计算每系统首轮在各 segment 上的精确可加和 (tp, fp, fn) 贡献（全集求和与 rule_layer 点估计严格恒等）
    win_groups = match_table.partition_gold_by_window(gold_ents, wdir, gold_rels)
    unique_gold_pairs: list[tuple[str, str]] = []
    seen_gp: set[tuple[str, str]] = set()
    for gr in gold_rels:
        gp = metrics._unordered_pair(gr["subj"], gr["obj"])
        if gp not in seen_gp:
            seen_gp.add(gp)
            unique_gold_pairs.append(gp)

    sys_eval_fns: dict[str, dict] = {}
    for sk, ref in rep_refs.items():
        try:
            proj = window_scope.project_run_to_window(ref.run_dir, wdir, write_membership=False)
            b = run_bundle.load_run_bundle(ref.run_dir)
            if win_groups is not None:
                pairs = []
                ent_tp_segs: dict[str, float] = {s: 0.0 for s in seg_ids}
                ent_fp_segs: dict[str, float] = {s: 0.0 for s in seg_ids}
                ent_fn_segs: dict[str, float] = {s: 0.0 for s in seg_ids}
                unit_text_by_id = {
                    str(u.get("unit_id", "")): window_scope._norm_space(u.get("text", ""))
                    for u in b.source_units
                }
                for ch, ch_gold_ents in win_groups:
                    proj_ch = window_scope.project_run_to_window(
                        ref.run_dir, wdir, chapters=(ch,), write_membership=False
                    )
                    m_ch = match_table.confirmed_pairs_for_run(
                        gold_matches, ref.system, ref.run_id, proj_ch["entities"],
                        track=ref.track, gold_entities=ch_gold_ents, allow_empty_landed=True,
                    )
                    pairs.extend(m_ch)
                    ch_sids = [s for s in seg_ids if f"chp-{ch}:" in s or s.startswith(f"ch{ch}")] or seg_ids
                    matched_g_ch = {m["gold_id"] for m in m_ch}
                    matched_s_ch = {m["sys_id"] for m in m_ch}
                    for m in m_ch:
                        gid, esid = m["gold_id"], m["sys_id"]
                        if gid in ch_gold_ents and esid in proj_ch["entities"]:
                            if ch_gold_ents[gid].get("type") == proj_ch["entities"][esid].get("type"):
                                gsegs = list(gold_ent_segs.get(gid) or [ch_sids[0]])
                                for s in gsegs:
                                    ent_tp_segs[s] += 1.0 / len(gsegs)
                    for gid in ch_gold_ents:
                        if gid not in matched_g_ch:
                            gsegs = list(gold_ent_segs.get(gid) or [ch_sids[0]])
                            for s in gsegs:
                                ent_fn_segs[s] += 1.0 / len(gsegs)
                    for esid, erow in proj_ch["entities"].items():
                        if esid in matched_s_ch:
                            continue
                        uids = run_bundle.split_ids(proj_ch["entity_meta"].get(esid, {}).get("source_units", ""))
                        msegs = [
                            s for s in ch_sids
                            if any(
                                u == s or (unit_text_by_id.get(u) and (seg_norm_by_id[s] in unit_text_by_id[u] or unit_text_by_id[u] in seg_norm_by_id[s]))
                                for u in uids
                            )
                        ]
                        if not msegs:
                            nm = window_scope._norm_space(erow.get("name", ""))
                            msegs = [s for s in ch_sids if nm and nm in seg_norm_by_id[s]] or ch_sids
                        for s in msegs:
                            ent_fp_segs[s] += 1.0 / len(msegs)
                ent_counts_by_seg = {
                    s: (ent_tp_segs[s], ent_fp_segs[s], ent_fn_segs[s]) for s in seg_ids
                }
            else:
                pairs = match_table.confirmed_pairs_for_run(
                    gold_matches, ref.system, ref.run_id, proj["entities"], track=ref.track
                )
                unit_text_by_id = {
                    str(u.get("unit_id", "")): window_scope._norm_space(u.get("text", ""))
                    for u in b.source_units
                }
                ent_tp_segs = {s: 0.0 for s in seg_ids}
                ent_fp_segs = {s: 0.0 for s in seg_ids}
                ent_fn_segs = {s: 0.0 for s in seg_ids}
                matched_g = {m["gold_id"] for m in pairs}
                matched_s = {m["sys_id"] for m in pairs}
                for m in pairs:
                    gid, esid = m["gold_id"], m["sys_id"]
                    if gid in gold_ents and esid in proj["entities"]:
                        if gold_ents[gid].get("type") == proj["entities"][esid].get("type"):
                            gsegs = list(gold_ent_segs.get(gid) or [seg_ids[0]])
                            for s in gsegs:
                                ent_tp_segs[s] += 1.0 / len(gsegs)
                for gid in gold_ents:
                    if gid not in matched_g:
                        gsegs = list(gold_ent_segs.get(gid) or [seg_ids[0]])
                        for s in gsegs:
                            ent_fn_segs[s] += 1.0 / len(gsegs)
                for esid in proj["entities"]:
                    if esid not in matched_s:
                        for s in seg_ids:
                            ent_fp_segs[s] += 1.0 / len(seg_ids)
                ent_counts_by_seg = {
                    s: (ent_tp_segs[s], ent_fp_segs[s], ent_fn_segs[s]) for s in seg_ids
                }
        except Exception:
            continue

        g2s = {m["gold_id"]: m["sys_id"] for m in pairs}

        # 关系无向端点对段级分解：与 metrics.score_relations 贪婪一对一消费完全同构，保证全集和 == 全局 TP/FP/FN
        aligned_gp_list: list[tuple[tuple[str, str], tuple[str, str]]] = []
        rel_tp_segs: dict[str, float] = {s: 0.0 for s in seg_ids}
        rel_fp_segs: dict[str, float] = {s: 0.0 for s in seg_ids}
        rel_fn_segs: dict[str, float] = {s: 0.0 for s in seg_ids}

        for gp in unique_gold_pairs:
            if gp[0] in g2s and gp[1] in g2s:
                aligned_gp_list.append((gp, metrics._unordered_pair(g2s[gp[0]], g2s[gp[1]])))
            else:
                gsegs = list(gold_pair_segs.get(gp) or [seg_ids[0]])
                for s in gsegs:
                    rel_fn_segs[s] += 1.0 / len(gsegs)

        used_gp_idx: set[int] = set()
        for sr in proj["relations"]:
            s_ep = metrics._unordered_pair(sr["subject_id"], sr["object_id"])
            matched_idx = None
            for idx_gp, (orig_gp, sys_gp) in enumerate(aligned_gp_list):
                if idx_gp not in used_gp_idx and s_ep == sys_gp:
                    matched_idx = idx_gp
                    gsegs = list(gold_pair_segs.get(orig_gp) or [seg_ids[0]])
                    for s in gsegs:
                        rel_tp_segs[s] += 1.0 / len(gsegs)
                    break
            if matched_idx is not None:
                used_gp_idx.add(matched_idx)
            else:
                ruids = run_bundle.split_ids(proj["relation_meta"].get(sr["relation_id"], {}).get("source_units", ""))
                rsegs = [
                    s for s in seg_ids
                    if any(
                        u == s or (unit_text_by_id.get(u) and (seg_norm_by_id[s] in unit_text_by_id[u] or unit_text_by_id[u] in seg_norm_by_id[s]))
                        for u in ruids
                    )
                ] or seg_ids
                for s in rsegs:
                    rel_fp_segs[s] += 1.0 / len(rsegs)

        for idx_gp, (orig_gp, _) in enumerate(aligned_gp_list):
            if idx_gp not in used_gp_idx:
                gsegs = list(gold_pair_segs.get(orig_gp) or [seg_ids[0]])
                for s in gsegs:
                    rel_fn_segs[s] += 1.0 / len(gsegs)

        rel_counts_by_seg = {
            s: (rel_tp_segs[s], rel_fp_segs[s], rel_fn_segs[s]) for s in seg_ids
        }

        def _make_f1_fn(cmap: dict[str, tuple[float, float, float]]):
            def _fn(sampled_sids: list[str]) -> float:
                tp = sum(cmap[s][0] for s in sampled_sids)
                fp = sum(cmap[s][1] for s in sampled_sids)
                fn = sum(cmap[s][2] for s in sampled_sids)
                p = tp / (tp + fp) if (tp + fp) > 0 else 0.0
                r = tp / (tp + fn) if (tp + fn) > 0 else 0.0
                return (2 * p * r / (p + r)) if (p + r) > 0 else 0.0
            return _fn

        ent_ci = stats.cluster_bootstrap_counts([ent_counts_by_seg[s] for s in seg_ids], n_boot=n_boot, seed=seed)
        rel_ci = stats.cluster_bootstrap_counts([rel_counts_by_seg[s] for s in seg_ids], n_boot=n_boot, seed=seed)
        sys_eval_fns[sk] = {
            "track": ref.track,
            "system": ref.system,
            "ent_fn": _make_f1_fn(ent_counts_by_seg),
            "rel_fn": _make_f1_fn(rel_counts_by_seg),
            "entity_f1_ci95": [round(ent_ci["f1"][0], 4), round(ent_ci["f1"][1], 4)],
            "rel_pair_f1_ci95": [round(rel_ci["f1"][0], 4), round(rel_ci["f1"][1], 4)],
            "p_entity_vs_anchor": None,
            "p_entity_holm": None,
            "p_rel_pair_vs_anchor": None,
            "p_rel_pair_holm": None,
            "anchor_system": None,
        }

    # 按模型轨分组，锚定 Ours-Full（若尚未运行则锚定 Twostage）做配对检验与族内 Holm 校正
    by_track: dict[str, list[str]] = {}
    for sk, info in sys_eval_fns.items():
        by_track.setdefault(info["track"], []).append(sk)

    for trk, sk_list in by_track.items():
        anchor_sk = next((k for k in sk_list if sys_eval_fns[k]["system"] == "Ours-Full"), None)
        if anchor_sk is None:
            anchor_sk = next((k for k in sk_list if sys_eval_fns[k]["system"] == "Twostage"), None)
        if anchor_sk is None or len(sk_list) < 2:
            continue

        peers = [k for k in sk_list if k != anchor_sk]
        ent_pvals, rel_pvals = [], []
        for pk in peers:
            res_e = stats.paired_cluster_bootstrap(
                seg_ids, sys_eval_fns[anchor_sk]["ent_fn"], sys_eval_fns[pk]["ent_fn"],
                n_boot=n_boot, seed=seed,
            )
            res_r = stats.paired_cluster_bootstrap(
                seg_ids, sys_eval_fns[anchor_sk]["rel_fn"], sys_eval_fns[pk]["rel_fn"],
                n_boot=n_boot, seed=seed,
            )
            sys_eval_fns[pk]["anchor_system"] = anchor_sk
            sys_eval_fns[pk]["p_entity_vs_anchor"] = round(res_e["p_two_sided"], 6)
            sys_eval_fns[pk]["p_rel_pair_vs_anchor"] = round(res_r["p_two_sided"], 6)
            sys_eval_fns[pk]["diff_rel_pair_ci95"] = [round(res_r["diff"][0], 4), round(res_r["diff"][1], 4)]
            ent_pvals.append(res_e["p_two_sided"])
            rel_pvals.append(res_r["p_two_sided"])

        ent_holm = stats.holm(ent_pvals)
        rel_holm = stats.holm(rel_pvals)
        for pk, eh, rh in zip(peers, ent_holm, rel_holm):
            sys_eval_fns[pk]["p_entity_holm"] = round(eh, 6)
            sys_eval_fns[pk]["p_rel_pair_holm"] = round(rh, 6)

    for info in sys_eval_fns.values():
        info.pop("ent_fn", None)
        info.pop("rel_fn", None)
    return sys_eval_fns


def build_ablation_delta_rows(agg_rows: list[dict], boot_stats: dict[str, dict]) -> list[dict]:
    """按 M14 规则构建相对 Ours-Full 的消融与交互桥对比表，自动核验多轮极差噪声门槛。"""
    out: list[dict] = []
    by_track: dict[str, list[dict]] = {}
    for r in agg_rows:
        by_track.setdefault(r["track"], []).append(r)

    target_names = {
        "SingleShot-Contract", "Twostage", "Ours-2Stage",
        "Ours-NoAlign", "Ours-NoEvidence", "Ours-NoContext",
    }
    for trk, trows in by_track.items():
        anchor = next((r for r in trows if r["system"] == "Ours-Full"), None)
        if anchor is None:
            continue
        ent_noise = float(anchor["entity_strict_f1_range"])
        rel_noise = float(anchor["rel_pair_f1_range"])
        trip_vals = anchor["triplet_strict_f1_vals"]
        trip_noise = (max(trip_vals) - min(trip_vals)) if len(trip_vals) > 1 else 0.0

        for r in trows:
            if r["system"] not in target_names:
                continue
            d_ent = (r["entity_strict_f1_mean"] - anchor["entity_strict_f1_mean"]) if (
                r["entity_strict_f1_mean"] is not None and anchor["entity_strict_f1_mean"] is not None
            ) else None
            d_rel = (r["rel_pair_f1_mean"] - anchor["rel_pair_f1_mean"]) if (
                r["rel_pair_f1_mean"] is not None and anchor["rel_pair_f1_mean"] is not None
            ) else None
            d_trip = (r["triplet_strict_f1_mean"] - anchor["triplet_strict_f1_mean"]) if (
                r["triplet_strict_f1_mean"] is not None and anchor["triplet_strict_f1_mean"] is not None
            ) else None

            binfo = boot_stats.get(r["sys_key"], {})
            p_holm = binfo.get("p_rel_pair_holm")
            if anchor["n_rounds"] < 2:
                verdict = "PENDING_3_ROUNDS（Ours-Full 需 >=2 轮建立噪声上界）"
            elif d_rel is not None and abs(d_rel) > rel_noise and (p_holm is None or p_holm < 0.05):
                verdict = "SIGNIFICANT_BEYOND_NOISE"
            else:
                verdict = "WITHIN_NOISE_OR_NS"

            out.append({
                "track": trk,
                "system": r["system"],
                "n_rounds": r["n_rounds"],
                "delta_entity_f1": round(d_ent, 4) if d_ent is not None else None,
                "anchor_entity_noise": round(ent_noise, 4),
                "delta_rel_pair_f1": round(d_rel, 4) if d_rel is not None else None,
                "anchor_rel_pair_noise": round(rel_noise, 4),
                "delta_triplet_strict_f1": round(d_trip, 4) if d_trip is not None else None,
                "anchor_triplet_noise": round(trip_noise, 4),
                "p_rel_pair_holm": p_holm,
                "m14_verdict": verdict,
            })
    return out


def build_e3_qa_report(scores_version_dir: Path | str, runs_qa_dir: Path | str | None = None) -> dict:
    """汇总 E3 六条件规则层 + 裁判层 + 上下文 token 预算，并对单跳正确率与拒答率执行配对 McNemar + Holm 校正。"""
    sdir = Path(scores_version_dir)
    rule_root = sdir / "e3" / "rule"
    judge_root = sdir / "e3" / "judge"
    raw_mat = matrix.load_raw_matrix()
    cond_order = {k: v.get("order", 99) for k, v in (raw_mat.get("qa_conditions") or {}).items()}

    cond_summaries: dict[str, dict] = {}
    single_vectors: dict[str, dict[str, int]] = {}

    if rule_root.is_dir():
        for d in sorted(rule_root.iterdir()):
            if not (d.is_dir() and (d / "summary.json").is_file()):
                continue
            sj = json.loads((d / "summary.json").read_text(encoding="utf-8"))
            cond = sj.get("condition") or d.name.split("-")[0]
            cond_summaries.setdefault(cond, {})["rule"] = sj
            if (d / "items.csv").is_file():
                vec: dict[str, int] = {}
                for row in inputs.read_csv_rows(d / "items.csv"):
                    if row.get("qtype") == "single" and str(row.get("rule_score", "")).strip() in ("0", "1"):
                        vec[row["question_id"]] = int(row["rule_score"])
                if vec:
                    single_vectors[cond] = vec

    if judge_root.is_dir():
        for d in sorted(judge_root.iterdir()):
            if not (d.is_dir() and (d / "summary.json").is_file()):
                continue
            jj = json.loads((d / "summary.json").read_text(encoding="utf-8"))
            cond = d.name
            cond_summaries.setdefault(cond, {})["judge"] = jj.get(cond) or next(iter(jj.values()), {})

    if runs_qa_dir is not None and Path(runs_qa_dir).is_dir():
        for rjson in Path(runs_qa_dir).rglob("run.json"):
            try:
                rj = json.loads(rjson.read_text(encoding="utf-8"))
                cond = rj.get("condition")
                if cond in cond_summaries and "context_budget" in rj:
                    cond_summaries[cond]["context_budget"] = rj["context_budget"]
            except Exception:
                pass

    # 配对 McNemar（以 KB 为锚点，若无 KB 则以 BookPlusKB 为锚点）
    anchor_cond = "KB" if "KB" in single_vectors else ("BookPlusKB" if "BookPlusKB" in single_vectors else None)
    mcnemar_map: dict[str, dict] = {}
    if anchor_cond:
        peers = [c for c in sorted(single_vectors) if c != anchor_cond]
        raw_ps = []
        bc_list = []
        for pc in peers:
            b, c = qa_rule.mcnemar_table(single_vectors[anchor_cond], single_vectors[pc])
            p_ex = stats.mcnemar_exact(b, c)
            bc_list.append((pc, b, c, p_ex))
            raw_ps.append(p_ex)
        holm_ps = stats.holm(raw_ps) if raw_ps else []
        for (pc, b, c, p_ex), ph in zip(bc_list, holm_ps):
            mcnemar_map[pc] = {
                "anchor": anchor_cond,
                "b_anchor_only": b,
                "c_peer_only": c,
                "p_mcnemar": round(p_ex, 6),
                "p_holm": round(ph, 6),
            }

    ordered_rows: list[dict] = []
    for cond in sorted(cond_summaries, key=lambda c: (cond_order.get(c, 99), c)):
        blk = cond_summaries[cond]
        r_blk = blk.get("rule") or {}
        j_blk = blk.get("judge") or {}
        cb = blk.get("context_budget") or {}
        ordered_rows.append({
            "condition": cond,
            "single_acc": (r_blk.get("single") or {}).get("rate"),
            "single_refusal": (r_blk.get("single") or {}).get("refusal_rate"),
            "multi_hop_geval": (j_blk.get("multi_hop_correctness") or {}).get("mean"),
            "qualifier_pres": (j_blk.get("qualifier_preservation") or {}).get("mean"),
            "faithfulness": (j_blk.get("faithfulness") or {}).get("mean"),
            "unsupported_refusal": (r_blk.get("unsupported") or {}).get("refusal_rate"),
            "citation_validity": (j_blk.get("citation_validity") or {}).get("mean"),
            "est_avg_context_tokens": cb.get("est_avg_tokens"),
            "mcnemar_vs_anchor": mcnemar_map.get(cond),
        })
    return {"anchor_condition": anchor_cond, "rows": ordered_rows}


def diagnose_run_errors(
    run_dir: Path | str,
    gold_dir: Path | str,
    windows_dir: Path | str | None = None,
    *,
    track: str = "",
    max_examples: int = 12,
) -> dict:
    """对单轮运行生成可直接指导 Debug 的细粒度错误分解清单。"""
    rdir, gdir = Path(run_dir), Path(gold_dir)
    proj = (
        window_scope.project_run_to_window(rdir, windows_dir, write_membership=False)
        if windows_dir is not None and Path(windows_dir).is_dir()
        else window_scope.filter_book_run(rdir)
    )
    gold_ents = {r["gold_id"]: r for r in inputs.read_csv_rows(gdir / "entities.csv")}
    gold_rels = inputs.read_csv_rows(gdir / "relations.csv")
    gold_matches = inputs.read_csv_rows(gdir / "entity_matches.csv")

    pairs = match_table.confirmed_pairs_for_run(
        gold_matches, rdir.parent.name, rdir.name, proj["entities"], track=track
    )
    g2s = {m["gold_id"]: m["sys_id"] for m in pairs}
    matched_sys = set(g2s.values())

    type_mismatches: list[dict] = []
    for m in pairs:
        gid, sid = m["gold_id"], m["sys_id"]
        if gid in gold_ents and sid in proj["entities"]:
            gt = gold_ents[gid].get("type", "")
            st = proj["entities"][sid].get("type", "")
            if gt != st:
                type_mismatches.append({
                    "gold_id": gid,
                    "gold_name": gold_ents[gid].get("canonical_name") or gold_ents[gid].get("name", gid),
                    "gold_type": gt,
                    "sys_id": sid,
                    "sys_name": proj["entities"][sid].get("name", sid),
                    "sys_type": st or "<EMPTY>",
                })

    missed_entities = [
        {
            "gold_id": gid,
            "name": row.get("canonical_name") or row.get("name", gid),
            "type": row.get("type", ""),
        }
        for gid, row in gold_ents.items()
        if gid not in g2s
    ]
    fp_entities = [
        {"sys_id": sid, "name": row.get("name", sid), "type": row.get("type", "")}
        for sid, row in proj["entities"].items()
        if sid not in matched_sys
    ]

    sys_edges_by_pair: dict[tuple[str, str], list[str]] = {}
    for sr in proj["relations"]:
        ep = metrics._unordered_pair(sr["subject_id"], sr["object_id"])
        sys_edges_by_pair.setdefault(ep, []).append(sr["predicate"])

    rel_unaligned, rel_missing_edge, rel_wrong_pred = [], [], []
    for gr in gold_rels:
        gs, go, gpred = gr["subj"], gr["obj"], gr["pred"]
        g_sname = (gold_ents.get(gs) or {}).get("canonical_name") or (gold_ents.get(gs) or {}).get("name", gs)
        g_oname = (gold_ents.get(go) or {}).get("canonical_name") or (gold_ents.get(go) or {}).get("name", go)
        if gs not in g2s or go not in g2s:
            rel_unaligned.append({
                "gold_rel_id": gr["id"],
                "triple": f"{g_sname} --[{gpred}]--> {g_oname}",
                "missing_side": "both" if (gs not in g2s and go not in g2s) else ("subj" if gs not in g2s else "obj"),
            })
            continue
        ep = metrics._unordered_pair(g2s[gs], g2s[go])
        preds = sys_edges_by_pair.get(ep, [])
        if not preds:
            rel_missing_edge.append({
                "gold_rel_id": gr["id"],
                "triple": f"{g_sname} --[{gpred}]--> {g_oname}",
            })
        elif gpred not in preds:
            rel_wrong_pred.append({
                "gold_rel_id": gr["id"],
                "triple": f"{g_sname} --[{gpred}]--> {g_oname}",
                "sys_predicates_on_pair": preds,
            })

    return {
        "system": rdir.parent.name,
        "run_id": rdir.name,
        "track": track,
        "counts": {
            "entity_type_mismatches": len(type_mismatches),
            "entity_missed_fn": len(missed_entities),
            "entity_spurious_fp": len(fp_entities),
            "rel_endpoint_unaligned": len(rel_unaligned),
            "rel_missing_edge_given_aligned": len(rel_missing_edge),
            "rel_predicate_mismatch": len(rel_wrong_pred),
        },
        "examples": {
            "entity_type_mismatches": type_mismatches[:max_examples],
            "entity_missed_fn": missed_entities[:max_examples],
            "entity_spurious_fp": fp_entities[:max_examples],
            "rel_endpoint_unaligned": rel_unaligned[:max_examples],
            "rel_missing_edge_given_aligned": rel_missing_edge[:max_examples],
            "rel_predicate_mismatch": rel_wrong_pred[:max_examples],
        },
    }


def render_e1_main_markdown(agg_rows: list[dict], boot_stats: dict[str, dict]) -> str:
    lines = [
        "# ESWA 论文主表与分层对照汇总（E1 抽取质量 + 事实保留 + 统计检验 + 成本）",
        "",
        "| 模型轨 | 系统 | 轮数 | 实体严格 F1 (mean±std) | 段级 95% CI | 关系端点对 F1 (mean±std) | 段级 95% CI | Holm p (端点对) | 同契约三元组严格 F1 | 事实保留(纯结构) | 证据支持率 | 平均成本 (CNY) |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in agg_rows:
        bi = boot_stats.get(r["sys_key"], {})
        trip_txt = (
            _fmt_mean_std(r["triplet_strict_f1_vals"])
            if r["schema_constrained"] else "n/a（无受控词表）"
        )
        fr_txt = (
            _fmt_mean_std(r["fact_retention_struct_vals"])
            if r["fact_retention_struct_vals"]
            else (_fmt_mean_std(r["fact_retention_full_vals"]) if r["fact_retention_full_vals"] else "—")
        )
        ev_txt = (
            f"{r['evidence_support_rate']:.4f}"
            if isinstance(r["evidence_support_rate"], (int, float))
            else ("—" if r["line_evidence"] else "n/a（无行级证据）")
        )
        cny_txt = f"¥{r['cost_cny_mean']:.2f}" if r["cost_cny_mean"] is not None else "—"
        lines.append(
            f"| {r['track'] or 'default'} | {r['system']} | {r['n_rounds']} "
            f"| {_fmt_mean_std(r['entity_strict_f1_vals'])} "
            f"| {_fmt_ci(bi.get('entity_f1_ci95'))} "
            f"| {_fmt_mean_std(r['rel_pair_f1_vals'])} "
            f"| {_fmt_ci(bi.get('rel_pair_f1_ci95'))} "
            f"| {_fmt_p(bi.get('p_rel_pair_holm'))} "
            f"| {trip_txt} | {fr_txt} | {ev_txt} | {cny_txt} |"
        )
    return "\n".join(lines) + "\n"


def render_ablation_markdown(abl_rows: list[dict]) -> str:
    lines = [
        "# E1 消融与交互桥归因检验表（M14 轮间极差噪声门槛核验）",
        "",
        "| 模型轨 | 条件 | 轮数 | Δ 实体严格 F1 | 锚点实体极差 | Δ 关系端点对 F1 | 锚点端点对极差 | Δ 三元组严格 F1 | Holm p | M14 归因裁定 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    if not abl_rows:
        lines.append("| — | （待 `Ours-Full` 评分结果就绪后自动生成消融差值检验） | — | — | — | — | — | — | — | — |")
        return "\n".join(lines) + "\n"
    for r in abl_rows:
        def _fd(v):
            return f"{v:+.4f}" if isinstance(v, (int, float)) else "n/a"
        lines.append(
            f"| {r['track'] or 'default'} | {r['system']} | {r['n_rounds']} "
            f"| {_fd(r['delta_entity_f1'])} | {r['anchor_entity_noise']:.4f} "
            f"| {_fd(r['delta_rel_pair_f1'])} | {r['anchor_rel_pair_noise']:.4f} "
            f"| {_fd(r['delta_triplet_strict_f1'])} "
            f"| {_fmt_p(r['p_rel_pair_holm'])} | `{r['m14_verdict']}` |"
        )
    return "\n".join(lines) + "\n"


def render_e3_markdown(e3_rep: dict) -> str:
    anchor = e3_rep.get("anchor_condition") or "KB"
    lines = [
        f"# E3 下游问答六条件配对汇总表（锚点条件：`{anchor}`，McNemar + Holm 校正）",
        "",
        "| 条件 | 单跳正确率 | 有据拒答率 | 多跳正确率(GEval) | 限定保留率 | 忠实度 | 无据正确拒答率 | 引证有效率 | 平均上下文预算(est. tokens) | McNemar Holm p |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in e3_rep.get("rows") or ():
        def _fv(v):
            return f"{v:.4f}" if isinstance(v, (int, float)) else "—"
        mc = r.get("mcnemar_vs_anchor") or {}
        tok = str(r["est_avg_context_tokens"]) if r.get("est_avg_context_tokens") is not None else "—"
        lines.append(
            f"| {r['condition']} | {_fv(r['single_acc'])} | {_fv(r['single_refusal'])} "
            f"| {_fv(r['multi_hop_geval'])} | {_fv(r['qualifier_pres'])} | {_fv(r['faithfulness'])} "
            f"| {_fv(r['unsupported_refusal'])} | {_fv(r['citation_validity'])} "
            f"| {tok} | {_fmt_p(mc.get('p_holm'))} |"
        )
    return "\n".join(lines) + "\n"


def render_diagnosis_markdown(diag_list: list[dict]) -> str:
    lines = ["# 实验错误归因与调优诊断单（Debug X-Ray）", ""]
    for d in diag_list:
        hdr = f"{d['track'] + '/' if d['track'] else ''}{d['system']}/{d['run_id']}"
        c = d["counts"]
        lines += [
            f"## {hdr}",
            "",
            f"- 实体类型误判：**{c['entity_type_mismatches']}** | 金标实体漏抽(FN)：**{c['entity_missed_fn']}** | 额外系统实体(FP)：**{c['entity_spurious_fp']}**",
            f"- 金标关系未命中分解：端点未配对 **{c['rel_endpoint_unaligned']}** | 两端已配对但漏边 **{c['rel_missing_edge_given_aligned']}** | 有边但谓词不符 **{c['rel_predicate_mismatch']}**",
            "",
        ]
        ex = d["examples"]
        if ex["entity_type_mismatches"]:
            lines.append("### 典型实体类型误判（前例）")
            for item in ex["entity_type_mismatches"][:6]:
                lines.append(
                    f"- `{item['gold_name']}`：金标 `{item['gold_type']}` vs 系统 `{item['sys_type']}` (`{item['sys_id']}`)"
                )
            lines.append("")
        if ex["rel_predicate_mismatch"]:
            lines.append("### 两端已命中但谓词不符（前例）")
            for item in ex["rel_predicate_mismatch"][:6]:
                lines.append(
                    f"- `{item['triple']}` → 系统在该端点对输出的谓词：`{item['sys_predicates_on_pair']}`"
                )
            lines.append("")
        if ex["rel_missing_edge_given_aligned"]:
            lines.append("### 两端实体已在图中但漏抽关系边（前例）")
            for item in ex["rel_missing_edge_given_aligned"][:6]:
                lines.append(f"- `{item['triple']}`")
            lines.append("")
    return "\n".join(lines) + "\n"


def build_all_reports(
    scores_version_dir: Path | str,
    out_dir: Path | str,
    *,
    runs_root: Path | str | None = None,
    gold_dir: Path | str | None = None,
    windows_dir: Path | str | None = None,
    n_boot: int = 1000,
) -> dict:
    sdir = Path(scores_version_dir)
    odir = Path(out_dir)
    odir.mkdir(parents=True, exist_ok=True)

    agg_e1 = aggregate_e1_systems(sdir / "e1") if (sdir / "e1").is_dir() else []
    boot_stats = (
        compute_segment_bootstrap_stats(runs_root, gold_dir, windows_dir, n_boot=n_boot)
        if (runs_root and gold_dir and windows_dir)
        else {}
    )
    abl_rows = build_ablation_delta_rows(agg_e1, boot_stats)
    qa_runs_dir = (Path(runs_root) / "qa") if runs_root else None
    e3_rep = build_e3_qa_report(sdir, runs_qa_dir=qa_runs_dir)

    (odir / "e1_main_table.md").write_text(render_e1_main_markdown(agg_e1, boot_stats), encoding="utf-8")
    (odir / "e1_ablation_delta.md").write_text(render_ablation_markdown(abl_rows), encoding="utf-8")
    (odir / "e3_qa_table.md").write_text(render_e3_markdown(e3_rep), encoding="utf-8")

    # 同步导出机器可读 CSV 供 LaTeX 制表
    csv_cols = [
        "track", "system", "n_rounds", "entity_strict_f1_mean", "rel_pair_f1_mean",
        "triplet_strict_f1_mean", "evidence_support_rate", "cost_cny_mean",
    ]
    with open(odir / "e1_main_table.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=csv_cols)
        w.writeheader()
        for r in agg_e1:
            w.writerow({k: ("" if r.get(k) is None else r.get(k)) for k in csv_cols})

    diag_list: list[dict] = []
    if runs_root and gold_dir and Path(runs_root).is_dir() and Path(gold_dir).is_dir():
        refs, multi_track = run_bundle.iter_e1_runs(runs_root, strict_rounds=False)
        seen_sys: set[str] = set()
        for ref in refs:
            sk = ref.system_key(multi_track)
            if sk in seen_sys:
                continue
            seen_sys.add(sk)
            try:
                diag_list.append(
                    diagnose_run_errors(ref.run_dir, gold_dir, windows_dir, track=ref.track)
                )
            except Exception:
                continue
    if diag_list:
        (odir / "error_diagnosis.md").write_text(render_diagnosis_markdown(diag_list), encoding="utf-8")

    bundle = {
        "scores_source": str(sdir),
        "e1_systems": agg_e1,
        "e1_bootstrap": boot_stats,
        "e1_ablation_deltas": abl_rows,
        "e3_qa": e3_rep,
        "diagnosed_systems": [d["system"] for d in diag_list],
    }
    (odir / "report_bundle.json").write_text(
        json.dumps(bundle, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return bundle


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="生成 ESWA 论文汇总表、统计检验与错误诊断单")
    ap.add_argument("--scores", required=True, help="评分版本目录（如 experiments/data/output/scores/synth-draft）")
    ap.add_argument("--out", required=True, help="报告输出目录（如 experiments/data/output/reports/synth-draft）")
    ap.add_argument("--runs", default="experiments/data/runs", help="runs 目录（用于计算段级成对 Bootstrap 与错误诊断）")
    ap.add_argument("--gold", default=None, help="金标/答案键目录（如 experiments/data/gold/pooled）")
    ap.add_argument("--windows", default="experiments/data/drafting/windows", help="窗口目录（如 experiments/data/drafting/windows）")
    ap.add_argument("--n-boot", type=int, default=1000, help="段级 Bootstrap 重采样次数（默认 1000）")
    args = ap.parse_args(argv)

    bundle = build_all_reports(
        args.scores,
        args.out,
        runs_root=args.runs if args.runs and Path(args.runs).is_dir() else None,
        gold_dir=args.gold if args.gold and Path(args.gold).is_dir() else None,
        windows_dir=args.windows if args.windows and Path(args.windows).is_dir() else None,
        n_boot=args.n_boot,
    )
    print(
        f"ESWA reports generated ({len(bundle['e1_systems'])} E1 entries, "
        f"{len(bundle['e3_qa']['rows'])} E3 conditions) -> {args.out}"
    )


if __name__ == "__main__":
    main()
