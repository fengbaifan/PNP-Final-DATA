"""E4 扰动不变性的实体匹配表生成：补上 `stability --perturb-matches-dir` 要读的 `<变体>.csv`。

比较扰动前后的产出，得先把两轮的实体配上对（基线轮的 A 对应扰动轮的哪个 A'）。本模块以基线轮
（`repeat/r1`）的实体为基线侧、`E4/perturb/<变体>/` 各目录的实体为系统侧，离线跑与 E1 同一套实体
匹配（`expkit.match.cli_match.match_all_runs`：Tier 1 精确锁定 + Tier 2 字符召回，不调 LLM），
再把结果按变体拆成：

- `<out>/<变体>.csv`：配对主表，列含 `gold_id`、`sys_id`、`confirmed`，`stability.invariance` 直接可读；
- `<out>/<变体>.ambiguity.csv`：歧义与低置信队列（未确认，不进分子）；
- `<out>/perturb_matches_meta.json`：各变体的实体数、保留配对数、确认数与未确认比例。

确认口径：离线模式下只有名称/别名精确一致的配对（Tier 1）被自动确认，Tier 2 候选一律不确认、
留在队列里并披露数量。已有匹配表默认不覆盖，以免冲掉人工改过的确认列（重新生成须显式 overwrite=True，
命令行用 --force）。
"""
from __future__ import annotations

import argparse
import csv
import json
import tempfile
from pathlib import Path

from experiments.expkit import run_bundle
from experiments.expkit.match import cli_match

PERTURB_GROUP = "perturb"
META_NAME = "perturb_matches_meta.json"


def _variants(e4_root: Path) -> list[str]:
    group = e4_root / PERTURB_GROUP
    if not group.is_dir():
        raise FileNotFoundError(f"E4 根目录下没有 {PERTURB_GROUP}/ 组：{group}")
    names = sorted(p.name for p in group.iterdir()
                   if p.is_dir() and not p.name.startswith("_") and run_bundle.is_run_dir(p))
    if not names:
        raise FileNotFoundError(f"{group} 下没有带 entities.csv 的扰动变体目录")
    return names


def _write_gold_entities(b: run_bundle.RunBundle, gold_dir: Path, *, chapter: int | None = 7) -> int:
    """把基线轮的书内实体表改写成匹配器的金标侧（当基线为两章合一的 Ours-Full/r1 时自动切出第 7 章书内实体）。"""
    from experiments.scoring import stability as st_mod

    kept_eids, _ = st_mod.chapter_book_subgraph(b, chapter=chapter)
    gold_dir.mkdir(parents=True, exist_ok=True)
    n_written = 0
    with open(gold_dir / "entities.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["gold_id", "name", "type", "name_zh", "aliases"])
        w.writeheader()
        for r in b.entity_rows:
            eid = str(r.get("entity_id") or "").strip()
            if kept_eids and eid not in kept_eids:
                continue
            m = b.entity_meta.get(eid, {})
            aliases = ";".join(x for x in (str(r.get("aliases") or "").strip(),
                                           str(m.get("aliases") or "").strip()) if x)
            w.writerow({"gold_id": eid, "name": r.get("name") or "", "type": r.get("type") or "",
                        "name_zh": m.get("name_zh") or "", "aliases": aliases})
            n_written += 1
    return n_written


def _split_by_variant(src: Path, out_dir: Path, variants: list[str], header: list[str], suffix: str) -> None:
    """把合并表按 run_id（= 变体名）拆成每变体一个文件；没有配对的变体也落一个只有表头的文件。"""
    by_variant: dict[str, list[dict]] = {}
    if src.exists():
        with open(src, encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            header = list(reader.fieldnames or header)
            for row in reader:
                by_variant.setdefault(row["run_id"], []).append(row)
    for v in variants:
        with open(out_dir / f"{v}{suffix}.csv", "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=header)
            w.writeheader()
            w.writerows(by_variant.get(v, []))


def build_perturb_matches(e4_root, baseline_dir, out_dir, *, threshold: float = 0.8, top_k: int = 5,
                          overwrite: bool = False, baseline_chapter: int | None = 7) -> dict:
    """为每个扰动变体生成匹配表，返回写入 perturb_matches_meta.json 的汇总。"""
    e4_root, baseline_dir, out_dir = Path(e4_root), Path(baseline_dir), Path(out_dir)
    if not run_bundle.is_run_dir(baseline_dir):
        raise FileNotFoundError(f"基线轮目录缺 entities.csv：{baseline_dir}")
    baseline = run_bundle.load_run_bundle(baseline_dir)   # 基线轮里 E4 自己的那张 mentions.csv 不是契约文件，会被忽略
    variants = _variants(e4_root)
    out_dir.mkdir(parents=True, exist_ok=True)
    existing = [f"{v}{s}" for v in variants for s in ("", ".ambiguity") if (out_dir / f"{v}{s}.csv").exists()]
    if existing and not overwrite:
        raise FileExistsError(
            f"匹配表已存在，未覆盖（{'、'.join(existing[:5])}）；确需重新生成请传 overwrite=True（命令行 --force）")

    with tempfile.TemporaryDirectory(prefix="perturb-match-") as tmp:
        tmp = Path(tmp)
        n_gold = _write_gold_entities(baseline, tmp / "gold", chapter=baseline_chapter)
        meta = cli_match.match_all_runs(
            str(e4_root), str(tmp / "gold"), windows_dir=None,
            out_csv=tmp / "main.csv", ambiguity_csv=tmp / "ambiguity.csv", meta_json=tmp / "match_meta.json",
            auto_confirm=True, threshold=threshold, top_k=top_k, systems={PERTURB_GROUP})
        _split_by_variant(tmp / "main.csv", out_dir, variants, list(cli_match.SCOPED_MAIN_HEADER), "")
        _split_by_variant(tmp / "ambiguity.csv", out_dir, variants, list(cli_match.SCOPED_AMB_HEADER), ".ambiguity")
        runs_meta = meta["runs"].get(PERTURB_GROUP, {})

    report: dict = {}
    for v in variants:
        m = runs_meta.get(v, {})
        retained, confirmed = int(m.get("retained_1to1", 0)), int(m.get("confirmed", 0))
        report[v] = {
            "entities_perturbed": int(m.get("sys_entities_in_scope", 0)),
            "retained_1to1": retained,
            "confirmed": confirmed,
            "ambiguous_queue": int(m.get("ambiguous_queue", 0)),
            "unconfirmed_fraction_of_retained": round((retained - confirmed) / retained, 6) if retained else None,
            "confirmed_by_tier": m.get("confirmed_by_tier", {}),
        }
    summary = {"e4_root": str(e4_root), "baseline_dir": str(baseline_dir), "threshold": threshold,
               "mode": "offline_exact_only",      # 只有名称/别名精确一致的配对被确认
               "baseline_entities": n_gold, "variants": report}
    (out_dir / META_NAME).write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        description="E4 扰动不变性的实体匹配表生成（基线轮为基线侧、各扰动变体为系统侧，离线不调 LLM）")
    ap.add_argument("--runs", required=True, help="E4 根目录（含 perturb/<变体>/，如 experiments/data/runs/E4）")
    ap.add_argument("--baseline", required=True,
                    help="基线轮目录（如 experiments/data/runs/E4/repeat/r1-20261126），须含 entities.csv")
    ap.add_argument("--out", required=True,
                    help="匹配表输出目录（如 experiments/data/output/scores/synth-draft/e4/perturb-matches）")
    ap.add_argument("--threshold", type=float, default=0.8, help="自动确认的置信度阈值（默认 0.8）")
    ap.add_argument("--force", action="store_true", help="覆盖已有匹配表（默认不覆盖，保护人工改过的确认列）")
    args = ap.parse_args(argv)

    summary = build_perturb_matches(args.runs, args.baseline, args.out, threshold=args.threshold,
                                    overwrite=args.force)
    for v, m in summary["variants"].items():
        print(f"{v}: 实体 {m['entities_perturbed']}，保留配对 {m['retained_1to1']}，确认 {m['confirmed']}，"
              f"未确认比例 {m['unconfirmed_fraction_of_retained']}")
    print(f"扰动匹配表已写入：{Path(args.out)}")


if __name__ == "__main__":
    main()
