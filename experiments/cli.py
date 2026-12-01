"""实验装置统一总控命令行入口（`python -m experiments <subcommand>`）。

围绕「抽取金标 -> 问答金标 -> E1 -> E2 -> E3 -> E4」六大执行阶段收敛全链路命令：
- `status`          一屏展示配置校验 + 六大阶段（抽取金标/问答金标/E1/E2/E3/E4）实时在盘进度；数据位置由 `--data-root` 决定
- `validate-matrix` 校验 `matrix.yaml` 与 `models.json` 角色定义、`layers.json` 层规格的交叉一致性
- `run`             按 `matrix.yaml` 运行任一 E1 基线（自动双轨隔离框架 workdir）或组装 `Ours-*` 沙箱；
                    两条模型轨都在正式矩阵里的系统须用 `--track` 指明跑哪一条
- `eval`            按固定依赖顺序串起 E1 `cli_match -> rule_layer -> [fact_retention / judge_layer] -> report_tables`
- `e2-eval`         汇总 E2 全书五层抽样审计（母体加权 CI + book/external 零污染检验）
- `e3-index`        一键构建 E3 第 7+15 章检索底座（`book.npz` + `kb.npz` + 可选 `kb_enriched.npz`）
- `e3-run`          批量执行 E3 六种问答条件作答（自动选择角色并解析 GraphRAG/LightRAG 索引目录）
- `e3-eval`         批量执行 E3 六条件规则层评分 + 双裁判层评分并更新 `e3_qa_table.md`
- `e4-eval`         自动定位单轨/双轨 `Ours-Full` 基线，串行执行 `perturb_match` 与 `stability` 评分
- `report`          一键生成带成对 Bootstrap CI、McNemar 与 Holm 校正的 ESWA 论文表与错误诊断单
- `diagnose`        针对指定单个 `(track, system, run_id)` 秒级打印细粒度错误剖析
- `lint-qa`         审计/清洗 E3 `qa.jsonl`，并支持导出/回写 20 道无据题人工核验表
"""
from __future__ import annotations

import argparse
import csv
import json
import shlex
import subprocess
import sys
from pathlib import Path

from experiments.expkit import matrix, run_bundle
from experiments.expkit.synth.text_windows import DEFAULT_WINDOWS_DIR

DATA_ROOT = "experiments/data"
# 各评分版本的答案键目录，相对数据根目录。合成草稿只是空跑用的草稿，按红线不放进 gold/。
GOLD_SUBDIR_BY_VERSION = {
    "synth-draft": "drafting/adapted-synth-draft",
    "adjudicated": "gold/adjudicated",
    "pooled": "gold/pooled",
}
DEFAULT_GOLD_BY_VERSION = {ver: f"{DATA_ROOT}/{sub}" for ver, sub in GOLD_SUBDIR_BY_VERSION.items()}
# 可选扩展对照条件 KB-Enriched 用的索引：只在 e3-index --with-enriched 时构建。
ENRICHED_KB_INDEX = "kb_enriched.npz"


def cmd_validate_matrix(_args: argparse.Namespace) -> int:
    errs = matrix.validate_matrix_consistency()
    if errs:
        for e in errs:
            print(f"[ERROR] {e}", file=sys.stderr)
        return 1
    systems = matrix.load_systems()
    tracks = matrix.known_tracks()
    print(f"OK: matrix.yaml consistent with models.json and layers.json "
          f"({len(systems)} systems across tracks {list(tracks)})")
    return 0


def _count_pending_window_actions(csv_path: Path) -> tuple[int, int]:
    if not csv_path.is_file():
        return 0, 0
    with open(csv_path, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    pending = sum(
        1 for r in rows if str(r.get("human_action") or "").strip().lower() not in ("keep", "drop")
    )
    return len(rows), pending


def cmd_status(args: argparse.Namespace) -> int:
    from experiments.expkit.freeze import inputs

    data_root = Path(args.data_root)
    runs_root = Path(args.runs) if args.runs else data_root / "runs"
    scores_root = Path(args.scores) if args.scores else data_root / "output" / "scores"
    errs = matrix.validate_matrix_consistency()
    print("=== 0. 实验配置健康度 ===")
    print("  配置一致性:", "PASS" if not errs else f"FAIL ({len(errs)} 项异常)")
    for e in errs:
        print(f"    - {e}")

    print("\n=== ① 抽取金标预标注与审定 ===")
    for ch in (7, 15):
        sdir = data_root / "drafting" / "synth" / f"windows-ch{ch}"
        mt, mp = _count_pending_window_actions(sdir / "review-windows-mentions.csv")
        st, sp = _count_pending_window_actions(sdir / "review-windows-statements.csv")
        print(f"  windows-ch{ch:<2d}: mentions 待审={mp}/{mt} | statements 待审={sp}/{st}")
    for ver, subdir in GOLD_SUBDIR_BY_VERSION.items():
        gp = data_root / subdir
        has_ent = (gp / "entities.csv").is_file()
        has_match = (gp / "entity_matches.csv").is_file()
        print(f"  gold[{ver:11s}]: {'READY' if has_ent else 'MISSING':7s} (matches={'YES' if has_match else 'NO':3s}) -> {gp}")

    print("\n=== ② 问答金标生成与核验 ===")
    qa_path = data_root / "gold" / "qa" / "qa.jsonl"
    qa_meta_path = data_root / "gold" / "qa" / "qa.meta.json"
    if qa_path.is_file():
        qrows = [json.loads(x) for x in qa_path.read_text(encoding="utf-8").splitlines() if x.strip()]
        unsup = [r for r in qrows if r.get("qtype") == "unsupported"]
        ver_n = sum(1 for r in unsup if (r.get("provenance") or {}).get("human_book_verified"))
        src_gold = "?"
        if qa_meta_path.is_file():
            src_gold = json.loads(qa_meta_path.read_text(encoding="utf-8")).get("gold_dir", "?")
        is_draft_src = "synth-draft" in str(src_gold)
        warn = " [注意：当前绑定草稿源，Stage2 须用 gold/adjudicated 重生成]" if is_draft_src else ""
        print(f"  qa.jsonl: {len(qrows)} 题 | 无据题人工核验={ver_n}/{len(unsup)} | 来源={src_gold}{warn}")
    else:
        print("  qa.jsonl: MISSING")

    print("\n=== ③ E1 构建对照与消融 ===")
    refs, _ = (
        run_bundle.iter_e1_runs(runs_root, strict_rounds=False)
        if runs_root.is_dir() else ([], True)
    )
    by_trk_sys: dict[tuple[str, str], list[run_bundle.RunRef]] = {}
    for r in refs:
        by_trk_sys.setdefault((r.track, r.system), []).append(r)

    for trk in matrix.known_tracks():
        print(f"  [Track: {trk}]")
        expected = matrix.expected_rounds(trk)
        for sname, need in expected.items():
            got = by_trk_sys.get((trk, sname), [])
            meta_n = sum(1 for x in got if (x.run_dir / "_meta.json").is_file())
            tag = "OK" if len(got) >= need else "PENDING"
            rids = ", ".join(x.run_id for x in got) or "none"
            print(f"    {tag:7s} {sname:20s} rounds={len(got)}/{need}  _meta={meta_n}/{len(got)}  [{rids}]")

    print("\n=== ④ E2 全书五层抽样审计 ===")
    audit_dir = data_root / "audit"
    draft_dir = data_root / "drafting" / "drafts"
    synth_dir = data_root / "drafting" / "synth"
    for layer in matrix.audit_layers():
        acsv = audit_dir / f"{layer}.csv"
        n_rows = len(inputs.read_csv_rows(acsv)) if acsv.is_file() else 0
        da_ok = (draft_dir / "draft_a" / f"{layer}.csv").is_file()
        db_ok = (draft_dir / "draft_b" / f"{layer}.csv").is_file()
        m_ok = (synth_dir / f"merged-{layer}.csv").is_file()
        print(f"  {layer:12s}: rows={n_rows:<3d} | draft_a={'YES' if da_ok else 'NO ':3s} | draft_b={'YES' if db_ok else 'NO ':3s} | diff={'YES' if m_ok else 'NO ':3s}")

    print("\n=== ⑤ & ⑥ E3 下游问答 / E4 稳定性 / 报告完备度 ===")
    qa_runs_dir = runs_root / "qa"
    main_conds = matrix.main_qa_conditions()
    done_conds = [
        c for c in main_conds
        if qa_runs_dir.is_dir() and any((qa_runs_dir / c).rglob("answers.csv"))
    ]
    print(f"  E3 已产答条件 ({len(done_conds)}/{len(main_conds)}): {', '.join(done_conds) if done_conds else 'none'}")
    e4_pdir = runs_root / "E4" / "perturb"
    e4_variants = [f"{name}-{version}" for name, version in matrix.e4_perturbations()]
    e4_done = sorted(
        p.name for p in e4_pdir.iterdir()
        if p.is_dir() and not p.name.startswith("_") and run_bundle.is_run_dir(p)
    ) if e4_pdir.is_dir() else []
    print(f"  E4 扰动变体 ({len(e4_done)}/{len(e4_variants)}): {', '.join(e4_done) if e4_done else 'none'}")
    for ver in DEFAULT_GOLD_BY_VERSION:
        v_sc = scores_root / ver / "e1" / "rule_layer.json"
        v_rp = scores_root.parent / "reports" / ver / "e1_main_table.md"
        print(f"  reports[{ver:11s}]: e1_scores={'YES' if v_sc.is_file() else 'NO ':3s} | paper_tables={'YES' if v_rp.is_file() else 'NO ':3s}")
    return 0


def build_run_command(args: argparse.Namespace) -> list[str]:
    systems = matrix.load_systems()
    if args.system not in systems:
        raise SystemExit(f"未知系统 {args.system!r}（可选：{list(systems)}）")
    spec = systems[args.system]
    if args.track:
        eff_track = args.track
    else:
        # 缺省只在该系统的正式轨恰好一条时成立；两条轨都正式时不替人选——两条轨分别运行、分别评分，
        # 静默选一条会让人以为跑的就是“这个系统”的那一轮
        formal = matrix.formal_tracks(args.system)
        if len(formal) > 1:
            raise SystemExit(
                f"系统 {args.system} 在 {len(formal)} 条模型轨上都在正式矩阵里（{list(formal)}），"
                "须用 --track 指定；两条轨分别运行、分别评分，没有哪一条是缺省的"
            )
        if not formal:
            raise SystemExit(
                f"系统 {args.system} 在 matrix.yaml 里没有轮次大于 0 的非可选模型轨（现有：{list(spec.tracks)}）"
            )
        eff_track = formal[0]
    if eff_track not in spec.tracks:
        raise SystemExit(f"系统 {args.system} 不支持模型轨 {eff_track!r}（支持：{list(spec.tracks)}）")
    if spec.is_ours:
        cmd = [sys.executable, "-m", spec.runner_module, args.system, args.run_id, "--track", eff_track]
        if args.from_worktree:
            cmd.append("--from-worktree")
        return cmd

    role = args.role or spec.tracks[eff_track].role
    out_root = str(Path(args.out_root) / eff_track)

    cmd = [
        sys.executable, "-m", spec.runner_module,
        "--chapters", args.chapters,
        "--run-id", args.run_id,
        "--role", role,
        "--out-root", out_root,
        "--require-pinned-snapshot",     # 正式运行一律要求模型快照已钉定，没有不要求的跑法
    ]
    if spec.execution_mode == "framework":
        fw_slug = "graphrag" if args.system == "GraphRAG" else "lightrag"
        wdir = getattr(args, "workdir", None) or str(Path("experiments/.work") / fw_slug / eff_track / args.run_id)
        cmd += ["--workdir", wdir]
    if args.no_cache and spec.execution_mode == "script":
        cmd.append("--no-cache")
    if args.dump_prompts and spec.execution_mode == "script":
        cmd += ["--dump-prompts", args.dump_prompts]
    if args.limit_chunks and args.system == "Twostage":
        cmd += ["--limit-chunks", str(args.limit_chunks)]
    return cmd


def cmd_run(args: argparse.Namespace) -> int:
    cmd = build_run_command(args)
    print("CMD:", " ".join(shlex.quote(c) for c in cmd))
    if args.dry_cmd:
        return 0
    return subprocess.run(cmd).returncode


def cmd_eval(args: argparse.Namespace) -> int:
    gold = args.gold or DEFAULT_GOLD_BY_VERSION.get(args.version)
    if not gold:
        raise SystemExit("须通过 --gold 指定答案键目录，或使用标准 --version (synth-draft|adjudicated|pooled)")
    scores_ver = Path(args.scores_root) / args.version
    reports_ver = Path(args.reports_root) / args.version

    from experiments.expkit.freeze import inputs
    from experiments.expkit.match import cli_match
    from experiments.scoring import report_tables, rule_layer

    match_csv = Path(gold) / "entity_matches.csv"
    sys_filter = {s.strip() for s in args.systems.split(",") if s.strip()} if args.systems else None
    trk_filter = {t.strip() for t in args.tracks.split(",") if t.strip()} if args.tracks else None
    target_refs, _ = run_bundle.iter_e1_runs(
        Path(args.runs), systems=sys_filter, tracks=trk_filter, strict_rounds=False
    )

    need_match = True
    missing_match_systems: set[str] | None = None
    if not getattr(args, "rematch", False) and match_csv.is_file() and target_refs:
        existing_rows = inputs.read_csv_rows(match_csv)
        covered_runs = {
            (str(r.get("track") or "").strip(), str(r.get("system") or "").strip(), str(r.get("run_id") or "").strip())
            for r in existing_rows
            if str(r.get("confirmed") or "").strip().lower() == "true"
        }
        uncovered_sys = {
            ref.system for ref in target_refs
            if (ref.track, ref.system, ref.run_id) not in covered_runs
        }
        if not uncovered_sys:
            need_match = False
            print(f"[1/4] 复用已有实体匹配表 -> {match_csv}（保留人工/池化确认；如需重跑匹配请传 --rematch）")
        elif len(uncovered_sys) < len({ref.system for ref in target_refs}):
            missing_match_systems = uncovered_sys

    if need_match:
        match_argv = ["--runs", args.runs, "--gold", gold, "--windows", args.windows]
        if args.no_llm_match:
            match_argv.append("--no-llm")
        if args.auto_confirm or args.version == "synth-draft":
            match_argv.append("--auto-confirm")
        eff_systems = ",".join(sorted(missing_match_systems)) if missing_match_systems else args.systems
        if eff_systems:
            match_argv += ["--systems", eff_systems]
        if args.tracks:
            match_argv += ["--tracks", args.tracks]
        print(f"[1/4] 实体三级漏斗匹配 -> {match_csv}")
        cli_match.main(match_argv)

    rule_argv = [
        "--runs", args.runs,
        "--gold", gold,
        "--out", str(scores_ver / "e1"),
        "--windows", args.windows,
        "--predicates", "experiments/configs/predicates.json",
        "--sources", ".",
        "--grounded-refine",
    ]
    if args.systems:
        rule_argv += ["--systems", args.systems]
    if args.tracks:
        rule_argv += ["--tracks", args.tracks]
    print(f"[2/4] E1 图结构规则层评分 -> {scores_ver / 'e1'}")
    rule_layer.main(rule_argv)

    if not args.skip_judges:
        # 裁判层的模块到这一步才导入：事实保留评分依赖的 pydantic 只随 judge extra 装上，
        # 不带裁判的确定性评分（--skip-judges）不该因为缺它而跑不了
        from experiments.scoring import fact_retention, judge_layer

        print(f"[3/4] E1 事实保留双版评分与书内证据支持率 -> {scores_ver / 'e1'}")
        fr_argv = [
            "--runs", args.runs, "--gold", gold, "--windows", args.windows,
            "--context-mode", "both", "--out", str(scores_ver / "e1"),
        ]
        ev_argv = [
            "--mode", "e1", "--runs", args.runs, "--windows", args.windows,
            "--out", str(scores_ver / "e1"),
        ]
        if args.systems:
            fr_argv += ["--systems", args.systems]
            ev_argv += ["--systems", args.systems]
        if args.tracks:
            fr_argv += ["--tracks", args.tracks]
            ev_argv += ["--tracks", args.tracks]
        if args.limit:
            fr_argv += ["--limit", str(args.limit)]
        fact_retention.main(fr_argv)
        judge_layer.main(ev_argv)
    else:
        print("[3/4] 已按 --skip-judges 跳过 LLM 裁判层，直接生成确定性统计表")

    print(f"[4/4] 生成 ESWA 统计汇总表、消融归因表与错误诊断单 -> {reports_ver}")
    report_tables.build_all_reports(
        scores_ver, reports_ver, runs_root=args.runs, gold_dir=gold, windows_dir=args.windows
    )
    print(f"Eval pipeline completed -> {reports_ver}")
    return 0


def cmd_e2_eval(args: argparse.Namespace) -> int:
    from experiments.scoring import audit_score

    out_dir = Path(args.scores_root) / args.version / "e2"
    audit_score.main(["--audit", args.audit, "--out", str(out_dir)])
    return 0


def cmd_e3_index(args: argparse.Namespace) -> int:
    idx_dir = Path(args.index_dir)
    idx_dir.mkdir(parents=True, exist_ok=True)
    index_files = matrix.e3_indexes()
    cmds = [
        [
            sys.executable, "-m", "experiments.expkit.qa.retrieval",
            "--mode", "book", "--chapters", args.chapters,
            "--inputs", args.sources_md, "--out", str(idx_dir / index_files["book"]),
        ],
        [
            sys.executable, "-m", "experiments.expkit.qa.retrieval",
            "--mode", "kb", "--kb-scope", "book", "--chapters", args.chapters,
            "--inputs", args.tables, "--out", str(idx_dir / index_files["kb"]),
        ],
    ]
    if args.with_enriched:
        cmds.append([
            sys.executable, "-m", "experiments.expkit.qa.retrieval",
            "--mode", "kb", "--kb-scope", "all", "--chapters", args.chapters,
            "--inputs", args.tables, "--out", str(idx_dir / ENRICHED_KB_INDEX),
        ])
    for cmd in cmds:
        print("CMD:", " ".join(shlex.quote(c) for c in cmd))
        if not args.dry_cmd:
            rc = subprocess.run(cmd).returncode
            if rc != 0:
                return rc
    return 0


# E3 框架检索上下文要读的索引文件：GraphRAG 读 output/ 下的三张 parquet，LightRAG 读工作目录里的图谱
FRAMEWORK_INDEX_FILES = {
    "graphrag": ("entities.parquet", "relationships.parquet", "text_units.parquet"),
    "lightrag": ("graph_chunk_entity_relation.graphml",),
}


def _auto_find_framework_dir(fw_slug: str, track: str, is_graphrag: bool) -> Path | None:
    """按目录名从新到旧，找最近一轮索引文件齐全的框架工作目录；没有就返回 None。

    GraphRAG 取 `<workdir>/output`，LightRAG 取 workdir 本身。只有目录、索引文件不全的不算：中断的一轮会留下
    空的或只写了一半的 output 目录，它的名字往往还排在最后、最先被看到。
    """
    root = Path("experiments/.work") / fw_slug
    search_bases = ([root / track, root] if track else [root / "glm", root / "deepseek", root])
    required = FRAMEWORK_INDEX_FILES[fw_slug]
    for base in search_bases:
        if not base.is_dir():
            continue
        for sub in sorted((d for d in base.iterdir() if d.is_dir()), key=lambda d: d.name, reverse=True):
            cand = (sub / "output") if is_graphrag else sub
            if all((cand / name).is_file() for name in required):
                return cand
    return None


def cmd_e3_run(args: argparse.Namespace) -> int:
    conds = [x.strip() for x in args.conditions.split(",") if x.strip()]
    cond_specs = matrix.qa_conditions()
    undeclared = [c for c in conds if c not in cond_specs]
    if undeclared:
        raise SystemExit(f"问答条件 {undeclared} 未在 matrix.yaml 的 qa_conditions 里声明（可选：{list(cond_specs)}）")
    idx_dir = Path(args.index_dir)
    index_files = matrix.e3_indexes()
    for cond in conds:
        role = args.answer_role or cond_specs[cond]["role"]
        cmd = [
            sys.executable, "-m", "experiments.runners.qa.qa_answer",
            "--qa", args.qa,
            "--condition", cond,
            "--answer-role", role,
            "--run-id", args.run_id,
            "--out-root", args.out_root,
            "--top-k", str(args.top_k),
        ]
        if cond in ("BookRAG", "BookPlusKB"):
            cmd += ["--book-index", str(idx_dir / index_files["book"])]
        if cond in ("KB", "BookPlusKB"):
            cmd += ["--kb-index", str(idx_dir / index_files["kb"])]
        elif cond == "KB-Enriched":
            cmd += ["--kb-index", str(idx_dir / ENRICHED_KB_INDEX)]
        elif cond == "GraphRAG":
            gdir = Path(args.graphrag_index_dir) if args.graphrag_index_dir else _auto_find_framework_dir("graphrag", args.track, True)
            if not gdir:
                raise SystemExit(
                    "未找到 GraphRAG 索引目录；请先运行 E1 GraphRAG 或显式传入 --graphrag-index-dir <workdir>/output"
                )
            cmd += ["--graphrag-index-dir", str(gdir)]
        elif cond == "LightRAG":
            ldir = Path(args.lightrag_workdir) if args.lightrag_workdir else _auto_find_framework_dir("lightrag", args.track, False)
            if not ldir:
                raise SystemExit(
                    "未找到 LightRAG 工作目录；请先运行 E1 LightRAG 或显式传入 --lightrag-workdir <workdir>"
                )
            cmd += ["--lightrag-workdir", str(ldir)]

        if args.limit:
            cmd += ["--limit", str(args.limit)]
        if args.no_cache:
            cmd.append("--no-cache")
        print(f"[E3 Run: {cond}]", " ".join(shlex.quote(c) for c in cmd))
        if not args.dry_cmd:
            rc = subprocess.run(cmd).returncode
            if rc != 0:
                return rc
    return 0


def _find_qa_run_dir(runs_qa: Path, cond: str, run_id_prefix: str | None) -> Path | None:
    cdir = runs_qa / cond
    if not cdir.is_dir():
        return None
    matches: list[Path] = []
    for role_dir in sorted(cdir.iterdir()):
        if not role_dir.is_dir():
            continue
        for rdir in sorted(role_dir.iterdir()):
            if not (rdir.is_dir() and (rdir / "answers.csv").is_file()):
                continue
            if run_id_prefix and not (rdir.name == run_id_prefix or rdir.name.startswith(f"{run_id_prefix}-")):
                continue
            matches.append(rdir)
    return matches[-1] if matches else None


def cmd_e3_eval(args: argparse.Namespace) -> int:
    from experiments.scoring import judge_layer, qa_rule, report_tables

    runs_qa = Path(args.runs_qa)
    scores_ver = Path(args.scores_root) / args.version
    reports_ver = Path(args.reports_root) / args.version
    conds = [x.strip() for x in args.conditions.split(",") if x.strip()]

    scored_any = False
    for cond in conds:
        rdir = _find_qa_run_dir(runs_qa, cond, args.run_id)
        if rdir is None:
            print(f"  [跳过 {cond}] 未找到匹配的 answers.csv（目录：{runs_qa / cond}）")
            continue
        scored_any = True
        ans_csv = rdir / "answers.csv"
        ctx_jsonl = rdir / "contexts.jsonl"
        print(f"[E3 Rule: {cond}] <- {rdir}")
        rule_argv = [
            "--answers", str(ans_csv),
            "--qa", args.qa,
            "--out", str(scores_ver / "e3" / "rule"),
        ]
        if ctx_jsonl.is_file():
            rule_argv += ["--contexts", str(ctx_jsonl)]
        qa_rule.main(rule_argv)

        if not args.skip_judges:
            print(f"[E3 Judge: {cond}] <- {rdir}")
            j_argv = [
                "--answers", str(ans_csv),
                "--qa", args.qa,
                "--judges", args.judges,
                "--out", str(scores_ver / "e3" / "judge" / cond),
            ]
            if ctx_jsonl.is_file():
                j_argv += ["--contexts", str(ctx_jsonl)]
            judge_layer.main(j_argv)

    if not scored_any:
        raise SystemExit(f"在 {runs_qa} 下未找到任何可评分的 E3 条件目录")

    report_tables.build_all_reports(scores_ver, reports_ver, runs_root=str(runs_qa.parent))
    print(f"E3 评分与统计汇总已更新 -> {reports_ver / 'e3_qa_table.md'}")
    return 0


def cmd_e4_eval(args: argparse.Namespace) -> int:
    from experiments.expkit.stability import perturb_match
    from experiments.scoring import stability

    runs_root = Path(args.runs)
    cand_ours = (
        [runs_root / args.track / "Ours-Full"]
        if args.track
        else [runs_root / "glm" / "Ours-Full", runs_root / "deepseek" / "Ours-Full"]
    )
    ours_dir = next((p for p in cand_ours if p.is_dir()), None)
    if ours_dir is None:
        raise SystemExit(f"未找到 Ours-Full 运行目录（已查找：{[str(p) for p in cand_ours]}）")

    round_dirs = sorted(p for p in ours_dir.iterdir() if p.is_dir() and run_bundle.is_run_dir(p))
    if not round_dirs:
        raise SystemExit(f"{ours_dir} 下没有含 entities.csv 的有效运行轮次")

    out_e4 = Path(args.scores_root) / args.version / "e4"
    matches_dir = out_e4 / "perturb-matches"
    e4_root = Path(args.e4_runs)
    has_perturb = (e4_root / "perturb").is_dir() and any(
        p.is_dir() and not p.name.startswith("_") and run_bundle.is_run_dir(p)
        for p in (e4_root / "perturb").iterdir()
    )

    st_argv = ["--out", str(out_e4)]
    if len(round_dirs) >= 2:
        st_argv += ["--deliverable-runs", str(ours_dir)]
    else:
        print(f"提示：{ours_dir} 当前仅 {len(round_dirs)} 轮（需 >=2 轮才计算轮间交付物稳定性）")

    if has_perturb:
        # 扰动对比要拿基线轮作参照：所指的那一轮找不到就停下，不拿排在最前的轮次顶替
        baseline_dir = next(
            (p for p in round_dirs
             if p.name == args.baseline_run_id or p.name.startswith(f"{args.baseline_run_id}-")),
            None,
        )
        if baseline_dir is None:
            raise SystemExit(
                f"{ours_dir} 下没有 run_id 以 {args.baseline_run_id!r} 开头的轮次"
                f"（现有：{[p.name for p in round_dirs]}）；请用 --baseline-run-id 指定扰动对比要用的基线轮"
            )
        print(f"[1/2] 生成第 7 章扰动变体实体匹配表（基线：{baseline_dir}）-> {matches_dir}")
        perturb_match.build_perturb_matches(
            e4_root, baseline_dir, matches_dir, overwrite=args.force
        )
        st_argv += [
            "--runs", str(e4_root),
            "--perturb-baseline", str(baseline_dir),
            "--perturb-matches-dir", str(matches_dir),
        ]
    elif len(round_dirs) < 2:
        raise SystemExit(
            f"无法执行 E4 评分：{ours_dir} 不足 2 轮，且 {e4_root / 'perturb'} 下尚无已完成的扰动沙箱产物"
        )

    print(f"[2/2] 计算 E4 稳定性指标 -> {out_e4 / 'stability.json'}")
    stability.main(st_argv)
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    from experiments.scoring import report_tables

    gold = args.gold or DEFAULT_GOLD_BY_VERSION.get(args.version)
    scores_ver = Path(args.scores_root) / args.version
    reports_ver = Path(args.reports_root) / args.version
    bundle = report_tables.build_all_reports(
        scores_ver,
        reports_ver,
        runs_root=args.runs if Path(args.runs).is_dir() else None,
        gold_dir=gold if gold and Path(gold).is_dir() else None,
        windows_dir=args.windows if Path(args.windows).is_dir() else None,
        n_boot=args.n_boot,
    )
    print(f"Reports written ({len(bundle['e1_systems'])} systems) -> {reports_ver}")
    return 0


def cmd_diagnose(args: argparse.Namespace) -> int:
    from experiments.scoring import report_tables

    rroot = Path(args.runs)
    tracks_to_try = [args.track] if args.track else list(matrix.known_tracks())
    chosen_dir = None
    chosen_track = args.track
    for trk in tracks_to_try:
        parent = rroot / trk / args.system
        exact = parent / args.run_id
        if exact.is_dir():
            chosen_dir, chosen_track = exact, trk
            break
        cands = sorted(parent.glob(f"{args.run_id}*")) if parent.is_dir() else []
        if cands:
            chosen_dir, chosen_track = cands[0], trk
            break
    if chosen_dir is None:
        raise SystemExit(f"找不到运行目录：{rroot}/<{'|'.join(tracks_to_try)}>/{args.system}/{args.run_id}*")
    diag = report_tables.diagnose_run_errors(
        chosen_dir, args.gold, args.windows, track=chosen_track, max_examples=args.max_examples
    )
    print(report_tables.render_diagnosis_markdown([diag]))
    return 0


def cmd_lint_qa(args: argparse.Namespace) -> int:
    from experiments.expkit.qa import qa_lint

    argv = ["--qa", args.qa, "--gold", args.gold]
    if args.fix_out:
        argv += ["--fix-out", args.fix_out]
    if args.export_unsupported:
        argv += ["--export-unsupported", args.export_unsupported]
    if args.apply_unsupported:
        argv += ["--apply-unsupported", args.apply_unsupported]
    qa_lint.main(argv)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python -m experiments",
        description="ESWA 测评实验统一管理与调试入口（配置单一真源：experiments/configs/matrix.yaml）",
    )
    sub = ap.add_subparsers(dest="subcmd", required=True)

    p_st = sub.add_parser("status", help="一屏查看六大阶段（抽取金标/问答金标/E1/E2/E3/E4）实时在盘进度")
    p_st.add_argument("--data-root", default=DATA_ROOT,
                      help="数据根目录，其下有 runs/、gold/、drafting/、audit/ 与 output/（缺省 experiments/data）")
    p_st.add_argument("--runs", default=None, help="运行根目录（缺省 <数据根目录>/runs）")
    p_st.add_argument("--scores", default=None, help="评分根目录（缺省 <数据根目录>/output/scores）")
    p_st.set_defaults(func=cmd_status)

    p_vm = sub.add_parser("validate-matrix", help="校验 matrix.yaml 与 models.json、layers.json 的一致性")
    p_vm.set_defaults(func=cmd_validate_matrix)

    p_run = sub.add_parser("run", help="按 matrix.yaml 运行指定 E1 基线或组装 Ours-* 沙箱")
    p_run.add_argument("--system", required=True, help="系统名（如 Onestep / SingleShot-Contract / Twostage / GraphRAG / LightRAG / Ours-Full）")
    p_run.add_argument("--track", default="", choices=("", "deepseek", "glm"),
                       help="模型轨（deepseek 或 glm）。系统只在一条正式轨上运行时可省；两条轨都正式时必须指定")
    p_run.add_argument("--run-id", default="r1", help="运行标识（如 r1-20261128）")
    p_run.add_argument("--chapters", default="7,15")
    p_run.add_argument("--role", default=None, help="可选：手动覆盖角色名")
    p_run.add_argument("--out-root", default="experiments/data/runs")
    p_run.add_argument("--workdir", default=None, help="GraphRAG/LightRAG 索引工作目录覆盖（双轨默认按 track 自动隔离）")
    p_run.add_argument("--no-cache", action="store_true")
    p_run.add_argument("--dump-prompts", default=None)
    p_run.add_argument("--limit-chunks", type=int, default=None)
    p_run.add_argument("--from-worktree", action="store_true", help="Ours-* 组装时从当前工作树取材")
    p_run.add_argument("--dry-cmd", action="store_true", help="仅打印解析出的底层命令，不实际执行")
    p_run.set_defaults(func=cmd_run)

    p_ev = sub.add_parser("eval", help="一键串行执行 E1 匹配 -> 规则评分 -> [可选裁判层] -> ESWA 论文表与错误诊断")
    p_ev.add_argument("--version", default="synth-draft", help="评分版本名（synth-draft | adjudicated | pooled）")
    p_ev.add_argument("--runs", default="experiments/data/runs")
    p_ev.add_argument("--gold", default=None, help="答案键目录（缺省按 --version 自动映射）")
    p_ev.add_argument("--windows", default=DEFAULT_WINDOWS_DIR)
    p_ev.add_argument("--scores-root", default="experiments/data/output/scores")
    p_ev.add_argument("--reports-root", default="experiments/data/output/reports")
    p_ev.add_argument("--systems", default=None, help="仅评指定系统（逗号分隔）")
    p_ev.add_argument("--tracks", default=None, help="仅评指定模型轨（deepseek,glm）")
    p_ev.add_argument("--skip-judges", action="store_true", help="跳过耗时的 LLM 双裁判层，快速跑通确定性图结构评分与诊断")
    p_ev.add_argument("--no-llm-match", action="store_true", help="匹配步不调 match_assist LLM（仅离线 Tier1/2）")
    p_ev.add_argument("--rematch", action="store_true", help="强制重跑实体匹配（默认已有完整确认表时直接复用，且重跑亦继承既有人工确认）")
    p_ev.add_argument("--auto-confirm", action="store_true")
    p_ev.add_argument("--limit", type=int, default=None, help="Debug 开关：限制事实保留断言评测量")
    p_ev.set_defaults(func=cmd_eval)

    p_e2 = sub.add_parser("e2-eval", help="执行 E2 建成库五层抽样审计统计（母体加权 CI + 双源零污染检验）")
    p_e2.add_argument("--version", default="adjudicated")
    p_e2.add_argument("--audit", default="experiments/data/audit")
    p_e2.add_argument("--scores-root", default="experiments/data/output/scores")
    p_e2.set_defaults(func=cmd_e2_eval)

    p_e3i = sub.add_parser("e3-index", help="一键构建 E3 第 7+15 章检索底座（book.npz + kb.npz）")
    p_e3i.add_argument("--chapters", default="7,15")
    p_e3i.add_argument("--sources-md", default="02-sources/02-Markdown")
    p_e3i.add_argument("--tables", default="04-knowledge/tables")
    p_e3i.add_argument("--index-dir", default="experiments/.work/index")
    p_e3i.add_argument("--with-enriched", action="store_true", help="额外构建含外部补足的 kb_enriched.npz")
    p_e3i.add_argument("--dry-cmd", action="store_true")
    p_e3i.set_defaults(func=cmd_e3_index)

    p_e3r = sub.add_parser("e3-run", help="批量执行 E3 问答六条件作答（支持 --conditions 过滤单跑）")
    p_e3r.add_argument("--run-id", default="r1")
    p_e3r.add_argument("--conditions", default=",".join(matrix.main_qa_conditions()),
                       help="逗号分隔的问答条件（缺省为 matrix.yaml 里全部主条件）")
    p_e3r.add_argument("--qa", default="experiments/data/gold/qa/qa.jsonl")
    p_e3r.add_argument("--out-root", default="experiments/data/runs/qa")
    p_e3r.add_argument("--index-dir", default="experiments/.work/index")
    p_e3r.add_argument("--track", default="glm", help="自动检索 GraphRAG/LightRAG 工作目录时优先查找的模型轨（默认 glm）")
    p_e3r.add_argument("--graphrag-index-dir", default=None)
    p_e3r.add_argument("--lightrag-workdir", default=None)
    p_e3r.add_argument("--answer-role", default=None, help="可选：强制覆盖全部条件的作答角色")
    p_e3r.add_argument("--top-k", type=int, default=5)
    p_e3r.add_argument("--limit", type=int, default=None)
    p_e3r.add_argument("--no-cache", action="store_true")
    p_e3r.add_argument("--dry-cmd", action="store_true")
    p_e3r.set_defaults(func=cmd_e3_run)

    p_e3e = sub.add_parser("e3-eval", help="批量执行 E3 六条件规则层评分 + 双裁判评分并生成 e3_qa_table.md")
    p_e3e.add_argument("--version", default="synth-draft")
    p_e3e.add_argument("--run-id", default=None, help="可选：限定匹配指定 run_id 前缀的作答目录")
    p_e3e.add_argument("--conditions", default=",".join(matrix.main_qa_conditions()),
                       help="逗号分隔的问答条件（缺省为 matrix.yaml 里全部主条件）")
    p_e3e.add_argument("--qa", default="experiments/data/gold/qa/qa.jsonl")
    p_e3e.add_argument("--runs-qa", default="experiments/data/runs/qa")
    p_e3e.add_argument("--scores-root", default="experiments/data/output/scores")
    p_e3e.add_argument("--reports-root", default="experiments/data/output/reports")
    p_e3e.add_argument("--judges", default="judge_a,judge_b")
    p_e3e.add_argument("--skip-judges", action="store_true", help="仅重跑零成本规则层评分并刷新报表")
    p_e3e.set_defaults(func=cmd_e3_eval)

    p_e4 = sub.add_parser("e4-eval", help="执行 E4 交付物轮间稳定性 + 第 7 章排版扰动不变性")
    p_e4.add_argument("--version", default="adjudicated")
    p_e4.add_argument("--track", default="", choices=("", "deepseek", "glm"), help="指定 Ours-Full 所在模型轨（缺省按 glm -> deepseek 查找）")
    p_e4.add_argument("--baseline-run-id", default="r1", help="扰动对比所用的 Ours-Full 基线轮前缀（默认 r1）")
    p_e4.add_argument("--runs", default="experiments/data/runs")
    p_e4.add_argument("--e4-runs", default="experiments/data/runs/E4")
    p_e4.add_argument("--scores-root", default="experiments/data/output/scores")
    p_e4.add_argument("--force", action="store_true", help="强制覆盖已有 perturb-matches 配对表")
    p_e4.set_defaults(func=cmd_e4_eval)

    p_rp = sub.add_parser("report", help="从已有 scores 目录生成 ESWA 主表、消融归因表、McNemar/Holm 检验与错误诊断")
    p_rp.add_argument("--version", default="synth-draft")
    p_rp.add_argument("--runs", default="experiments/data/runs")
    p_rp.add_argument("--gold", default=None)
    p_rp.add_argument("--windows", default=DEFAULT_WINDOWS_DIR)
    p_rp.add_argument("--scores-root", default="experiments/data/output/scores")
    p_rp.add_argument("--reports-root", default="experiments/data/output/reports")
    p_rp.add_argument("--n-boot", type=int, default=1000)
    p_rp.set_defaults(func=cmd_report)

    p_dg = sub.add_parser("diagnose", help="对单轮运行输出细粒度错误案例分解（Debug 调优利器）")
    p_dg.add_argument("--system", required=True)
    p_dg.add_argument("--run-id", default="r1")
    p_dg.add_argument("--track", default="")
    p_dg.add_argument("--runs", default="experiments/data/runs")
    p_dg.add_argument("--gold", default="experiments/data/drafting/adapted-synth-draft")
    p_dg.add_argument("--windows", default=DEFAULT_WINDOWS_DIR)
    p_dg.add_argument("--max-examples", type=int, default=10)
    p_dg.set_defaults(func=cmd_diagnose)

    p_lq = sub.add_parser("lint-qa", help="审计/清洗 E3 qa.jsonl，并支持导出与回写 20 道无据题人工核验表")
    p_lq.add_argument("--qa", default="experiments/data/gold/qa/qa.jsonl")
    p_lq.add_argument("--gold", default="experiments/data/drafting/adapted-synth-draft")
    p_lq.add_argument("--fix-out", default=None)
    p_lq.add_argument("--export-unsupported", default=None, help="导出 20 道无据题人工核验 CSV 路径")
    p_lq.add_argument("--apply-unsupported", default=None, help="将人工填妥的无据题核验 CSV 回写至 qa.jsonl")
    p_lq.set_defaults(func=cmd_lint_qa)

    return ap


def main(argv: list[str] | None = None) -> None:
    ap = build_parser()
    args = ap.parse_args(argv)
    rc = args.func(args)
    raise SystemExit(rc)


if __name__ == "__main__":
    main()
