"""Ours-* 运行沙箱组装脚本（E1 消融，agent-runs.md「沙箱执行环境」节的实现）。

用法（仓库根）：
    python -m experiments.runners.prepare_ours                       # 组装全部四条件 r1-<今日>
    python -m experiments.runners.prepare_ours Ours-NoAlign r2-20261201  # 组装单个运行

沙箱布局（自包含，代理会话 cwd = 运行目录，权限只开放本目录）：
    experiments/.work/ours/<条件名>/<run_id>/
      AGENTS.md            沙箱专用入口（最高优先级）
      PROTOCOL.md          agent-runs.md 冻结副本（逐字复制）
      ABLATION.md          本条件消融定义与优先级声明
      ablation.patch       相对钉定快照的规则裁剪 diff（Ours-Full 为空文件）
      PROVENANCE.json      取材 commit、冻结哈希、裁剪清单、状态
      manifest.sandbox.json  仅含沙箱内文件的冻结子清单（已复验）
      inputs-manifest.json   全量冻结登记副本（仅参考）
      .agents/ 01-domain/    钉定 commit 快照 + 按条件裁剪
      02-sources/02-Markdown/07_CHP-7.md、15_CHP-15.md（冻结原文，路径保持原样）
      work/                代理中间产物（不拷回正式 data/runs/）
    运行目录根 = 代理写最终投影产物处（entities.csv 等，布局同正式
    experiments/data/runs/<条件名>/<run_id>/）。
"""
from __future__ import annotations

import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OURSRUNS = REPO / "experiments" / ".work" / "ours"
BASE = OURSRUNS / "_base"  # 钉定快照的原始抽取（生成 diff 的基准）

# 钉定 commit：main HEAD（与 experiments 分支在白名单路径上完全一致）。
# 状态：provisional——正式钉定以 main 打 exp-v1.0 tag 为准；tag 后若哈希不同须重建沙箱。
PIN = "0908338be8fa8364767387896bc167e5c5ba6b66"

WHITELIST = [".agents", "01-domain",
             "02-sources/02-Markdown/07_CHP-7.md",
             "02-sources/02-Markdown/15_CHP-15.md"]
SANDBOX_INPUTS = ["01-domain/taxonomy-registry.md",
                  "01-domain/relation-domain-range.yml",
                  "02-sources/02-Markdown/07_CHP-7.md",
                  "02-sources/02-Markdown/15_CHP-15.md"]

FULL_MANIFEST = REPO / "experiments" / "configs" / "inputs-manifest.json"
PROTO_SRC = REPO / "experiments" / "protocols" / "agent-runs.md"

CONDITIONS = ["Ours-Full", "Ours-2Stage", "Ours-NoAlign", "Ours-NoEvidence", "Ours-NoContext"]
STAGE1_CONDITIONS = ["Ours-Full", "Ours-NoAlign", "Ours-NoEvidence", "Ours-NoContext"]

ABLATION_DEF = {
    "Ours-Full": "无差异：完整执行 S0–S7（限于第 7/15 章）。",
    "Ours-2Stage": ("同代理交互形态与同输出契约的两阶段粒度消融（6.D1）：不走 S0–S7 细粒度八阶段交接与外部对齐/补足，"
                    "压缩为两步——第 1 步在原书分段上直接产出九类语境边界实体（含段落锚点与书内描述），"
                    "第 2 步在已建实体上直接裁决并绑定行级证据产出 v12 规范 formal 关系（纯书内 origin=book，无 S3/S5）。"),
    "Ours-NoAlign": "跳过 S3 身份对齐；实体只按名称精确匹配（casefold 后去重），其余照常。",
    "Ours-NoEvidence": ("免掉行级证据：不要求 formal 关系绑定 evidence.csv 的行号证据、不要求断言带证据跨度；"
                        "段落锚点照常保留——每条书内实体与关系仍须注明出自哪一段（source_units.jsonl 以及 "
                        "entity_meta.csv、relation_meta.csv 的 source_units 照常必供），其余照常。"),
    "Ours-NoContext": "保留九类词表，但去掉“按语境辨认边界”的规则，按名称字面分类。",
}

EVIDENCE_CLAUSE = {
    "Ours-Full": "evidence.csv（仅收 origin=book 正式关系的原书行号 source_file/source_span）",
    "Ours-2Stage": "evidence.csv（仅收 origin=book 正式关系的原书行号 source_file/source_span）",
    "Ours-NoAlign": "evidence.csv（仅收 origin=book 正式关系的原书行号 source_file/source_span）",
    "Ours-NoEvidence": "evidence.csv 不产出（本消融免掉行级证据；段落锚点照常，source_units.jsonl、entity_meta.csv 与 relation_meta.csv 的 source_units 仍必供）",
    "Ours-NoContext": "evidence.csv（仅收 origin=book 正式关系的原书行号 source_file/source_span）",
}


def sha256_file(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def replace_once(text: str, old: str, new: str, where: str) -> str:
    """单点替换；兼容 CRLF。找不到即中止（防钉定快照漂移后静默漏裁）。"""
    for old_v, new_v in ((old, new), (old.replace("\n", "\r\n"), new.replace("\n", "\r\n"))):
        if text.count(old_v) == 1:
            return text.replace(old_v, new_v)
    sys.exit(f"[abort] 裁剪锚点未唯一命中：{where}")


# ---------------- 裁剪实现（Ours-Full 不裁） ----------------

VERIFY_ABLATED = """---
name: verify
kind: leaf
phase: current
triggers:
  - verify
  - 知识元对齐
  - 验证知识元
  - 冲突裁决
description: 【Ours-NoAlign 消融】不执行 S3 身份对齐；实体仅按名称 casefold 精确匹配去重，仍产出 alignment.csv。
---

# verify（Ours-NoAlign 消融版）

本运行跳过 S3 身份对齐（agent-runs.md 消融定义）。规则：

1. 不做任何身份语义比较：不比较别名、身份、年代、作品或外部记录；“同名不等于同一对象”的判断、跨名称消歧一律不执行。
2. 同一性唯一判据：名称精确匹配——casefold 后字符串一致即 same，否则 new。
3. 仍产出 `alignment.csv`，decision 只取 same/new：same 仅当 casefold 名称一致；其余一律 new。不使用 external_source/external_id，不做任何外部核对。
4. 遇明显同指（同一人物的不同译名、别名等）也不合并——这正是被消融的能力；保持 new 并照常进入 S4。
5. 冲突处理最小化：仅记录字面异常，不触发身份复核回环。
"""

PIPELINE_S3_OLD = ("| S3 身份对齐 | `alignment.csv` | 全局按类型对齐；**只做身份**，不注入内容事实 | "
                   "每候选有 same/new/conflict/excluded/undecided 决定及证据；new 可待 S4 登记，"
                   "same 指向已有 KU，外部标识按对象实际适用性填写 |")
PIPELINE_S3_NEW = ("| S3 身份对齐（Ours-NoAlign 消融） | `alignment.csv` | 不做身份对齐；仅按名称 casefold 精确匹配去重 | "
                   "每候选有 same/new 决定；same 仅当 casefold 名称一致；不做外部核对 |")

PIPELINE_S6_OLD = "主客体类型过域值域矩阵；每条`formal`至少1条证据"
PIPELINE_S6_NEW = "主客体类型过域值域矩阵（Ours-NoEvidence 消融：formal 不要求绑定行级证据；段落锚点照常保留）"

INGEST_TYPE_OLD = ("类型边界以 `01-domain/taxonomy-registry.md` 为准，按原文指称的对象判断，"
                   "不能按名字或文件后缀机械归类。")
INGEST_TYPE_NEW = ("本运行为 Ours-NoContext 消融：类型按名称字面归类（九类词表见 "
                   "`01-domain/taxonomy-registry.md`），不做语境边界判断；语境规则已从词表移除。")

TAXO_CTX_START = "## 按语境辨认边界（REV-016）"
TAXO_TAIL = "类型数量不是提取配额"
TAXO_NOTE = ("## 语境边界规则（Ours-NoContext 消融：已移除）\n\n"
             "本运行按名称字面分类，不执行“按语境辨认边界”的判断（REV-016/036 原文已删除，"
             "完整规则见主仓库钉定快照）。\n\n")


def override_section(cond: str) -> str:
    return (f"\n\n## {cond} 消融覆盖（优先级高于上文）\n\n"
            f"本运行为 agent-runs.md 定义的 {cond} 消融：{ABLATION_DEF[cond]}\n"
            "本节与上文冲突时以本节为准，其余规则照常执行。\n")


def apply_trim(cond: str, box: Path) -> list[str]:
    """在沙箱快照上执行裁剪，返回裁剪清单（供 PROVENANCE）。"""
    trimmed: list[str] = []
    if cond == "Ours-Full":
        return trimmed

    if cond == "Ours-2Stage":
        disabled_note = (
            "---\nname: {name}\nkind: leaf\nphase: current\n"
            "description: 【Ours-2Stage 消融】本阶段不单独执行；八阶段流水线压缩为两阶段。\n---\n\n"
            "# {name}（Ours-2Stage 消融：不单独执行）\n\n"
            "本运行为 6.D1 定义的同契约两阶段粒度消融（`Ours-2Stage`）：不独立执行 S3 外部身份对齐与 S5 外部补足，"
            "全部运行压缩为两阶段——（1）原书分段与九类实体直接建卡（含段落锚点与书内描述）；"
            "（2）在已建实体上直接抽取并绑定行级证据产出 v12 规范 `formal` 关系（纯书内 `origin=book`）。\n"
        )
        for skill_name in ("verify", "enrich"):
            rel = f".agents/skills/{skill_name}/SKILL.md"
            (box / rel).write_text(disabled_note.format(name=skill_name), encoding="utf-8")
            trimmed.append(f"{rel}（替换为 Ours-2Stage 停用说明）")
        for rel in (".agents/pipeline.md", ".agents/skills/ingest/SKILL.md", ".agents/skills/relate/SKILL.md"):
            p = box / rel
            p.write_text(p.read_text(encoding="utf-8").rstrip("\n") + override_section(cond),
                         encoding="utf-8")
            trimmed.append(f"{rel}（追加 Ours-2Stage 两阶段压缩覆盖节）")

    elif cond == "Ours-NoAlign":
        (box / ".agents/skills/verify/SKILL.md").write_text(VERIFY_ABLATED, encoding="utf-8")
        trimmed.append(".agents/skills/verify/SKILL.md（整文件替换为消融版）")
        pipe = box / ".agents/pipeline.md"
        pipe.write_text(replace_once(pipe.read_text(encoding="utf-8"),
                                     PIPELINE_S3_OLD, PIPELINE_S3_NEW, "pipeline S3 行"),
                        encoding="utf-8")
        trimmed.append(".agents/pipeline.md（S3 行改消融口径）")

    elif cond == "Ours-NoEvidence":
        for rel in (".agents/skills/ingest/SKILL.md", ".agents/skills/relate/SKILL.md"):
            p = box / rel
            p.write_text(p.read_text(encoding="utf-8").rstrip("\n") + override_section(cond),
                         encoding="utf-8")
            trimmed.append(f"{rel}（追加消融覆盖节：免掉行级证据跨度，段落锚点照常保留）")
        pipe = box / ".agents/pipeline.md"
        pipe.write_text(replace_once(pipe.read_text(encoding="utf-8"),
                                     PIPELINE_S6_OLD, PIPELINE_S6_NEW, "pipeline S6 行"),
                        encoding="utf-8")
        trimmed.append(".agents/pipeline.md（S6 放行条件改消融口径）")

    elif cond == "Ours-NoContext":
        taxo = box / "01-domain/taxonomy-registry.md"
        text = taxo.read_text(encoding="utf-8")
        i1, i2 = text.find(TAXO_CTX_START), text.find(TAXO_TAIL)
        if i1 < 0 or i2 < 0 or i1 >= i2:
            sys.exit("[abort] taxonomy 语境规则节定位失败")
        taxo.write_text(text[:i1] + TAXO_NOTE + text[i2:], encoding="utf-8")
        trimmed.append("01-domain/taxonomy-registry.md（删除 REV-016/036 语境规则两节，留词表）")
        ing = box / ".agents/skills/ingest/SKILL.md"
        ing.write_text(replace_once(ing.read_text(encoding="utf-8"),
                                     INGEST_TYPE_OLD, INGEST_TYPE_NEW, "ingest 类型边界句"),
                       encoding="utf-8")
        trimmed.append(".agents/skills/ingest/SKILL.md（类型判断句改字面归类）")
    return trimmed


# ---------------- 文档 ----------------

def agents_md(cond: str, run_id: str) -> str:
    if cond == "Ours-2Stage":
        ext_rule = (
            "3. 本条件（Ours-2Stage，6.D1 流程粒度消融）不执行独立 S3 外部身份核对与 S5 外部补足，"
            "全程仅基于两章原书输入分两步（第 1 步分段+实体建表，第 2 步关系裁决+行级证据绑定）产出纯书内 `origin=book` 产物。"
        )
    elif cond == "Ours-NoAlign":
        ext_rule = (
            "3. 本条件（Ours-NoAlign）依消融定义跳过 S3 跨名语义消歧与外部身份核对；S5 若采用外部权威源补足，"
            "须遵守第 4 条双源隔离与快照归档。"
        )
    else:
        ext_rule = (
            "3. 外部检索受控边界（路线 2）：S3 外部身份对齐与 S5 缺口补足允许访问公开权威外部库"
            "（Wikidata/Wikipedia/Getty/VIAF/DBI/馆藏目录等），但严禁搜索本项目仓库，严禁拿转引/复述"
            " Haskell 本书的二手网页充当书内依据或倒填原书 S2 未抽出的断言。"
        )
    return f"""# {cond} 冻结实验运行沙箱（run_id {run_id}）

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

- S0 在整章文件上切分：每一段的 ID 与逐字原文写入 `source_units.jsonl`（每行 `{{"unit_id","text"}}`）；`entity_meta.csv` 的 `source_units`、`relation_meta.csv` 的 `source_units`、`mentions.csv` 的 `segment_id` 只能引用其中的 `unit_id`。段 ID 不必与任何外部段表一致——评分层按段原文是否落在评测窗口里判定归属，不按段 ID 或提及偏移对齐。
- 最终投影（运行目录根）：`entities.csv`（`name` 列统一填英文规范名 `name_en`）、`entity_meta.csv`（含 `origin,prov_ids`）、`mentions.csv`、`relations.csv`（v12 单向规范谓词，区分 `book/external`）、`relation_meta.csv`（`origin=book` 必填原书 `source_units` 段 ID，`origin=external` 必填 `prov_ids`）、`source_units.jsonl`（必供，每段带原文）、`qualifiers.csv`（非空才写）、
  {EVIDENCE_CLAUSE[cond]}、`external_provenance.jsonl`（含 external 项时必供）、`cost.jsonl`、`_meta.json`（含 ablation_delta、direction_decisions、external_sources_summary、会话要点）。
- 流水线中间状态（切分、提及、断言、外部缓存等）与过程记录放 `work/`。
- cost.jsonl 每阶段一行；tokens 按上下文用量如实估算，note 标 `estimated`；`system` 字段 = `{cond}`。
- 完成后停止：主仓库侧执行 `python -m experiments.expkit.gate.runpack <dir> --strict-ours` 校验，不修改本文件与规则快照。
"""


def ablation_md(cond: str) -> str:
    body = (f"本运行与完整流水线**无差异**：完整执行 S0–S7（限于第 7/15 章）。规则快照未做任何裁剪。"
            if cond == "Ours-Full" else
            f"与完整流水线的差异：{ABLATION_DEF[cond]}\n\n具体裁剪见 `ablation.patch`；"
            f"被裁规则的位置以主仓库钉定快照（PROVENANCE.json 的 pin_commit）为准。")
    return f"""# {cond} 消融定义

{body}

本文件对消融范围内的规则有最高解释优先级（仅次于沙箱 AGENTS.md）；与 PROTOCOL.md、
skills 或 pipeline 快照冲突时，按本文件的消融口径执行。
"""


def make_diff(cond: str, box: Path) -> None:
    """对白名单路径生成 base→sandbox 的裁剪 diff，拼接为 ablation.patch。"""
    parts = []
    for rel in WHITELIST:
        a, b = BASE / rel, box / rel
        if not a.exists():
            continue
        r = subprocess.run(["git", "diff", "--no-index", "--", str(a), str(b)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.stdout.strip():
            parts.append(r.stdout)
    (box / "ablation.patch").write_text("".join(parts) if parts else "", encoding="utf-8")


# ---------------- 组装 ----------------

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
    r = subprocess.run(["git", "-C", str(REPO), "archive", PIN, "--", *WHITELIST],
                       capture_output=True)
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


def assemble(cond: str, run_id: str, full: dict) -> Path:
    box = OURSRUNS / cond / run_id
    if box.exists():
        sys.exit(f"[abort] 已存在：{box}（重跑用新 run_id）")
    shutil.copytree(BASE, box)
    verify_inputs(box, full)  # 复验必须在裁剪前（Ours-NoContext 会改 taxonomy，属预期内差异）

    trimmed = apply_trim(cond, box)
    make_diff(cond, box)
    (box / "work").mkdir(exist_ok=True)

    (box / "AGENTS.md").write_text(agents_md(cond, run_id), encoding="utf-8")
    shutil.copy(PROTO_SRC, box / "PROTOCOL.md")
    (box / "ABLATION.md").write_text(ablation_md(cond), encoding="utf-8")
    shutil.copy(FULL_MANIFEST, box / "inputs-manifest.json")
    (box / "manifest.sandbox.json").write_text(
        json.dumps({"frozen_at": full["frozen_at"],
                    "note": "仅含沙箱内文件的冻结子清单；全量登记见 inputs-manifest.json",
                    "files": [e for e in full["files"] if e["path"] in SANDBOX_INPUTS]},
                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    (box / "PROVENANCE.json").write_text(
        json.dumps({
            "run": {"condition": cond, "run_id": run_id},
            "pin_commit": PIN,
            "pin_status": ("provisional——正式钉定以 main 打 exp-v1.0 tag 为准；"
                           "tag 后若白名单路径哈希不同须重建沙箱"),
            "extracted_from": "git archive <pin> -- " + " ".join(WHITELIST),
            "protocol_copy": {"source": "experiments/protocols/agent-runs.md",
                              "sha256": sha256_file(PROTO_SRC)},
            "full_manifest_copy": {"source": "experiments/configs/inputs-manifest.json",
                                   "sha256": sha256_file(FULL_MANIFEST)},
            "sandbox_inputs_verified": SANDBOX_INPUTS,
            "trims": trimmed,
            "prepared_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return box


def main(argv: list[str] | None = None) -> None:
    raw_args = list(sys.argv[1:] if argv is None else argv)
    from_worktree = False
    if "--from-worktree" in raw_args:
        from_worktree = True
        raw_args.remove("--from-worktree")
    full = json.loads(FULL_MANIFEST.read_text(encoding="utf-8"))
    today = datetime.now().strftime("%Y%m%d")
    if not raw_args:
        plan = [(c, f"r1-{today}") for c in CONDITIONS]
    elif len(raw_args) == 2 and raw_args[0] in CONDITIONS:
        plan = [(raw_args[0], raw_args[1])]
    else:
        sys.exit(__doc__)
    extract_base(from_worktree=from_worktree)
    for cond, run_id in plan:
        box = assemble(cond, run_id, full)
        n_files = sum(1 for _ in box.rglob("*") if _.is_file())
        print(f"ok  {box.relative_to(REPO)}  ({n_files} files)")
    shutil.rmtree(BASE)
    print("done")


if __name__ == "__main__":
    main()
