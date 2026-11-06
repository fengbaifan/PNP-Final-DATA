# 计划 4：E4 稳定性装置 + 合成金标编排 + Phase 0b/0c 装置收尾 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 补齐 Phase 0a 剩余装置——E4 稳定性评分（重复/扰动/跨模型）、合成金标 v0 编排（panels 包、双模型预标注、分歧队列、裁判校准包）、rule_layer 两条悬置决策落地、0b/0c runbook 与完备性检查器——全部离线可测，真实 0b/0c 执行待用户切换目标模型后单独启动。

**Architecture:** 全部新装置依赖注入（fake client/fake 目录树），不依赖真实 API；E4 的 S 系轮次由代理协议产 CSV，stability 只做机械 Jaccard 与成本统计（稳定≠正确）；合成金标链 = packets（已有）+ panels 包（新）+ preannotate（新，双角色独立跑）+ synthdiff（新，一致/分歧 + v0 草稿）+ calibpack（新，50 条前置裁决候选）；0b/0c 以 runbook + phase0 完备性检查器承载编排。

**Tech Stack:** 纯 Python + pytest（复用 expkit：llm/inputs/sampling/packets/panels/matching/metrics/cost/stats/spans）。

## 用户决定（2026-11-06，AskUserQuestion）

1. **计划 4 范围 = 装置 + 干跑验证**：真实 0b/0c 执行待用户切换目标模型后单独启动。理由：0b 系统输出按红线只冻结一次，占位模型跑 0b 在换模型后须整体作废重跑（成本翻倍）；0c 评分链关键链路已由计划 3 冒烟验证。
2. **E4 跨模型复制 = e4_cross 角色占位 deepseek**：与全部角色共用 models.json roles 唯一切换点；真实异源模型（GLM/Qwen 择一）随终评模型矩阵在 Phase 0b 冻结时确认。
3. （本计划自定，可调）E4 重复重跑对象 = **第 7 章 S2(+S3) ×3 轮**（spec §9 下限，与降级预案同口径；轮次为协议参数，0b 时可增）。

## File Structure（新文件一览）

- `experiments/expkit/perturb.py` — 3 种中性扰动 ×2 版本（确定性、语义保持）
- `experiments/protocols/e4-runs.md` — E4 轮次产物布局协议（S 系代理遵守）
- `experiments/scoring/stability.py` — Jaccard 家族 + 成本波动 + 扰动不变性 + CLI
- `experiments/expkit/panel_packets.py` — panels 穷尽层包（段原文 + 指南引用）
- `experiments/configs/prompts/preannotate/audit.md` + `extract.md` — 预标注提示词
- `experiments/configs/preannotate.json` — 各层裁决字段合法值枚举
- `experiments/expkit/preannotate.py` — 审计层填充 + panels 抽取（双角色各跑一次）
- `experiments/expkit/synthdiff.py` — 双模型对齐：一致/分歧 + v0 草稿 + 分歧优先队列
- `experiments/expkit/calibpack.py` — 双模型一致项 → 裁判校准包（50 条候选）
- `experiments/expkit/phase0.py` + `experiments/configs/phase0-manifest.json` — 0b/0c 完备性检查
- `experiments/runners/RUNBOOK-0b.md` / `RUNBOOK-0c.md` — 真实执行手册（模型切换后用）
- `experiments/runners/smoke-phase0.md` — 预标注小冒烟记录
- 测试：`tests/test_exp_perturb.py`、`test_exp_stability.py`、`test_exp_panel_packets.py`、`test_exp_preannotate.py`、`test_exp_synthdiff.py`、`test_exp_calibpack.py`、`test_exp_phase0.py`、`tests/test_exp_reportgen.py`（新建）；修改 `tests/test_exp_models_cfg.py`、`tests/test_exp_metrics_relations.py`（关系拆键含守卫用例更新）、`tests/test_exp_rule_layer_cli.py`（grounded 精化，新写单元式夹具辅助）

修改：`experiments/configs/models.json`（+3 角色）、`experiments/expkit/jsonio.py`（新增 extract_json_object，Task 6）、`experiments/expkit/metrics.py`（score_relations 拆键）、`experiments/scoring/rule_layer.py`（grounded 精化）、`experiments/expkit/reportgen.py`（E3/E4 草表）、`experiments/README.md`、`experiments/ANALYSIS-PLAN.md`、spec §13。

---

### Task 1: models.json 增 gold_synth_a/gold_synth_b/e4_cross 角色（deepseek 占位）

**Files:**
- Modify: `experiments/configs/models.json`
- Modify: `tests/test_exp_models_cfg.py`
- Create: 本计划文档（随本任务提交）

- [ ] **Step 1: 改测试**：`test_models_cfg_qa_judge_roles` 后追加：

```python
def test_models_cfg_phase0_roles():
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    for role in ("gold_synth_a", "gold_synth_b", "e4_cross"):
        r = cfg["roles"][role]
        assert r["model"] == "deepseek-flash"
        assert r["api_key_env"] == "DEEPSEEK_API_KEY"
        assert r["prices"]["in_per_1m"] == 2.0
```

`test_fill_at_freeze_entries_frozen` 的 frozen 集合追加 9 项（三角色 × model/in/out，deepseek-flash ¥2/8），注释加一行「2026-11-06 计划 4 增补：合成金标双模型与 E4 跨模型占位同价」。

- [ ] **Step 2: 确认失败 → Step 3: 实现**：models.json roles 增三角色（复制 judge_a 条目改 role 名），fill_at_freeze 增 9 条（18→27）。
- [ ] **Step 4: `python -m pytest tests/test_exp_models_cfg.py -v` 全过**
- [ ] **Step 5: Commit**：`git add docs/superpowers/plans/2026-11-06-experiments-stability-gold-phase0.md experiments/configs/models.json tests/test_exp_models_cfg.py && git commit -m "计划4文档定稿并增合成金标与E4跨模型占位角色"`

---

### Task 2: expkit/perturb.py——中性扰动 3 变换 ×2 版本

**Files:**
- Create: `experiments/expkit/perturb.py`
- Test: `tests/test_exp_perturb.py`

- [ ] **Step 1: 写失败测试**

```python
from experiments.expkit import perturb

BASE = ("The Cardinal Barberini commissioned three paintings.\n"
        "Guercino arrived in Rome in 1621.\n\n"
        "His patron died soon after [1]. The workshop continued.\n")


def test_transform_registry_and_versions():
    for name in ("reflow", "headers", "footnotes"):
        for v in ("v1", "v2"):
            out = perturb.transform(name, v, BASE)
            assert isinstance(out, str) and out
    assert perturb.transform("reflow", "v1", BASE) == perturb.transform("reflow", "v1", BASE)
    assert perturb.transform("reflow", "v1", BASE) != perturb.transform("reflow", "v2", BASE)
    try:
        perturb.transform("nope", "v1", BASE)
        assert False
    except ValueError:
        pass


def test_semantics_preserved():
    # reflow：词序列完全不变
    assert perturb.transform("reflow", "v2", BASE).split() == BASE.split()
    # headers：去掉注入行后词序列不变
    out = perturb.transform("headers", "v1", BASE)
    injected = [ln for ln in out.splitlines() if perturb.is_header_line(ln)]
    assert injected and ln_check(out, injected)
    # footnotes：标记集合不变、去标记后词序列不变
    out2 = perturb.transform("footnotes", "v1", BASE)
    assert perturb.marker_set(out2) == perturb.marker_set(BASE)


def ln_check(out, injected):
    kept = [ln for ln in out.splitlines() if ln not in injected]
    return " ".join(kept).split() == BASE.split()
```

- [ ] **Step 2: 确认失败 → Step 3: 实现**：

```python
"""中性扰动（spec §9）：不改语义的输入变换 ×2 版本。确定性（同输入同输出）；
语义保持由测试约束（词序列/标记集合不变）。用于 E4 扰动不变性。"""
HEADER_MARK = "〔page-header〕"
MARKER_RE = re.compile(r"\[\^?\d+\]")

_PARAMS = {("reflow", "v1"): 100, ("reflow", "v2"): 72,
           ("headers", "v1"): (25, 1), ("headers", "v2"): (12, 2),
           ("footnotes", "v1"): 1, ("footnotes", "v2"): 2}

def reflow(text, width):  # 段落=空行分隔；段内归一空白按 width 重排
def inject_headers(text, every, n_pages):  # 每 every 行插入 f"{HEADER_MARK} Patrons and Painters · p.{i}"
def shift_footnote_markers(text, offset):  # 段内 [n]/[^n] 标记移至其后第 offset 个句号/换行前
def transform(name, version, text) -> str  # 查表分发；未知名字 raise ValueError
def is_header_line(ln) -> bool
def marker_set(text) -> set[str]
```

- [ ] **Step 4: 测试通过 → Step 5: Commit**：`git add experiments/expkit/perturb.py tests/test_exp_perturb.py && git commit -m "新增三种中性扰动变换及双版本参数"`

---

### Task 3: E4 产物协议 + scoring/stability.py——重复轮次 Jaccard 与成本波动

**Files:**
- Create: `experiments/protocols/e4-runs.md`
- Create: `experiments/scoring/stability.py`
- Test: `tests/test_exp_stability.py`

- [ ] **Step 1: 写协议文档**（`protocols/e4-runs.md`，要点）：

```markdown
# E4 稳定性轮次产物协议（Phase 0b 执行时遵守）
1. 重复重跑：第 7 章 S2(+S3) ×N 轮（缺省 N=3，run_id r1-<date> 递增）。
   产物 runs/E4/repeat/<run_id>/：mentions.csv[name]、statements.csv[statement_id]、
   identity-groups.csv[group_key]、relation-candidates.csv[cand_key]、cost.jsonl。
   （语义工作按 .agents/skills 冻结版本执行；四集为 S2/S3 中间产物投影，列以
   首列为键；cost 行 system="E4-repeat"。）
2. 中性扰动：BASE=repeat/r1 同配置，对第 7 章文本施 perturb.transform 三变换
   ×2 版本后各跑 S2；产物 runs/E4/perturb/<name>-<v>/{entities.csv,relations.csv,
   cost.jsonl}（布局同 agent-runs 第 3 条；_meta.json 记 transform 名与版本）。
3. 跨模型复制：e4_cross 角色（models.json）跑第 7 章 S2 一轮；
   runs/E4/crossmodel/<run_id>/（同 repeat 布局）；_meta.json 记 model。
4. 冻结同 agent-runs 第 5/6 条；重跑用新 run_id。
```

- [ ] **Step 2: 写失败测试**

```python
import json
from pathlib import Path

from experiments.scoring import stability as st


def _mk_round(root, rid, names, statements, usd):
    d = Path(root) / rid
    d.mkdir(parents=True)
    (d / "mentions.csv").write_text("name\n" + "\n".join(names) + "\n", encoding="utf-8")
    (d / "statements.csv").write_text("statement_id\n" + "\n".join(statements) + "\n",
                                      encoding="utf-8")
    (d / "identity-groups.csv").write_text("group_key\n\n", encoding="utf-8")
    (d / "relation-candidates.csv").write_text("cand_key\n\n", encoding="utf-8")
    (d / "cost.jsonl").write_text(json.dumps(
        {"system": "E4-repeat", "tokens_in": 1, "tokens_out": 1, "calls": 1,
         "usd": usd, "seconds": 1}) + "\n", encoding="utf-8")


def test_compare_rounds_jaccard_and_cost(tmp_path):
    _mk_round(tmp_path, "r1", ["A", "B", "C"], ["s1", "s2"], 0.10)
    _mk_round(tmp_path, "r2", ["A", "B", "D"], ["s1", "s3"], 0.20)
    res = st.compare_rounds(tmp_path)
    assert res["mentions.csv"]["pairs"][("r1", "r2")] == 2 / 4   # |{A,B}|/|{A,B,C,D}|
    assert res["cost"]["mean"] == 0.15 and res["cost"]["n"] == 2
    st.write_outputs(res, tmp_path / "out")
    assert (tmp_path / "out" / "stability.json").exists()


def test_cli_layout(tmp_path):
    _mk_round(tmp_path / "runs" / "E4" / "repeat", "r1", ["A"], ["s"], 0.1)
    _mk_round(tmp_path / "runs" / "E4" / "crossmodel", "r1", ["A", "B"], ["s"], 0.2)
    res = st.compare_rounds(tmp_path / "runs" / "E4", groups=("repeat/*", "crossmodel/*"))
    assert ("repeat/r1", "crossmodel/r1") in res["mentions.csv"]["pairs"]
```

- [ ] **Step 3: 实现**：

```python
"""E4 稳定性评分（spec §9）：四集 Jaccard + 成本波动 + 扰动不变性。稳定≠正确。"""
ARTIFACT_KEYS = {"mentions.csv": "name", "statements.csv": "statement_id",
                 "identity-groups.csv": "group_key", "relation-candidates.csv": "cand_key"}

def _sets(runs: list[Path]) -> dict[str, set[str]]   # 每 run 读首列键集合
def jaccard(a, b) -> float
def compare_rounds(e4_root, groups=("*",)) -> dict
    # glob 展开 groups（相对 e4_root，"*" 即直接子目录全比较——测试布局 tmp/r1、
    # tmp/r2 用此缺省）；逐 artifact：pairwise Jaccard（无序对全组合）+ mean/min；
    # cost：每 run usd 合计 → n/mean/std
def write_outputs(res, out_dir)   # stability.json + stability.md（mean/min 表）
def main()   # --runs <E4 根> --out <目录> --groups 缺省 "repeat/*,crossmodel/*"
```

- [ ] **Step 4: 测试通过 → Step 5: Commit**：`git add experiments/protocols/e4-runs.md experiments/scoring/stability.py tests/test_exp_stability.py && git commit -m "新增E4轮次协议与Jaccard成本波动评分"`

---

### Task 4: stability 扰动不变性与跨模型对比（接匹配协议）

**Files:**
- Modify: `experiments/scoring/stability.py`
- Test: `tests/test_exp_stability.py`（追加）

- [ ] **Step 1: 追加失败测试**

```python
def test_invariance_via_matches(tmp_path):
    base = tmp_path / "base"; per = tmp_path / "per"
    for d, names in ((base, ["A", "B", "C"]), (per, ["A2", "B2", "X"])):
        d.mkdir()
        (d / "entities.csv").write_text(
            "entity_id,name,type\n" + "".join(f"{n.lower()},{n},term\n" for n in names),
            encoding="utf-8")
        (d / "relations.csv").write_text(
            "relation_id,subject_id,object_id,predicate,direction,origin\n"
            f"r1,{names[0].lower()},{names[1].lower()},cites,->,book\n", encoding="utf-8")
    (tmp_path / "matches.csv").write_text(
        "gold_id,sys_id,match_type,confirmed\na,a2,exact,true\nb,b2,exact,true\n",
        encoding="utf-8")
    res = st.invariance(base, per, tmp_path / "matches.csv")
    assert res["entity_matched_fraction"] == 2 / 3   # confirmed 2 / perturbed 3
    assert res["relations_jaccard"] == 1.0           # 映射后三元组一致
```

- [ ] **Step 2: 确认失败 → Step 3: 实现**：

```python
def invariance(baseline_dir, perturbed_dir, matches_csv) -> dict:
    """扰动不变性（spec §9：输出语义不变性，同一匹配协议）。
    matches.csv = matching.write_match_draft 产物（gold=baseline 侧，sys=perturbed 侧，
    confirmed=true 才算）；entity_matched_fraction = confirmed / max(两侧实体数)；
    relations_jaccard = perturbed 关系端点经映射回 baseline 空间后 (subj,pred,obj)
    三元组 Jaccard；未映射端点的关系原样保留（不可映射即不变性损失）。"""
```

- [ ] **Step 4: 测试通过 → Step 5: Commit**：`git add experiments/scoring/stability.py tests/test_exp_stability.py && git commit -m "新增扰动不变性评分接匹配协议"`

---

### Task 5: expkit/panel_packets.py——panels 穷尽层包

**Files:**
- Create: `experiments/expkit/panel_packets.py`
- Test: `tests/test_exp_panel_packets.py`

- [ ] **Step 1: 写失败测试**

```python
import json
from pathlib import Path

from experiments.expkit import panel_packets as pp


def test_build_panel_packets(tmp_path):
    # 夹具：segments.jsonl 2 段（同章相邻）+ 源 md + s2-coverage 全 reviewed
    tables = tmp_path / "tables"; tables.mkdir()
    md = tmp_path / "ch.md"
    md.write_text("l1\nl2\nl3\nl4\nl5\nl6\n", encoding="utf-8")
    (tables / "segments.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [
        {"segment_id": "chp-7:a:l1-3", "source_file": str(md), "line_start": 1, "line_end": 3},
        {"segment_id": "chp-7:a:l4-6", "source_file": str(md), "line_start": 4, "line_end": 6},
    ]), encoding="utf-8")
    cov = tmp_path / "cov.csv"
    cov.write_text("chapter,segment_id,disposition\nchp-7,chp-7:a:l1-3,reviewed\n"
                   "chp-7,chp-7:a:l4-6,reviewed\n", encoding="utf-8")
    out = pp.build_panel_packets(tables_dir=tables, coverage_csv=cov,
                                 chapters=["7"], n_segments=2, out_dir=tmp_path / "gold")
    rows = list(__import__("csv").DictReader(
        open(out / "panels-ch7.csv", encoding="utf-8-sig")))
    assert [r["segment_id"] for r in rows] == ["chp-7:a:l1-3", "chp-7:a:l4-6"]
    assert rows[0]["text"] == "l1\nl2\nl3"
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert meta["panels"]["7"]["segments"] == 2 and meta["guide"]
```

- [ ] **Step 2: 确认失败 → Step 3: 实现**：

```python
"""panels 穷尽层包（spec §3/§4.1）：每章 n 个连续 reviewed 段的原文 + 标注指南引用。
仅含原文与指南（packets.py 盲裁边界）；逐项标注行由 preannotate.extract_panels 产出。
段文本按 segments.jsonl 的 line_start/line_end 从 source_file 读（1-based 闭区间）。
"""
GUIDE = "01-domain/taxonomy-registry.md"   # G-ENT 类型边界指南（spec §4.1 裁决依据）
def build_panel_packets(tables_dir, coverage_csv, chapters, n_segments=20, out_dir) -> Path
    # panels.select_panel(coverage_csv, n_segments, chapter=ch)（source_file 相对仓库根时
    # 以 REPO_ROOT 解析）→ 行 [segment_id, chapter, source_file, line_start, line_end, text]
    # 写 panels-ch<ch>.csv + _meta.json（panels: 章→段数；texts_sha256；guide）
    # 段在 segments.jsonl 缺失 → raise（不静默跳段）
```

- [ ] **Step 4: 测试通过 → Step 5: Commit**：`git add experiments/expkit/panel_packets.py tests/test_exp_panel_packets.py && git commit -m "新增panels穷尽层原文包生成"`

---

### Task 6: 预标注装置——审计层填充 + panels 抽取（提示词 + 客户端注入）

**Files:**
- Create: `experiments/configs/preannotate.json`
- Create: `experiments/configs/prompts/preannotate/audit.md`、`extract.md`
- Create: `experiments/expkit/preannotate.py`
- Modify: `experiments/expkit/jsonio.py`（新增 extract_json_object——围栏容忍 + 首对象 brace 匹配，与 scoring/judges.extract_json 同算法但不 import scoring/runners）
- Test: `tests/test_exp_preannotate.py`

- [ ] **Step 1: 写配置与提示词**（要点）：preannotate.json 每层裁决字段合法值枚举（`""` 表自由文本），如 G-REL：

```json
{"G-REL": {"endpoints_ok": ["ok", "wrong"], "predicate_ok": ["ok", "wrong"],
           "direction_ok": ["ok", "wrong"], "corrected_direction": ["", "->", "<-"],
           "qualifiers_ok": ["ok", "wrong", "na"], "evidence_ok": ["ok", "wrong"],
           "verdict": ["accept", "fix", "reject"], "audit_note": [""]},
 "G-ENT": {"type_ok": ["ok", "wrong"], "boundary_verdict": ["merge", "split", "ok"],
           "gold_entity": [""], "corrected_type": ["", "person", "institution", "family",
           "place", "work", "event", "term", "archive", "procedure"], "audit_note": [""]},
 "G-STMT": {"claim_faithful": ["yes", "no", "partial"], "qualifiers_ok": ["ok", "wrong", "na"],
            "span_ok": ["ok", "wrong"], "audit_note": [""]},
 "G-DEC": {"identity_ok": ["ok", "wrong"], "verdict": ["agree", "disagree"],
           "audit_note": [""]},
 "G-FLD": {"value_supported": ["yes", "no"], "origin_correct": ["yes", "no"],
           "audit_note": [""]}}
```

audit.md 占位符 `{LAYER}/{FIELDS}/{ROW_JSON}`，要求输出 `{"values": {字段: 值}}`；extract.md 占位符 `{TEXT}`，要求输出 `{"mentions": [{"text","type","entity_group","span"}], "statements": [{"text","qualifiers","span"}], "relations": [{"subj","predicate","obj","span"}]}`（span 用 `L<start>-L<end>` 段内相对行号）。两文件均含「只依据给出的原文判断」与禁外部知识条款。

- [ ] **Step 2: 写失败测试**

```python
import csv
import json
from pathlib import Path

from experiments.expkit import preannotate as pa


class FakeClient:
    def __init__(self, replies):
        self.replies = list(replies); self.calls = []
    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.calls.append(messages[0]["content"])
        return self.replies.pop(0), {"prompt_tokens": 1, "completion_tokens": 1}
    def cost_row(self, usage, **kw):
        return {"usd": 0.0, "tokens_in": 1, "tokens_out": 1, "calls": 1, **kw}


def test_fill_audit_validates_enums(tmp_path):
    pkt = tmp_path / "G-REL.csv"
    pkt.write_text("relation_id,subject_ku_id,endpoints_ok\nr1,units/x,ok\n", encoding="utf-8")
    good = json.dumps({"values": {"endpoints_ok": "ok", "predicate_ok": "ok",
        "direction_ok": "ok", "corrected_direction": "", "qualifiers_ok": "na",
        "evidence_ok": "ok", "verdict": "accept", "audit_note": ""}})
    bad_then_good = json.dumps({"values": {"endpoints_ok": "MAYBE"}})
    c = FakeClient([bad_then_good, good])   # 第一次非法 → 带错误重试一次
    out = pa.fill_audit(pkt, layer="G-REL", client=c, out_csv=tmp_path / "a.csv")
    rows = list(csv.DictReader(open(out, encoding="utf-8-sig")))
    assert rows[0]["verdict"] == "accept"


def test_extract_panels(tmp_path):
    panel = tmp_path / "p.csv"
    panel.write_text("segment_id,text\nchp-7:a:l1-3,\"Guercino painted for Barberini.\"\n",
                     encoding="utf-8")
    reply = json.dumps({"mentions": [{"text": "Guercino", "type": "person",
        "entity_group": "", "span": "L1-L1"}, {"text": "Barberini", "type": "family",
        "entity_group": "", "span": "L1-L1"}],
        "statements": [{"text": "Guercino painted for Barberini.", "qualifiers": "",
                        "span": "L1-L1"}],
        "relations": [{"subj": "Guercino", "predicate": "commissioned_by",
                       "obj": "Barberini", "span": "L1-L1"}]})
    out = pa.extract_panels(panel, client=FakeClient([reply]), out_dir=tmp_path)
    with open(out / "G-ENT-panels-extracted.csv", encoding="utf-8-sig") as fh:
        dr = csv.DictReader(fh)
        ent = list(dr)
        assert dr.fieldnames == ["segment_id", "mention_text", "mention_type",
                                 "entity_group", "span"]
    assert len(ent) == 2 and ent[0]["segment_id"] == "chp-7:a:l1-3"
    with open(out / "G-REL-panels-extracted.csv", encoding="utf-8-sig") as fh:
        dr2 = csv.DictReader(fh)
        rel = list(dr2)
        assert dr2.fieldnames == ["segment_id", "subj", "predicate", "obj", "span"]
    assert rel[0]["predicate"] == "commissioned_by"
```

- [ ] **Step 3: 实现**：

```python
"""合成金标预标注（spec §4.2 合成阶段）：双模型独立跑 = 同一函数以
gold_synth_a / gold_synth_b 两角色各调一次，输出分目录（gold/preanno/<role>/）。
- fill_audit：审计层裁决包逐行填充；输出经 preannotate.json 枚举校验，
  非法值带错误反馈重试一次，仍非法该行裁决列留空并计 invalid（不中断整轮）；
- extract_panels：panels 包逐段抽取，三份 CSV 列名钉死（Task 7 diff_panels
  消费同一 schema）：G-ENT=[segment_id,mention_text,mention_type,entity_group,
  span]；G-STMT=[segment_id,text,qualifiers,span]；
  G-REL=[segment_id,subj,predicate,obj,span]。
  段内 span 越界（超段行数）按空串处理并计数。
成本行写 out 同目录 cost.jsonl（system="preanno"）。
JSON 解析：expkit/jsonio.py 现只有 extract_json_array（对象输入会 raise），
对象解析在 runners/common.py 而 expkit 不得反向 import runners——本任务在
expkit/jsonio.py 新增 extract_json_object（围栏容忍 + 首对象 brace 匹配，
与 scoring/judges.extract_json 同算法；不 import runners）。
"""
def fill_audit(packet_csv, layer, client, out_csv, retries=1) -> Path
def extract_panels(panel_csv, client, out_dir, retries=1) -> Path
def _ask_json(client, prompt, retries) -> dict   # jsonio.extract_json_object + 重试
```

- [ ] **Step 4: 测试通过 → Step 5: Commit**：`git add experiments/configs/preannotate.json experiments/configs/prompts/preannotate experiments/expkit/preannotate.py experiments/expkit/jsonio.py tests/test_exp_preannotate.py && git commit -m "新增双模型预标注装置与字段枚举校验"`

---

### Task 7: expkit/synthdiff.py——一致/分歧 + v0 草稿 + 分歧优先队列

**Files:**
- Create: `experiments/expkit/synthdiff.py`
- Test: `tests/test_exp_synthdiff.py`

- [ ] **Step 1: 写失败测试**

```python
import csv
import json
from pathlib import Path

from experiments.expkit import synthdiff as sd


def test_diff_audit_merged_and_disputes(tmp_path):
    for tag, verdict in (("a", "accept"), ("b", "reject")):
        (tmp_path / f"{tag}.csv").write_text(
            "relation_id,predicate,verdict,audit_note\nr1,cites,accept,x\n"
            f"r2,taught_by,{verdict},y\n", encoding="utf-8")
    res = sd.diff_audit(tmp_path / "a.csv", tmp_path / "b.csv", key="relation_id",
                        fields=["verdict", "audit_note"], layer="G-REL",
                        out_dir=tmp_path)
    assert res["agreed"] == 1 and res["disputed"] == 1
    merged = list(csv.DictReader(open(tmp_path / "merged-G-REL.csv", encoding="utf-8-sig")))
    d1 = next(r for r in merged if r["relation_id"] == "r1")
    d2 = next(r for r in merged if r["relation_id"] == "r2")
    assert d1["verdict"] == "accept" and d1["disagree_fields"] == ""
    assert d2["verdict"] == "" and "verdict" in d2["disagree_fields"]
    dq = list(csv.DictReader(open(tmp_path / "disputes-G-REL.csv", encoding="utf-8-sig")))
    assert dq[0]["relation_id"] == "r2"


def test_diff_panels_normalized_keys(tmp_path):
    def mk(tag, names):
        d = tmp_path / tag; d.mkdir()
        (d / "G-ENT-panels-extracted.csv").write_text(
            "segment_id,mention_text,mention_type,entity_group,span\n" + "".join(
                f"s1,{n},term,,L1-L1\n" for n in names), encoding="utf-8")
    mk("a", ["Guercino", "Barberini"])
    mk("b", ["guercino ", "Albani"])
    res = sd.diff_panels(tmp_path / "a", tmp_path / "b", out_dir=tmp_path)
    g = res["G-ENT"]
    assert g["agreed"] == 1 and g["only_a"] == 1 and g["only_b"] == 1
```

- [ ] **Step 2: 确认失败 → Step 3: 实现**：

```python
"""双模型预标注对齐（spec §4.2）：分歧项标记，优先人工裁决。
- diff_audit：审计层按行键逐字段比对；merged-<layer>.csv（一致项填值，
  分歧项裁决列留空 + disagree_fields；v0 评分只吃一致项，分歧计数披露）+
  disputes-<layer>.csv（分歧优先队列：key/differing_fields/a/b 原值）。
- diff_panels：panels 抽取按规范化键比对——G-ENT=NFKC casefold mention_text；
  G-STMT=规范化 text；G-REL=(规范化 subj, predicate, 规范化 obj)。
  交集=agreed，单侧独有=only_a/only_b（进 disputes-panels-<layer>.csv）。
返回计数 dict；disagreement_rate = disputed / (agreed + disputed)。
"""
def diff_audit(a_csv, b_csv, key, fields, layer, out_dir) -> dict
def diff_panels(a_dir, b_dir, out_dir) -> dict[str, dict]
def _norm(s) -> str   # NFKC + casefold + strip
```

- [ ] **Step 4: 测试通过 → Step 5: Commit**：`git add experiments/expkit/synthdiff.py tests/test_exp_synthdiff.py && git commit -m "新增双模型对齐分歧队列与v0一致项草稿"`

---

### Task 8: expkit/calibpack.py——裁判校准包构建（50 条前置裁决候选）

**Files:**
- Create: `experiments/expkit/calibpack.py`
- Test: `tests/test_exp_calibpack.py`

- [ ] **Step 1: 写失败测试**

```python
import csv
import json
from pathlib import Path

from experiments.expkit import calibpack as cp


def test_build_pack_quotas_and_schema(tmp_path):
    merged = tmp_path / "merged-G-REL.csv"
    merged.write_text("relation_id,subject_ku_id,predicate,object_ku_id,source_file,"
                      "source_span,verdict,disagree_fields\n" + "".join(
        f"r{i},units/a,cites,units/b,02-sources/02-Markdown/01_CHP-1.md,"
        f"lines 68–70,accept,\n" for i in range(8)), encoding="utf-8")
    stmt = tmp_path / "merged-G-STMT.csv"
    stmt.write_text("statement_id,original_quote,qualifiers,claim_faithful,"
                    "disagree_fields\n" + "".join(
        f"s{i},某断言原文,time=约1665年,yes,\n" for i in range(6)), encoding="utf-8")
    qa = tmp_path / "qa.jsonl"
    qa.write_text("".join(json.dumps({"question_id": f"q{i}", "qtype": "multi",
        "question": "Q", "gold_answer": "G", "gold_aliases": []}) + "\n"
        for i in range(5)), encoding="utf-8")
    out = cp.build_pack(merged_dir=tmp_path, qa=qa, out=tmp_path / "pack.jsonl",
                        quotas={"evidence_support": 4, "qualifier_preservation": 3,
                                "geval_multi": 3})
    rows = [json.loads(x) for x in open(out, encoding="utf-8")]
    assert len(rows) == 10
    assert all(r["item_id"] and r["human_verdict"] == {"score": None, "note": ""}
               for r in rows)   # schema 与 judge_calibration 消费口径一致（item_id 必填）
    from collections import Counter
    assert Counter(r["metric_type"] for r in rows) == {
        "evidence_support": 4, "qualifier_preservation": 3, "geval_multi": 3}
    assert all(r["human_verdict"] == {"score": None, "note": ""} for r in rows)
    ev = next(r for r in rows if r["metric_type"] == "evidence_support")
    assert "cites" in ev["payload"]["fact"] and ev["payload"]["span_text"] == ""
```

- [ ] **Step 2: 确认失败 → Step 3: 实现**：

```python
"""裁判校准包构建（spec §7.3/§4.2）：自双模型一致项抽 ~50 条前置裁决候选。
human_verdict 留空（score=None）——由用户前置裁决填 0/1 后喂
scoring.judge_calibration（0c 真实用，本装置只产候选与校验 schema）。
适配器：
- evidence_support ← merged-G-REL 一致且 verdict=accept 行：
  fact=f"{subj} {pred} {obj}"、span_text 默认 ""（真实包生成时传 resolver 填）；
- qualifier_preservation ← merged-G-STMT qualifiers 非空行：
  answer=original_quote、qualifiers=split("；")；
- geval_multi ← qa.jsonl qtype=multi 行：question/gold_answer/actual_output=gold_answer
  （装置自评用；真实包 0c 时换系统答案）；
- citation_validity ← merged-G-STMT span 可解析行：answer=original_quote、
  citations=[{n:1, source_file, source_span}]（同文件内逐行）。
配额缺省 evidence 20 / qualifier 10 / citation 10 / geval 10 = 50；不足如实缩，
meta 记 requested/actual。每行 schema = judge_calibration 消费口径：
{"item_id"（必填、层内唯一）, "metric_type", "payload", "human_verdict":
{"score": None, "note": ""}}——与 tests/fixtures/calibration-pack-example.jsonl 同构。
"""
def build_pack(merged_dir, qa, out, quotas=None, resolver=None) -> Path
```

- [ ] **Step 4: 测试通过 → Step 5: Commit**：`git add experiments/expkit/calibpack.py tests/test_exp_calibpack.py && git commit -m "新增裁判校准包构建与分层配额"`

---

### Task 9: metrics.score_relations 同端点对拆键（悬置决策②落地）

**Files:**
- Modify: `experiments/expkit/metrics.py:48-84`
- Modify: `experiments/ANALYSIS-PLAN.md`（悬置条目改判）
- Test: `tests/test_exp_metrics_relations.py`（追加新用例 + **更新既有守卫用例** `test_duplicate_gold_endpoint_guard_and_unmapped_fn`：同端点对异谓词不再 raise，改为断言两条均可计分；同端点对异方向同样不 raise）

- [ ] **Step 1: 追加失败测试**

```python
def test_score_relations_predicate_split_key():
    from experiments.expkit import metrics
    g2s = {"g1": "s1", "g2": "s2"}
    gold = [{"id": "a", "subj": "g1", "obj": "g2", "pred": "cites", "dir": "->"},
            {"id": "b", "subj": "g1", "obj": "g2", "pred": "taught_by", "dir": "->"},
            {"id": "c", "subj": "g1", "obj": "g2", "pred": "cites", "dir": "->"}]  # 精确三元组重复
    sysr = [{"id": "x", "subj": "s1", "obj": "s2", "pred": "cites", "dir": "->"},
            {"id": "y", "subj": "s1", "obj": "s2", "pred": "taught_by", "dir": "->"},
            {"id": "z", "subj": "s1", "obj": "s2", "pred": "cites", "dir": "->"}]  # 重复三元组
    r = metrics.score_relations(gold, sysr, g2s)
    assert r["strict"]["tp"] == 2          # cites+taught_by 各一；z 不重复计 TP
    assert r["gold_triple_merged"] == 1    # 金标精确三元组重复合并披露
    assert r["lenient"]["tp"] >= 2


def test_score_relations_no_more_duplicate_guard_raise():
    from experiments.expkit import metrics
    gold = [{"id": "a", "subj": "g", "obj": "h", "pred": "cites", "dir": "->"},
            {"id": "b", "subj": "g", "obj": "h", "pred": "cites", "dir": "<-"}]
    metrics.score_relations(gold, [], {})  # 同端点对异方向不 raise（旧守卫会炸）
```

- [ ] **Step 2: 确认失败 → Step 3: 实现**：score_relations 重写：

```python
"""严格级键=(端点对, 谓词)：金标侧按键去重（重复组合并、计数入
gold_triple_merged 披露）；系统侧逐行消费未占键 → strict_tp，重复系统
三元组不重复计 TP（余者落入 fp）。宽松级=端点对+方向+相容谓词，贪婪
一对一消费（每条金标至多配一次）。方向仍两级都不计 TP。"""
```

同 docstring 更新；ANALYSIS-PLAN 悬置②条目改为已决（键加谓词维度；残余精确三元组合并披露；2026-11-06 计划 4 落地）。

- [ ] **Step 4: `python -m pytest tests/test_exp_metrics_relations.py tests/test_exp_metrics_entities.py tests/test_exp_rule_layer_cli.py -v` 全过（既有守卫用例按 Files 所述同步更新；其余 metrics/rule_layer 用例不应受影响）**
- [ ] **Step 5: Commit**：`git add experiments/expkit/metrics.py tests/test_exp_metrics_relations.py experiments/ANALYSIS-PLAN.md && git commit -m "关系评分同端点对拆键加谓词维度并披露合并计数"`

---

### Task 10: rule_layer grounded 精化（悬置决策①落地）

**Files:**
- Modify: `experiments/scoring/rule_layer.py`
- Test: `tests/test_exp_rule_layer_cli.py`（追加；该文件既有辅助 `_write_run`/`_write_gold` 为 CLI 子进程风格且内容固定，本用例**新写**单元式辅助——gold dict 形状参照 rule_layer.main 组装：`{"entities": {id: row}, "relations": [...], "matches": [...]}`，run 目录直接写 entities/relations/cost.jsonl）

- [ ] **Step 1: 追加失败测试**

```python
def test_grounded_refine(tmp_path):
    # ghost 实体名不见于章文本：refined 口径计幻觉端点；raw 口径仍 0
    run = _mk_unit_run(tmp_path, entities=[("units/ghost", "不存在的名字", "person")],
                       relations=[("r1", "units/ghost", "units/real", "cites")])
    texts = ["某真实人物在罗马活动。"]
    res = rule_layer.score_run(run, _unit_gold("units/real"), grounded_texts=texts)
    assert res["hallucinated_endpoints"]["rate"] == 0.0
    assert res["hallucinated_endpoints_refined"]["rate"] == 1.0
```

（`_mk_unit_run`/`_unit_gold` 为本用例新写的单元式辅助，签名如上。）

- [ ] **Step 2: 确认失败 → Step 3: 实现**：

```python
# score_run(..., grounded_texts: list[str] | None = None)
# refined 口径（ANALYSIS-PLAN 悬置①已决，2026-11-06）：grounded = 金标实体 ∪
# {系统实体：confirmed 匹配金标 或 name.casefold() 见于章文本 corpus.casefold()}
# 关系端点不在 refined grounded 集 → 幻觉端点（B0 幽灵实体由此入分母）；
# raw 口径保留同报（gold∪自声明），两行并读。CLI：--grounded-refine（需
# --sources，章文本 = manifest 第 7/15 章 md 全文）。
```

ANALYSIS-PLAN 悬置①条目改判（精化=匹配金标或名称见于章节文本；新旧双报）。

- [ ] **Step 4: 测试通过 → Step 5: Commit**：`git add experiments/scoring/rule_layer.py tests/test_exp_rule_layer_cli.py experiments/ANALYSIS-PLAN.md && git commit -m "幻觉端点grounded精化口径落地双报"`

---

### Task 11: expkit/phase0.py + phase0-manifest.json——0b/0c 完备性检查器

**Files:**
- Create: `experiments/configs/phase0-manifest.json`
- Create: `experiments/expkit/phase0.py`
- Test: `tests/test_exp_phase0.py`

- [ ] **Step 1: 写失败测试**

```python
import json
from pathlib import Path

from experiments.expkit import phase0


def test_check_0b_missing_reported(tmp_path):
    runs = tmp_path / "runs"; runs.mkdir()
    (runs / "B0").mkdir(); (runs / "B0" / "r1").mkdir()
    (runs / "B0" / "r1" / "entities.csv").write_text("entity_id\n", encoding="utf-8")
    res = phase0.check("0b", runs_root=runs, scores_root=tmp_path / "scores",
                       indexes_root=tmp_path / "idx", gold_root=tmp_path / "gold")
    assert res["ok"] is False
    assert any("B0" in m and "r2" in m for m in res["missing"])   # B0 需 3 轮
    assert any("E4" in m for m in res["missing"])


def _mk_run(d, system):                # 最小可过 runpack.validate 的 run 目录
    d.mkdir(parents=True)
    (d / "entities.csv").write_text("entity_id\n", encoding="utf-8")
    (d / "relations.csv").write_text(
        "relation_id,subject_id,object_id\n", encoding="utf-8")
    (d / "cost.jsonl").write_text(json.dumps(
        {"system": system, "stage": "x", "tokens_in": 1, "tokens_out": 1,
         "calls": 1, "usd": 0.1, "seconds": 1}) + "\n", encoding="utf-8")


def _full_0b_tree(root):
    """按 phase0-manifest.json 枚举造满 0b 全目录**与 0c scores 清单**（四族
    scores 产物逐项全建；0b 侧系统/轮次/E4/QA/索引/gold 亦逐项全建）。与
    manifest 一一对应：两侧任一缺项本测试即红——执行者不得私下裁 manifest
    清单来救绿。轮次矩阵=spec §5.1/§5.2：B0/B1/S-Full ×3、B2/B3 与三消融
    ×1；run_id 以首段 r<N> 计轮（协议 r<N>-<date> 兼容）。"""
    root = Path(root)
    for sys_, rounds in {"B0": 3, "B1": 3, "S-Full": 3, "B2": 1, "B3": 1,
                         "S-S3": 1, "S-NoEvidence": 1, "S-ContextRules": 1}.items():
        for i in range(1, rounds + 1):
            _mk_run(root / "runs" / sys_ / f"r{i}", sys_)
    for grp, rounds in (("repeat", 3), ("crossmodel", 1)):  # repeat ×3=用户决定
        for i in range(1, rounds + 1):
            d = root / "runs" / "E4" / grp / f"r{i}"
            d.mkdir(parents=True)
            for name in ("mentions", "statements", "identity-groups",
                         "relation-candidates"):
                (d / f"{name}.csv").write_text("id\n", encoding="utf-8")
    for tv in ("reflow-v1", "reflow-v2", "headers-v1", "headers-v2",
               "footnotes-v1", "footnotes-v2"):  # perturb：agent 布局
        _mk_run(root / "runs" / "E4" / "perturb" / tv, "E4-perturb")
    qa_roles = {"C1": "answer_closed", "C2": "answer_open", "C3": "answer_open",
                "C4": "answer_open", "C5": "answer_open", "C6": "answer_open"}
    for cond, role in qa_roles.items():        # qa_answer 真实布局 <COND>/<role>/<run_id>
        d = root / "runs" / "qa" / cond / role / "r1"
        d.mkdir(parents=True)
        (d / "answers.csv").write_text("qid\n", encoding="utf-8")
    idx = root / "idx"
    idx.mkdir(parents=True)
    for name in ("book.npz", "kb.npz"):
        (idx / name).write_bytes(b"")
    for layer in ("G-ENT", "G-STMT", "G-REL", "G-DEC", "G-FLD"):
        d = root / "gold" / "packets"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{layer}.csv").write_text("id\n", encoding="utf-8")
    for ch in (7, 15):
        d = root / "gold" / "panels"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"panels-ch{ch}.csv").write_text("segment_id\n", encoding="utf-8")
    # —— 0c scores 清单（四族真实产物路径，逐项全建）——
    v0 = root / "scores" / "v0"
    v0.mkdir(parents=True)
    (v0 / "e1").mkdir()
    (v0 / "e1" / "rule_layer.json").write_text("{}", encoding="utf-8")
    (v0 / "e1" / "evidence-support.csv").write_text("system\n", encoding="utf-8")
    for cond in qa_roles:
        (v0 / "e3" / "judge" / cond).mkdir(parents=True)
        (v0 / "e3" / "judge" / cond / "summary.json").write_text(
            "{}", encoding="utf-8")
    for judge in ("judge_a", "judge_b"):
        (v0 / "calibration" / judge).mkdir(parents=True)
        (v0 / "calibration" / judge / "agreement.json").write_text(
            "{}", encoding="utf-8")
    return root


def test_check_0c_and_all_present(tmp_path):
    runs = _full_0b_tree(tmp_path)
    res = phase0.check("0b", runs_root=runs / "runs", scores_root=runs / "scores",
                       indexes_root=runs / "idx", gold_root=runs / "gold")
    assert res["ok"] is True and not res["missing"]
    res2 = phase0.check("0c", runs_root=runs / "runs", scores_root=runs / "scores",
                        indexes_root=runs / "idx", gold_root=runs / "gold")
    assert res2["ok"] is True and not res2["missing"]
```

- [ ] **Step 2: 确认失败 → Step 3: 实现**：

manifest（0b 系统×轮次——**B0/B1/S-Full ×3、B2/B3 与三消融 ×1**（spec §5.1/§5.2），run_id 以首段 r<N> 计轮；E4 三组——repeat r1–r3（×3=用户决定，门槛硬编码）与 crossmodel r1 四集 CSV、perturb 六目录（3 变换 ×2 版本，agent 布局）；C1–C6 run 目录（qa_answer 布局 `<COND>/<role>/<run_id>/answers.csv`，存在性检查）；索引 book.npz/kb.npz；gold packets 五层（packets/<层>.csv）+ panels 两章（panels/panels-ch7|15.csv）；0c scores 必备文件清单**指向各评分器真实产物路径**——v0 下 e1/rule_layer.json、e1/evidence-support.csv、e3/judge/<COND>/summary.json、calibration/<judge>/agreement.json，与 `_full_0b_tree` 夹具逐项对应）；`check(phase, ...)` 存在性检查为主，**仅 S/B 系 run 目录走 runpack.validate**（validate 报错按 missing 计）；C1–C6 与 E4 目录只验 answers.csv/四集 CSV 存在（runpack 对 qa 目录会误报：无 entities.csv、cost system=条件名≠父目录名）；输出 {"ok", "missing", "present_count"}；CLI `--phase 0b|0c --runs --scores --indexes --gold`，退出码非 0 当 ok=False（0b 编排门槛用）。

- [ ] **Step 4: 测试通过 → Step 5: Commit**：`git add experiments/configs/phase0-manifest.json experiments/expkit/phase0.py tests/test_exp_phase0.py && git commit -m "新增phase0完备性检查器与期待清单"`

---

### Task 12: RUNBOOK-0b.md / RUNBOOK-0c.md——真实执行手册

**Files:**
- Create: `experiments/runners/RUNBOOK-0b.md`
- Create: `experiments/runners/RUNBOOK-0c.md`

- [ ] **Step 1: 写 RUNBOOK-0b**（章节）：
  1. 前置：用户切换 models.json roles 为终评目标矩阵（裁判异源、e4_cross 异源）并重冻结 fill_at_freeze；main 打 `exp-v1.0` tag；`cli_freeze` 复验 manifest。
  2. 金标合成链（deepseek→真实双模型）：`build_packets`（已有）→ `panel_packets` → `preannotate` ×（gold_synth_a/b 两角色、五审计层+两章 panels）→ `synthdiff` → `calibpack`（50 条候选交用户前置裁决填 human_verdict）。
  3. 索引：全书 book.npz（`retrieval --mode book`）+ exp-v1.0 快照 kb.npz；B2/B3 全章索引（`b2_graphrag`/`b3_lightrag --chapter 7/15`）。
  4. E1：B0/B1 ×3（`--run-id r1..r3-<date>`）；S 系代理运行按 agent-runs 协议（S-Full ×3、三消融 ×1）；B2/B3 各 1。
  5. E3：`qa_gen --tables <exp-v1.0 快照>`（一次生成）；C1–C6 逐条件 `qa_answer`（answer_closed/open 按 README）。
  6. E4：repeat ×3 / perturb 6 / crossmodel ×1 按 e4-runs 协议；`stability` 评分。
  7. 收口：`phase0 --phase 0b` 全绿 → runs/ 冻结（此后不重跑）；成本台账汇总（QA/裁判/构建三口径分列）。
- [ ] **Step 2: 写 RUNBOOK-0c**：goldadapt v0（一致项；分歧项排除并计 disagreement_rate）；匹配机器半边（matches 草稿 confirmed 预置 true + 「待人工」日志，1b 复核）；rule_layer（--sources + --grounded-refine）；judge_layer E3 ×C1–C6；score_e1（S 系）+ 谓词映射（B2/B3）；judge_calibration（真实 50 条包）；reportgen 草表；`phase0 --phase 0c` 全绿。附「本阶段数字不进论文」横幅。
- [ ] **Step 3: Commit**：`git add experiments/runners/RUNBOOK-0b.md experiments/runners/RUNBOOK-0c.md && git commit -m "新增phase0b0c真实执行runbook"`

---

### Task 13: reportgen 扩展——E3/E4 草表渲染

**Files:**
- Modify: `experiments/expkit/reportgen.py`
- Create: `tests/test_exp_reportgen.py`（reportgen 此前无独立测试文件）

- [ ] **Step 1: 写失败测试**

```python
def test_render_e3_and_e4():
    from experiments.expkit import reportgen as rg
    judge = {"C3": {"geval_multi": {"n": 35, "mean": 0.8}, "skipped": {"faithfulness": 0}}}
    # rule_summary 键与 qa_rule.score_rows 真实产出对齐（single: n/correct/rate/wilson95）
    md = rg.render_e3(judge_summary=judge, rule_summary={"C3": {"single": {"rate": 0.7}}})
    assert "| C3 | geval_multi | 0.8 | 35 |" in md or ("C3" in md and "geval_multi" in md)
    assert "0.7" in md
    stab = {"mentions.csv": {"mean": 0.9, "min": 0.85}, "cost": {"mean": 1.2, "std": 0.1}}
    md2 = rg.render_e4(stab)
    assert "mentions.csv" in md2 and "0.9" in md2
```

- [ ] **Step 2: 确认失败 → Step 3: 实现**：`render_e3(judge_summary, rule_summary)`（条件×指标 mean/n 表 + skipped 注）、`render_e4(stability)`（artifact mean/min + cost mean/std 表），纯 markdown 拼装。
- [ ] **Step 4: 测试通过 → Step 5: Commit**：`git add experiments/expkit/reportgen.py tests/test_exp_reportgen.py && git commit -m "报告生成器扩展E3E4草表渲染"`

---

### Task 14: 预标注真实 API 小冒烟（可选，密钥缺失 SKIP）

**Files:**
- Create: `experiments/runners/smoke-phase0.md`

- [ ] **Step 1: 冒烟**（≤¥1；gold_synth_a 一角色）：`fill_audit` 真实跑 gold/packets/G-REL.csv 前 2 行；`extract_panels` 真实跑第 7 章夹具段 1 段（面板包先以小 n_segments 干跑生成）；驱动脚本 `experiments/.work/smoke/run_phase0_smoke.py`（不入库）。记录：调用数、tokens、usd、枚举校验通过率、span 越界计数、异常（如实，修复另开任务）。
- [ ] **Step 2: Commit**：`git add experiments/runners/smoke-phase0.md && git commit -m "新增预标注真实API小冒烟记录"`

---

### Task 15: 全量回归与收尾

- [ ] **Step 1: `python -m pytest tests/test_exp_*.py -q` 全过（193 基线 + 约 25–35 新增 ≈ 220 上下）；`python -m pytest -q` 全量（main 预存 1 失败不计）**
- [ ] **Step 2: README 用法段补**：perturb/stability/panel_packets/preannotate/synthdiff/calibpack/phase0 命令 + RUNBOOK 指引 + E4 协议引用 + 三占位角色说明。
- [ ] **Step 3: ANALYSIS-PLAN 填充**：E4 指标族（四集 Jaccard、成本波动、扰动不变性口径=confirmed 匹配占比+映射后关系 Jaccard、跨模型分歧画像；稳定≠正确）；v0 合成口径（一致项为分母、分歧项排除并披露 disagreement_rate、matches 待人工预置）；悬置两条落判记录已在 Task 9/10 就位，复核措辞。
- [ ] **Step 4: spec §13 回写两行**：①计划 4 范围=装置+干跑（2026-11-06 用户确认），真实 0b/0c 待目标模型切换后启动（0b 一次冻结红线）；②E4 跨模型 e4_cross 占位 deepseek、真实异源模型 0b 冻结时定；若实现中对 spec §9 口径有细化（如扰动不变性分母）一并回写。
- [ ] **Step 5: Commit**：`git add experiments/README.md experiments/ANALYSIS-PLAN.md docs/superpowers/specs/2026-10-30-kb-evaluation-design.md && git commit -m "补充E4与合成金标用法说明并完成计划4收尾"`

---

## 与 spec 及上批计划的接线对应

| 来源 | 本计划落地 |
|---|---|
| spec §9 E4 | Task 2（扰动）+ Task 3/4（稳定性评分）+ e4-runs 协议 + e4_cross 角色 |
| spec §4.2 合成阶段 | Task 5（panels 包）+ Task 6（双模型预标注）+ Task 7（分歧队列）+ Task 8（校准包候选） |
| spec §1 0b/0c | Task 11（完备性检查）+ Task 12（runbook）；真实执行待模型切换 |
| 计划 3 备注④ 悬置决策 | Task 9（拆键）+ Task 10（grounded 精化）+ ANALYSIS-PLAN 改判 |
| 计划 1 packets 挂账「panels 层计划 4 生成」 | Task 5 |
| 计划 3 备注①②③⑥ | RUNBOOK-0b（题集一次生成、索引路径、成本三口径分列） |

## 交 Phase 0b 真实执行的门槛（非本计划范围）

1. 用户切换 models.json roles 为终评矩阵（judge 异源含 GPT、gold_synth 双模型异源、e4_cross 异源、answer 角色）并重冻结 fill_at_freeze；
2. main 打 `exp-v1.0` tag + cli_freeze 复验；
3. 按 RUNBOOK-0b 逐步执行，phase0 --phase 0b 全绿后 runs/ 冻结；0c 按 RUNBOOK-0c（数字不进论文）。
