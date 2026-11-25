"""E1 实体对齐批量执行入口：runs/<system>/<run_id>/ × 答案键目录 → entity_matches.csv。

对每个参评系统与运行轮次独立执行三级漏斗对齐（`matching.match_entities_funnel`）与一对一竞争裁决
（`matching.adjudicate_match_pairs`），按 `(system, run_id)` 显式隔离落盘，防止同名/同 slug 实体
跨轮次或跨系统串配：
- `<gold>/entity_matches.csv`：主匹配表（含 `system, run_id, gold_id, sys_id, match_type, tier, confirmed, reason`）
- `<gold>/entity_matches_ambiguity.csv`：待人工复核歧义队列（`multi_match` 落败对 + `low_confidence` 低置信对）
- `<gold>/entity_matches_meta.json`：各轮次覆盖率、各漏斗层级计数、模式与调用成本台账

用法示例：
  # Stage1-Dryrun 离线零成本空跑（Tier 1 精确跨度/名称锁定预置 confirmed=true，Tier 2 歧义进队列）
  python -m experiments.expkit.match.cli_match \\
      --runs experiments/data/runs \\
      --gold experiments/data/drafting/adapted-synth-draft \\
      --windows experiments/data/drafting/windows \\
      --no-llm --auto-confirm

  # Stage2-Eval 完整三级漏斗（含 match_assist LLM 消歧，留人工确认歧义项）
  python -m experiments.expkit.match.cli_match \\
      --runs experiments/data/runs \\
      --gold experiments/data/gold/adjudicated \\
      --windows experiments/data/drafting/windows
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from experiments.expkit.freeze import inputs
from experiments.expkit.match import matching

SCOPED_MAIN_HEADER = [
    "system", "run_id", "gold_id", "sys_id", "match_type", "tier", "confirmed", "reason",
]
SCOPED_AMB_HEADER = [
    "system", "run_id", "gold_id", "sys_id", "match_type", "tier",
    "confidence", "reason", "reason_code",
]

# E4 与 QA 子目录不属 E1 构建运行目录
_NON_E1_SYSTEM_DIRS = frozenset({"E4", "qa"})


def _read_required_csv(path: Path) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(f"核心文件缺失：{path}")
    return inputs.read_csv_rows(path)


def _read_optional_csv(path: Path) -> list[dict]:
    return inputs.read_csv_rows(path) if path.exists() else []


def match_all_runs(
    runs_root: Path | str,
    gold_dir: Path | str,
    *,
    windows_dir: Path | str | None = None,
    out_csv: Path | str | None = None,
    ambiguity_csv: Path | str | None = None,
    meta_json: Path | str | None = None,
    client=None,
    embed_fn=None,
    threshold: float = 0.8,
    auto_confirm: bool = False,
    top_k: int = 5,
    batch_size: int = 20,
    systems: set[str] | None = None,
) -> dict:
    """对 runs_root 下全部参评系统的各轮次执行独立三级漏斗对齐并写出匹配表。"""
    runs_path = Path(runs_root)
    gold_path = Path(gold_dir)
    if not runs_path.is_dir():
        raise FileNotFoundError(f"--runs 目录不存在：{runs_path}")
    if not gold_path.is_dir():
        raise FileNotFoundError(f"--gold 目录不存在：{gold_path}")

    gold_entities = {r["gold_id"]: r for r in _read_required_csv(gold_path / "entities.csv")}
    gold_relations = _read_optional_csv(gold_path / "relations.csv")
    gold_mentions = _read_optional_csv(gold_path / "mentions.csv")

    out_path = Path(out_csv) if out_csv is not None else (gold_path / "entity_matches.csv")
    amb_path = Path(ambiguity_csv) if ambiguity_csv is not None else (gold_path / "entity_matches_ambiguity.csv")
    meta_path = Path(meta_json) if meta_json is not None else (out_path.parent / "entity_matches_meta.json")

    all_rows: list[dict] = []
    all_amb: list[dict] = []
    cost_rows: list[dict] = []
    runs_summary: dict[str, dict[str, dict]] = {}

    for system_dir in sorted(runs_path.iterdir()):
        if not system_dir.is_dir() or system_dir.name.startswith("_"):
            continue
        if system_dir.name in _NON_E1_SYSTEM_DIRS:
            continue
        if systems is not None and system_dir.name not in systems:
            continue

        for run_dir in sorted(system_dir.iterdir()):
            if not run_dir.is_dir() or run_dir.name.startswith("_"):
                continue
            if not (run_dir / "entities.csv").exists():
                continue

            sys_name = system_dir.name
            run_id = run_dir.name
            if windows_dir is not None:
                from experiments.expkit.eval import window_scope
                proj = window_scope.project_run_to_window(run_dir, windows_dir)
                sys_entities = proj["entities"]
                sys_relations = proj["relations"]
                entity_meta = proj["entity_meta"]
                sys_mentions = proj["mentions"]
            else:
                sys_entities = {r["entity_id"]: r for r in _read_required_csv(run_dir / "entities.csv")}
                sys_relations = _read_optional_csv(run_dir / "relations.csv")
                entity_meta = {r["entity_id"]: r for r in _read_optional_csv(run_dir / "entity_meta.csv")}
                sys_mentions = _read_optional_csv(run_dir / "mentions.csv")

            dropped: list[int] = []
            pairs = matching.match_entities_funnel(
                gold_entities,
                sys_entities,
                client=client,
                run_id=f"{sys_name}/{run_id}",
                gold_mentions=gold_mentions,
                sys_mentions=sys_mentions,
                entity_meta=entity_meta,
                gold_relations=gold_relations,
                sys_relations=sys_relations,
                embed_fn=embed_fn,
                top_k=top_k,
                batch_size=batch_size,
                cost_rows_out=cost_rows,
                dropped_out=dropped,
            )
            rows, queue = matching.adjudicate_match_pairs(
                pairs,
                threshold=threshold,
                auto_confirm=auto_confirm,
                system=sys_name,
                run_id=run_id,
            )
            all_rows.extend(rows)
            all_amb.extend(queue)

            tier_counts = Counter(r.get("tier") or "unknown" for r in rows)
            confirmed_rows = [r for r in rows if r["confirmed"] == "true"]
            confirmed_tiers = Counter(r.get("tier") or "unknown" for r in confirmed_rows)
            runs_summary.setdefault(sys_name, {})[run_id] = {
                "gold_entities": len(gold_entities),
                "sys_entities_in_scope": len(sys_entities),
                "raw_candidates": len(pairs),
                "retained_1to1": len(rows),
                "confirmed": len(confirmed_rows),
                "ambiguous_queue": len(queue),
                "llm_dropped": sum(dropped),
                "retained_by_tier": dict(sorted(tier_counts.items())),
                "confirmed_by_tier": dict(sorted(confirmed_tiers.items())),
            }

    for path, header, data_rows in (
        (out_path, SCOPED_MAIN_HEADER, all_rows),
        (amb_path, SCOPED_AMB_HEADER, all_amb),
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=header)
            w.writeheader()
            w.writerows(data_rows)

    meta = {
        "mode": "llm_funnel" if client is not None else "offline_tier1_tier2",
        "auto_confirm": auto_confirm,
        "threshold": threshold,
        "window_projected": windows_dir is not None,
        "total_retained": len(all_rows),
        "total_confirmed": sum(1 for r in all_rows if r["confirmed"] == "true"),
        "total_ambiguous": len(all_amb),
        "runs": runs_summary,
        "llm_calls": len(cost_rows),
        "llm_usd": round(sum(float(c.get("usd", 0.0)) for c in cost_rows), 6),
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if cost_rows:
        cost_path = out_path.parent / "match-cost.jsonl"
        cost_path.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in cost_rows),
            encoding="utf-8",
        )
    return meta


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="python -m experiments.expkit.match.cli_match",
        description="对参评系统各运行轮次执行三级漏斗实体对齐并生成轮次隔离的 entity_matches.csv",
    )
    ap.add_argument("--runs", required=True, help="运行产物根目录（如 experiments/data/runs）")
    ap.add_argument("--gold", required=True, help="答案键目录（如 experiments/data/drafting/adapted-synth-draft）")
    ap.add_argument("--windows", default=None, help="可选：37 段金标窗口目录（如 experiments/data/drafting/windows）")
    ap.add_argument("--out", default=None, help="主匹配表输出路径（默认 <gold>/entity_matches.csv）")
    ap.add_argument("--ambiguity-out", default=None, help="歧义队列输出路径（默认 <gold>/entity_matches_ambiguity.csv）")
    ap.add_argument("--models", default="experiments/configs/models.json", help="模型配置文件路径")
    ap.add_argument("--role", default="match_assist", help="Tier 3 消歧角色名（默认 match_assist）")
    ap.add_argument("--no-llm", action="store_true",
                    help="离线模式（不调付费 LLM API）：Tier 1 跨度/唯一名称精确锁定，Tier 2 候选进歧义队列")
    ap.add_argument("--embed", action="store_true", help="启用本机 embed_unified 稠密向量参与 Tier 2 召回")
    ap.add_argument("--auto-confirm", action="store_true",
                    help="对 confidence >= threshold 的非歧义保留对预置 confirmed=true（Stage1-Dryrun 空跑口径；歧义项不预置）")
    ap.add_argument("--threshold", type=float, default=0.8, help="非歧义确认置信度阈值（默认 0.8）")
    ap.add_argument("--top-k", type=int, default=5, help="Tier 2 每金标簇召回候选上限（默认 5）")
    ap.add_argument("--batch-size", type=int, default=20, help="Tier 3 单次 LLM 消歧金标批大小（默认 20）")
    ap.add_argument("--systems", default=None, help="可选：仅对齐逗号分隔的指定系统目录名")
    args = ap.parse_args(argv)

    if args.windows and not Path(args.windows).is_dir():
        ap.error(f"--windows 目录不存在：{args.windows}")

    client = None
    embed_fn = None
    if not args.no_llm or args.embed:
        from experiments.expkit.runtime import llm
        models = llm.load_models(args.models)
        if not args.no_llm:
            client = llm.client_for_role(models, args.role)
        if args.embed:
            from experiments.expkit.runtime import embed as embed_mod
            ec = embed_mod.embedder_for_role(models, "embed_unified")
            embed_fn = ec.embed

    sys_filter = {x.strip() for x in args.systems.split(",") if x.strip()} if args.systems else None
    meta = match_all_runs(
        args.runs,
        args.gold,
        windows_dir=args.windows,
        out_csv=args.out,
        ambiguity_csv=args.ambiguity_out,
        client=client,
        embed_fn=embed_fn,
        threshold=args.threshold,
        auto_confirm=args.auto_confirm,
        top_k=args.top_k,
        batch_size=args.batch_size,
        systems=sys_filter,
    )
    n_runs = sum(len(v) for v in meta["runs"].values())
    out_disp = args.out or str(Path(args.gold) / "entity_matches.csv")
    print(
        f"matched {len(meta['runs'])} systems ({n_runs} runs): "
        f"retained={meta['total_retained']} confirmed={meta['total_confirmed']} "
        f"ambiguous={meta['total_ambiguous']} -> {out_disp}"
    )


if __name__ == "__main__":
    main()
