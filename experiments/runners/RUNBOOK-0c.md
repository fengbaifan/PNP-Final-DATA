# RUNBOOK-0c：Phase 0c 空跑评分手册（数字不进论文）

> **本阶段全部数字仅为装置验证与校准，不得进入论文正文**；论文数字只来自
> 1a 人工审定后的 gold/v1.0（spec §2 红线）。歧义项只记「待人工」日志，
> 统一延迟至 1b 一次处理，不消耗人工触点。

前置：RUNBOOK-0b 第 7 步 phase0 0b 全绿、runs/ 已冻结。

## 1 goldadapt v0

- v0 分母 = 双模型一致项（synthdiff merged-* 中 disagree_fields 为空的行）；
  分歧项排除并披露 disagreement_rate（各层分别报）。
- 端点匹配机器半边：matches 草稿 confirmed 预置 true + 「待人工」日志
  （1a/1b 复核），匹配歧义（同端点多候选）不预置、进队列。

## 2 规则层（E1）

```bash
python -m experiments.scoring.rule_layer --runs runs --gold gold/v0 \
    --out scores/v0/e1 --sources 02-sources/02-Markdown --grounded-refine
```

grounded 双报：hallucinated_endpoints（raw=gold∪自声明）与
hallucinated_endpoints_refined（匹配金标或名称见于第 7/15 章文本）并读；
关系评分 gold_triple_merged 合并计数复核（真实金标 126 组重复端点对）。

## 3 裁判层（E3 ×C1–C6）

```bash
python -m experiments.scoring.judge_layer --answers runs/qa/<COND>/<role>/<run_id>/answers.csv \
    --contexts .../contexts.jsonl --qa gold/qa/qa.jsonl --out scores/v0/e3/judge/<COND>
```

faithfulness 空上下文一律跳过（C1 特例）；C5/C6 引证降级口径（上下文条目
整体为被引对象，条件间不可与 C2–C4 直接并比）；disputes.csv 只记录不处理。

## 4 E1 裁判补充与谓词映射

- 证据支持率（S 系）：`judge_layer.score_e1`（Python 入口）→
  `scores/v0/e1/evidence-support.csv`。
- B2/B3 自由谓词映射：`judge_layer.map_predicates`（映射日志存档）。

## 5 裁判校准（真实 50 条包）

用户对 calibpack 产物前置裁决（human_verdict.score 填 0/1）后：

```bash
python -m experiments.scoring.judge_calibration --pack gold/synth/pack.jsonl \
    --judges judge_a,judge_b --out scores/v0/calibration
```

agreement < 0.85（judges.json 门槛）→ 改 rubric 或换裁判模型（spec §7.3），
复测通过后再继续；本阶段不改 runs。

## 6 草表与收口

- `reportgen.render_e3 / render_e4` 产草表（scores/v0 下）。
- `python -m experiments.expkit.gate.phase0 --phase 0c` 全绿（退出码 0）。
- 汇总本阶段装置异常与降级记录（rerank 降级、span 越界计数、枚举 invalid
  计数、disputes 规模），交 1a 排期参考；数字不进论文。
