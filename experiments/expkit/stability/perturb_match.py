"""E4 扰动不变性的实体匹配表生成：生成 `stability --perturb-matches-dir` 所需的 `<变体>.csv`。

以基线轮（两章合一 `Ours-Full/r1` 自动切出的第 7 章书内实体）为基线侧、
`E4/perturb/<变体>/` 各目录的书内实体为系统侧，直接调用离线三级漏斗匹配
（`matching.match_entities_funnel` + `matching.adjudicate_match_pairs`，不调 LLM），
逐变体写出：
- `<out>/<变体>.csv`：配对主表（含 `gold_id`、`sys_id`、`confirmed`）；
- `<out>/<变体>.ambiguity.csv`：歧义与低置信队列（未确认，不进分子）；
- `<out>/perturb_matches_meta.json`：各变体的实体数、保留配对数、确认数与未确认比例。
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from experiments.expkit import run_bundle
from experiments.expkit.eval import window_scope
from experiments.expkit.match import matching

PERTURB_GROUP = "perturb"
META_NAME = "perturb_matches_meta.json"
MAIN_HEADER = ("system", "run_id", "gold_id", "sys_id", "match_type", "tier", "confidence", "confirmed", "reason")
AMB_HEADER = ("system", "run_id", "gold_id", "sys_id", "match_type", "tier", "confidence", "reason", "status")


def _variants(e4_root: Path) -> list[str]:
    group = e4_root / PERTURB_GROUP
    if not group.is_dir():
        raise FileNotFoundError(f"E4 根目录下没有 {PERTURB_GROUP}/ 组：{group}")
    names = sorted(
        p.name for p in group.iterdir()
        if p.is_dir() and not p.name.startswith("_") and run_bundle.is_run_dir(p)
    )
    if not names:
        raise FileNotFoundError(f"{group} 下没有带 entities.csv 的扰动变体目录")
    return names


def _build_baseline_entities(b: run_bundle.RunBundle, *, chapter: int | None = 7) -> dict[str, dict]:
    """从基线运行包提取书内实体字典（跨章基线自动切出第 7 章书内实体）。"""
    from experiments.scoring import stability as st_mod

    kept_eids, _ = st_mod.chapter_book_subgraph(b, chapter=chapter)
    out: dict[str, dict] = {}
    for r in b.entity_rows:
        eid = str(r.get("entity_id") or "").strip()
        if not eid or (kept_eids and eid not in kept_eids):
            continue
        m = b.entity_meta.get(eid, {})
        aliases = ";".join(
            x for x in (str(r.get("aliases") or "").strip(), str(m.get("aliases") or "").strip()) if x
        )
        out[eid] = {
            "gold_id": eid,
            "name": r.get("name") or "",
            "type": r.get("type") or "",
            "name_zh": m.get("name_zh") or "",
            "aliases": aliases,
        }
    return out


def _write_csv(path: Path, header: tuple[str, ...], rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(header), extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def build_perturb_matches(
    e4_root,
    baseline_dir,
    out_dir,
    *,
    threshold: float = 0.8,
    top_k: int = 5,
    overwrite: bool = False,
    baseline_chapter: int | None = 7,
) -> dict:
    """为每个扰动变体直接生成离线实体匹配表，返回写入 perturb_matches_meta.json 的汇总。"""
    e4_root, baseline_dir, out_dir = Path(e4_root), Path(baseline_dir), Path(out_dir)
    if not run_bundle.is_run_dir(baseline_dir):
        raise FileNotFoundError(f"基线轮目录缺 entities.csv：{baseline_dir}")
    baseline = run_bundle.load_run_bundle(baseline_dir)
    variants = _variants(e4_root)
    out_dir.mkdir(parents=True, exist_ok=True)
    existing = [
        f"{v}{s}" for v in variants for s in ("", ".ambiguity") if (out_dir / f"{v}{s}.csv").exists()
    ]
    if existing and not overwrite:
        raise FileExistsError(
            f"匹配表已存在，未覆盖（{'、'.join(existing[:5])}）；确需重新生成请传 overwrite=True（命令行 --force）"
        )

    gold_entities = _build_baseline_entities(baseline, chapter=baseline_chapter)
    report: dict[str, dict] = {}
    for v in variants:
        v_dir = e4_root / PERTURB_GROUP / v
        proj = window_scope.filter_book_run(v_dir)
        sys_entities = proj["entities"]
        raw_pairs = matching.match_entities_funnel(
            gold_entities,
            sys_entities,
            client=None,
            run_id=f"{PERTURB_GROUP}/{v}",
            entity_meta=proj["entity_meta"],
            sys_relations=proj["relations"],
            sys_mentions=proj["mentions"],
            top_k=top_k,
        )
        rows, queue = matching.adjudicate_match_pairs(
            raw_pairs,
            threshold=threshold,
            auto_confirm=True,
            system=PERTURB_GROUP,
            run_id=v,
        )
        _write_csv(out_dir / f"{v}.csv", MAIN_HEADER, rows)
        _write_csv(out_dir / f"{v}.ambiguity.csv", AMB_HEADER, queue)

        retained = len(rows)
        confirmed = sum(1 for r in rows if r.get("confirmed") == "true")
        by_tier = dict(Counter(r["tier"] for r in rows if r.get("confirmed") == "true"))
        report[v] = {
            "entities_perturbed": len(sys_entities),
            "retained_1to1": retained,
            "confirmed": confirmed,
            "ambiguous_queue": len(queue),
            "unconfirmed_fraction_of_retained": round((retained - confirmed) / retained, 6) if retained else None,
            "confirmed_by_tier": by_tier,
        }

    summary = {
        "e4_root": str(e4_root),
        "baseline_dir": str(baseline_dir),
        "threshold": threshold,
        "mode": "offline_exact_only",
        "baseline_entities": len(gold_entities),
        "variants": report,
    }
    (out_dir / META_NAME).write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description="E4 扰动不变性的实体匹配表生成（基线轮为基线侧、各扰动变体为系统侧，离线不调 LLM）"
    )
    ap.add_argument("--runs", required=True, help="E4 根目录（含 perturb/<变体>/，如 experiments/data/runs/E4）")
    ap.add_argument(
        "--baseline", required=True,
        help="基线轮目录（如 experiments/data/runs/glm/Ours-Full/r1-20261128），须含 entities.csv",
    )
    ap.add_argument(
        "--out", required=True,
        help="匹配表输出目录（如 experiments/data/output/scores/pooled/e4/perturb-matches）",
    )
    ap.add_argument("--threshold", type=float, default=0.8, help="自动确认的置信度阈值（默认 0.8）")
    ap.add_argument("--force", action="store_true", help="覆盖已有匹配表（默认不覆盖，保护人工改过的确认列）")
    args = ap.parse_args(argv)

    summary = build_perturb_matches(
        args.runs, args.baseline, args.out, threshold=args.threshold, overwrite=args.force
    )
    for v, m in summary["variants"].items():
        print(
            f"{v}: 实体 {m['entities_perturbed']}，保留配对 {m['retained_1to1']}，确认 {m['confirmed']}，"
            f"未确认比例 {m['unconfirmed_fraction_of_retained']}"
        )
    print(f"扰动匹配表已写入：{Path(args.out)}")


if __name__ == "__main__":
    main()
