# drafting/：金标草稿审定链（本目录一切产物都不是金标）

链条（`cli_synth`，RUNBOOK-0b 第 2 步）：原文窗口 → 双模型草稿（2a 窗口穷尽
抽取=金标推进；2b 审计表预裁决=E2 轨道，可后补）→ 比对（一致项 = 合成草稿
v0 分母；分歧项 = 人工优先队列）→ 裁判校准题集。
答案键经 1a 人工审定后冻结进 [`../gold/v1.0/`](../gold/README.md)。

| 目录 | 内容 | 谁生成 |
|---|---|---|
| `windows/` | 原文窗口 windows-ch{7,15}.csv（20+17 段；_meta.json 的 texts_sha256 冻结内容） | `cli_synth windows` |
| `drafts/` | 双草稿 `draft_a/`、`draft_b/`（各含审计五层裁决草稿 + 各章穷尽抽取两份 CSV〔schema v2：mentions + 结构化 statements，无独立 relations 层〕+ cost.jsonl，system=synth；2026-11-21 起 draft_a 走单发 API、draft_b 走本机 claude -p 零工具无头通道〔模型 glm-5.3，契约两侧相同〕，计价 ¥/1M in/out=8/28；各输出单位旁 *.progress.jsonl 为逐行/段断点与留痕（2026-11-21 并行化起，恒开） | 窗口抽取=`cli_synth extract`（2a）；审计裁决草稿=`cli_synth preannotate`（2b） |
| `synth/` | 比对结果：merged-\*.csv（一致项 = 合成草稿 v0，**非金标**，0c 评分空跑专用）、disputes-\*.csv（分歧优先队列，1a 人工先看）、derived-rel-\*.csv（`cli_synth derive` 派生的关系视图 + derive-meta.json 损耗披露）、calibration-set.jsonl（裁判校准题 ~50 条，human_verdict 留空待用户填） | `cli_synth diff` / `cli_synth derive` / `cli_synth calibration` |
| `adapted-v0/` | 0c 空跑的草稿适配版（`goldadapt` 产出的评分输入格式；非金标，不得写入 gold/） | `expkit.match.goldadapt`（0c 编排） |
