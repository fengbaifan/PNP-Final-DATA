# data/：一切数据产物

本目录集中存放实验的全部数据产物；`data/` 之外是可执行装置（总控入口 `cli.py`，代码 `expkit/`、`scoring/`、`runners/`，配置 `configs/`，运行时代理协议 `protocols/`；面向人工的操作手册 `runbooks/`、分析计划 `ANALYSIS-PLAN.md` 与审查记录归档于仓库 `docs/experiments/`）。归档、忽略规则、复现包打包都按这条边界切。

| 目录 | 是什么 | 金标？ |
|---|---|---|
| `gold/` | 金标：`qa/`（E3 题集+参考答案）、`adjudicated/`（E1 事前人工审定金标）、`pooled/`（E1 赛后单盲池化补漏金标） | ✅ 仅此处为金标 |
| `windows/` | 原文窗口：从第 7、15 章原文切出的 32 个连续正文页块，冻结的评测范围，金标推导与各版本评分共用（`cli_synth windows` 生成） | ❌ 是评测范围，不是金标 |
| `drafting/` | 草稿审定链：双模型草稿、合成草稿 `synth-draft` 及草稿适配版 `adapted-synth-draft/` | ❌ |
| `audit/` | E2 审计抽样表（五层 1,250 行，从系统输出抽样） | ❌ |
| `runs/` | **被评系统**的输出（`Stage1-Run` 一次冻结，此后只换新 `run_id`） | ❌ |
| `output/scores/` | **评分装置**的输出，按答案键版本（`synth-draft` / `adjudicated` / `pooled`）分目录（gitignored，可重生成） | ❌ |
| `output/reports/` | **评分装置**的输出：论文表图，由 `runs+scores` 重生成 | ❌ |

两条内线：上半层（`gold/`、`windows/`、`drafting/`、`audit/`）是**人裁答案**及其依据的工作台，全部 git 跟踪；`runs/` 是被评系统产物、`output/` 是评分装置产物——谁产出的就归谁，两者分开住。各子目录语义详见其 README（`gold/`、`drafting/`、`audit/`）。
