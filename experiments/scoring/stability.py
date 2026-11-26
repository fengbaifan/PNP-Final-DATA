"""E4 稳定性评分（spec §9）：四集 Jaccard + 成本波动 + 扰动不变性。稳定≠正确。

- compare_rounds：glob 展开 groups（相对 E4 根，如 "repeat/*"、"crossmodel/*"；
  "*" 即直接子目录全比较——单层测试布局用此缺省）；逐 artifact 对全部 run 目录
  两两算首列键集合的 Jaccard（无序对全组合）+ mean/min；cost 按每 run 的 usd
  合计给 n/mean/std（总体标准差）。pairs 键 = 相对 E4 根的 posix 路径二元组。
- invariance：扰动不变性（见 docstring；matches.csv 的列口径同 matching.write_match_draft
  产物），匹配表由 python -m experiments.expkit.stability.perturb_match 生成。
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from itertools import combinations
from pathlib import Path

ARTIFACT_KEYS = {"mentions.csv": "name", "statements.csv": "statement_id",
                 "identity-groups.csv": "group_key", "relation-candidates.csv": "cand_key"}


def _first_col_keys(csv_path: Path) -> set[str]:
    if not csv_path.exists():
        return set()
    with open(csv_path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    return {row[0] for row in rows[1:] if row and row[0].strip()}   # 跳过表头


def _sets(runs: list[Path]) -> dict[str, dict[str, set[str]]]:
    """每 run 读首列键集合：{artifact: {run 相对名: 键集合}}。"""
    out = {a: {} for a in ARTIFACT_KEYS}
    for run in runs:
        for artifact in ARTIFACT_KEYS:
            out[artifact][run] = _first_col_keys(run / artifact)
    return out


def jaccard(a: set[str], b: set[str]) -> float:
    union = a | b
    return len(a & b) / len(union) if union else 1.0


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
    for artifact in ARTIFACT_KEYS:
        sets = _sets(runs)[artifact]
        pairs: dict[tuple[str, str], float] = {}
        for a, b in combinations(runs, 2):
            pairs[(rel[a], rel[b])] = jaccard(sets[a], sets[b])
        vals = list(pairs.values())
        res[artifact] = {"pairs": pairs,
                         "mean": statistics.fmean(vals) if vals else None,
                         "min": min(vals) if vals else None}
    usds = [_run_usd(run) for run in runs]
    res["cost"] = {"n": len(usds),
                   "mean": round(statistics.fmean(usds), 6) if usds else None,
                   "std": round(statistics.pstdev(usds), 6) if len(usds) > 1 else 0.0}
    return res


def write_outputs(res: dict, out_dir) -> None:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    serial = {}
    for k, v in res.items():
        if k in ("cost", "perturb_invariance"):
            serial[k] = v
        else:
            serial[k] = {**v, "pairs": {f"{a}|{b}": j for (a, b), j in v["pairs"].items()}}
    (out_dir / "stability.json").write_text(
        json.dumps(serial, ensure_ascii=False, indent=1), encoding="utf-8")
    lines = ["# E4 稳定性草表（稳定≠正确）", "",
             "| 集合 | mean Jaccard | min Jaccard |", "|---|---|---|"]
    for artifact in ARTIFACT_KEYS:
        v = res[artifact]
        lines.append(f"| {artifact} | {v['mean']} | {v['min']} |")
    c = res["cost"]
    lines += ["", f"成本：n={c['n']}，mean={c['mean']}，std={c['std']}"]
    if res.get("perturb_invariance"):
        lines += ["", "| 扰动变体 | entity_matched_fraction | relations_jaccard | 未确认配对/保留配对 |",
                  "|---|---|---|---|"]
        for tv, pv in sorted(res["perturb_invariance"].items()):
            lines.append(f"| {tv} | {pv['entity_matched_fraction']} | {pv['relations_jaccard']} | "
                         f"{pv['unconfirmed_pairs']}/{pv['retained_pairs']} |")
    (out_dir / "stability.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _book_entity_ids(run_dir: Path) -> set[str]:
    ent_path = run_dir / "entities.csv"
    if not ent_path.exists():
        return set()
    ext_meta = set()
    em_path = run_dir / "entity_meta.csv"
    if em_path.exists():
        with open(em_path, encoding="utf-8-sig", newline="") as fh:
            for r in csv.DictReader(fh):
                if str(r.get("origin") or "").strip().lower() == "external":
                    ext_meta.add(r["entity_id"])
    out = set()
    with open(ent_path, encoding="utf-8-sig", newline="") as fh:
        for r in csv.DictReader(fh):
            eid = (r.get("entity_id") or "").strip()
            if not eid:
                continue
            if str(r.get("origin") or "").strip().lower() == "external" or eid in ext_meta:
                continue
            out.add(eid)
    return out


def invariance(baseline_dir, perturbed_dir, matches_csv) -> dict:
    """扰动不变性（spec §9：输出语义不变性，同一匹配协议，严格限定书内实体与关系）。"""
    baseline_dir = Path(baseline_dir)
    perturbed_dir = Path(perturbed_dir)
    base_ents = _book_entity_ids(baseline_dir) or _first_col_keys(baseline_dir / "entities.csv")
    per_ents = _book_entity_ids(perturbed_dir) or _first_col_keys(perturbed_dir / "entities.csv")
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

    def triples(run_dir: Path, mapping: dict[str, str] | None = None) -> set[tuple]:
        out = set()
        path = run_dir / "relations.csv"
        if not path.exists():
            return out
        with open(path, encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                if str(row.get("origin") or "").strip().lower() == "external":
                    continue
                subj, obj = row["subject_id"], row["object_id"]
                if mapping is not None:
                    subj = mapping.get(subj, subj)
                    obj = mapping.get(obj, obj)
                out.add((subj, row["predicate"], obj))
        return out

    base_triples = triples(baseline_dir)
    per_triples = triples(perturbed_dir, sys2gold)
    denom = max(len(base_ents), len(per_ents))
    return {"entity_matched_fraction": confirmed / denom if denom else None,
            "relations_jaccard": jaccard(per_triples, base_triples),
            "confirmed": confirmed, "entities_baseline": len(base_ents),
            "entities_perturbed": len(per_ents),
            # 披露口径：保留下来却未确认的配对不进分子，数量如实报出
            "retained_pairs": retained, "unconfirmed_pairs": retained - confirmed}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="E4 稳定性评分（四集 Jaccard + 成本波动 + 扰动不变性）")
    ap.add_argument("--runs", required=True, help="E4 根目录（runs/E4）")
    ap.add_argument("--out", required=True, help="输出目录")
    ap.add_argument("--groups", default="repeat/*,crossmodel/*",
                    help="逗号分隔的 glob（相对 E4 根）")
    ap.add_argument("--perturb-baseline", default=None,
                    help="可选：扰动对比基线目录（如 experiments/data/runs/E4/repeat/r1-20261126），须与 --perturb-matches-dir 同给")
    ap.add_argument("--perturb-matches-dir", default=None,
                    help="可选：匹配表目录（每变体一张 <变体>.csv），由 "
                         "python -m experiments.expkit.stability.perturb_match 生成；须与 --perturb-baseline 同给")
    args = ap.parse_args(argv)
    if bool(args.perturb_baseline) != bool(args.perturb_matches_dir):
        ap.error("--perturb-baseline 与 --perturb-matches-dir 须同时提供（匹配表由 "
                 "python -m experiments.expkit.stability.perturb_match 生成）")
    res = compare_rounds(args.runs, groups=tuple(args.groups.split(",")))
    if args.perturb_baseline:
        bdir = Path(args.perturb_baseline)
        mdir = Path(args.perturb_matches_dir)
        p_root = Path(args.runs) / "perturb"
        pinv = {}
        no_table: list[str] = []
        if p_root.is_dir():
            for pd in sorted(p for p in p_root.iterdir() if p.is_dir() and not p.name.startswith("_")):
                mcsv = mdir / f"{pd.name}.csv"
                if mcsv.exists():
                    pinv[pd.name] = invariance(bdir, pd, mcsv)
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
