# drafting/：候选生成与空跑草稿（本目录一切产物都不是金标）

抽取金标从候选来：两个模型各把 32 个页块抽一遍，程序把两份结果归并成候选；人对照原文审定之后，才由 `expkit.goldbuild build-gold --mode adjudicated` 落成金标，进 [`../gold/adjudicated/`](../gold/README.md)。在那之前，这里的东西只是提议或空跑用的草稿。做法见 `RUNBOOK-Stage1-Run.md` 第 2 步与 `RUNBOOK-Stage2-Gold-and-Eval.md` 第 1 节。链条的第一环原文窗口不属于本目录：它是冻结的评测范围，放在 [`../windows/`](../README.md)。

| 目录 | 内容 | 谁生成 |
|---|---|---|
| `raw/` | 两个模型各步的原始输出：`<角色>/entities/ch<章>/` 与 `<角色>/statements/ch<章>/` 下每页一个 JSON（`annot_a` 单发 API、`annot_b` 本机 `claude -p` 零工具无头 `glm-5.3`），各章另有 `cost.jsonl`（`system="synth"`） | `expkit.goldbuild extract-entities` / `extract-statements` |
| `candidates/` | 候选：`ch<章>/<页序>.json`（每页一份、自包含：实体与提及、候选断言、句子）、`entities.jsonl`、按句分组的可读稿 `review-ch<章>.md`、`manifest.json`（记哪些页没通过校验） | `expkit.goldbuild candidates` |
| `synth-draft/` | 空跑草稿：只取两个模型都提出的候选，两张表 `entities.jsonl`、`statements.jsonl`（**非金标**，`Stage1-Dryrun` 空跑专用；`build-gold` 不许把它写进 `gold/`） | `expkit.goldbuild build-gold --mode synth-draft` |
| `qa/` | 空跑题集：绑定空跑草稿生成的问答集，空跑草稿重新生成时跟着重新生成 | `expkit.qa.qa_gen` |
| `cas/`、`cas-reviewed/` | 导进标注工具的候选 CAS（`<页块>.cas.json`）与类型系统 `candidate-typesystem.xml`；审完后从标注页导出的 CAS | `expkit.goldbuild export-cas`；标注工具 |
| `blind-pool/` | 赛后单盲池化的盲审表 `blind_pool_sheet.csv` 与密钥 `pool_key_secret.json` | `expkit.goldbuild pool-build` |
| `calibration-set.jsonl` | 裁判校准题集约 50 条 | `scoring.calibration_set` |
| `drafts/` | E2 审计的预裁决草稿：`annot_a/`、`annot_b/` 各含五层裁决草稿与 `cost.jsonl` | `expkit.audit preannotate` |
| `audit-diff/` | E2 两份预裁决的比对结果：`merged-<层>.csv`（一致项）、`disputes-<层>.csv`（分歧队列） | `expkit.audit diff` |

盘上目前的过渡状态（2026-12-09）：候选生成只在四页上试跑过，候选在 `candidates-trial/`、由它建的空跑草稿在 `synth-draft-trial/`；32 页的全量候选、`synth-draft/` 与 `qa/` 还没有。旧链路留在 `drafts/`、`synth/`、`adapted-synth-draft/` 里的产物已于 2026-12-09 清理（里面没有人工成果）；`drafts/` 与 `audit-diff/` 两个目录等 E2 审计的预裁决与比对跑起来时，按上表的用途重新出现。
