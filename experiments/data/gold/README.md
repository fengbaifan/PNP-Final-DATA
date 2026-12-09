# gold/：金标（评分用的正确答案集）

本项目口径：**金标 = 直接给出标准答案的测试数据集 + 答案键**，答案来自原文与外部知识、由人工审定，与被评系统标签隔离。因此——

- “模型先出候选、人工后审定”链路上的候选与空跑草稿**不是金标**，住 [`../drafting/`](../drafting/README.md)；
- 从系统输出抽行来判对错的**不是金标**，住 [`../audit/`](../audit/README.md)（那是 E2 的抽样审计；用系统产出当金标评系统即循环论证）。

| 目录 / 文件 | 内容 | 谁生成 | 何时 |
|---|---|---|---|
| `adjudication-pages/<页块>.jsonl`、`adjudication-record.jsonl` | 审定记录。前者是在标注工具里审过的页，每页一个文件，由 `record-from-cas` 从导出的 CAS 转成，重新导出后整页替换；后者是主记录，追加写，放不在工具里做的补充决定。读的时候页文件在前、主记录在后，针对同一对象以后一条为准 | 人工审定 + `expkit.goldbuild record-from-cas` | `Stage2-Gold` |
| `adjudicated/` | 事前人工审定后的正式金标，不看系统输出：`entities.jsonl`（实体是跨页的簇，每处提及带页块内偏移）与 `statements.jsonl`（每条断言带证据与来历），另带 `summary.json`、`build-meta.json`；实体匹配之后同一目录下还有 `entity_matches.csv`（逐章配对） | `expkit.goldbuild build-gold --mode adjudicated` | `Stage2-Gold` |
| `pooled/` | 赛后单盲池化之后的一份完整金标：`adjudicated` 的全部记录加上采纳的池化项（来历记 `pooled`，每条带页块与证据），匹配表加上新补的配对，另有 `blind_pool_audit.json`。论文主表口径，并报相对 `adjudicated` 的差值 | 单盲人工裁决 + `expkit.goldbuild pool-apply` | `Stage2-Eval` |
| `qa/` | 正式 QA 题集 `qa.jsonl`（120 题，`seed=7`；每题附参考答案）+ `qa.meta.json`（记所依据的两张金标表的哈希）。**正式题集带着人工核验结果，一经核验不得重生成**；绑定空跑草稿的空跑题集另放在 `../drafting/qa/`，随空跑草稿重新生成 | `expkit.qa.qa_gen` | `Stage2-Gold` |

盘上现在没有题集：旧链路出的那一份（里面没有人工核验结果）已连同它依据的草稿在 2026-12-09 删除，等 `adjudicated/` 建成后生成。`adjudicated/` 与 `pooled/` 目前都还没有。
