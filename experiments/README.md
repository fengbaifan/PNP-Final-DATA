# 实验装置（experiments）

**学生校验入口**　下载 [实体与断言校验.html](review/实体与断言校验.html) 后双击打开。内置第 7、15 章原文选段与手工练习，离线可用。教师导入候选目录后可按页分发任务，比较作业并逐句审定。操作与建库交接见 [第二阶段手册第 1 节](../docs/experiments/runbooks/RUNBOOK-Stage2-Gold-and-Eval.md)。

主投期刊目标：**Expert Systems with Applications (ESWA)**。
设计规格依据：`docs/superpowers/specs/2026-10-30-kb-evaluation-design.md` 与 `docs/superpowers/specs/2026-11-24-schema-v3-and-eval-redesign.md`；抽取金标怎样从原文构建出来、评分与出题怎样读它，以后出的 [2026-12-05 设计说明](../docs/superpowers/specs/2026-12-05-gold-candidates-and-passage-adjudication-design.md) 为准（它替代前一份规格第 2 章的三节）。

---

## 1. 全局总览与六阶段执行拓扑

整个测评体系拆分为 **2 个金标准备阶段（① 抽取金标、② 问答金标）+ 4 组正式实验（③ E1、④ E2、⑤ E3、⑥ E4）**。遵循两条铁律：
1. **运行与金标解耦，系统输出只冻结一次**：参评系统输出落盘 `experiments/data/runs/` 后只读冻结（重跑须换新 `run_id`）；评分层可随金标版本（开发空跑 `synth-draft` → 人工审定 `adjudicated` → 单盲池化 `pooled`）反复无损重算。
2. **单一声明式配置真源**：实验矩阵、模型轨与轮次配额统一定义在 [configs/matrix.yaml](configs/matrix.yaml)，消融裁剪规则定义在 [configs/ablations.yaml](configs/ablations.yaml)，模型端点与单价定义在 [configs/models.json](configs/models.json)。

```mermaid
flowchart TD
    F["配置核验：validate-matrix"] --> S1["① 抽取金标链：windows -> extract-entities / extract-statements（annot_a/b）-> candidates"]
    F --> E1R["③ E1 系统运行（10 条件 × deepseek/glm 双轨冻结至 data/runs/）"]
    S1 --> DRAFT["空跑草稿 synth-draft（build-gold --mode synth-draft，只取两个模型都提出的候选；仅用于 Stage1-Dryrun 空跑验装置）"]
    S1 --> ADJ["离线工作台或 INCEpTION 人工审定 -> 审定记录 -> build-gold --mode adjudicated -> gold/adjudicated"]
    ADJ --> QAG["② 问答金标：qa_gen 确定性派生 120 题 + 20 道无据题全书人工核验"]
    ADJ --> E1A["E1 初次正式评分（cli_match + eval --version adjudicated）"]
    E1R --> E1A
    E1A --> POOL["赛后单盲池化补漏（blind_pool build -> 匿名盲审 -> apply）-> gold/pooled"]
    POOL --> E1P["③ E1 终评：eval --version pooled（段级 Bootstrap CI + Holm + M14 噪声门槛）"]
    QAG --> E3["⑤ E3 下游问答（第 7+15 章六条件：e3-index -> e3-run -> e3-eval）"]
    E1R -.->|"复用 GraphRAG/LightRAG 索引"| E3
    E1R -.->|"零成本复用 Ours-Full ×3"| E4["⑥ E4 稳定性（三轮交付物稳定 + 第 7 章 6 扰动沙箱 -> e4-eval）"]
    KB["全书建成库快照 04-knowledge/tables"] --> E2["④ E2 五层抽样审计（1,250 行：preannotate -> diff -> 人工裁分歧 -> apply-audit -> e2-eval）"]
```

### 实验矩阵与人工触点分工

| 阶段 / 实验 | 核心评测目标与设计口径 | 人工介入点 | 关键产物路径 |
|---|---|---|---|
| **① 抽取金标** | 第 7、15 章标准整章原文连续正文页块（20+12=32 页块，纯读 `02-sources/02-Markdown`）上两个模型各抽一遍（先抽实体提及，再在统一的实体清单上抽断言），程序归并成候选；人工审定后落成实体与断言两张表；赛后单盲池化补漏 | 用离线工作台或 INCEpTION 逐页审定候选：每条候选断言都有决定（保留、改写或删除），漏掉的补录，同章的合并建议逐条回答；赛后盲审 `blind_pool_sheet.csv`（采纳的项要有能定位的证据引文） | `data/gold/adjudicated/`、`data/gold/pooled/` |
| **② 问答金标** | 从审定金标确定性生成 120 题（单跳 50 / 跨段多跳 35 / 限定 15 / 无据 20，无 LLM 预标注偏差） | 核验 `unsupported_review.csv` 确认 20 道无据题在全书其余章节亦无据 | `data/gold/qa/qa.jsonl` |
| **③ E1 构建对照与消融** | **双模型轨（`deepseek` / `glm`）× 5 主系统**（`Onestep` / `Twostage` / `GraphRAG` / `LightRAG` / `Ours-Full`）分层比较；`glm` 轨另含同契约单发 `SingleShot-Contract`、`Ours-2Stage`（×3）及三模块消融（`Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext`，各 ×1） | 裁判校准集 50 题打分（门槛 ≥ 0.85）；确认 `entity_matches_ambiguity.csv` | `data/runs/<track>/`、`output/reports/<ver>/e1_*.md` |
| **④ E2 全书五层审计** | 建成知识库五层（`entities` 200 / `statements` 300 / `relations` 300 / `decisions` 200 / `fields` 250 = 1,250 行）母体加权 CI 与 `book`/`external` 跨源零污染率 | 仅裁决双模型分歧表 `disputes-<layer>.csv` 的空白 `human_<字段>` | `data/audit/`、`output/scores/<ver>/e2/` |
| **⑤ E3 下游历史问答** | 120 题在 `ClosedBook` / `BookRAG` / `KB` / `BookPlusKB` / `GraphRAG` / `LightRAG` 六条件下配对比较（第 7+15 章语料同源对齐） | 无（复用阶段 ② 核验题集与校准通过的双裁判） | `data/runs/qa/`、`output/reports/<ver>/e3_qa_table.md` |
| **⑥ E4 稳定性** | 最终交付物轮间稳定性（复用 E1 `Ours-Full` ×3）+ 第 7 章 6 个排版中性扰动沙箱不变性（**稳定≠正确**） | 无（离线精确名称/别名配对） | `data/runs/E4/perturb/`、`output/scores/<ver>/e4/` |

---

### 版本、复现与数据入库

装置在迭代期**不钉版本**：没有钉定提交，也没有冻结清单，沙箱与各命令一律使用当前工作区里的规则、配置和原文。需要指定一个版本时，按下面的做法：

1. **版本只有一个，就是仓库的 tag。** 装置与项目进入不更新阶段后，在 GitHub 上给当时的提交打一个 tag；论文数字出自在这个 tag 上重跑的完整实验。tag 名称届时登记在这里（目前尚未打）。
2. **运行目录记录实际用到的东西。** 每一轮运行在自己的目录里记下实际使用的模型（`_meta.json`）与代码提交。tag 管得到代码、规则、原文和配置，管不到模型服务端——同名模型可能被替换。
3. **数据入库按能否重新生成划分。** 可再生的机器数据（候选与它的原始模型输出、比对中间表、运行产物、索引、评分输出）迭代期不入库，定稿时随 tag 归档；人工成果（审定记录、匹配确认列、审计与池化裁决）从产生起入库。`experiments/data/` 目前仍整体忽略，到人工成果阶段再放开。

本文档与其他手册里的“冻结”只指两件事，不是一套需要执行的流程：一轮实验内所有系统用同一份输入；运行产物落盘后不再改写，重跑换新的 `run_id`。

---

## 2. 目录结构与文档导航

```text
experiments/                       # 可执行实验装置、配置、运行时协议与数据（主投目标：ESWA）
├── cli.py / __main__.py           # 统一总控入口（python -m experiments <subcmd>）
├── configs/                       # 唯一配置真源（matrix.yaml、ablations.yaml、models.json、predicates.json 等）
│   └── prompts/                   # 提示词模板（onestep.md、singleshot_contract.md、twostage_*.md、qa_answer*.md 等）
├── expkit/                        # 共享核心库（matrix / run_bundle / text_windows / gold / goldbuild / eval / match / qa / audit / stability / gate / runtime）
├── protocols/                     # 运行时代理闭卷规程（由 prepare_ours/prepare_e4 注入沙箱，属实验本体）
├── runners/                       # 分层运行器（baselines/、frameworks/、ours/、qa/、e4/ + common.py）
├── scoring/                       # 评分层与 ESWA 统计制表/错误诊断器（rule_layer / fact_retention / judge_layer / audit_score / stability / report_tables）
├── review/                        # 教师和学生使用的离线实体、断言校验界面
├── data/                          # 实验数据产物（gold/ 金标与审定记录、windows/ 冻结的原文窗口、drafting/ 候选与空跑草稿、audit/ E2 抽样表、runs/ 冻结运行、output/ 分数与论文表）
├── .work/                         # 本机 SQLite 调用缓存、向量索引、框架工作目录与沙箱（gitignored）
└── log.md                         # 历史变更、新旧代号对照与往期裁决归档
```

**文档与协议导航（职责分离：给人看的工程与方法文档统一归入 [`../docs/experiments/`](../docs/experiments/README.md)，运行时代理规程留在 `experiments/protocols/`）**：
- **指标族与统计分析预注册计划**：[../docs/experiments/ANALYSIS-PLAN.md](../docs/experiments/ANALYSIS-PLAN.md)
- **系统运行手册（Stage1-Run / Stage2-Run）**：[../docs/experiments/runbooks/RUNBOOK-Stage1-Run.md](../docs/experiments/runbooks/RUNBOOK-Stage1-Run.md)
- **装置空跑验证手册（Stage1-Dryrun）**：[../docs/experiments/runbooks/RUNBOOK-Stage1-Dryrun.md](../docs/experiments/runbooks/RUNBOOK-Stage1-Dryrun.md)
- **金标人工审定、审计合表与正式终评手册（Stage2-Gold & Stage2-Eval）**：[../docs/experiments/runbooks/RUNBOOK-Stage2-Gold-and-Eval.md](../docs/experiments/runbooks/RUNBOOK-Stage2-Gold-and-Eval.md)
- **实验设计审查与实现审计归档**：`../docs/experiments/reviews/`
- **代理闭卷规程与术语定义**：[protocols/agent-runs.md](protocols/agent-runs.md)、[protocols/e4-runs.md](protocols/e4-runs.md)、仓库根 [GLOSSARY.md](../GLOSSARY.md)

---

## 3. 当前在盘进度与核心评测架构

### 当前在盘真实状态（随时可跑 `python -m experiments status` 实时核查）
- **① 抽取金标**：直接从 `02-sources/02-Markdown/{07_CHP-7,15_CHP-15}.md` 按自然页顺序切出的 **32 个连续正文页块**（第 7 章前 20 页 `p.169–188` + 第 15 章全章 12 页 `p.361–372`，零依赖 `04-knowledge`）的窗口表已在 `data/windows/`。候选生成（`extract-entities` → `extract-statements` → `candidates`）已在其中四页（`c7-06`、`c7-10`、`c15-03`、`c15-12`）上跑通：69 句、188 个实体、325 条候选断言，其中两个模型都提出的 51 条；由这四页建的空跑草稿（`data/drafting/synth-draft-trial/`，123 个实体、51 条断言）读得回、能出题。**32 页的全量候选、人工审定与 `gold/adjudicated` 都还没做**。旧链路留在盘上的产物（旧的两份窗口抽取、草稿比对、四表空跑草稿）已于 2026-12-09 清理，删除前再次核实没有人工成果；接替它们的 32 页空跑草稿等全量实跑。
- **② 问答金标**：盘上现在没有题集（旧链路出的那一份已删除，里面没有人工核验结果）；32 页空跑草稿生成后生成空跑题集，`gold/adjudicated` 建成后生成正式题集并核验 20 道无据题。
- **③ E1 / ④ E2 / ⑤ E3 / ⑥ E4**：待按双模型轨（`runs/deepseek/` 与 `runs/glm/`）跑齐全部 E1 参评条件、E2 执行 `preannotate` 与合表、E3 执行六条件作答、E4 执行 6 个第 7 章扰动沙箱（早期无 `_meta.json` 的单层开发试跑已清理，不背历史包袱）。

### 核心方法学与公平性护栏
- **v12 单向规范关系词表 + 候选的逐字接地**：存储态采用 **81 个单向规范谓词**（73 个展示反向名归入 `inverse_display_only`）；构建抽取金标时模型只输出原文的逐字子串（提法带前后文，证据是原句），由 `grounding.py` 在页块正文里确定性定位成 `[start, end)`，从根源杜绝行号与偏移幻觉。
- **窗口子图裁剪与三级漏斗匹配**：冻结运行覆盖第 7+15 两整章，评分时经 `window_scope.py` 切出窗口子图；窗口归属对所有系统是同一条规则：实体的名称出现在窗口原文里即入窗，关系两端实体都入窗即入窗，不读任何系统自报的块、段或提及溯源（已知局限：窗口外的同名实体会被计入）；成员清单写至 `output/scores/<ver>/e1/window_membership/`，绝不污染只读 `data/runs/`。实体配对经 `match_entities_funnel`（Tier 1 精确锁定 → Tier 2 字符/词项召回 → Tier 3 邻接语境消歧）按 `(track, system, run_id)` 增量 upsert 写入 `<gold>/entity_matches.csv`。金标实体是跨页的簇（可以跨章），所以逐章各配一次，匹配表带 `chapter` 列；评分时每条金标断言按它所在的章取配对。关系的系统一侧按全窗口去重：全书归并的系统里同一条关系会落进两章的窗口投影，在任一章配上了就算命中，两章都没配上才算一次假阳性。
- **双轨评分（图结构 + 事实保留）**：金标只有实体与断言两张表，关系答案就是断言表里 `kind` 为 `relation` 的断言，词表外的关系也在答案里。图结构层（`rule_layer.py`）同报实体严格/宽松 F1，关系按 6.D2 输出前置端点对匹配率、无向端点对 P/R/F1（全系统可比主指标，两侧都按去重端点对计，含词表外关系）、同契约三元组 P/R/F1（金标侧只取谓词在词表里的断言，系统侧标 `unmapped` 的边不进精确率分母；非受控词表系统标 `n/a`）与结构有效性属性栏；原文否定或只是设想的断言不算成立的图谱边。事实保留层（`fact_retention.py`）用全部断言评测原子事实保留率与否定/情态/归因保真率。
- **通道级采样与思考设定（论文如实声明）**：走本机 CLI 的参评系统（`Ours-*`、`SingleShot-Contract`、`Onestep`/`Twostage` 的 `glm` 角色）不设 `temperature`、`thinking` 保持通道默认；走 API 的角色（全部 `deepseek` 角色及第三方框架 `graphrag_glm`/`lightrag_glm`）统一 `temperature=0`、`thinking=disabled`——两条图框架经各自的透传口下发（GraphRAG 的 `call_args`、LightRAG 的适配函数）。`_meta.json` 按实际使用的通道记录下发与否，不由角色配置推断：无头命令行通道即使配置里写了 `thinking` 也记未下发。

---

## 4. 分阶段标准执行指南

### 4.0 日常总控与单轮诊断（`python -m experiments`）
```bash
python -m experiments status                                      # 一屏查看六大阶段实时在盘进度与待审行数
python -m experiments validate-matrix                             # 校验 matrix.yaml 与 models.json、layers.json 一致性，并点名矩阵里代码不读的键
python -m experiments diagnose --system Twostage --track glm --run-id r1  # 秒级输出单轮细粒度错例剖析
```

---

### 阶段 ①：候选生成 → 人工审定 → 单盲池化
详细做法见 [RUNBOOK-Stage1-Run.md](../docs/experiments/runbooks/RUNBOOK-Stage1-Run.md)（候选生成）、[RUNBOOK-Stage2-Gold-and-Eval.md §1](../docs/experiments/runbooks/RUNBOOK-Stage2-Gold-and-Eval.md)（离线工作台或 INCEpTION 审定）与 [RUNBOOK-Stage1-Dryrun.md](../docs/experiments/runbooks/RUNBOOK-Stage1-Dryrun.md)（空跑）。

```bash
# 1) 直接从 02-sources/02-Markdown 切出第 7/15 章连续正文窗口（20+12=32 页块，零依赖 04-knowledge）
python -m experiments.expkit.goldbuild windows \
    --markdown-dir 02-sources/02-Markdown --chapters 7,15 --n-segments 20,all \
    --out experiments/data/windows
# 2) 候选生成：两个模型各抽一遍（调模型，原始输出可断点续跑），再只读原始输出生成候选（不调模型）
python -m experiments.expkit.goldbuild extract-entities \
    --windows experiments/data/windows --chapters 7,15 --out experiments/data/drafting/raw
python -m experiments.expkit.goldbuild extract-statements \
    --windows experiments/data/windows --chapters 7,15 --out experiments/data/drafting/raw
python -m experiments.expkit.goldbuild candidates \
    --windows experiments/data/windows --raw experiments/data/drafting/raw \
    --chapters 7,15 --out experiments/data/drafting/candidates

# 3) 空跑草稿（不是金标）：只取两个模型都提出的候选，用来空跑评测装置
python -m experiments.expkit.goldbuild build-gold \
    --candidates experiments/data/drafting/candidates --windows experiments/data/windows \
    --mode synth-draft --out experiments/data/drafting/synth-draft

# 4) [人工动作] 可用 review/实体与断言校验.html 完成审定并直接导出记录，跳过下面两条 CAS 命令。
#    如使用 INCEpTION，逐页导入候选、审定并在标注页导出，再转成审定记录。
#    全部页面审完后建审定金标（缺决定时按页块报出待裁条数，不会悄悄放过）
python -m experiments.expkit.goldbuild export-cas \
    --candidates experiments/data/drafting/candidates --page c7-10 --out experiments/data/drafting/cas
python -m experiments.expkit.goldbuild record-from-cas \
    --candidates experiments/data/drafting/candidates --page c7-10 \
    --cas experiments/data/drafting/cas-reviewed/c7-10.cas.json --by <审定人>
python -m experiments.expkit.goldbuild build-gold \
    --candidates experiments/data/drafting/candidates --windows experiments/data/windows \
    --mode adjudicated --records experiments/data/gold --out experiments/data/gold/adjudicated

# 5) [E1 初评后执行] 赛后单盲池化补漏：从未命中的系统实体对里抽样，写成匿名的盲审表（程序按主宾名称预填证据引文）
python -m experiments.expkit.goldbuild pool-build \
    --runs experiments/data/runs --gold experiments/data/gold/adjudicated \
    --windows experiments/data/windows --out experiments/data/drafting/blind-pool
#    [人工动作] 在 blind_pool_sheet.csv 逐项填 human_verdict（accept / reject）；采纳的核对 evidence_page 与 evidence_quote
python -m experiments.expkit.goldbuild pool-apply \
    --sheet experiments/data/drafting/blind-pool/blind_pool_sheet.csv \
    --secret experiments/data/drafting/blind-pool/pool_key_secret.json \
    --gold-in experiments/data/gold/adjudicated --gold-out experiments/data/gold/pooled \
    --runs experiments/data/runs --windows experiments/data/windows
```

---

### 阶段 ②：问答金标生成与 20 道无据题核验
前置依赖：正式题集要等 `gold/adjudicated` 建成；空跑时把下面的 `--gold-dir`、`--gold` 换成空跑草稿目录 `experiments/data/drafting/synth-draft`，题集写到 `experiments/data/drafting/qa/qa.jsonl`（`e3-run`、`e3-eval` 用 `--qa` 指过去），不覆盖正式题集——正式题集带着人工核验结果，一经核验不得重生成。出题只取谓词在词表里、原文肯定的关系断言；证据行号由断言证据在页块内的偏移经窗口表换算。

```bash
# 1) 从审定金标确定性生成 120 题（单跳题把同一道题的所有正确答案都收进答案键；实体别名取自各处提及的写法）
python -m experiments.expkit.qa.qa_gen \
    --gold-dir experiments/data/gold/adjudicated \
    --windows-dir experiments/data/windows --chapters 7,15 \
    --seed 7 --out experiments/data/gold/qa/qa.jsonl

# 2) 导出 20 道无据题人工核验表 -> 人工填 human_verdict (verified_unsupported | drop) -> 回写并质检
python -m experiments lint-qa --qa experiments/data/gold/qa/qa.jsonl \
    --export-unsupported experiments/data/gold/qa/unsupported_review.csv
python -m experiments lint-qa --qa experiments/data/gold/qa/qa.jsonl \
    --apply-unsupported experiments/data/gold/qa/unsupported_review.csv
python -m experiments lint-qa --qa experiments/data/gold/qa/qa.jsonl --gold experiments/data/gold/adjudicated
```

---

### 阶段 ③：E1 构建对照与消融（10 条件分三类执行 + 一键评测）

#### 3.1 三类参评系统的运行方式（两章合一 `--chapters 7,15`；双轨传 `--track glm|deepseek`）

`--track` 对两条轨都在正式矩阵里的系统（`Onestep` / `Twostage` / `GraphRAG` / `LightRAG` / `Ours-Full`）必须指定，`run` 不替人选；只在一条正式轨上运行的条件（`SingleShot-Contract` 与四个消融）可省。脚本与框架基线的运行器命令一律带快照钉定检查。
1. **A 类：API / CLI 脚本直跑基线**（`Onestep`、`SingleShot-Contract`、`Twostage`，内置 SQLite 请求级断点续跑缓存）：
   ```bash
   python -m experiments run --system Onestep             --track glm --run-id r1-20261128
   python -m experiments run --system SingleShot-Contract --track glm --run-id r1-20261128
   python -m experiments run --system Twostage            --track glm --run-id r1-20261128 [--limit-chunks 2 --dump-prompts .work/debug]
   ```
2. **B 类：第三方图框架基线**（`GraphRAG`、`LightRAG`；`run` 自动将索引工作目录按 `experiments/.work/{graphrag,lightrag}/<track>/<run_id>` 隔离，防双轨互踩）：
   ```bash
   python -m experiments run --system GraphRAG --track glm --run-id r1-20261128
   python -m experiments run --system LightRAG --track glm --run-id r1-20261128
   ```
3. **C 类：`Ours-*` 语义流水线闭卷沙箱**（`Ours-Full` ×3、`Ours-2Stage` ×3、其余三消融各 ×1）：
   ```bash
   # 生成带结构化消融裁剪的自包含沙箱 -> 独立代理会话按 protocols/agent-runs.md 闭卷运行 -> 强检零错误后拷回 runs/<track>/<Ours-*>/<run_id>
   python -m experiments run --system Ours-Full --track glm --run-id r1-20261128
   python -m experiments.expkit.gate.runpack <sandbox_dir> --strict-ours
   ```
   收口门禁：`python -m experiments.expkit.gate.stage1 --stage Stage2-Run [--full]`；实体边界案例草表由 `python -m experiments.expkit.audit.boundary_cases extract` 抽取并经 `validate` 校验。

#### 3.2 裁判校准与 E1 评分制表
正式跑双裁判前，先在 `calibration-set.jsonl` 填妥人工 0/1 分并通过校准门禁（`agreement >= 0.85`）。裁判名单、指标阈值、校准门槛与分歧间隔只写在 [configs/judges.json](configs/judges.json)，各入口不传 `--judges` 时就用配置里的名单。校准题集由 `scoring.calibration_set` 抽出：事实保留一档读一个金标目录的断言（`--gold`，缺省是空跑草稿），证据支持、限定保持、引证有效三档读阶段 ④ 里两份审计预裁决比对后的一致项，多跳一档读问答集。
```bash
python -m experiments.scoring.calibration_set \
    --merged experiments/data/drafting/audit-diff --qa experiments/data/gold/qa/qa.jsonl \
    --gold experiments/data/gold/adjudicated --out experiments/data/drafting/calibration-set.jsonl
python -m experiments.scoring.judge_calibration \
    --set experiments/data/drafting/calibration-set.jsonl \
    --out experiments/data/output/scores/adjudicated/calibration

# 一键串行：三级漏斗匹配(增量 upsert) -> 规则层(--sources .) -> 事实保留+证据裁判 -> ESWA 统计表
python -m experiments eval --version pooled [--systems Twostage] [--tracks glm] [--skip-judges]
```
> 注：若单独直调底层 `python -m experiments.scoring.rule_layer ... --sources .`，`--sources` 必须传仓库根 `.`（`Ours-*` 的 `source_file` 相对仓库根记录）。

---

### 阶段 ④：E2 建成知识库五层抽样审计
> 前提：确认 `04-knowledge/tables` 已固定在目标快照（若重打了新快照，须先重跑 `python -m experiments.expkit.audit sheets` 刷新 `data/audit/*.csv` 与 `_meta.json` 母体计数）。

```bash
# 1) 双模型独立预裁决 1,250 行审计表，再比对两份预裁决，生成一致项 merged-<层>.csv 与带上下文的分歧表 disputes-<层>.csv
python -m experiments.expkit.audit preannotate \
    --audit experiments/data/audit --out experiments/data/drafting/drafts --concurrency 8
python -m experiments.expkit.audit diff \
    --drafts experiments/data/drafting/drafts --out experiments/data/drafting/audit-diff

# 2) [人工动作] 打开 data/drafting/audit-diff/disputes-<layer>.csv，仅补填分歧字段对应的空白 human_<字段> 列

# 3) 合表回写并计算母体分层加权准确率、Wilson CI 与 book/external 跨源零污染率
python -m experiments.expkit.audit apply-audit \
    --audit experiments/data/audit --diff experiments/data/drafting/audit-diff --out experiments/data/audit
python -m experiments e2-eval --version pooled
```

---

### 阶段 ⑤：E3 下游历史问答（第 7+15 章六条件配对评测）
前置依赖：阶段 ② 正式 `qa.jsonl` 已核验，且 E1 对应模型轨的 `GraphRAG` / `LightRAG` 索引已在 `.work/` 就绪。

```bash
# 1) 一键构建第 7+15 章书索引 book.npz 与纯书内知识库索引 kb.npz（加 --with-enriched 额外构建含外部补足索引）
python -m experiments e3-index [--with-enriched]

# 2) 批量执行六条件作答（自动分派 answer_closed/answer_open 并解析框架索引；可用 --conditions KB,BookRAG 单跑调试）
python -m experiments e3-run --run-id r1-20261128 --track glm [--conditions KB] [--limit 5]

# 3) 批量执行六条件规则层 + 异源双裁判评分，并输出带 McNemar + Holm 校正的 e3_qa_table.md
python -m experiments e3-eval --version pooled --run-id r1-20261128 [--skip-judges]
```

---

> 作答目录里每个条件都有一份 `_meta.json`：作答模型与版本、代码提交、实际下发的采样设置与提示词指纹，以及这个条件在检索侧用到的模型角色与索引。作答前与其他运行器过同一道模型配置检查，`e3-run` 一律要求写明模型版本代号。

---

### 阶段 ⑥：E4 稳定性实验（三轮交付物稳定 + 第 7 章 6 类排版扰动）

```bash
# 1) 组装第 7 章 6 个排版中性扰动沙箱（reflow / headers / footnotes × p1 / p2）
python -m experiments.runners.e4.prepare_e4

# 2) [代理会话动作] 按 protocols/e4-runs.md 在 6 个沙箱内独立闭卷跑完第 7 章，产物拷回 experiments/data/runs/E4/perturb/<变体>/

# 3) 自动定位双轨 Ours-Full，离线生成扰动实体配对表并汇总三轮交付物稳定性 + 扰动不变性
python -m experiments e4-eval --version pooled --track glm [--force]
```

---

## 5. 密钥、模型绑定与验证测试

LLM 经 OpenAI 兼容接口或本机 CLI 代理调用，密钥只走环境变量（角色→变量见 [configs/models.json](configs/models.json) 的 `api_key_env`；自动装载 `experiments/configs/.env`，真实环境变量优先，`.env` 已 gitignored 严禁入库）：
- **DeepSeek 侧按批计费隔离**：`Onestep` / `SingleShot-Contract`（DeepSeek 轨）使用 `ONESTEP_DEEPSEEK_API_KEY`，`Twostage` 使用 `TWO_STEP_DEEPSEEK_API_KEY`，`GraphRAG` 使用 `GRAPHRAG_DEEPSEEK_API_KEY`，`LightRAG` 使用 `LIGHTRAG_DEEPSEEK_API_KEY`；`annot_a` / `match_assist` / `ours_deepseek` 共用 `DEEPSEEK_API_KEY`。
- **GLM 与向量侧**：两个第三方框架索引角色（`graphrag_glm` / `lightrag_glm`）使用 `GLM_API_KEY`；向量与重排（本机 `bge`）使用 `EMB_API_KEY`。
- **本机 CLI 免 `api_key_env` 角色**：`ours_main` / `singleshot_contract_main` / `onestep_glm` / `twostage_glm` / `answer_open` / `answer_closed` / `annot_b` / `judge_a` 走本机 `claude -p`；异源裁判 `judge_b` 走本机 Antigravity CLI（`agy -p` `gemini-4-hydrogen`）。

装置全套回归测试：
```bash
pytest tests -k "test_exp_" -v
```
