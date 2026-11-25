# 全栈输出契约 v12、金标 Schema v3 与双轨评测重构实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal：** 在当前 `experiments` 分支一次性完成主库输出契约（v12 单向规范谓词 + 断言三分类 + 认识论限定三列）、金标管线（Schema v3 逐字引文确定性字符偏移反锚 + 跨段实体共指簇 + 同段偏移对齐审定表 + 赛后单盲池化器）与双轨评测装置（富化 `runs/` 溯源契约 + B2/B3 离线零成本重投影 + 37 段窗口子图裁剪 + 三级漏斗实体对齐 + Track A 无向公平修复 + Track B 原子事实保留率）的全套零 API 成本代码与数据迁移，为后续轻量模型补跑与人工审定扫清全部结构性障碍。

**架构：** 规格唯一权威为 `docs/superpowers/specs/2026-11-24-schema-v3-and-eval-redesign.md` 及同步更新后的 `docs/superpowers/specs/2026-10-30-kb-evaluation-design.md`。全链路分四段串行推进：① 主库 `01-domain` 与 `04-knowledge/tables` 确定性升级并刷新实验冻结基线（Tasks 1–3）；② 金标 Schema v3 确定性反锚、双通道同段对齐与 `draft_b` 存量抢救（Tasks 4–5）；③ 被评系统富化契约、B2/B3 离线重适配、窗口子图投影与三级漏斗对齐（Tasks 6–8）；④ Track A/B 双轨评分器、单盲池化工具、回归测试与文档收口（Tasks 9–10）。

**技术栈：** Python 3.12+（标准库 `csv`、`json`、`unicodedata`、`difflib`、`collections`；既有依赖 `pyyaml`、`pandas`/`pyarrow`、`deepeval`、`pytest`），无新增第三方包依赖。

**执行注意（每个任务开始前必读）：**
- **分支与合并策略**：全程在当前 `experiments` 分支工作区直接执行（不开新分支或 worktree）；全部完成后由用户手动合并回 `main`。
- **零付费 API 原则**：本计划 Tasks 0–10 **严禁发起任何真实付费 LLM API 调用**；所有 LLM 交互点在单元测试中一律使用离线 `FakeClient` / `MockJudge` 验证，真实模型补跑（`draft_a`、残余 `draft_b` 段、新版 `B1`、S 系代理运行）留待本计划验收后按新版 `RUNBOOK-0b.md` 启动。
- **提交纪律**：每个 Task 独立测试通过后按文件清单精确 `git add`（严禁 `git add -A` / `git add .`），提交信息使用中文、说明动机、不加尾注。
- **术语纪律（C1）**：严禁引入无意义黑话代号；必要实验代号（S 系、B0–B3、Schema v3、Track A/B）与规格书严格一致。

---

### Task 0: 前置收口——归档工作区既有未提交改动

**Files:**
- Inspect & Commit (existing dirty workspace): `.gitignore`, `experiments/configs/models.json`, `experiments/expkit/runtime/claude_cli.py`, `tests/test_exp_claude_cli.py`, `experiments/README.md`, `experiments/runners/RUNBOOK-0b.md`, `docs/superpowers/discussions/2026-11-23-extraction-format-and-gold-survey.md`, `docs/superpowers/specs/2026-10-30-kb-evaluation-design.md`, `docs/superpowers/specs/2026-11-24-schema-v3-and-eval-redesign.md`, `experiments/ANALYSIS-PLAN.md`, `docs/superpowers/plans/2026-11-24-extraction-gold-eval-redesign.md`

- [ ] **Step 1: 跑既有测试确认当前工作区基线健康**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_claude_cli.py -q`
Expected: PASS

- [ ] **Step 2: 分两笔提交既有 11-22/23 批次与本次 11-24 规格计划批次（需用户授权提交时执行；若用户选择暂不 commit，确认工作区快照无冲突后进 Task 1）**

```bash
git add .gitignore experiments/configs/models.json experiments/expkit/runtime/claude_cli.py tests/test_exp_claude_cli.py experiments/README.md experiments/runners/RUNBOOK-0b.md docs/superpowers/discussions/2026-11-23-extraction-format-and-gold-survey.md
git commit -m "归档 11-22 draft_b 通道定版修复与 11-23 抽取金标外部调研记录"

git add docs/superpowers/specs/2026-10-30-kb-evaluation-design.md docs/superpowers/specs/2026-11-24-schema-v3-and-eval-redesign.md experiments/ANALYSIS-PLAN.md docs/superpowers/plans/2026-11-24-extraction-gold-eval-redesign.md
git commit -m "确立全栈契约 v12、金标 Schema v3 与双轨评测重构规格及实施计划"
```

---

### Task 1: 受控谓词表 v12 单向规范化与逆向展示标签分离

**Files:**
- Modify: `.agents/skills/ingest/references/relation-types.yml`
- Modify: `01-domain/relation-domain-range.yml`
- Modify: `01-domain/stage-artifact-schema.md`
- Modify: `scripts/_relation_schema.py`
- Modify: `scripts/_relation_tables.py`
- Test: `tests/test_v12_relation_schema.py`（新建）

- [ ] **Step 1: 编写失败测试 `tests/test_v12_relation_schema.py`**

验证以下四条硬不变量：
1. `RELATION_TYPES`（可存储规范谓词集）中**不存在任何互逆谓词对同在表内**（排除 `symmetric` 自逆谓词如 `collaborated_with`、`friend_of`、`kin_of`、`sibling_of`、`spouse_of`、`near`、`compared_with`、`corresponded_with`、`disputed_with`、`pendant_of`、`same_as`）；
2. `INVERSE_MAP` 对所有需要卡片反向渲染的规范谓词仍能返回可读的反向展示标签（如 `INVERSE_MAP["created_by"] == "creator_of"`、`INVERSE_MAP["active_at"] == "activity_site_of"`、`INVERSE_MAP["housed_at"] == "custodian_of"`、`INVERSE_MAP["located_in"] == "spatial_parent_of"`），但这些纯反向标签属于 `INVERSE_DISPLAY_LABELS` 而**不在** `RELATION_TYPES` 中；
3. `01-domain/relation-domain-range.yml` 的 `version == 12`，含新增的 `active_at`、`located_in`、`housed_at`，收窄后的 `located_at` 域为 `[work]`、值域为 `[place]`，且每个 `domain_range` 条目均含非空 `gloss_zh`、`gloss_en` 与布尔 `symmetric`；
4. `01-domain/relation-domain-range.yml` 的全部键 $\subseteq$ `RELATION_TYPES`。

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/test_v12_relation_schema.py -q`
Expected: FAIL（v11 含 20+ 对互逆谓词且缺 `active_at`/`located_in`/`housed_at`/`gloss_*`）

- [ ] **Step 3: 升级 `relation-types.yml`、`relation-domain-range.yml`、`stage-artifact-schema.md` 与 `scripts/_relation_schema.py`**

核心改动要点：
1. `.agents/skills/ingest/references/relation-types.yml`：保留单向规范存储谓词于 `types:`，新增 `inverse_display_only:` 列表存放纯反向投影标签（`creator_of`、`author_of`、`commissioner_of`、`designer_of`、`director_of`、`erector_of`、`entrusted_with_building_of`、`appointer_of`、`advised_by`、`found_appealing`、`fostered_by`、`office_held_by`、`influenced`、`inspiration_for`、`intended_audience_of`、`intended_recipient_of`、`intended_site_of`、`location_of`、`site_of_manifestation`、`parent_of`、`patron_of`、`performance_of`、`religious_dedication_of`、`seller_of`、`sender_of`、`teacher_of`、`departure_place_of`、`travel_destination_of` 等），并保留 `inverse_flip_migration:` 字典供 Task 2 迁移脚本确定性查表翻转！
2. `scripts/_relation_schema.py`：允许 `inverse` 的值取自 `controlled | inverse_display_only`，同时导出 `INVERSE_DISPLAY_ONLY` 与 `MIGRATION_FLIP_MAP`；`RELATION_TYPES` 只含规范可存储谓词，从而让 `audit_tables.py` 自动拦截任何新写入的逆向谓词！
3. `01-domain/relation-domain-range.yml`：升级至 v12，移除全部被合并的逆向键，新增 `active_at`、`located_in`、`housed_at`，收窄 `located_at` 至 `{domain: [work], range: [place]}`，为全部规范谓词补齐 `gloss_zh`、`gloss_en`、`inverse_label`、`symmetric`。
4. `01-domain/stage-artifact-schema.md`：同步更新 S2 `book-statements.jsonl`（新增 `statement_kind`）、S6 `relations.csv`（新增 `polarity, modality, attribution` 及自然键定义）与 S7（新增 `entity-attributes.jsonl` 导出说明）。

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv\Scripts\python.exe -m pytest tests/test_v12_relation_schema.py -q`
Expected: PASS

---

### Task 2: 主库 `04-knowledge/tables/` 确定性迁移、表审计与卡片预检

**Files:**
- Create: `scripts/migrate_tables_v12.py`（幂等、支持 `--dry-run` 与 `--apply`，输出迁移统计报告）
- Modify: `04-knowledge/tables/relations.csv`（经脚本 `--apply` 更新）
- Modify: `04-knowledge/tables/book-statements.jsonl`（经脚本 `--apply` 更新）
- Modify: `scripts/audit_tables.py`
- Modify: `scripts/export_dataset.py`
- Test: `tests/test_migrate_tables_v12.py`（新建）

- [ ] **Step 1: 编写失败测试 `tests/test_migrate_tables_v12.py`**

覆盖四类夹具用例：
1. 逆向谓词翻转：`creator_of(person, work)` $\rightarrow$ `created_by(work, person)`、`patron_of(A, B)` $\rightarrow$ `patronized_by(B, A)`、`parent_of(P, C)` $\rightarrow$ `child_of(C, P)`；若翻转后与已存在的正向同自然键边完全重复，合并保留 `formal` 优先、证据/note 更完整的记录并返回 `dedup_merged` 列表；
2. `located_at` 按主客体 KU 类型确定性分流：`person -> place/institution` $\rightarrow$ `active_at`；`place/institution -> place/institution` $\rightarrow$ `located_in`；`archive -> institution/place` 及 `work -> institution` $\rightarrow$ `housed_at`；`work -> place` 默认保留空间超类 `located_at`（仅当 `role`/`scope` 明确为馆藏编号或建筑原位构件时按显式规则分流，零盲猜）；
3. `relations.csv` 补齐 `polarity="affirmed"`, `modality="stated"`, `attribution=""` 默认值且幂等重跑零二次变化；
4. `book-statements.jsonl` 确定性回填 `statement_kind`：凡 `qualifiers.text_layer == "authorial generalization"` 或双端候选皆空且无具名待补对象者为 `"generalization"`；双端具名或 `relation_candidate == True` 具名关系为 `"relational"`；单主体属性为 `"attribute"`。

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/test_migrate_tables_v12.py -q`
Expected: FAIL（模块尚不存在）

- [ ] **Step 3: 实现 `scripts/migrate_tables_v12.py` 并更新 `audit_tables.py`、`export_dataset.py`**

1. `scripts/audit_tables.py`：
   - `STATEMENT_FIELDS` 加入必填 `"statement_kind"` 并校验取值 $\in$ `{"relational", "attribute", "generalization"}`；
   - `CSV_REQUIRED_COLUMNS["relations.csv"]` 加入 `"polarity"`, `"modality"`, `"attribution"`，校验 `polarity` $\in$ `{"affirmed", "negated"}`、`modality` $\in$ `{"stated", "uncertain", "attributed_claim", "hypothetical"}`，自然键扩展为 `(subject_ku_id, predicate, object_ku_id, polarity, time, role, scope, attribution)`。
2. `scripts/export_dataset.py`：新增生成 `entity-attributes.jsonl`（从 `enrichment.jsonl` 剥离 `table_id, table_section, has_header, table_header, row_index, cells` 六个 UI 排版键），并更新导出包数据字典。
3. 执行 `migrate_tables_v12.py --dry-run` 核验统计（预期翻转 67 条逆谓词、分流 212 条无歧义 `located_at`、保留约 155 条 `work->place`），确认无非法域值域后执行 `--apply`。

- [ ] **Step 4: 全库表审计、卡片渲染预检与单元测试验证**

Run: `.venv\Scripts\python.exe -m pytest tests/test_migrate_tables_v12.py tests/test_export_dataset.py -q ; .venv\Scripts\python.exe scripts/audit_tables.py ; .venv\Scripts\python.exe scripts/build_cards.py --check`
Expected: 测试全部 PASS，`audit_tables.py` 报告 `errors=[]`，`build_cards.py --check` 通过（若因 67 条翻转边或 `active_at/located_in/housed_at` 标签变更导致卡片关系区预览差异，核验 `--preview` 样卡后按用户已授权全栈同步执行 `build_cards.py --render` 再复跑 `--check` 达零差异）。

---

### Task 3: 实验配置 `predicates.json` v12、输入冻结、审计表与 QA 120 题同步刷新

**Files:**
- Modify: `experiments/expkit/match/predicates.py`
- Modify: `experiments/configs/predicates.json`
- Modify: `experiments/configs/qa-templates.json`
- Modify: `experiments/configs/layers.json`
- Modify: `experiments/expkit/match/goldadapt.py`
- Modify: `experiments/configs/inputs-manifest.json`（经 `cli_freeze` 刷新）
- Modify: `experiments/data/audit/relations.csv`, `experiments/data/audit/statements.csv`（保原样本 ID 同步 v12 列与翻转值）
- Modify: `experiments/data/gold/qa/qa.jsonl`, `experiments/data/gold/qa/qa.meta.json`（按 `seed=7` 对齐 v12 模板重生）
- Test: `tests/test_exp_predicates.py`, `tests/test_exp_goldadapt.py`, `tests/test_exp_qa_gen.py`

- [ ] **Step 1: 扩充测试 `tests/test_exp_predicates.py` 与 `tests/test_exp_qa_gen.py`**

断言：
1. `predicates.json` `version == 12`，包含每个谓词的 `domain`、`range`、`gloss_zh`、`gloss_en`、`symmetric` 与 `compat_group`（例如空间相容组 `{"located_at", "installed_at", "housed_at", "held_by", "located_in"}`）；
2. `qa-templates.json` 的所有单跳模板谓词 100% 存在于 `predicates.json` v12 键集中（修复旧版 `housed_in`、`taught_by`、`created` 悬空键）；
3. `audit/relations.csv` 的 300 个 `relation_id` 集合与迁移前完全一致（保住 `seed=20261030` 样本身份），且所有谓词均属 v12 规范谓词。

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_predicates.py tests/test_exp_qa_gen.py -q`
Expected: FAIL

- [ ] **Step 3: 升级 `predicates.py`、`qa-templates.json`、`layers.json` 并刷新冻结工件**

1. 从 `01-domain/relation-domain-range.yml` 编译生成 `experiments/configs/predicates.json` v12，并在 `predicates.py` 提供 `compat_classes(table) -> set[frozenset[str]]`、`symmetric_predicates(table) -> set[str]`、`prompt_glossary_lines(table) -> str`（生成形如 `- created_by(work -> person): 作品由某艺术家创作` 的精炼签名清单，供抽取提示词共用）。
2. 更新 `qa-templates.json`：将悬空键修正为 `created_by`、`commissioned_by`、`located_in`、`housed_at`、`held_by`、`member_of`、`trained_by`、`friend_of`、`authored_by`。
3. 更新 `layers.json` 中 `relations` 审计层裁决列（因单向规范谓词已消除正反向混存，保留 `endpoints_ok, predicate_ok, scope_qualifiers_ok, epistemic_qualifiers_ok, evidence_ok, verdict, audit_note`），按原样本 ID 集原地刷新 `experiments/data/audit/{relations,statements}.csv`。
4. 运行 `.venv\Scripts\python.exe -m experiments.expkit.freeze.cli_freeze` 刷新 `inputs-manifest.json`，并按 `seed=7` 重跑离线 QA 题集生成器刷新 `qa.jsonl`（120 题零缺口）。

- [ ] **Step 4: 验证测试全过**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_predicates.py tests/test_exp_goldadapt.py tests/test_exp_qa_gen.py tests/test_exp_inputs.py -q`
Expected: PASS

---

### Task 4: 金标 Schema v3 逐字引文确定性字符偏移反锚与 `draft_b` 存量抢救

**Files:**
- Create: `experiments/expkit/synth/grounding.py`
- Create: `experiments/expkit/synth/salvage_draft_v2_to_v3.py`
- Modify: `experiments/configs/prompts/preannotate/extract.md`
- Modify: `experiments/expkit/synth/preannotate.py`
- Modify: `experiments/expkit/runtime/llm.py`, `experiments/expkit/runtime/claude_cli.py`（支持可选 `json_schema` 参数透传）
- Test: `tests/test_exp_grounding.py`（新建）, `tests/test_exp_preannotate.py`

- [ ] **Step 1: 编写失败测试 `tests/test_exp_grounding.py` 与更新 `tests/test_exp_preannotate.py`**

覆盖：
1. `resolve_substring_offset(seg_text, surface_form, occurrence=1, left_context="")`：
   - 单次精确出现返回 `(start_char, end_char, exact_slice)` 且 `seg_text[start_char:end_char] == exact_slice`；
   - 同段出现多次时，凭 `occurrence=2` 或 `left_context="painted for"` 精准命中第二次出现；
   - 弯直引号（`’` vs `'`）、长短破折号、OCR 行尾连字符换行（`altar-\npieces` vs `altarpieces`）经坐标映射表精确还原为源段原始起止下标与原始切片；
   - 改写或不存在的字符串返回 `None`（由 `make_extract_check` 转成明确反馈错误触发 `_chat_until_ok` 重试）。
2. `extract_windows` 输出 Schema v3 列：
   - `mentions.csv`: `["segment_id", "mention_text", "mention_type", "local_group", "start_char", "end_char"]`
   - `statements.csv`: `["segment_id", "statement_kind", "subj", "pred", "pred_free", "obj", "polarity", "modality", "attribution", "time", "role", "scope", "evidence_quote", "start_char", "end_char"]`

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_grounding.py tests/test_exp_preannotate.py -q`
Expected: FAIL

- [ ] **Step 3: 实现 `grounding.py`、升级 `extract.md` + `preannotate.py` 并离线抢救 `draft_b`**

1. 实现 `experiments/expkit/synth/grounding.py`（纯确定性字符映射与偏移反算，含段落物理行号反查辅助函数）。
2. 更新 `experiments/configs/prompts/preannotate/extract.md`：移除 `L<start>-L<end>` 行号要求，改为要求逐字 `surface_form`（及重名 `occurrence` / `left_context`）与 `evidence_quote`；注入 `predicates.prompt_glossary_lines`（含域值域签名与一句话定义）；明确双层受控限定槽位（`polarity`, `modality`, `attribution`, `time`, `role`, `scope`）。
3. 更新 `preannotate.py`：`make_extract_check(pred_table, seg_text)` 直接在校验环内执行 `grounding.resolve_substring_offset`，不接地的提及或证据引文立即打回模型修正；为 `llm.py` 和 `claude_cli.py` 增加可选 `json_schema` 透传支持。
4. 实现并运行离线抢救脚本 `salvage_draft_v2_to_v3.py`：读取 `experiments/data/drafting/drafts/draft_b/windows-ch{7,15}/` 既有产物（1,405 mentions / 1,091 statements），自动完成字符偏移反锚、v12 逆谓词翻转与限定拆分，输出 Schema v3 版 `draft_b` 并生成 `salvage_report.json`（列出 100% 接地成功的段落，以及含残余改写提及需后续补跑的少量 `segment_id` 清单）。

- [ ] **Step 4: 运行测试验证通过**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_grounding.py tests/test_exp_preannotate.py -q`
Expected: PASS

---

### Task 5: 修复 `diff.py` 跨段吞行缺陷、生成 37 段并集审定工作台与升级 `deriver.py`

**Files:**
- Modify: `experiments/expkit/synth/diff.py`
- Modify: `experiments/expkit/synth/deriver.py`
- Modify: `experiments/expkit/synth/cli_synth.py`
- Test: `tests/test_exp_diff.py`, `tests/test_exp_deriver.py`

- [ ] **Step 1: 编写失败回归测试（重现跨段同名吞行 Bug 并测试 Schema v3 簇派生）**

在 `tests/test_exp_diff.py` 新增用例：
- 段 1 与段 2 均出现 `"Rubens"`（偏移不同），段 1 同一句内出现两次 `"Venice"`（偏移 `[10, 16)` 与 `[85, 91)`）——断言 `diff_windows` 输出 `agreed == 3`（旧代码字典覆盖后只剩 2 条！），且生成完整的按段并集审定表 `review-windows-mentions.csv`、`review-windows-statements.csv` 及可读对照稿 `review-windows.md`！
在 `tests/test_exp_deriver.py` 新增用例：
- 输入含跨段 `gold_id`（如段 1 `"Don Antonio Ruffo"` $\rightarrow$ `G001`，段 2 `"Ruffo"` $\rightarrow$ `G001`）的 `mentions.csv` + `statements.csv`，断言 `derive_relations` 输出跨段去重后的 `gold/v1.0/{entities,relations}.csv`，且保留认识论与范围限定。

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_diff.py tests/test_exp_deriver.py -q`
Expected: FAIL

- [ ] **Step 3: 重写 `diff_windows`、新增跨段共指预聚类草案与升级 `deriver.py`**

1. `diff.py`：
   - 提及对齐严格限定在同一 `segment_id` 内，按字符区间 $\text{IoU} \ge 0.5$ 一对一贪婪最大重叠配对；
   - 断言对齐严格限定在同一 `segment_id` 内，先通过已配提及建立两侧 `local_group` 映射，再按 `(subj映射键, pred, obj映射键或归一字面值, polarity)` 比对（对 `symmetric=true` 谓词忽略主宾顺序比对！）；
   - 同时输出：① 分歧优先队列 `disputes-windows-*.csv`；② **完整并集审定表 `review-windows-{mentions,statements}.csv`**（带 `consensus_status` $\in$ `{agreed, only_a, only_b, type_mismatch}` 与审定决策列 `human_action`）；③ **跨段同指预聚类表 `cluster-draft.csv`**（按表面词包含、冠词/头衔剥离与类型一致自动把各段 `local_group` 归并为候选全局 `G0001...` 供审定者一键确认）；④ 顺读式 Markdown 审定视图 `review-windows.md`（每段原文 + 该段提及与断言候选）。
2. `deriver.py`：消费审定（或 v0 一致项）的 `mentions.csv`（带 `gold_id`）与 `statements.csv`，构建窗口跨段 `entities.csv`（含 `aliases_in_window` 与 `segment_ids`）及 `relations.csv`（含 `symmetric, polarity, modality, attribution, time, role, scope`）。

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_diff.py tests/test_exp_deriver.py tests/test_exp_cli_synth.py -q`
Expected: PASS

---

### Task 6: 富化 `runs/` 目录契约、B2/B3 现存产物零成本重投影与 B1/S 系公平性修复

**Files:**
- Modify: `experiments/runners/common.py`
- Modify: `experiments/expkit/gate/runpack.py`
- Modify: `experiments/runners/b0_naive.py`, `experiments/configs/prompts/b0.md`
- Modify: `experiments/runners/b1_twostage.py`, `experiments/configs/prompts/b1_entities.md`, `experiments/configs/prompts/b1_relations.md`
- Modify: `experiments/runners/b2_graphrag.py`（新增 `--from-workdir` 离线重适配入口）
- Modify: `experiments/runners/b3_lightrag.py`（新增 `--from-workdir` 离线重适配入口）
- Modify: `experiments/protocols/agent-runs.md`, `experiments/runners/prepare_srun.py`
- Test: `tests/test_exp_runpack.py`, `tests/test_exp_b0.py`, `tests/test_exp_b1.py`, `tests/test_exp_b2.py`, `tests/test_exp_b3.py`

- [ ] **Step 1: 更新并编写失败测试**

验证：
1. `common.write_run_dir` 与 `runpack.validate` 支持富化列：`entities.csv` 含 `["entity_id", "name", "name_en", "type", "aliases", "source_units"]`（对旧三列 CSV 读取器提供缺省兼容包装），`relations.csv` 含 `["relation_id", "subject_id", "object_id", "predicate", "undirected", "origin", "source_units"]`，并支持可选 `mentions.csv` 与 `source_units.jsonl`（保存每个 `chunk_id` / `text_unit_id` 在原章中的字符区间或文本，供窗口投影器使用！）；
2. `b2_graphrag.reproject_workdir(workdir, out_dir)` 能离线读取 `.work/b2/r1-20261121/output/{entities,relationships,text_units}.parquet`，产出 `undirected="true"`、带完整 `text_unit_ids` 溯源与 `source_units.jsonl` 的新版 `runs/B2/r1-20261121`（保留原 `cost.jsonl` 不变！）；
3. `b3_lightrag.reproject_workdir(workdir, out_dir)` 同理离线读取 `.work/b3/r1-20261121/` 的 `graph_chunk_entity_relation.graphml` 与 `kv_store_text_chunks.json`，产出带 chunk `source_id` 溯源与 `undirected="true"` 的 `runs/B3/r1-20261121`；
4. `b1_twostage.py` 记录跨块累积的 `aliases`（来自 `mentions` 列表）与 `source_units`（`chunk001;chunk002`）及 `source_units.jsonl`（每块的精确起止字符偏移 `[start_char, end_char]`！），且 `b1_relations.md` 注入带定义的 v12 规范谓词并允许填 `unmapped`（不再强迫硬塞近义词）。

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_runpack.py tests/test_exp_b0.py tests/test_exp_b1.py tests/test_exp_b2.py tests/test_exp_b3.py -q`
Expected: FAIL

- [ ] **Step 3: 实现契约升级、更新 `agent-runs.md` 并对本机已跑的 B0/B2/B3 执行离线无损重适配**

1. 升级 `common.py`、`runpack.py`、`b0_naive.py`、`b1_twostage.py`、`b2_graphrag.py`、`b3_lightrag.py` 及对应提示词。
2. 更新 `experiments/protocols/agent-runs.md` 产物细则：
   - S 系 `entities.csv`：`name` 填 `name_en`（英文规范名，与英文原书同语种），另保留双语展示于备注或 `aliases`（拼入中文名 + `entity-candidates` 别名 + 该章 `mentions.csv` 去重英文原形），`source_units` 填出现的 `segment_id` 分号列表；
   - S 系必供 `mentions.csv`（直接投影该两章 S2 `mentions.csv` 中映射到 KU 的行）；
   - S 系 `qualifiers.csv` 完整导出 `polarity, modality, attribution, time, role, scope` 中非默认项。
3. 运行离线重投影命令，零 API 成本原地升级现存 `experiments/data/runs/B2/r1-20261121`、`runs/B3/r1-20261121` 与 `runs/B0/r{1,2,3}-20261121`（保持原 `cost.jsonl` 一字不改）。

- [ ] **Step 4: 运行测试并校验重投影后的真实 run 目录**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_runpack.py tests/test_exp_b0.py tests/test_exp_b1.py tests/test_exp_b2.py tests/test_exp_b3.py -q`
Expected: PASS，且 `runpack.validate` 对重投影后的 `runs/B0`、`runs/B2`、`runs/B3` 返回 `errors == []`。

---

### Task 7: 37 段窗口子图确定性投影器（`window_scope.py`）

**Files:**
- Create: `experiments/expkit/eval/__init__.py`
- Create: `experiments/expkit/eval/window_scope.py`
- Test: `tests/test_exp_window_scope.py`（新建）

- [ ] **Step 1: 编写失败测试 `tests/test_exp_window_scope.py`**

覆盖三类系统场景：
1. **精确段标识系统（S 系）**：`source_units` 含窗口内 `segment_id` 的实体与关系 100% 保留，仅出现在第 21 段以后的窗口外实体/关系 100% 过滤（不计入窗口 FP！）；
2. **分块溯源系统（B1 / B2 / B3）**：完全落入窗口字符区间内的 chunk 产出全留；完全在窗口外的 chunk 全滤；跨窗口末尾边界的那 1 个 straddling chunk 中，名称/别名见于窗口文本的实体及双端均在窗口内的关系保留，其余后半块外溢实体过滤；
3. **无分块全章单发系统（B0）**：按名称/别名在 37 段窗口原文中的大小写不敏感词边界出现过滤出 $(E_{\text{win}}, R_{\text{win}})$。

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_window_scope.py -q`
Expected: FAIL

- [ ] **Step 3: 实现 `experiments/expkit/eval/window_scope.py`**

输入 `(run_dir, windows_dir, chapters=(7, 15))`，返回裁剪后的内存子图字典并写出可审计的 `window_membership.json`（统计 `entities_total -> entities_in_window`、`relations_total -> relations_in_window`、纯内块数、跨界块数与外块数）。在真实重投影后的 `runs/B2/r1-20261121`（原 1,549 实体）与 `runs/B3/r1-20261121` 上干跑检验压缩比。

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_window_scope.py -q`
Expected: PASS

---

### Task 8: 三级漏斗实体对齐器重构（解除 200 实体熔断）

**Files:**
- Modify: `experiments/expkit/match/matching.py`
- Modify: `experiments/configs/prompts/matching.md`
- Test: `tests/test_exp_matching.py`

- [ ] **Step 1: 编写失败测试 `tests/test_exp_matching.py`**

覆盖：
1. 注入 150 个金标簇 $\times$ **1,600 个系统实体**（超过旧版 200 上限 8 倍！）：断言 `propose_matches` **不抛 `ValueError`**，Tier 1 自动锁定唯一精确名/别名与段内偏移重叠项，Tier 2 本地 Blocking（支持无向量服务的纯字符 3-gram + 词集重叠模式，以及注入 `embed_fn` 的混合向量模式）为剩余金标簇各召回 Top-5 候选，Tier 3 仅对未锁定项按小批次（每批 $\le 20$ 金标簇）调用 `FakeClient`；
2. 语境消歧测试：两个同名系统实体 `Saint Sebastian (work)` 带有不同邻域边摘要，提示词正确渲染金标窗口原句与系统邻域摘要供模型区分。

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_matching.py -q`
Expected: FAIL（旧代码在 `len(sys_entities) > 200` 处直接 `raise ValueError`）

- [ ] **Step 3: 重构 `matching.py` 与 `prompts/matching.md`**

实现三级漏斗 `match_funnel(gold_entities, sys_entities, gold_mentions=..., sys_mentions=..., sys_relations=..., embed_fn=None, llm_client=None, top_k=5, batch_size=20)`，输出 `entity_matches.csv`（含 `match_tier` $\in$ `{auto_span, auto_alias, llm_confirmed, pending_human}` 列）与 `ambiguity.csv`；保留原有 `propose_matches` 函数签名作为兼容入口（内部转调漏斗流水线）。

- [ ] **Step 4: 运行测试确认通过**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_matching.py -q`
Expected: PASS

---

### Task 9: Track A 无向公平评分修复、Track B 原子事实保留率与赛后单盲池化工具

**Files:**
- Modify: `experiments/expkit/analysis/metrics.py`
- Modify: `experiments/scoring/rule_layer.py`
- Modify: `experiments/expkit/analysis/reportgen.py`
- Create: `experiments/scoring/fact_retention.py`
- Create: `experiments/configs/prompts/judge_fact_retention.md`
- Create: `experiments/expkit/synth/blind_pool.py`
- Test: `tests/test_exp_metrics_entities.py`, `tests/test_exp_metrics_relations.py`, `tests/test_exp_rule_layer_cli.py`, `tests/test_exp_fact_retention.py`（新建）, `tests/test_exp_blind_pool.py`（新建）

- [ ] **Step 1: 编写失败测试**

1. **无向公平匹配修复（`test_exp_metrics_relations.py`）**：金标有向边 `(G_work, created_by, G_artist)`，LightRAG 系统输出字母序反转的无向边 `(S_artist, "painted by", S_work, undirected="true")`，经谓词映射为 `"created_by"` 后——断言 `lenient` 级计 **TP=1**（旧代码判 TP=0！），而有向系统 B1 若写反方向仍计 **TP=0**；对称谓词 `friend_of`（`symmetric=true`）无论哪套系统写 `(A, B)` 或 `(B, A)` 在严格和宽松级均计 **TP=1**！
2. **双口径实体与双维限定（`test_exp_metrics_entities.py` / `test_exp_rule_layer_cli.py`）**：`score_entities` 同时返回 `strict`（类型须一致）与 `relaxed`（免类型，公平评价 B2）；`qualification_accuracy` 拆分返回 `scope_dim`（`time/role/scope`）与 `epistemic_dim`（`polarity/modality/attribution`）；`rule_layer.py` 默认接入 `window_scope` 投影窗口子图（同时附带全章未裁剪参考值）。
3. **Track B 原子事实保留率（`test_exp_fact_retention.py`）**：给定金标 `statements.csv`（含肯定事实、否定事实 `polarity="negated"` 与转述推测 `modality="uncertain", attribution="Pascoli"`）及各系统窗口子图，自动抽取 1-hop 邻域序列化文本；未命中实体的主张零调用直接计 `0.0`，命中实体的主张经双 `MockJudge` 评出 `atomic_fact_recall`、`epistemic_fidelity` 及双裁判 `disputes.csv`。
4. **单盲池化器（`test_exp_blind_pool.py`）**：从多套系统窗口输出中抽取未命中 `gold/v1.0` 的边，剥离 `system` 与原 ID 格式生成匿名 `pool_id`（`P0001...`）并保存加密映射 `pool_key_secret.json`（审定者不可见），审定填表后调用 `apply_blind_pool` 自动合入 `gold/v1.1` 并输出各系统由池化挽回的真阳性统计。

- [ ] **Step 2: 运行测试确认失败**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_metrics_entities.py tests/test_exp_metrics_relations.py tests/test_exp_rule_layer_cli.py tests/test_exp_fact_retention.py tests/test_exp_blind_pool.py -q`
Expected: FAIL

- [ ] **Step 3: 实现 `metrics.py`、`rule_layer.py`、`fact_retention.py` 与 `blind_pool.py`**

按规格书 §3.4 与 §2.3 完整实现上述四个模块，并在 `judge_layer.py` 的 `run_metric` 中注册 `"fact_retention"` 以纳入 50 题前置裁判校准体系。

- [ ] **Step 4: 运行评分与池化全套测试确认通过**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_metrics_entities.py tests/test_exp_metrics_relations.py tests/test_exp_rule_layer_cli.py tests/test_exp_fact_retention.py tests/test_exp_blind_pool.py -q`
Expected: PASS

---

### Task 10: 全套件回归测试、操作手册（RUNBOOK / README）与治理日志收口

**Files:**
- Modify: `experiments/README.md`
- Modify: `experiments/runners/RUNBOOK-0b.md`
- Modify: `experiments/runners/RUNBOOK-0c.md`
- Modify: `06-runtime/governance/CHANGELOG.md`

- [ ] **Step 1: 同步更新操作手册与治理变更日志**

1. `experiments/README.md`：更新目录结构、Schema v3 四表定义、v12 单向规范谓词说明、窗口子图投影与 Track A / Track B 双轨指标总览。
2. `experiments/runners/RUNBOOK-0b.md` & `RUNBOOK-0c.md`：写入：① `draft_b` 残余未接地段增量补跑与 `draft_a` 全量 37 段抽取命令；② B1 新契约重跑命令（B0/B2/B3 已离线重投影免重跑说明）；③ 0c 窗口投影 + 三级漏斗匹配 + Track A/B 空跑命令；④ 1a 按 37 段顺读审定与 1b 赛后单盲池化 `gold/v1.0 -> v1.1` 标准操作规程。
3. `06-runtime/governance/CHANGELOG.md`：按 `system-upgrade` 规范如实记录本次 v12 谓词单向规范化、`located_at` 分流、`book-statements` 三分类、`relations.csv` 认识论限定三列及实验 Schema v3 重构的动机、映射统计与验证结果。

- [ ] **Step 2: 运行全仓库实验测试套件与主库健康门禁**

Run: `.venv\Scripts\python.exe -m pytest tests/test_exp_*.py tests/test_v12_relation_schema.py tests/test_migrate_tables_v12.py -q ; .venv\Scripts\python.exe scripts/audit_tables.py ; .venv\Scripts\python.exe scripts/build_cards.py --check`
Expected: 全部测试 PASS，`audit_tables.py` 零错误，`build_cards.py --check` 通过。

- [ ] **Step 3: 汇报阶段一完成清单并停在付费 API 调用前交用户验收**

向用户提交：① 主库 v12 迁移统计；② `draft_b` 37 段离线反锚抢救成功率与需补跑段清单；③ `runs/B2` 与 `runs/B3` 离线重投影后落入 37 段窗口的实体/关系数量；④ 阶段二付费 API 运行预估金额（`draft_a` 37 段 + `draft_b` 残余段 + 新版 `B1`），等待用户确认后启动阶段二。
