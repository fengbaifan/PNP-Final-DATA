"""E4 稳定性评分（spec §9 + 2026-11-27 全局减负整合 M17/M18/m1）：交付物稳定性 + 扰动不变性 + 兼容中间四集。稳定≠正确。

- deliverable_stability（主口径，M18）：直接对最终交付物 `entities.csv` + `relations.csv`（如 E1 `Ours-Full` ×3
  轮次或双模型轨 `Ours-Full`）离线执行精确名称/别名实体配对，两两计算 `entity_matched_fraction` 与映射后
  `relations_jaccard` + 成本波动；空并集返回 `None`（不伪装为 1.0 完全稳定）；
- invariance：排版中性扰动不变性（支持从两章合一 `Ours-Full/r1` 按 `baseline_chapter=7` 自动切出第 7 章书内基线，
  无需额外单跑 `E4/repeat`；匹配表由 `python -m experiments.expkit.stability.perturb_match` 生成）；
- compare_rounds（兼容接口，m1 修复）：按 `ARTIFACT_KEYS` 显式校验表头列名取键，缺列即抛 `ValueError`。
"""
from __future__ import annotations

import argparse
import csv
import json
import re
import statistics
import sys
from itertools import combinations
from pathlib import Path

from experiments.expkit import run_bundle

ARTIFACT_KEYS = {"mentions.csv": "name", "statements.csv": "statement_id",
                 "identity-groups.csv": "group_key", "relation-candidates.csv": "cand_key"}


def _column_keys(csv_path: Path, key_col: str) -> set[str]:
    """m1 修复：按显式表头列名读取唯一键集合，缺列立即抛 ValueError，防止列序变动静默失真。"""
    if not csv_path.exists():
        return set()
    with open(csv_path, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        header = list(reader.fieldnames or [])
        if not header:
            return set()
        if key_col not in header:
            raise ValueError(
                f"{csv_path}: 缺少必需键列 {key_col!r}（实际表头：{header}）"
            )
        return {str(row.get(key_col) or "").strip() for row in reader if str(row.get(key_col) or "").strip()}


def _sets(runs: list[Path]) -> dict[str, dict[Path, set[str]]]:
    """每 run 按规定列名读键集合：{artifact: {run: 键集合}}。"""
    out: dict[str, dict[Path, set[str]]] = {a: {} for a in ARTIFACT_KEYS}
    for run in runs:
        for artifact, key_col in ARTIFACT_KEYS.items():
            out[artifact][run] = _column_keys(run / artifact, key_col)
    return out


def jaccard(a: set, b: set) -> float | None:
    """M18 修复：两集合均为空（并集为空）时返回 None，严禁将空输出判为 1.0 完全稳定。"""
    union = a | b
    return (len(a & b) / len(union)) if union else None


def _run_usd(run: Path) -> float:
    total = 0.0
    cost_path = run / "cost.jsonl"
    if not cost_path.exists():
        return total
    with open(cost_path, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if line:
                total += float(json.loads(line).get("usd", 0.0))
    return total


def compare_rounds(e4_root, groups=("*",)) -> dict:
    e4_root = Path(e4_root)
    runs: list[Path] = []
    for pattern in groups:
        runs.extend(sorted(p for p in e4_root.glob(pattern) if p.is_dir()))
    runs = list(dict.fromkeys(runs))   # 组间保持 groups 给定顺序（pair 方向可读）
    rel = {run: run.relative_to(e4_root).as_posix() for run in runs}

    res: dict = {}
    all_sets = _sets(runs)
    for artifact in ARTIFACT_KEYS:
        sets = all_sets[artifact]
        pairs: dict[tuple[str, str], float | None] = {}
        for a, b in combinations(runs, 2):
            pairs[(rel[a], rel[b])] = jaccard(sets[a], sets[b])
        vals = [v for v in pairs.values() if v is not None]
        res[artifact] = {"pairs": pairs,
                         "mean": statistics.fmean(vals) if vals else None,
                         "min": min(vals) if vals else None}
    usds = [_run_usd(run) for run in runs]
    res["cost"] = {"n": len(usds),
                   "mean": round(statistics.fmean(usds), 6) if usds else None,
                   "std": round(statistics.pstdev(usds), 6) if len(usds) > 1 else 0.0}
    return res


def _unit_matches_chapter(unit_id: str, chapter: int) -> bool:
    u = str(unit_id or "").strip()
    return bool(
        re.search(rf"(?:^|[:/])chp-0*{chapter}(?:[:_.\b]|$)", u, flags=re.IGNORECASE)
        or re.search(rf"(?:^|/)0*{chapter}_CHP-{chapter}(?:[_.\b]|$)", u, flags=re.IGNORECASE)
    )


def chapter_book_subgraph(
    b: run_bundle.RunBundle | None,
    chapter: int | None = None,
) -> tuple[set[str], list[dict]]:
    """提取书内实体 ID 集合与书内关系列表；当基线包跨越两章且指定 chapter=7 时精确切出第 7 章书内子图。"""
    if b is None:
        return set(), []
    book_eids = {
        str(eid).strip() for eid in b.entities
        if str(eid or "").strip() and eid not in b.external_entity_ids
    }
    book_rels = [r for r in b.relations if r["relation_id"] not in b.external_relation_ids]
    if chapter is None:
        return book_eids, book_rels

    # 检查该运行包是否确实带有跨章段级/块级溯源标记（单章运行包或单测无溯源夹具直接原样保留）
    all_uids: set[str] = {str(u.get("unit_id") or "") for u in b.source_units if u.get("unit_id")}
    for m in b.mentions:
        if m.get("segment_id"):
            all_uids.add(str(m["segment_id"]))
    for meta in b.entity_meta.values():
        all_uids.update(run_bundle.split_ids(meta.get("source_units", "")))
    ch_uids = {u for u in all_uids if _unit_matches_chapter(u, chapter)}
    has_other_ch = any(
        bool(re.search(r"chp-\d+|_CHP-\d+", u, flags=re.IGNORECASE)) and u not in ch_uids
        for u in all_uids
    )
    if not ch_uids or not has_other_ch:
        return book_eids, book_rels

    mention_ch_eids = {
        m["entity_id"] for m in b.mentions
        if m.get("entity_id") in book_eids and str(m.get("segment_id") or "") in ch_uids
    }
    kept_eids: set[str] = set()
    for eid in book_eids:
        if eid in mention_ch_eids:
            kept_eids.add(eid)
            continue
        uids = run_bundle.split_ids(b.entity_meta.get(eid, {}).get("source_units", ""))
        if any(u in ch_uids for u in uids):
            kept_eids.add(eid)

    kept_rels: list[dict] = []
    for r in book_rels:
        if r["subject_id"] not in kept_eids or r["object_id"] not in kept_eids:
            continue
        ruids = run_bundle.split_ids(b.relation_meta.get(r["relation_id"], {}).get("source_units", ""))
        if ruids and not any(u in ch_uids for u in ruids):
            continue
        kept_rels.append(r)
    return kept_eids, kept_rels


def deliverable_stability(run_dirs: list[Path | str], *, threshold: float = 0.8) -> dict:
    """M18 交付物重复稳定性：对多轮最终交付物（entities.csv + relations.csv）做精确实体配对与关系 Jaccard。"""
    from experiments.expkit.match import matching

    rpaths = [Path(p) for p in run_dirs]
    labels = {
        p: (f"{p.parent.name}/{p.name}" if len({x.name for x in rpaths}) < len(rpaths) else p.name)
        for p in rpaths
    }
    bundles = {p: run_bundle.load_run_bundle(p) for p in rpaths}
    pairs_out: dict[str, dict] = {}
    ent_vals: list[float] = []
    rel_vals: list[float] = []

    for pa, pb in combinations(rpaths, 2):
        ba, bb = bundles[pa], bundles[pb]
        eids_a, rels_a = chapter_book_subgraph(ba)
        eids_b, rels_b = chapter_book_subgraph(bb)
        gold_a = {
            eid: {
                "gold_id": eid,
                "name": ba.entities[eid].get("name", ""),
                "type": ba.entities[eid].get("type", ""),
                "name_zh": ba.entity_meta.get(eid, {}).get("name_zh", ""),
                "aliases": ba.entity_meta.get(eid, {}).get("aliases", ""),
            }
            for eid in sorted(eids_a)
        } if ba else {}
        sys_b = {eid: bb.entities[eid] for eid in sorted(eids_b)} if bb else {}
        meta_b = {eid: bb.entity_meta[eid] for eid in eids_b if bb and eid in bb.entity_meta}
        raw_pairs = matching.match_entities_funnel(
            gold_a, sys_b, client=None, entity_meta=meta_b
        ) if (gold_a and sys_b) else []
        adj_rows, _ = matching.adjudicate_match_pairs(
            raw_pairs, threshold=threshold, auto_confirm=True
        )
        s2g = {r["sys_id"]: r["gold_id"] for r in adj_rows if r["confirmed"] == "true"}
        confirmed = len(s2g)
        denom = max(len(eids_a), len(eids_b))
        ent_frac = (confirmed / denom) if denom else None
        triples_a = {(r["subject_id"], r["predicate"], r["object_id"]) for r in rels_a}
        triples_b = {
            (s2g.get(r["subject_id"], r["subject_id"]),
             r["predicate"],
             s2g.get(r["object_id"], r["object_id"]))
            for r in rels_b
        }
        r_jacc = jaccard(triples_b, triples_a)
        if ent_frac is not None:
            ent_vals.append(ent_frac)
        if r_jacc is not None:
            rel_vals.append(r_jacc)
        pairs_out[f"{labels[pa]}|{labels[pb]}"] = {
            "entity_matched_fraction": ent_frac,
            "relations_jaccard": r_jacc,
            "confirmed_entities": confirmed,
            "entities_a": len(eids_a),
            "entities_b": len(eids_b),
        }

    usds = [_run_usd(p) for p in rpaths]
    return {
        "n_runs": len(rpaths),
        "pairs": pairs_out,
        "entity_matched_mean": statistics.fmean(ent_vals) if ent_vals else None,
        "entity_matched_min": min(ent_vals) if ent_vals else None,
        "relations_jaccard_mean": statistics.fmean(rel_vals) if rel_vals else None,
        "relations_jaccard_min": min(rel_vals) if rel_vals else None,
        "cost": {
            "n": len(usds),
            "mean": round(statistics.fmean(usds), 6) if usds else None,
            "std": round(statistics.pstdev(usds), 6) if len(usds) > 1 else 0.0,
        },
    }


def write_outputs(res: dict, out_dir) -> None:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    serial = {}
    for k, v in res.items():
        if k in ("cost", "perturb_invariance", "deliverable_repeat"):
            serial[k] = v
        elif isinstance(v, dict) and "pairs" in v:
            serial[k] = {**v, "pairs": {f"{a}|{b}": j for (a, b), j in v["pairs"].items()}}
        else:
            serial[k] = v
    (out_dir / "stability.json").write_text(
        json.dumps(serial, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = ["# E4 稳定性草表（稳定≠正确）", ""]
    if any(a in res for a in ARTIFACT_KEYS):
        lines += ["| 集合 | mean Jaccard | min Jaccard |", "|---|---|---|"]
        for artifact in ARTIFACT_KEYS:
            if artifact in res:
                v = res[artifact]
                lines.append(f"| {artifact} | {v['mean']} | {v['min']} |")
    if res.get("deliverable_repeat"):
        dr = res["deliverable_repeat"]
        lines += [
            "",
            "## 最终交付物轮间稳定性（entities.csv + relations.csv）",
            "",
            f"- 轮次数：{dr['n_runs']}；实体配对率 mean={dr['entity_matched_mean']}，min={dr['entity_matched_min']}",
            f"- 关系三元组 Jaccard mean={dr['relations_jaccard_mean']}，min={dr['relations_jaccard_min']}",
        ]
    c = res.get("cost")
    if c:
        lines += ["", f"成本：n={c['n']}，mean={c['mean']}，std={c['std']}"]
    if res.get("perturb_invariance"):
        lines += ["", "| 扰动变体 | entity_matched_fraction | relations_jaccard | 未确认配对/保留配对 |",
                  "|---|---|---|---|"]
        for tv, pv in sorted(res["perturb_invariance"].items()):
            lines.append(f"| {tv} | {pv['entity_matched_fraction']} | {pv['relations_jaccard']} | "
                         f"{pv['unconfirmed_pairs']}/{pv['retained_pairs']} |")
    (out_dir / "stability.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _book_entity_ids(b: run_bundle.RunBundle | None, chapter: int | None = None) -> set[str]:
    eids, _ = chapter_book_subgraph(b, chapter=chapter)
    return eids


def _book_triples(
    b: run_bundle.RunBundle | None,
    mapping: dict[str, str] | None = None,
    chapter: int | None = None,
) -> set[tuple]:
    """书内关系三元组 (subj, predicate, obj)；给了映射（扰动轮实体 → 基线轮实体）就替换端点编号。"""
    _, rels = chapter_book_subgraph(b, chapter=chapter)
    out = set()
    for row in rels:
        subj, obj = row["subject_id"], row["object_id"]
        if mapping is not None:
            subj = mapping.get(subj, subj)
            obj = mapping.get(obj, obj)
        out.add((subj, row["predicate"], obj))
    return out


def invariance(baseline_dir, perturbed_dir, matches_csv, *, baseline_chapter: int | None = 7) -> dict:
    """扰动不变性（spec §9：输出语义不变性，同一匹配协议，严格限定书内实体与关系）。"""
    baseline_dir = Path(baseline_dir)
    perturbed_dir = Path(perturbed_dir)
    base_b = run_bundle.load_run_bundle(baseline_dir)     # 不是一轮（没有 entities.csv）时为 None
    per_b = run_bundle.load_run_bundle(perturbed_dir)
    base_ents = (
        _book_entity_ids(base_b, chapter=baseline_chapter)
        or _column_keys(baseline_dir / run_bundle.ENTITIES_FILE, "entity_id")
    )
    per_ents = (
        _book_entity_ids(per_b)
        or _column_keys(perturbed_dir / run_bundle.ENTITIES_FILE, "entity_id")
    )
    sys2gold: dict[str, str] = {}
    confirmed = 0
    retained = 0        # 两端都确实存在的配对（确认与否都算）
    with open(matches_csv, encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            if row["gold_id"] not in base_ents or row["sys_id"] not in per_ents:
                continue
            retained += 1
            if str(row.get("confirmed", "")).strip().lower() == "true":
                sys2gold[row["sys_id"]] = row["gold_id"]
                confirmed += 1

    base_triples = _book_triples(base_b, chapter=baseline_chapter)
    per_triples = _book_triples(per_b, sys2gold)
    denom = max(len(base_ents), len(per_ents))
    return {"entity_matched_fraction": confirmed / denom if denom else None,
            "relations_jaccard": jaccard(per_triples, base_triples),
            "confirmed": confirmed, "entities_baseline": len(base_ents),
            "entities_perturbed": len(per_ents),
            # 披露口径：保留下来却未确认的配对不进分子，数量如实报出
            "retained_pairs": retained, "unconfirmed_pairs": retained - confirmed}


def _resolve_deliverable_dirs(spec: str) -> list[Path]:
    out: list[Path] = []
    for part in spec.split(","):
        p = Path(part.strip())
        if not part.strip() or not p.exists():
            continue
        if run_bundle.is_run_dir(p):
            out.append(p)
        elif p.is_dir():
            out.extend(sorted(
                sub for sub in p.iterdir()
                if sub.is_dir() and not sub.name.startswith("_") and run_bundle.is_run_dir(sub)
            ))
    return list(dict.fromkeys(out))


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="E4 稳定性评分（交付物轮间稳定性 + 扰动不变性 + 兼容四集 Jaccard）")
    ap.add_argument("--runs", default=None, help="E4 根目录（runs/E4，含 perturb/ 或可选 repeat/）")
    ap.add_argument("--deliverable-runs", default=None,
                    help="可选：最终交付物多轮目录（如 experiments/data/runs/Ours-Full 或逗号分隔轮次目录，M18）")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--groups", default="repeat/*,crossmodel/*",
                    help="逗号分隔的中间表 glob（相对 E4 根，存在时计算）")
    ap.add_argument("--perturb-baseline", default=None,
                    help="可选：扰动对比基线目录（如 experiments/data/runs/Ours-Full/r1-<日期>），须与 --perturb-matches-dir 同给")
    ap.add_argument("--perturb-matches-dir", default=None,
                    help="可选：匹配表目录（每变体一张 <变体>.csv），由 "
                         "python -m experiments.expkit.stability.perturb_match 生成；须与 --perturb-baseline 同给")
    ap.add_argument("--baseline-chapter", type=int, default=7,
                    help="当基线为两章合一目录时裁剪到的章节号（默认 7，匹配 E4 第 7 章扰动沙箱）")
    args = ap.parse_args(argv)
    if not args.runs and not args.deliverable_runs:
        ap.error("须至少提供 --runs 或 --deliverable-runs 之一")
    if bool(args.perturb_baseline) != bool(args.perturb_matches_dir):
        ap.error("--perturb-baseline 与 --perturb-matches-dir 须同时提供（匹配表由 "
                 "python -m experiments.expkit.stability.perturb_match 生成）")

    res: dict = {}
    if args.runs and Path(args.runs).is_dir():
        grp_patterns = tuple(x.strip() for x in args.groups.split(",") if x.strip())
        has_grp_dirs = any(
            p.is_dir() for pat in grp_patterns for p in Path(args.runs).glob(pat)
        )
        if has_grp_dirs:
            res.update(compare_rounds(args.runs, groups=grp_patterns))

    if args.deliverable_runs:
        ddirs = _resolve_deliverable_dirs(args.deliverable_runs)
        if len(ddirs) < 2:
            ap.error(f"--deliverable-runs 至少需解析出 2 个有效 run 目录，实际 {len(ddirs)} 个")
        dr = deliverable_stability(ddirs)
        res["deliverable_repeat"] = dr
        if "cost" not in res:
            res["cost"] = dr["cost"]

    if args.perturb_baseline:
        if not args.runs:
            ap.error("--perturb-baseline 需要配合 --runs 指定含 perturb/ 的 E4 根目录")
        bdir = Path(args.perturb_baseline)
        mdir = Path(args.perturb_matches_dir)
        p_root = Path(args.runs) / "perturb"
        pinv = {}
        no_table: list[str] = []
        if p_root.is_dir():
            for pd in sorted(p for p in p_root.iterdir() if p.is_dir() and not p.name.startswith("_")):
                mcsv = mdir / f"{pd.name}.csv"
                if mcsv.exists():
                    pinv[pd.name] = invariance(bdir, pd, mcsv, baseline_chapter=args.baseline_chapter)
                else:
                    no_table.append(pd.name)   # 不静默跳过：缺表的变体在 stderr 点名
        res["perturb_invariance"] = pinv
    write_outputs(res, args.out)
    if args.perturb_baseline and no_table:
        print(f"警告：{len(no_table)} 个扰动变体没有匹配表，已跳过不计：{'、'.join(no_table)}。"
              f"先生成再评分：python -m experiments.expkit.stability.perturb_match "
              f"--runs {args.runs} --baseline {args.perturb_baseline} --out {args.perturb_matches_dir}",
              file=sys.stderr)
    print(f"E4 稳定性评分完成：{args.out}/stability.json")


if __name__ == "__main__":
    main()
