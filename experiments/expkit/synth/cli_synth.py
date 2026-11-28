"""草稿审定链命令行入口（RUNBOOK-Stage1-Run 第 2 步逐条可复制执行）：

    # 1) 生成原文窗口（离线，不调模型）
    python -m experiments.expkit.synth.cli_synth windows \
        --tables 04-knowledge/tables --coverage 04-knowledge/tables/s2-coverage.csv \
        --chapters 7,15 --out experiments/data/drafting/windows
    # 2a) 窗口穷尽抽取（调模型；每段一次调用；金标推进，先跑）
    python -m experiments.expkit.synth.cli_synth extract \
        --windows experiments/data/drafting/windows --chapters 7,15 \
        --out experiments/data/drafting/drafts
    # 2b) 审计抽样表预裁决（调模型；每行一次调用；对已建 KB 抽取结果的
    #     直接审计，E2 轨道，可后补）
    python -m experiments.expkit.synth.cli_synth preannotate \
        --audit experiments/data/audit --out experiments/data/drafting/drafts
    #    两命令并发默认 5；全量运行传探针值（初判 8）
    # 3) 比对两份草稿 → 一致项(merged-*) + 分歧队列(disputes-*)（离线；
    #    金标推进先行时 --only windows 只比窗口，审计侧后补后重跑全量）
    python -m experiments.expkit.synth.cli_synth diff \
        --drafts experiments/data/drafting/drafts --chapters 7,15 --out experiments/data/drafting/synth
    # 3b) 关系视图派生（离线；schema v2 起关系金标由此派生，不再独立标注）
    python -m experiments.expkit.synth.cli_synth derive \
        --dir experiments/data/drafting/drafts/draft_a/windows-ch7 \
        --out experiments/data/drafting/synth/derived-relations-a-ch7.csv
    # 4) 生成裁判校准题集 ~50 条（离线；消费审计侧 merged-*，须 2b/3 审计
    #    轨道跑完才可执行）
    python -m experiments.expkit.synth.cli_synth calibration \
        --merged experiments/data/drafting/synth --qa experiments/data/gold/qa/qa.jsonl \
        --out experiments/data/drafting/synth/calibration-set.jsonl

2026-11-21 用户裁决拆分：原 preannotate 单命令捆绑的窗口穷尽抽取与审计表
预裁决是两条轨道（输入/输出/时机/下游消费方均不同——前者喂金标链
diff→derive，后者喂 E2 审计与校准题集），拆为 extract 与 preannotate
两个子命令，diff 增 --only 联动。
角色（draft_a/draft_b）读 configs/models.json，为唯一模型切换点。
审计抽样表（--audit 目录）由 expkit.audit.sheets.build_sheets 预先生成
（experiments/data/audit/ 已入库，Stage1-Run 直接用）。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments.expkit.synth import calibration_set, deriver, diff, preannotate, text_windows

DEFAULT_MODELS = "experiments/configs/models.json"
DEFAULT_LAYERS = "experiments/configs/layers.json"
AUDIT_LAYERS = ("entities", "statements", "relations", "decisions", "fields")


def _chapters(s: str) -> list[str]:
    return [x.strip() for x in s.split(",") if x.strip()]


def cmd_windows(args) -> None:
    # --n-segments 单值或与 --chapters 等长的逗号列表（某章整章段数不足时显式逐章指定）
    n_raw = str(args.n_segments)
    n_segments: int | list[int]
    n_segments = ([int(x) for x in n_raw.split(",")]
                  if "," in n_raw else int(n_raw))
    if isinstance(n_segments, list) and len(n_segments) != len(_chapters(args.chapters)):
        raise SystemExit("--n-segments 逗号列表须与 --chapters 一一对应")
    out = text_windows.build_text_windows(
        args.tables, args.coverage, _chapters(args.chapters), args.out,
        n_segments=n_segments)
    meta = json.loads((Path(out) / "_meta.json").read_text(encoding="utf-8"))
    for ch, m in meta["windows"].items():
        print(f"OK windows-ch{ch}.csv：{m['segments']} 段")
    print(f"自查：cat {out}/_meta.json（texts_sha256 冻结窗口内容）")


def cmd_extract(args) -> None:
    """窗口穷尽抽取（金标推进）：原文窗口逐段调模型产 mentions/statements。"""
    from experiments.expkit.runtime.llm import client_for_role, load_models
    if args.concurrency < 1:
        raise SystemExit("--concurrency 须 ≥ 1")
    models = load_models(args.models)
    for role in [r.strip() for r in args.roles.split(",") if r.strip()]:
        client = client_for_role(models, role)
        role_dir = Path(args.out) / role
        for ch in _chapters(args.chapters):
            src = Path(args.windows) / f"windows-ch{ch}.csv"
            preannotate.extract_windows(src, client, role_dir / f"windows-ch{ch}",
                                        retries=args.retries,
                                        concurrency=args.concurrency)
        print(f"OK {role_dir}/（各章穷尽抽取；"
              f"cost.jsonl 在各章子目录，system=synth）")


def cmd_preannotate(args) -> None:
    """审计抽样表预裁决（E2 轨道）：五层逐行调模型填裁决草稿。"""
    from experiments.expkit.runtime.llm import client_for_role, load_models
    if args.concurrency < 1:
        raise SystemExit("--concurrency 须 ≥ 1")
    models = load_models(args.models)
    for role in [r.strip() for r in args.roles.split(",") if r.strip()]:
        client = client_for_role(models, role)
        role_dir = Path(args.out) / role
        for layer in AUDIT_LAYERS:
            src = Path(args.audit) / f"{layer}.csv"
            preannotate.fill_audit(src, layer, client, role_dir / f"{layer}.csv",
                                   retries=args.retries,
                                   concurrency=args.concurrency)
        print(f"OK {role_dir}/（审计抽样表五层；"
              f"cost.jsonl 在本目录，system=synth）")


def cmd_diff(args) -> None:
    roles = [r.strip() for r in args.roles.split(",") if r.strip()]
    if len(roles) != 2:
        raise SystemExit("--roles 须恰好两个角色（a/b 两侧）")
    if args.only in ("all", "audit"):
        layers_cfg = json.loads(
            Path(args.layers_config).read_text(encoding="utf-8"))["layers"]
        for layer in AUDIT_LAYERS:
            key = layers_cfg[layer]["id"]
            res = diff.diff_audit(Path(args.drafts) / roles[0] / f"{layer}.csv",
                                  Path(args.drafts) / roles[1] / f"{layer}.csv",
                                  key=key, fields=preannotate.diff_fields(layer),
                                  layer=layer, out_dir=args.out)
            print(f"{layer}: agreed={res['agreed']} disputed={res['disputed']} "
                  f"rate={res['disagreement_rate']}")
    if args.only in ("all", "windows"):
        win_root = Path(args.windows) if getattr(args, "windows", None) else None
        for ch in _chapters(args.chapters):
            w_csv = (win_root / f"windows-ch{ch}.csv") if win_root else None
            res = diff.diff_windows(Path(args.drafts) / roles[0] / f"windows-ch{ch}",
                                    Path(args.drafts) / roles[1] / f"windows-ch{ch}",
                                    Path(args.out) / f"windows-ch{ch}",
                                    windows_csv=w_csv)
            for layer, m in res.items():
                print(f"windows-ch{ch}/{layer}: agreed={m['agreed']} "
                      f"only_a={m['only_a']} only_b={m['only_b']}")
    print(f"自查：{args.out}/merged-*.csv（一致项=合成草稿 v0 分母）、"
          f"disputes-*.csv（分歧优先队列，Stage2-Gold 人工先看）")


def cmd_derive(args) -> None:
    counts = deriver.derive_relations(args.dir, args.out)
    print("自查：同目录 derive-meta.json（关系/属性/端点无效/unmapped 计数——"
          "链接损耗披露）；unmapped 行 pred 留空、pred_free 保留，Stage2-Gold 优先处理")


def cmd_build_gold(args) -> None:
    """将窗口 diff 产物构建为 Schema v3 四表目录（空跑 adapted-synth-draft 或正式审定 gold/adjudicated）。"""
    out_path = Path(args.out)
    resolved_parts = [p.lower() for p in out_path.resolve().parts]
    if args.mode == "synth-draft" and "gold" in resolved_parts:
        raise SystemExit(
            f"红线阻断：--mode synth-draft 合成草稿严禁写入 gold/ 目录（收到 --out {args.out}）；"
            f"请输出到 experiments/data/drafting/adapted-synth-draft"
        )
    synth_root = Path(args.synth)
    ch_list = _chapters(args.chapters)
    win_dirs = [synth_root / f"windows-ch{ch}" for ch in ch_list]
    for wd in win_dirs:
        if not wd.is_dir():
            raise SystemExit(f"窗口比对目录不存在：{wd}")
    clusters = (
        [Path(x.strip()) for x in args.clusters.split(",") if x.strip()]
        if args.clusters
        else None
    )
    meta = deriver.derive_gold_v3(
        win_dirs,
        out_path,
        cluster_csvs=clusters,
        mode=args.mode,
    )
    print(
        f"OK build-gold ({args.mode}) -> {out_path}："
        f"entities={meta['entities']} mentions={meta['mentions']} "
        f"statements={meta['statements']} relations={meta['relations']}"
    )


def cmd_calibration(args) -> None:
    from experiments.expkit.analysis import spans
    from experiments.expkit.freeze import inputs

    src_root = Path(args.sources) if getattr(args, "sources", None) else inputs.REPO_ROOT
    resolver = spans.make_resolver(src_root)
    qa_ans_map: dict[str, str] = {}
    if getattr(args, "answers", None) and Path(args.answers).is_file():
        for r in inputs.read_csv_rows(Path(args.answers)):
            if r.get("question_id") and r.get("answer"):
                qa_ans_map[r["question_id"]] = r["answer"]
    out = calibration_set.build_calibration_set(
        args.merged, args.qa, args.out, resolver=resolver, qa_answers=qa_ans_map or None
    )
    meta = json.loads((Path(out).parent / "calibration-meta.json")
                      .read_text(encoding="utf-8"))
    print(f"OK {out}：{meta['actual']}（requested={meta['requested']}）")
    print("自查：逐条填 human_verdict.score（0/1）后喂 "
          "scoring.judge_calibration --set")


def cmd_apply_audit(args) -> None:
    """将 E2 审计侧 merged-* 一致项与人工填妥的 disputes-* 分歧项合并回审计表目录。"""
    summary = diff.apply_audit_adjudication(
        args.audit,
        args.synth,
        args.out,
        layers_cfg_path=args.layers_config,
        strict=not args.allow_partial,
    )
    for layer, st in summary.items():
        print(
            f"apply-audit[{layer}]: total={st['total']} "
            f"agreed_auto={st['agreed_auto']} "
            f"disputes_adjudicated={st['disputes_adjudicated']} "
            f"disputes_pending={st['disputes_pending']}"
        )
    print(f"OK E2 审定表已写至 {args.out}（可直接传给 scoring.audit_score --audit）")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(
        prog="python -m experiments.expkit.synth.cli_synth",
        description="草稿审定链：windows 原文窗口 → extract 窗口穷尽抽取 / "
                    "preannotate 审计表预裁决 → diff 比对 → calibration 校准题集")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("windows", help="生成各章原文窗口 CSV（离线）")
    p.add_argument("--tables", required=True, help="04-knowledge/tables 目录")
    p.add_argument("--coverage", required=True, help="s2-coverage.csv 路径")
    p.add_argument("--chapters", required=True, help="章号逗号分隔，如 7,15")
    p.add_argument("--out", required=True, help="输出目录（如 experiments/data/drafting/windows）")
    p.add_argument("--n-segments", default="20",
                   help="每章段数：单值或与 --chapters 等长的逗号列表（默认 20）")
    p.set_defaults(fn=cmd_windows)

    p = sub.add_parser("extract",
                       help="窗口穷尽抽取（调模型；金标推进，两角色各跑一遍）")
    p.add_argument("--models", default=DEFAULT_MODELS)
    p.add_argument("--roles", default="draft_a,draft_b")
    p.add_argument("--windows", required=True, help="原文窗口目录（experiments/data/drafting/windows）")
    p.add_argument("--chapters", required=True)
    p.add_argument("--out", required=True, help="草稿输出根（experiments/data/drafting/drafts）")
    p.add_argument("--retries", type=int, default=1)
    p.add_argument("--concurrency", type=int, default=5,
                   help="段级有界并发（默认 5，2026-11-21 用户定；断点 "
                        "progress.jsonl 恒开，不受此参数影响；全量值由探针定，"
                        "见 RUNBOOK-Stage1-Run §2）")
    p.set_defaults(fn=cmd_extract)

    p = sub.add_parser("preannotate",
                       help="审计抽样表预裁决（调模型；对已建 KB 抽取结果的直接审计，E2 轨道）")
    p.add_argument("--models", default=DEFAULT_MODELS)
    p.add_argument("--roles", default="draft_a,draft_b")
    p.add_argument("--audit", required=True, help="审计抽样表目录（experiments/data/audit/）")
    p.add_argument("--out", required=True, help="草稿输出根（experiments/data/drafting/drafts）")
    p.add_argument("--retries", type=int, default=1)
    p.add_argument("--concurrency", type=int, default=5,
                   help="行级有界并发（默认 5，2026-11-21 用户定；断点 "
                        "progress.jsonl 恒开，不受此参数影响；全量值由探针定，"
                        "见 RUNBOOK-Stage1-Run §2）")
    p.set_defaults(fn=cmd_preannotate)

    p = sub.add_parser("diff", help="比对两份草稿（离线）")
    p.add_argument("--drafts", required=True, help="草稿根（experiments/data/drafting/drafts）")
    p.add_argument("--roles", default="draft_a,draft_b")
    p.add_argument("--chapters", required=True)
    p.add_argument("--out", required=True, help="比对结果目录（experiments/data/drafting/synth）")
    p.add_argument("--layers-config", default=DEFAULT_LAYERS)
    p.add_argument("--windows", default=None,
                   help="可选原文窗口目录（提供则额外渲染顺读式审定稿 review-windows.md）")
    p.add_argument("--only", choices=("all", "audit", "windows"), default="all",
                   help="all=五层审计+窗口都比（Stage1-Run 全量口径）；windows=只比窗口"
                        "抽取（金标推进先行，审计侧后补后重跑全量）；audit=只比五层")
    p.set_defaults(fn=cmd_diff)

    p = sub.add_parser("derive", help="从单章窗口 statements 派生段级关系视图（离线，损耗检查）")
    p.add_argument("--dir", required=True,
                   help="窗口抽取目录（含 mentions.csv 与 statements.csv）")
    p.add_argument("--out", required=True, help="派生关系 CSV 输出路径")
    p.set_defaults(fn=cmd_derive)

    p = sub.add_parser(
        "build-gold",
        help="构建 Schema v3 四表答案键目录（synth-draft 空跑草稿适配 / adjudicated 审定金标）",
    )
    p.add_argument("--synth", required=True, help="diff 输出根目录（如 experiments/data/drafting/synth）")
    p.add_argument("--chapters", default="7,15", help="章号逗号分隔（默认 7,15）")
    p.add_argument(
        "--mode",
        required=True,
        choices=("synth-draft", "adjudicated"),
        help="synth-draft=仅取双模型一致项生成空跑草稿适配版（禁止写 gold/）；"
             "adjudicated=读取人工审定后的 review-windows-* 与 cluster-draft.csv 生成审定金标",
    )
    p.add_argument("--out", required=True, help="输出目录（如 experiments/data/drafting/adapted-synth-draft）")
    p.add_argument("--clusters", default=None, help="可选：逗号分隔的跨段聚类表路径覆盖")
    p.set_defaults(fn=cmd_build_gold)

    p = sub.add_parser("calibration", help="生成裁判校准题集（离线）")
    p.add_argument("--merged", required=True, help="diff 结果目录（含 merged-*.csv 及可选 windows-ch*）")
    p.add_argument("--qa", required=True, help="qa.jsonl 路径")
    p.add_argument("--out", required=True, help="题集输出路径（calibration-set.jsonl）")
    p.add_argument("--sources", default=None, help="原书解析根目录（默认仓库根，用于填充证据跨度原文）")
    p.add_argument("--answers", default=None, help="可选：真实 QA answers.csv 路径（填充多跳题待评答案）")
    p.set_defaults(fn=cmd_calibration)

    p = sub.add_parser(
        "apply-audit",
        help="将 E2 审计侧 merged-* 一致项与人工填妥的 disputes-* 分歧项合并回审计表目录（离线）",
    )
    p.add_argument("--audit", required=True, help="原审计抽样表目录（如 experiments/data/audit）")
    p.add_argument("--synth", required=True, help="diff 输出目录（含 merged-<layer>.csv 与 disputes-<layer>.csv）")
    p.add_argument("--out", required=True, help="审定后审计表输出目录（如 experiments/data/audit 或独立目录）")
    p.add_argument("--layers-config", default=DEFAULT_LAYERS)
    p.add_argument("--allow-partial", action="store_true", help="允许存在未裁决分歧行（仅预览，正式评分前严禁开启）")
    p.set_defaults(fn=cmd_apply_audit)

    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
