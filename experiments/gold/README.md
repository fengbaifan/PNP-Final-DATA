# gold/：金标（正确答案）相关产物

金标 = 评分用的正确答案集。本目录按构建阶段分子目录；术语对照见
experiments/README.md「术语表」。

| 目录 | 内容 | 谁生成 | 何时 |
|---|---|---|---|
| `audit/` | 审计抽样表五层 G-ENT/G-STMT/G-REL/G-DEC/G-FLD.csv（共 1,250 行，每行带空白裁决列）+ `_meta.json`（抽样元数据） | `expkit.audit.sheets.build_sheets`（已入库） | 已生成（seed 20261030） |
| `windows/` | 原文窗口 windows-ch{7,15}.csv（各 20 个连续已复核段原文） | `cli_synth windows` | 0b 第 2 步 |
| `drafts/` | 双模型预标注草稿 `<role>/`（gold_synth_a、gold_synth_b 各一份；含 cost.jsonl，system=synth） | `cli_synth preannotate` | 0b 第 2 步（调模型） |
| `synth/` | 双草稿比对结果：merged-*.csv（一致项 = 合成金标 v0 分母）、disputes-*.csv（分歧优先队列，1a 人工先看）、calibration-set.jsonl（裁判校准题 ~50 条，human_verdict 留空待用户填） | `cli_synth diff` / `cli_synth calibration` | 0b 第 2 步 |
| `qa/` | QA 题集 qa.jsonl（120 题，seed=7 一次生成禁止重生成） | `expkit.qa.qa_gen` | 0b 第 5 步 |
| `v1.0/` | 人工审定后的正式金标（1a 产出；论文数字全部用它算） | 人工裁决 | Phase 1a |
