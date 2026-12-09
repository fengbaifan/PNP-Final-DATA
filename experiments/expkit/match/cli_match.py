"""E1 实体匹配批量执行入口：runs/<系统>/<run_id>/ × 金标目录 → entity_matches.csv。

对每个参评系统与运行轮次、逐章独立执行三级漏斗匹配（`matching.match_entities_funnel`）与一对一竞争裁决
（`matching.adjudicate_match_pairs`），按轨道、系统、轮次、章隔离落盘，防止同名实体跨轮次、跨系统、跨章串配：
- `<gold>/entity_matches.csv`：主匹配表，每行多一列 `chapter`。规则层、事实保留评分、统计制表、单盲池化经
  `match_table.confirmed_pairs_for_run` 读它；某一轮在某一章没有已确认配对落进评测范围即拒评
- `<gold>/entity_matches_ambiguity.csv`：待人工复核歧义队列（`multi_match` 落败对 + `low_confidence` 低置信对）
- `<gold>/entity_matches_meta.json`：各轮次覆盖率、各漏斗层级计数、模式与调用成本台账

金标实体是跨页的簇，可以跨章。逐章匹配时，一个簇在哪些章有页块就在哪些章各配一次，于是一个全书归并的系统实体
（如 rome）在第 7 章与第 15 章可以各配到各章的簇；不给窗口目录时只有一组，范围是全章的书内对象。

用法示例：
  # Stage1-Dryrun 离线零成本空跑（Tier 1 精确跨度/名称锁定预置 confirmed=true，Tier 2 歧义进队列）
  python -m experiments.expkit.match.cli_match \\
      --runs experiments/data/runs \\
      --gold experiments/data/drafting/synth-draft \\
      --windows experiments/data/windows \\
      --no-llm --auto-confirm

  # Stage2-Eval 完整三级漏斗（含 match_assist LLM 消歧，留人工确认歧义项）
  python -m experiments.expkit.match.cli_match \\
      --runs experiments/data/runs \\
      --gold experiments/data/gold/adjudicated \\
      --windows experiments/data/windows
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from experiments.expkit import inputs
from experiments.expkit import run_bundle
from experiments.expkit.gold import load_gold
from experiments.expkit.match import match_table, matching
from experiments.expkit.match.match_table import (
    MATCH_COLUMNS,
    MATCHES_FILE,
    match_rows_for_csv,
    parse_match_rows,
)
from experiments.expkit.text_windows import chapter_of

SCOPED_MAIN_HEADER = list(MATCH_COLUMNS)
SCOPED_AMB_HEADER = [
    "track", "system", "run_id", "chapter", "gold_id", "sys_id", "match_type", "tier",
    "confidence", "reason", "reason_code",
]


def _write_csv(path: Path, header: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)


def _first_chapter(entity: dict) -> int:
    return min(chapter_of(page) for page in entity["pages"])


def _tagged(row: dict, *, track: str, system: str, run_id: str, chapter: int | None, gold, confirmed: bool) -> dict:
    """匹配表的一行：带上轨道与章。只有一组时（chapter 为 None），章取这个金标实体有页块的第一章。"""
    return {"track": track, "system": system, "run_id": run_id,
            "chapter": chapter if chapter is not None else _first_chapter(gold.entity(row["gold_id"])),
            "gold_id": row["gold_id"], "sys_id": row["sys_id"], "match_type": row["match_type"],
            "tier": row.get("tier") or "", "confirmed": confirmed, "reason": row["reason"]}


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
    tracks: set[str] | None = None,
    replace_all: bool = False,
) -> dict:
    """对 runs_root 下参评系统的各轮次执行独立三级漏斗匹配并写出匹配表（支持双轨隔离与增量 upsert）。"""
    runs_path = Path(runs_root)
    gold_path = Path(gold_dir)
    if not runs_path.is_dir():
        raise FileNotFoundError(f"--runs 目录不存在：{runs_path}")
    if not gold_path.is_dir():
        raise FileNotFoundError(f"--gold 目录不存在：{gold_path}")
    gold = load_gold(gold_path)
    edges = gold.graph_edges()

    out_path = Path(out_csv) if out_csv is not None else (gold_path / MATCHES_FILE)
    amb_path = Path(ambiguity_csv) if ambiguity_csv is not None else (gold_path / "entity_matches_ambiguity.csv")
    meta_path = Path(meta_json) if meta_json is not None else (out_path.parent / "entity_matches_meta.json")

    all_rows: list[dict] = []
    all_amb: list[dict] = []
    cost_rows: list[dict] = []
    runs_summary: dict[str, dict[str, dict]] = {}
    touched_scopes: set[tuple[str, str, str]] = set()
    # 给了窗口目录就逐章分组匹配；不给只有一组，范围是全章的书内对象
    groups = (match_table.chapter_groups(gold) if windows_dir is not None
              else [(None, {entity["id"]: entity for entity in gold.entities})])

    # 非 --replace-all 重跑时，继承既有 entity_matches.csv 中已由人工裁决或单盲池化确认的记录，严禁静默抹空
    prev_decisions: dict[tuple, bool] = {}
    prev_confirmed_by_scope: dict[tuple[str, str, str, int], list[dict]] = {}
    if not replace_all and out_path.exists():
        for row in parse_match_rows(inputs.read_csv_rows(out_path)):
            if not row["system"] or not row["run_id"] or not row["gold_id"] or not row["sys_id"]:
                continue
            key = (row["track"], row["system"], row["run_id"], row["chapter"], row["gold_id"], row["sys_id"])
            prev_decisions[key] = row["confirmed"]
            if row["confirmed"]:
                prev_confirmed_by_scope.setdefault(key[:4], []).append(row)

    run_refs, multi_track = run_bundle.iter_e1_runs(
        runs_path, systems=systems, tracks=tracks, strict_rounds=False
    )

    from experiments.expkit.eval import window_scope

    for ref in run_refs:
        sys_name = ref.system
        run_id = ref.run_id
        trk = ref.track
        run_dir = ref.run_dir
        sys_key = ref.system_key(multi_track)
        touched_scopes.add((trk, sys_name, run_id))
        proj = (window_scope.project_run_to_window(run_dir, windows_dir) if windows_dir is not None
                else window_scope.filter_book_run(run_dir))   # 全章口径：与规则层同口径，只留书内对象
        sys_entities = proj["entities"]

        rows: list[dict] = []
        queue: list[dict] = []
        raw_cand_n = 0
        dropped: list[int] = []
        by_chapter: dict[int | None, dict] = {}
        for ch, chapter_gold in groups:
            if windows_dir is not None:
                proj_ch = window_scope.project_run_to_window(run_dir, windows_dir, chapters=(ch,))
                run_id_tag = f"{sys_key}/{run_id}@ch{ch}"
            else:
                proj_ch, run_id_tag = proj, f"{sys_key}/{run_id}"
            chapter_edges = [s for s in edges if (ch is None or chapter_of(s["id"].split(":")[0]) == ch)
                             and s["subject"] in chapter_gold and s["object"] in chapter_gold]
            pairs_ch = matching.match_entities_funnel(
                chapter_gold,
                proj_ch["entities"],
                client=client,
                run_id=run_id_tag,
                sys_mentions=proj_ch["mentions"],
                entity_meta=proj_ch["entity_meta"],
                gold_edges=chapter_edges,
                sys_relations=proj_ch["relations"],
                embed_fn=embed_fn,
                top_k=top_k,
                batch_size=batch_size,
                cost_rows_out=cost_rows,
                dropped_out=dropped,
            )
            raw_cand_n += len(pairs_ch)
            rows_ch, queue_ch = matching.adjudicate_match_pairs(
                pairs_ch, threshold=threshold, auto_confirm=auto_confirm, system=sys_name, run_id=run_id)
            tags = {"track": trk, "system": sys_name, "run_id": run_id, "chapter": ch, "gold": gold}
            rows.extend(_tagged(r, **tags, confirmed=r["confirmed"] == "true") for r in rows_ch)
            queue.extend({**_tagged(q, **tags, confirmed=False), "confidence": q["confidence"],
                          "reason_code": q["reason_code"]} for q in queue_ch)
            by_chapter[ch] = {
                "gold_entities": len(chapter_gold),
                "sys_entities_in_scope": len(proj_ch["entities"]),
                "retained_1to1": len(rows_ch),
                "confirmed": 0,  # 在下方统一继承既有人工确认后回填
                "ambiguous_queue": len(queue_ch),
            }

        # 恢复既有人工裁决（confirmed 为真或假）及人工从歧义表提升或盲池注入的确认对
        if prev_decisions:
            for r in rows:
                key = (trk, sys_name, run_id, r["chapter"], r["gold_id"], r["sys_id"])
                if key in prev_decisions:
                    r["confirmed"] = prev_decisions[key]
            present = {(r["chapter"], r["gold_id"], r["sys_id"]) for r in rows}
            used_gold = {(r["chapter"], r["gold_id"]) for r in rows if r["confirmed"]}
            used_sys = {(r["chapter"], r["sys_id"]) for r in rows if r["confirmed"]}
            for scope, previous in prev_confirmed_by_scope.items():
                if scope[:3] != (trk, sys_name, run_id):
                    continue
                for pr in previous:
                    key = (scope[3], pr["gold_id"], pr["sys_id"])
                    if key in present or not gold.has_entity(pr["gold_id"]):
                        continue
                    if windows_dir is None and scope[3] != _first_chapter(gold.entity(pr["gold_id"])):
                        continue          # 只有一组时，一个金标实体只保留它第一章的那条配对
                    if (scope[3], pr["gold_id"]) not in used_gold and (scope[3], pr["sys_id"]) not in used_sys:
                        rows.append({column: pr[column] for column in MATCH_COLUMNS})
                        present.add(key)
                        used_gold.add((scope[3], pr["gold_id"]))
                        used_sys.add((scope[3], pr["sys_id"]))
            queue = [q for q in queue
                     if (trk, sys_name, run_id, q["chapter"], q["gold_id"], q["sys_id"]) not in prev_decisions]
        for ch, meta_ch in by_chapter.items():
            meta_ch["confirmed"] = sum(1 for r in rows if r["confirmed"] and (ch is None or r["chapter"] == ch))

        all_rows.extend(rows)
        all_amb.extend(queue)

        tier_counts = Counter(r.get("tier") or "unknown" for r in rows)
        confirmed_rows = [r for r in rows if r["confirmed"]]
        confirmed_tiers = Counter(r.get("tier") or "unknown" for r in confirmed_rows)
        run_entry = {
            "track": trk,
            "gold_entities": len(gold.entities),
            "sys_entities_in_scope": len(sys_entities),
            "raw_candidates": raw_cand_n,
            "retained_1to1": len(rows),
            "confirmed": len(confirmed_rows),
            "ambiguous_queue": len(queue),
            "llm_dropped": sum(dropped),
            "retained_by_tier": dict(sorted(tier_counts.items())),
            "confirmed_by_tier": dict(sorted(confirmed_tiers.items())),
            "by_chapter": {("ch%d" % ch if ch is not None else "all"): meta_ch for ch, meta_ch in by_chapter.items()},
        }
        runs_summary.setdefault(sys_key, {})[run_id] = run_entry

    # 增量 upsert：当指定了 --systems / --tracks（或单轨指向共享金标目录且未要求 --replace-all）时，
    # 保留既有表内不属于本次扫描 (track, system) 的其他系统/模型轨配对，彻底根除局部重跑清空全表的问题。
    is_partial = (systems is not None) or (tracks is not None) or any(ref.track for ref in run_refs)
    if is_partial and not replace_all and out_path.exists():
        touched_sys_tracks = {(trk, sname) for trk, sname, _ in touched_scopes}

        def _kept_elsewhere(row: dict) -> bool:
            return bool(row["system"]) and (row["track"], row["system"]) not in touched_sys_tracks

        all_rows = [row for row in parse_match_rows(inputs.read_csv_rows(out_path)) if _kept_elsewhere(row)] + all_rows
        if amb_path.exists():
            all_amb = [{column: row.get(column) or "" for column in SCOPED_AMB_HEADER}
                       for row in inputs.read_csv_rows(amb_path)
                       if _kept_elsewhere({"track": row.get("track"), "system": row.get("system")})] + all_amb
        if meta_path.exists():
            try:
                old_meta = json.loads(meta_path.read_text(encoding="utf-8"))
                merged_runs = dict(old_meta.get("runs") or {})
                merged_runs.update(runs_summary)
                runs_summary = merged_runs
            except Exception:
                pass

    _write_csv(out_path, SCOPED_MAIN_HEADER, match_rows_for_csv(all_rows))
    # 歧义队列都没有确认，这一栏不写
    _write_csv(amb_path, SCOPED_AMB_HEADER, [{k: v for k, v in row.items() if k != "confirmed"} for row in all_amb])

    meta = {
        "mode": "llm_funnel" if client is not None else "offline_tier1_tier2",
        "auto_confirm": auto_confirm,
        "threshold": threshold,
        "window_projected": windows_dir is not None,
        "window_grouping": "per_chapter" if windows_dir is not None and len(groups) > 1 else "single_scope",
        "total_retained": len(all_rows),
        "total_confirmed": sum(1 for r in all_rows if r["confirmed"]),
        "total_ambiguous": len(all_amb),
        "runs": runs_summary,
        "llm_calls": len(cost_rows),
        "llm_usd": round(sum(float(c.get("usd", 0.0)) for c in cost_rows), 6),
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if cost_rows:
        (out_path.parent / "match-cost.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in cost_rows), encoding="utf-8")
    return meta


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="python -m experiments.expkit.match.cli_match",
        description="对参评系统各运行轮次执行三级漏斗实体匹配并生成轮次、章隔离的 entity_matches.csv",
    )
    ap.add_argument("--runs", required=True, help="运行产物根目录（如 experiments/data/runs）")
    ap.add_argument("--gold", required=True, help="金标目录（如 experiments/data/drafting/synth-draft）")
    ap.add_argument("--windows", default=None, help="可选：金标窗口目录（如 experiments/data/windows），逐章匹配")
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
    ap.add_argument("--systems", default=None, help="可选：仅匹配逗号分隔的指定系统目录名（默认增量合并更新，不清空其他系统）")
    ap.add_argument("--tracks", default=None, help="可选：仅匹配逗号分隔的模型轨（如 deepseek,glm）")
    ap.add_argument("--replace-all", action="store_true", help="强制整表覆盖而非增量合并")
    ap.add_argument("--no-cache", action="store_true", help="禁用 Tier 3 LLM 消歧的本地 SQLite 断点缓存")
    args = ap.parse_args(argv)

    if args.windows and not Path(args.windows).is_dir():
        ap.error(f"--windows 目录不存在：{args.windows}")

    client = None
    embed_fn = None
    if not args.no_llm or args.embed:
        from experiments.expkit.runtime import llm
        models = llm.load_models(args.models)
        if not args.no_llm:
            client = llm.client_for_role(
                models,
                args.role,
                cache_namespace=None if args.no_cache else f"match_assist:{args.role}",
            )
        if args.embed:
            from experiments.expkit.runtime import embed as embed_mod
            ec = embed_mod.embedder_for_role(models, "embed_unified")
            embed_fn = lambda texts: ec.embed(texts)[0]  # noqa: E731

    sys_filter = {x.strip() for x in args.systems.split(",") if x.strip()} if args.systems else None
    trk_filter = {x.strip() for x in args.tracks.split(",") if x.strip()} if args.tracks else None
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
        tracks=trk_filter,
        replace_all=args.replace_all,
    )
    n_runs = sum(len(v) for v in meta["runs"].values())
    out_disp = args.out or str(Path(args.gold) / MATCHES_FILE)
    print(
        f"matched {len(meta['runs'])} systems ({n_runs} runs): "
        f"retained={meta['total_retained']} confirmed={meta['total_confirmed']} "
        f"ambiguous={meta['total_ambiguous']} -> {out_disp}"
    )


if __name__ == "__main__":
    main()
