# 实验装置（experiments 分支）

依据 spec：`docs/superpowers/specs/2026-10-30-kb-evaluation-design.md`。
本目录为论文实验工件：`expkit/` 共享库，`scoring/` 评分入口，`configs/` 冻结配置，
`gold/<version>/` 金标，`runs/` 系统输出（冻结一次），`scores/<version>/` 评分输出，
`reports/` 论文表图。规则层测试：`pytest tests/test_exp_*.py`。

expkit 九个功能子包：runtime（LLM 调用与计费）、freeze（输入冻结）、
audit（审计抽样表）、synth（合成金标链）、match（端点匹配与金标适配）、
qa（题集与检索索引）、analysis（指标与统计）、stability（E4 扰动）、
gate（运行包校验与 0b/0c 门槛）；每包一句平常话的导览见
`expkit/__init__.py`。

## 总览（先读这节）

**两阶段执行**（spec §1–§2）：Phase 0 全量真实运行——系统输出与金标解耦，
`runs/` 只冻结一次；用双模型合成金标 v0 跑通全评分链（0b 运行、0c 评分空跑，
**数字不进论文**）→ Phase 1 人工审定金标 v1.0（分歧优先、不读系统输出）后
**仅重跑评分层**出论文数字。人工触点最小集见 spec §1。

**实验矩阵**：

| 实验 | 内容 | 载体 |
|---|---|---|
| E1 | 构建方法对照+消融：B0/B1/B2/B3 四基线 + S-Full 与三消融（S-S3/S-NoEvidence/S-ContextRules），第 7+15 章冻结输入 | `runners/b0–b3` + `protocols/agent-runs.md` |
| E2 | 建成 KB 五层金标（G-ENT/STMT/REL/DEC/FLD）分层抽样审计 | `expkit/audit` + `gold/audit/` |
| E3 | 下游 QA：同一题集（单跳50/多跳35/限定15/无据20）在 C1–C6 六条件下配对比较 | `expkit/qa` + `runners/qa_answer` |
| E4 | 稳定性：重复重跑 ×3、中性扰动、跨模型复制；**稳定≠正确** | `expkit/stability` + `scoring/stability` + `protocols/e4-runs.md` |

**文档地图**（要什么信息看哪里）：

| 要什么 | 看哪 |
|---|---|
| 设计、两阶段架构、完整性红线、决策记录 | `docs/superpowers/specs/2026-10-30-kb-evaluation-design.md` |
| 指标族与分母口径（真实运行前冻结） | `ANALYSIS-PLAN.md` |
| 真实执行步骤（模型切换后启动） | `runners/RUNBOOK-0b.md` / `runners/RUNBOOK-0c.md` |
| S 系代理运行与 E4 轮次协议 | `protocols/agent-runs.md` / `protocols/e4-runs.md` |
| 命令用法 | 本文件「用法」节 |
| 四批实施过程与终审记录 | `docs/superpowers/plans/` 四份计划 |
| 真实 API 冒烟记录 | `runners/smoke*.md` |

## 术语表（表达必要但不通用的代号，首次使用处亦有随文解释）

| 代号 | 一句话解释 |
|---|---|
| 0b / 0c | 两阶段执行的前后半：0b=切终评模型后真实跑全部被评系统、输出冻结进 runs/；0c=用合成金标 v0 把评分链空跑一遍验证装置（数字不进论文） |
| 1a / 1b | 1a=人工审定金标（分歧优先、不读系统输出）→ 冻结 gold/v1.0；1b=审定后仅重跑金标依赖的评分层 |
| v0 / v1.0 | 合成金标（双模型一致项草稿） / 人工审定的正式金标（论文数字唯一来源） |
| G-ENT / G-STMT / G-REL / G-DEC / G-FLD | 五层金标层名：提及、断言、关系、对齐决定、字段 |
| E1–E4 | 四组实验：E1 构建方法对照+消融、E2 建成 KB 审计、E3 下游问答、E4 稳定性 |
| C1–C6 | 问答实验六种检索条件：闭卷 / 书 / KB / 书+KB / GraphRAG / LightRAG |
| merged-* / disputes-* | 双模型草稿比对产物：一致项（=v0 分母） / 分歧优先队列（人工先看） |
| gold_synth_a / gold_synth_b | 合成金标预标注双模型角色名（models.json 唯一切换点，终评须异源） |
| judge_a / judge_b | 评分裁判双模型角色名 |
| exp-v1.0 | main 上钉住全书知识表快照的 git tag（实验输入冻结基线） |

**当前状态**（2026-11-18，随里程碑更新）：四批装置全部就绪；装置测试
2026-11-18 全量复跑 216 passed（含合成金标链四步命令行入口 cli_synth
的编排测试）；models.json 15 角色全 deepseek 占位。
**下一步（用户驱动）**：切换 models.json 为终评矩阵 → main 打 `exp-v1.0` tag +
`cli_freeze` 复验 → 按 RUNBOOK-0b 真实执行（runs 一次冻结）→ RUNBOOK-0c。
待裁决：preannotate `extract.md` 是否注入九类类型词表。

## 用法

装置级命令：

```bash
python -m experiments.expkit.freeze.cli_freeze            # 冻结输入 manifest（真实运行前一次）
python -m experiments.scoring.rule_layer --runs runs --gold gold/<v> --out scores/<v> [--sources <dir>]
pytest tests/test_exp_*.py -v                       # 装置测试
```

基线运行器（E1 的 B0/B1 脚本化、B2/B3 框架；均从仓库根运行，密钥自动装载）：

```bash
python -m experiments.runners.b0_naive    --chapter 7 --run-id r1            # 朴素一次成型基线
python -m experiments.runners.b1_twostage --chapter 7 --run-id r1 [--chunk-chars 3000]
python -m experiments.runners.b2_graphrag --chapter 7 --run-id r1 [--workdir <dir>]
python -m experiments.runners.b3_lightrag --chapter 7 --run-id r1 [--workdir <dir>]
```

- 通用参数：`--chapter` 章号、`--run-id` 运行标识（缺省 r1）、`--out-root` runs 根
  （缺省 `experiments/runs`，产物布局 `<out-root>/<B*>/<run_id>/`，`system` 字段=目录名）。
- B2/B3 的 `--workdir` 缺省 `experiments/.work/b{2,3}/<run_id>`（gitignored，框架索引
  大产物不入库；复用时自动清 metrics/output/logs、保留 LLM 缓存）。
- B2 受控容忍口径：DeepSeek 端点不支持 json_schema response_format，社区报告链失败
  且 finalize_graph 产物完整时按产物边界继续并在 cost note 与 index.log 双披露
  （详见 `runners/smoke.md` 修复记录节）。
- LLM 辅助匹配（`expkit/match/matching.py`）无 CLI，按 `protocols/agent-runs.md`
  协议驱动（含重复端点对扫描与阶段→产物投影）；真实 API 冒烟记录见
  `runners/smoke.md`。
- **S 系（S-Full 与三消融）无 CLI——被评系统就是 S0–S7 语义流水线本身**：
  由代理会话（模型与 models.json `b01_main` 同族同款）按 `protocols/agent-runs.md`
  执行——复验冻结输入 → 按 .agents/skills 冻结版本完成第 7/15 章语义工作
  （消融差异见协议第 2 条）→ 产物写 `runs/<S-名>/<run_id>/`（布局同 B 系，
  实体 id 用 KU 路径，成本为代理上下文用量估算、note 标 estimated）→
  `runpack.validate`（Python API，无 CLI）通过后冻结，重跑用新 run_id
  （`r<N>-<yyyymmdd>`）；会话要点与消融差异写 `_meta.json`。轮次按
  RUNBOOK-0b §4：S-Full ×3、三消融各 ×1。

QA 题集与 C1–C6 作答（计划 3；题集生成需要 04-knowledge/tables）：

```bash
python -m experiments.expkit.qa.qa_gen --tables 04-knowledge/tables \
    --out gold/qa/qa.jsonl [--counts single=50,multi=35,qualifier=15,unsupported=20] [--seed 7]
python -m experiments.expkit.qa.retrieval --mode book --inputs 02-sources/02-Markdown \
    --out experiments/.work/index/book.npz        # C2/C4 书索引（全书）
python -m experiments.expkit.qa.retrieval --mode kb --inputs 04-knowledge/tables \
    --out experiments/.work/index/kb.npz          # C3/C4 KB 事实索引
python -m experiments.runners.qa_answer --qa gold/qa/qa.jsonl --condition C3 \
    --answer-role answer_closed --kb-index experiments/.work/index/kb.npz \
    [--run-id r1] [--out-root experiments/runs/qa]
```

- 条件参数：C1 无检索参数；C2 `--book-index`；C3 `--kb-index`；C4 两者；
  C5 `--b2-index-dir`（指向**含 entities.parquet 的 GraphRAG output 目录**，
  即 `<workdir>/output`）；C6 `--b3-workdir`（LightRAG 工作目录）。
- 作答角色：C1 用 `answer_closed`，C2–C6 用 `answer_open`（models.json 角色名）。
- reranker（本机 vLLM bge-reranker `:8001`）：C2/C4 检索 embed top-20 → rerank
  top-5；服务不可用自动降级 embed 序并在 contexts meta 与产物显式披露
  （`rerank: "skipped(…)"`），不静默。

评分层（规则 + 裁判 + 校准）：

```bash
python -m experiments.scoring.qa_rule --answers <run>/answers.csv \
    --contexts <run>/contexts.jsonl --qa gold/qa/qa.jsonl --out scores/<v>/rule/<COND>
python -m experiments.scoring.judge_layer --answers <run>/answers.csv \
    --qa gold/qa/qa.jsonl --out scores/<v>/e3/judge [--judges judge_a,judge_b]
python -m experiments.scoring.judge_calibration --set tests/fixtures/calibration-set-example.jsonl \
    --judges judge_a --out scores/<v>/calibration
```

- E3 产物：`judgements.jsonl / disputes.csv / summary.json / judge-cost.jsonl`
  （裁判成本独立于作答成本，论文成本表分开报）。E1 证据支持率与 B2/B3 自由
  谓词映射经 `judge_layer.score_e1 / map_predicates`（Python 入口，0c 编排调用）。
- 模型占位：judge_a/judge_b/answer_open/answer_closed 装置期一律 deepseek 占位，
  `configs/models.json` 的 roles 为**唯一切换点**；终评模型矩阵（裁判目标含 GPT）
  在 Phase 0b 冻结时确认后改 roles 表即可，代码无硬编码模型名。
- 真实 API 冒烟记录见 `runners/smoke-qa.md`（裁判/检索/作答/C5/C6/校准全链，
  总花费 ≈¥0.05）。

E4 稳定性 + 合成金标 + Phase 0b/0c 装置（计划 4；除 preannotate 外全部离线可测）：

```bash
python -m experiments.scoring.stability --runs runs/E4 --out scores/v0/e4 \
    [--groups "repeat/*,crossmodel/*"]   # 四集 Jaccard + 成本波动（稳定≠正确）
# 合成金标链四步（RUNBOOK-0b 第 2 步逐条执行；除第 2 步外均离线）：
python -m experiments.expkit.synth.cli_synth windows \
    --tables 04-knowledge/tables --coverage 04-knowledge/tables/s2-coverage.csv \
    --chapters 7,15 --out experiments/gold/windows        # 1) 抄各章 20 段原文
python -m experiments.expkit.synth.cli_synth preannotate \
    --audit experiments/gold/audit --windows experiments/gold/windows \
    --chapters 7,15 --out experiments/gold/drafts          # 2) 双模型各预标注一遍
python -m experiments.expkit.synth.cli_synth diff \
    --drafts experiments/gold/drafts --chapters 7,15 \
    --out experiments/gold/synth                           # 3) 比对：一致/分歧分堆
python -m experiments.expkit.synth.cli_synth calibration \
    --merged experiments/gold/synth --qa experiments/gold/qa/qa.jsonl \
    --out experiments/gold/synth/calibration-set.jsonl     # 4) 挑 50 道校准题
python -m experiments.expkit.gate.phase0 --phase 0b --runs runs --scores scores \
    --indexes .work/index --gold gold    # 0b/0c 完备性门槛（不全绿退出码非 0）
```

- 扰动文本：`expkit/stability/perturb.py`（reflow/headers/footnotes ×v1/v2，确定性、
  语义保持由测试约束）；E4 轮次产物布局见 `protocols/e4-runs.md`。
- 合成金标链 = AI 先写正确答案草稿、人工后审定：第 2 步 `preannotate`
  （`fill_audit` 逐行填审计抽样表 + `extract_windows` 逐段穷尽抽取，唯一调
  模型的一步）以 gold_synth_a/b 两角色各跑一遍（成本行 system="synth"，
  落 gold/drafts/<role>/）；第 3 步 `diff` 比对两份草稿出 merged-*/disputes-*；
  第 4 步 `calibration_set` 自一致项挑 50 道校准题（human_verdict 留空待
  用户前置裁决）。枚举值配置 `configs/preannotate.json`；非法值重试一次后
  留空计数，不中断。
- 计划 4 占位角色：gold_synth_a / gold_synth_b（合成金标双模型）、e4_cross
  （E4 跨模型）同为 deepseek 占位，唯一切换点同上；真实异源模型随终评矩阵
  在 0b 冻结时确认。
- 真实 0b/0c 执行手册：`runners/RUNBOOK-0b.md` / `RUNBOOK-0c.md`（模型切换
  后才启动；0b 产物只冻结一次，0c 数字不进论文）。预标注小冒烟见
  `runners/smoke-phase0.md`（¥0.10；含 extract 类型词表待裁决项）。

## 密钥与模型

LLM 经 OpenAI 兼容接口调用（DeepSeek chat + 本机 bge-m3 embed），密钥只走环境变量：
`DEEPSEEK_API_KEY`、`EMB_API_KEY`（见 configs/models.json 的 api_key_env）。
C2 重排用本机 vLLM `:8001` bge-reranker（免计费、无密钥校验，`EMB_API_KEY` 占位复用；
服务不可用时检索降级为 embed 序并在产物显式披露）。
运行器（common.check_models）与 ChatClient 构造时自动装载 `experiments/configs/.env`
（其次仓库根 `.env`），已设的真实环境变量优先；`.env` 已被 .gitignore 忽略（不入库）。
框架索引（GraphRAG/LightRAG）复用相同环境变量。任何文件不得写入密钥。
