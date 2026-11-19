# data/：一切数据产物

本目录集中存放实验的全部数据产物；`data/` 之外是装置（代码 `expkit/`、
`scoring/`、`runners/`，配置 `configs/`，协议文档 `protocols/`）。
归档、忽略规则、复现包打包都按这条边界切。

| 目录 | 是什么 | 金标？ |
|---|---|---|
| `gold/` | 金标：qa/（E3 题集+参考答案）、v1.0/（E1 人工审定答案键，1a 产出） | ✅ 唯二金标住这里 |
| `drafting/` | 草稿审定链：原文窗口、双模型草稿、合成草稿 v0、草稿适配版 | ❌ |
| `audit/` | E2 审计抽样表（五层 1,250 行，从系统输出抽样） | ❌ |
| `runs/` | **被评系统**的输出（0b 一次冻结，此后只换新 run_id） | ❌ |
| `output/scores/` | **评分装置**的输出，按答案键版本分目录（gitignored，可重生成） | ❌ |
| `output/reports/` | **评分装置**的输出：论文表图，由 runs+scores 重生成（generated/ 子目录 gitignored） | ❌ |

两条内线：上半层（gold/drafting/audit）是**人裁答案**的工作台，全部 git
跟踪；`runs/` 是被评系统产物、`output/` 是评分装置产物——谁产出的就归谁，
两者分开住。各子目录语义详见其 README（gold/、drafting/、audit/）。
