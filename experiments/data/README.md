# data/：一切数据产物

本目录集中存放实验的全部数据产物；`data/` 之外是可执行装置（总控入口 `cli.py`，代码 `expkit/`、`scoring/`、`runners/`，配置 `configs/`，运行时代理协议 `protocols/`；面向人工的操作手册 `runbooks/`、分析计划 `ANALYSIS-PLAN.md` 与审查记录归档于仓库 `docs/experiments/`）。归档、忽略规则、复现包打包都按这条边界切。

| 目录 | 是什么 | 金标？ |
|---|---|---|
| `gold/` | 金标与审定记录：`adjudication-pages/` 与 `adjudication-record.jsonl`（人工审定候选的记录）、`adjudicated/`（E1 事前人工审定金标）、`pooled/`（E1 赛后单盲池化补漏后的完整金标）、`qa/`（E3 正式题集与参考答案） | ✅ 仅此处为金标 |
| `windows/` | 原文窗口：从第 7、15 章原文切出的 32 个连续正文页块，冻结的评测范围，候选生成与各版本评分共用（`expkit.goldbuild windows` 生成） | ❌ 是评测范围，不是金标 |
| `drafting/` | 候选与空跑草稿：两个模型的原始输出、候选、空跑草稿 `synth-draft/`、空跑题集，以及 E2 审计的预裁决草稿与比对结果、裁判校准题集 | ❌ |
| `audit/` | E2 审计抽样表（五层 1,250 行，从系统输出抽样） | ❌ |
| `runs/` | **被评系统**的输出（`Stage1-Run` 一次冻结，此后只换新 `run_id`） | ❌ |
| `output/scores/` | **评分装置**的输出，按答案键版本（`synth-draft` / `adjudicated` / `pooled`）分目录（gitignored，可重生成） | ❌ |
| `output/reports/` | **评分装置**的输出：论文表图，由 `runs+scores` 重生成 | ❌ |

两条内线：上半层（`gold/`、`windows/`、`drafting/`、`audit/`）是**人裁答案**及其依据的工作台；`runs/` 是被评系统产物、`output/` 是评分装置产物——谁产出的就归谁，两者分开住。入库规则按能否重新生成划分（见 [`../README.md`](../README.md)「版本、复现与数据入库」）：可再生的机器数据迭代期不入库，人工成果从产生起入库。整个 `data/` 被 `.gitignore` 忽略，只有 `audit/` 的抽样表与 `windows/` 是早先显式入库的；当前生成的临时数据资产（候选与它的原始输出、空跑草稿、空跑题集、池化的盲审表等）一律不入库；审定记录（`gold/adjudicated-pages/` 与 `gold/adjudication-record.jsonl`）是人工成果，开始审定时要给它们放开忽略规则。各子目录语义详见其 README（`gold/`、`drafting/`、`audit/`）。
