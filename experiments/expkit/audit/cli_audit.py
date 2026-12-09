"""E2 建成知识库五层抽样审计命令行入口：sheets → preannotate → diff → apply-audit。

快捷调用：`python -m experiments.expkit.audit <子命令>`
（等价于 `python -m experiments.expkit.audit.cli_audit <子命令>`）。

    # 0) 从 04-knowledge/tables 按 configs/layers.json 分层抽样生成 5 张审计表与 _meta.json
    python -m experiments.expkit.audit sheets \
        --tables 04-knowledge/tables --out experiments/data/audit
    # 1) 双模型各自逐行预裁决（调模型，断点续跑恒开）
    python -m experiments.expkit.audit preannotate \
        --audit experiments/data/audit --out experiments/data/drafting/drafts --concurrency 8
    # 2) 离线比对两份预裁决草稿：输出一致项 merged-<层>.csv 与分歧表 disputes-<层>.csv
    python -m experiments.expkit.audit diff \
        --drafts experiments/data/drafting/drafts --out experiments/data/drafting/audit-diff
    # 3) 人工补填 disputes-<层>.csv 的空白 human_<字段> 列后合表回写
    python -m experiments.expkit.audit apply-audit \
        --audit experiments/data/audit --diff experiments/data/drafting/audit-diff --out experiments/data/audit
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments.expkit.audit import diff as audit_diff
from experiments.expkit.audit import preannotate as audit_preannotate
from experiments.expkit.audit import sheets as audit_sheets

DEFAULT_MODELS = "experiments/configs/models.json"
DEFAULT_LAYERS = "experiments/configs/layers.json"
DEFAULT_TABLES = "04-knowledge/tables"
DEFAULT_AUDIT_DIR = "experiments/data/audit"
DEFAULT_DRAFTS_DIR = "experiments/data/drafting/drafts"
DEFAULT_DIFF_DIR = "experiments/data/drafting/audit-diff"


def _load_layers_config(layers_config: str) -> dict:
    return json.loads(Path(layers_config).read_text(encoding="utf-8"))


def cmd_sheets(args) -> None:
    """从建成知识表按 configs/layers.json 分层抽样生成五层审计表与 _meta.json。"""
    cfg = _load_layers_config(args.layers_config)
    seed = cfg.get("seed", 42) if args.seed is None else args.seed
    out = audit_sheets.build_sheets(Path(args.tables), cfg["layers"], seed, Path(args.out))
    meta = json.loads((Path(out) / "_meta.json").read_text(encoding="utf-8"))
    summary = "、".join(f"{name}={info['sampled']}/{info['population']}" for name, info in meta["layers"].items())
    print(f"OK sheets (seed={meta['seed']}) -> {out}：{summary}")


def cmd_preannotate(args) -> None:
    """审计抽样表预裁决（E2 轨道）：各层逐行调模型填裁决草稿。"""
    from experiments.expkit.runtime.llm import client_for_role, load_models
    if args.concurrency < 1:
        raise SystemExit("--concurrency 须 ≥ 1")
    models = load_models(args.models)
    layers_cfg = _load_layers_config(args.layers_config)["layers"]
    for role in [r.strip() for r in args.roles.split(",") if r.strip()]:
        client = client_for_role(models, role)
        role_dir = Path(args.out) / role
        for layer in layers_cfg:
            src = Path(args.audit) / f"{layer}.csv"
            audit_preannotate.fill_audit(
                src, layer, client, role_dir / f"{layer}.csv",
                retries=args.retries,
                concurrency=args.concurrency,
            )
        print(f"OK {role_dir}/（审计抽样表各层；cost.jsonl 在本目录）")


def cmd_diff(args) -> None:
    """比对两份审计预裁决草稿（E2 轨道）：逐层写出一致项与分歧队列。"""
    roles = [r.strip() for r in args.roles.split(",") if r.strip()]
    if len(roles) != 2:
        raise SystemExit("--roles 须恰好两个角色（a/b 两侧）")
    layers_cfg = _load_layers_config(args.layers_config)["layers"]
    for layer in layers_cfg:
        res = audit_diff.diff_audit(
            Path(args.drafts) / roles[0] / f"{layer}.csv",
            Path(args.drafts) / roles[1] / f"{layer}.csv",
            key=layers_cfg[layer]["id"],
            fields=audit_preannotate.controlled_fields(layer),
            layer=layer,
            out_dir=args.out,
        )
        print(f"{layer}: agreed={res['agreed']} disputed={res['disputed']} rate={res['disagreement_rate']}")
    print(f"自查：{args.out}/merged-<层>.csv（一致项）、disputes-<层>.csv（分歧队列，人工先看）")


def cmd_apply_audit(args) -> None:
    """将 E2 审计侧 merged-* 一致项与人工填妥的 disputes-* 分歧项合并回审计表目录。"""
    summary = audit_diff.apply_audit_adjudication(
        args.audit,
        args.diff_dir,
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


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(
        prog="python -m experiments.expkit.audit",
        description="E2 建成知识库五层抽样审计：sheets 抽样表 → preannotate 预裁决 → diff 比对 → apply-audit 合表",
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("sheets", help="从 04-knowledge/tables 按 configs/layers.json 生成五层审计抽样表与 _meta.json")
    p.add_argument("--tables", default=DEFAULT_TABLES, help=f"建成知识表目录（默认 {DEFAULT_TABLES}）")
    p.add_argument("--layers-config", default=DEFAULT_LAYERS, help="层规格配置文件")
    p.add_argument("--seed", type=int, default=None, help="抽样随机种子（缺省取 layers.json 中的 seed）")
    p.add_argument("--out", default=DEFAULT_AUDIT_DIR, help=f"审计抽样表输出目录（默认 {DEFAULT_AUDIT_DIR}）")
    p.set_defaults(fn=cmd_sheets)

    p = sub.add_parser("preannotate", help="审计抽样表预裁决（调模型；E2 轨道）")
    p.add_argument("--models", default=DEFAULT_MODELS)
    p.add_argument("--roles", default="annot_a,annot_b")
    p.add_argument("--audit", required=True, help=f"审计抽样表目录（如 {DEFAULT_AUDIT_DIR}）")
    p.add_argument("--out", required=True, help=f"草稿输出根（如 {DEFAULT_DRAFTS_DIR}）")
    p.add_argument("--retries", type=int, default=1)
    p.add_argument("--concurrency", type=int, default=5,
                   help="行级有界并发（默认 5；断点 progress.jsonl 恒开，全量值由探针定，见 RUNBOOK-Stage1-Run §2）")
    p.add_argument("--layers-config", default=DEFAULT_LAYERS, help="层规格（审计有哪些层以它为准）")
    p.set_defaults(fn=cmd_preannotate)

    p = sub.add_parser("diff", help="比对两份审计预裁决草稿（离线；E2 轨道）")
    p.add_argument("--drafts", required=True, help=f"草稿根（如 {DEFAULT_DRAFTS_DIR}）")
    p.add_argument("--roles", default="annot_a,annot_b")
    p.add_argument("--out", required=True, help=f"比对结果目录（如 {DEFAULT_DIFF_DIR}）")
    p.add_argument("--layers-config", default=DEFAULT_LAYERS)
    p.set_defaults(fn=cmd_diff)

    p = sub.add_parser("apply-audit", help="将 E2 审计侧 merged-* 一致项与人工填妥的 disputes-* 分歧项合并回审计表目录（离线）")
    p.add_argument("--audit", required=True, help=f"原审计抽样表目录（如 {DEFAULT_AUDIT_DIR}）")
    p.add_argument("--diff", dest="diff_dir", required=True,
                   help=f"diff 输出目录（含 merged-<layer>.csv 与 disputes-<layer>.csv，如 {DEFAULT_DIFF_DIR}）")
    p.add_argument("--out", required=True, help="审定后审计表输出目录（如 experiments/data/audit 或独立目录）")
    p.add_argument("--layers-config", default=DEFAULT_LAYERS)
    p.add_argument("--allow-partial", action="store_true", help="允许存在未裁决分歧行（仅预览，正式评分前严禁开启）")
    p.set_defaults(fn=cmd_apply_audit)

    args = ap.parse_args(argv)
    args.fn(args)


if __name__ == "__main__":
    main()
