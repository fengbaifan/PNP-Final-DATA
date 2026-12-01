"""Ours-* 运行沙箱组装脚本（声明式配置驱动 + 结构化 Markdown 转换，支持双模型轨目录）。

要点：
1. 消融条件与规则差异都写在 `experiments/configs/ablations.yaml`：停用说明、整文件替换的 Skill 文本、
   阶段行替换、要裁掉的小节与尾部结语锚点。本文件只留对各条件通用的拼装逻辑与沙箱入口模板（`agents_md`）；
2. 裁剪按结构定位，定位不到或对不上就中止，不去搜中文原句、也不猜：
   - 对 `.agents/pipeline.md` 按 Markdown 阶段表的行（`| S3 ...` / `| S6 ...`）替换；
   - 对 `01-domain/taxonomy-registry.md`（受冻结哈希保护，不改原文件）在沙箱副本上按二级标题 `## ...`
     裁掉语境小节，保留九类词表与尾部结语；
   - 对 `.agents/skills/*/SKILL.md` 在 YAML frontmatter 之后紧接注入醒目消融横幅（同时保留文末覆盖节），
     避免 Agent 先读完百行原规则再在文末看到冲突指令；
   - 中途中止时不留半裁剪的沙箱；
3. 支持 `--out-root` / `--track`（如 `--track glm` 或 `--track deepseek`），使双模型轨沙箱与正式 `runs/<track>/` 对齐。
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[3]
CONFIGS_DIR = REPO / "experiments" / "configs"
ABLATIONS_YAML = CONFIGS_DIR / "ablations.yaml"
OURSRUNS = REPO / "experiments" / ".work" / "ours"
BASE = OURSRUNS / "_base"

_RAW_ABL = yaml.safe_load(ABLATIONS_YAML.read_text(encoding="utf-8")) or {}

PIN: str = str(_RAW_ABL["pin_commit"])
WHITELIST: list[str] = list(_RAW_ABL["whitelist"])
SANDBOX_INPUTS: list[str] = list(_RAW_ABL["sandbox_inputs"])

FULL_MANIFEST = CONFIGS_DIR / "inputs-manifest.json"
PROTO_SRC = REPO / "experiments" / "protocols" / "agent-runs.md"

_COND_SPECS: dict[str, dict] = dict(_RAW_ABL.get("conditions") or {})
CONDITIONS: list[str] = list(_COND_SPECS.keys())
STAGE1_CONDITIONS: list[str] = [
    k for k, v in _COND_SPECS.items() if v.get("stage1_included", True)
]
ABLATION_DEF: dict[str, str] = {
    k: str(v["ablation_def"]).strip() for k, v in _COND_SPECS.items()
}
EVIDENCE_CLAUSE: dict[str, str] = {
    k: str(v["evidence_clause"]).strip() for k, v in _COND_SPECS.items()
}


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def override_section(cond: str) -> str:
    return (
        f"\n\n## {cond} 消融覆盖（优先级高于上文）\n\n"
        f"本运行为 agent-runs.md 定义的 {cond} 消融：{ABLATION_DEF[cond]}\n"
        "本节与上文冲突时以本节为准，其余规则照常执行。\n"
    )


def _inject_top_and_bottom_override(text: str, cond: str) -> str:
    """在 YAML frontmatter（或一级标题）后立即插入消融首要警示，并追加末尾覆盖节。"""
    banner = (
        f"\n> **[!IMPORTANT] {cond} 消融覆盖（最高优先级）**："
        f"{ABLATION_DEF[cond]}\n"
    )
    norm = text.replace("\r\n", "\n")
    if norm.startswith("---\n"):
        end_fm = norm.find("\n---\n", 4)
        if end_fm >= 0:
            cut = end_fm + len("\n---\n")
            norm = norm[:cut] + banner + norm[cut:]
        else:
            norm = banner + norm
    else:
        norm = banner + norm
    return norm.rstrip("\n") + override_section(cond)


def _replace_pipeline_stage_row(text: str, stage_code: str, new_row: str) -> str:
    """结构化替换 Markdown 阶段表中的 `| <stage_code> <阶段名> |` 行，不依赖行内散文逐字匹配。

    阶段代号后面必须紧跟空白或单元格边界：pipeline.md 另有一张过程记录表，首列写作 `S3–S6（…）`，
    它不是阶段定义行，不能算作 S3 行的第二个命中。
    """
    lines = text.splitlines()
    pattern = re.compile(rf"^\|\s*{re.escape(stage_code)}(?=\s|\|)")
    hits = [idx for idx, ln in enumerate(lines) if pattern.match(ln)]
    if len(hits) != 1:
        sys.exit(f"[abort] pipeline 阶段表未唯一命中 {stage_code} 行（命中数={len(hits)}）")
    lines[hits[0]] = new_row
    return "\n".join(lines) + ("\n" if text.endswith(("\n", "\r\n")) else "")


def _strip_taxonomy_sections(text: str, drop_keywords: list[str], tail_anchor: str) -> str:
    """按二级标题裁掉语境边界小节，保留九类词表与尾部结语。

    每个关键词须恰好命中一个二级标题。尾部结语（含 `tail_anchor` 的那一段）排在最后一个被裁小节之后、
    没有自己的二级标题，所以靠锚点认出来并保留；裁完后它必须还在，不在就中止——词表文件的结语改了措辞时，
    宁可不出沙箱，也不悄悄把结语一起裁掉。
    """
    lines = text.replace("\r\n", "\n").splitlines()
    for kw in drop_keywords:
        hits = sum(1 for ln in lines if ln.startswith("## ") and kw in ln)
        if hits != 1:
            sys.exit(f"[abort] taxonomy-registry.md 的二级标题里 {kw!r} 须恰好命中一处（命中数={hits}）")
    out: list[str] = []
    skipping = False
    inserted_note = False
    note_lines = [
        "## 语境边界规则（Ours-NoContext 消融：已移除）",
        "",
        "本运行按名称字面分类，不执行“按语境辨认边界”的判断（REV-016/036 原文已删除，完整规则见主仓库钉定快照）。",
        "",
    ]
    for ln in lines:
        if ln.startswith("## "):
            skipping = any(kw in ln for kw in drop_keywords)
            if skipping:
                if not inserted_note:
                    out.extend(note_lines)
                    inserted_note = True
                continue
        elif skipping and not ln.startswith(("-", " ", "\t")) and ln.strip() and tail_anchor in ln:
            skipping = False
        if not skipping:
            out.append(ln)
    if not any(tail_anchor in ln for ln in out):
        sys.exit(
            f"[abort] 裁剪后 taxonomy-registry.md 里找不到尾部结语（锚点“{tail_anchor}”）："
            "词表文件的结语改了措辞，无法确定裁剪边界"
        )
    return "\n".join(out) + "\n"


def apply_trim(cond: str, box: Path) -> list[str]:
    """根据 configs/ablations.yaml 在沙箱快照上执行结构化裁剪，返回裁剪清单。"""
    if cond not in _COND_SPECS:
        raise ValueError(f"未知消融条件：{cond!r}（可选：{CONDITIONS}）")
    trimmed: list[str] = []
    if cond == "Ours-Full":
        return trimmed

    spec = _COND_SPECS[cond]

    disabled_skills = list(spec.get("disable_skills") or ())
    disabled_note = str(spec.get("disabled_skill_note") or "").strip()
    if disabled_skills and not disabled_note:
        sys.exit(f"[abort] ablations.yaml：{cond} 声明了 disable_skills，却没给 disabled_skill_note（停用说明正文）")
    for skill_name in disabled_skills:
        rel = f".agents/skills/{skill_name}/SKILL.md"
        (box / rel).write_text(
            f"---\nname: {skill_name}\nkind: leaf\nphase: current\n"
            f"description: 【{cond} 消融】本阶段不单独执行；八阶段流水线压缩为两阶段。\n---\n\n"
            f"# {skill_name}（{cond} 消融：不单独执行）\n\n{disabled_note}\n",
            encoding="utf-8",
        )
        trimmed.append(f"{rel}（替换为 {cond} 停用说明）")

    for skill_name, text in (spec.get("skill_replacements") or {}).items():
        rel = f".agents/skills/{skill_name}/SKILL.md"
        (box / rel).write_text(text, encoding="utf-8")
        trimmed.append(f"{rel}（整文件替换为消融版）")

    for stage_code, new_row in (spec.get("pipeline_row_overrides") or {}).items():
        pipe = box / ".agents/pipeline.md"
        pipe.write_text(
            _replace_pipeline_stage_row(pipe.read_text(encoding="utf-8"), stage_code, new_row),
            encoding="utf-8",
        )
        trimmed.append(f".agents/pipeline.md（{stage_code} 行结构化替换为 {cond} 消融口径）")

    drop_kw = list(spec.get("drop_taxonomy_headings") or ())
    if drop_kw:
        tail_anchor = str(spec.get("taxonomy_tail_anchor") or "").strip()
        if not tail_anchor:
            sys.exit(
                f"[abort] ablations.yaml：{cond} 声明了 drop_taxonomy_headings，"
                "须同时给出 taxonomy_tail_anchor（尾部结语所在段含的句子）"
            )
        taxo = box / "01-domain/taxonomy-registry.md"
        taxo.write_text(
            _strip_taxonomy_sections(taxo.read_text(encoding="utf-8"), drop_kw, tail_anchor),
            encoding="utf-8",
        )
        trimmed.append("01-domain/taxonomy-registry.md（按二级标题移除语境规则小节，保留九类词表）")

    for rel in spec.get("banner_targets") or ():
        p = box / rel
        p.write_text(_inject_top_and_bottom_override(p.read_text(encoding="utf-8"), cond), encoding="utf-8")
        trimmed.append(f"{rel}（注入 {cond} 顶置与文末双保险消融覆盖节：{ABLATION_DEF[cond]}）")

    return trimmed


def agents_md(cond: str, run_id: str, *, track: str = "") -> str:
    ext_rule = str(_COND_SPECS[cond]["external_rule"]).strip()
    track_note = f"（模型轨：`{track}`）" if track else ""
    return f"""# {cond} 冻结实验运行沙箱（run_id {run_id}）{track_note}

这是 E1 方法对照实验的 Ours-* 运行沙箱，不是主仓库工作区。本文件是本目录内的最高入口规则。

## 边界（硬约束）

1. 本地文件系统只读本目录内的文件，不得访问本目录外任何本地路径（包括主仓库 `04-knowledge/`、`experiments/data/gold/` 与兄弟沙箱）。
2. 原书输入只有：`02-sources/02-Markdown/07_CHP-7.md`、`02-sources/02-Markdown/15_CHP-15.md`
   （冻结哈希见 `manifest.sandbox.json`，组装时已复验），以及 `.agents/`、`01-domain/`
   规则快照（钉定 commit 与裁剪清单见 `PROVENANCE.json`）。全书表、金标、其余章节、原书索引一概不存在；S1 候选完全来自两章阅读本身。
{ext_rule}
4. 双视图分源与可复现快照铁律：
   - 凡两章原文直接提及的实体与原书陈述支持的关系标 `origin=book`，`entity_meta.csv` 与 `relation_meta.csv` 的 `description`（实体描述与关系描述）**严格只写两章书内陈述**（两者都会进入事实保留评分的邻域上下文，防外部文本泄漏）；书内与外部证据同时支持一条关系时记 `origin=book`，外部证据以 `prov_ids` 附在该行；
   - 凡 S5/S6 补充的外部关系与 `candidate-backlog` 新建纯外部端点一律标 `origin=external`，且逐条写入运行目录根 `external_provenance.jsonl`（必填键：`prov_id, target_id, source_name, url_or_id, accessed_date, excerpt_quote, sha256`；`sha256` 按公式 `hashlib.sha256(excerpt_quote.encode('utf-8')).hexdigest()` 计算，主仓库侧门禁会逐行核对），中间抓取缓存放 `work/external_cache/`。
5. 所有产物只写本目录：最终投影文件写运行目录根，中间产物写 `work/`。
6. 执行规程见 `PROTOCOL.md`；消融差异见 `ABLATION.md`。优先级：本文件 > ABLATION.md > PROTOCOL.md 与 skills/规则快照。

## 任务

按 PROTOCOL.md 执行 {cond} 运行（{ABLATION_DEF[cond]}）：

- S0 在整章文件上切分：每一段的 ID 与逐字原文写入 `source_units.jsonl`（每行 `{{"unit_id","text"}}`）；`entity_meta.csv` 的 `source_units`、`relation_meta.csv` 的 `source_units`、`mentions.csv` 的 `segment_id` 只能引用其中的 `unit_id`。段 ID 不必与任何外部段表一致；验收时校验这些引用，评分层的窗口归属不读段 ID、段原文与提及偏移，只看实体名称是否出现在窗口原文里。
- 最终投影（运行目录根）：`entities.csv`（`name` 列统一填英文规范名 `name_en`）、`entity_meta.csv`（含 `origin,prov_ids`）、`mentions.csv`、`relations.csv`（v12 单向规范谓词，区分 `book/external`）、`relation_meta.csv`（`origin=book` 必填原书 `source_units` 段 ID，`origin=external` 必填 `prov_ids`）、`source_units.jsonl`（必供，每段带原文）、`qualifiers.csv`（非空才写）、
  {EVIDENCE_CLAUSE[cond]}、`external_provenance.jsonl`（含 external 项时必供）、`cost.jsonl`、`_meta.json`（含 ablation_delta、direction_decisions、external_sources_summary、会话要点）。
- 流水线中间状态（切分、提及、断言、外部缓存等）与过程记录放 `work/`。
- cost.jsonl 每阶段一行；tokens 按上下文用量如实估算，note 标 `estimated`；`system` 字段 = `{cond}`。
- 完成后停止：主仓库侧执行 `python -m experiments.expkit.gate.runpack <dir> --strict-ours` 校验，不修改本文件与规则快照。
"""


def ablation_md(cond: str) -> str:
    body = (
        "本运行与完整流水线**无差异**：完整执行 S0–S7（限于第 7/15 章）。规则快照未做任何裁剪。"
        if cond == "Ours-Full"
        else f"与完整流水线的差异：{ABLATION_DEF[cond]}\n\n具体裁剪见 `ablation.patch`；"
             "被裁规则的位置以主仓库钉定快照（PROVENANCE.json 的 pin_commit）为准。"
    )
    return f"""# {cond} 消融定义

{body}

本文件对消融范围内的规则有最高解释优先级（仅次于沙箱 AGENTS.md）；与 PROTOCOL.md、
skills 或 pipeline 快照冲突时，按本文件的消融口径执行。
"""


def make_diff(cond: str, box: Path) -> None:
    parts = []
    for rel in WHITELIST:
        a, b = BASE / rel, box / rel
        if not a.exists():
            continue
        r = subprocess.run(
            ["git", "diff", "--no-index", "--", str(a), str(b)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if r.stdout.strip():
            parts.append(r.stdout)
    (box / "ablation.patch").write_text("".join(parts) if parts else "", encoding="utf-8")


def extract_base(from_worktree: bool = False) -> None:
    if BASE.exists():
        shutil.rmtree(BASE)
    if from_worktree:
        BASE.mkdir(parents=True)
        for rel in WHITELIST:
            src = REPO / rel
            dst = BASE / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
        return
    r = subprocess.run(["git", "-C", str(REPO), "archive", PIN, "--", *WHITELIST], capture_output=True)
    if r.returncode != 0:
        sys.exit(f"[abort] git archive 失败：{r.stderr.decode(errors='replace')}")
    BASE.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tf:
        tf.extractall(BASE, filter="data")


def verify_inputs(box: Path, full: dict) -> None:
    problems = []
    for entry in full["files"]:
        if entry["path"] not in SANDBOX_INPUTS:
            continue
        p = box / entry["path"]
        if not p.exists() or sha256_file(p) != entry["sha256"]:
            problems.append(entry["path"])
    if problems:
        sys.exit(f"[abort] 冻结哈希不符：{problems}")


def assemble(cond: str, run_id: str, full: dict, *, track: str = "", out_root: Path | None = None) -> Path:
    root = Path(out_root) if out_root is not None else (OURSRUNS / track if track else OURSRUNS)
    box = root / cond / run_id
    if box.exists():
        sys.exit(f"[abort] 已存在：{box}（重跑用新 run_id）")
    shutil.copytree(BASE, box)
    try:
        verify_inputs(box, full)
        trimmed = apply_trim(cond, box)
        make_diff(cond, box)
    except BaseException:
        # 哈希不符、规则快照的结构对不上裁剪锚点而中止时，把已经拷出来的目录删掉：
        # 留着就是一份半裁剪的沙箱，下一次组装还会报“已存在”，看起来像已经有一轮成品。
        shutil.rmtree(box, ignore_errors=True)
        raise
    (box / "work").mkdir(exist_ok=True)

    (box / "AGENTS.md").write_text(agents_md(cond, run_id, track=track), encoding="utf-8")
    shutil.copy(PROTO_SRC, box / "PROTOCOL.md")
    (box / "ABLATION.md").write_text(ablation_md(cond), encoding="utf-8")
    shutil.copy(FULL_MANIFEST, box / "inputs-manifest.json")
    (box / "manifest.sandbox.json").write_text(
        json.dumps(
            {
                "frozen_at": full["frozen_at"],
                "note": "仅含沙箱内文件的冻结子清单；全量登记见 inputs-manifest.json",
                "files": [e for e in full["files"] if e["path"] in SANDBOX_INPUTS],
            },
            ensure_ascii=False, indent=2,
        ) + "\n",
        encoding="utf-8",
    )

    (box / "PROVENANCE.json").write_text(
        json.dumps(
            {
                "run": {"condition": cond, "run_id": run_id, "track": track},
                "pin_commit": PIN,
                "pin_status": (
                    "provisional——正式钉定以 main 打 exp-v1.0 tag 为准；"
                    "tag 后若白名单路径哈希不同须重建沙箱"
                ),
                "extracted_from": "git archive <pin> -- " + " ".join(WHITELIST),
                "protocol_copy": {
                    "source": "experiments/protocols/agent-runs.md",
                    "sha256": sha256_file(PROTO_SRC),
                },
                "full_manifest_copy": {
                    "source": "experiments/configs/inputs-manifest.json",
                    "sha256": sha256_file(FULL_MANIFEST),
                },
                "sandbox_inputs_verified": SANDBOX_INPUTS,
                "trims": trimmed,
                "prepared_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            },
            ensure_ascii=False, indent=2,
        ) + "\n",
        encoding="utf-8",
    )
    return box


def main(argv: list[str] | None = None) -> None:
    import argparse

    ap = argparse.ArgumentParser(
        description="组装 Ours-* 自包含运行沙箱（配置见 experiments/configs/ablations.yaml）"
    )
    ap.add_argument("condition", nargs="?", choices=CONDITIONS, help="可选：单个条件名（缺省组装全部条件）")
    ap.add_argument("run_id", nargs="?", help="可选：指定 run_id（如 r1-20261201）")
    ap.add_argument("--track", default="glm", choices=("glm", "deepseek"), help="模型轨子目录（默认 glm）")
    ap.add_argument("--out-root", default=None, help="可选：自定义沙箱输出根目录")
    ap.add_argument("--from-worktree", action="store_true", help="从当前工作树而非 git archive 提取规则快照")
    args = ap.parse_args(argv)

    if (args.condition is None) != (args.run_id is None):
        ap.error("指定单个沙箱时须同时提供 <condition> 与 <run_id>")

    full = json.loads(FULL_MANIFEST.read_text(encoding="utf-8"))
    today = datetime.now().strftime("%Y%m%d")
    if args.condition is None:
        plan = [(c, f"r1-{today}") for c in CONDITIONS]
    else:
        plan = [(args.condition, args.run_id)]

    extract_base(from_worktree=args.from_worktree)
    try:
        for cond, run_id in plan:
            box = assemble(
                cond, run_id, full,
                track=args.track,
                out_root=Path(args.out_root) if args.out_root else None,
            )
            n_files = sum(1 for _ in box.rglob("*") if _.is_file())
            rel = box.relative_to(REPO) if box.is_relative_to(REPO) else box
            print(f"ok  {rel}  ({n_files} files)")
    finally:
        shutil.rmtree(BASE, ignore_errors=True)
    print("done")


if __name__ == "__main__":
    main()
