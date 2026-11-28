# drafting/：金标草稿审定链（本目录一切产物都不是金标）

链条（`cli_synth`，`RUNBOOK-Stage1-Run.md` 第 2 步）：原文窗口 → 双模型异构草稿（`extract` 窗口穷尽抽取=金标推进；`preannotate` 审计表预裁决=E2 轨道）→ 比对（一致项 = 合成草稿 `synth-draft` 分母；并集与分歧项 = 人工审定表）→ 裁判校准题集。
答案键经 `Stage2-Gold` 人工审定后冻结进 [`../gold/adjudicated/`](../gold/README.md)。

| 目录 | 内容 | 谁生成 |
|---|---|---|
| `windows/` | 原文窗口 `windows-ch{7,15}.csv`（直接从 `02-sources/02-Markdown/{07_CHP-7,15_CHP-15}.md` 切出的 20+12=32 个连续正文页块，零依赖 `04-knowledge`；`_meta.json` 的 `texts_sha256` 冻结内容） | `cli_synth windows` |
| `drafts/` | 双草稿 `draft_a/`（单发 API）、`draft_b/`（本机 `claude -p` 零工具无头 `glm-5.3`），各含审计五层裁决草稿 + 各章穷尽抽取两份 CSV（Schema v3：`mentions` + 结构化 `statements`）+ `cost.jsonl`（`system="synth"`）及断点 `*.progress.jsonl` | `cli_synth extract` / `cli_synth preannotate` |
| `synth/` | 比对与派生结果：`merged-*.csv`（一致项 = 合成草稿 `synth-draft`，**非金标**，`Stage1-Dryrun` 空跑专用）、`disputes-*.csv`、`review-windows-*.csv`、`cluster-draft.csv`、`derived-rel-*.csv`（+ `derive-meta.json`）、`calibration-set.jsonl`（裁判校准题 ~50 条） | `cli_synth diff` / `cli_synth derive` / `cli_synth calibration` |
| `adapted-synth-draft/` | `Stage1-Dryrun` 空跑的 Schema v3 草稿适配四表（仅取 `merged-windows-*` 一致项构建评分输入格式；非金标，内置护栏禁止写入 `gold/`） | `cli_synth build-gold --mode synth-draft`（`deriver.derive_gold_v3`） |
