# 测评实验工程与方法学文档（`docs/experiments/`）

本目录集中存放**面向人工阅读、方法预注册与审查归档**的实验文档，与 [`../../experiments/`](../../experiments/README.md) 中的可执行实验装置（代码、声明式配置、运行时代理协议 `protocols/` 与实验数据 `data/`）严格分离：

- **[ANALYSIS-PLAN.md](ANALYSIS-PLAN.md)**：正式评分前冻结的指标族、分母口径、成对 Bootstrap / McNemar / Holm 检验与 M14 噪声门槛定义。
- **`runbooks/`**（分阶段人工操作手册与 API 冒烟记录）：
  - [RUNBOOK-Stage1-Run.md](runbooks/RUNBOOK-Stage1-Run.md)：系统真实运行与抽取金标的候选生成手册
  - [RUNBOOK-Stage1-Dryrun.md](runbooks/RUNBOOK-Stage1-Dryrun.md)：用空跑草稿（只取两个模型都提出的候选）空跑验证评分装置的手册（数字不进论文）
  - [RUNBOOK-Stage2-Gold-and-Eval.md](runbooks/RUNBOOK-Stage2-Gold-and-Eval.md)：抽取金标审定、问答无据题核验、E2 合表与单盲池化终评手册
  - `smoke*.md`：各通道与运行器真实 API 冒烟留档
- **`reviews/`**（实验设计审查与代码实现审计归档）：
  - [2026-11-26-experiment-design-review.md](reviews/2026-11-26-experiment-design-review.md)
  - [2026-11-28-eval-implementation-audit.md](reviews/2026-11-28-eval-implementation-audit.md)

> **边界说明**：[`../../experiments/protocols/`](../../experiments/protocols/)（`agent-runs.md`、`e4-runs.md`、`e1-boundary-case-study.md` 等）是沙箱构建器直接注入独立代理会话的**运行时实验输入契约**，属于测试实验本体，因此保留在 `experiments/protocols/` 下。
