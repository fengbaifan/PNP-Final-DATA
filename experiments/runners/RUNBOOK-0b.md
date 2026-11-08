# RUNBOOK-0b：Phase 0b 系统真实运行手册（模型切换后执行）

前置红线（spec §2）：**0b 系统输出只冻结一次**——全部产物落 `runs/` 后不再重跑；
排期前先跑成本预估，占位模型跑 0b 会被换模型整体作废（双重成本），故本手册
在用户切换目标模型并确认后才启动。

## 1 前置检查

1. 用户切换 `experiments/configs/models.json` roles 为终评目标矩阵：
   judge_a/judge_b 异源（裁判目标含 GPT）、gold_synth_a/gold_synth_b 异源、
   e4_cross 异源、answer_open/answer_closed、b01_main/index_cheap/match_assist；
   同步改 prices 并重冻结 fill_at_freeze（每 chat 角色 3 条）。
2. main 打 `exp-v1.0` tag（实验输入冻结基线）。
3. `python -m experiments.expkit.freeze.cli_freeze` 复验 inputs-manifest（哈希一致）。

## 2 金标合成链（gold_synth_a/b 双模型独立）

```bash
# packets（已有）→ panels 包（每章 20 段）
python -m experiments.expkit.synth.panel_packets --tables 04-knowledge/tables \
    --coverage 04-knowledge/tables/s2-coverage.csv --chapters 7,15 \
    --out experiments/gold/panels
# preannotate ×2 角色 ×五审计层 + 两章 panels（fill_audit / extract_panels，
# 成本行 system="preanno" 分别落 gold/preanno/<role>/cost.jsonl）
# synthdiff → merged-*（一致项）+ disputes-*（分歧优先队列）
# calibpack → 校准包 50 条候选（交用户前置裁决填 human_verdict.score 0/1）
```

输出布局：`experiments/gold/preanno/{gold_synth_a,gold_synth_b}/`、
`experiments/gold/synth/`（merged + disputes + pack）。分歧率与枚举 invalid
计数如实记录，不静默。

## 3 索引

- 全书书索引：`retrieval --mode book --inputs 02-sources/02-Markdown --out .work/index/book.npz`
- KB 事实索引（exp-v1.0 快照表）：`retrieval --mode kb --inputs <快照 tables> --out .work/index/kb.npz`
- B2/B3 全章索引：`b2_graphrag --chapter 7/15`、`b3_lightrag --chapter 7/15`
  （复用 workdir LLM 缓存；成本三口径分列，LightRAG 按 usage.json 单列）。

## 4 E1 系统运行

- B0/B1 ×3：`--run-id r1-<date>` … `r3-<date>`（轮次递增）。
- S 系代理运行按 `protocols/agent-runs.md`：S-Full ×3、三消融（S-S3/
  S-NoEvidence/S-ContextRules）×1；每 run `runpack.validate` 通过后冻结。
- B2/B3 各 1 轮；B2 社区报告失败按受控容忍口径双披露。

## 5 E3 作答

- 题集一次生成：`qa_gen --tables <exp-v1.0 快照>`（seed=7，quota 50/35/15/20；
  重生成=换题集，禁止）。
- C1–C6 逐条件 `qa_answer`（C1=answer_closed，C2–C6=answer_open；C5 传
  GraphRAG output 目录、C6 传 LightRAG workdir，见 README）。

## 6 E4 稳定性

按 `protocols/e4-runs.md`：repeat ×3（第 7 章 S2+S3）、perturb 3 变换 ×2 版本
（`perturb.transform` 产扰动文本后跑 S2）、crossmodel ×1（e4_cross 角色）。
评分：`python -m experiments.scoring.stability --runs runs/E4 --out scores/v0/e4`。

## 7 收口

1. `python -m experiments.expkit.gate.phase0 --phase 0b` 全绿（退出码 0）。
2. `runs/` 冻结：此后任何重跑用新 run_id、旧目录不改。
3. 成本台账汇总：作答/检索（runs 下 cost.jsonl）、裁判（scores 下
   judge-cost.jsonl）、构建（preanno + 框架 usage.json 单列）三口径分列，
   不得混算；计价货币 CNY。
