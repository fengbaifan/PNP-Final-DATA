"""抽取金标链命令行入口：候选生成与建库（E1 的抽取金标）、E2 审计草稿链、裁判校准题集。

候选生成（实体先行两阶段；设计说明 docs/superpowers/specs/2026-12-05-gold-candidates-and-passage-adjudication-design.md）：

    # 0) 原文窗口（离线，只读 02-sources/02-Markdown 的整章原文，不碰 04-knowledge）
    python -m experiments.expkit.synth.cli_synth windows \
        --markdown-dir 02-sources/02-Markdown --chapters 7,15 --n-segments 20,all \
        --out experiments/data/windows
    # A) 第 1 步：两个模型各自逐页抽实体提及（调模型；每页每模型每步的原始输出落一个 JSON，可断点续跑）
    python -m experiments.expkit.synth.cli_synth extract-entities \
        --windows experiments/data/windows --chapters 7,15 --out experiments/data/drafting/raw
    # B) 第 3 步：两个模型各自在正文加统一实体清单上抽断言（调模型）
    python -m experiments.expkit.synth.cli_synth extract-statements \
        --windows experiments/data/windows --chapters 7,15 --out experiments/data/drafting/raw
    # C) 第 4 步：只读原始输出，生成候选（每页块一份 JSON、entities.jsonl、可读稿、manifest.json；不调模型）
    python -m experiments.expkit.synth.cli_synth candidates \
        --windows experiments/data/windows --raw experiments/data/drafting/raw \
        --out experiments/data/drafting/candidates --chapters 7,15
    # D) 按需把一个页块的候选导出成 UIMA CAS JSON，供标注工具导入
    python -m experiments.expkit.synth.cli_synth export-cas \
        --candidates experiments/data/drafting/candidates --page c7-10 --out experiments/data/drafting/cas
    # E) 由候选建金标的两张表：空跑草稿（只取两个模型都提出的候选）或审定金标（读审定记录）
    python -m experiments.expkit.synth.cli_synth build-gold \
        --candidates experiments/data/drafting/candidates --mode synth-draft \
        --out experiments/data/drafting/synth-draft
    python -m experiments.expkit.synth.cli_synth build-gold \
        --candidates experiments/data/drafting/candidates --mode adjudicated \
        --records experiments/data/gold --out experiments/data/gold/adjudicated
    # E2) 在 INCEpTION 里审完一页并导出之后，把导出的文件转成审定记录（每页一个文件，重新导出后整页替换）
    python -m experiments.expkit.synth.cli_synth record-from-cas \
        --candidates experiments/data/drafting/candidates --page c7-10 \
        --cas experiments/data/gold/inception/c7-10.cas.json --by <审定人>

E2 审计草稿链（对已建知识表抽取结果的直接审计；审计有哪些层以 configs/layers.json 的层规格为准）：

    # 1) 审计抽样表预裁决（调模型）：两个模型各出一遍裁决草稿
    python -m experiments.expkit.synth.cli_synth preannotate \
        --audit experiments/data/audit --out experiments/data/drafting/drafts
    # 2) 比对两份预裁决草稿（离线）：一致项 merged-<层>.csv + 分歧队列 disputes-<层>.csv
    python -m experiments.expkit.synth.cli_synth diff \
        --drafts experiments/data/drafting/drafts --out experiments/data/drafting/synth
    # 3) 人工裁决分歧后合表（离线）
    python -m experiments.expkit.synth.cli_synth apply-audit \
        --audit experiments/data/audit --synth experiments/data/drafting/synth --out experiments/data/audit
    # 4) 生成裁判校准题集约 50 条（离线；事实保留一档读金标目录，缺省是空跑草稿）
    python -m experiments.expkit.synth.cli_synth calibration \
        --merged experiments/data/drafting/synth --qa experiments/data/drafting/qa/qa.jsonl \
        --out experiments/data/drafting/calibration-set.jsonl
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments.expkit.audit import diff as audit_diff
from experiments.expkit.audit import preannotate as audit_preannotate
from experiments.expkit.gold import DEFAULT_GOLD_BY_VERSION
from experiments.expkit.synth import calibration_set, text_windows
from experiments.expkit.synth import gold_build
from experiments.expkit.synth.candidates import build as candidate_build
from experiments.expkit.synth.candidates import extract as candidate_extract

DEFAULT_MODELS = "experiments/configs/models.json"
DEFAULT_LAYERS = "experiments/configs/layers.json"
#: 预先标注的两个模型角色。
DEFAULT_ANNOTATORS = "annot_a,annot_b"
#: 审定记录所在目录（各页的文件与主记录文件都在这里）；审定金标写在它的 adjudicated/ 下。
DEFAULT_RECORD_DIR = Path("experiments/data/gold")
#: 空跑草稿的落点（它不是金标，所以放在 drafting/ 下）；synth-draft 模式不许写进 gold/ 下的任何目录。
DRY_RUN_GOLD_DIR = Path(DEFAULT_GOLD_BY_VERSION["synth-draft"])


def _chapters(s: str) -> list[str]:
    return [x.strip() for x in s.split(",") if x.strip()]


def _optional_pages(s: str | None) -> list[str] | None:
    return [x.strip() for x in s.split(",") if x.strip()] if s else None


def _load_layer_specs(layers_config: str) -> dict:
    """层规格里的各层，键是层名。审计有哪些层以这份规格为准，不在代码里另列一份。"""
    return json.loads(Path(layers_config).read_text(encoding="utf-8"))["layers"]


def cmd_windows(args) -> None:
    try:
        out = text_windows.build_text_windows(
            sources_dir=args.markdown_dir,
            chapters=_chapters(args.chapters),
            out_dir=args.out,
            n_segments=args.n_segments,
            min_prose_chars=args.min_prose_chars,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    meta = json.loads((Path(out) / "_meta.json").read_text(encoding="utf-8"))
    for ch, m in meta["windows"].items():
        print(
            f"OK windows-ch{ch}.csv：{m['segments']}/{m['total_prose_blocks_in_chapter']} 个连续正文页块 "
            f"({m['source_file']} {m['line_range']})"
        )
    print(f"自查：{out}/_meta.json（texts_sha256={meta['texts_sha256'][:16]}… 零依赖 04-knowledge）")


def cmd_preannotate(args) -> None:
    """审计抽样表预裁决（E2 轨道）：各层逐行调模型填裁决草稿。"""
    from experiments.expkit.runtime.llm import client_for_role, load_models
    if args.concurrency < 1:
        raise SystemExit("--concurrency 须 ≥ 1")
    models = load_models(args.models)
    for role in [r.strip() for r in args.roles.split(",") if r.strip()]:
        client = client_for_role(models, role)
        role_dir = Path(args.out) / role
        for layer in _load_layer_specs(args.layers_config):
            src = Path(args.audit) / f"{layer}.csv"
            audit_preannotate.fill_audit(src, layer, client, role_dir / f"{layer}.csv",
                                   retries=args.retries,
                                   concurrency=args.concurrency)
        print(f"OK {role_dir}/（审计抽样表各层；"
              f"cost.jsonl 在本目录，system=synth）")


def cmd_diff(args) -> None:
    """比对两份审计预裁决草稿（E2 轨道）：逐层写出一致项与分歧队列。"""
    roles = [r.strip() for r in args.roles.split(",") if r.strip()]
    if len(roles) != 2:
        raise SystemExit("--roles 须恰好两个角色（a/b 两侧）")
    layers_cfg = _load_layer_specs(args.layers_config)
    for layer in layers_cfg:
        res = audit_diff.diff_audit(Path(args.drafts) / roles[0] / f"{layer}.csv",
                                  Path(args.drafts) / roles[1] / f"{layer}.csv",
                                  key=layers_cfg[layer]["id"], fields=audit_preannotate.controlled_fields(layer),
                                  layer=layer, out_dir=args.out)
        print(f"{layer}: agreed={res['agreed']} disputed={res['disputed']} "
              f"rate={res['disagreement_rate']}")
    print(f"自查：{args.out}/merged-<层>.csv（一致项）、disputes-<层>.csv（分歧队列，人工先看）")


def cmd_build_gold(args) -> None:
    """由候选目录（加审定记录）建金标的两张表：空跑草稿，或人工审定之后的审定金标。"""
    out = Path(args.out) if args.out else (
        DRY_RUN_GOLD_DIR if args.mode == "synth-draft" else DEFAULT_RECORD_DIR / "adjudicated")
    try:
        summary = gold_build.build_gold(
            args.candidates, out, mode=args.mode,
            windows_dir=Path(args.windows) if args.windows else None,
            record_dir=Path(args.records) if args.records else None,
            roles=tuple(_chapters(args.roles)), pages=_optional_pages(args.pages))
    except (gold_build.GoldBuildError, FileNotFoundError) as exc:
        raise SystemExit(f"建库没有完成。下面是待裁或有问题的内容：\n{exc}") from exc
    counts = summary["statements"]
    print(f"OK build-gold ({args.mode}) -> {out}：{summary['pages']} 页、{summary['entities']} 个实体、"
          f"{sum(counts.values()) - counts['dropped']} 条断言（两个模型都提出 {counts['kept_both']}、"
          f"只有一个模型提出 {counts['kept_single']}、改写 {counts['edited']}、补录 {counts['added']}；"
          f"删掉 {counts['dropped']}；并入实体 {summary['merges']} 次）")


def cmd_calibration(args) -> None:
    from experiments.expkit.analysis import spans
    from experiments.expkit import inputs

    src_root = Path(args.sources) if getattr(args, "sources", None) else inputs.REPO_ROOT
    resolver = spans.make_resolver(src_root)
    qa_ans_map: dict[str, str] = {}
    if getattr(args, "answers", None) and Path(args.answers).is_file():
        for r in inputs.read_csv_rows(Path(args.answers)):
            if r.get("question_id") and r.get("answer"):
                qa_ans_map[r["question_id"]] = r["answer"]
    out = calibration_set.build_calibration_set(
        args.merged, args.qa, args.out, resolver=resolver, qa_answers=qa_ans_map or None, gold_dir=args.gold
    )
    meta = json.loads((Path(out).parent / "calibration-meta.json")
                      .read_text(encoding="utf-8"))
    print(f"OK {out}：{meta['actual']}（requested={meta['requested']}）")
    print("自查：逐条填 human_verdict.score（0/1）后喂 "
          "scoring.judge_calibration --set")


def cmd_apply_audit(args) -> None:
    """将 E2 审计侧 merged-* 一致项与人工填妥的 disputes-* 分歧项合并回审计表目录。"""
    summary = audit_diff.apply_audit_adjudication(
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


def _run_candidate_step(args, step: str, run) -> None:
    """候选生成的调模型步骤：逐角色、逐章调用，每角色每章打印一行汇总。"""
    from experiments.expkit.runtime.llm import client_for_role, load_models
    if args.concurrency < 1:
        raise SystemExit("--concurrency 须 ≥ 1")
    models = load_models(args.models)
    pages = _optional_pages(args.pages)
    chapters = [int(c) for c in _chapters(args.chapters)]
    # --roles 是参与的两个角色（抽断言依据它们的实体清单建清单）；--only 是这次只重跑其中哪几个
    to_run = _chapters(args.only) if args.only else _chapters(args.roles)
    if len(to_run) != len(set(to_run)) or not set(to_run) <= set(_chapters(args.roles)):
        raise SystemExit("--only 里的角色须都在 --roles 里，且不能重复")
    for role in to_run:
        client = client_for_role(models, role)
        for chapter in chapters:
            summary = run(role, client, chapter, pages)
            blocked = (f"；其中 {len(summary['blocked'])} 页第 1 步的实体输出不全或未通过，没有做："
                       f"{'、'.join(summary['blocked'])}") if summary.get("blocked") else ""
            print(f"OK {role}/{step}/ch{chapter}：通过 {summary['done']}、未通过 {summary['failed']}、"
                  f"调用 {summary['calls']} 次、被拒条目 {summary['rejected']} 条{blocked}")


def cmd_extract_entities(args) -> None:
    """候选生成第 1 步：两个模型各自逐页列出实体提及。"""
    windows, out = Path(args.windows), Path(args.out)

    def run(role, client, chapter, pages):
        return candidate_extract.extract_entities(
            windows / f"windows-ch{chapter}.csv", client, out / role / "entities" / f"ch{chapter}",
            role=role, retries=args.retries, concurrency=args.concurrency, pages=pages)

    _run_candidate_step(args, "entities", run)


def cmd_extract_statements(args) -> None:
    """候选生成第 3 步：两个模型各自在正文加统一实体清单上逐页写断言。"""
    windows, out = Path(args.windows), Path(args.out)
    roles = tuple(_chapters(args.roles))

    def run(role, client, chapter, pages):
        return candidate_extract.extract_statements(
            windows / f"windows-ch{chapter}.csv", out, client, out / role / "statements" / f"ch{chapter}",
            role=role, roles=roles, retries=args.retries, concurrency=args.concurrency, pages=pages)

    _run_candidate_step(args, "statements", run)


def cmd_candidates(args) -> None:
    """候选生成第 4 步：只读原始输出，写出每页块一份候选 JSON、entities.jsonl、可读稿与 manifest.json。"""
    try:
        manifest = candidate_build.build_candidates(
            Path(args.windows), Path(args.raw), Path(args.out),
            [int(c) for c in _chapters(args.chapters)],
            roles=tuple(_chapters(args.roles)), pages=_optional_pages(args.pages),
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc      # 产物已经写出，没生成的页块在这里点名
    statements = sum(p["statements"] for p in manifest["pages"])
    print(f"OK candidates -> {args.out}：{len(manifest['pages'])} 页，{statements} 条候选断言")


def cmd_export_cas(args) -> None:
    """把一个页块的候选导出成 UIMA CAS JSON，类型系统 XML 一并写出。"""
    # dkpro-cassis 只有导出才用得到：用到才导入，没装这个可选分组的环境里其余子命令照常可用
    from experiments.expkit.synth.candidates import cas as candidate_cas

    page = args.page.strip()
    chapter, _, index = page[1:].partition("-")
    src = Path(args.candidates) / f"ch{chapter}" / f"{index}.json"
    if not src.is_file():
        raise SystemExit(f"候选文件不存在：{src}")
    out = Path(args.out)
    typesystem = candidate_cas.write_typesystem(out / "candidate-typesystem.xml")
    # 同章的合并建议一并导出（每对只在 first 所在的页块上导一次），审定时逐条回答
    try:
        written = candidate_cas.export_page(src, out / f"{page}.cas.json",
                                            suggestions=candidate_cas.merge_suggestions(args.candidates, page))
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc       # 清单或候选文件被改动过、对不上时在这里点名
    print(f"OK {written}（类型系统 {typesystem}）")


def cmd_record_from_cas(args) -> None:
    """把在 INCEpTION 里审过并导出的一个页块（UIMA CAS JSON）转成审定记录，写该页的记录文件（整页替换）。"""
    from collections import Counter
    from datetime import datetime

    from experiments.expkit.synth import cas_records
    from experiments.expkit.synth.records import write_page_records
    page = args.page.strip()
    chapter, _, index = page[1:].partition("-")
    src = Path(args.candidates) / f"ch{chapter}" / f"{index}.json"
    if not src.is_file():
        raise SystemExit(f"候选文件不存在：{src}")
    try:
        records = cas_records.records_from_cas(
            json.loads(src.read_text(encoding="utf-8")), args.cas, by=args.by,
            at=args.at or datetime.now().isoformat(timespec="seconds"))
    except cas_records.CasRecordError as exc:
        raise SystemExit(str(exc)) from exc
    path = write_page_records(args.out, page, records)
    counts = Counter(record["action"] for record in records)
    print(f"OK record-from-cas {page} -> {path}：{len(records)} 条记录"
          + (f"（{'、'.join(f'{action} {count}' for action, count in sorted(counts.items()))}）" if counts else "")
          + "。没勾 keep 也没改的候选不算定过，建库时会按页块报出来")


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(
        prog="python -m experiments.expkit.synth.cli_synth",
        description="抽取金标链：候选生成（extract-entities → extract-statements → candidates → build-gold）；"
                    "E2 审计草稿链：preannotate 审计表预裁决 → diff 比对 → apply-audit 合表；"
                    "calibration 裁判校准题集")
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name, fn, help_text in (
        ("extract-entities", cmd_extract_entities, "候选生成第 1 步：两个模型各自逐页抽实体提及（调模型）"),
        ("extract-statements", cmd_extract_statements, "候选生成第 3 步：两个模型各自在正文加统一实体清单上抽断言（调模型）"),
    ):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--models", default=DEFAULT_MODELS)
        p.add_argument("--roles", default=DEFAULT_ANNOTATORS)
        p.add_argument("--windows", required=True, help=f"原文窗口目录（{text_windows.DEFAULT_WINDOWS_DIR}）")
        p.add_argument("--chapters", required=True, help="章号逗号分隔，如 7,15")
        p.add_argument("--out", required=True, help="原始输出根（experiments/data/drafting/raw）")
        p.add_argument("--retries", type=int, default=2, help="校验不过时带问题清单让模型重试的次数（默认 2）")
        p.add_argument("--concurrency", type=int, default=5, help="页级有界并发（默认 5）")
        p.add_argument("--pages", default=None, help="可选：只跑这些页块，逗号分隔，如 c7-06,c7-10")
        p.add_argument("--only", default=None,
                       help="可选：这次只重跑 --roles 里的这几个角色（抽断言仍按 --roles 的两个角色建实体清单）")
        p.set_defaults(fn=fn)

    p = sub.add_parser("candidates", help="候选生成第 4 步：只读原始输出生成候选（不调模型）")
    p.add_argument("--windows", required=True, help="原文窗口目录")
    p.add_argument("--raw", required=True, help="两个模型各步的原始输出根（extract-* 的 --out）")
    p.add_argument("--out", required=True, help="候选目录（experiments/data/drafting/candidates）")
    p.add_argument("--chapters", default="7,15", help="章号逗号分隔（默认 7,15）")
    p.add_argument("--roles", default=DEFAULT_ANNOTATORS)
    p.add_argument("--pages", default=None, help="可选：只生成这些页块，逗号分隔")
    p.set_defaults(fn=cmd_candidates)

    p = sub.add_parser("export-cas", help="把一个页块的候选导出成 UIMA CAS JSON（供标注工具导入）")
    p.add_argument("--candidates", required=True, help="候选目录")
    p.add_argument("--page", required=True, help="页块编号，如 c7-10")
    p.add_argument("--out", required=True, help="输出目录（写出 <页块>.cas.json 与 candidate-typesystem.xml）")
    p.set_defaults(fn=cmd_export_cas)

    p = sub.add_parser("record-from-cas", help="把在 INCEpTION 里审过并导出的一个页块（UIMA CAS JSON）转成审定记录")
    p.add_argument("--candidates", required=True, help="候选目录（导出 CAS 时用的那一个）")
    p.add_argument("--page", required=True, help="页块编号，如 c7-10")
    p.add_argument("--cas", required=True, help="标注工具导出的 UIMA CAS JSON 文件")
    p.add_argument("--by", required=True, help="审定人")
    p.add_argument("--at", default=None, help="审定时间（ISO 格式）；缺省取现在")
    p.add_argument("--out", default=str(DEFAULT_RECORD_DIR),
                   help="审定记录目录；写到它的 adjudication-pages/<页块>.jsonl（整页替换）")
    p.set_defaults(fn=cmd_record_from_cas)

    p = sub.add_parser("windows", help="直接从 02-sources/02-Markdown 切出各章连续正文窗口 CSV（离线，零依赖 04-knowledge）")
    p.add_argument("--markdown-dir", "--sources", dest="markdown_dir", default=text_windows.DEFAULT_SOURCES_DIR,
                   help="原书 Markdown 目录（默认 02-sources/02-Markdown）")
    p.add_argument("--chapters", default="7,15", help="章号逗号分隔，如 7,15")
    p.add_argument("--out", required=True, help=f"输出目录（如 {text_windows.DEFAULT_WINDOWS_DIR}）")
    p.add_argument("--n-segments", default="20,all",
                   help="每章连续正文页块数：单值或与 --chapters 等长的逗号列表，支持 'all' 取整章（默认 20,all）")
    p.add_argument("--min-prose-chars", type=int, default=300,
                   help="过滤半标题隔页与短图版插页的最小非空白字符数（默认 300）")
    p.set_defaults(fn=cmd_windows)

    p = sub.add_parser("preannotate",
                       help="审计抽样表预裁决（调模型；对已建 KB 抽取结果的直接审计，E2 轨道）")
    p.add_argument("--models", default=DEFAULT_MODELS)
    p.add_argument("--roles", default="annot_a,annot_b")
    p.add_argument("--audit", required=True, help="审计抽样表目录（experiments/data/audit/）")
    p.add_argument("--out", required=True, help="草稿输出根（experiments/data/drafting/drafts）")
    p.add_argument("--retries", type=int, default=1)
    p.add_argument("--concurrency", type=int, default=5,
                   help="行级有界并发（默认 5，2026-11-21 用户定；断点 "
                        "progress.jsonl 恒开，不受此参数影响；全量值由探针定，"
                        "见 RUNBOOK-Stage1-Run §2）")
    p.add_argument("--layers-config", default=DEFAULT_LAYERS,
                   help="层规格（审计有哪些层以它为准）")
    p.set_defaults(fn=cmd_preannotate)

    p = sub.add_parser("diff", help="比对两份审计预裁决草稿（离线；E2 轨道）")
    p.add_argument("--drafts", required=True, help="草稿根（experiments/data/drafting/drafts）")
    p.add_argument("--roles", default="annot_a,annot_b")
    p.add_argument("--out", required=True, help="比对结果目录（experiments/data/drafting/synth）")
    p.add_argument("--layers-config", default=DEFAULT_LAYERS)
    p.set_defaults(fn=cmd_diff)

    p = sub.add_parser(
        "build-gold",
        help="由候选目录（加审定记录）建金标的两张表：synth-draft 空跑草稿 / adjudicated 审定金标",
    )
    p.add_argument("--candidates", required=True, help="候选目录（candidates 子命令的 --out）")
    p.add_argument("--windows", default=text_windows.DEFAULT_WINDOWS_DIR,
                   help="原文窗口目录，用来核对候选是否覆盖了窗口表里的全部页块")
    p.add_argument(
        "--mode",
        required=True,
        choices=gold_build.MODES,
        help="synth-draft=只取两个模型都提出的候选，空跑评测装置用，不能写进 gold/；"
             "adjudicated=读审定记录，每一条候选都要有人定过",
    )
    p.add_argument("--out", default=None,
                   help="输出目录（缺省：synth-draft 写 experiments/data/drafting/synth-draft，"
                        "adjudicated 写 experiments/data/gold/adjudicated）")
    p.add_argument("--records", default=str(DEFAULT_RECORD_DIR),
                   help="审定记录目录：各页的文件在 adjudication-pages/，主记录文件是 adjudication-record.jsonl")
    p.add_argument("--roles", default=DEFAULT_ANNOTATORS, help="两个模型的角色，逗号分隔")
    p.add_argument("--pages", default=None, help="可选：只建这几页，逗号分隔，如 c7-06,c7-10")
    p.set_defaults(fn=cmd_build_gold)

    p = sub.add_parser("calibration", help="生成裁判校准题集（离线）")
    p.add_argument("--merged", required=True,
                   help="E2 审计两份预裁决表比对后的目录（含 merged-relations.csv、merged-statements.csv）")
    p.add_argument("--qa", required=True, help="qa.jsonl 路径")
    p.add_argument("--gold", default=DEFAULT_GOLD_BY_VERSION["synth-draft"],
                   help="事实保留一档取题的金标目录（缺省：空跑草稿 experiments/data/drafting/synth-draft）")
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
