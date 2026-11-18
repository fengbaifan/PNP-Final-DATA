"""合成金标链命令行入口（RUNBOOK-0b 第 2 步逐条可复制执行）：

    # 1) 生成原文窗口（离线，不调模型）
    python -m experiments.expkit.synth.cli_synth windows \
        --tables 04-knowledge/tables --coverage 04-knowledge/tables/s2-coverage.csv \
        --chapters 7,15 --out experiments/gold/windows
    # 2) 双模型独立预标注（调模型；每行/每段一次调用）
    python -m experiments.expkit.synth.cli_synth preannotate \
        --audit experiments/gold/audit --windows experiments/gold/windows \
        --chapters 7,15 --out experiments/gold/drafts
    # 3) 比对两份草稿 → 一致项(merged-*) + 分歧队列(disputes-*)（离线）
    python -m experiments.expkit.synth.cli_synth diff \
        --drafts experiments/gold/drafts --chapters 7,15 --out experiments/gold/synth
    # 4) 生成裁判校准题集 ~50 条（离线）
    python -m experiments.expkit.synth.cli_synth calibration \
        --merged experiments/gold/synth --qa experiments/gold/qa/qa.jsonl \
        --out experiments/gold/synth/calibration-set.jsonl

角色（gold_synth_a/gold_synth_b）读 configs/models.json，为唯一模型切换点。
审计抽样表（--audit 目录）由 expkit.audit.sheets.build_sheets 预先生成
（gold/audit/ 已入库，0b 直接用）。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments.expkit.synth import calibration_set, diff, preannotate, text_windows

DEFAULT_MODELS = "experiments/configs/models.json"
DEFAULT_LAYERS = "experiments/configs/layers.json"
AUDIT_LAYERS = ("G-ENT", "G-STMT", "G-REL", "G-DEC", "G-FLD")


def _chapters(s: str) -> list[str]:
    return [x.strip() for x in s.split(",") if x.strip()]


def cmd_windows(args) -> None:
    out = text_windows.build_text_windows(
        args.tables, args.coverage, _chapters(args.chapters), args.out,
        n_segments=args.n_segments)
    meta = json.loads((Path(out) / "_meta.json").read_text(encoding="utf-8"))
    for ch, m in meta["windows"].items():
        print(f"OK windows-ch{ch}.csv：{m['segments']} 段")
    print(f"自查：cat {out}/_meta.json（texts_sha256 冻结窗口内容）")


def cmd_preannotate(args) -> None:
    from experiments.expkit.runtime.llm import client_for_role, load_models
    models = load_models(args.models)
    for role in [r.strip() for r in args.roles.split(",") if r.strip()]:
        client = client_for_role(models, role)
        role_dir = Path(args.out) / role
        for layer in AUDIT_LAYERS:
            src = Path(args.audit) / f"{layer}.csv"
            preannotate.fill_audit(src, layer, client,
                                   role_dir / f"{layer}.csv", retries=args.retries)
        for ch in _chapters(args.chapters):
            src = Path(args.windows) / f"windows-ch{ch}.csv"
            preannotate.extract_windows(src, client, role_dir / f"windows-ch{ch}",
                                        retries=args.retries)
        print(f"OK {role_dir}/（审计抽样表五层 + 各章穷尽抽取；"
              f"cost.jsonl 在本目录与各章子目录，system=synth）")


def cmd_diff(args) -> None:
    roles = [r.strip() for r in args.roles.split(",") if r.strip()]
    if len(roles) != 2:
        raise SystemExit("--roles 须恰好两个角色（a/b 两侧）")
    layers_cfg = json.loads(Path(args.layers_config).read_text(encoding="utf-8"))["layers"]
    for layer in AUDIT_LAYERS:
        key = layers_cfg[layer]["id"]
        res = diff.diff_audit(Path(args.drafts) / roles[0] / f"{layer}.csv",
                              Path(args.drafts) / roles[1] / f"{layer}.csv",
                              key=key, fields=preannotate.diff_fields(layer),
                              layer=layer, out_dir=args.out)
        print(f"{layer}: agreed={res['agreed']} disputed={res['disputed']} "
              f"rate={res['disagreement_rate']}")
    for ch in _chapters(args.chapters):
        res = diff.diff_windows(Path(args.drafts) / roles[0] / f"windows-ch{ch}",
                                Path(args.drafts) / roles[1] / f"windows-ch{ch}",
                                Path(args.out) / f"windows-ch{ch}")
        for layer, m in res.items():
            print(f"windows-ch{ch}/{layer}: agreed={m['agreed']} "
                  f"only_a={m['only_a']} only_b={m['only_b']}")
    print(f"自查：{args.out}/merged-*.csv（一致项=v0 分母）、"
          f"disputes-*.csv（分歧优先队列，1a 人工先看）")


def cmd_calibration(args) -> None:
    out = calibration_set.build_calibration_set(args.merged, args.qa, args.out)
    meta = json.loads((Path(out).parent / "calibration-meta.json")
                      .read_text(encoding="utf-8"))
    print(f"OK {out}：{meta['actual']}（requested={meta['requested']}）")
    print("自查：逐条填 human_verdict.score（0/1）后喂 "
          "scoring.judge_calibration --set")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(
        prog="python -m experiments.expkit.synth.cli_synth",
        description="合成金标链：windows 原文窗口 → preannotate 双模型预标注 "
                    "→ diff 比对 → calibration 校准题集")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("windows", help="生成各章原文窗口 CSV（离线）")
    p.add_argument("--tables", required=True, help="04-knowledge/tables 目录")
    p.add_argument("--coverage", required=True, help="s2-coverage.csv 路径")
    p.add_argument("--chapters", required=True, help="章号逗号分隔，如 7,15")
    p.add_argument("--out", required=True, help="输出目录（如 experiments/gold/windows）")
    p.add_argument("--n-segments", type=int, default=20, help="每章段数（默认 20）")
    p.set_defaults(fn=cmd_windows)

    p = sub.add_parser("preannotate", help="双模型独立预标注（调模型）")
    p.add_argument("--models", default=DEFAULT_MODELS)
    p.add_argument("--roles", default="gold_synth_a,gold_synth_b")
    p.add_argument("--audit", required=True, help="审计抽样表目录（gold/audit）")
    p.add_argument("--windows", required=True, help="原文窗口目录（gold/windows）")
    p.add_argument("--chapters", required=True)
    p.add_argument("--out", required=True, help="草稿输出根（gold/drafts）")
    p.add_argument("--retries", type=int, default=1)
    p.set_defaults(fn=cmd_preannotate)

    p = sub.add_parser("diff", help="比对两份草稿（离线）")
    p.add_argument("--drafts", required=True, help="草稿根（gold/drafts）")
    p.add_argument("--roles", default="gold_synth_a,gold_synth_b")
    p.add_argument("--chapters", required=True)
    p.add_argument("--out", required=True, help="比对结果目录（gold/synth）")
    p.add_argument("--layers-config", default=DEFAULT_LAYERS)
    p.set_defaults(fn=cmd_diff)

    p = sub.add_parser("calibration", help="生成裁判校准题集（离线）")
    p.add_argument("--merged", required=True, help="diff 结果目录（含 merged-*.csv）")
    p.add_argument("--qa", required=True, help="qa.jsonl 路径")
    p.add_argument("--out", required=True, help="题集输出路径（calibration-set.jsonl）")
    p.set_defaults(fn=cmd_calibration)

    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
