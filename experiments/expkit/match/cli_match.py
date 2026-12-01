"""E1 实体匹配批量执行入口：runs/<system>/<run_id>/ × 答案键目录 → entity_matches.csv。

对每个参评系统与运行轮次独立执行三级漏斗匹配（`matching.match_entities_funnel`）与一对一竞争裁决
（`matching.adjudicate_match_pairs`），按 `(system, run_id)` 显式隔离落盘，防止同名/同 slug 实体
跨轮次或跨系统串配：
- `<gold>/entity_matches.csv`：主匹配表（含 `system, run_id, gold_id, sys_id, match_type, tier, confirmed, reason`）；
  规则层、事实保留评分、单盲池化经 `match_table.confirmed_pairs_for_run` 读它，某一轮没有已确认配对落进评测范围即拒评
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

from experiments.expkit import run_bundle
from experiments.expkit.freeze import inputs
from experiments.expkit.match import match_table, matching

SCOPED_MAIN_HEADER = [
    "track", "system", "run_id", "gold_id", "sys_id", "match_type", "tier", "confirmed", "reason",
]
SCOPED_AMB_HEADER = [
    "track", "system", "run_id", "gold_id", "sys_id", "match_type", "tier",
    "confidence", "reason", "reason_code",
]

# E4 与 QA 子目录下放的不是 E1 的 run 目录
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
    touched_scopes: set[tuple[str, str, str]] = set()
    win_groups = match_table.partition_gold_by_window(gold_entities, windows_dir, gold_relations)

    # 非 --replace-all 重跑时，继承既有 entity_matches.csv 中已由人工裁决或单盲池化确认的记录，严禁静默抹空
    prev_decisions: dict[tuple[str, str, str, str, str], str] = {}
    prev_confirmed_by_scope: dict[tuple[str, str, str], list[dict]] = {}
    if not replace_all and out_path.exists():
        for r in _read_optional_csv(out_path):
            c_val = str(r.get("confirmed") or "").strip().lower()
            if c_val not in ("true", "false"):
                continue
            r_trk = str(r.get("track") or "").strip()
            r_sys = str(r.get("system") or "").strip()
            r_rid = str(r.get("run_id") or "").strip()
            gid = str(r.get("gold_id") or "").strip()
            sid = str(r.get("sys_id") or "").strip()
            if r_sys and r_rid and gid and sid:
                prev_decisions[(r_trk, r_sys, r_rid, gid, sid)] = c_val
                if c_val == "true":
                    prev_confirmed_by_scope.setdefault((r_trk, r_sys, r_rid), []).append(
                        {col: str(r.get(col) or "") for col in SCOPED_MAIN_HEADER}
                    )

    run_refs, multi_track = run_bundle.iter_e1_runs(
        runs_path, systems=systems, tracks=tracks, strict_rounds=False
    )

    for ref in run_refs:
        sys_name = ref.system
        run_id = ref.run_id
        trk = ref.track
        run_dir = ref.run_dir
        sys_key = ref.system_key(multi_track)
        touched_scopes.add((trk, sys_name, run_id))

        from experiments.expkit.eval import window_scope
        if windows_dir is not None:
            proj = window_scope.project_run_to_window(run_dir, windows_dir, write_membership=False)
        else:
            proj = window_scope.filter_book_run(run_dir)   # 全章口径：与 rule_layer 同口径，只留书内对象

        if win_groups is not None:
            # 6.D5 / M2 方案 B：评测按章窗口分组执行三级漏斗与一对一竞争裁决，
            # 使全书归并后的跨章同名实体（如 rome/venice/paris）可在第 7 章与第 15 章各自一对一锁定。
            rows: list[dict] = []
            queue: list[dict] = []
            raw_cand_n = 0
            dropped: list[int] = []
            by_win_meta: dict[str, dict] = {}
            for ch, ch_gold_ents in win_groups:
                proj_ch = window_scope.project_run_to_window(
                    run_dir, windows_dir, chapters=(ch,), write_membership=False
                )
                ch_gold_rels = [
                    r for r in gold_relations
                    if r.get("subj") in ch_gold_ents and r.get("obj") in ch_gold_ents
                ]
                ch_gold_mentions = [
                    m for m in gold_mentions if m.get("gold_id") in ch_gold_ents
                ]
                pairs_ch = matching.match_entities_funnel(
                    ch_gold_ents,
                    proj_ch["entities"],
                    client=client,
                    run_id=f"{sys_key}/{run_id}@ch{ch}",
                    gold_mentions=ch_gold_mentions,
                    sys_mentions=proj_ch["mentions"],
                    entity_meta=proj_ch["entity_meta"],
                    gold_relations=ch_gold_rels,
                    sys_relations=proj_ch["relations"],
                    embed_fn=embed_fn,
                    top_k=top_k,
                    batch_size=batch_size,
                    cost_rows_out=cost_rows,
                    dropped_out=dropped,
                )
                raw_cand_n += len(pairs_ch)
                rows_ch, queue_ch = matching.adjudicate_match_pairs(
                    pairs_ch,
                    threshold=threshold,
                    auto_confirm=auto_confirm,
                    system=sys_name,
                    run_id=run_id,
                )
                for r in rows_ch:
                    r["track"] = trk
                    r["reason"] = f"[ch{ch}] {r['reason']}".strip() if r.get("reason") else f"[ch{ch}]"
                for q in queue_ch:
                    q["track"] = trk
                    q["reason"] = f"[ch{ch}] {q['reason']}".strip() if q.get("reason") else f"[ch{ch}]"
                rows.extend(rows_ch)
                queue.extend(queue_ch)
                by_win_meta[f"ch{ch}"] = {
                    "gold_entities": len(ch_gold_ents),
                    "sys_entities_in_scope": len(proj_ch["entities"]),
                    "retained_1to1": len(rows_ch),
                    "confirmed": 0,  # 在下方统一继承既有人工确认后回填
                    "ambiguous_queue": len(queue_ch),
                }
            sys_entities = proj["entities"]
        else:
            sys_entities = proj["entities"]
            sys_relations = proj["relations"]
            entity_meta = proj["entity_meta"]
            sys_mentions = proj["mentions"]

            dropped = []
            pairs = matching.match_entities_funnel(
                gold_entities,
                sys_entities,
                client=client,
                run_id=f"{sys_key}/{run_id}",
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
            raw_cand_n = len(pairs)
            rows, queue = matching.adjudicate_match_pairs(
                pairs,
                threshold=threshold,
                auto_confirm=auto_confirm,
                system=sys_name,
                run_id=run_id,
            )
            for r in rows:
                r["track"] = trk
            for q in queue:
                q["track"] = trk
            by_win_meta = {}

        # 恢复既有人工裁决（confirmed=true/false）及人工从歧义表提升或盲池注入的确认对
        if prev_decisions:
            for r in rows:
                pk = (trk, sys_name, run_id, r["gold_id"], r["sys_id"])
                if pk in prev_decisions:
                    r["confirmed"] = prev_decisions[pk]
            present_pairs = {(r["gold_id"], r["sys_id"]) for r in rows}
            used_g = {r["gold_id"] for r in rows if r["confirmed"] == "true"}
            used_win_s = {
                (match_table.infer_gold_chapter(r["gold_id"], gold_entities.get(r["gold_id"])), r["sys_id"])
                for r in rows if r["confirmed"] == "true"
            }
            for pr in prev_confirmed_by_scope.get((trk, sys_name, run_id), ()):
                gid, sid = pr["gold_id"], pr["sys_id"]
                if (gid, sid) in present_pairs or gid not in gold_entities:
                    continue
                g_win = match_table.infer_gold_chapter(gid, gold_entities.get(gid))
                if gid not in used_g and (g_win, sid) not in used_win_s:
                    rows.append(dict(pr))
                    present_pairs.add((gid, sid))
                    used_g.add(gid)
                    used_win_s.add((g_win, sid))
            queue = [
                q for q in queue
                if (trk, sys_name, run_id, q["gold_id"], q["sys_id"]) not in prev_decisions
            ]
        if by_win_meta and win_groups is not None:
            for ch, ch_gold_ents in win_groups:
                by_win_meta[f"ch{ch}"]["confirmed"] = sum(
                    1 for r in rows if r["confirmed"] == "true" and r["gold_id"] in ch_gold_ents
                )

        all_rows.extend(rows)
        all_amb.extend(queue)

        tier_counts = Counter(r.get("tier") or "unknown" for r in rows)
        confirmed_rows = [r for r in rows if r["confirmed"] == "true"]
        confirmed_tiers = Counter(r.get("tier") or "unknown" for r in confirmed_rows)
        run_entry = {
            "track": trk,
            "gold_entities": len(gold_entities),
            "sys_entities_in_scope": len(sys_entities),
            "raw_candidates": raw_cand_n,
            "retained_1to1": len(rows),
            "confirmed": len(confirmed_rows),
            "ambiguous_queue": len(queue),
            "llm_dropped": sum(dropped),
            "retained_by_tier": dict(sorted(tier_counts.items())),
            "confirmed_by_tier": dict(sorted(confirmed_tiers.items())),
        }
        if by_win_meta:
            run_entry["by_window"] = by_win_meta
        runs_summary.setdefault(sys_key, {})[run_id] = run_entry

    # 增量 upsert：当指定了 --systems / --tracks（或单轨指向共享金标目录且未要求 --replace-all）时，
    # 保留既有表内不属于本次扫描 (track, system) 的其他系统/模型轨配对，彻底根除局部重跑清空全表的问题。
    is_partial = (systems is not None) or (tracks is not None) or any(ref.track for ref in run_refs)
    if is_partial and not replace_all and out_path.exists():
        touched_sys_tracks = {(trk, sname) for trk, sname, _ in touched_scopes}

        def _keep_old(row: dict) -> bool:
            r_trk = str(row.get("track") or "").strip()
            r_sys = str(row.get("system") or "").strip()
            if not r_sys:
                return False
            return (r_trk, r_sys) not in touched_sys_tracks

        kept_main = [
            {col: str(r.get(col) or "") for col in SCOPED_MAIN_HEADER}
            for r in _read_optional_csv(out_path) if _keep_old(r)
        ]
        kept_amb = [
            {col: str(r.get(col) or "") for col in SCOPED_AMB_HEADER}
            for r in _read_optional_csv(amb_path) if _keep_old(r)
        ]
        all_rows = kept_main + all_rows
        all_amb = kept_amb + all_amb
        if meta_path.exists():
            try:
                old_meta = json.loads(meta_path.read_text(encoding="utf-8"))
                merged_runs = dict(old_meta.get("runs") or {})
                merged_runs.update(runs_summary)
                runs_summary = merged_runs
            except Exception:
                pass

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
        "window_grouping": "per_chapter" if win_groups is not None else "single_scope",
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
        description="对参评系统各运行轮次执行三级漏斗实体匹配并生成轮次隔离的 entity_matches.csv",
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
            embed_fn = lambda texts: ec.embed(texts)[0]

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
    out_disp = args.out or str(Path(args.gold) / "entity_matches.csv")
    print(
        f"matched {len(meta['runs'])} systems ({n_runs} runs): "
        f"retained={meta['total_retained']} confirmed={meta['total_confirmed']} "
        f"ambiguous={meta['total_ambiguous']} -> {out_disp}"
    )


if __name__ == "__main__":
    main()
