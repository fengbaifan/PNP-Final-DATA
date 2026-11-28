# 实验装置（experiments）

依据 spec：`docs/superpowers/specs/2026-10-30-kb-evaluation-design.md` 与 `docs/superpowers/specs/2026-11-24-schema-v3-and-eval-redesign.md`。规则层测试：`pytest tests/test_exp_*.py`。

## 总览（先读这节）

**两阶段四步执行**：
- **Stage1-Run（系统真实运行）**：系统输出与金标解耦，`experiments/data/runs/` 只冻结一次；同时运行双模型草稿审定链；
- **Stage1-Dryrun（合成草稿空跑）**：用双模型一致项合成草稿 `synth-draft` 跑通全评分链与裁判校准（**数字不进论文**）；
- **Stage2-Gold（抽取金标人工审定）**：分歧优先、不读系统输出，审定结果冻结为审定金标 `experiments/data/gold/adjudicated/`；
- **Stage2-Eval（正式评分与单盲池化）**：仅重跑评分层，并经单盲池化补漏生成 `experiments/data/gold/pooled/` 出论文最终数字。

**实验矩阵**：

| 实验 | 内容 | 载体 |
|---|---|---|
| E1 | 构建方法对照+消融（6.D1–D3, D5）：正式主表为 **2 模型轨（`DeepSeek-V4.1-Flash-1017` / `glm-5.3`）× 5 系统**（`Onestep` / `Twostage` / `GraphRAG` / `LightRAG` + `Ours-Full`）按模型分层比较，评测按章窗口分组配对后微平均聚合；`glm-5.3` 轨含同契约单发基线 `SingleShot-Contract`、核心流程粒度消融 `Ours-2Stage`（×3）与三模块消融（`Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext`，各 ×1）；实体边界主张由案例台账承载 | `runners/` + `protocols/agent-runs.md` + `protocols/e1-boundary-case-study.md` |
| E2 | 建成知识库的审计五层样本（`entities` / `statements` / `relations` / `decisions` / `fields`）分层抽样人工审计（含建成库 `boundary_verdict` 描述性占比） | `expkit/audit` + `experiments/data/audit/` |
| E3 | 下游 QA（第 7+15 章统一地盘）：独立窗口金标生成的 120 题（单跳50/跨段多跳35/限定15/无据20）在 `ClosedBook` / `BookRAG` / `KB` / `BookPlusKB` / `GraphRAG` / `LightRAG` 六条件下配对比较 | `expkit/qa` + `runners/qa_answer.py` |
| E4 | 稳定性：最终交付物重复稳定性（复用 E1 `Ours-Full` ×3）+ 第 7 章排版中性扰动（`p1`/`p2` ×3 变换）；**稳定≠正确** | `expkit/stability` + `scoring/stability.py` + `protocols/e4-runs.md` |

**人工裁决支柱 → 测评结果**：人工只动手三处（评价依据），论文数字全部由评分层对系统产出算出（测评结果）——

| 支柱（人工） | 产物 | 支撑的数字 |
|---|---|---|
| ① 抽取金标：原文窗口穷尽标注后人工审定（含赛后单盲池化补漏） | `data/gold/adjudicated`、`data/gold/pooled` | E1 八个参评系统 P/R/F1、原子事实保留率、证据支持率等 |
| ② 问答金标：120 题的题集与参考答案 | `data/gold/qa` | E3 六条件正确率、忠实度、拒答率等 |
| ③ 抽取结果直接判断：1,250 行审计终审 | `data/audit/` 裁决列 | E2 全书库查准率（裁决完即得，不经评分层） |

E4 稳定性不依赖任何答案（稳定≠正确），独立第四组。另有零头触点：裁判校准 ~50 题（人机一致率门槛 0.85）与小裁决队列（草稿分歧、匹配歧义、裁判分歧、单盲池化补漏）。

**文档地图**（要什么信息看哪里）：

| 要什么 | 看哪 |
|---|---|
| v12 单向规范词表 + Schema v3 + 双轨公平评测增补规格 | `docs/superpowers/specs/2026-11-24-schema-v3-and-eval-redesign.md` |
| 初始实验设计、两阶段架构与完整性红线 | `docs/superpowers/specs/2026-10-30-kb-evaluation-design.md` |
| 指标族与分母口径（真实运行前冻结） | `ANALYSIS-PLAN.md` |
| 真实执行步骤与空跑步骤 | `runners/RUNBOOK-Stage1-Run.md` / `runners/RUNBOOK-Stage1-Dryrun.md` |
| `Ours-*` 代理运行、E1 边界案例台账与 E4 轮次协议 | `protocols/agent-runs.md` / `protocols/e1-boundary-case-study.md` / `protocols/e4-runs.md` |
| 实验设计审查与 D1–D3 阻断项处置记录 | `reviews/2026-11-26-experiment-design-review.md` |
| 命令用法 | 本文件「用法」节 |
| 代号与定名的含义 | 根目录 [GLOSSARY.md](../GLOSSARY.md) |
| 历史变更、旧代号对照与往期裁决记录 | `log.md` |
| 真实 API 冒烟记录 | `runners/smoke*.md` |

文档分工（目录语义）：`runners/` 里的 RUNBOOK 与冒烟记录是**给人看的**操作手册与核验记录；`protocols/` 是**给代理会话的**执行规程（`Ours-*` 沙箱运行、E4 轮次）。

## 目录结构

```text
experiments/                       # 论文实验工件（data/ 之内为数据产物，之外为装置）
├── configs/                       # 冻结配置（models.json、predicates.json、stage1-manifest.json 等）
│   └── prompts/                   # 提示词模板（onestep.md、twostage_*.md、qa_answer.md 等）
├── expkit/                        # 共享核心库（导览见 expkit/__init__.py）
│   ├── analysis/                  # 指标与统计
│   ├── audit/                     # E2 审计抽样表
│   ├── eval/                      # 窗口子图确定性裁剪（window_scope.py）
│   ├── freeze/                    # 输入冻结
│   ├── gate/                      # 运行包校验（runpack.py）与阶段门槛（stage1.py；对 Ours-* 目录自动按严格口径校验）
│   ├── match/                     # 三级漏斗端点匹配与答案键适配
│   ├── qa/                        # 题集与检索索引
│   ├── runtime/                   # LLM / CLI 代理调用与计费
│   ├── stability/                 # E4 稳定性扰动（p1/p2）
│   ├── synth/                     # 草稿审定链与赛后单盲池化
│   └── run_bundle.py              # 运行产物：打开一个 run 目录的唯一入口（契约文件名、列清单与验收、评分共用的事实只在这里定义）
├── protocols/                     # 代理会话执行规程（Ours-* 沙箱运行、E4 轮次）
├── runners/                       # 基线运行器、QA 作答、Ours 沙箱准备及 RUNBOOK/冒烟记录
├── scoring/                       # 评分层（CLI 入口 + judges.py / judge_metrics.py 库件）
├── data/                          # 统一实验数据产物目录
│   ├── gold/                      # 金标：问答金标（qa/ 题集与参考答案）与抽取金标（adjudicated/ 审定金标、pooled/ 池化金标）
│   ├── drafting/                  # 草稿审定链（windows/、drafts/、synth/、adapted-synth-draft/）
│   ├── audit/                     # E2 审计抽样表（从系统输出抽样判对错，非金标）
│   ├── runs/                      # 系统输出（Onestep、Twostage、GraphRAG、LightRAG、Ours-*、qa/、E4/）
│   └── output/
│       ├── scores/<version>/      # 评分输出（synth-draft / adjudicated / pooled）
│       └── reports/               # 论文表图
├── .work/                         # 本机索引缓存、向量库、沙箱与临时工作件（gitignored）
├── ANALYSIS-PLAN.md               # 指标族与分母口径
├── README.md                      # 实验装置总览与当前用法
└── log.md                         # 历史变更、旧代号对照与往期裁决日志
```

## 术语表

本装置用到的代号与定名（阶段名、条件名、角色名、扰动变体等）统一解释在仓库根目录的 [GLOSSARY.md](../GLOSSARY.md)，本文件不另存一份。

**当前状态**（2026-11-25）：
- **装置与命名**：全目录、条件名、模型角色、门禁与文档已统一为自明命名体系（无历史代号包袱；新旧代号对照与往期演进归档于 [log.md](log.md)）；生产输出契约采用 v12 单向规范词表，窗口标注采用 Schema v3，评测采用窗口投影 + 双轨评分（图结构评分、事实保留评分）。
- **模型配置**：`ours_main` / `answer_open` / `answer_closed` / `draft_b` 走本机 `claude -p`（`glm-5.3`）；双裁判为 `judge_a`（`claude -p` `glm-5.4`）与 `judge_b`（`agy -p` `gemini-4-hydrogen`）；四基线角色 `onestep_main` / `twostage_main` / `graphrag_index` / `lightrag_index` 及 `draft_a` / `e4_cross` / `match_assist` 配置于 `configs/models.json`（embed/rerank 为本机 `bge`，免计费）。
- **通道级采样与思考设定（2026-11-28 裁定，论文须如实声明）**：参评系统中走 CLI 的（`Ours-*`、`SingleShot-Contract`、`Onestep`/`Twostage` 的 glm 角色）**不设 temperature**（CLI 无此开关，Anthropic 侧 API 2026-10-21 起带参即 400）、`thinking` 保持通道默认；走 API 的（全部 DeepSeek 角色与 `graphrag_glm`/`lightrag_glm`）**统一 `temperature=0`、`thinking=disabled`**。`GraphRAG`/`LightRAG` 是第三方框架，只能走 API，其与 CLI 系统的通道差异作为结构性差异声明，不视为系统对比缺陷。`_meta.json` 按通道如实记号（未下发记 `null`，见 `runners/common.py:sampling_record`）。
- **产物与进度**：`draft_b` 全量 37/37 段抽取就绪（`data/drafting/drafts/draft_b/`，已接地至 Schema v3）；`Onestep`（×3）、`Twostage`（×3）、`GraphRAG`（×1，已回填九类小写实体类型并完成离线溯源补投）、`LightRAG`（×1，已完成离线溯源补投）位于 `experiments/data/runs/`；待 `draft_a` 侧、审定 `gold/adjudicated`、`Ours-*` 运行及正式评分收口。

## 当前架构：v12 单向规范关系词表 + 窗口标注 Schema v3 + 双轨公平评测

详见权威增补规格 `docs/superpowers/specs/2026-11-24-schema-v3-and-eval-redesign.md`：

- **生产输出契约 v12（单向规范存储 + 双向视图投影）**：存储态受控谓词采用 **59 个单向规范谓词**（39 个展示反向名转入 `inverse_display_only`，仅在卡片与可读视图按需投影）；`located_at` 按端点类型确定性分流至 `active_at / located_in / housed_at`（作品→地点泛空间保底留 `located_at`）；`book-statements.jsonl` 显式拆分 `statement_kind ∈ {relational, attribute, generalization}`，`relations.csv` 增补认识论列 `polarity / modality / attribution`；导出包新增剥离 UI 列宽布局字段的 `entity-attributes.jsonl`。
- **窗口标注 Schema v3（原文引文优先 + 确定性字符偏移 + 并集审定 + 跨段聚类）**：LLM 仅输出精确原文子串 `surface / quote` 与同段第几次出现 `occurrence`，由 `expkit/synth/grounding.py` 100% 确定性反算 `[start_char, end_char]`；`diff.py` 按同段字符跨度 IoU 一对一配对并生成并集审定表 `review-windows-*.csv` 与跨段聚类草稿 `cluster-draft.csv`；正式评分后经 `expkit/synth/blind_pool.py` 做剥离系统标签的单盲池化补漏产 `gold/pooled`。
- **公平可复现评测流水线**：
  1. **运行产物（`expkit/run_bundle.py`）**：打开一个 run 目录的唯一入口——十个契约文件的名字与列清单，以及“什么算外部”“快照是否背书”“书内对象有没有段级溯源”三条事实只在这里定义一次；验收（`gate/runpack.py`）与评分各入口（`window_scope`、`rule_layer`、`fact_retention`、`judge_layer`、`cli_match`、`blind_pool`、E4 评分）都从它取，收口检查对 `Ours-*` 目录自动按严格口径校验；
  2. **窗口子图确定性裁剪（`expkit/eval/window_scope.py`）**：保留两整章冻结运行不变，按块/段溯源旁路表（`entity_meta.csv / relation_meta.csv / source_units.jsonl`）切出 37 段窗口子图再计精确率与 F1；
  3. **可扩展三级漏斗匹配（`expkit/match/matching.py::match_entities_funnel`）**：Tier 1 跨度/唯一名称精确锁定 → Tier 2 字符 3-gram + 词项 + 可选向量 Top-K 召回 → Tier 3 注入描述与一度邻接上下文分批消歧。匹配表 `entity_matches.csv` 由 `expkit/match/match_table.py` 统一读取——规则层、事实保留评分与单盲池化取某一轮的已确认配对都经它，某一轮有系统实体却没有一条已确认配对落进评测范围（启用窗口时即窗口子图，否则是全章的书内实体）即拒评并点名轮次，不静默算成 0；
  4. **双轨评分**：**图结构评分（`scoring/rule_layer.py`）** 同报实体的严格（类型一致）与宽松（免类型）F1；关系轨按 6.D2 + M1 输出 `rule_layer.json` 与四部分表格 `relations_d2.md`——前置金标端点对匹配率、主表无向端点对 P/R/F1（谓词无关，全部系统可计分，P 与 R 分列）、补充表同契约三元组 P/R/F1（`Onestep`/`GraphRAG`/`LightRAG` 标 `n/a（未使用受控词表）`）及结构有效性属性栏（词表覆盖率、谓词复用率、字面 `unmapped` 占比，只解释不计分）；**事实保留评分（`scoring/fact_retention.py`）** 基于系统窗口 1-hop 子图评估原子事实保留率与否定/情态/归因认识论保真率。

## 用法

装置级命令：

```bash
python -m experiments.expkit.freeze.cli_freeze            # 冻结输入 manifest（真实运行前一次）
python -m experiments.expkit.match.cli_match --runs experiments/data/runs \
    --gold experiments/data/gold/<adjudicated|pooled> \
    --windows experiments/data/drafting/windows           # E1 第一步：按 (system, run_id) 三级漏斗实体匹配（空跑加 --no-llm --auto-confirm）
python -m experiments.scoring.rule_layer --runs experiments/data/runs \
    --gold experiments/data/gold/<adjudicated|pooled> \
    --out experiments/data/output/scores/<adjudicated|pooled>/e1 \
    --windows experiments/data/drafting/windows \
    --predicates experiments/configs/predicates.json \
    [--sources . --grounded-refine]                          # 产出 rule_layer.json、summary.md 与 6.D2 关系表 relations_d2.md；--sources 传 .
python -m experiments.expkit.audit.boundary_cases extract    # B3/6.D3：从 S3 身份裁决脚本机械抽取边界案例草表（随后人工填卡并用 validate 校验）
pytest tests/test_exp_*.py -v                             # 装置测试
```

基线运行器（E1 的 `Onestep` / `SingleShot-Contract` / `Twostage` 脚本化、`GraphRAG` / `LightRAG` 框架；均从仓库根运行，支持 `--role` 切换模型轨与 `--require-pinned-snapshot` 快照门禁）：

```bash
python -m experiments.runners.onestep             --chapters 7,15 --run-id r1 [--role onestep_main|onestep_glm]
python -m experiments.runners.singleshot_contract --chapters 7,15 --run-id r1 [--role singleshot_contract_main|singleshot_contract_deepseek]
python -m experiments.runners.twostage            --chapters 7,15 --run-id r1 [--chunk-chars 10000] [--role twostage_main|twostage_glm]
python -m experiments.runners.graphrag_runner     --chapters 7,15 --run-id r1 [--workdir <dir>] [--role graphrag_index|graphrag_glm]
python -m experiments.runners.lightrag_runner     --chapters 7,15 --run-id r1 [--workdir <dir>] [--role lightrag_index|lightrag_glm]
```

- 通用参数：`--chapters 7,15` 两章合一正式运行（或 `--chapter 7` 单章冒烟/排查）、`--run-id` 运行标识（缺省 `r1`）、`--role` 模型角色（见 `configs/models.json` `d1_matrix`）、`--require-pinned-snapshot`（Stage2 正式矩阵强制核验 `snapshot_id` 已声明确切版本代号；空值或占位标记即拒绝，不要求日期后缀）、`--out-root` runs 根（缺省 `experiments/data/runs`；Stage2 双模型分层时传 `experiments/data/runs/deepseek` 与 `experiments/data/runs/glm`，每次运行自动落盘 `_meta.json` 记录模型快照与提示词哈希）。
- **E1 真实运行的两章口径**：各基线每轮两章合一、单目录 `<系统名>/r<N>-<date>/`——经 `--chapters 7,15` 或 `run()` 传入两章拼接文本（`load_chapter_text(7) + "\n\n" + load_chapter_text(15)`），与 `Ours-*` 一轮一目录覆盖两章一致；CLI 的 `--chapter` 单章用法只用于冒烟/排查，不用于 E1 正式运行。
- `GraphRAG` / `LightRAG` 的 `--workdir` 缺省 `experiments/.work/{graphrag,lightrag}/<run_id>`（gitignored，框架索引大产物不入库）。
- `GraphRAG` 受控容忍口径：DeepSeek 端点不支持 `json_schema` `response_format`，社区报告链失败且 `finalize_graph` 产物完整时按产物边界继续并在 `cost.jsonl` `note` 与 `index.log` 双披露（详见 `runners/smoke.md`）。
- **`GraphRAG` / `LightRAG` 实体类型词表对齐**：两框架索引注入与 `Twostage` 同源的九类纯标签（`runners/common.py` 的 `ENTITY_TYPE_LABELS`），直接替换框架默认词表；只传标签不传边界规则（规则属 `Ours-*` 处理变量）。导出侧 `GraphRAG`（将框架大写 `type` 归一小写）与 `LightRAG` 均如实透传实体类型，评分侧同报严格（类型一致）与宽松（免类型）双口径实体 F1。
- 三级漏斗实体匹配 CLI：`python -m experiments.expkit.match.cli_match`（支持 `--no-llm` 离线零成本锚定或 `match_assist` 角色 Tier 3 消歧，产物按 `(system, run_id)` 隔离写入 `<gold>/entity_matches.csv` 与 `entity_matches_ambiguity.csv`）。
- **`Ours-*`（`Ours-Full` 与四消融 `Ours-2Stage` / `Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext`）无 CLI——参评系统就是语义流水线本身**：
  执行环境用 `prepare_ours` 生成自包含沙箱（白名单只含两章冻结原文与规则快照，裁剪 diff 与取材 commit 随沙箱留痕，详见 `protocols/agent-runs.md`）：

  ```bash
  python -m experiments.runners.prepare_ours [--from-worktree]   # 五条件各生成 r1-<今日>；重跑指定 <Ours-名> <新run_id>
  python -m experiments.expkit.gate.runpack <sandbox_dir> --strict-ours  # 沙箱拷回前强检双源分界与外部快照闭合
  ```

  随后由代理会话（Claude Code 执行 `glm-5.3`，对应 `models.json` 的 `ours_main`；cwd = 沙箱运行目录，本地读写仅限该目录，外部权威源采纳项落盘 `external_provenance.jsonl`）按 `protocols/agent-runs.md` 执行 → 产物写沙箱运行目录根（布局同 `experiments/data/runs/<Ours-名>/<run_id>/`，含必供 `entity_meta.csv`、`relation_meta.csv`、`mentions.csv`、`source_units.jsonl`——每段带逐字原文；`Ours-*` 的段 ID 取自整章文件，与抽取金标窗口取自分节文件的段 ID 不重合，评分层因此按段原文判定窗口归属，与分块基线同一逻辑）→ 主仓库侧 `runpack --strict-ours` 校验零错误后拷入正式 `experiments/data/runs/` 冻结。轮次按 `RUNBOOK-Stage1-Run.md`：`Ours-Full` ×3、`Ours-2Stage` ×3、其余三模块消融各 ×1。

E3 问答题集与检索条件作答（语料、检索索引与题集统一收敛至第 7+15 章；从独立窗口金标生成 100 道自然名称有据题 + 20 道全章零共现无据题）：

```bash
python -m experiments.expkit.qa.qa_gen \
    --gold-dir experiments/data/gold/adjudicated \
    --windows-dir experiments/data/drafting/windows --chapters 7,15 \
    --out experiments/data/gold/qa/qa.jsonl --seed 7 \
    [--n-single 50 --n-multi 35 --n-qualifier 15 --n-unsupported 20]   # Stage1-Dryrun 传 adapted-synth-draft
python -m experiments.expkit.qa.retrieval --mode book --chapters 7,15 --inputs 02-sources/02-Markdown \
    --out experiments/.work/index/book.npz        # BookRAG / BookPlusKB 第 7+15 章书索引（自动跳过分节副本）
python -m experiments.expkit.qa.retrieval --mode kb --kb-scope book --chapters 7,15 --inputs 04-knowledge/tables \
    --out experiments/.work/index/kb.npz          # KB / BookPlusKB 第 7+15 章纯书内同源公平索引（默认）
python -m experiments.expkit.qa.retrieval --mode kb --kb-scope all --chapters 7,15 --inputs 04-knowledge/tables \
    --out experiments/.work/index/kb_enriched.npz # 可选扩展对照 KB-Enriched（第 7+15 章 + 关联外部补足）
python -m experiments.runners.qa_answer \
    --qa experiments/data/gold/qa/qa.jsonl --condition KB \
    --answer-role answer_open --kb-index experiments/.work/index/kb.npz \
    [--run-id r1] [--out-root experiments/data/runs/qa]
```

- 条件参数：`ClosedBook` 无检索参数；`BookRAG` `--book-index`；`KB` `--kb-index`；`BookPlusKB` 两者；`GraphRAG` `--graphrag-index-dir`（指向含 `entities.parquet` 的 `<workdir>/output` 目录）；`LightRAG` `--lightrag-workdir`（LightRAG 工作目录）。
- 作答角色：`ClosedBook` 用 `answer_closed`，其余五个检索条件用 `answer_open`（`models.json` 角色名）。
- reranker（本机 vLLM `bge-reranker` `:8001`）：`BookRAG` / `KB` / `BookPlusKB` 检索 embed top-20 → rerank top-5；服务不可用自动降级 embed 序并在 `contexts.jsonl` `meta` 显式披露（`rerank: "skipped(…)"`），不静默。

评分层（E1–E3 规则 + 裁判 + E2 分层审计 + 校准 + 单盲池化，全 CLI 化）：

```bash
python -m experiments.scoring.judge_layer --mode e1 --runs experiments/data/runs \
    --windows experiments/data/drafting/windows --judges judge_a,judge_b \
    --out experiments/data/output/scores/<version>/e1          # E1 书内窗口双裁判证据支持率（因果比较限于 Ours-Full vs Ours-2Stage）
python -m experiments.scoring.fact_retention --runs experiments/data/runs \
    --gold experiments/data/gold/<adjudicated|pooled> \
    --windows experiments/data/drafting/windows --context-mode both \
    --out experiments/data/output/scores/<version>/e1          # E1 事实保留双版评分（纯结构版主表 + 含描述完整版参照）
python -m experiments.expkit.synth.blind_pool build --runs experiments/data/runs \
    --gold experiments/data/gold/adjudicated \
    --windows experiments/data/drafting/windows \
    --out experiments/data/gold/pooled                         # Stage2-Eval 单盲池化抽样（随后 apply）
python -m experiments.scoring.audit_score --audit experiments/data/audit \
    --out experiments/data/output/scores/<version>/e2          # E2 五层母体加权与双源零污染审计
python -m experiments.scoring.qa_rule --answers <run>/answers.csv \
    --contexts <run>/contexts.jsonl --qa experiments/data/gold/qa/qa.jsonl \
    --out experiments/data/output/scores/<version>/rule/<COND>
python -m experiments.scoring.judge_layer --answers <run>/answers.csv \
    --qa experiments/data/gold/qa/qa.jsonl \
    --out experiments/data/output/scores/<version>/e3/judge/<COND> [--judges judge_a,judge_b]
python -m experiments.scoring.judge_calibration \
    --set experiments/data/drafting/synth/calibration-set.jsonl \
    --judges judge_a,judge_b --out experiments/data/output/scores/<version>/calibration
```

- E3 产物：`judgements.jsonl / disputes.csv / summary.json / judge-cost.jsonl`（裁判成本独立于作答成本，论文成本表分开报）。E1 证据支持率经 `judge_layer.score_e1` 调用（原 `map_predicates` 自由谓词映射按 6.D2 退出正式评分链，仅留离线探索）。
- 模型角色绑定：`answer_open` / `answer_closed` 经本机 `claude -p`（`runtime/claude_cli.py`）执行 `glm-5.3`；双裁判异源定为 `judge_a` 经本机 `claude -p` 执行 `glm-5.4`、`judge_b` 经本机 Antigravity CLI（`agy -p`，`runtime/agy_cli.py`）执行 `gemini-4-hydrogen`；`configs/models.json` 的 `roles` 与 `d1_matrix` 为**唯一切换点**。
- 真实 API 冒烟记录见 `runners/smoke-qa.md`。

E4 稳定性 + 草稿审定链 + Stage1 门禁：

```bash
python -m experiments.expkit.stability.perturb_match --runs experiments/data/runs/E4 \
    --baseline experiments/data/runs/Ours-Full/r1-<日期> \
    --out experiments/data/output/scores/synth-draft/e4/perturb-matches   # 扰动前后的实体配对表（自动切出第 7 章基线，离线不调模型）
python -m experiments.scoring.stability \
    --deliverable-runs experiments/data/runs/Ours-Full \
    --runs experiments/data/runs/E4 \
    --out experiments/data/output/scores/synth-draft/e4 \
    --perturb-baseline experiments/data/runs/Ours-Full/r1-<日期> \
    --perturb-matches-dir experiments/data/output/scores/synth-draft/e4/perturb-matches   # 最终交付物三轮稳定性 + 第 7 章扰动不变性
# 草稿审定链（RUNBOOK-Stage1-Run 第 2 步逐条执行）：
python -m experiments.expkit.synth.cli_synth windows \
    --tables 04-knowledge/tables --coverage 04-knowledge/tables/s2-coverage.csv \
    --chapters 7,15 --n-segments 20,17 \
    --out experiments/data/drafting/windows
python -m experiments.expkit.synth.cli_synth extract \
    --windows experiments/data/drafting/windows --chapters 7,15 \
    --out experiments/data/drafting/drafts
python -m experiments.expkit.synth.cli_synth preannotate \
    --audit experiments/data/audit --out experiments/data/drafting/drafts
python -m experiments.expkit.synth.cli_synth diff \
    --drafts experiments/data/drafting/drafts --chapters 7,15 \
    --out experiments/data/drafting/synth
python -m experiments.expkit.synth.cli_synth derive \
    --dir experiments/data/drafting/drafts/draft_a/windows-ch7 \
    --out experiments/data/drafting/synth/derived-rel-a-ch7.csv
python -m experiments.expkit.synth.cli_synth build-gold \
    --synth experiments/data/drafting/synth --chapters 7,15 \
    --mode synth-draft --out experiments/data/drafting/adapted-synth-draft   # Stage2-Gold 换 --mode adjudicated --out experiments/data/gold/adjudicated
python -m experiments.expkit.synth.cli_synth calibration \
    --merged experiments/data/drafting/synth --qa experiments/data/gold/qa/qa.jsonl \
    --out experiments/data/drafting/synth/calibration-set.jsonl
python -m experiments.expkit.gate.stage1 --stage Stage1-Run \
    --runs experiments/data/runs --scores experiments/data/output/scores \
    --indexes experiments/.work/index --audit experiments/data/audit \
    --drafting experiments/data/drafting      # Stage1-Run / Stage1-Dryrun 门槛
```

- 扰动文本：`expkit/stability/perturb.py`（`reflow` / `headers` / `footnotes` × `p1` / `p2`，确定性、语义保持由测试约束）；E4 轮次产物布局见 `protocols/e4-runs.md`。冻结原书的脚注引用是贴在句末标点、逗号、引号或词尾的裸数字（如 `Rome,1`、`Amsterdam1;`），`footnotes` 按这个写法识别标记、只挪标记不动其他字符；`prepare_e4` 组装沙箱前核对每种扰动确实改了文本，空操作即中止。
- 扰动匹配表：`expkit/stability/perturb_match.py` 以基线轮实体为基线侧、各扰动变体为系统侧，离线跑与 E1 同一套实体匹配（不调 LLM）；只有名称或别名精确一致的配对自动确认，其余保留但不确认、不进分子，各变体的保留配对数与未确认数写进 `perturb_matches_meta.json` 与 `stability.json`。已有匹配表默认不覆盖，重新生成加 `--force`。
- 草稿审定链 = AI 先写答案草稿、人工后审定：两条调模型命令以 `draft_a`/`draft_b` 两角色各跑一遍（成本行 `system="synth"`，落 `experiments/data/drafting/drafts/<role>/`）——`extract`（窗口逐段穷尽抽取）、`preannotate`（审计抽样表预裁决）。两角色为方法异构：`draft_a` 走单发 API，`draft_b` 经 `expkit/runtime/claude_cli.py` 走本机 `claude -p`（`--bare` 零工具无头 agent，模型 `glm-5.3`；thinking 开启、`CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000`、`cli_timeout_s=2400`、超时 `taskkill /T` 树杀），以降低两侧同错的相关风险。
- `extract` 窗口抽取遵循 **Schema v3 + v12 单向规范词表**（`mentions` + 结构化 `statements`）：`subj` 必须特定实体/概念（组引用），`pred` 遵循 v12 受控 59 单向规范谓词 `∪ unmapped`，LLM 输出精确原文子串 `surface / quote` 与同段 `occurrence`，由 `expkit/synth/grounding.py` 确定性反算 `[start_char, end_char]`；九类词表单一来源 `expkit/entity_types.py`；提示词语义准则的 18 判定案例回归集见 `tests/fixtures/extract-regression-cases.json`（设 `EXTRACT_REGRESSION_API=1` 复跑真实 API 回归）。
- `diff` 按同段字符跨度 IoU 一对一配对并生成并集审定表 `review-windows-*.csv` 与跨段聚类草稿 `cluster-draft.csv`；`derive` 派生关系视图（损耗披露 `derive-meta.json`）；`calibration` 自一致项挑 50 道校准题（`human_verdict` 留空待用户前置裁决）。
- 执行手册：`runners/RUNBOOK-Stage1-Run.md` / `runners/RUNBOOK-Stage1-Dryrun.md`（`Stage1-Run` 产物只冻结一次，`Stage1-Dryrun` 数字不进论文）。预标注小冒烟记录见 `runners/smoke-stage1.md`。

## 密钥与模型

LLM 经 OpenAI 兼容接口或本机 CLI 代理调用，密钥只走环境变量（角色→变量见 `configs/models.json` 的 `api_key_env`）。DeepSeek 侧基线各绑独立密钥（按批计费隔离）：`Onestep` / `SingleShot-Contract`（DeepSeek 轨）`ONESTEP_DEEPSEEK_API_KEY`、`Twostage` `TWO_STEP_DEEPSEEK_API_KEY`、`GraphRAG` `GRAPHRAG_DEEPSEEK_API_KEY`、`LightRAG` `LIGHTRAG_DEEPSEEK_API_KEY`（含 E3 `LightRAG` 检索的关键词抽取调用）；`draft_a` / `e4_cross` / `match_assist` / `ours_deepseek` 共用 `DEEPSEEK_API_KEY`；GLM 侧两个框架索引角色（`graphrag_glm` / `lightrag_glm`）使用 `GLM_API_KEY`（`ours_main` / `singleshot_contract_main` / `onestep_glm` / `twostage_glm` / `answer_open` / `answer_closed` / `draft_b` / `judge_a` 走本机 `claude -p`，`judge_b` 走本机 `agy -p`，不消费 `api_key_env`），向量与重排用 `EMB_API_KEY`。
运行器（`common.check_models`）与 `ChatClient` 构造时自动装载 `experiments/configs/.env`（其次仓库根 `.env`），已设的真实环境变量优先；`.env` 已被 `.gitignore` 忽略（不入库）。任何文件不得写入密钥。
