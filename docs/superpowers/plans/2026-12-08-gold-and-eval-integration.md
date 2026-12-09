# 金标与评测对接（第二期）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 按设计说明第 4.5–4.10 节把抽取金标换成「候选 → 审定记录 → 两张 JSONL」：所有读金标的代码经一个共用模块读新格式，人工审定可以在 INCEpTION 里做，旧的单阶段草稿链删除。

**Architecture:** 建库模块读候选目录与审定记录，产出 `entities.jsonl` 与 `statements.jsonl`（空跑草稿、审定金标两种模式）；`experiments/expkit/gold.py` 是唯一读金标的地方，并把页块内偏移换算成原书行号；实体匹配、规则层、事实保留评分、统计制表、赛后池化、出题与题集检查、裁判校准题集、总控状态都改经它读；INCEpTION 导出补两样审定要用的标注，导出的文件用一条命令转成审定记录。

**Tech Stack:** Python 3.12、pydantic 2、`dkpro-cassis` 0.12；现有评测装置（`expkit/`、`scoring/`、`cli.py`）。

**Spec:** `docs/superpowers/specs/2026-12-05-gold-candidates-and-passage-adjudication-design.md`（4.5 审定记录、4.6 金标与 build-gold、4.7 评分与出题侧、4.8 的「在 INCEpTION 里审定」、4.10 删除与重新生成）。

## Global Constraints

- 不提交、不推送、不建分支或 worktree：全部做完、独立评审并修完重要问题之后，等用户授权再提交。本计划没有提交步骤。
- 全量实跑与人工审定暂缓（用户 2026-12-08）：本计划不调模型，验收用测试夹具与已有的四页真实候选。下面几件事留到全量实跑之后，不在本计划内：按新链路重新生成 32 页的空跑草稿、删除盘上的旧产物、重新生成空跑题集、重跑空跑评分。
- 金标的字段以设计说明 4.6 为准，不留新旧两套字段名的转换层；旧的四张 CSV 的读写代码删除。E2 审计链原样保留：`expkit/audit/`、`scoring/audit_score.py`，以及 `cli_synth` 的 `preannotate`、`diff --only audit`、`apply-audit`。
- 出题只改读法，不改出题规则；题集只取谓词在词表里的关系断言（与旧口径一致，旧的关系表里本来就没有词表外的关系）。
- 金标断言的 `origin` 统一是一个列表：`["c7-10:010"]`、`["c7-10:003", "c7-10:011"]`（并入实体后合并成的断言）、`["added"]`、`["pooled"]`（我的判断：合并后的来源不止一个，统一成列表，读方不必区分两种类型；设计说明 4.6 的样例随之改）。
- 编号：沿用候选的 `{页块}:e{n}`（实体）、`{页块}:m{n}`（提及）、`{页块}:{nnn}`（候选断言）；人工补录的新实体 `{页块}:ne{n}`、新提及 `{页块}:nm{n}`、新断言 `{页块}:n{n}`；池化采纳的断言 `{页块}:p{n}`、新建的实体 `{页块}:pe{n}`。
- 审定记录放在 `experiments/data/gold/`：各页的文件在 `adjudication-pages/<页块>.jsonl`（由 INCEpTION 的导出转成，重新导出后整页替换），主记录文件是 `adjudication-record.jsonl`（手工追加）。读入时先读各页的文件，再读主记录文件。
- 空跑草稿写到 `experiments/data/drafting/synth-draft/`；审定金标 `experiments/data/gold/adjudicated/`；池化金标 `experiments/data/gold/pooled/`。`--mode synth-draft` 不许写进路径里含 `gold` 这一段的目录。
- 测试夹具一律用人造英文短文，不放书稿；测试不得触达真实模型或裁判。书稿文本不得发往外部服务；INCEpTION 一次性实例只绑本机、遥测设为拒绝。
- 偏移按字符计数（码点下标），左闭右开。限定的键只有六个；`polarity: affirmed`、`modality: stated` 等于没写，落盘时不留。
- 中文说明，段落不硬换行，术语首次出现随文解释。文档须脱离其他文件可读。
- 仓库守则 `experiments/AGENTS.md` 四条照办，尤其是「单一终态实现」：不留转发壳、兼容分支和重复清单。

## Review Focus

这是设计说明隐含、但各任务的常规测试最可能漏掉的五种输入。每条在负责它的任务里都有对应的测试。

1. 一个簇跨两章，在两章各配到一个不同的系统实体；断言必须按自己所在的章取配对，不能串章（Task 9 `test_endpoints_are_matched_within_the_chapter_of_the_statement`）。
2. 人工并入两个实体之后，原来分指两者的断言变成同句、同主宾，要并成一条且来源齐全；证据引文在页内多处出现时，补录与池化必须靠 `context` 或页块指明才能定位（Task 5 `test_identical_statements_after_merge_collapse_with_all_origins`、Task 4 `test_added_statement_entity_and_mention_are_grounded_and_validated`、Task 10 `test_apply_requires_a_verdict_and_a_locatable_quote`）。
3. 词表外的关系进实体对答案与事实保留评分，不进三元组指标与单跳题；系统侧标 `unmapped` 的边不计入三元组精确率的分母（Task 9 `test_entity_pair_answer_includes_out_of_vocabulary_relations`、`test_triple_precision_denominator_excludes_system_unmapped_edges`、Task 11 `test_questions_come_from_vocabulary_relations_of_the_gold`）。
4. INCEpTION 导回时标注被拖到别的句上、特征被改、同一实体的几处提及被改成不同的类型、两个勾选栏同时勾上（Task 8 `test_inconsistent_types_and_double_ticks_are_reported`、`test_new_statement_becomes_add_with_grounding_context`）。
5. 候选目录缺页、审定记录引用了不存在的编号、池化审定表留空：都要点名报错，不能静默跳过（Task 3 `test_build_refuses_incomplete_candidates`、Task 4 `test_records_naming_unknown_objects_are_refused`、Task 10 `test_apply_requires_a_verdict_and_a_locatable_quote`）。

## 任务总览

| 任务 | 内容 | 依赖 |
|---|---|---|
| 1 | 读金标模块 `expkit/gold.py` 与测试夹具 | — |
| 2 | 审定记录的结构与读取 | 1 |
| 3 | 建库：空跑草稿模式 | 1 |
| 4 | 建库：审定模式（应用决定、完整性校验） | 2, 3 |
| 5 | 建库：输出、合并后的去重与汇总 | 4 |
| 6 | `build-gold` 子命令（替换旧的） | 5 |
| 7 | INCEpTION 导出补两样标注 | — |
| 8 | INCEpTION 导回转换与 `record-from-cas` | 4, 7 |
| 9 | 评分主链改读：实体匹配、规则层、事实保留评分、统计制表、总控 | 1 |
| 10 | 赛后池化 | 9 |
| 11 | 出题与题集检查 | 1 |
| 12 | 裁判校准题集 | 1 |
| 13 | 删除旧链路（代码、提示词、测试、盘上旧产物） | 6, 9, 11, 12 |
| 14 | 在四页真实候选上走一遍 | 6, 9, 11, 13 |
| 15 | INCEpTION 往返核对一次 | 8 |
| 16 | 文档 | 13, 14, 15 |

测试一律从仓库根运行：`.venv/Scripts/python.exe -m pytest tests/<文件> -q`。`tests/` 没有 `__init__.py`，测试文件里直接 `from gold_fixture import …`、`from candidate_fixture import …` 取共用夹具。Task 9 之所以合成一个任务：`eval`、`report`、`diagnose` 几个入口把实体匹配、规则层、事实保留评分、统计制表串在一起，分开改的话中间状态的测试必然是红的。

---

### Task 1：读金标模块与测试夹具

**Files:**
- Create: `experiments/expkit/gold.py`
- Create: `tests/gold_fixture.py`
- Create: `tests/test_exp_gold.py`
- Modify: `experiments/expkit/synth/candidates/build.py`（`read_pages`、`page_index` 搬走后改为导入）

**Interfaces:**
- Produces:
  - `read_pages(windows_csv: Path, chapter: int) -> list[dict]`、`page_index(page: str) -> str`（从 `candidates/build.py` 原样搬来，那边改为导入）。
  - `page_order(page: str) -> tuple[int, int]`（章、页序，`c7-10` → `(7, 10)`）、`chapter_of(page: str) -> int`。
  - `load_pages(windows_dir: Path, chapters: Sequence[int] | None = None) -> dict[str, dict]`：窗口表里的全部页块，键是页块编号。
  - `line_numbers(page: dict, start: int, end: int) -> tuple[int, int]`：页块内 `[start, end)` 对应原书的起止行号（`line_start` 加上正文里到该位置为止的换行数；`end` 取最后一个字符所在行）。
  - `Gold`（frozen dataclass）：`directory`、`entities`（tuple，4.6 的实体行）、`statements`（tuple，4.6 的断言行）、`chapters`（tuple，升序）；方法 `entity(entity_id)`、`has_entity(entity_id)`、`pages()`、`entities_in(chapter)`、`statements_in(chapter)`、`mentions()`（摊平成 `{"entity": 实体编号, **提及}`）、`graph_edges(vocabulary)`、`vocab_edges(vocabulary)`。
  - `load_gold(gold_dir: Path) -> Gold`；`load_matches(gold_dir: Path) -> list[dict]`；`write_matches(gold_dir: Path, rows)`；`MATCH_COLUMNS = ("track", "system", "run_id", "chapter", "gold_id", "sys_id", "match_type", "tier", "confirmed", "reason")`；`GoldError(ValueError)`。
  - `load_vocabulary() -> set[str]`（读 `experiments/configs/predicates.json`）。

- [ ] **Step 1: 写测试夹具与失败测试**

`tests/gold_fixture.py` 造一个小金标：两章三页（`c7-01`、`c7-02`、`c15-01`），实体 `c7-01:e1`（跨章簇，提及在 `c7-01` 与 `c15-01`）、`c7-01:e2`、`c7-02:e1`，断言若干条（关系、属性、带 `negated`、带 `hypothetical`、词表外谓词各一）。提供 `write_gold(gold_dir, *, matches=None) -> Path`、`GOLD_ENTITIES`、`GOLD_STATEMENTS`、`write_windows(tmp_path) -> Path`（三页的人造窗口表，`c7-01` 的正文三行、`line_start` 为 10）。

`tests/test_exp_gold.py`：

```python
def test_load_gold_reads_two_tables_and_indexes_them(tmp_path):
    gold = load_gold(write_gold(tmp_path / "g"))
    assert gold.chapters == (7, 15) and gold.pages() == ("c7-01", "c7-02", "c15-01")
    assert gold.entity("c7-01:e1")["pages"] == ["c7-01", "c15-01"]
    assert [m["id"] for m in gold.mentions() if m["entity"] == "c7-01:e1"] == ["c7-01:m1", "c15-01:m1"]

def test_chapter_views_split_a_cross_chapter_cluster_into_both_chapters(tmp_path):
    gold = load_gold(write_gold(tmp_path / "g"))
    assert [e["id"] for e in gold.entities_in(15)] == ["c7-01:e1"]
    assert [e["id"] for e in gold.entities_in(7)] == ["c7-01:e1", "c7-01:e2", "c7-02:e1"]
    assert all(s["id"].startswith("c15-") for s in gold.statements_in(15))

def test_graph_edges_exclude_negated_and_hypothetical_and_attributes(tmp_path):
    gold = load_gold(write_gold(tmp_path / "g"))
    edges = {s["id"] for s in gold.graph_edges(load_vocabulary())}
    assert edges == {"c7-01:001", "c7-01:002", "c7-02:001"}          # 003 属性、004 negated、005 hypothetical 不算
    assert {s["id"] for s in gold.vocab_edges(load_vocabulary())} == {"c7-01:001", "c7-01:002"}   # c7-02:001 谓词在词表外

def test_load_gold_names_broken_references_and_duplicates(tmp_path):
    # 主语不是实体编号、关系断言的宾语不是实体编号、断言编号重复、缺文件：各自点名
    ...

def test_line_numbers_map_page_offsets_to_book_lines():
    page = {"line_start": 10, "text": "a\nb\nc"}
    assert line_numbers(page, 0, 1) == (10, 10) and line_numbers(page, 2, 3) == (11, 11) and line_numbers(page, 1, 5) == (10, 12)

def test_matches_table_has_chapter_column_and_round_trips(tmp_path):
    write_matches(tmp_path, [{"track": "", "system": "s", "run_id": "r1", "chapter": 7, "gold_id": "c7-01:e1", "sys_id": "x1",
                              "match_type": "exact", "tier": "", "confirmed": True, "reason": "t"}])
    row = load_matches(tmp_path)[0]
    assert list(row) == list(MATCH_COLUMNS) and row["chapter"] == 7 and row["confirmed"] is True
```

- [ ] **Step 2: 运行测试，确认失败** — `ModuleNotFoundError: No module named 'experiments.expkit.gold'`。

- [ ] **Step 3: 实现 `expkit/gold.py`**

校验（不通过抛 `GoldError`，说明里带文件名与编号）：两份表都在；实体有 `id`、`name`、`type`、`pages`、`mentions`，提及有 `id`、`segment_id`、`start`、`end`、`text`、`type`；实体编号与提及编号不重复；`pages` 等于各处提及所在的页块（去重、按 `page_order` 排序）。断言有 `id`、`segment_id`、`subject`、`predicate`、`object`、`kind`、`qualifiers`、`evidence{start,end,quote}`、`origin`；编号不重复；`subject` 是实体编号；`kind` 为 `relation` 时 `object` 也是实体编号，为 `attribute` 时是非空字符串；`origin` 是非空列表。章从页块编号取。`graph_edges` 取 `kind == "relation"` 且 `qualifiers` 里没有 `polarity == "negated"`、`modality == "hypothetical"` 的断言；`vocab_edges` 再要求 `predicate in vocabulary`。`load_matches` 没有文件返回空表；`chapter` 读成整数、`confirmed` 读成布尔；表头与 `MATCH_COLUMNS` 不同即报错。

- [ ] **Step 4: 运行测试至通过，再跑全仓库测试** — `read_pages` 搬家后候选生成的测试照旧通过。

---

### Task 2：审定记录的结构与读取

**Files:**
- Create: `experiments/expkit/synth/records.py`
- Create: `tests/test_exp_records.py`

**Interfaces:**
- Consumes: Task 1 的 `page_order`。
- Produces:
  - `ACTIONS = ("keep", "edit", "drop", "add", "merge", "keep_apart", "detach", "set_type", "rename", "move")`。
  - `Record`（pydantic，按 `action` 区分）：公共字段 `object`、`action`、`by`、`at`，加 `index`（读入顺序，从 1 起）。附带内容：`edit` → `set`（`subject`、`predicate`、`object`、`kind`、`qualifiers`、`evidence`、`context` 中至少一项）；`add`（断言）→ `statement`（`subject`、`predicate`、`object`、`kind`、`qualifiers`、`evidence`，可选 `context`）；`add`（实体）→ `entity`（`name`、`type`、`mentions`，每处提及 `text` 加可选 `context`）；`add`（提及）→ `mention`（`entity`、`text`，可选 `context`）；`merge` → `into`；`keep_apart` → `from_entity`（JSON 里写 `from`）；`detach` → 无；`set_type` → `type`（九类之一或 `other`）；`rename` → `name`；`move` → `to`。`kind`、限定键与取值沿用 `candidates/schemas.py` 的 `StatementOut` 与 `QualifiersOut`。
  - `Record.object_kind -> str`：`statement`（`{页块}:{数字}`、`{页块}:n{数字}`、`{页块}:p{数字}`）、`entity`（`e`、`ne`、`pe`）、`mention`（`m`、`nm`）。
  - `parse_record(obj: dict, *, where: str) -> Record`；`load_records(record_dir: Path) -> list[Record]`（先 `adjudication-pages/*.jsonl`，按页块顺序；再 `adjudication-record.jsonl`；两处都没有返回空表）。
  - `write_page_records(record_dir: Path, page: str, records: list[dict]) -> Path`。

- [ ] **Step 1: 写失败测试**

```python
def test_every_action_parses_with_its_payload():
    for action in ACTIONS:
        record = parse_record(SAMPLES[action], where="x:1")
        assert record.action == action and record.by and record.at

def test_unknown_action_or_missing_payload_is_named():
    with pytest.raises(ValueError, match="x:3.*merge.*into"):
        parse_record({"object": "c7-01:e1", "action": "merge", "by": "a", "at": "t"}, where="x:3")

def test_object_kind_follows_the_id_shape():
    assert parse_record(SAMPLES["keep"]).object_kind == "statement" and parse_record(SAMPLES["move"]).object_kind == "mention"

def test_records_are_ordered_pages_first_then_main_file(tmp_path):
    # c15-01 的页文件、c7-01 的页文件、主记录文件：读入顺序是 c7-01、c15-01、主记录；index 依次是 1、2、3
    ...

def test_reading_does_not_check_references():
    # 读取只管结构；引用了不存在的编号由建库时报错（Task 4）
    ...
```

- [ ] **Step 2: 运行测试，确认失败。**

- [ ] **Step 3: 实现** — 限定与断言内容的校验直接复用 `StatementOut`、`QualifiersOut`（`add` 的断言与 `edit` 里出现的字段）。`load_records` 对每一行调用 `parse_record`，`where` 写成「文件名:行号」。

- [ ] **Step 4: 运行测试至通过。**

---

### Task 3：建库——空跑草稿模式

**Files:**
- Create: `experiments/expkit/synth/gold_build.py`
- Modify: `tests/gold_fixture.py`（加候选目录的夹具）
- Create: `tests/test_exp_gold_build.py`

**Interfaces:**
- Consumes: Task 1 的 `load_pages`、`read_pages`、`page_order`、`load_vocabulary`；候选目录（`ch{章}/{序号}.json`、`entities.jsonl`、`manifest.json`）。
- Produces:
  - `GoldBuildError(ValueError)`。
  - `build_gold(candidates_dir: Path, out_dir: Path, *, mode: str, windows_dir: Path | None = None, record_dir: Path | None = None, roles: Sequence[str] = ("annot_a", "annot_b"), pages: Sequence[str] | None = None) -> dict`：写出 `entities.jsonl`、`statements.jsonl`、`summary.json`、`build-meta.json`，返回 `summary.json` 的内容。`mode` 取 `synth-draft` 或 `adjudicated`；`pages` 给了就只建这几页（只要求这几页齐全）。
  - `summary` 的键：`mode`、`pages`（页块数）、`entities`、`statements`（`kept_both`、`kept_single`、`edited`、`added`、`pooled`、`dropped`）、`merges`、`rejected_items`。

- [ ] **Step 1: 夹具与失败测试**

`tests/gold_fixture.py` 增加 `write_candidates(tmp_path) -> tuple[Path, Path]`（窗口目录、候选目录）与 `read_candidate(candidates_dir, page) -> dict`：用 `candidate_fixture` 的三页原始输出生成候选（`c7-01` 用现成的夹具，`c7-02` 与 `c15-01` 用 `GOOD` 里那两页的回复）。

```python
def test_synth_draft_keeps_both_model_statements_and_their_entities(tmp_path):
    windows, cands = write_candidates(tmp_path)
    summary = build_gold(cands, tmp_path / "out", mode="synth-draft", windows_dir=windows)
    gold = load_gold(tmp_path / "out")
    both = {s["id"] for s in read_candidate(tmp_path, "c7-01")["statements"] if len(s["proposed_by"]) == 2}
    assert {s["id"] for s in gold.statements if s["id"].startswith("c7-01:")} == both
    assert summary["statements"]["kept_both"] == len(both) and summary["statements"]["added"] == 0

def test_synth_draft_falls_back_to_all_mentions_when_no_shared_mention(tmp_path):
    # 被保留断言引用到的实体没有两个模型都提出的提及时，保留它的全部候选提及
    ...

def test_synth_draft_takes_first_mention_type_for_untyped_entities(tmp_path):
    ...

def test_synth_draft_refuses_to_write_into_gold(tmp_path):
    windows, cands = write_candidates(tmp_path)
    with pytest.raises(GoldBuildError, match="gold"):
        build_gold(cands, tmp_path / "data/gold/adjudicated", mode="synth-draft", windows_dir=windows)

def test_build_refuses_incomplete_candidates(tmp_path):
    # 删掉一个页块的候选文件、或 manifest.json 的 failed 非空：点名页块
    ...

def test_statement_ids_and_origins_follow_candidates(tmp_path):
    # 断言编号等于候选编号；origin 是只含该编号的列表；segment_id 与证据照抄候选
    ...
```

- [ ] **Step 2: 运行测试，确认失败。**

- [ ] **Step 3: 实现空跑草稿模式**

读入全部页块的候选与 `entities.jsonl`（默认簇：`cluster` 列）。保留 `proposed_by` 里两个角色都在的候选断言。簇按默认簇算；一个簇被保留，如果它有至少一处两个模型都提出的提及，或者它被某条保留断言的主语或宾语（换成簇编号之后）引用到。前一种情形只保留双模型都提出的提及；后一种情形若没有双模型共有的提及，保留它的全部候选提及。类型留空的实体临时取首处提及（按位置先后）的类型。`manifest.json` 的 `failed` 非空、或窗口表里有页块没有候选文件，抛 `GoldBuildError` 点名页块。输出格式见 Task 5（这一任务先把实体行与断言行按 4.6 写出来，字段细节由 Task 5 的测试钉住）。

- [ ] **Step 4: 运行测试至通过。**

---

### Task 4：建库——审定模式（应用决定与完整性校验）

**Files:**
- Modify: `experiments/expkit/synth/gold_build.py`
- Modify: `tests/gold_fixture.py`
- Modify: `tests/test_exp_gold_build.py`

**Interfaces:**
- Consumes: Task 2 的 `load_records`、`Record`；接地用 `grounding.find_evidence_span`（证据引文）与 `grounding.find_all_offsets`（提及文字），消歧用可选的 `context`（包含引文的一小段原文，须恰好命中一处）。
- Produces: `build_gold(..., mode="adjudicated", record_dir=...)` 的行为。

规则（设计说明 4.5、4.6）：
- 记录按读入顺序应用；同一对象有多条时以最后一条为准。
- `keep` / `edit` / `drop` 决定一条候选断言；`edit` 的 `set` 整体替换被改的字段（`qualifiers` 给出完整对象；给了 `evidence` 就重新接地，`context` 只用来消歧）；没写 `evidence` 的 `edit` 沿用候选的证据。
- `add` 断言：主语（关系断言还有宾语）须是存在的实体编号；证据引文须能在这一页块定位到（唯一一处，或靠 `context` 筛到一处），否则报错；挂到证据起点所在的那一句。
- `add` 实体：名称、类型必填；每处提及文字按同法定位；新实体自成一簇。`add` 提及：归到已存在的实体。`move` 提及：改归另一个实体。`drop` 提及：删掉。
- `merge`：`object` 并入 `into`，所在的簇随之合并，簇编号取 `into` 所在簇的编号。`keep_apart`：只记下这一对的回答，不并。`detach`：让实体离开当前的簇、自成一簇；它若正是簇编号所在的那个实体，报错并提示改拆另一个成员。`set_type`、`rename` 作用于实体。`drop` 实体：连同它的提及删掉。
- 完整性（不满足即抛 `GoldBuildError`，按页块报出条数）：
  1. 每一条候选断言都要有 `keep`、`edit` 或 `drop` 之一。
  2. 同章的合并建议（候选目录 `entities.jsonl` 的 `merge_suggestions` 里同章的两两一对，算在较前一个实体所在的页块上；跨章的不算）每一对都要有 `merge` 或 `keep_apart`。牵涉到已被 `drop` 的实体的建议不再要求；并入别的实体不能代替对其余建议的回答（它只是把这一对并到了一起）。
  3. 类型留空的实体必须 `set_type`、`drop`，或并入一个有类型的实体。
  4. 断言的主语、宾语所指的实体必须仍然存在（没有被删、也没有一处提及都不剩）。
  5. 提及被 `move` 或 `drop` 之后，证据引文覆盖到这处提及、且仍把原实体当主语或宾语的候选断言，它的最后一条决定必须排在这次 `move` / `drop` 之后；否则报错点名这些断言。

- [ ] **Step 1: 夹具与失败测试**

`tests/gold_fixture.py` 增加 `keep_all_records(candidates_dir) -> list[dict]`（给每一条候选断言生成 `keep`，给每一条同章合并建议生成 `keep_apart`，给每一个类型留空的实体生成 `set_type`），以及 `write_records(record_dir, page_records=None, main_records=None)`。

```python
def test_adjudicated_requires_a_decision_for_every_candidate(tmp_path):
    # 主记录里去掉两条 keep：报错里按页块给出「c7-01 待裁 1 条、c7-02 待裁 1 条」
    ...

def test_edit_replaces_whole_qualifiers_and_regrounds_evidence(tmp_path): ...
def test_drop_removes_a_statement_and_counts_it(tmp_path): ...
def test_added_statement_entity_and_mention_are_grounded_and_validated(tmp_path):
    # 同一句话里出现两次的引文：不带 context 报错，带的 context 对上两处也报错，对上一处通过
    ...

def test_merge_unions_clusters_and_repoints_statements(tmp_path): ...
def test_keep_apart_records_the_decision_without_merging(tmp_path): ...
def test_detach_makes_an_entity_its_own_cluster_and_refuses_on_representative(tmp_path): ...
def test_set_type_and_rename_apply_to_the_entity(tmp_path): ...
def test_move_mention_requires_redeciding_statements_whose_evidence_covers_it(tmp_path):
    # 先 move、后 keep 的那条通过；只在那次 move 之前 keep 过的那条被点名
    ...

def test_same_chapter_merge_suggestions_need_a_decision(tmp_path): ...
def test_untyped_entities_must_be_typed_dropped_or_merged(tmp_path): ...
def test_dropped_entity_forbids_statements_still_pointing_at_it(tmp_path): ...
def test_later_record_wins_for_the_same_object(tmp_path): ...
def test_records_from_inception_pages_come_before_manual_records(tmp_path): ...
def test_records_naming_unknown_objects_are_refused(tmp_path): ...
```

- [ ] **Step 2: 运行测试，确认失败**（`build_gold` 现在对 `adjudicated` 抛「未实现」）。

- [ ] **Step 3: 实现** — 内部状态用普通字典：每页的实体（编号、名称、类型、提及）、候选断言（加 `decision`、`decision_index`、改写后的内容）、并查集（父节点初值取默认簇编号）。实体编号里的章与页用 `page_order` 排序；补录的新编号 `{页块}:ne3` 这类按（页块先后、数字）排在同类之后。

- [ ] **Step 4: 运行测试至通过。**

---

### Task 5：建库——输出、合并后的去重与汇总

**Files:**
- Modify: `experiments/expkit/synth/gold_build.py`
- Modify: `tests/test_exp_gold_build.py`

- [ ] **Step 1: 写失败测试**

```python
def test_identical_statements_after_merge_collapse_with_all_origins(tmp_path):
    # 并入两个实体之后两条断言同句、同主宾、同谓词、同限定：只留一条，id 取较前的候选编号，origin 记两个编号
    ...

def test_gold_tables_match_design_4_6(tmp_path):
    # 实体行恰好是 id、name、type、pages、mentions；提及恰好是 id、segment_id、start、end、text、type；
    # 断言行恰好是 id、segment_id、subject、predicate、object、kind、qualifiers、evidence、origin；
    # 跨章簇的 pages 是 ["c7-01", "c15-01"]；evidence.quote 等于正文在 start 到 end 之间的切片
    ...

def test_summary_counts_origins(tmp_path):
    # kept_both、kept_single、edited、added、dropped、merges 各是多少
    ...

def test_build_is_deterministic(tmp_path):
    # 同样的输入跑两遍，两份文件的字节相同
    ...
```

- [ ] **Step 2: 运行测试，确认失败。**

- [ ] **Step 3: 实现** — 簇编号是代表实体的编号（默认簇取 `entities.jsonl` 的 `cluster`，并入后取 `into` 所在簇的编号）；簇的名称与类型取代表实体的。断言的主语、宾语换成簇编号；按（页块、证据起点所在的句、主语、谓词、宾语、限定）去重；`id` 取来源里较前的候选编号，`origin` 是全部来源。排序：实体按簇编号，断言按（页块、证据起点、编号）。`build-meta.json` 记 `mode`、`candidates`、`records`、`windows`、`built_at`。

- [ ] **Step 4: 运行测试至通过。**

---

### Task 6：`build-gold` 子命令

**Files:**
- Modify: `experiments/expkit/synth/cli_synth.py`（`cmd_build_gold` 与参数；旧的实现与 `deriver` 的调用删掉，`deriver.py` 本身留到 Task 13 一起删）
- Modify: `tests/test_exp_cli_synth.py`

**Interfaces:**
- `build-gold --candidates <目录> --out <目录> --mode {synth-draft,adjudicated} [--windows <窗口目录>] [--records <记录目录>] [--roles annot_a,annot_b] [--pages c7-06,c7-10]`。`--windows` 缺省 `text_windows.DEFAULT_WINDOWS_DIR`；`--records` 缺省 `experiments/data/gold`；`--out` 缺省按模式取空跑草稿目录或审定金标目录。

- [ ] **Step 1: 写失败测试**

```python
def test_cmd_build_gold_synth_draft_writes_two_tables(tmp_path): ...
def test_cmd_build_gold_adjudicated_names_pending_pages(tmp_path, capsys):
    # 记录不全：SystemExit，输出里有「待裁」与页块
    ...

def test_cmd_build_gold_adjudicated_writes_gold_and_summary(tmp_path): ...
```

- [ ] **Step 2: 运行测试，确认失败。**

- [ ] **Step 3: 实现并替换旧的 `test_cmd_build_gold_synth_draft_and_gold_dir_guard`。**

- [ ] **Step 4: 运行 `tests/test_exp_cli_synth.py` 至通过（旧的 extract、diff --only windows 用例此时还在，不动）。**

---

### Task 7：INCEpTION 导出补两样标注

**Files:**
- Modify: `experiments/expkit/synth/candidates/cas_typesystem.xml`
- Modify: `experiments/expkit/synth/candidates/cas.py`
- Modify: `experiments/expkit/synth/cli_synth.py`（`export-cas` 把候选目录的 `entities.jsonl` 交给导出）
- Modify: `tests/test_exp_export_cas.py`

**Interfaces:**
- Produces: `export_page(candidate_json: Path, out_json: Path, *, suggestions: Sequence[dict] = ()) -> Path`；每条建议是 `{"first": 实体编号, "second": 实体编号}`。类型系统新增：`custom.Statement` 的布尔特征 `keep`；新类型 `custom.MergeSuggestion`（锚在句上）与特征 `first`、`second`、`summary`（如「c7-06:e31 Henri IV ← c7-06:e11 the King」）、`merge`、`keep_apart`（都是布尔）。`export-cas` 只导出 `first` 在本页的同章建议。

- [ ] **Step 1: 写失败测试**

```python
def test_typesystem_has_keep_flag_and_merge_suggestion_type(tmp_path): ...
def test_export_marks_merge_suggestions_once_on_the_first_entity_page(tmp_path): ...
def test_export_ignores_cross_chapter_and_other_pages_suggestions(tmp_path): ...
```

- [ ] **Step 2: 运行测试，确认失败。**

- [ ] **Step 3: 实现** — `MergeSuggestion` 的区间取 `first` 的首处提及所在的那一句；断言带 `keep` 勾选栏，合并建议带 `merge` 与 `keep_apart` 两个勾选栏。

- [ ] **Step 4: 运行测试至通过。**

---

### Task 8：INCEpTION 导回转换与 `record-from-cas`

**Files:**
- Create: `experiments/expkit/synth/cas_records.py`
- Modify: `experiments/expkit/synth/cli_synth.py`
- Create: `tests/test_exp_cas_records.py`

**Interfaces:**
- Consumes: Task 7 的类型系统；Task 2 的记录结构。
- Produces:
  - `records_from_cas(candidate: dict, cas_json: Path, *, by: str, at: str) -> list[dict]`：把一个页块在 INCEpTION 里导出的 UIMA CAS JSON 转成审定记录（字典，尚未加 `by`、`at` 之外的校验）。
  - `record-from-cas --candidates <目录> --page <页块> --cas <导出的文件> --by <审定人> [--at <时间>] [--out <记录目录>]`：写出 `adjudication-pages/<页块>.jsonl`（整页替换）。

对应关系（设计说明 4.8）：
- 候选断言在导出里找不到 → `drop`。找到了且 `kind`、主语、谓词、宾语、六个限定、证据引文有任何不同 → `edit`，`set` 只放改过的字段（六个限定合成一个 `qualifiers` 对象；证据引文改了就放 `evidence`，引文在页内出现多处时再放标注所盖那一句作 `context`）。没改且勾了 `keep` → `keep`；没改也没勾 → 不产生记录。
- 编号为空的新 `custom.Statement` → `add`，编号顺次起 `{页块}:n{k}`。
- 提及不见了 → 提及的 `drop`；`entity` 变了 → `move`；编号为空的新 `custom.EntityMention` → 先给新实体 `add`（`entity` 是没见过的编号时；名称取提及文字，类型取 `entity_type`）再给提及 `add`。
- 一个实体剩下的提及里 `entity_type` 只有一种非空取值、且与候选里的类型不同 → `set_type`；出现不止一种 → 报错。
- `custom.MergeSuggestion`：勾了 `merge` → `merge`（`second` 并入 `first`）；勾了 `keep_apart` → `keep_apart`；都勾了 → 报错。
- 导出的正文与候选的正文不同 → 报错。

- [ ] **Step 1: 写失败测试**

测试用 `dkpro-cassis` 在导出的 CAS 上直接改（模拟人在 INCEpTION 里的操作），不依赖 INCEpTION。

```python
def test_untouched_unflagged_candidate_produces_no_record(tmp_path): ...
def test_keep_flag_becomes_keep(tmp_path): ...
def test_changed_feature_becomes_edit_with_only_changed_fields(tmp_path): ...
def test_deleted_statement_becomes_drop(tmp_path): ...
def test_new_statement_becomes_add_with_grounding_context(tmp_path): ...
def test_mention_move_drop_add_and_entity_type_changes_become_records(tmp_path): ...
def test_merge_suggestion_ticks_become_merge_or_keep_apart(tmp_path): ...
def test_inconsistent_types_and_double_ticks_are_reported(tmp_path): ...
def test_text_mismatch_is_refused(tmp_path): ...
def test_edited_cas_round_trips_into_gold(tmp_path):
    # 勾 keep、改一条、删一条、补一条、并入一对：转成记录后 build_gold --mode adjudicated 通过，金标与这些操作一致
    ...

def test_cmd_record_from_cas_replaces_the_page_file(tmp_path): ...
```

- [ ] **Step 2: 运行测试，确认失败。**

- [ ] **Step 3: 实现。**

- [ ] **Step 4: 运行测试至通过，再跑全仓库测试。**

---

### Task 9：评分主链改读（实体匹配、规则层、事实保留评分、统计制表、总控）

**Files:**
- Modify: `experiments/expkit/match/match_table.py`、`experiments/expkit/match/cli_match.py`、`experiments/expkit/match/matching.py`
- Modify: `experiments/scoring/rule_layer.py`、`experiments/expkit/analysis/metrics.py`、`experiments/scoring/fact_retention.py`、`experiments/scoring/report_tables.py`
- Modify: `experiments/expkit/stability/perturb_match.py`、`experiments/scoring/stability.py`（它们把运行目录的实体包成金标形状喂给匹配器）
- Modify: `experiments/cli.py`（`GOLD_SUBDIR_BY_VERSION`、`cmd_status`、`cmd_eval`、`cmd_report`、`cmd_diagnose`、`cmd_lint_qa` 的缺省目录）
- Modify tests: `test_exp_match_table.py`、`test_exp_matching.py`、`test_exp_rule_layer_cli.py`、`test_exp_metrics_relations.py`、`test_exp_metrics_entities.py`、`test_exp_scoring_outcomes.py`、`test_exp_fact_retention.py`、`test_exp_report_tables.py`、`test_exp_cli_entry_points.py`、`test_exp_refactor_eswa.py`、`test_exp_closed_loop_route2.py`、`test_exp_ours_window_provenance.py`、`test_exp_stability.py`、`test_exp_perturb_match.py`

动手前把上面每个模块整文件读完。各处原来的字段名（`gold_id`、`subj_gold_id`、`pred`、`segment_ids`、`aliases_in_window`、`statement_kind` 等）全部换成 4.6 的名字，不留转换层；`dir`、`symmetric` 两列不再读，对称性查谓词表。

**Interfaces:**
- Consumes: Task 1 的 `Gold`、`load_gold`、`load_matches`、`write_matches`、`MATCH_COLUMNS`、`load_vocabulary`、`load_pages`。
- Produces:
  - `match_table.chapter_groups(gold: Gold) -> list[tuple[int, dict[str, dict]]]`：按章分组，一个簇在哪些章有页块就进哪些章的组。删掉 `infer_gold_chapter`、`partition_gold_by_window`。
  - `match_table.confirmed_pairs_for_run(matches, system, run_id, sys_entities, *, track="", gold_entities=None, chapter=None, allow_empty_landed=False)`：给了 `chapter` 只取该章的行；拒评的说明里带上章。
  - `cli_match.match_all_runs(...)`：签名不变。逐章各匹配一次；匹配表每行带 `chapter`；继承既有人工确认时按（轨、系统、轮、章、金标编号、系统编号）对上。
  - `matching.match_entities_funnel(gold, sys_entities, *, …, gold_edges=None, …)`：金标侧的实体行就是 4.6 的行（别名取 `name` 与各处提及的 `text`，另可带 `aliases`、`name_zh`，供 E4 把运行目录实体当对照侧用）；`gold_relations` 改名 `gold_edges`，行用 `subject`、`object`、`predicate`。
  - `rule_layer.window_entity_groups(run_dir, windows_dir, gold: Gold, matches, entities, *, track="")`；`rule_layer.score_run(run_dir, gold: Gold, matches, windows_dir=None, …)`。关系、三元组、限定三项都逐章算：金标侧取该章页块上的断言，配对取该章的，系统侧取投影到该章窗口的关系；系统一侧按全窗口去重后再算假阳性（全书归并的系统里同一条关系会落进两章的窗口）；再与实体分一样微平均聚合。
  - `report_tables.load_segment_context(gold_dir, windows_dir) -> dict`（签名不变，键里的金标内容换成 `Gold` 与页块）；`segment_counts_for_run`、`diagnose_run_errors` 里把金标断言端点映射到系统实体时，按断言所在章取该章的配对。
  - `cli.GOLD_SUBDIR_BY_VERSION`：`synth-draft` → `drafting/synth-draft`，`adjudicated` → `gold/adjudicated`，`pooled` → `gold/pooled`。`cmd_status` 第一段不再读旧的审定表，只看各版本目录里有没有 `entities.jsonl`、`statements.jsonl`、`entity_matches.csv`；`cmd_diagnose`、`cmd_lint_qa` 的缺省 `--gold` 改成新的空跑草稿目录。

计分口径（设计说明 4.6）：
- 实体对指标用全部成立的图谱边（`Gold.graph_edges`），含词表外的关系；三元组指标只用其中谓词在词表里的（`Gold.vocab_edges`），系统侧谓词为 `unmapped` 的边不计入三元组精确率的分母，占比照常在结构有效性栏披露。
- 限定准确率按（主语系统编号、谓词代码、宾语系统编号）配对，只统计金标 `qualifiers` 非空的断言。
- 事实保留评分用全部断言（含否定、设想、存疑的），每条断言用它所在章的配对把端点映射到系统实体。

- [ ] **Step 1: 匹配表与实体匹配（先写失败测试）**

`tests/test_exp_match_table.py` 重写，`tests/test_exp_matching.py` 的金标夹具换成 `gold_fixture.write_gold`：

```python
def test_chapter_groups_put_a_cross_chapter_cluster_in_both_chapters(tmp_path): ...
def test_confirmed_pairs_are_taken_per_chapter_and_track(tmp_path): ...
def test_no_confirmed_pair_in_a_chapter_is_refused_by_name(tmp_path): ...

def test_match_table_carries_chapter_and_matches_a_cross_chapter_cluster_in_each(tmp_path): ...
def test_matching_takes_aliases_from_mentions_and_edges_by_new_names(tmp_path): ...
```

- [ ] **Step 2: 实现 (a)(b)，跑这两个测试文件至通过。**

- [ ] **Step 3: 规则层与指标（先写失败测试）**

```python
def test_endpoints_are_matched_within_the_chapter_of_the_statement(tmp_path):
    # 跨章簇在第 7 章配到 x1、在第 15 章配到 x9：两章的断言各用各的配对
    ...

def test_entity_pair_answer_includes_out_of_vocabulary_relations(tmp_path): ...
def test_triple_precision_denominator_excludes_system_unmapped_edges(tmp_path): ...
def test_graph_edges_exclude_negated_and_hypothetical(tmp_path): ...
def test_qualifier_accuracy_pairs_by_subject_predicate_object_and_skips_unqualified_gold(tmp_path): ...
```

- [ ] **Step 4: 实现 (c)**，跑 `test_exp_rule_layer_cli.py` 与三个 `test_exp_metrics_*.py`、`test_exp_scoring_outcomes.py` 至通过。

- [ ] **Step 5: 事实保留评分、统计制表、总控（先写失败测试）**

```python
def test_fact_retention_scores_every_statement_with_its_own_chapter_pairs(tmp_path): ...
def test_segment_counts_take_each_statement_chapter_pairs(tmp_path): ...
def test_diagnose_reports_unmatched_endpoints_per_chapter(tmp_path): ...
def test_status_reports_the_two_tables_and_matches_per_version(tmp_path): ...
```

- [ ] **Step 6: 实现 (d)(e)(f)**，把 `test_exp_cli_entry_points.py` 的 `_write_small_experiment` 等夹具换成新格式，跑全仓库测试至通过。

---

### Task 10：赛后池化

**Files:**
- Modify: `experiments/expkit/synth/blind_pool.py`
- Modify: `tests/test_exp_blind_pool.py`、`tests/test_exp_closed_loop_route2.py`（用到池化的部分）

**Interfaces:**
- Consumes: Task 1 的 `Gold`、`load_matches`、`write_matches`、`load_pages`；Task 9 的 `match_table.confirmed_pairs_for_run`。
- Produces:
  - `build_blind_pool(runs_dirs, gold_dir, windows_dir, out_dir, *, max_per_system=25, seed=20261124) -> dict`（签名不变）。金标侧用 `Gold.graph_edges` 判断哪些系统实体对已被覆盖。
  - 审定表的列：`pool_id`、`subj_name`、`obj_name`、`subj_type`、`obj_type`、`predicate`、`evidence_page`、`evidence_quote`、`human_verdict`、`canonical_pred`、`notes`。去掉 `context_note`（它取自带边描述的系统，只有本系统有，会暴露身份）。`evidence_page` 与 `evidence_quote` 由程序预填：按主宾的名称与别名在页块里找两者同句共现的句子，取最先找到的那一页那一句；找不到就留空。
  - `apply_blind_pool(sheet_csv, secret_json, gold_v1_dir, out_gold_v1_1_dir, *, runs_root=None, windows_dir=None) -> dict`（签名不变）。输出目录是完整的一份金标：`entities.jsonl`、`statements.jsonl` 是审定金标加上采纳的记录，`entity_matches.csv` 是审定金标的匹配表加上新补的配对，另写 `blind_pool_audit.json`。

规则（设计说明 4.6）：
- `human_verdict` 留空或不是 `accept` / `reject` 即报错并点名 `pool_id`。
- 采纳的每一行必须有能定位的证据：`evidence_page` 是窗口表里有的页块，`evidence_quote` 能在该页块正文里定位到（恰好一处；否则报错）。采纳的断言记 `segment_id`、证据的起止与引文、`kind: "relation"`、`qualifiers: {}`、`origin: ["pooled"]`，编号 `{页块}:p{n}`；谓词在词表里就记代码，不在就记 `canonical_pred` 原文。
- 端点：贡献方那一轮里该系统实体已经配到了哪个金标实体，就沿用它；没配到的，按归一化名称找同名的金标实体；都没有就新建 `{页块}:pe{n}`，并用它的名称在证据所在句里的出现作为第一处提及（名称在该句找不到就报错）。
- 给每个贡献方补配对（`confirmed`、`reason` 写 `blind_pool:<pool_id>`、带 `track` 与 `chapter`），一章之内一对一，已被占用的不重复配；未进池的轮次按名称与别名恰好找到一个未占用的系统实体时传播（沿用现有做法）。

- [ ] **Step 1: 写失败测试**

```python
def test_blind_sheet_has_prefilled_evidence_and_no_system_context(tmp_path): ...
def test_build_uses_gold_graph_edges_and_per_chapter_pairs(tmp_path): ...
def test_apply_requires_a_verdict_and_a_locatable_quote(tmp_path): ...
def test_accepted_items_become_pooled_statements_with_evidence(tmp_path): ...
def test_pooled_gold_is_a_superset_of_adjudicated(tmp_path): ...
def test_new_match_rows_carry_track_and_chapter(tmp_path): ...
def test_apply_propagates_new_entity_match_to_unsampled_systems(tmp_path): ...
def test_build_stops_when_no_confirmed_pair_reaches_a_chapter(tmp_path): ...
```

- [ ] **Step 2: 运行测试，确认失败。**

- [ ] **Step 3: 实现** — 系统一律用匹配表里的 `system` 加 `track` 两列称呼，不再用 `track/system` 拼起来的名字查表。

- [ ] **Step 4: 运行测试至通过。**

---

### Task 11：出题与题集检查

**Files:**
- Modify: `experiments/expkit/qa/qa_gen.py`、`experiments/expkit/qa/qa_lint.py`、`experiments/expkit/qa/qa.py`（只改读进来的行的字段名）
- Modify: `tests/test_exp_qa_gen.py`、`tests/test_exp_qa_lint.py`

**Interfaces:**
- Consumes: Task 1 的 `load_gold`、`load_vocabulary`、`line_numbers`、`load_pages`。
- Produces:
  - `qa_gen.generate_from_gold(gold_dir, windows_dir, out, counts, seed, *, sources_root=None, chapters=(7, 15)) -> list[dict]`（原 `generate_from_window_gold` 改名）。实体的别名取 `name` 与各处提及的 `text`；段归属取 `pages` 与提及的 `segment_id`；关系行由谓词在词表里的关系断言改写而成（`symmetric` 查谓词表，限定取自 `qualifiers`）；证据的 `source_file`、`source_span` 由断言证据的页块内偏移经 `line_numbers` 换算。`sources_root`（整章原书）只留给无据题的共现检查。
  - `qa.meta.json` 的 `gold_sha256` 改记 `entities.jsonl` 与 `statements.jsonl` 两个文件的哈希；题的 `provenance.kb_refs` 记金标断言编号。
  - `qa_lint.lint_qa_dataset(qa_path, *, gold_dir=None)`：给了金标目录而目录或文件不在就报错，不再静默跳过后三类检查；`--gold` 的缺省值改成新的空跑草稿目录。
  - 出题规则不变：题型、配额、准入条件（单跳只用模板里的谓词、只取肯定且来源可定位的关系）都照旧。

- [ ] **Step 1: 写失败测试**

```python
def test_questions_come_from_vocabulary_relations_of_the_gold(tmp_path): ...
def test_evidence_lines_come_from_page_offsets(tmp_path): ...
def test_meta_records_the_hash_of_the_two_tables(tmp_path): ...
def test_lint_checks_single_source_questions_against_statement_ids(tmp_path): ...
def test_lint_refuses_a_missing_gold_directory(tmp_path): ...
```

- [ ] **Step 2: 运行测试，确认失败。**

- [ ] **Step 3: 实现**，跑这两个测试文件至通过。

---

### Task 12：裁判校准题集

**Files:**
- Modify: `experiments/expkit/synth/calibration_set.py`、`experiments/expkit/synth/cli_synth.py`（`calibration` 子命令）
- Modify: `tests/test_exp_calibration_set.py`、`tests/test_exp_cli_synth.py`

**Interfaces:**
- Produces: `build_calibration_set(merged_dir, qa, out, quotas=None, resolver=None, *, qa_answers=None, gold_dir=None)`。事实保留那一档改从空跑草稿金标的 `statements.jsonl` 取（`evidence.quote`、主宾、谓词、限定）；证据支持、限定保持、引证有效三档照旧读 E2 的 `merged-relations.csv`、`merged-statements.csv`。`calibration --gold` 缺省新的空跑草稿目录。

- [ ] **Step 1: 写失败测试**

```python
def test_fact_retention_quota_comes_from_the_dry_run_gold(tmp_path): ...
def test_calibration_names_a_missing_dry_run_gold(tmp_path): ...
```

- [ ] **Step 2: 运行测试，确认失败。**

- [ ] **Step 3: 实现**，跑这两个测试文件至通过。

---

### Task 13：删除旧链路

**Files:**
- Delete: `experiments/expkit/synth/preannotate.py`、`experiments/expkit/synth/diff.py`、`experiments/expkit/synth/deriver.py`、`experiments/configs/prompts/preannotate/extract.md`、`tests/test_exp_deriver.py`、`tests/fixtures/extract-regression-cases.json`（里面有书稿片段）
- Modify: `experiments/expkit/synth/cli_synth.py`（删 `extract` 子命令、`diff` 的窗口分支与 `--only windows`、`--windows`、必填的 `--chapters`；模块说明重写）、`experiments/expkit/synth/grounding.py`（只被旧链用、建库也没用上的函数删掉）、`experiments/expkit/__init__.py`、`experiments/expkit/entity_types.py`、`experiments/expkit/runtime/batch.py`、`experiments/runners/common.py`（提到窗口草稿的说明）
- Modify tests: `tests/test_exp_cli_synth.py`（删 extract 两个、diff --only windows 一个；`FakeClient` 只留审计用）、`tests/test_exp_preannotate.py`（删七个窗口抽取用例；`test_exp_preannotate_concurrency_plumbing` 里对 `synth.preannotate.extract_windows` 的替换去掉）、`tests/test_exp_diff.py`（删四个窗口比对用例）、`tests/test_exp_grounding.py`、`tests/test_exp_window_scope.py:141`（读旧四表的用例）、`tests/test_exp_calibration_set.py:38`（Task 12 已改）

盘上的旧产物（`experiments/data/drafting/drafts/`、`experiments/data/drafting/synth/`、`experiments/data/drafting/adapted-synth-draft/`，以及旧格式的 `experiments/data/output/scores/synth-draft/`、`experiments/data/output/reports/synth-draft/`）这一任务不删：它们都未入库、已核实没有人工成果，删掉之后没法再生成（旧代码已删），而接替它们的 32 页空跑草稿要等全量实跑。所以留到那时随新产物一起换，见本计划末尾「全量实跑之后的收尾」。

E2 审计链原样保留：`expkit/audit/`、`scoring/audit_score.py`、`cli_synth` 的 `preannotate`、`diff`（只剩审计）、`apply-audit`，配置 `layers.json`、`preannotate.json`、`audit.md`。`text_windows.py` 与 `windows` 子命令是冻结窗口的生成器，保留。

- [ ] **Step 1: 代码** — 按上面的清单删；`grep` 确认没有残留的导入与提到旧链的说明（`synth.preannotate`、`synth.diff`、`deriver`、`extract_windows`、`diff_windows`、`adapted-synth-draft`、`review-windows`、`cluster-draft`、`merged-windows`、`derive_gold_v3`）。
- [ ] **Step 2: 测试** — 删掉对应用例，跑全仓库测试至通过。

---

### Task 14：在四页真实候选上走一遍

不调模型。用的是已有的四页候选 `experiments/data/drafting/candidates-trial/`（`c7-06`、`c7-10`、`c15-03`、`c15-12`）。

- [ ] **Step 1: 建空跑草稿**

Run:
```bash
PYTHONPATH=. PYTHONIOENCODING=utf-8 .venv/Scripts/python.exe -m experiments.expkit.synth.cli_synth build-gold --candidates experiments/data/drafting/candidates-trial --windows experiments/data/windows --pages c7-06,c7-10,c15-03,c15-12 --mode synth-draft --out experiments/data/drafting/synth-draft-trial
```
Expected: 正常结束；目录里有 `entities.jsonl`、`statements.jsonl`、`summary.json`、`build-meta.json`；`load_gold` 读得回来；断言全部是两个模型都提出的候选（四页共 51 条）。

- [ ] **Step 2: 出题与题集检查**

Run: `qa_gen` 以这个目录为金标、题集写到仓库外的临时目录；再跑 `qa_lint --gold` 指向它。
Expected: 两个命令都正常结束；把题数、各题型条数与检查结果记下来报给用户（金标只有四页，题数远少于配额属正常）。

- [ ] **Step 3: 全仓库测试通过。**

---

### Task 15：INCEpTION 往返核对一次

一次性的人工步骤，由执行者自己用脚本操作。用 `candidate_fixture` 的人造夹具页（不是书稿）。

- [ ] **Step 1: 起一次性实例** — 镜像 `ghcr.io/inception-project/inception:42.5`，只绑 `127.0.0.1`，遥测设为拒绝；做法沿用 12-07 的脚本。
- [ ] **Step 2: 导入** — 先经 Settings › Layers › Import 导入新的类型系统，再导入夹具页的候选 CAS。
- [ ] **Step 3: 在标注页里做六个操作** — 给一条候选断言勾 `keep`；改另一条的 `predicate`；删掉一条；在一句上新建一条断言并填齐特征（编号留空）；给一条合并建议勾 `merge`；把一处提及的 `entity_type` 改掉。
- [ ] **Step 4: 导出并转换** — 在标注页的工具栏点 Export document（格式选 UIMA CAS JSON 0.4.0）导出该文档——文档行里的 Export 下载的是原文件，不带标注；`record-from-cas --by <名字>` 转成记录。
Expected: 记录里恰好是对应的六种记录（`keep`、`edit`、`drop`、`add`、`merge`、`set_type`），编号与特征同导出前一致；未动的候选没有记录。
- [ ] **Step 5: 建库** — 给其余候选补 `keep` 记录后 `build-gold --mode adjudicated`，核对金标与这六个操作一致。
- [ ] **Step 6: 收尾** — 停实例、删容器与卷；临时目录里的书稿副本（如有）删掉；结果一句话报给用户，读起来不顺的地方如实记下。

---

### Task 16：文档

**Files:**
- Modify: `experiments/README.md`（流程图节点与第 1 节的方法、命令、目录说明里凡提到 `extract`、`diff --only windows`、`review-windows-*`、`cluster-draft.csv`、`adapted-synth-draft`、四表的地方）
- Modify: `docs/experiments/runbooks/RUNBOOK-Stage1-Run.md`、`RUNBOOK-Stage1-Dryrun.md`、`RUNBOOK-Stage2-Gold-and-Eval.md`
- Modify: `experiments/data/README.md`、`experiments/data/drafting/README.md`、`experiments/data/gold/README.md`
- Modify: `GLOSSARY.md`、`docs/experiments/ANALYSIS-PLAN.md`、`experiments/log.md`（只追加一条）
- Modify: 设计说明（第 7 节写明顺序调整与留到全量实跑之后的三件事；4.6 的 `origin` 改成列表）

- [ ] **Step 1** — 三份运行手册按新链路重写涉及抽取金标的段落：候选生成（两条调模型的命令加 `candidates`）→ 导进 INCEpTION 审定 → `record-from-cas` → `build-gold --mode adjudicated`；空跑是 `build-gold --mode synth-draft`；校准题集加 `--gold`。
- [ ] **Step 2** — `experiments/data/gold/README.md` 写清审定记录目录的两个位置、`pooled/` 的内容，并把「120 题禁止重生成」改成「正式题集禁止重生成；绑定空跑草稿的空跑题集随空跑草稿重生成」。
- [ ] **Step 3** — `ANALYSIS-PLAN.md` 的口径修订记录加一条（单断言表带来的三条计分边界对齐）；`log.md` 追加一条；`GLOSSARY.md` 把 `synth-draft` 的措辞改成「两个模型都提出的候选」。
- [ ] **Step 4** — 全仓库测试通过；`grep` 确认现行文档里没有旧链路的命令与文件名（归档性的 `log.md`、`protocols/`、历史规格书除外）。

---

## 与设计说明的覆盖对照

| 设计说明 | 任务 |
|---|---|
| 4.5 审定记录（十一种动作、完整性要求、迁走提及后的重新决定） | 2、4 |
| 4.6 两张 JSONL、`origin`、`summary.json`、build-gold 两种模式 | 3、4、5、6 |
| 4.6 池化（同一张断言表、盲审表证据列与预填、`gold/pooled`） | 10 |
| 4.7 共用读取模块、按章分组与 `chapter` 列、八处改读、删四表读写 | 1、9、10、11、12、13 |
| 4.8 CAS 导出与在 INCEpTION 里审定 | 7、8、15 |
| 4.10 删除（代码与测试）；重新生成与盘上旧产物的删除留到全量实跑之后 | 13 |
| 第 6 节验收 1（新测试） | 各任务 |
| 第 6 节验收 5（文档） | 16 |

## 全量实跑之后的收尾（不在本计划内）

1. 全量实跑：`extract-entities`、`extract-statements`、`candidates` 跑满 32 页（四页已有原始输出，会跳过）。
2. `build-gold --mode synth-draft` 生成 32 页的空跑草稿到 `experiments/data/drafting/synth-draft/`。
3. （已于 2026-12-09 按用户指示做完）删盘上的旧产物：`experiments/data/drafting/drafts/`、`experiments/data/drafting/synth/`、`experiments/data/drafting/adapted-synth-draft/`，三个目录共 41 个文件，都未入库；旧格式的 `output/scores/synth-draft/`、`output/reports/synth-draft/` 盘上本来就没有。删除前又核了一遍：没有人工成果（审定表与合并草案里的人工列要么空着，要么只是程序给两模型一致的行预填的 `keep`），12-08 之后没有改动。
4. `qa_gen` 以新的空跑草稿重新生成空跑题集（同一随机种子），写到 `experiments/data/drafting/qa/qa.jsonl`，过 `qa_lint`。旧链路出的、已入库的 `gold/qa/qa.jsonl` 与 `qa.meta.json` 已于 2026-12-09 按用户指示删除，盘上现在没有题集；空跑 E3 时用 `--qa` 指向空跑题集。
5. 重跑空跑评分（系统运行不在盘上，要先有运行输出）。
6. 人工审定：候选导进 INCEpTION，逐页处置，在标注页的工具栏导出（文档行里的 Export 下载的是原文件，不带标注），`record-from-cas` 转成记录，`build-gold --mode adjudicated` 出审定金标；再以审定金标生成正式题集并核验 20 道无据题。

## 执行后的变更（2026-12-08，十六个任务做完之后）

- **范围**：十六个任务全部做完，全仓库测试 972 通过、1 跳过（开工前 892 通过）。全量实跑、人工审定与上面「收尾」里的各步按用户的安排没有做；代码没有提交。
- **一处更正（Task 15）**：原写在 Settings › Documents 里导出。核实下来，文档行里的 Export 下载的是导入时的原文件（与原文件逐字节相同），带标注的导出在标注页工具栏（Export document，格式选 UIMA CAS JSON 0.4.0）。2026-12-07 那次「导入导出逐字段一致」走的是前一条路，拿原文件比自己，结论不成立；往返核对已用标注页的导出重做，六个操作恰好得到六条记录。
- **Task 9**：计划点名的三个用例先前并进了别的用例或换了名字，已按计划的名字补齐（`test_matching_takes_aliases_from_mentions_and_edges_by_new_names`、`test_segment_counts_take_each_statement_chapter_pairs`、`test_diagnose_reports_unmatched_endpoints_per_chapter`）。总控 `status` 的各版本一行不再补空格对齐。
- **Task 10 的几处裁定**：池化断言与池化实体各编各的号（`{页块}:p1`、`{页块}:pe1`，都不补零），拿池化过的金标再池化时接着编；采纳项的端点先沿用贡献方在这一章的匹配表配对，几个贡献方配到了不同的金标实体即报错；同名的金标实体有多个时取证据引文里有它提及的那个，分不清即报错；引文须是页块正文的逐字子串、在页内只出现一处；审定金标在同一页已有同主宾同谓词的断言时只补配对、不重复加；某一轮只在整轮一条配对都落不下时才报错（计划原写「某一章」，逐章匹配之后单独一章没有配对是正常情形）。
- **Task 11**：出题不再拿整章原书核对证据行号，证据行号一律由断言证据在页块内的偏移经窗口表换算，整章原书只留给无据题查邻近共现；实体别名取各处提及的写法，短于 3 个字符的不作别名；三个版本的金标目录清单从总控挪进 `expkit/gold.py`，题集检查与建库子命令的缺省目录都取自它；`qa.meta.json` 的 `skips` 里一栏改名为 `relation_statements_without_a_question`，并把原文否定的断言计入。
- **Task 12**：校准题的陈述直接就是那条金标断言（另带主宾名称）——旧写法里裁判读不到原句与谓词，提示里的原句是空的；负例分「语气反转」与「事实缺失」两种；「带认识论标记」的判断挪进 `expkit/gold.py`，评分器与校准题集共用；直接调用函数时配额含事实保留而没给 `gold_dir` 即报错。
- **Task 13**：比计划的清单多删三处只服务于旧链的东西——`tests/test_exp_regression_cases.py`（只测旧的单阶段抽取提示词）、`tests/test_exp_grounding.py`（只测随旧链删除的两个函数）与只被它们用到的 `_pick_candidate`。读旧四表的那条真实数据用例没有删，改成读新格式的空跑草稿金标，盘上没有时跳过。旧产物经再次核实没有人工成果（人工列要么空着，要么只是程序给两模型一致的行预填的 `keep`）。
- **Task 14**：在四页真实候选上建空跑草稿，第一次建出来的金标读不回来——断言 `c7-06:090` 的主语为空。原因是空跑模式保留实体时只看了关系断言的两个端点，属性断言的主语没算进去；夹具里没覆盖到。按先写失败测试的顺序修掉。修后四页的空跑草稿 123 个实体、51 条断言，读得回，出 52 道题，题集检查 0 条问题。
- **文档里随做随定的三处**：空跑题集另放 `experiments/data/drafting/qa/`，不覆盖 `gold/qa/` 的正式题集；赛后池化的盲审表放 `experiments/data/drafting/blind-pool/`，不与池化金标混在一个目录；设计说明开头原写它替代旧规格的「第 3.3 节」，核对旧规格的目录后改为「第 2 章的三节」。

## 独立评审之后的修复（2026-12-08）

十六个任务做完之后做了一次独立评审（全新上下文的子代理，读切好的评审包），结论是可以修完再提交：Critical 0、Important 8、Minor 13。Important 八条与两处文档残留已修，每条先写失败的测试再改；Minor 里有行为的一半记在执行台账里留给用户决定。修完之后全仓库测试 983 通过、1 跳过（净增 11 条用例）。Task 15 在真实 INCEpTION 上导出的那份文件，用改过的转换命令重转一遍，仍是同样的六条记录。

- **关系的系统一侧按全窗口去重**：逐章各算之后把计数相加，全书归并的系统里同一条关系落进两章的窗口投影时被算两遍——金标只在一章写了这条事实，它在那一章算命中、在另一章又算一次假阳性，等于按系统是否跨章归并实体来区别计分，落在论文主表指标上。改为系统端点对与三元组在任一章配上了就算命中，所有章都没配上才算一次假阳性；段级分解、三元组指标与结构属性栏同此口径。记进了分析计划的修订记录。连带把 `external_expansion` 改回按全窗口统计（逐章化时带进来的回退）。
- **迁走提及之后的重新决定**：原裁定让勾选的保留一律排在迁走之后，于是设计说明 4.5 的「须重新决定」检查在 INCEpTION 流程里永不触发。改为：证据盖到一处被迁走或删掉的提及、却还以它原来所属的实体为主宾的候选断言，勾选与改动都不转成记录，建库时点名「还没有决定」，审定人核对后在主记录文件里补一条；改写时已经把主宾换成别的实体的照常转成改写。设计说明 4.8 与台账原裁定作废。
- **池化端点回退到别的章的同名实体**：原来直接沿用、不补提及，这条池化断言在那一章永远配不上。改为名称出现在证据引文里才沿用，并把名称在引文里的出现加成它在证据页块上的一处提及；名称不在引文里、或别的章有两个同名的实体，就报错。
- **建库的覆盖检查**：没给 `--pages` 时核对窗口表里的全部页块，整章没跑也报错（原来只查候选目录里已有的章）。
- **类型留空的实体**：候选里类型留空的实体原样导出时，不再报「被改成了不同的类型」；候选类型确定的实体，提及类型被改得不一致或被清空才报错。
- **补录断言的证据多处出现**：不给上下文时须在页内恰好一处，多处即报错，不取第一处；从 INCEpTION 导回的新建断言，引文在它所盖的那一句里也不止一处时，转换时就报错。
- **空跑草稿的回退按实体判断**：被保留断言引用到、自己没有双模型提及的实体保留它的全部候选提及，否则这一页会从簇上掉下来，第 15 章整章从按章分组里消失。
- **文档**：空跑手册的 E3 裁判命令与运行手册的校准命令改读 `experiments/data/drafting/qa/qa.jsonl`（空跑题集），不再拿盘上那份旧链路的正式题集路径配空跑金标；README、术语表、实体类型词表说明里的「第 3.3 节」「窗口金标」「金标草稿」等残留改掉；设计说明 4.8 去掉「也可以把标注拖到别的句上」（只拖动不改特征不会被记下来）；本计划正文里 Task 7「不设任何勾选栏」与 Task 15「Settings › Documents 里导出」两处直接换成现行做法。

## 评审留下的次要项，按用户指示修了四条（2026-12-09）

独立评审留下的次要项里，有行为的一半逐条核过必要性与改法，用户指示先修其中四条，每条先写失败的测试再改。

- **提及算不算数**：此前删除实体时顺手把它名下的提及都标成作废，之后再把其中一处迁到别的实体，这处提及带着作废标记迁走、无声地消失；反过来，先迁进某个实体、这个实体后来被删的，提及又留在被删的实体名下。改为：一处提及只看它自己的最终决定是不是 `drop`、它最终所在的实体有没有被删，被删实体名下提及的作废放在迁走之后、按最终的归属统一处理。
- **主宾相同的断言**：此前并入两个实体之后，连接它们的断言在金标里成了主宾相同，建库、池化写回、读金标三处都不查（候选校验是查的）。现在三处都报错点名；空跑草稿不在建库时查这一项，靠读金标时的检查。
- **报错点名**：`--records` 指向不存在的目录、`adjudication-pages/` 里混进不以页块编号命名的文件、候选目录缺 `entities.jsonl` 或 `manifest.json`、合并建议指向清单外的实体，原来分别报成「若干条待裁」、整数转换错误、按「没有」处理、`KeyError`，现在都报错点名。
- **只被测试调用的两个方法**：`Gold.mentions()` 与 `Gold.vocab_edges()` 删除。提及从实体行的 `mentions` 取，词表内的边由 `graph_edges()` 按词表筛选，三元组指标本来就这样写。本计划 Task 1 的接口说明里还留着这两个名字，以这一条为准。

两处既有用例因此换了夹具：建库「类型留空的实体须定型、删除或并入」那一条，并入的原来是与它有断言相连的实体，改成并入同名的另一个实体；事实保留评分「重复限定键」那一条的金标原来是一条主宾相同的断言，改成连接两个实体的断言。
