# 抽取金标候选生成（第一期）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 按设计说明第 4.1–4.4、4.8、4.9 节实现抽取金标的候选生成：两个模型分两步（先抽实体提及、再抽断言）预先标注，程序归并出每个页块一份自包含的候选 JSON、按句分组的可读稿、跨页实体清单与汇总，并能一步导出 UIMA CAS。

**Architecture:** 新代码全部放在子包 `experiments/expkit/synth/candidates/`，与旧的草稿链（`synth/preannotate.py`、`synth/diff.py`、`synth/deriver.py`）并存且互不依赖——第一期不删旧链路，新代码不 import 旧链路的函数（设计说明第 7 节）。调模型的两个步骤各自把每页的原始输出落盘、可断点续跑；候选生成只读原始输出、不调模型，所以同一份原始输出重复生成时编号不变。`cli_synth.py` 增加四个子命令：`extract-entities`、`extract-statements`、`candidates`、`export-cas`。手写的 JSON 括号扫描换成 `json_repair`，结构校验用 `pydantic`。

**Tech Stack:** Python 3.12；`json-repair`（本机已装 0.64.9）、`pydantic` 2（已装 2.14.3）、`dkpro-cassis` 0.12.0（待装；接口已在一次性环境里实测）；pytest。

**Spec:** `docs/superpowers/specs/2026-12-05-gold-candidates-and-passage-adjudication-design.md`（第 1–3 节的原则与约束，4.2–4.4、4.8、4.9 的设计，第 6 节验收第 1–3 条）。第一期不做：审定记录与 `build-gold`、两张 JSONL 金标、评分与出题侧改读、池化、旧产物清理与重生成。

## Global Constraints

- 不提交、不推送、不建分支或 worktree：改完留在工作区，提交等用户明确要求（根目录 AGENTS.md）。本计划没有提交步骤。
- 中文说明，段落不硬换行，术语首次出现随文解释（设计说明第 2 节）。
- 偏移一律按字符计数（Python 的码点下标），左闭右开。
- 页块共 32 个（第 7 章 20 个、第 15 章 12 个），来自 `experiments/data/windows/windows-ch{章}.csv`，列为 `segment_id, chapter, source_file, line_start, line_end, text`。页块编号 `c{章}-{序号:02d}`，序号是窗口表的行序（从 1 起）；例如第 7 章第 10 行 `chp-7:07_CHP-7:l209-231` 是 `c7-10`。
- 实体类型只用 `experiments/expkit/entity_types.MENTION_TYPE_ALLOWED`（九类加 `other`）。
- 限定的键只有六个：`time`、`role`、`scope`、`polarity`、`modality`、`attribution`。模型写了 `polarity: affirmed` 或 `modality: stated` 等于没写，落盘时不留。
- 编号：句 `{页块}:s{n}`、实体 `{页块}:e{n}`、提及 `{页块}:m{n}`、候选断言 `{页块}:{nnn}`。原始输出不变时重新生成，编号必须不变。
- 不悄悄选一个模型的值，不悄悄丢掉一条候选；校验重试用尽仍不过的记入 `manifest.json`。
- 测试不得触达真实模型或裁判（仓库里的测试没有总闸）。
- 新命令的调模型参数：`--roles` 缺省 `annot_a,annot_b`，`--retries` 缺省 2，`--concurrency` 缺省 5。
- 落盘位置：原始输出 `experiments/data/drafting/raw/<角色>/<步骤>/ch<章>/<序号:02d>.json`（步骤是 `entities` 或 `statements`）；候选 `experiments/data/drafting/candidates/`。
- 仓库守则 `experiments/AGENTS.md` 四条照办，尤其是「单一终态实现」：新模块里不留转发壳、兼容分支和重复清单。

## Review Focus

这是设计说明隐含、但各任务的常规测试最可能漏掉的五种输入。每条在负责它的任务里都有对应的测试。

1. 同一种写法在页内多处出现，而 `context` 恰好匹配其中不止一处（Task 4 `test_context_matching_several_places_assigns_in_listing_order`）。
2. 提及文字带行尾连字符或弯引号（`altar-\npieces`、`Lotti’s`）（Task 4 `test_typography_differences_are_tolerated`）。
3. 模型把 `kind` 写成 `attribute`，宾语却长得像实体编号 `e18`（Task 8 `test_check_statements_reports_every_bad_field`）。
4. 模型输出混有围栏、前后杂讯、尾逗号、单引号，或两个对象并列被修成一个数组（Task 1 `test_load_object_repairs_common_model_output`、`test_load_object_rejects_non_object`）。
5. 导出 CAS 时正文含基本平面之外的字符（偏移要是 UTF-16 码元数），特征名不能叫 `type`（Task 12 `test_offsets_are_utf16_units_for_non_bmp_text`、`test_typesystem_has_no_reserved_feature_name`）。

## 任务总览

| 任务 | 内容 | 依赖 |
|---|---|---|
| 1 | 依赖与解析换库 | — |
| 2 | 模型输出的结构（pydantic） | 1 |
| 3 | 分句 | — |
| 4 | 接地：`find_all_offsets`、`locate_mentions`；测试夹具 | 3 |
| 5 | 名称归一与专有名词判断 | — |
| 6 | 页内实体归并 | 4, 5 |
| 7 | 跨页簇与实体清单 | 6 |
| 8 | 断言的清单、校验与候选合并 | 6 |
| 9 | 候选文件、可读稿与汇总 | 7, 8 |
| 10 | 两个抽取步骤（调模型）与提示词 | 2, 4, 6, 8 |
| 11 | 角色改名 `annot_a` / `annot_b` | — |
| 12 | CAS 导出 | 9 |
| 13 | 命令行接线 | 9, 10, 11, 12 |
| 14 | 在 32 个真实页块上实跑并报告（要花钱，需用户点头） | 12 |
| 15 | 导入 INCEpTION 人工核对一次 | 13, 14 |

测试一律从仓库根运行：`.venv/Scripts/python.exe -m pytest tests/<文件> -q`。`tests/` 没有 `__init__.py`，测试文件里直接 `from candidate_fixture import …` 取共用夹具。

---

### Task 1：依赖与解析换库

**Files:**
- Modify: `pyproject.toml`（`[project.optional-dependencies]`）
- Modify: `experiments/expkit/runtime/jsonio.py`
- Modify: `experiments/expkit/runtime/batch.py:55-56`
- Modify: `experiments/expkit/match/matching.py:475`
- Modify: `experiments/scoring/judges.py:26-29`
- Modify: `experiments/expkit/runtime/agy_cli.py:155-159`
- Modify: `experiments/runners/common.py:219-277`
- Test: `tests/test_exp_jsonio.py`（重写）

**Interfaces:**
- Produces: `jsonio.loads(text: str) -> object`（`json_repair` 解析，不抛错；没有 JSON 时返回空字符串）；`jsonio.load_object(text: str) -> dict`（解析结果不是对象就抛 `ValueError`）；`jsonio.load_array(text: str) -> list`（不是数组就抛 `ValueError`）。`Timer` 不变。`extract_json_object`、`extract_json_array` 删除。
- Produces: `runners.common.require_list` 多一条规则——元素不是对象的，抛 `ValueError` 并点出是第几个。

- [ ] **Step 1: 重写失败的测试**

```python
import pytest

from experiments.expkit.runtime import jsonio


def test_load_object_repairs_common_model_output():
    assert jsonio.load_object('```json\n{"a": "he said {hi}"}\n```') == {"a": "he said {hi}"}
    assert jsonio.load_object('{"q": "a } b", "n": 1}') == {"q": "a } b", "n": 1}
    assert jsonio.load_object('{"mentions": [{"text": "Pietro Tacca", "type": "pers') == {
        "mentions": [{"text": "Pietro Tacca", "type": "pers"}]}
    assert jsonio.load_object("{'a': 'x', 'b': [1,2,],}") == {"a": "x", "b": [1, 2]}
    assert jsonio.load_object('结果如下：{"entities": [{"name": "Rubens"}], "relations": []} 完') == {
        "entities": [{"name": "Rubens"}], "relations": []}


def test_load_object_rejects_non_object():
    for bad in ("没有 JSON", "", '[{"a": 1}]', '{"a": 1}\n{"b": 2}'):
        with pytest.raises(ValueError):
            jsonio.load_object(bad)


def test_load_array_and_rejects_non_array():
    assert jsonio.load_array('```json\n[{"a": 1}]\n```') == [{"a": 1}]
    assert jsonio.load_array('前言 [{"gold_id": "g1"}] 后缀') == [{"gold_id": "g1"}]
    for bad in ("没有数组", "", '{"a": 1}'):
        with pytest.raises(ValueError):
            jsonio.load_array(bad)


def test_loads_never_raises():
    assert jsonio.loads("没有 JSON") == ""
    assert jsonio.loads("[1, 2]") == [1, 2]


def test_timer_records_seconds():
    with jsonio.Timer() as t:
        pass
    assert t.seconds >= 0.0


def test_require_list_rejects_non_object_elements():
    from experiments.runners import common
    assert common.require_list({}, "entities", "Onestep") == []
    assert common.require_list({"entities": [{"name": "Rubens"}]}, "entities", "Onestep") == [{"name": "Rubens"}]
    with pytest.raises(ValueError, match="entities 第 0 项不是对象"):
        common.require_list({"entities": ["Rubens"]}, "entities", "Onestep")
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_jsonio.py -q`
Expected: FAIL（`AttributeError: module ... has no attribute 'load_object'`）

- [ ] **Step 3: 加依赖并安装**

`pyproject.toml` 的 `experiments` 分组追加 `"json-repair>=0.64"` 与 `"pydantic>=2.7"`，该分组上方的注释改成「解析模型输出的 JSON 与结构校验的基础件也在这一组」；新增分组 `cas = ["dkpro-cassis>=0.12"]`。

安装：`uv pip install --python .venv/Scripts/python.exe "json-repair>=0.64" "pydantic>=2.7" "dkpro-cassis>=0.12"`

- [ ] **Step 4: 改 `jsonio.py`**

两个手写的括号扫描函数删除，换成 Interfaces 里的三个函数（`loads` 直接调 `json_repair.loads`；另两个先 `loads` 再用 `isinstance` 判类型，不对就抛 `ValueError`，信息带上结果类型名与原文前 200 个字符）。模块说明同步改写。

- [ ] **Step 5: 改调用方**

- `batch.py:55`：`obj = jsonio.load_object(reply)`，`except` 只留 `ValueError`。
- `runners/common.py`：删除 `json_object_snippet`；`parse_object` 的函数体换成「调 `jsonio.load_object`，捕到 `ValueError` 就带原有的 `system`、`context` 前缀重新抛出」；`require_list` 加上元素须是对象的检查。
- `matching.py:475`：`items = jsonio.load_array(text)`。
- `scoring/judges.py:26-29`：`extract_json` 改为 `return jsonio.load_object(text)`。
- `agy_cli.py:157`：`data = jsonio.loads(raw)`，随后不是 `dict` 就置 `None`。

- [ ] **Step 6: 运行确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_jsonio.py tests/test_exp_onestep.py tests/test_exp_matching.py tests/test_exp_judges.py tests/test_exp_agy_cli.py tests/test_exp_judge_metrics.py tests/test_exp_cli_synth.py -q`
Expected: PASS

---

### Task 2：模型输出的结构

**Files:**
- Create: `experiments/expkit/synth/candidates/__init__.py`（空）
- Create: `experiments/expkit/synth/candidates/schemas.py`
- Test: `tests/test_exp_candidate_schemas.py`

**Interfaces:**
- Produces:
  - `MentionOut(text, type, group, context)`、`MentionsOutput(mentions: list[MentionOut])`
  - `QualifiersOut(time, role, scope, polarity, modality, attribution)`，全部可选；`given(self) -> dict[str, str]` 只返回写出来的、且不是 `affirmed` / `stated` 的键
  - `StatementOut(subject, predicate, object, kind, qualifiers, evidence)`、`StatementsOutput(statements: list[StatementOut])`
  - `pydantic_problems(exc: ValidationError) -> list[str]`：每条错误一行，形如 `mentions.0.type: 类型须为九类之一或 other`，按字段定义顺序，最多 10 条

所有模型 `extra="forbid"`，字符串先去掉首尾空白。归一规则：`group` 转小写且须匹配 `^g\d+$`；`type` 须在 `MENTION_TYPE_ALLOWED` 里；`context` 须包含 `text`；`subject` 转小写；`object` 匹配 `^e\d+$`（不分大小写）时转小写；限定的空字符串当作没写；`polarity` 只收 `affirmed`、`negated`，`modality` 只收 `stated`、`uncertain`、`attributed_claim`、`hypothetical`；`qualifiers` 缺省为 `QualifiersOut()`。`type`、`group`、`context` 三条规则用抛 `ValueError` 的校验器实现，消息分别是「类型须为九类之一或 other」「组号须形如 g1、g2……」「上下文须包含提及文字」。

- [ ] **Step 1: 写失败的测试**

```python
import pytest
from pydantic import ValidationError

from experiments.expkit.synth.candidates.schemas import MentionsOutput, StatementOut, pydantic_problems


def test_mention_output_normalizes():
    out = MentionsOutput.model_validate({"mentions": [
        {"text": "Pietro Tacca", "type": "person", "group": "G4", "context": "sculptor Pietro Tacca whom"}]})
    assert out.mentions[0].group == "g4"


def test_mention_output_rejects_bad_fields():
    with pytest.raises(ValidationError):    # 多出的字段
        MentionsOutput.model_validate({"mentions": [{"text": "Tacca", "type": "person", "group": "g1", "context": "Tacca was", "note": "x"}]})


def test_pydantic_problems_is_one_line_per_error_in_field_order():
    with pytest.raises(ValidationError) as caught:
        MentionsOutput.model_validate({"mentions": [
            {"text": "Tacca", "type": "artist", "group": "E1", "context": "Pietro"}]})
    assert pydantic_problems(caught.value) == [
        "mentions.0.type: 类型须为九类之一或 other",
        "mentions.0.group: 组号须形如 g1、g2……",
        "mentions.0.context: 上下文须包含提及文字",
    ]


def test_statement_output_normalizes_ids_and_qualifiers():
    st = StatementOut(subject="E9", predicate="worked for", object="Florentine sculptor", kind="attribute",
                      qualifiers={"modality": "", "time": "1635"}, evidence="x")
    assert st.subject == "e9" and st.qualifiers.given() == {"time": "1635"}
    rel = StatementOut(subject="e5", predicate="travelled_to", object="E6", kind="relation",
                       qualifiers={"polarity": "affirmed", "modality": "hypothetical"}, evidence="x")
    assert rel.object == "e6" and rel.qualifiers.given() == {"modality": "hypothetical"}
    bare = StatementOut(subject="e1", predicate="p", object="v", kind="attribute", evidence="x")
    assert bare.qualifiers.given() == {}
    with pytest.raises(ValidationError):    # kind 只有两种
        StatementOut(subject="e5", predicate="x", object="e6", kind="event", evidence="x")
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_schemas.py -q`
Expected: FAIL（`ModuleNotFoundError: experiments.expkit.synth.candidates`）

- [ ] **Step 3: 实现 `schemas.py`**

- [ ] **Step 4: 运行确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_schemas.py -q`
Expected: PASS

---

### Task 3：分句

**Files:**
- Create: `experiments/expkit/synth/candidates/sentences.py`
- Test: `tests/test_exp_candidate_sentences.py`

**Interfaces:**
- Produces: `split_sentences(text: str) -> list[tuple[int, int]]`；`ABBREVIATIONS: frozenset[str]`。

规则（全部确定）：句末是 `[.!?]+`，可跟闭引号或闭括号 `["”’)\]]*` 与至多两位脚注序号 `\d{0,2}`；其后须是空白或正文末尾；标点前的词（去掉所有格 `'s`、`’s`）若是 `ABBREVIATIONS` 里的缩写或单个字母，不切；标点后第一个非空白字符若是小写字母、数字或 `,;:)]….` 之一，不切；每个句段去掉开头的空白；句段须覆盖全部非空白字符、互不重叠；没有句末标点的正文是一句。`ABBREVIATIONS` = `st mt no pp p vol cf ca c d b fl fig col cols ser ed edn trans doc docs ms mss lib bibl op cit cap sir dr mr mrs jr sr`。

- [ ] **Step 1: 写失败的测试**

```python
from experiments.expkit.synth.candidates.sentences import split_sentences


def test_splits_on_terminal_punctuation_followed_by_whitespace():
    assert split_sentences("Charles came. He left.") == [(0, 13), (14, 22)]
    assert split_sentences("No terminal punctuation") == [(0, 23)]


def test_keeps_abbreviations_initials_possessives_and_spaced_ellipses():
    assert split_sentences("in St Peter’s. Next one.") == [(0, 14), (15, 24)]
    assert split_sentences("G. B. Ricciardi wrote. Then he left.") == [(0, 22), (23, 36)]
    assert split_sentences("at all. . . .\nBlackmail followed. End.") == [(0, 13), (14, 33), (34, 38)]


def test_footnote_digit_and_lowercase_continuation():
    assert split_sentences("by the sculptor.2 Next") == [(0, 17), (18, 22)]
    assert split_sentences("cf. Fig. 3. End.") == [(0, 11), (12, 16)]
    assert split_sentences("He said it. and left.") == [(0, 21)]


def test_spans_cover_every_non_space_character_without_overlap():
    text = "A.  B!\nC? D."
    spans = split_sentences(text)
    covered = [i for b, e in spans for i in range(b, e)]
    assert covered == sorted(covered)
    assert {i for i, c in enumerate(text) if not c.isspace()} <= set(covered)
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_sentences.py -q`
Expected: FAIL（`ModuleNotFoundError`）

- [ ] **Step 3: 实现 `sentences.py`**

- [ ] **Step 4: 运行确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_sentences.py -q`
Expected: PASS

- [ ] **Step 5: 在 32 个真实页块上核对**

Run:
```bash
.venv/Scripts/python.exe -c "import csv; from experiments.expkit.synth.candidates.sentences import split_sentences; rows=[r for ch in (7,15) for r in csv.DictReader(open(f'experiments/data/windows/windows-ch{ch}.csv', encoding='utf-8-sig', newline=''))]; sp=[split_sentences(r['text']) for r in rows]; print(len(rows), sum(map(len, sp)), max(e-b for s in sp for b,e in s))"
```
Expected: `32 645 605`（页数、总句数、最长句的字符数；最长的一句在第 15 章第 9 页，是一段被脚注打断的正文，按「宁可少切」保留）

---

### Task 4：接地与测试夹具

**Files:**
- Modify: `experiments/expkit/synth/grounding.py`
- Create: `experiments/expkit/synth/candidates/locate.py`
- Create: `tests/candidate_fixture.py`
- Test: `tests/test_exp_candidate_locate.py`

**Interfaces:**
- Produces: `grounding.find_all_offsets(seg_text: str, query: str) -> list[tuple[int, int]]`（`query` 在正文里的全部出现位置，按起点升序；先按逐字精确找，一处都没有再按印刷差异归一化找——弯直引号、破折号、软连字符、行尾断词、空白折叠，先分大小写后不分；找不到返回空列表）。
- Produces: `locate.locate_mentions(page_text: str, mentions: Sequence[dict]) -> list[tuple[int, int] | str]`（与 `mentions` 等长；定位成功是区间，失败是一句给模型看的说明）。
- Produces（夹具，后续任务的测试共用）：`tests/candidate_fixture.py` 里的 `PAGE_TEXT`、`PAGE2_TEXT`、`MENTIONS_A`、`MENTIONS_B`、`STATEMENTS_A`、`STATEMENTS_B`、`MENTIONS_2`、`write_windows(tmp_path) -> Path`。

定位算法：
1. 按 `text` 分组。`find_all_offsets` 找不到：这一组的每条都返回「未逐字出现」。
2. 只有一处：这一组只能有一条，否则每条都返回「只对应正文一处却列了 N 次」；有一条就定位到它，不看 `context`。
3. 不止一处：对每条用 `find_all_offsets(page_text, context)` 找出 `context` 的位置，留下被某个 `context` 区间包住的 `text` 出现位置。一个都不剩，返回说明，其中列出每一处前后各五个词；有剩余就取按起点排序的第一个还没被同组前序提及占用的位置；都被占用则返回「与另一条提及落到同一处」。

- [ ] **Step 1: 写夹具与失败的测试**

`tests/candidate_fixture.py`：

```python
import csv
from pathlib import Path

SENTS = [
    "Don Antonio Ruffo wrote to Guercino in 1660.",
    "Later, Ruffo commissioned a picture, and the King praised it.",
    "Pietro Tacca wished to come to London, but he stayed in Florence.",
    "Tacca was a Florentine sculptor who worked for Richelieu.",
    "The chateau at Richelieu was described in London in 1635, and the King admired it.",
]
PAGE_TEXT = "\n".join(SENTS) + "\n"     # 314 个字符；句子区间 [(0,44), (45,106), (107,172), (173,230), (231,313)]
PAGE2_TEXT = "Pietro Tacca went to Rome with Antonio Ruffo.\nFerdinando Tacca stayed.\nThe King agreed.\n"
# 每项是 (text, type, group, context)
MENTIONS_A = [
    ("Don Antonio Ruffo", "person", "g1", "Don Antonio Ruffo wrote to"),
    ("Guercino", "person", "g2", "wrote to Guercino in"),
    ("Ruffo", "person", "g1", "Later, Ruffo commissioned"),
    ("the King", "person", "g3", "and the King praised"),
    ("Pietro Tacca", "person", "g4", "Pietro Tacca wished"),
    ("London", "place", "g5", "come to London, but"),
    ("Florence", "place", "g6", "stayed in Florence."),
    ("Tacca", "person", "g4", "Tacca was a Florentine"),
    ("Richelieu", "person", "g7", "worked for Richelieu."),
    ("Richelieu", "place", "g8", "chateau at Richelieu was"),
    ("London", "place", "g5", "described in London in"),
    ("the King", "person", "g3", "and the King admired"),
]
MENTIONS_B = [
    ("Don Antonio Ruffo", "person", "g1", "Don Antonio Ruffo wrote to"),
    ("Guercino", "person", "g2", "wrote to Guercino in"),
    ("Ruffo", "person", "g1", "Later, Ruffo commissioned"),
    ("a picture", "work", "g3", "commissioned a picture, and"),
    ("the King", "person", "g4", "and the King praised"),
    ("Pietro Tacca", "person", "g5", "Pietro Tacca wished"),
    ("London", "place", "g6", "come to London, but"),
    ("Florence", "place", "g7", "stayed in Florence."),
    ("Tacca", "person", "g8", "Tacca was a Florentine"),
    ("Richelieu", "person", "g9", "worked for Richelieu."),
    ("Richelieu", "place", "g10", "chateau at Richelieu was"),
    ("London", "place", "g11", "described in London in"),
]
MENTIONS_2 = [
    ("Pietro Tacca", "person", "g1", "Pietro Tacca went to"),
    ("Rome", "place", "g2", "went to Rome with"),
    ("Antonio Ruffo", "person", "g3", "with Antonio Ruffo."),
    ("Ferdinando Tacca", "person", "g4", "Ferdinando Tacca stayed."),
    ("The King", "person", "g5", "The King agreed."),
]
STATEMENTS_A = [
    {"subject": "e5", "predicate": "travelled_to", "object": "e6", "kind": "relation", "qualifiers": {"modality": "hypothetical"}, "evidence": "wished to come to London"},
    {"subject": "e8", "predicate": "was a", "object": "Florentine sculptor", "kind": "attribute", "qualifiers": {}, "evidence": "Tacca was a Florentine sculptor"},
    {"subject": "e8", "predicate": "worked for", "object": "e9", "kind": "relation", "qualifiers": {}, "evidence": "worked for Richelieu"},
    {"subject": "e1", "predicate": "corresponded_with", "object": "e2", "kind": "relation", "qualifiers": {"time": "1660"}, "evidence": "Don Antonio Ruffo wrote to Guercino in 1660"},
    {"subject": "e4", "predicate": "praised", "object": "e3", "kind": "relation", "qualifiers": {}, "evidence": "the King praised it"},
]
STATEMENTS_B = [
    {"subject": "e5", "predicate": "travelled_to", "object": "e6", "kind": "relation", "qualifiers": {"modality": "hypothetical"}, "evidence": "Pietro Tacca wished to come to London"},
    {"subject": "e8", "predicate": "was a", "object": "Florentine sculptor", "kind": "attribute", "qualifiers": {}, "evidence": "Tacca was a Florentine sculptor"},
    {"subject": "e9", "predicate": "employed", "object": "e8", "kind": "relation", "qualifiers": {}, "evidence": "worked for Richelieu"},
    {"subject": "e2", "predicate": "corresponded_with", "object": "e1", "kind": "relation", "qualifiers": {"time": "1660"}, "evidence": "Don Antonio Ruffo wrote to Guercino in 1660"},
    {"subject": "e4", "predicate": "praised", "object": "e3", "kind": "relation", "qualifiers": {"modality": "uncertain"}, "evidence": "the King praised it"},
]


def write_windows(tmp_path) -> Path:
    """写一份两章的窗口表：第 7 章两页（夹具页、第二页），第 15 章一页。返回窗口目录。"""
    out = tmp_path / "windows"
    out.mkdir()
    pages = {7: [(PAGE_TEXT, "chp-7:07_CHP-7:l1-9"), (PAGE2_TEXT, "chp-7:07_CHP-7:l12-20")],
             15: [("Pietro Tacca died here.\n", "chp-15:15_CHP-15:l3-5")]}
    header = ["segment_id", "chapter", "source_file", "line_start", "line_end", "text"]
    for ch, rows in pages.items():
        with open(out / f"windows-ch{ch}.csv", "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=header)
            w.writeheader()
            for text, seg in rows:
                lo, hi = seg.split(":l")[1].split("-")
                w.writerow({"segment_id": seg, "chapter": ch,
                            "source_file": f"02-sources/02-Markdown/{ch:02d}_CHP-{ch}.md",
                            "line_start": lo, "line_end": hi, "text": text})
    return out
```

`tests/test_exp_candidate_locate.py`：

```python
from candidate_fixture import PAGE_TEXT
from experiments.expkit.synth.candidates.locate import locate_mentions
from experiments.expkit.synth.grounding import find_all_offsets


def test_find_all_offsets_exact_then_typography():
    assert find_all_offsets(PAGE_TEXT, "London") == [(138, 144), (273, 279)]
    assert find_all_offsets("At Lotti’s death, the altar-\npieces remained.", "Lotti's") == [(3, 10)]
    assert find_all_offsets("At Lotti’s death.", "altarpieces") == []
    assert find_all_offsets("At Lotti’s death the altar-\npieces.", "altarpieces") == [(21, 34)]


def test_unique_wording_is_located_even_if_context_is_wrong():
    assert locate_mentions(PAGE_TEXT, [{"text": "Guercino", "context": "nonsense words Guercino here"}]) == [(27, 35)]


def test_repeated_wording_is_disambiguated_by_context():
    assert locate_mentions(PAGE_TEXT, [
        {"text": "Ruffo", "context": "Later, Ruffo commissioned"},
        {"text": "Tacca", "context": "Tacca was a Florentine"},
        {"text": "Richelieu", "context": "worked for Richelieu."},
        {"text": "Richelieu", "context": "chateau at Richelieu was"},
    ]) == [(52, 57), (173, 178), (220, 229), (246, 255)]


def test_unmatched_context_reports_each_occurrence_with_surrounding_words():
    [res] = locate_mentions(PAGE_TEXT, [{"text": "London", "context": "nowhere to London at all"}])
    assert isinstance(res, str) and "2 处" in res and "come to London," in res and "described in London" in res


def test_context_matching_several_places_assigns_in_listing_order():
    text = "a X b. a X b. c X d."
    assert locate_mentions(text, [{"text": "X", "context": "a X b"}, {"text": "X", "context": "a X b"}]) == [(2, 3), (9, 10)]
    third = locate_mentions(text, [{"text": "X", "context": "a X b"}] * 3)
    assert third[:2] == [(2, 3), (9, 10)] and isinstance(third[2], str)


def test_typography_differences_are_tolerated():
    page = "At Lotti’s death the altar-\npieces remained. Charles’s portrait."
    assert locate_mentions(page, [
        {"text": "Lotti's", "context": "At Lotti's death"},
        {"text": "altarpieces", "context": "the altarpieces remained"},
    ]) == [(3, 10), (21, 34)]


def test_missing_text_and_duplicate_single_hit_are_errors():
    [res] = locate_mentions(PAGE_TEXT, [{"text": "Paris", "context": "Paris"}])
    assert isinstance(res, str)
    both = locate_mentions("Only Paris here.", [{"text": "Paris", "context": "Only Paris here"}] * 2)
    assert all(isinstance(x, str) for x in both)
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_locate.py -q`
Expected: FAIL（`ImportError: cannot import name 'find_all_offsets'`）

- [ ] **Step 3: 给 `grounding.py` 加 `find_all_offsets`**

把 `resolve_substring_offset` 的第 1、2 级查找抽成 `find_all_offsets`（逐字一级找不到再走归一化一级），`resolve_substring_offset` 改为取它的结果再交给 `_pick_candidate`；第 3 级省略号处理不动，旧链路的行为不变。

- [ ] **Step 4: 实现 `locate.py`**（按上面的定位算法）

- [ ] **Step 5: 运行确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_locate.py tests/test_exp_grounding.py tests/test_exp_preannotate.py -q`
Expected: PASS（后两个文件是旧链路的测试，改了 `grounding.py` 之后必须照旧通过）

---

### Task 5：名称归一与专有名词判断

**Files:**
- Create: `experiments/expkit/synth/candidates/names.py`
- Test: `tests/test_exp_candidate_names.py`

**Interfaces:**
- Produces: `normalize_text(s) -> str`（NFKC、转小写、空白折叠）；`core_name(s) -> str`（`normalize_text` 后去掉所有格 `'s` / `’s`，再反复去掉开头的冠词与称谓）；`name_tokens(s) -> tuple[str, ...]`（`core_name` 里的字母数字串）；`has_proper_noun(text: str, starts_sentence: bool) -> bool`；`TITLE_WORDS: frozenset[str]`。
- `TITLE_WORDS` = `king queen pope emperor empress duke duchess grand prince princess cardinal lord lady don donna sir count countess marquis marchese marquess abate padre fra signor signora monsignor saint president doge viceroy bishop archbishop monsieur madame mademoiselle contessa baron baronet chevalier cavaliere reverend messer madonna`。`core_name` 去掉的开头词是 `the a an st` 加上 `TITLE_WORDS`。
- `has_proper_noun`：大写且不在 `TITLE_WORDS` 里的词算专有名词；提及在句首且不止一个词时，第一个词不算。

- [ ] **Step 1: 写失败的测试**

```python
from experiments.expkit.synth.candidates.names import core_name, has_proper_noun, name_tokens


def test_core_name_strips_titles_articles_and_possessives():
    assert core_name("Don Antonio Ruffo") == "antonio ruffo"
    assert core_name("King Charles I") == "charles i"
    assert core_name("Charles’s") == "charles"
    assert core_name("Cardinal Mazarin’s") == "mazarin"
    assert core_name("the King") == "king"
    assert name_tokens("Don Antonio Ruffo") == ("antonio", "ruffo")


def test_has_proper_noun_ignores_titles_and_sentence_initial_capitals():
    assert has_proper_noun("Pietro Tacca", starts_sentence=False)
    assert has_proper_noun("Paris", starts_sentence=True)
    assert has_proper_noun("Pope Urban VIII", starts_sentence=False)
    assert has_proper_noun("Italian art", starts_sentence=False)
    assert not has_proper_noun("the King", starts_sentence=False)
    assert not has_proper_noun("The Grand Duke", starts_sentence=True)
    assert not has_proper_noun("The monument", starts_sentence=True)
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_names.py -q`
Expected: FAIL（`ModuleNotFoundError`）

- [ ] **Step 3: 实现 `names.py`**

- [ ] **Step 4: 运行确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_names.py -q`
Expected: PASS

---

### Task 6：页内实体归并

**Files:**
- Create: `experiments/expkit/synth/candidates/entities.py`
- Modify: `tests/candidate_fixture.py`（追加 `ground`、`fixture_page_entities`）
- Test: `tests/test_exp_candidate_entities.py`

**Interfaces:**
- Consumes: Task 4 的 `locate_mentions`；Task 5 的 `core_name`、`has_proper_noun`。
- Produces:
  - `GroundedMention(text, type, group, start, end)`（不可变数据类）
  - `pair_by_overlap(a: list[GroundedMention], b: list[GroundedMention]) -> list[tuple[int, int]]`：跨角色按字符区间重叠度（交叠长度除以并集长度）不低于 0.5 的，从高分到低分一对一配对，返回下标对；不看类型
  - `PageEntities(page_id, chapter, entities, suggestions, proper)`：`entities` 是 `{"id": "c7-01:e5", "name": str, "type": str | None, "mentions": [{"id": "c7-01:m6", "start", "end", "text", "type", "proposed_by": [角色, …]}]}` 的列表；`suggestions` 是页内合并建议（实体编号对，按编号里的数字排序）；`proper` 是实体编号到「名称里有没有专有名词」
  - `build_page_entities(page_id: str, chapter: int, page_text: str, sentence_starts: set[int], a: list[GroundedMention], b: list[GroundedMention], roles: tuple[str, str] = ("annot_a", "annot_b")) -> PageEntities`
- 追加到夹具：`ground(raw, page_text) -> list[GroundedMention]`（四元组经 `locate_mentions` 落地）；`fixture_page_entities() -> PageEntities`（夹具页、两个角色的归并结果）。

归并算法：
1. 配对成功的两个提及：类型相同就合成一条（区间取文字较长的那个，`proposed_by` 记两个角色）；类型不同各留一条（区间相同）。没配上的各自成条。
2. 区间完全相同的两条提及同属一个实体（于是这个实体类型留空）。此外，两条提及并进同一个实体只有两种情况：两个角色都把它们归为同一组（两个角色都提出了这两处，且各自的组号相同）；或者去掉敬称、冠词与所有格后名称相同、类型相同、且名称里有专有名词。按传递闭包合并（并查集）。
3. 实体按首次出现位置编 `e1、e2……`；`name` 取最长的提法，一样长取先出现的；各处提及类型不一致时 `type` 为 `None`。
4. 提及在整页范围内按 `(start, end, type)` 编 `m1、m2……`；实体内的提及也按这个顺序。
5. 页内合并建议：最终落在不同实体里、且恰好只有一个角色把两条提及归为同一组的提及对，换成它们所在的实体编号对。
6. `proper`：实体里任一提及（按它是不是在句首判断）含专有名词即为真。

- [ ] **Step 1: 追加夹具并写失败的测试**

追加到 `tests/candidate_fixture.py`：

```python
def ground(raw, page_text):
    from experiments.expkit.synth.candidates.entities import GroundedMention
    from experiments.expkit.synth.candidates.locate import locate_mentions
    spans = locate_mentions(page_text, [{"text": t, "context": c} for t, _, _, c in raw])
    assert all(isinstance(s, tuple) for s in spans), spans
    return [GroundedMention(text=page_text[s:e], type=ty, group=g, start=s, end=e)
            for (s, e), (_, ty, g, _) in zip(spans, raw)]


def fixture_page_entities():
    from experiments.expkit.synth.candidates.entities import build_page_entities
    from experiments.expkit.synth.candidates.sentences import split_sentences
    return build_page_entities("c7-01", 7, PAGE_TEXT, {b for b, _ in split_sentences(PAGE_TEXT)},
                               ground(MENTIONS_A, PAGE_TEXT), ground(MENTIONS_B, PAGE_TEXT))
```

`tests/test_exp_candidate_entities.py`：

```python
from candidate_fixture import fixture_page_entities, ground
from experiments.expkit.synth.candidates.entities import GroundedMention, build_page_entities, pair_by_overlap
from experiments.expkit.synth.candidates.sentences import split_sentences


def test_pair_by_overlap_is_one_to_one_regardless_of_type():
    a = [GroundedMention("Pietro Tacca", "person", "g1", 0, 12), GroundedMention("Rome", "place", "g2", 20, 24)]
    b = [GroundedMention("Pietro Tacca", "place", "g1", 0, 12), GroundedMention("Rome", "place", "g2", 20, 24),
         GroundedMention("Tacca", "person", "g3", 7, 12)]
    assert pair_by_overlap(a, b) == [(0, 0), (1, 1)]     # Tacca 与 Pietro Tacca 重叠度 5/12，不够


def test_cautious_merge_on_the_fixture_page():
    pe = fixture_page_entities()
    got = [(e["id"], e["name"], e["type"],
            [(m["id"].split(":")[1], m["start"], m["end"], tuple(m["proposed_by"])) for m in e["mentions"]])
           for e in pe["entities"]]
    both, only_a, only_b = ("annot_a", "annot_b"), ("annot_a",), ("annot_b",)
    assert got == [
        ("c7-01:e1", "Don Antonio Ruffo", "person", [("m1", 0, 17, both), ("m3", 52, 57, both)]),      # 两个模型都归为一组
        ("c7-01:e2", "Guercino", "person", [("m2", 27, 35, both)]),
        ("c7-01:e3", "a picture", "work", [("m4", 71, 80, only_b)]),
        ("c7-01:e4", "the King", "person", [("m5", 86, 94, both)]),
        ("c7-01:e5", "Pietro Tacca", "person", [("m6", 107, 119, both)]),
        ("c7-01:e6", "London", "place", [("m7", 138, 144, both), ("m12", 273, 279, both)]),            # 名称相同且是专名
        ("c7-01:e7", "Florence", "place", [("m8", 163, 171, both)]),
        ("c7-01:e8", "Tacca", "person", [("m9", 173, 178, both)]),                                    # 只有一个模型归并：拆开
        ("c7-01:e9", "Richelieu", "person", [("m10", 220, 229, both)]),                              # 同名不同类型：不并
        ("c7-01:e10", "Richelieu", "place", [("m11", 246, 255, both)]),
        ("c7-01:e11", "the King", "person", [("m13", 293, 301, only_a)]),                             # 称谓不是专名：不并
    ]
    assert pe["suggestions"] == [("c7-01:e4", "c7-01:e11"), ("c7-01:e5", "c7-01:e8")]
    assert pe["proper"]["c7-01:e4"] is False and pe["proper"]["c7-01:e5"] is True


def test_type_conflict_leaves_type_empty():
    page = "Rubens was a painter. Rubens was Flemish."
    rows = [("Rubens", ty, "g1", ctx) for ty in ("person",) for ctx in ("Rubens was a painter", "Rubens was Flemish")]
    a = ground(rows, page)
    b = ground([(t, "family", g, c) for t, _, g, c in rows], page)
    pe = build_page_entities("c7-03", 7, page, {b_ for b_, _ in split_sentences(page)}, a, b)
    assert len(pe["entities"]) == 1
    assert pe["entities"][0]["type"] is None and len(pe["entities"][0]["mentions"]) == 4


def test_same_position_with_different_types_keeps_two_mentions_in_one_entity():
    page = "Florence was rich."
    a = ground([("Florence", "place", "g1", "Florence was rich")], page)
    b = ground([("Florence", "term", "g1", "Florence was rich")], page)
    pe = build_page_entities("c7-01", 7, page, {0}, a, b)
    assert len(pe["entities"]) == 1
    entity = pe["entities"][0]
    assert entity["type"] is None
    assert [(m["type"], tuple(m["proposed_by"])) for m in entity["mentions"]] == [("place", ("annot_a",)), ("term", ("annot_b",))]
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_entities.py -q`
Expected: FAIL（`ModuleNotFoundError`）

- [ ] **Step 3: 实现 `entities.py`**（按上面的归并算法）

- [ ] **Step 4: 运行确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_entities.py -q`
Expected: PASS

---

### Task 7：跨页簇与实体清单

**Files:**
- Create: `experiments/expkit/synth/candidates/clusters.py`
- Test: `tests/test_exp_candidate_clusters.py`

**Interfaces:**
- Consumes: Task 6 的 `PageEntities`；Task 5 的 `core_name`、`name_tokens`、`has_proper_noun`。
- Produces: `build_entity_rows(pages: list[PageEntities]) -> list[dict]`，每页的每个实体一行，按（章、页、实体编号）排序：`{"id", "page", "name", "type", "cluster", "cross_chapter", "merge_suggestions"}`。

规则：
- 默认并簇：不同页的两个实体，类型相容（相同，或有一方类型留空）、`core_name(name)` 相同且非空、双方名称里都有专有名词（看 `PageEntities.proper`），就并成一簇。簇的编号取簇内第一个实体的编号。
- `cross_chapter`：簇里的实体跨了不止一章。
- 跨页合并建议：不在同一簇、类型相容、双方都有含专有名词的提法，并且任取一对提法（`name_tokens`）的词集合有包含关系或最后一个词相同。`merge_suggestions` 是跨页建议加上该页的页内建议（`PageEntities.suggestions`），按编号里的数字排序。

- [ ] **Step 1: 写失败的测试**

```python
from candidate_fixture import MENTIONS_2, PAGE2_TEXT, fixture_page_entities, ground
from experiments.expkit.synth.candidates.clusters import build_entity_rows
from experiments.expkit.synth.candidates.entities import build_page_entities
from experiments.expkit.synth.candidates.sentences import split_sentences


def _three_pages():
    page2 = ground(MENTIONS_2, PAGE2_TEXT)
    pe2 = build_page_entities("c7-02", 7, PAGE2_TEXT, {b for b, _ in split_sentences(PAGE2_TEXT)}, page2, page2)
    page3 = "Pietro Tacca died here.\n"
    g3 = ground([("Pietro Tacca", "person", "g1", "Pietro Tacca died")], page3)
    pe3 = build_page_entities("c15-01", 15, page3, {b for b, _ in split_sentences(page3)}, g3, g3)
    return [fixture_page_entities(), pe2, pe3]


def test_default_clusters_merge_same_proper_name_with_compatible_type():
    rows = {r["id"]: r for r in build_entity_rows(_three_pages())}
    assert rows["c7-02:e3"]["cluster"] == "c7-01:e1"            # Antonio Ruffo 与 Don Antonio Ruffo
    assert rows["c15-01:e1"]["cluster"] == "c7-01:e5"           # Pietro Tacca 跨章
    assert rows["c7-01:e5"]["cross_chapter"] is True
    assert rows["c15-01:e1"]["cross_chapter"] is True
    assert rows["c7-01:e1"]["cross_chapter"] is False
    assert rows["c7-02:e5"]["cluster"] == "c7-02:e5"            # The King 是称谓，不自动并
    assert rows["c7-01:e9"]["cluster"] == "c7-01:e9" and rows["c7-01:e10"]["cluster"] == "c7-01:e10"


def test_cross_page_suggestions_by_containment_or_surname():
    rows = {r["id"]: r for r in build_entity_rows(_three_pages())}
    assert rows["c7-01:e5"]["merge_suggestions"] == ["c7-01:e8", "c7-02:e4"]
    assert rows["c7-01:e8"]["merge_suggestions"] == ["c7-01:e5", "c7-02:e1", "c7-02:e4", "c15-01:e1"]
    assert rows["c7-02:e4"]["merge_suggestions"] == ["c7-01:e5", "c7-01:e8", "c15-01:e1"]
    assert rows["c7-01:e4"]["merge_suggestions"] == ["c7-01:e11"]     # 页内建议也在这里
    assert rows["c7-02:e5"]["merge_suggestions"] == []                # 称谓不产生建议
    assert rows["c7-01:e3"]["merge_suggestions"] == []                # a picture 不是专名


def test_rows_are_ordered_and_have_the_spec_fields():
    rows = build_entity_rows(_three_pages())
    assert list(rows[0]) == ["id", "page", "name", "type", "cluster", "cross_chapter", "merge_suggestions"]
    assert [r["id"] for r in rows][:3] == ["c7-01:e1", "c7-01:e2", "c7-01:e3"]
    assert len(rows) == 11 + 5 + 1 and rows[-1]["page"] == "c15-01" and rows[0]["page"] == "c7-01"
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_clusters.py -q`
Expected: FAIL（`ModuleNotFoundError`）

- [ ] **Step 3: 实现 `clusters.py`**

- [ ] **Step 4: 运行确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_clusters.py -q`
Expected: PASS

---

### Task 8：断言的清单、校验与候选合并

**Files:**
- Create: `experiments/expkit/synth/candidates/statements.py`
- Test: `tests/test_exp_candidate_statements.py`

**Interfaces:**
- Consumes: Task 2 的 `StatementsOutput`、`pydantic_problems`；Task 4 的 `find_all_offsets`；Task 6 的 `PageEntities`；`experiments.expkit.match.predicates.symmetric_predicates`。
- Produces:
  - `render_entity_list(pe: PageEntities, page_text: str) -> str`：每行 `编号 | 名称 | 类型 | 提法`，类型留空写「待定」；提法去重后按首次出现列出、用「、」连接；一种提法在本页分属不止一个实体时，写成 `提法（前后各至多 3 个词）`，上下文限在提及所在的那一句内，按空白分词
  - `check_statements(obj: dict, page_text: str, pe: PageEntities) -> tuple[list[str], dict]`：先用 `StatementsOutput` 校验，结构有错就只返回 `pydantic_problems`；通过了再逐条查：主语须是清单里的编号（问题写作 `statements.{i}: 主语 e99 不在实体清单里`）；`kind` 为 `relation` 时宾语也须是清单里的编号，为 `attribute` 时宾语不得长得像编号（`statements.{i}: 宾语长得像实体编号 e18，却不在清单里`）；证据须能在正文里定位（`statements.{i}: 证据引文未逐字出现在页块正文中`）。返回（问题清单，归一后的对象，限定用 `given()` 的结果）
  - `build_statement_candidates(page_id, page_text, sentence_spans, pe, a: list[dict], b: list[dict], roles=("annot_a", "annot_b"), symmetric: set[str]) -> list[dict]`：每条 `{"id", "subject", "predicate", "object", "kind", "qualifiers", "evidence": {"start", "end", "quote"}, "proposed_by"}`

合并与排序：主语、谓词、宾语、`kind`、限定都相同才合成一条；对称谓词的关系断言主宾互换也算相同，代表取先出现的那条。`proposed_by` 按 `roles` 的顺序记全；证据取引文较长的一条。宾语里的编号换成带页块前缀的完整编号。先按证据起点所在的句，句内按证据的 `(start, end)`，都相同的按输入顺序（第一个角色的在前）。引文取正文切片。编号换成完整的之后不在实体表里、或证据定位不到，都是程序错误（抽取时已校验过），直接抛 `ValueError` 并点名。

- [ ] **Step 1: 写失败的测试**

```python
import pytest

from candidate_fixture import PAGE_TEXT, STATEMENTS_A, STATEMENTS_B, fixture_page_entities
from experiments.expkit.synth.candidates.sentences import split_sentences
from experiments.expkit.synth.candidates.statements import (
    build_statement_candidates, check_statements, render_entity_list)

SYMMETRIC = {"corresponded_with", "friend_of", "same_as"}


def test_render_entity_list_marks_colliding_wordings_with_context():
    assert render_entity_list(fixture_page_entities(), PAGE_TEXT).splitlines() == [
        "e1 | Don Antonio Ruffo | person | Don Antonio Ruffo、Ruffo",
        "e2 | Guercino | person | Guercino",
        "e3 | a picture | work | a picture",
        "e4 | the King | person | the King（a picture, and the King praised it.）",
        "e5 | Pietro Tacca | person | Pietro Tacca",
        "e6 | London | place | London",
        "e7 | Florence | place | Florence",
        "e8 | Tacca | person | Tacca",
        "e9 | Richelieu | person | Richelieu（who worked for Richelieu.）",
        "e10 | Richelieu | place | Richelieu（The chateau at Richelieu was described in）",
        "e11 | the King | person | the King（in 1635, and the King admired it.）",
    ]


def test_check_statements_reports_every_bad_field():
    problems, obj = check_statements({"statements": [
        {"subject": "e99", "predicate": "praised", "object": "e3", "kind": "relation", "evidence": "the King praised it"},
        {"subject": "e8", "predicate": "was a", "object": "e18", "kind": "attribute", "evidence": "Tacca was a Florentine sculptor"},
        {"subject": "e1", "predicate": "met", "object": "e2", "kind": "relation", "evidence": "they never met"},
        {"subject": "E4", "predicate": "praised", "object": "E3", "kind": "relation", "qualifiers": {"time": "1635"}, "evidence": "the King praised it"},
    ]}, PAGE_TEXT, fixture_page_entities())
    assert problems == [
        "statements.0: 主语 e99 不在实体清单里",
        "statements.1: 宾语长得像实体编号 e18，却不在清单里",
        "statements.2: 证据引文未逐字出现在页块正文中",
    ]
    assert obj["statements"][3] == {"subject": "e4", "predicate": "praised", "object": "e3", "kind": "relation",
                                    "qualifiers": {"time": "1635"}, "evidence": "the King praised it"}


def test_check_statements_returns_structure_errors_first():
    problems, _ = check_statements({"statements": [
        {"subject": "e1", "predicate": "x", "object": "e2", "kind": "event", "evidence": "not in the page"}]},
        PAGE_TEXT, fixture_page_entities())
    assert problems == ["statements.0.kind: Input should be 'relation' or 'attribute'"]


def test_build_statement_candidates_merges_identical_and_symmetric():
    spans = split_sentences(PAGE_TEXT)
    got = build_statement_candidates("c7-01", PAGE_TEXT, spans, fixture_page_entities(),
                                     STATEMENTS_A, STATEMENTS_B, symmetric=SYMMETRIC)
    assert [(s["id"], s["subject"], s["predicate"], s["object"], s["kind"], s["qualifiers"], tuple(s["proposed_by"])) for s in got] == [
        ("c7-01:001", "c7-01:e1", "corresponded_with", "c7-01:e2", "relation", {"time": "1660"}, ("annot_a", "annot_b")),
        ("c7-01:002", "c7-01:e4", "praised", "c7-01:e3", "relation", {}, ("annot_a",)),
        ("c7-01:003", "c7-01:e4", "praised", "c7-01:e3", "relation", {"modality": "uncertain"}, ("annot_b",)),
        ("c7-01:004", "c7-01:e5", "travelled_to", "c7-01:e6", "relation", {"modality": "hypothetical"}, ("annot_a", "annot_b")),
        ("c7-01:005", "c7-01:e8", "was a", "Florentine sculptor", "attribute", {}, ("annot_a", "annot_b")),
        ("c7-01:006", "c7-01:e8", "worked for", "c7-01:e9", "relation", {}, ("annot_a",)),
        ("c7-01:007", "c7-01:e9", "employed", "c7-01:e8", "relation", {}, ("annot_b",)),
    ]
    assert got[3]["evidence"] == {"start": 107, "end": 144, "quote": "Pietro Tacca wished to come to London"}   # 取较长的一条
    assert got[0]["evidence"] == {"start": 0, "end": 43, "quote": "Don Antonio Ruffo wrote to Guercino in 1660"}


def test_unknown_entity_reference_raises():
    spans = split_sentences(PAGE_TEXT)
    bad = [{"subject": "e99", "predicate": "x", "object": "e1", "kind": "relation", "qualifiers": {}, "evidence": "Guercino"}]
    with pytest.raises(ValueError, match="e99"):
        build_statement_candidates("c7-01", PAGE_TEXT, spans, fixture_page_entities(), bad, [])
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_statements.py -q`
Expected: FAIL（`ModuleNotFoundError`）

- [ ] **Step 3: 实现 `statements.py`**

- [ ] **Step 4: 运行确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_statements.py -q`
Expected: PASS

---

### Task 9：候选文件、可读稿与汇总

**Files:**
- Create: `experiments/expkit/synth/candidates/build.py`
- Create: `experiments/expkit/synth/candidates/render.py`
- Modify: `tests/candidate_fixture.py`（追加原始输出与候选目录的辅助函数）
- Test: `tests/test_exp_candidate_build.py`

**Interfaces:**
- Consumes: Task 3、6、7、8。
- Produces:
  - `build.read_pages(windows_csv: Path, chapter: int) -> list[dict]`：窗口表的行，每行加 `page`（页块编号）；`chapter`、`line_start`、`line_end` 转成整数
  - `build.load_raw(raw_root: Path, role: str, step: str, chapter: int, page: str) -> dict | None`：读 `ch<章>/<序号>.json`，没有文件返回 `None`
  - `build.build_page_document(page: dict, pe: PageEntities, statements: list[dict]) -> dict`：设计说明 4.3 的候选文件，键依次是 `page, segment_id, chapter, source_file, line_start, line_end, text, sentences, entities, statements`
  - `build.build_candidates(windows_dir: Path, raw_root: Path, out_dir: Path, chapters: Sequence[int], roles=("annot_a", "annot_b"), pages: Sequence[str] | None = None) -> dict`：写全部产物，返回 `manifest.json` 的内容
  - `render.render_chapter(chapter: int, docs: list[dict], rows: list[dict], vocabulary: set[str]) -> str`

原始输出文件的格式（Task 10 写、本任务读）：`{"page", "segment_id", "accepted": 对象或 null, "problems": null 或清单, "usage", "seconds"}`。`problems` 不是 `null`、文件不存在，都算这一页没通过。

`build_candidates` 的行为：
- 某页四个原始输出（两个角色乘两步）里任何一个缺失或没通过，这一页不生成候选，记入 `manifest.json` 的 `failed`（`{"page", "step", "role", "reasons": [str]}`，缺文件的原因写「缺少原始输出文件」，没通过的原因抄它的 `problems`）；其余页照常生成。写完所有产物后，若有没通过的页，抛 `ValueError`，信息是「以下页块没有生成候选：」加按章、页排序的页块编号，用「、」连接。
- 每页重算实体归并（`build_page_entities`），断言里引用的短编号换成完整编号。
- 产物：`ch{章}/{序号:02d}.json`、`entities.jsonl`（Task 7 的行，只含生成了候选的页，一行一条）、`review-ch{章}.md`、`manifest.json`。
- `manifest.json`：`{"pages": [{"page", "segment_id", "sentences", "entities", "entities_type_empty", "mentions", "statements", "statements_both", "raw_statements": {角色: 条数}}], "failed": [...]}`。

可读稿格式（每章一份）：
- 页块标题一行：`## {页块}（第 {章} 章第 {序号} 页，L{line_start}-L{line_end}）：{句数} 句，{实体数} 个实体，{断言数} 条候选断言（两个模型都提出 {n} 条）`
- 逐句：空一行，`**s{句号}** {原文}`；下面每条候选一行 `- {编号} | {都提出|单模型提出} | {主语编号} {主语名称} | {谓词}{（词表外）} | {宾语描述} | {限定} | “{引文}”`。关系断言的宾语描述是 `{编号} {名称}`，属性断言是 `“{值}”`。限定按 `time、role、scope、polarity、modality、attribution` 的顺序写成 `k=v`，用分号连接，没有就留空。与同句里相邻候选的主语、宾语都相同（只差谓词或限定）的行，末尾加 ` ≈`
- 页块末尾空一行，`实体表：`，每个实体一行 `- {编号} | {名称} | {类型或「待定型」} | {去重提法}`；然后 `合并建议：`，每条一行 `- ？{编号} {名称} 与 {编号} {名称} 可能是同一对象：“{片段}” / “{片段}”`，两个片段是两处提法各自前后各 8 个词的原文。没有建议就不写这一行

- [ ] **Step 1: 追加夹具并写失败的测试**

追加到 `tests/candidate_fixture.py`（文件开头补 `import json`）：

```python
RAW_STEPS = (("entities", "annot_a"), ("entities", "annot_b"), ("statements", "annot_a"), ("statements", "annot_b"))


def raw_accepted(step, role):
    if step == "entities":
        return {"mentions": [dict(zip(("text", "type", "group", "context"), m)) for m in (MENTIONS_A if role == "annot_a" else MENTIONS_B)]}
    return {"statements": STATEMENTS_A if role == "annot_a" else STATEMENTS_B}


def raw_record(step, role, accepted=None, problems=None):
    return {"page": "c7-01", "segment_id": "chp-7:07_CHP-7:l1-9", "accepted": accepted, "problems": problems,
            "usage": {"prompt_tokens": 1, "completion_tokens": 1}, "seconds": 0.1}


def write_raw_outputs(raw_root, records=None) -> Path:
    """写 c7-01 的四个原始输出文件。records 可覆盖 {(step, role): 记录或 None（不写）}。"""
    for step, role in RAW_STEPS:
        rec = (records or {}).get((step, role), raw_record(step, role, raw_accepted(step, role)))
        if rec is None:
            continue
        d = raw_root / role / step / "ch7"
        d.mkdir(parents=True, exist_ok=True)
        (d / "01.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    return raw_root


def candidates_dir_with_page_one(tmp_path) -> Path:
    from experiments.expkit.synth.candidates.build import build_candidates
    out = tmp_path / "candidates"
    build_candidates(write_windows(tmp_path), write_raw_outputs(tmp_path / "raw"), out, (7,), pages=["c7-01"])
    return out
```

`tests/test_exp_candidate_build.py`：

```python
import json

import pytest

from candidate_fixture import PAGE_TEXT, candidates_dir_with_page_one, raw_record, write_raw_outputs, write_windows


def test_build_candidates_writes_every_artifact_and_is_deterministic(tmp_path):
    from experiments.expkit.synth.candidates.build import build_candidates
    windows = write_windows(tmp_path)
    raw = write_raw_outputs(tmp_path / "raw")
    out1, out2 = tmp_path / "c1", tmp_path / "c2"
    with pytest.raises(ValueError, match="c7-02、c15-01"):        # 另外两页没有原始输出
        build_candidates(windows, raw, out1, (7, 15))
    build_candidates(windows, raw, out2, (7, 15))
    for name in ("ch7/01.json", "entities.jsonl", "review-ch7.md", "manifest.json"):
        assert (out1 / name).read_bytes() == (out2 / name).read_bytes(), name
    doc = json.loads((out1 / "ch7/01.json").read_text(encoding="utf-8"))
    assert list(doc) == ["page", "segment_id", "chapter", "source_file", "line_start", "line_end", "text",
                         "sentences", "entities", "statements"]
    assert doc["page"] == "c7-01" and doc["chapter"] == 7 and doc["line_start"] == 1 and doc["text"] == PAGE_TEXT
    assert doc["sentences"] == [{"id": "c7-01:s1", "start": 0, "end": 44}, {"id": "c7-01:s2", "start": 45, "end": 106},
                                {"id": "c7-01:s3", "start": 107, "end": 172}, {"id": "c7-01:s4", "start": 173, "end": 230},
                                {"id": "c7-01:s5", "start": 231, "end": 313}]
    assert len(doc["entities"]) == 11 and len(doc["statements"]) == 7
    assert all(PAGE_TEXT[m["start"]:m["end"]] == m["text"] for e in doc["entities"] for m in e["mentions"])
    assert all(PAGE_TEXT[s["evidence"]["start"]:s["evidence"]["end"]] == s["evidence"]["quote"] for s in doc["statements"])
    assert all(doc["text"][s["start"]:s["end"]].strip() for s in doc["sentences"])
    rows = [json.loads(x) for x in (out1 / "entities.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 11
    assert rows[4] == {"id": "c7-01:e5", "page": "c7-01", "name": "Pietro Tacca", "type": "person",
                       "cluster": "c7-01:e5", "cross_chapter": False, "merge_suggestions": ["c7-01:e8"]}


def test_manifest_counts_pages_and_names_failed_inputs(tmp_path):
    from experiments.expkit.synth.candidates.build import build_candidates
    windows, out = write_windows(tmp_path), tmp_path / "out"
    raw = write_raw_outputs(tmp_path / "raw")
    with pytest.raises(ValueError, match="c7-02、c15-01"):
        build_candidates(windows, raw, out, (7, 15))
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["pages"] == [{"page": "c7-01", "segment_id": "chp-7:07_CHP-7:l1-9", "sentences": 5, "entities": 11,
                                  "entities_type_empty": 0, "mentions": 13, "statements": 7, "statements_both": 3,
                                  "raw_statements": {"annot_a": 5, "annot_b": 5}}]
    assert {(f["page"], f["step"], f["role"]) for f in manifest["failed"]} == {
        (p, s, r) for p in ("c7-02", "c15-01") for s in ("entities", "statements") for r in ("annot_a", "annot_b")}
    assert all(f["reasons"] == ["缺少原始输出文件"] for f in manifest["failed"])
    write_raw_outputs(raw, {("statements", "annot_b"): raw_record("statements", "annot_b", None, ["解析重试用尽"])})
    with pytest.raises(ValueError, match="c7-01、c7-02、c15-01"):
        build_candidates(windows, raw, out, (7, 15))
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["pages"] == []
    failed = {(f["page"], f["step"], f["role"]): f["reasons"] for f in manifest["failed"]}
    assert failed[("c7-01", "statements", "annot_b")] == ["解析重试用尽"]


def test_review_draft_shows_candidates_entities_and_suggestions(tmp_path):
    md = (candidates_dir_with_page_one(tmp_path) / "review-ch7.md").read_text(encoding="utf-8")
    lines = md.splitlines()
    assert lines[0] == "## c7-01（第 7 章第 1 页，L1-L9）：5 句，11 个实体，7 条候选断言（两个模型都提出 3 条）"
    assert "**s3** Pietro Tacca wished to come to London, but he stayed in Florence." in lines
    assert ("- c7-01:004 | 都提出 | c7-01:e5 Pietro Tacca | travelled_to | c7-01:e6 London | modality=hypothetical"
            " | “Pietro Tacca wished to come to London”") in lines
    praised = [x for x in lines if x.startswith("- c7-01:00") and "praised" in x]
    assert len(praised) == 2 and all(x.endswith(" ≈") for x in praised)
    predicates = [x for x in lines if x.startswith("- c7-01:00") and ("worked for" in x or "employed" in x)]
    assert len(predicates) == 2 and all("（词表外）" in x for x in predicates)
    attribute = next(x for x in lines if x.startswith("- c7-01:005 "))
    assert "| “Florentine sculptor” |  | “Tacca was a Florentine sculptor”" in attribute
    assert "- c7-01:e11 | the King | person | the King" in lines
    suggestions = [x for x in lines if x.startswith("- ？")]
    assert len(suggestions) == 2
    assert suggestions[0].startswith("- ？c7-01:e4 the King 与 c7-01:e11 the King 可能是同一对象：")
    assert suggestions[0].count("“") == 2 and " / " in suggestions[0]
```

- `build_candidates` 调 `render_chapter` 时传入真实词表的代码集合（`set(predicates.load(CONFIGS / "predicates.json"))`）。所以上面的测试里 `travelled_to`、`corresponded_with` 那几行不带「词表外」，`praised`、`worked for`、`employed`、`was a` 带。

- [ ] **Step 2: 运行确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_build.py -q`
Expected: FAIL（`ModuleNotFoundError`）

- [ ] **Step 3: 实现 `build.py` 与 `render.py`**

- [ ] **Step 4: 运行确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_build.py -q`
Expected: PASS

---

### Task 10：两个抽取步骤与提示词

**Files:**
- Create: `experiments/expkit/synth/candidates/extract.py`
- Create: `experiments/configs/prompts/preannotate/entities.md`
- Create: `experiments/configs/prompts/preannotate/statements.md`
- Modify: `tests/candidate_fixture.py`（追加 `FakeCandidateClient`）
- Test: `tests/test_exp_candidate_extract.py`

**Interfaces:**
- Consumes: Task 2、4、6、8；Task 9 的 `build.read_pages`；`experiments/expkit/runtime/batch.py` 的 `chat_until_ok`、`append_cost_row`、`run_pool`；`experiments.expkit.match.predicates` 的 `load`、`prompt_glossary_lines`；`experiments.expkit.entity_types.ENTITY_TYPE_LABELS`。
- Produces:
  - `extract_entities(windows_csv: Path, client, out_dir: Path, *, role: str, retries: int = 2, concurrency: int = 5, pages: Sequence[str] | None = None) -> dict`：返回 `{"done": n, "failed": n, "calls": n}`
  - `extract_statements(windows_csv: Path, raw_root: Path, client, out_dir: Path, *, role: str, roles: tuple[str, str] = ("annot_a", "annot_b"), retries: int = 2, concurrency: int = 5, pages: Sequence[str] | None = None) -> dict`
  - `check_mentions(obj: dict, page_text: str) -> tuple[list[str], dict]`：先用 `MentionsOutput` 校验，再 `locate_mentions`；每条定位失败的说明前面带序号（`mentions.3: …`）
  - `page_entities_from_raw(windows_csv: Path, raw_root: Path, chapter: int, page: str, roles) -> PageEntities`
- 提示词：`entities.md` 第一行是 `任务：列出本页全部实体提及。`，占位符 `{TEXT}`、`{TYPES}`；`statements.md` 第一行是 `任务：列出本页全部断言。`，占位符 `{TEXT}`、`{ENTITIES}`、`{PREDS}`（`{PREDS}` 填 `prompt_glossary_lines(CONFIGS / "predicates.json", lang="zh")`，`{TYPES}` 填 `ENTITY_TYPE_LABELS` 加 `other`）。
- 每页的输出文件：`{"page", "segment_id", "accepted", "problems", "usage", "seconds"}`；没通过时 `accepted` 写 `null`。写文件先写临时文件再改名。
- 章号从窗口表文件名 `windows-ch{章}.csv` 里取；`pages` 里不属于这一章的页块编号忽略。
- 返回的汇总：`done` 是这一步跑完后通过的页数（含因为已有通过输出而跳过的），`failed` 是仍未通过的页数，`calls` 是本次真的调用模型的次数。
- 断点续跑：输出文件已存在且 `problems` 为 `null` 就跳过；存在但没通过的重新调用。调用数（`calls`）只数本次真的调用。
- `extract_statements` 在调用前先确认每一页两个角色的实体原始输出都已通过；没有就抛 `ValueError`，信息形如「第 1 步的实体原始输出不全或未通过：c7-01（annot_b）」，整步不开跑。
- 传给模型的 JSON Schema 用 `MentionsOutput.model_json_schema()`、`StatementsOutput.model_json_schema()`。成本行的 `stage` 是 `extract_entities`、`extract_statements`。

提示词必须写到的内容（措辞由实现者定，测试只查关键点）：
- `entities.md`：只列名词性的实体表述并逐字复制原文，不列代词；九类类型加 `other`；同一对象的多处提法用同一个组号 `g1、g2……`；`context` 必填，是带上这处提及、前后各 1–3 个词的连续原文片段（贴着页块开头或结尾时可以少一边）；同一句里同一对象的重复出现不必都列；同一种写法出现多次时靠 `context` 分清是哪一处；只输出 `{"mentions": [{"text", "type", "group", "context"}]}`。
- `statements.md`：主语填清单里的编号；`kind` 是 `relation`（宾语填清单里的编号）或 `attribute`（宾语填属性值的原文）；谓词在词表里有相容的就写代码，否则照抄原文写法；限定只记原文明确给出的，键只有六个，`polarity` 只在原文否定时填 `negated`；证据是支持这条断言的原文逐字子串；每条只说一件事；同一种提法分属几个实体时按括号里的上下文选；断言用到的实体不在清单里就不要写，不要挂到相近的实体上；只输出 `{"statements": [{"subject", "predicate", "object", "kind", "qualifiers", "evidence"}]}`。

- [ ] **Step 1: 追加夹具并写失败的测试**

追加到 `tests/candidate_fixture.py`：

```python
def _mentions(rows):
    return {"mentions": [dict(zip(("text", "type", "group", "context"), m)) for m in rows]}


GOOD = {
    ("entities", "c7-01"): _mentions(MENTIONS_A),
    ("entities", "c7-02"): _mentions(MENTIONS_2),
    ("statements", "c7-01"): {"statements": STATEMENTS_A},
    ("statements", "c7-02"): {"statements": [
        {"subject": "e1", "predicate": "travelled_to", "object": "e2", "kind": "relation", "qualifiers": {}, "evidence": "went to Rome"}]},
}
BAD_MENTIONS = _mentions([("Paris", "person", "g1", "Paris")])
BAD_STATEMENTS = {"statements": [
    {"subject": "e8", "predicate": "was a", "object": "e18", "kind": "attribute", "evidence": "Tacca was a Florentine sculptor"}]}


class FakeCandidateClient:
    """按提示词第一行区分步骤，按页块正文识别页块。replies 里列出的回复按次序先用，用完后回 good。"""

    def __init__(self, good=None, replies=None):
        self.good = good or {}
        self.replies = {k: list(v) for k, v in (replies or {}).items()}
        self.n = 0
        self.seen = []

    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.n += 1
        prompt = messages[0]["content"]
        self.seen.append(messages)
        step = "entities" if prompt.startswith("任务：列出本页全部实体提及。") else "statements"
        page = "c7-02" if "Rome with Antonio Ruffo" in prompt else "c7-01"
        key = (step, page)
        reply = self.replies[key].pop(0) if self.replies.get(key) else self.good.get(key, GOOD[key])
        return json.dumps(reply, ensure_ascii=False), {"prompt_tokens": 1, "completion_tokens": 1}

    def cost_row(self, usage, **kw):
        return {"usd": 0.0, "tokens_in": 1, "tokens_out": 1, "calls": 1, **kw}
```

`tests/test_exp_candidate_extract.py`：

```python
import json
import re

import pytest

from candidate_fixture import BAD_MENTIONS, BAD_STATEMENTS, MENTIONS_A, MENTIONS_B, _mentions, write_windows
from experiments.expkit.synth.candidates.extract import extract_entities, extract_statements
from candidate_fixture import FakeCandidateClient

PROMPTS = "experiments/configs/prompts/preannotate"


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _entities_for_both_roles(tmp_path):
    windows, raw = write_windows(tmp_path), tmp_path / "raw"
    for role, rows in (("annot_a", MENTIONS_A), ("annot_b", MENTIONS_B)):
        client = FakeCandidateClient(good={("entities", "c7-01"): _mentions(rows)})
        extract_entities(windows / "windows-ch7.csv", client, raw / role / "entities/ch7", role=role, pages=["c7-01"])
    return windows, raw


def test_prompts_carry_placeholders_and_key_rules():
    entities = open(f"{PROMPTS}/entities.md", encoding="utf-8").read()
    statements = open(f"{PROMPTS}/statements.md", encoding="utf-8").read()
    assert entities.startswith("任务：列出本页全部实体提及。") and "{TEXT}" in entities and "{TYPES}" in entities
    assert "context" in entities and "g1" in entities and "1–3" in entities and "other" in entities
    assert statements.startswith("任务：列出本页全部断言。")
    assert "{TEXT}" in statements and "{ENTITIES}" in statements and "{PREDS}" in statements
    for token in ("relation", "attribute", "qualifiers", "evidence", "negated"):
        assert token in statements


def test_extract_entities_writes_raw_output_and_cost(tmp_path):
    windows = write_windows(tmp_path)
    fake = FakeCandidateClient()
    out = tmp_path / "raw/annot_a/entities/ch7"
    assert extract_entities(windows / "windows-ch7.csv", fake, out, role="annot_a", pages=["c7-01"]) == {"done": 1, "failed": 0, "calls": 1}
    rec = _read(out / "01.json")
    assert list(rec) == ["page", "segment_id", "accepted", "problems", "usage", "seconds"]
    assert rec["page"] == "c7-01" and rec["problems"] is None
    assert rec["usage"] == {"prompt_tokens": 1, "completion_tokens": 1} and rec["accepted"]["mentions"][0]["group"] == "g1"
    cost = [json.loads(x) for x in (out / "cost.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(cost) == 1 and cost[0]["system"] == "synth" and cost[0]["stage"] == "extract_entities"
    prompt = fake.seen[0][0]["content"]
    assert "{TEXT}" not in prompt and "person" in prompt and "other" in prompt


def test_extract_entities_retries_with_problems_and_resumes(tmp_path):
    windows = write_windows(tmp_path)
    fake = FakeCandidateClient(replies={("entities", "c7-01"): [BAD_MENTIONS]})
    out = tmp_path / "raw/annot_a/entities/ch7"
    assert extract_entities(windows / "windows-ch7.csv", fake, out, role="annot_a", pages=["c7-01"]) == {"done": 1, "failed": 0, "calls": 2}
    feedback = fake.seen[1][-1]["content"]
    assert "以下问题需修正" in feedback and "mentions.0" in feedback and "未逐字出现" in feedback
    assert extract_entities(windows / "windows-ch7.csv", fake, out, role="annot_a", pages=["c7-01"])["calls"] == 0
    assert fake.n == 2


def test_extract_entities_records_failure_when_retries_are_exhausted(tmp_path):
    windows = write_windows(tmp_path)
    fake = FakeCandidateClient(replies={("entities", "c7-01"): [BAD_MENTIONS] * 3})
    out = tmp_path / "raw/annot_a/entities/ch7"
    assert extract_entities(windows / "windows-ch7.csv", fake, out, role="annot_a", retries=2, pages=["c7-01"]) == {"done": 0, "failed": 1, "calls": 3}
    rec = _read(out / "01.json")
    assert rec["accepted"] is None and rec["problems"]


def test_extract_statements_requires_both_roles_entity_outputs(tmp_path):
    windows, raw = write_windows(tmp_path), tmp_path / "raw"
    extract_entities(windows / "windows-ch7.csv", FakeCandidateClient(), raw / "annot_a/entities/ch7", role="annot_a", pages=["c7-01"])
    with pytest.raises(ValueError, match="c7-01（annot_b）"):
        extract_statements(windows / "windows-ch7.csv", raw, FakeCandidateClient(), raw / "annot_a/statements/ch7",
                           role="annot_a", pages=["c7-01"])


def test_extract_statements_renders_entity_list_and_writes_raw(tmp_path):
    windows, raw = _entities_for_both_roles(tmp_path)
    client = FakeCandidateClient()
    out = raw / "annot_a/statements/ch7"
    assert extract_statements(windows / "windows-ch7.csv", raw, client, out, role="annot_a", pages=["c7-01"]) == {"done": 1, "failed": 0, "calls": 1}
    prompt = client.seen[0][0]["content"]
    assert "e5 | Pietro Tacca | person | Pietro Tacca" in prompt
    assert "e4 | the King | person | the King（a picture, and the King praised it.）" in prompt
    assert "corresponded_with" in prompt and re.search(r"\{(TEXT|ENTITIES|PREDS)\}", prompt) is None
    rec = _read(out / "01.json")
    assert [s["subject"] for s in rec["accepted"]["statements"]] == ["e5", "e8", "e8", "e1", "e4"]


def test_extract_statements_rejects_id_like_attribute_object_then_succeeds(tmp_path):
    windows, raw = _entities_for_both_roles(tmp_path)
    client = FakeCandidateClient(replies={("statements", "c7-01"): [BAD_STATEMENTS]})
    assert extract_statements(windows / "windows-ch7.csv", raw, client, raw / "annot_a/statements/ch7",
                              role="annot_a", pages=["c7-01"]) == {"done": 1, "failed": 0, "calls": 2}
    assert "e18" in client.seen[1][-1]["content"]
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_extract.py -q`
Expected: FAIL（`ModuleNotFoundError`；提示词文件不存在）

- [ ] **Step 3: 写两份提示词**（按上面「必须写到的内容」）

- [ ] **Step 4: 实现 `extract.py`**

- [ ] **Step 5: 运行确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_candidate_extract.py -q`
Expected: PASS

---

### Task 11：角色改名 `annot_a` / `annot_b`

**Files:**
- Modify: `experiments/configs/models.json`（角色键 `draft_a`、`draft_b`，只改键名）
- Modify: `experiments/expkit/synth/cli_synth.py`（`extract`、`preannotate`、`diff` 三个旧子命令的 `--roles` 缺省值）
- Modify: `experiments/cli.py:133-136`
- Modify: `experiments/expkit/runtime/claude_cli.py`（模块说明）、`experiments/expkit/synth/diff.py`（模块说明）
- Modify: `tests/test_exp_claude_cli.py`、`tests/test_exp_cli_synth.py`、`tests/test_exp_models_cfg.py`、`tests/test_exp_regression_cases.py`、`tests/test_exp_refactor_eswa.py`
- Modify（现行文档）: `GLOSSARY.md`、`docs/experiments/ANALYSIS-PLAN.md`、`docs/experiments/runbooks/RUNBOOK-Stage1-Run.md`、`docs/experiments/runbooks/RUNBOOK-Stage2-Gold-and-Eval.md`、`experiments/README.md`、`experiments/protocols/agent-runs.md`、`experiments/data/drafting/README.md`、`experiments/data/audit/README.md`
- Test: `tests/test_exp_models_cfg.py`（`test_models_cfg_draft_roles` 改名为 `test_models_cfg_annotator_roles`）

不改：`docs/experiments/runbooks/smoke-stage1.md`、`docs/experiments/reviews/`、`experiments/log.md` 里的历史记录（历史文档不改），以及磁盘上已有的 `experiments/data/drafting/drafts/draft_a|draft_b/` 目录（第二期随旧产物一起删）。`GLOSSARY.md` 的条目改写为「**annot_a / annot_b**: 预先标注的两个模型角色：同一段原文各抽一遍，只出候选；调用方式刻意不同，以降低同错的风险。」

- [ ] **Step 1: 改测试**

上面列出的测试文件里的 `draft_a`、`draft_b` 全部换成 `annot_a`、`annot_b`；函数名 `test_models_cfg_draft_roles` 改为 `test_models_cfg_annotator_roles`。

- [ ] **Step 2: 运行确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_models_cfg.py tests/test_exp_cli_synth.py tests/test_exp_claude_cli.py tests/test_exp_refactor_eswa.py -q`
Expected: FAIL（`KeyError: 'annot_a'`）

- [ ] **Step 3: 改配置、代码与文档**（Files 里列出的每一处）

- [ ] **Step 4: 运行确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_models_cfg.py tests/test_exp_cli_synth.py tests/test_exp_claude_cli.py tests/test_exp_refactor_eswa.py -q`
Expected: PASS

- [ ] **Step 5: 核对代码与配置里没有漏改**

Run: `grep -rn "draft_a\|draft_b" --include="*.py" --include="*.json" experiments tests`
Expected: 没有输出

---

### Task 12：CAS 导出

**Files:**
- Create: `experiments/expkit/synth/candidates/cas.py`
- Create: `experiments/expkit/synth/candidates/cas_typesystem.xml`
- Test: `tests/test_exp_export_cas.py`

**Interfaces:**
- Consumes: Task 9 的候选文件；`dkpro-cassis` 0.12.0。
- Produces: `cas.export_page(candidate_json: Path, out_json: Path) -> Path`（建立上级目录）；`cas.write_typesystem(out_xml: Path) -> Path`（把 `cas_typesystem.xml` 原样抄到目标位置，返回路径）。
- 类型系统（`cas_typesystem.xml` 的内容）：句子类型 `de.tudarmstadt.ukp.dkpro.core.api.segmentation.type.Sentence`，父类型 `uima.tcas.Annotation`，特征 `id`（`uima.cas.String`）；`custom.EntityMention`，特征全是 `uima.cas.String`：`id`、`entity`、`entity_type`、`proposed_by`；`custom.Statement`，特征全是 `uima.cas.String`：`id`、`kind`、`subject`、`predicate`、`object`、`time`、`role`、`scope`、`polarity`、`modality`、`attribution`、`evidence`、`proposed_by`。特征不能叫 `type`（cassis 的保留名）。
- 映射：句子与提及用各自的区间（直接给码点下标，cassis 写 JSON 时自己换成 UTF-16 码元数）；断言的区间是证据起点所在的那一句；`proposed_by` 用 `;` 连接；没有的限定写空串；属性断言的 `object` 是值本身。
- cassis 0.12.0 的用法（已实测）：`ts = load_typesystem(xml字符串)`；`cas = Cas(ts, sofa_string=正文, sofa_mime="text/plain")`；`cas.add(ts.get_type(类型名)(begin=…, end=…, 特征…))`；`cas.to_json(path=路径, pretty_print=True)`；读回用 `load_cas_from_json(以二进制方式打开的文件)`，`cas.select(类型名)`，注解的 `get_covered_text()`。

- [ ] **Step 1: 写失败的测试**

```python
import json

from cassis import load_cas_from_json, load_typesystem

from experiments.expkit.synth.candidates import cas

SENT = "de.tudarmstadt.ukp.dkpro.core.api.segmentation.type.Sentence"


def _tiny_candidate(text="Charles came. He left."):
    return {"page": "c7-01", "segment_id": "s", "chapter": 7, "source_file": "x.md", "line_start": 1, "line_end": 2, "text": text,
            "sentences": [{"id": "c7-01:s1", "start": 0, "end": 13}, {"id": "c7-01:s2", "start": 14, "end": 22}],
            "entities": [{"id": "c7-01:e1", "name": "Charles", "type": "person",
                          "mentions": [{"id": "c7-01:m1", "start": 0, "end": 7, "text": "Charles", "type": "person",
                                        "proposed_by": ["annot_a", "annot_b"]}]}],
            "statements": [{"id": "c7-01:001", "subject": "c7-01:e1", "predicate": "left", "object": "early", "kind": "attribute",
                            "qualifiers": {"time": "1660"}, "evidence": {"start": 14, "end": 21, "quote": "He left"},
                            "proposed_by": ["annot_a"]}]}


def test_export_round_trips_through_cassis(tmp_path):
    src, out = tmp_path / "c7-01.json", tmp_path / "out"
    src.write_text(json.dumps(_tiny_candidate()), encoding="utf-8")
    assert cas.export_page(src, out / "c7-01.cas.json") == out / "c7-01.cas.json"
    with open(out / "c7-01.cas.json", "rb") as fh:
        back = load_cas_from_json(fh)
    assert back.get_sofa().sofaString == "Charles came. He left."
    assert [(s.id, s.begin, s.end) for s in back.select(SENT)] == [("c7-01:s1", 0, 13), ("c7-01:s2", 14, 22)]
    m = next(iter(back.select("custom.EntityMention")))
    assert (m.id, m.entity, m.entity_type, m.proposed_by, m.get_covered_text()) == (
        "c7-01:m1", "c7-01:e1", "person", "annot_a;annot_b", "Charles")
    s = next(iter(back.select("custom.Statement")))
    assert (s.id, s.kind, s.subject, s.predicate, s.object, s.time, s.modality, s.begin, s.end) == (
        "c7-01:001", "attribute", "c7-01:e1", "left", "early", "1660", "", 14, 22)


def test_offsets_are_utf16_units_for_non_bmp_text(tmp_path):
    text = "a😀 Charles came. He left."
    src, out = tmp_path / "c7-01.json", tmp_path / "out"
    doc = _tiny_candidate(text)
    doc["sentences"] = [{"id": "c7-01:s1", "start": 0, "end": 16}, {"id": "c7-01:s2", "start": 17, "end": 25}]
    doc["entities"][0]["mentions"][0].update(start=3, end=10)
    src.write_text(json.dumps(doc), encoding="utf-8")
    cas.export_page(src, out / "x.cas.json")
    structures = json.loads((out / "x.cas.json").read_text(encoding="utf-8"))["%FEATURE_STRUCTURES"]
    assert sorted((f["begin"], f["end"]) for f in structures if f.get("%TYPE") == SENT) == [(0, 17), (18, 26)]
    assert [(f["begin"], f["end"]) for f in structures if f.get("%TYPE") == "custom.EntityMention"] == [(4, 11)]


def test_typesystem_has_no_reserved_feature_name(tmp_path):
    xml = cas.write_typesystem(tmp_path / "ts.xml").read_text(encoding="utf-8")
    assert "<name>type</name>" not in xml and "<name>entity_type</name>" in xml
    ts = load_typesystem(xml)
    assert {f.name for f in ts.get_type("custom.EntityMention").features} == {"id", "entity", "entity_type", "proposed_by"}


def test_export_carries_every_sentence_mention_and_statement(tmp_path):
    src, out = tmp_path / "c7-01.json", tmp_path / "out"
    src.write_text(json.dumps(_tiny_candidate()), encoding="utf-8")
    cas.export_page(src, out / "c7-01.cas.json")
    kinds = [f.get("%TYPE") for f in json.loads((out / "c7-01.cas.json").read_text(encoding="utf-8"))["%FEATURE_STRUCTURES"]]
    assert kinds.count(SENT) == 2 and kinds.count("custom.EntityMention") == 1 and kinds.count("custom.Statement") == 1
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_export_cas.py -q`
Expected: FAIL（`ModuleNotFoundError`）

- [ ] **Step 3: 写 `cas_typesystem.xml` 并实现 `cas.py`**

- [ ] **Step 4: 运行确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_export_cas.py -q`
Expected: PASS

---

### Task 13：命令行接线

**Files:**
- Modify: `experiments/expkit/synth/cli_synth.py`
- Test: `tests/test_exp_cli_synth.py`（追加）

**Interfaces:**
- Consumes: Task 10 的 `extract_entities`、`extract_statements`；Task 9 的 `build_candidates`；Task 12 的 `export_page`、`write_typesystem`。
- Produces（子命令）：
  - `extract-entities --windows <目录> --chapters 7,15 --out <原始输出根> [--models] [--roles annot_a,annot_b] [--retries 2] [--concurrency 5] [--pages c7-06,…]`
  - `extract-statements`（参数同上）
  - `candidates --windows <目录> --raw <原始输出根> --out <候选目录> --chapters 7,15 [--roles annot_a,annot_b] [--pages …]`
  - `export-cas --candidates <候选目录> --page c7-10 --out <目录>`：写出 `<目录>/candidate-typesystem.xml` 与 `<目录>/<页块>.cas.json`
- 两个抽取子命令逐角色、逐章调用，各打印一行 `OK <角色>/<步骤>/ch<章>：通过 n、未通过 m、调用 k 次`。`candidates` 把 `build_candidates` 的 `ValueError` 转成 `SystemExit`（产物已经写出）。

- [ ] **Step 1: 追加失败的测试**

```python
def test_cmd_candidates_end_to_end_with_fake_clients(tmp_path, monkeypatch):
    from candidate_fixture import MENTIONS_B, FakeCandidateClient, _mentions, write_windows
    from experiments.expkit.runtime import llm
    windows = write_windows(tmp_path)
    raw, cands = tmp_path / "raw", tmp_path / "candidates"
    models = tmp_path / "models.json"
    models.write_text(json.dumps({"roles": {}}), encoding="utf-8")
    seen = []

    def client_for_role(models, role):
        seen.append(role)
        good = {("entities", "c7-01"): _mentions(MENTIONS_B)} if role == "annot_b" else None   # 两个角色的实体输出要不同
        return FakeCandidateClient(good=good)

    monkeypatch.setattr(llm, "load_models", lambda p: {})
    monkeypatch.setattr(llm, "client_for_role", client_for_role)
    shared = ["--models", str(models), "--windows", str(windows), "--pages", "c7-01"]
    cli_synth.main(["extract-entities", *shared, "--chapters", "7,15", "--out", str(raw)])
    assert seen == ["annot_a", "annot_b"]
    cli_synth.main(["extract-statements", *shared, "--chapters", "7", "--out", str(raw)])
    for role in ("annot_a", "annot_b"):
        assert (raw / role / "entities/ch7/01.json").exists() and (raw / role / "statements/ch7/01.json").exists()
    with pytest.raises(SystemExit, match="c7-02、c15-01"):
        cli_synth.main(["candidates", "--windows", str(windows), "--raw", str(raw), "--out", str(cands), "--chapters", "7,15"])
    manifest = json.loads((cands / "manifest.json").read_text(encoding="utf-8"))
    assert [p["page"] for p in manifest["pages"]] == ["c7-01"] and (cands / "review-ch7.md").exists()


def test_cmd_export_cas(tmp_path):
    from candidate_fixture import candidates_dir_with_page_one
    out = tmp_path / "cas"
    cli_synth.main(["export-cas", "--candidates", str(candidates_dir_with_page_one(tmp_path)),
                    "--page", "c7-01", "--out", str(out)])
    assert (out / "candidate-typesystem.xml").exists() and (out / "c7-01.cas.json").exists()
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_cli_synth.py -q -k "candidates or export_cas"`
Expected: FAIL（子命令不存在，`SystemExit`）

- [ ] **Step 3: 接线**

`cli_synth.py`：模块说明里补上四条用法；新增四个子命令与 `cmd_extract_entities`、`cmd_extract_statements`、`cmd_candidates`、`cmd_export_cas`。

- [ ] **Step 4: 运行确认通过**

Run: `.venv/Scripts/python.exe -m pytest tests/test_exp_cli_synth.py -q`
Expected: PASS

---

### Task 14：在 32 个真实页块上实跑并报告

这一步调真实模型（`annot_a` 走 DeepSeek 接口，`annot_b` 走本机 `claude -p`），要花钱、要用用户的本机登录。**动手前先问用户。**

- [ ] **Step 1: 先跑一页试提示词**

Run:
```bash
.venv/Scripts/python.exe -m experiments.expkit.synth.cli_synth extract-entities --windows experiments/data/windows --chapters 7 --out experiments/data/drafting/raw --pages c7-06
.venv/Scripts/python.exe -m experiments.expkit.synth.cli_synth extract-statements --windows experiments/data/windows --chapters 7 --out experiments/data/drafting/raw --pages c7-06
```
Expected: 两个角色各一行汇总，`未通过 0`。人工看一眼 `raw/annot_a/entities/ch7/06.json` 与 `raw/annot_b/statements/ch7/06.json`：提及带 `context`、断言带 `kind`，没有明显跑偏。提示词要改就改了再重跑这一页（先删掉这一页的四个原始输出文件）。

- [ ] **Step 2: 全量跑**

Run:
```bash
.venv/Scripts/python.exe -m experiments.expkit.synth.cli_synth extract-entities --windows experiments/data/windows --chapters 7,15 --out experiments/data/drafting/raw
.venv/Scripts/python.exe -m experiments.expkit.synth.cli_synth extract-statements --windows experiments/data/windows --chapters 7,15 --out experiments/data/drafting/raw
.venv/Scripts/python.exe -m experiments.expkit.synth.cli_synth candidates --windows experiments/data/windows --raw experiments/data/drafting/raw --out experiments/data/drafting/candidates --chapters 7,15
```
Expected: 前两条每角色每章一行汇总，`未通过 0`（有未通过的重跑同一条命令即可续跑）；第三条正常结束。

- [ ] **Step 3: 报告**

Run:
```bash
.venv/Scripts/python.exe -c "import json; m=json.load(open('experiments/data/drafting/candidates/manifest.json', encoding='utf-8')); t={k: sum(p[k] for p in m['pages']) for k in ('sentences','entities','entities_type_empty','mentions','statements','statements_both')}; print(len(m['pages']), t, m['failed'])"
```
Expected: 第一项是 32，句数合计 645，`failed` 是空列表。把这一行连同各页块条数（`m['pages']`）报给用户，这就是设计说明验收第 2 条要的报告。

- [ ] **Step 4: 全仓库测试**

Run: `.venv/Scripts/python.exe -m pytest -q`
Expected: 全部通过（因环境原因跳过的照旧跳过）

---

### Task 15：导入 INCEpTION 人工核对一次

设计说明验收第 3 条，一次性人工步骤，由用户或用户指定的代理执行。

- [ ] **Step 1: 导出一份**

Run: `.venv/Scripts/python.exe -m experiments.expkit.synth.cli_synth export-cas --candidates experiments/data/drafting/candidates --page c7-06 --out experiments/data/drafting/cas`
Expected: `experiments/data/drafting/cas/c7-06.cas.json` 与 `candidate-typesystem.xml`

- [ ] **Step 2: 按试跑的做法导入 INCEpTION 42.5**

先经 Settings › Layers › Import 导入 `candidate-typesystem.xml`，再导 `c7-06.cas.json`。核对：条数与候选文件一致；提及与断言的字段原样；特意看一处试跑没覆盖的地方——同一位置类型不同的叠放提及。做法与约束见 `docs/superpowers/discussions/2026-12-03-annotation-tools-survey.md` 第 3.3 节。把结果一句话报给用户。

---

## 与设计说明的覆盖对照

| 设计说明 | 任务 |
|---|---|
| 4.2 第 1 步（`context` 必填、组号 `g`、定位规则） | 2、4、10 |
| 4.2 第 2 步（宁拆勿错并、页内合并建议、类型留空） | 6 |
| 4.2 第 3 步（去重提法、撞名附上下文、不硬挂） | 8、10 |
| 4.2 输出格式与校验、原始输出落盘、角色改名 | 2、8、10、11 |
| 4.3 候选文件、编号、`entities.jsonl`、`manifest.json` | 7、9 |
| 4.4 可读稿 | 9 |
| 4.8 CAS 导出 | 12、15 |
| 4.9 解析换库（含基线、匹配、裁判调用的地方） | 1 |
| 第 6 节验收 1（新测试） | 各任务 |
| 第 6 节验收 2（真实数据报告） | 14 |
| 第 6 节验收 3（INCEpTION 核对） | 15 |

## 执行后的变更（2026-12-07 独立评审之后）

任务 1–13 按本计划实现后，经独立评审做了一轮修复。下面几条行为与本计划正文不同，以代码与测试为准；逐条的理由记在执行台账 `.superpowers/sdd/2026-12-07-gold-candidate-generation/progress.md`。

- 被截断的模型输出报错，不再被修复成一份更短却合法的结果（计划 Task 1 的测试原本断言它被修复）。
- 同一处提及被原样列了几遍时并成一条、共用一处；同一处出现给了不同组号才报错（计划写的是两条提及落到同一处即报错）。旧草稿里这种原样重复有 9 处。
- 抽断言的原始输出记录带着它依据的实体清单（`entity_list`）。第 1 步重做过、清单变了，旧的断言输出不再算通过；生成候选时发现这种情况也拒绝并点名。
- `kind` 是 `attribute` 而宾语长得像实体编号时一律报错（计划有「不在清单里的才报错」的例外）。
- 专有名词的判断不算敬称（holiness、majesty 等）、物主代词、民族与城市形容词；`Italian art` 这类类名不算含专有名词，不跨页自动并簇。
- 可读稿用全部页块的实体行（合并建议可以指向别的章）；类型留空的实体单独列一行；合并建议分「同章，审定时须逐条决定」与「跨章，可以不处理」两组。
- `candidates --pages` 只用于空的输出目录或同一批页块的重跑；目录里已有未选页块的候选时拒绝，不动任何文件。
- `cli_synth` 只在 `export-cas` 里才导入 `dkpro-cassis`。
- 基线运行器要求实体有 `name`、关系有 `subject`、`object`、`predicate`。
- `page_entities_from_raw` 在 `build.py`（计划写在 `extract.py`）；`PageEntities` 是数据类，用属性访问。

### 一页试跑之后（2026-12-07，Task 14 只在 `c7-06` 上试跑）

全量 32 页的实跑还没有做，等用户决定。试跑中发现的问题改在下面几处，同样以代码与测试为准。

- 校验重试用尽后不再整页作废：带着条目序号的逐条问题只拒那一条，其余条目保留；被拒的条目连同原因与模型的原话记在原始输出的 `rejected` 与 `manifest.json` 的 `rejected_items`。整份结构不对、输出被截断，或者一条都没留下时，仍按没通过处理。
- 证据引文的定位容许用省略号跳过中间文字（每一段不少于 8 个字符，总跨度不超过 1,200 个字符），也容许空白上的差异（不少于 12 个字符）。候选里记下的引文仍是正文里从起点到终点的一段。
- 关系的主语和宾语是同一个编号时报错。
- `extract-entities` 与 `extract-statements` 增加两个可选参数：`--pages` 只跑这几页，`--only` 只重跑其中的几个角色（抽断言仍按 `--roles` 的两个角色建实体清单）。`--retries` 给负数直接报错。
- 实体提示词改了三轮：写明实体不只是人物和地点（作品、事件、文献、机构、术语都要列）、九类类型各自的含义、出处注里的人名是 `person`、泛指说法与年份日期不列、页眉页脚不列；示例补上作品、事件、文献，以及「姓名相近的不同对象用不同组号、同一对象的两处出现靠 `context` 分清」。
- 抽断言提示词的证据一条加上「不要用省略号把两处不相连的文字接在一起」。
- 第 3 步给模型看的实体清单与可读稿把原文里的换行写成空格：名字跨行时，一行仍是一个实体、一条候选。
- 两个模型的提及按位置配对时，类型相同的一对优先（一个模型把同一处列成两种类型、另一个模型只列一种时，两边都有的那种类型不被拆开）。
- 出处注的口径（用户 2026-12-07 定）：出处注里陈述的史实照常抽，只交待文献出处的作者、书名、页码不列实体，也不据此写断言。两份提示词各加一条规则和一个人造示例；「只交待文献出处」的范围写成研究者或编者的姓名、书名、刊名、卷次、页码、出版年、收藏单位与档案编号。
- 可读稿里每条合并建议所引的半句原文，提及本身跨行时也把换行写成空格。
- 全量 32 页实跑暂缓（用户 2026-12-07 决定）：先在 `c7-06`、`c7-10`、`c15-03`、`c15-12` 四页上把流程与实现调完；候选数量暂不调整。

### 四页试跑之后（2026-12-07，Task 14 的缩小版）

- 抽断言遇到某页第 1 步的实体输出不全或没通过时，这一页跳过并在汇总里点名（多一项 `blocked`），其余页块照常进行；补齐后重跑只做缺的那页。计划 Task 10 原先写的是报错中止。
- 结构校验落在某一条的某个字段上的问题（如这一条的上下文不含提及文字）也按条处置；去掉被拒的条目之后，剩下的条目再校验一遍。
- 出处注的口径由校验兜底（`candidates/notes.py`）：注释行开头一段里「姓名紧跟卷次、年份或页码」这一位置上的提及，报错让模型删掉这一条，删不掉就逐条拒掉并记下原因。实体提示词的「text」一条里也补了出处注的排除写法。
