# 实验装置基础（Phase 0a 第一批）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 搭建 `experiments/` 基础装置：冻结输入管理、分层抽样与裁决包生成、规则层评分核心（实体/关系/证据指标）、统计工具、成本核算与报告生成——全部离线可测，不调用外部 API。

**Architecture:** 纯 Python 共享库 `experiments/expkit/`（遵循仓库 `from scripts import x` 的包导入模式，数据目录与代码分离）+ `experiments/scoring/` 评分入口。所有指标为纯函数、以注入的数据结构运算；`runs/` 布局约定在此定义，计划 2–4 的运行器按此产出。规格依据：`docs/superpowers/specs/2026-10-30-kb-evaluation-design.md`（§4 金标层、§5.4 指标、§10 统计、§11.2 目录）。

**Tech Stack:** Python 3.10+（本机 3.13），pytest（已有 dev extra），标准库 only（csv/json/hashlib/math/statistics）；不新增第三方依赖。

**约定（全计划通用）：**
- 读表一律 `encoding="utf-8-sig"`（仓库表文件带 BOM）。
- 所有抽样/随机过程必须显式 `seed`，可复现。
- 被评测系统的输出目录布局（计划 2–4 的运行器必须遵守）：
  ```
  runs/<system>/<run_id>/
    entities.csv      # entity_id,name,type
    relations.csv     # relation_id,subject_id,object_id,predicate,direction,origin
    qualifiers.csv    # relation_id,qual_key,qual_value   (time/role/scope/negation/attributed…)
    evidence.csv      # item_id,source_file,source_span
    cost.jsonl        # {"system","run_id","stage","tokens_in","tokens_out","calls","usd","seconds"}
  ```
- 金标目录布局：
  ```
  gold/<version>/            # v0-synthetic / v1.0-final
    G-ENT.csv G-STMT.csv G-REL.csv G-DEC.csv G-FLD.csv
    entity_matches.csv       # gold_id,sys_id,match_type(exact/partial),confirmed(bool)  ← 匹配协议产物
  ```
- 分支：`experiments`（已存在）。每个任务一个 commit，信息用中文、动词开头。

---

### Task 1: 脚手架与目录结构

**Files:**
- Create: `experiments/__init__.py`（空）
- Create: `experiments/expkit/__init__.py`（空）
- Create: `experiments/scoring/__init__.py`（空）
- Create: `experiments/ANALYSIS-PLAN.md`
- Create: `experiments/README.md`
- Modify: `.gitignore`
- Test: 无（结构任务，Task 2 起才有代码）

- [ ] **Step 1: 创建目录与空包文件**

```bash
cd D:/my_project/PNP-Final-DATA
mkdir -p experiments/expkit experiments/scoring experiments/configs experiments/gold experiments/runs experiments/scores experiments/reports
touch experiments/__init__.py experiments/expkit/__init__.py experiments/scoring/__init__.py
```

- [ ] **Step 2: 写 ANALYSIS-PLAN.md 骨架**

`experiments/ANALYSIS-PLAN.md` 内容：

```markdown
# 实验分析计划（真实运行前冻结）

状态：DRAFT——按 spec §2 红线 5，本文件须在 Phase 0 全矩阵运行前冻结为 FROZEN。

## 指标族与主检验
（待填：E1 六系统主指标、E3 六条件主指标、消融效应量、Holm 校正范围）

## 分母口径
（待填：每指标的分母定义与排除项）

## 冻结记录
- 输入 manifest：configs/inputs-manifest.json（Task 3 生成）
- SUT 配置快照：（计划 2 填）
```

- [ ] **Step 3: 写 README.md**

`experiments/README.md` 内容：

```markdown
# 实验装置（experiments 分支）

依据 spec：`docs/superpowers/specs/2026-10-30-kb-evaluation-design.md`。
本目录为论文实验工件：`expkit/` 共享库，`scoring/` 评分入口，`configs/` 冻结配置，
`gold/<version>/` 金标，`runs/` 系统输出（冻结一次），`scores/<version>/` 评分输出，
`reports/` 论文表图。规则层测试：`pytest tests/test_exp_*.py`。
```

- [ ] **Step 4: .gitignore 追加生成数据目录（保留 configs 与 .gitkeep）**

在 `.gitignore` 末尾追加：

```
# experiments 生成数据（可由脚本重建；金标与 runs 冻结时按 spec §11.2 显式提交）
experiments/gold/packets/
experiments/scores/
experiments/reports/generated/
__pycache__/
```

注意：`gold/<version>/`（审定产物）与 `runs/`（冻结运行）**不**忽略——spec 要求存档。执行偏差记录（f7f007b1）：`scores/.gitkeep` 不创建——该目录整目录被忽略，keep 文件无法入库也无必要（评分 CLI 会自建目录）。

```bash
touch experiments/gold/.gitkeep experiments/runs/.gitkeep experiments/scores/.gitkeep experiments/reports/.gitkeep
```

- [ ] **Step 5: Commit**

```bash
git add experiments/ .gitignore
git commit -m "新增实验装置脚手架与分析计划骨架"
```

---

### Task 2: inputs.py——冻结输入加载与哈希校验

**Files:**
- Create: `experiments/expkit/inputs.py`
- Test: `tests/test_exp_inputs.py`

- [ ] **Step 1: 写失败测试**

`tests/test_exp_inputs.py`：

```python
import json

from experiments.expkit import inputs


def test_read_csv_strips_bom(tmp_path):
    f = tmp_path / "t.csv"
    f.write_bytes("﻿id,name\n1,a\n".encode("utf-8"))
    rows = inputs.read_csv_rows(f)
    assert rows == [{"id": "1", "name": "a"}]


def test_read_jsonl_skips_blank_lines(tmp_path):
    f = tmp_path / "t.jsonl"
    f.write_text('{"a": 1}\n\n{"a": 2}\n', encoding="utf-8")
    assert [r["a"] for r in inputs.read_jsonl(f)] == [1, 2]


def test_sha256_file_stable(tmp_path):
    f = tmp_path / "t.txt"
    f.write_text("hello", encoding="utf-8")
    h1 = inputs.sha256_file(f)
    assert h1 == inputs.sha256_file(f)
    assert len(h1) == 64


def test_chapter_markdown_exact_file(tmp_path, monkeypatch):
    md = tmp_path / "md"; md.mkdir()
    for name in ("07_CHP-7.md", "07_CHP-7_intro.md", "07_CHP-7_sec_i.md",
                 "15_CHP-15.md"):
        (md / name).write_text("x", encoding="utf-8")
    monkeypatch.setattr(inputs, "MARKDOWN_DIR", md)
    assert inputs.chapter_markdown(7) == md / "07_CHP-7.md"
    assert inputs.chapter_markdown(15) == md / "15_CHP-15.md"
    try:
        inputs.chapter_markdown(3)
        raised = False
    except FileNotFoundError:
        raised = True
    assert raised


def test_build_and_verify_manifest_roundtrip(tmp_path):
    src = tmp_path / "src.csv"
    src.write_text("id\n1\n", encoding="utf-8")
    manifest = inputs.build_manifest([src], frozen_at="2026-10-30T00:00:00")
    assert manifest["files"][0]["path"].endswith("src.csv")
    assert manifest["files"][0]["sha256"] == inputs.sha256_file(src)
    assert inputs.verify_manifest(manifest, base=tmp_path) == []
    src.write_text("id\n2\n", encoding="utf-8")  # 内容变化
    diffs = inputs.verify_manifest(manifest, base=tmp_path)
    assert len(diffs) == 1 and "sha256" in diffs[0]
```

- [ ] **Step 2: 运行确认失败**

```bash
python -m pytest tests/test_exp_inputs.py -v
```
预期：`ModuleNotFoundError: No module named 'experiments'` 或 ImportError。

- [ ] **Step 3: 实现 inputs.py**

```python
"""冻结输入的读取、哈希与 manifest 校验（spec §3、§11.2）。"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
TABLES_DIR = REPO_ROOT / "04-knowledge" / "tables"
MARKDOWN_DIR = REPO_ROOT / "02-sources" / "02-Markdown"


def read_csv_rows(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def read_jsonl(path: Path) -> list[dict]:
    out = []
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def chapter_markdown(chapter: int) -> Path:
    """整章主文件（如 07_CHP-7.md）；_intro/_sec_* 分节文件不属于整章输入。"""
    exact = MARKDOWN_DIR / f"{chapter:02d}_CHP-{chapter}.md"
    if not exact.exists():
        siblings = sorted(p.name for p in MARKDOWN_DIR.glob(f"*CHP-{chapter}*.md"))
        raise FileNotFoundError(f"缺整章文件 {exact}；目录内有：{siblings}")
    return exact


def build_manifest(paths: list[Path], frozen_at: str) -> dict:
    return {
        "frozen_at": frozen_at,
        "files": [
            {
                "path": str(p.relative_to(REPO_ROOT)) if p.is_relative_to(REPO_ROOT) else str(p),
                "bytes": p.stat().st_size,
                "sha256": sha256_file(p),
            }
            for p in paths
        ],
    }


def verify_manifest(manifest: dict, base: Path = REPO_ROOT) -> list[str]:
    problems = []
    for entry in manifest["files"]:
        p = base / entry["path"]
        if not p.exists():
            problems.append(f"{entry['path']}: missing")
            continue
        if sha256_file(p) != entry["sha256"]:
            problems.append(f"{entry['path']}: sha256 mismatch")
    return problems
```

注：`Path.is_relative_to` 需 Python 3.9+，仓库要求 3.10+，可用。

- [ ] **Step 4: 运行确认通过**

```bash
python -m pytest tests/test_exp_inputs.py -v
```
预期：5 passed。

- [ ] **Step 5: Commit**

```bash
git add experiments/expkit/inputs.py tests/test_exp_inputs.py
git commit -m "新增冻结输入读取与manifest校验"
```

---

### Task 3: 输入冻结 CLI——生成 configs/inputs-manifest.json

**Files:**
- Create: `experiments/expkit/cli_freeze.py`
- Create: `experiments/configs/inputs-manifest.json`（生成后提交）

- [ ] **Step 1: 实现 cli_freeze.py**

```python
"""冻结实验输入清单：表 + 第7/15章原书 + 分类/关系契约（spec §3）。"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

from experiments.expkit import inputs

FROZEN_TABLES = [
    "relations.csv", "alignment.csv", "mentions.csv", "book-statements.jsonl",
    "entity-candidates.csv", "ku-manifest.csv", "enrichment.jsonl",
    "s2-coverage.csv", "sources.csv", "candidate-backlog.csv", "id-redirects.csv",
]
FROZEN_CONTRACTS = [
    "01-domain/taxonomy-registry.md",
    "01-domain/relation-domain-range.yml",
]
CHAPTERS = [7, 15]


def collect_paths() -> list[Path]:
    paths = [inputs.TABLES_DIR / n for n in FROZEN_TABLES]
    paths += [inputs.REPO_ROOT / n for n in FROZEN_CONTRACTS]
    paths += [inputs.chapter_markdown(c) for c in CHAPTERS]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        raise SystemExit(f"缺失输入文件：{missing}")
    return paths


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frozen-at", default=None, help="ISO 时间；缺省取当前 UTC")
    ap.add_argument("--out", default="experiments/configs/inputs-manifest.json")
    args = ap.parse_args()
    frozen_at = args.frozen_at or dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    manifest = inputs.build_manifest(collect_paths(), frozen_at=frozen_at)
    out = inputs.REPO_ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    problems = inputs.verify_manifest(manifest)
    print(f"frozen {len(manifest['files'])} files -> {out}; verify={problems or 'OK'}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: 运行（在仓库根）**

```bash
python -m experiments.expkit.cli_freeze --frozen-at 2026-10-30T00:00:00+00:00
```
预期输出：`frozen 15 files -> ...; verify=OK`（表 11 + 契约 2 + 章 2）。若文件名有出入（如 relation-domain-range.yml 路径不同），按报错修正列表后重跑。

- [ ] **Step 3: 验证 manifest 可复验**

```bash
python -c "from experiments.expkit import inputs; import json; m=json.load(open('experiments/configs/inputs-manifest.json',encoding='utf-8')); print(inputs.verify_manifest(m))"
```
预期：`[]`。

- [ ] **Step 4: Commit（manifest 属于冻结配置，须入库）**

```bash
git add experiments/expkit/cli_freeze.py experiments/configs/inputs-manifest.json
git commit -m "冻结实验输入manifest（表+契约+第7/15章）"
```

---

### Task 4: panels.py——gold panels 连续段位选择

**Files:**
- Create: `experiments/expkit/panels.py`
- Test: `tests/test_exp_panels.py`

- [ ] **Step 1: 确认 s2-coverage.csv 实际列名**

```bash
head -2 04-knowledge/tables/s2-coverage.csv
```
已核实的列语义：语义处置轴是 **`disposition`**（取值 `reviewed`/`excluded`，678/154），`migration_status` 恒为 `complete`、只是迁移标志，**不是** panels 资格轴。**真实数据事实（计划 4 依赖）：第 7 章有 47/55 个 reviewed 段，第 15 章仅 17/20 个 reviewed（3 段 excluded）**——`select_panel(n_segments=20, chapter="15")` 在真实表上会 raise；计划 4 生成 panels 时第 15 章按 17 段落地（spec §3"约 20 个连续段位"的合法落点），并记入 ANALYSIS-PLAN.md。本计划测试只用夹具，不受影响。以下代码按 `segment_id,disposition` 编写；若头部与该口径不符再据实替换 `PANEL_*` 常量。

- [ ] **Step 2: 写失败测试**

`tests/test_exp_panels.py`：

```python
from experiments.expkit import panels


def test_select_panel_prefers_contiguous_reviewed(tmp_path):
    import csv
    f = tmp_path / "cov.csv"
    rows = [{"segment_id": f"chp-7:s{i}", "disposition": "reviewed" if i != 3 else "excluded"}
            for i in range(10)]
    rows += [{"segment_id": f"chp-15:s{i}", "disposition": "reviewed"} for i in range(10)]
    with open(f, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["segment_id", "disposition"])
        w.writeheader(); w.writerows(rows)
    picked = panels.select_panel(f, n_segments=4)
    ids = [p["segment_id"] for p in picked]
    assert len(ids) == 4
    assert "chp-7:s3" not in ids       # 排除 excluded
    assert ids == sorted(ids)          # 保序（连续优先）
    ch = panels.select_panel(f, n_segments=3, chapter="15")
    assert all(p["segment_id"].startswith("chp-15:") for p in ch)
    assert panels.panel_is_contiguous([0, 1, 2, 4]) is False
    assert panels.panel_is_contiguous([5, 6, 7, 8]) is True
```

- [ ] **Step 3: 运行确认失败**

```bash
python -m pytest tests/test_exp_panels.py -v
```
预期：ModuleNotFoundError。

- [ ] **Step 4: 实现 panels.py**

```python
"""gold panels：每章取 n 个连续 reviewed 段（spec §3 gold panels）。"""
from __future__ import annotations

import csv
from pathlib import Path

COL_SEG = "segment_id"
COL_STATUS = "disposition"
STATUS_OK = "reviewed"


def load_coverage(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def select_panel(coverage_csv: Path, n_segments: int = 20,
                 chapter: str | None = None) -> list[dict]:
    """取（可限章）出现顺序最早、长度为 n 的连续 reviewed 段窗口。"""
    rows = [r for r in load_coverage(coverage_csv) if r[COL_STATUS] == STATUS_OK]
    if chapter is not None:
        prefix = f"chp-{chapter}:"
        rows = [r for r in rows if r[COL_SEG].startswith(prefix)]
    window: list[dict] = []
    for r in rows:
        window.append(r)
        if len(window) == n_segments:
            return window
    raise ValueError(
        f"reviewed 段不足 {n_segments} 个（可用 {len(rows)}；chapter={chapter}）")



def panel_is_contiguous(indices: list[int]) -> bool:
    return all(b - a == 1 for a, b in zip(indices, indices[1:]))
```

- [ ] **Step 5: 运行确认通过并 Commit**

```bash
python -m pytest tests/test_exp_panels.py -v
git add experiments/expkit/panels.py tests/test_exp_panels.py
git commit -m "新增gold panels连续段选择"
```

---

### Task 5: sampling.py——确定性分层抽样引擎

**Files:**
- Create: `experiments/expkit/sampling.py`
- Test: `tests/test_exp_sampling.py`

- [ ] **Step 1: 写失败测试**

```python
from experiments.expkit import sampling


ROWS = ([{"id": f"r{i}", "chapter": "7", "kind": "a"} for i in range(30)]
        + [{"id": f"r{i}", "chapter": "15", "kind": "b"} for i in range(30, 50)])


def test_stratified_deterministic_and_proportional():
    ids1 = sampling.stratified_sample(ROWS, strata=["chapter"], total=20, seed=42)
    ids2 = sampling.stratified_sample(ROWS, strata=["chapter"], total=20, seed=42)
    assert ids1 == ids2                       # 确定性
    assert len(ids1) == 20
    assert len(set(ids1)) == 20               # 无重复
    by = {}
    for r in ROWS:
        if r["id"] in ids1:
            by[r["chapter"]] = by.get(r["chapter"], 0) + 1
    assert by == {"7": 12, "15": 8}           # 30:20 比例配额（最大余数法）


def test_fixed_quotas_pin_tiny_stratum():
    rows = ([{"id": f"a{i}", "k": "same"} for i in range(50)]
            + [{"id": f"b{i}", "k": "new"} for i in range(50)]
            + [{"id": f"c{i}", "k": "conflict"} for i in range(8)])
    ids = sampling.stratified_sample(rows, strata=["k"], total=20, seed=3,
                                     fixed_quotas={"conflict": 8, "same": 6})
    by = {}
    for r in rows:
        if r["id"] in ids:
            by[r["k"]] = by.get(r["k"], 0) + 1
    assert by == {"same": 6, "new": 6, "conflict": 8}  # 固定层钉住，余额按比例


def test_fixed_quota_insufficient_raises():
    rows = [{"id": f"c{i}", "k": "conflict"} for i in range(3)]
    try:
        sampling.stratified_sample(rows, strata=["k"], total=3, seed=1,
                                   fixed_quotas={"conflict": 5})
        raised = False
    except ValueError:
        raised = True
    assert raised


def test_small_stratum_takes_all_and_raises_on_impossible():
    rows = [{"id": "a", "k": "x"}] + [{"id": f"b{i}", "k": "y"} for i in range(9)]
    ids = sampling.stratified_sample(rows, strata=["k"], total=10, seed=1)
    assert set(ids) == {r["id"] for r in rows}  # 小层全取
    try:
        sampling.stratified_sample(rows[:1], strata=["k"], total=5, seed=1)
        raised = False
    except ValueError:
        raised = True
    assert raised
```

- [ ] **Step 2: 运行确认失败**：`python -m pytest tests/test_exp_sampling.py -v`

- [ ] **Step 3: 实现 sampling.py**

```python
"""确定性分层抽样：固定配额优先，其余按比例配额（最大余数法），
层内按 id 排序后 seeded 抽取（spec §4.1/§6.1）。固定配额不足时显式报错，
不静默缩样。"""
from __future__ import annotations

import random
from collections import defaultdict


def stratified_sample(rows: list[dict], strata: list[str], total: int, seed: int,
                      id_key: str = "id",
                      fixed_quotas: dict[str, int] | None = None) -> list[str]:
    if total <= 0 or not rows:
        raise ValueError("total 与 rows 必须为正")
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in rows:
        groups[tuple(str(r.get(c, "?")) for c in strata)].append(r)
    fixed: dict[tuple, int] = {}
    remaining = total
    for key_str, quota in (fixed_quotas or {}).items():
        key = tuple(key_str.split("|"))
        have = len(groups.get(key, []))
        if have < quota:
            raise ValueError(f"层 {key_str} 只有 {have} 行，不足固定配额 {quota}")
        fixed[key] = quota
        remaining -= quota
    rest = [k for k in groups if k not in fixed]
    rest_rows = sum(len(groups[k]) for k in rest)
    quotas = dict(fixed)
    for key in rest:  # 比例配额（最大余数法），小层不足则全取
        quotas[key] = min(len(groups[key]),
                          round(remaining * len(groups[key]) / rest_rows)) if rest_rows else 0
    left = total - sum(quotas.values())
    for key in sorted(rest, key=lambda k: -len(groups[k])):  # 余额让给大层
        while left > 0 and quotas[key] < len(groups[key]):
            quotas[key] += 1
            left -= 1
    if left > 0:
        raise ValueError(f"样本总量 {total} 超过可用行数 {len(rows)}")
    rng = random.Random(seed)
    picked: list[str] = []
    for key, grp in sorted(groups.items()):
        ordered = sorted(grp, key=lambda r: str(r.get(id_key)))
        picked += [r[id_key] for r in rng.sample(ordered, quotas[key])]
    return picked
```

- [ ] **Step 4: 运行确认通过**：`python -m pytest tests/test_exp_sampling.py -v` → 4 passed

- [ ] **Step 5: Commit**

```bash
git add experiments/expkit/sampling.py tests/test_exp_sampling.py
git commit -m "新增确定性分层抽样引擎"
```

---

### Task 6: packets.py——金标层定义与裁决包生成

**Files:**
- Create: `experiments/expkit/packets.py`
- Create: `experiments/configs/layers.json`
- Test: `tests/test_exp_packets.py`

**盲裁边界（写入代码注释与 layers.json）**：本任务只生成**抽样审计层**（G-REL/G-DEC/G-FLD/G-STMT 抽样、G-ENT 抽样）的裁决包——审计对象本身就是 KB 事实，包含系统输出列是任务本身；panels（G-ENT/G-STMT/G-REL 穷尽层）在计划 4 生成，其裁决包只含原文与指南、不含任何系统输出。

- [ ] **Step 1: 复核三张表的关键列名（已预核，实施时快速确认即可）**

```bash
head -1 04-knowledge/tables/entity-candidates.csv
python -c "from experiments.expkit import inputs; print(list(inputs.read_jsonl(inputs.TABLES_DIR/'book-statements.jsonl')[0].keys())); print(list(inputs.read_jsonl(inputs.TABLES_DIR/'enrichment.jsonl')[0].keys()))"
```
已核实的列口径：entity-candidates 的类型列是 **`suggested_type`**（无 `type` 列）；book-statements.jsonl 的键为 `statement_id, segment_id, source_file, origin, predicate, qualifiers, original_quote, subject_candidate_id, object_candidate_id`——**没有 chapter 字段**，chapter 由 `segment_id` 前缀 `chp-<n>` 派生（`derive_chapter_from`）；enrichment.jsonl 有 `occurrence_id, origin, evidence_status`（origin 含空值 2,027 行，须 filter 排除）；relations.csv / alignment.csv 列与下文一致。

- [ ] **Step 2: 写失败测试**

`tests/test_exp_packets.py`：

```python
import csv
import json

from experiments.expkit import packets


def test_build_packets_writes_one_csv_per_layer(tmp_path):
    tables = tmp_path / "tables"; tables.mkdir()
    (tables / "relations.csv").write_text(
        "relation_id,predicate,origin,status,source_file,source_span\n"
        "rel-1,created_by,book,formal,f.md,L1-2\n"
        "rel-2,cites,external,formal,f.md,L3\n", encoding="utf-8-sig")
    (tables / "alignment.csv").write_text(
        "alignment_id,decision,candidate_id,ku_id\n"
        "aln-1,same,c1,u1\naln-2,new,c2,u2\n", encoding="utf-8-sig")
    (tables / "enrichment.jsonl").write_text("\n".join(json.dumps({
        "occurrence_id": f"e{i}", "origin": o,
        "evidence_status": "verified" if i % 2 else "unverified"})
        for i, o in enumerate(["book"] * 6 + ["external"] * 4)) + "\n",
        encoding="utf-8")
    (tables / "book-statements.jsonl").write_text("\n".join(json.dumps(
        {"statement_id": f"st-{i}", "segment_id": f"chp-{7 if i < 4 else 15}:s{i}"})
        for i in range(6)) + "\n", encoding="utf-8")
    layers = {
        "G-REL": {"file": "relations.csv", "id": "relation_id", "format": "csv",
                  "filter": {"status": ["formal"]},
                  "strata": ["predicate", "origin"], "n": 2,
                  "adjudication_fields": ["endpoints_ok", "predicate_ok", "direction_ok",
                                           "qualifiers_ok", "evidence_ok", "verdict", "audit_note"]},
        "G-DEC": {"file": "alignment.csv", "id": "alignment_id", "format": "csv",
                  "filter": {}, "strata": ["decision"], "n": 2,
                  "adjudication_fields": ["identity_ok", "verdict", "audit_note"]},
        "G-FLD": {"file": "enrichment.jsonl", "id": "occurrence_id", "format": "jsonl",
                  "filter": {"origin": ["book", "external"]}, "strata": ["origin"], "n": 5,
                  "fixed_quotas": {"book": 3, "external": 2},
                  "report_columns": ["evidence_status"],
                  "adjudication_fields": ["value_supported", "origin_correct", "audit_note"]},
        "G-STMT": {"file": "book-statements.jsonl", "id": "statement_id", "format": "jsonl",
                   "filter": {}, "strata": ["chapter"], "derive_chapter_from": "segment_id",
                   "n": 4, "adjudication_fields": ["claim_faithful", "qualifiers_ok",
                                                    "span_ok", "audit_note"]},
    }
    out = packets.build_packets(tables, layers, seed=7, out_dir=tmp_path / "packets")
    assert all((out / f"{n}.csv").exists()
               for n in ("G-REL", "G-DEC", "G-FLD", "G-STMT"))
    rel = list(csv.DictReader(open(out / "G-REL.csv", encoding="utf-8-sig")))
    assert len(rel) == 2
    assert rel[0]["predicate_ok"] == ""            # 裁决列留空
    fld = list(csv.DictReader(open(out / "G-FLD.csv", encoding="utf-8-sig")))
    assert len(fld) == 5
    assert [r["origin"] for r in fld].count("book") == 3   # 固定配额生效
    stmt = list(csv.DictReader(open(out / "G-STMT.csv", encoding="utf-8-sig")))
    assert len(stmt) == 4
    assert {r["chapter"] for r in stmt} == {"7", "15"}     # 派生列生效
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert meta["seed"] == 7
    assert meta["layers"]["G-FLD"]["strata_sampled"] == {"book": 3, "external": 2}
    assert "evidence_status" in meta["layers"]["G-FLD"]["report"]
```

- [ ] **Step 3: 运行确认失败**：`python -m pytest tests/test_exp_packets.py -v`

- [ ] **Step 4: 实现 packets.py + 写 configs/layers.json**

```python
"""抽样审计层的裁决包生成：分层抽样→原行+空白裁决列→gold/packets/（spec §4.1、§6.1）。

盲裁边界：本模块产出的审计层裁决对象即 KB 事实本身（含系统输出列是审计任务）；
panels 穷尽层由计划 4 另行生成，仅含原文与标注指南。
"""
from __future__ import annotations

import csv
import json
import re
from collections import Counter
from pathlib import Path

from experiments.expkit import inputs
from experiments.expkit.sampling import stratified_sample


def _load(spec: dict, tables_dir: Path) -> list[dict]:
    p = tables_dir / spec["file"]
    rows = (inputs.read_jsonl(p) if spec.get("format") == "jsonl"
            else inputs.read_csv_rows(p))
    if spec.get("derive_chapter_from"):
        col = spec["derive_chapter_from"]
        for r in rows:
            m = re.match(r"^chp-(\d+)", str(r.get(col, "")))
            r["chapter"] = str(int(m.group(1))) if m else "?"
    return rows


def build_packets(tables_dir: Path, layers: dict, seed: int, out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    meta = {"seed": seed, "layers": {}}
    for name, spec in layers.items():
        rows = _load(spec, tables_dir)
        for col, allowed in (spec.get("filter") or {}).items():
            rows = [r for r in rows if str(r.get(col)) in allowed]
        picked = stratified_sample(rows, strata=spec["strata"], total=spec["n"],
                                   seed=seed, id_key=spec["id"],
                                   fixed_quotas=spec.get("fixed_quotas"))
        by_id = {r[spec["id"]]: r for r in rows}
        fields = list(by_id[picked[0]].keys()) + spec["adjudication_fields"]
        out_file = out_dir / f"{name}.csv"
        with open(out_file, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            w.writeheader()
            for i in picked:
                row = dict(by_id[i])
                row.update({c: "" for c in spec["adjudication_fields"]})
                w.writerow(row)
        strata_sampled: dict[str, int] = {}
        for i in picked:
            key = "|".join(str(by_id[i].get(c, "?")) for c in spec["strata"])
            strata_sampled[key] = strata_sampled.get(key, 0) + 1
        report = {c: dict(Counter(str(by_id[i].get(c, "")) for i in picked))
                  for c in spec.get("report_columns", [])}
        meta["layers"][name] = {"requested": spec["n"], "sampled": len(picked),
                                "population": len(rows),
                                "strata_sampled": strata_sampled, "report": report}
    (out_dir / "_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_dir
```

`experiments/configs/layers.json`（列名与配额按已核实的真实表口径）：

```json
{
  "seed": 20261030,
  "layers": {
    "G-ENT": {"file": "entity-candidates.csv", "id": "candidate_id", "format": "csv",
               "filter": {}, "strata": ["suggested_type"], "n": 200,
               "adjudication_fields": ["gold_entity", "type_ok", "boundary_verdict", "audit_note"]},
    "G-STMT": {"file": "book-statements.jsonl", "id": "statement_id", "format": "jsonl",
               "filter": {}, "strata": ["chapter"], "derive_chapter_from": "segment_id",
               "n": 300,
               "adjudication_fields": ["claim_faithful", "qualifiers_ok", "span_ok", "audit_note"]},
    "G-REL": {"file": "relations.csv", "id": "relation_id", "format": "csv",
               "filter": {"status": ["formal"]},
               "strata": ["predicate", "origin"], "n": 300,
               "adjudication_fields": ["endpoints_ok", "predicate_ok", "direction_ok",
                                        "qualifiers_ok", "evidence_ok", "verdict", "audit_note"]},
    "G-DEC": {"file": "alignment.csv", "id": "alignment_id", "format": "csv",
               "filter": {"decision": ["same", "new", "conflict"]},
               "strata": ["decision"], "n": 200,
               "fixed_quotas": {"same": 96, "new": 96, "conflict": 8},
               "adjudication_fields": ["identity_ok", "verdict", "audit_note"]},
    "G-FLD": {"file": "enrichment.jsonl", "id": "occurrence_id", "format": "jsonl",
               "filter": {"origin": ["book", "external"]}, "strata": ["origin"], "n": 250,
               "fixed_quotas": {"book": 150, "external": 100},
               "report_columns": ["evidence_status"],
               "adjudication_fields": ["value_supported", "origin_correct", "audit_note"]}
  }
}
```

配额说明（对 spec 的落地口径）：G-DEC 的 conflict 全层仅 8 条，固定配额 96/96/8 全取 conflict，避免比例配额把它抽成 0；G-FLD 按 spec §6.1 主口径固定书内 150/外部 100（origin 空值 2,027 行被 filter 排除），`evidence_status` 以 report_columns 呈现分布而非配额维度——该口径写入 ANALYSIS-PLAN.md 分母说明。

执行偏差记录（Task 6 质量审查发现）：本计划原文的 adjudication_fields 用 `note`，与 relations.csv 源列 `note` 同名，会产生重复表头并静默清空源数据——全部裁决字段统一更名为 `audit_note`，并在 packets.py 加同源列冲突守卫；`_meta.json` 增补 `strata_population` 与每层 `file`/`sha256` 溯源；layers.json 增加格式与未知键校验。

- [ ] **Step 5: 冒烟运行（真实表，不提交产物）**

```bash
python - << 'EOF'
import json
from pathlib import Path
from experiments.expkit import inputs, packets
cfg = json.loads(Path("experiments/configs/layers.json").read_text(encoding="utf-8"))
out = packets.build_packets(inputs.TABLES_DIR, cfg["layers"], seed=cfg["seed"],
                            out_dir=Path("experiments/gold/packets"))
print(json.loads((out / "_meta.json").read_text(encoding="utf-8")))
EOF
```
预期：`_meta.json` 各层 `sampled == requested`，`population` 与表行数一致（G-REL≈2,588 formal；G-DEC 三层合计≈7,593）；`strata_sampled` 中 G-DEC 含 `"conflict": 8`、G-FLD 含 `"book": 150/"external": 100`；G-STMT 的 chapter 派生覆盖 0–21 章。列名报错则回改 layers.json。产物被 .gitignore 排除，不入库。

- [ ] **Step 6: 运行测试并 Commit**

```bash
python -m pytest tests/test_exp_packets.py -v
git add experiments/expkit/packets.py experiments/configs/layers.json tests/test_exp_packets.py
git commit -m "新增金标层定义与审计裁决包生成"
```

---

### Task 7: metrics.py（一）——实体评分与边界错误分类

**Files:**
- Create: `experiments/expkit/metrics.py`
- Test: `tests/test_exp_metrics_entities.py`

- [ ] **Step 1: 写失败测试**

```python
from experiments.expkit import metrics


GOLD = {"g1": {"type": "person"}, "g2": {"type": "work"}, "g3": {"type": "place"}}
SYS = {"s1": {"type": "person"}, "s2": {"type": "work"}, "s3": {"type": "term"},
       "s4": {"type": "person"}}
# 匹配：g1↔s1（类型对），g2↔s2（类型对），g3 无匹配；s3、s4 无匹配
MATCHES = [{"gold_id": "g1", "sys_id": "s1"}, {"gold_id": "g2", "sys_id": "s2"}]


def test_entity_prf_counts_matches_with_type():
    res = metrics.score_entities(GOLD, SYS, MATCHES)
    assert res["tp"] == 2 and res["fp"] == 2 and res["fn"] == 1
    assert abs(res["precision"] - 0.5) < 1e-9
    assert abs(res["recall"] - 2 / 3) < 1e-9


def test_type_mismatch_is_not_tp():
    bad = [{"gold_id": "g1", "sys_id": "s3"}]
    res = metrics.score_entities(GOLD, SYS, bad)
    assert res["tp"] == 0 and res["type_errors"] == 1


def test_boundary_error_classification():
    # 合并：s1、s4 都指 g1；分裂由 gold 侧多对一体现，此处测合并与虚构
    m = MATCHES + [{"gold_id": "g1", "sys_id": "s4"}]
    cls = metrics.classify_entity_errors(GOLD, SYS, m)
    assert cls["merged"] == 1      # 两个系统实体对同一金标
    assert cls["spurious"] == 1    # s3 无匹配
    assert cls["missed"] == 1      # g3 无匹配
```

- [ ] **Step 2: 运行确认失败**

- [ ] **Step 3: 实现（本任务的 metrics.py 部分）**

```python
"""规则层指标：实体、关系、证据、幻觉（spec §5.4）。全部纯函数。"""
from __future__ import annotations


def score_entities(gold: dict, sys_entities: dict, matches: list[dict]) -> dict:
    tp = type_errors = 0
    for m in matches:
        if gold[m["gold_id"]]["type"] == sys_entities[m["sys_id"]]["type"]:
            tp += 1
        else:
            type_errors += 1
    fp = len(sys_entities) - tp - type_errors
    fn = len(gold) - tp - type_errors
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "type_errors": type_errors,
            "precision": p, "recall": r, "f1": f1}


def classify_entity_errors(gold: dict, sys_entities: dict, matches: list[dict]) -> dict:
    """merged = 一个金标被多个系统实体覆盖（金标侧重复）；
    split  = 一个系统实体被匹配到多个金标（系统侧重复）。"""
    from collections import Counter
    per_gold = Counter(m["gold_id"] for m in matches)
    per_sys = Counter(m["sys_id"] for m in matches)
    return {
        "merged": sum(1 for c in per_gold.values() if c > 1),
        "split": sum(1 for c in per_sys.values() if c > 1),
        "spurious": len(set(sys_entities) - set(per_sys)),
        "missed": len(set(gold) - set(per_gold)),
    }
```

- [ ] **Step 4: 运行确认通过**

- [ ] **Step 5: Commit**

```bash
git add experiments/expkit/metrics.py tests/test_exp_metrics_entities.py
git commit -m "新增实体P/R/F1与边界错误分类"
```

---

### Task 8: metrics.py（二）——关系严格/宽松评分与限定正确率

**Files:**
- Modify: `experiments/expkit/metrics.py`（追加）
- Test: `tests/test_exp_metrics_relations.py`

- [ ] **Step 1: 写失败测试**

```python
from experiments.expkit import metrics

# 映射：gold_id -> sys_id（来自匹配协议产物）
G2S = {"g-p1": "s-p1", "g-w1": "s-w1", "g-w2": "s-w2"}
GOLD_REL = [
    {"id": "gr1", "subj": "g-p1", "obj": "g-w1", "pred": "created_by", "dir": "->"},
    {"id": "gr2", "subj": "g-p1", "obj": "g-w2", "pred": "created_by", "dir": "->"},
]
SYS_REL = [
    {"id": "sr1", "subj": "s-p1", "obj": "s-w1", "pred": "created_by", "dir": "->"},   # 严格对
    {"id": "sr2", "subj": "s-p1", "obj": "s-w2", "pred": "painted", "dir": "->"},      # 宽松对
    {"id": "sr3", "subj": "s-w1", "obj": "s-p1", "pred": "created_by", "dir": "->"},   # 方向反
]
COMPAT = {frozenset({"created_by", "painted", "authored_by"})}


def test_strict_and_lenient_f1():
    res = metrics.score_relations(GOLD_REL, SYS_REL, G2S, compat_classes=COMPAT)
    assert res["strict"]["tp"] == 1 and res["strict"]["fn"] == 1
    assert res["lenient"]["tp"] == 2 and res["lenient"]["fn"] == 0
    assert abs(res["lenient"]["precision"] - 2 / 3) < 1e-9


def test_qualification_accuracy_fieldwise():
    matched = [
        {"gold_qual": {"time": "1665", "role": "委托人"}, "sys_qual": {"time": "1665", "role": "委托人"}},
        {"gold_qual": {"time": "1665"}, "sys_qual": {"time": "1670", "negation": "possible"}},
    ]
    acc = metrics.qualification_accuracy(matched)
    assert acc["overall"] == 0.5
    assert acc["fieldwise"]["time"] == 0.5 and acc["fieldwise"]["role"] == 1.0
```

- [ ] **Step 2: 运行确认失败**

- [ ] **Step 3: 实现（追加到 metrics.py）**

```python
def _compat(a: str, b: str, compat_classes: set[frozenset]) -> bool:
    if a == b:
        return True
    return any(a in cls and b in cls for cls in compat_classes)


def score_relations(gold_rels: list[dict], sys_rels: list[dict], g2s: dict,
                    compat_classes: set[frozenset] | None = None) -> dict:
    """严格=端点对（金标端点经 g2s 映射到系统空间）+谓词相等+方向相等；
    宽松=端点对+方向相等，谓词只需相容（freeform 系统的谓词映射见计划 2 配置）。
    方向反转两级都不计 TP。同端点对多条系统关系可能对同一条金标重复计数，v1 已知
    限制，计划 2 接线时如需逐条配对再改。"""
    compat_classes = compat_classes or set()

    def _prf(tp: int) -> dict:
        p = tp / len(sys_rels) if sys_rels else 0.0
        r = tp / len(gold_rels) if gold_rels else 0.0
        f1 = 2 * p * r / (p + r) if p + r else 0.0
        return {"tp": tp, "fp": len(sys_rels) - tp, "fn": len(gold_rels) - tp,
                "precision": p, "recall": r, "f1": f1}

    gold_by_key: dict[tuple, dict] = {}
    for gr in gold_rels:
        key = (g2s.get(gr["subj"]), g2s.get(gr["obj"]))
        if None in key:
            continue  # 端点未映射（正是召回要计量的部分）：不参与配对，也不触发重复键守卫
        if key in gold_by_key:
            raise ValueError(f"金标端点键重复：{gr['id']} 与 {gold_by_key[key]['id']}")
        gold_by_key[key] = gr
    strict_tp = lenient_tp = 0
    for sr in sys_rels:
        gr = gold_by_key.get((sr["subj"], sr["obj"]))
        if gr is None or sr.get("dir", "->") != gr.get("dir", "->"):
            continue
        if sr["pred"] == gr["pred"]:
            strict_tp += 1
            lenient_tp += 1
        elif _compat(sr["pred"], gr["pred"], compat_classes):
            lenient_tp += 1
    return {"strict": _prf(strict_tp), "lenient": _prf(lenient_tp)}


def qualification_accuracy(matched: list[dict]) -> dict:
    """条目级：gold 的全部限定字段都被系统正确给出才算全对（overall）；
    fieldwise 按字段统计正确率；系统多出的限定键不判错（另行报告由计划 3 扩展）。"""
    from collections import defaultdict
    hits: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    all_ok = 0
    for pair in matched:
        g, s = pair["gold_qual"], pair["sys_qual"]
        ok = True
        for k, v in g.items():
            h = hits[k]
            h[1] += 1
            if str(s.get(k, "")) == str(v):
                h[0] += 1
            else:
                ok = False
        all_ok += 1 if ok else 0
    n = len(matched)
    return {"overall": all_ok / n if n else 0.0,
            "fieldwise": {k: (v[0] / v[1] if v[1] else 0.0) for k, v in hits.items()}}
```

注：`score_relations` 抛出金标端点键重复是刻意设计——G-REL 金标若出现同端点同向多谓词（如同一对端点既有 `created_by` 又有 `attributed_to`），评分语义须先在匹配协议中裁决，不能静默覆盖。

- [ ] **Step 4: 运行确认通过**：`python -m pytest tests/test_exp_metrics_relations.py -v` → 2 passed

- [ ] **Step 5: Commit**

```bash
git add experiments/expkit/metrics.py tests/test_exp_metrics_relations.py
git commit -m "新增关系严格/宽松F1与限定正确率"
```

---

### Task 9: metrics.py（三）——证据定位率与幻觉端点率

**Files:**
- Modify: `experiments/expkit/metrics.py`（追加）
- Test: `tests/test_exp_metrics_evidence.py`

- [ ] **Step 1: 写失败测试**

```python
from experiments.expkit import metrics

SPANS = {("f.md", "L1-2"): "Guercino painted the altarpiece.",
         ("f.md", "L3"): "Clement XI commissioned the medallion."}


def resolver(source_file, span):
    return SPANS.get((source_file, span))


def test_evidence_localization_rate():
    ev = [{"item_id": "r1", "source_file": "f.md", "source_span": "L1-2"},
          {"item_id": "r2", "source_file": "f.md", "source_span": "L9"},
          {"item_id": "r3", "source_file": "g.md", "source_span": "L1-2"}]
    res = metrics.evidence_localization_rate(ev, resolver)
    assert res["localized"] == 1 and res["total"] == 3
    assert abs(res["rate"] - 1 / 3) < 1e-9


def test_hallucinated_endpoint_rate():
    rels = [{"id": "a", "subj": "p1", "obj": "w1"},
            {"id": "b", "subj": "p1", "obj": "GHOST"}]
    grounded = {"p1", "w1"}
    res = metrics.hallucinated_endpoint_rate(rels, grounded)
    assert res["relations_with_ghost"] == 1 and abs(res["rate"] - 0.5) < 1e-9
```

- [ ] **Step 2: 运行确认失败**

- [ ] **Step 3: 实现（追加）**

```python
def evidence_localization_rate(evidence: list[dict], resolver) -> dict:
    """resolver(source_file, span) -> str|None：跨度可解析出原文则定位成功。

    语义支持率（跨度是否语义支持该事实）属裁判层（计划 3），此处只算定位率。
    """
    localized = sum(1 for e in evidence if resolver(e["source_file"], e["source_span"]))
    total = len(evidence)
    return {"localized": localized, "total": total,
            "rate": localized / total if total else 0.0}


def hallucinated_endpoint_rate(relations: list[dict], grounded_ids: set) -> dict:
    bad = [r["id"] for r in relations
           if r["subj"] not in grounded_ids or r["obj"] not in grounded_ids]
    return {"relations_with_ghost": len(bad), "ghost_ids": bad,
            "rate": len(bad) / len(relations) if relations else 0.0}
```

- [ ] **Step 4: 运行确认通过** → **Step 5: Commit**

```bash
git add experiments/expkit/metrics.py tests/test_exp_metrics_evidence.py
git commit -m "新增证据定位率与幻觉端点率"
```

---

### Task 10: stats.py——Wilson CI、bootstrap F1 CI、McNemar

**Files:**
- Create: `experiments/expkit/stats.py`
- Test: `tests/test_exp_stats.py`

- [ ] **Step 1: 写失败测试（用可手工核验的已知值）**

```python
from experiments.expkit import stats


def test_wilson_known_value():
    lo, hi = stats.wilson_ci(8, 10)
    # 已知值（z=1.96, p̂=0.8, n=10）：约 (0.490, 0.943)
    assert abs(lo - 0.490) < 0.01 and abs(hi - 0.943) < 0.01
    assert stats.wilson_ci(0, 0) == (0.0, 0.0)


def test_bootstrap_f1_ci_deterministic_and_brackets():
    import random
    rng = random.Random(0)
    gold = [rng.random() < 0.7 for _ in range(200)]
    pred = [g if rng.random() < 0.8 else not g for g in gold]
    r1 = stats.bootstrap_metric_ci(gold, pred, metric="f1", n_boot=500, seed=1)
    r2 = stats.bootstrap_metric_ci(gold, pred, metric="f1", n_boot=500, seed=1)
    assert r1 == r2
    lo, hi, point = r1
    assert lo <= point <= hi


def test_mcnemar_exact_known_value():
    # b=1, c=9：精确二项 p = 2 * P(X<=1 | n=10, 0.5) = 2*(1+10)/1024 ≈ 0.02148
    p = stats.mcnemar_exact(b=1, c=9)
    assert abs(p - 22 / 1024) < 1e-12
    assert stats.mcnemar_exact(0, 0) == 1.0


def test_holm_known_values():
    adj = stats.holm([0.01, 0.04, 0.03])
    # 排序 0.01(×3)=0.03, 0.03(×2)=0.06, 0.04(×1)=0.04→runmax=0.06
    assert adj == [0.03, 0.06, 0.06]
    assert stats.holm([0.5]) == [0.5]
```

- [ ] **Step 2: 运行确认失败**

- [ ] **Step 3: 实现 stats.py**

```python
"""统计工具（spec §10）：Wilson 95% CI、bootstrap F1 CI、McNemar 精确检验。"""
from __future__ import annotations

import math
import random

Z95 = 1.959963984540054


def wilson_ci(k: int, n: int, z: float = Z95) -> tuple[float, float]:
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (centre - half, centre + half)


def _f1(gold: list[bool], pred: list[bool]) -> float:
    tp = sum(1 for g, p in zip(gold, pred) if g and p)
    fp = sum(1 for g, p in zip(gold, pred) if not g and p)
    fn = sum(1 for g, p in zip(gold, pred) if g and not p)
    prec = tp / (tp + fp) if tp + fp else 0.0
    rec = tp / (tp + fn) if tp + fn else 0.0
    return 2 * prec * rec / (prec + rec) if prec + rec else 0.0


def bootstrap_metric_ci(gold: list[bool], pred: list[bool], metric: str = "f1",
                        n_boot: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    if metric != "f1":
        raise ValueError("仅实现 f1；其他指标按需扩展")
    fn = _f1
    point = fn(gold, pred)
    rng = random.Random(seed)
    vals = []
    for _ in range(n_boot):
        idx = [rng.randrange(len(gold)) for _ in range(len(gold))]
        vals.append(fn([gold[i] for i in idx], [pred[i] for i in idx]))
    vals.sort()
    lo = vals[int(0.025 * n_boot)]
    hi = vals[min(n_boot - 1, int(0.975 * n_boot))]
    return (lo, hi, point)


def mcnemar_exact(b: int, c: int) -> float:
    n, k = b + c, min(b, c)
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, i) for i in range(0, k + 1)) / (2 ** n)
    return min(1.0, 2 * tail)


def holm(pvalues: list[float]) -> list[float]:
    """Holm 步降校正（spec §10 多重比较），返回与输入同序的校正 p 值。"""
    m = len(pvalues)
    order = sorted(range(m), key=lambda i: pvalues[i])
    adj = [0.0] * m
    running = 0.0
    for rank, idx in enumerate(order):
        running = max(running, (m - rank) * pvalues[idx])
        adj[idx] = min(1.0, running)
    return adj
```

- [ ] **Step 4: 运行确认通过** → **Step 5: Commit**

```bash
git add experiments/expkit/stats.py tests/test_exp_stats.py
git commit -m "新增Wilson/bootstrap/McNemar统计工具"
```

---

### Task 11: cost.py——成本核算

**Files:**
- Create: `experiments/expkit/cost.py`
- Test: `tests/test_exp_cost.py`

- [ ] **Step 1: 写失败测试**

```python
from experiments.expkit import cost

LOGS = [
    {"system": "S-Full", "run_id": "r1", "stage": "S2", "tokens_in": 100, "tokens_out": 50,
     "calls": 3, "usd": 0.10, "seconds": 60},
    {"system": "S-Full", "run_id": "r1", "stage": "S6", "tokens_in": 10, "tokens_out": 5,
     "calls": 1, "usd": 0.01, "seconds": 20},
    {"system": "B0", "run_id": "r1", "stage": "oneshot", "tokens_in": 200, "tokens_out": 80,
     "calls": 2, "usd": 0.05, "seconds": 30},
]


def test_aggregate_by_system_and_stage():
    agg = cost.aggregate(LOGS)
    assert agg["S-Full"]["usd"] == 0.11 and agg["S-Full"]["calls"] == 4
    assert agg["S-Full"]["stages"]["S2"]["tokens_in"] == 100
    assert agg["B0"]["usd"] == 0.05
    per = cost.per_formal_relation(agg["S-Full"], n_relations=22)
    assert abs(per["usd"] - 0.005) < 1e-12
```

- [ ] **Step 2: 运行确认失败** → **Step 3: 实现 cost.py**

```python
"""成本核算（spec §5.4）：按系统/阶段聚合 tokens、调用、美元、时间。"""
from __future__ import annotations

NUM = ("tokens_in", "tokens_out", "calls", "usd", "seconds")


def aggregate(logs: list[dict]) -> dict:
    out: dict = {}
    for row in logs:
        sys_total = out.setdefault(row["system"],
                                   {k: 0.0 for k in NUM} | {"stages": {}})
        stage = sys_total["stages"].setdefault(row["stage"], {k: 0.0 for k in NUM})
        for k in NUM:
            sys_total[k] += row.get(k, 0.0)
            stage[k] += row.get(k, 0.0)
    return out


def per_formal_relation(system_totals: dict, n_relations: int) -> dict:
    if n_relations <= 0:
        raise ValueError("n_relations 必须为正")
    return {k: system_totals[k] / n_relations for k in NUM}
```

- [ ] **Step 4: 运行确认通过** → **Step 5: Commit**

```bash
git add experiments/expkit/cost.py tests/test_exp_cost.py
git commit -m "新增成本核算聚合"
```

---

### Task 12: rule_layer 评分 CLI 与报告生成

**Files:**
- Create: `experiments/scoring/rule_layer.py`
- Create: `experiments/expkit/reportgen.py`
- Test: `tests/test_exp_rule_layer_cli.py`

- [ ] **Step 1: 写失败测试（端到端：构造 runs/ 与 gold/ 迷你夹具→跑 CLI→断言 scores 输出）**

```python
import csv
import json
import subprocess
import sys
from pathlib import Path


def _write(p: Path, header, rows):
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=header)
        w.writeheader(); w.writerows(rows)


def test_rule_layer_end_to_end(tmp_path):
    run = tmp_path / "runs" / "S-Full" / "r1"
    _write(run / "entities.csv", ["entity_id", "name", "type"],
           [{"entity_id": "s1", "name": "Guercino", "type": "person"},
            {"entity_id": "s2", "name": "Altarpiece", "type": "work"}])
    _write(run / "relations.csv",
           ["relation_id", "subject_id", "object_id", "predicate", "direction", "origin"],
           [{"relation_id": "sr1", "subject_id": "s1", "object_id": "s2",
             "predicate": "created_by", "direction": "->", "origin": "book"}])
    _write(run / "qualifiers.csv", ["relation_id", "qual_key", "qual_value"],
           [{"relation_id": "sr1", "qual_key": "time", "qual_value": "1665"}])
    _write(run / "evidence.csv", ["item_id", "source_file", "source_span"],
           [{"item_id": "sr1", "source_file": "f.md", "source_span": "L1"}])
    (run / "cost.jsonl").write_text(json.dumps(
        {"system": "S-Full", "run_id": "r1", "stage": "S2", "tokens_in": 1,
         "tokens_out": 1, "calls": 1, "usd": 0.01, "seconds": 1}) + "\n", encoding="utf-8")
    gold = tmp_path / "gold" / "fixture"
    _write(gold / "G-ENT.csv", ["gold_id", "type"],
           [{"gold_id": "g1", "type": "person"}, {"gold_id": "g2", "type": "work"}])
    _write(gold / "G-REL.csv", ["id", "subj", "obj", "pred", "dir"],
           [{"id": "gr1", "subj": "g1", "obj": "g2", "pred": "created_by", "dir": "->"}])
    _write(gold / "entity_matches.csv", ["gold_id", "sys_id", "match_type", "confirmed"],
           [{"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confirmed": "true"},
            {"gold_id": "g2", "sys_id": "s2", "match_type": "exact", "confirmed": "true"}])
    out = tmp_path / "scores" / "fixture"
    r = subprocess.run([sys.executable, "-m", "experiments.scoring.rule_layer",
                        "--runs", str(tmp_path / "runs"), "--gold", str(gold),
                        "--out", str(out)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    data = json.loads((out / "rule_layer.json").read_text(encoding="utf-8"))
    assert data["S-Full"]["r1"]["entity"]["tp"] == 2          # 两端点都有映射与类型
    assert data["S-Full"]["r1"]["relation"]["strict"]["tp"] == 1
    assert data["S-Full"]["r1"]["cost"]["usd"] == 0.01
    md = (out / "summary.md").read_text(encoding="utf-8")
    assert "S-Full" in md and "| metric" in md
```

- [ ] **Step 2: 运行确认失败**

- [ ] **Step 3: 实现 rule_layer.py**

```python
"""规则层评分入口：runs/<system>/<run_id>/ × gold/<version>/ → scores/<version>/。

仅计算金标无关可确定的部分（实体/关系/定位率/幻觉率/成本）；语义支持率与
限定判分中需裁判的成分由计划 3 的裁判层补充写入同一输出目录。
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from experiments.expkit import cost, inputs, metrics, reportgen


def _read_csv(path: Path) -> list[dict]:
    return inputs.read_csv_rows(path) if path.exists() else []


def score_run(run_dir: Path, gold: dict) -> dict:
    entities = {r["entity_id"]: r for r in _read_csv(run_dir / "entities.csv")}
    relations = _read_csv(run_dir / "relations.csv")
    matches = [m for m in gold["matches"] if m.get("confirmed") == "true"
               and m["sys_id"] in entities]
    result: dict = {}
    result["entity"] = metrics.score_entities(gold["entities"], entities, matches)
    result["entity_errors"] = metrics.classify_entity_errors(
        gold["entities"], entities, matches)
    g2s = {m["gold_id"]: m["sys_id"] for m in matches}
    gold_rels = [{"id": r["id"], "subj": r["subj"], "obj": r["obj"],
                  "pred": r["pred"], "dir": r.get("dir", "->")}
                 for r in gold["relations"]]
    sys_rels = [{"id": r["relation_id"], "subj": r["subject_id"], "obj": r["object_id"],
                 "pred": r["predicate"], "dir": r.get("direction", "->")}
                for r in relations]
    result["relation"] = metrics.score_relations(gold_rels, sys_rels, g2s)
    quals = _qualifier_pairs(run_dir, gold, relations)
    result["qualification"] = metrics.qualification_accuracy(quals)
    evidence = _read_csv(run_dir / "evidence.csv")
    result["evidence_localization"] = metrics.evidence_localization_rate(
        evidence, resolver=gold["span_resolver"])
    grounded = set(gold["entities"]) | set(entities)
    result["hallucinated_endpoints"] = metrics.hallucinated_endpoint_rate(sys_rels, grounded)
    cost_log = inputs.read_jsonl(run_dir / "cost.jsonl") if (run_dir / "cost.jsonl").exists() else []
    result["cost"] = cost.aggregate(cost_log).get(run_dir.parent.name, {})
    return result


def _qualifier_pairs(run_dir, gold, relations) -> list[dict]:
    sys_q: dict[str, dict] = defaultdict(dict)
    for r in _read_csv(run_dir / "qualifiers.csv"):
        sys_q[r["relation_id"]][r["qual_key"]] = r["qual_value"]
    gold_q = {r["id"]: r.get("qualifiers") or {} for r in gold["relations"]}
    pairs = []
    for sr in relations:
        g = next((gr for gr in gold["relations"]
                  if g2s_match(gr, sr, gold["matches"])), None)
        if g:
            pairs.append({"gold_qual": gold_q.get(g["id"], {}),
                          "sys_qual": sys_q.get(sr["relation_id"], {})})
    return pairs


def g2s_match(gold_rel, sys_rel, matches) -> bool:
    m = {x["gold_id"]: x["sys_id"] for x in matches if x.get("confirmed") == "true"}
    return m.get(gold_rel["subj"]) == sys_rel["subject_id"] and \
           m.get(gold_rel["obj"]) == sys_rel["object_id"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True)
    ap.add_argument("--gold", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()
    gold_dir = Path(args.gold)
    gold = {
        "entities": {r["gold_id"]: r for r in _read_csv(gold_dir / "G-ENT.csv")},
        "relations": _read_csv(gold_dir / "G-REL.csv"),
        "matches": _read_csv(gold_dir / "entity_matches.csv"),
        "span_resolver": lambda f, s: None,   # 真实解析器在计划 2 接线（源文读取）
    }
    results = {}
    for system_dir in sorted(Path(args.runs).iterdir()):
        if not system_dir.is_dir():
            continue
        for run_dir in sorted(system_dir.iterdir()):
            # 按 run_id 分键：重复轮次各自保留，聚合口径由报告层决定（不做 last-run-wins）
            results.setdefault(system_dir.name, {})[run_dir.name] = score_run(run_dir, gold)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "rule_layer.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "summary.md").write_text(
        reportgen.render_summary(results), encoding="utf-8")
    print(f"scored {len(results)} systems -> {out}")


if __name__ == "__main__":
    main()
```

`experiments/expkit/reportgen.py`：

```python
"""从 scores JSON 生成 markdown 摘要表（论文表图由 reports/ 再加工）。"""
from __future__ import annotations


def render_summary(results: dict) -> str:
    lines = ["| system | run | metric | value |", "|---|---|---|---|"]
    for system, runs in sorted(results.items()):
        for run_id, block in sorted(runs.items()):
            for key, val in sorted(block.items()):
                lines.append(f"| {system} | {run_id} | {key} | `{val}` |")
    return "\n".join(lines) + "\n"
```

注：`score_relations` 的 `compat_classes` 参数此处不传（默认严格谓词相等）；B2/B3 的相容映射在计划 2 以配置提供后接入。测试里 `qualification_accuracy` 的口径已在 Task 8 固定，端到端断言不依赖它。

- [ ] **Step 4: 运行确认通过**：`python -m pytest tests/test_exp_rule_layer_cli.py -v` → 1 passed

- [ ] **Step 5: Commit**

```bash
git add experiments/scoring/rule_layer.py experiments/expkit/reportgen.py tests/test_exp_rule_layer_cli.py
git commit -m "新增规则层评分CLI与摘要报告生成"
```

---

### Task 13: 全量回归与文档收尾

**Files:**
- Modify: `experiments/README.md`（补充用法）

- [ ] **Step 1: 全量测试**

```bash
python -m pip install pytest   # 仅当环境尚无 pytest；仓库 packages=[] 使 pip install -e .[dev] 无意义
python -m pytest -q
```
预期：本计划新增测试（约 24 项）与既有测试全部通过。

- [ ] **Step 2: README 补充用法段**

在 `experiments/README.md` 末尾追加：

```markdown
## 用法

```bash
python -m experiments.expkit.cli_freeze            # 冻结输入 manifest（真实运行前一次）
python -m experiments.scoring.rule_layer --runs runs --gold gold/<v> --out scores/<v>
pytest tests/test_exp_*.py -v                       # 装置测试
```
```

- [ ] **Step 3: Commit**

```bash
git add experiments/README.md
git commit -m "补充实验装置用法说明并完成基础层收尾"
```

---

## 后续计划（不在本计划内）

| 计划 | 内容 | 依赖 |
|---|---|---|
| 计划 2 | 基线运行器 B0/B1/B2/B3（GraphRAG/LightRAG 钉版本索引）、S-Full/消融的运行打包（冻结规则执行记录收集）、匹配协议（LLM 辅助候选匹配+歧义队列）、span 解析器接入 | 本计划 runs/ 布局与评分核心 |
| 计划 3 | DeepEval 裁判层（Faithfulness/GEval/3 个自定义 metric）、裁判校准、QA 题集生成与 C1–C6 条件运行器 | 本计划 stats/cost |
| 计划 4 | 稳定性/扰动/跨模型跑批、panels 穷尽裁决包、合成金标 v0 双模型预标注编排、Phase 0b/0c 全矩阵执行与报告 | 计划 1–3 |

接线备注（T12 质量复审与整体终审遗留，计划 2/3/4 实施时处理）：
- 计划 2 接真实 span 解析器时，将 `resolver_is_stub` 标记与 lambda 合并为单一事实源（如以 `span_resolver=None` 作为桩标记），避免两处状态漏改一半。
- 计划 3 接 gold 限定列后，`qualification_accuracy.overall` 的分母决策：金标部分关系带限定、部分不带时，overall 是否只以带限定关系为分母（否则空限定配对全计 OK 会向 1.0 偏置）——须在 ANALYSIS-PLAN.md 固定口径。
- **重复端点对（终审实测，计划 2/4 首跑必撞）**：真实 KB 中 formal 关系有 121 组重复 (subject_ku_id, object_ku_id) 端点对（涉 289 行，占 2,589 的 11.2%）。金标若同时含同端点对的两条关系且两端点均映射成功，`score_relations` 的重复键守卫会使整个评分失败。计划 2 匹配协议必须先裁决这类金标（合并、区分或按谓词拆分键），不能现场静默处理。
- **金标适配器缺口（终审发现）**：裁决包输出 KB 原生列（candidate_id/suggested_type、relation_id/subject_ku_id/object_ku_id/predicate），而 rule_layer 消费 gold_id/type、id/subj/obj/pred/dir——且 relations.csv **没有 direction 列**（受控谓词表本身编码方向语义）。审定后的裁决包 → gold/<version>/ 需要一个改名+方向合成适配器，方向合成规则须在计划 2 的匹配协议中定义并以受控谓词表为源。
- `hallucinated_endpoint_rate` 的 grounded 集合含金标 id 并集（gold ∪ run 声明实体）：run 引用未在自身 entities.csv 声明但恰与金标 id 同名的端点可逃过幻觉计数——计划 2 接线时决定 grounded 是否只用 run 自声明集，并写入口径说明。
