# gold/：金标（评分用的正确答案集）

本项目口径：**金标 = 直接给出标准答案的测试数据集 + 答案键**，答案来自原文与外部知识、由人工审定，与被评系统标签隔离。因此——

- “AI 先写草稿、人工后审定”链路上的中间产物**不是金标**，住 [`../drafting/`](../drafting/README.md)；
- 从系统输出抽行来判对错的**不是金标**，住 [`../audit/`](../audit/README.md)（那是 E2 的抽样审计；用系统产出当金标评系统即循环论证）。

| 目录 | 内容 | 谁生成 | 何时 |
|---|---|---|---|
| `qa/` | QA 题集 `qa.jsonl`（120 题，`seed=7` 一次生成禁止重生成；每题附参考答案=答案键）+ `qa.meta.json` | `expkit.qa.qa_gen` | `Stage1-Run` |
| `adjudicated/` | 事前人工审定后的正式金标（不看系统输出；审完 `review-windows-*` 与 `cluster-draft.csv` 后派生） | 人工裁决 + `cli_synth build-gold --mode adjudicated` | `Stage2-Gold` |
| `pooled/` | 赛后剥离系统标签单盲池化补漏后的正式金标（论文主表口径，并报相对 `adjudicated` 的差值） | 单盲人工裁决 + `blind_pool.apply_blind_pool` | `Stage2-Eval` |
