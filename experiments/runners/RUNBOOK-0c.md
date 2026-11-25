# RUNBOOK-0c：评分空跑手册（本阶段数字不进论文）

## 这是什么

系统输出已在 0b 冻结（前置：RUNBOOK-0b 第 7 步完备性检查全绿、experiments/data/runs/ 已
冻结）。本阶段用**合成草稿 v0**（双模型预标注的一致项，见 RUNBOOK-0b 第 2 步；
非金标)
对冻结输出把整条评分链跑一遍——目的是验证装置、校准裁判、提前暴露口径
问题。**本阶段产出的任何数字不得进入论文正文**：论文数字只来自 1a（人工
审定阶段）审定后的 experiments/data/gold/v1.0。

歧义项只记「待人工」日志，统一延迟至 1b（审定后的评分重跑阶段）一次处理，
不消耗人工触点、避免同一问题裁决两遍。

## 1 草稿适配（goldadapt 产 experiments/data/drafting/adapted-v0/，非金标）

- v0 分母 = 双模型**一致项**（diff 步 merged-* 中 disagree_fields 为空的
  行）；分歧项排除并披露 disagreement_rate（各层分别报）。适配产物落
  `experiments/data/drafting/adapted-v0/`——草稿适配版，不得写入 experiments/data/gold/。
- 端点匹配机器半边：matches 草稿（"系统实体 ↔ 金标实体"的对应关系草稿）
  confirmed 预置 true + 「待人工」日志（1a/1b 复核）；匹配歧义（同端点对
  多个候选）不预置、进队列。

## 2 规则层（E1 构建质量，确定性重算）

```bash
python -m experiments.scoring.rule_layer --runs experiments/data/runs \
    --gold experiments/data/drafting/adapted-v0 \
    --out experiments/data/output/scores/v0/e1 \
    --windows experiments/data/drafting/windows \
    --predicates experiments/configs/predicates.json \
    --sources 02-sources/02-Markdown --grounded-refine
```

- 幻觉端点率（hallucinated_endpoints）**双口径并读**：raw（grounded =
  金标∪系统自声明）与 refined（hallucinated_endpoints_refined：匹配金标
  或名称见于第 7/15 章文本的实体也算有据）；
- 关系评分的 gold_triple_merged 合并计数复核：金标中同端点同谓词的重复行
  会被合并计数（真实金标 126 组重复端点对），首次流经评分须复核。

## 3 裁判层（E3 问答 ×C1–C6 六条件）

```bash
python -m experiments.scoring.judge_layer \
    --answers experiments/data/runs/qa/<COND>/<role>/<run_id>/answers.csv \
    --contexts .../contexts.jsonl --qa experiments/data/gold/qa/qa.jsonl \
    --out experiments/data/output/scores/v0/e3/judge/<COND>
```

- faithfulness（忠实度）对**该条件检索到的上下文**判定：空上下文一律跳过
  （C1 闭卷天然如此），该指标只在有上下文的条件之间比较；
- C5/C6 引证降级口径：框架上下文无逐条原文跨度，上下文条目整体作为被引
  对象——不可与 C2–C4 直接并比；
- disputes.csv（双裁判分歧）只记录不处理（1b 统一裁决）。

## 4 E1 裁判补充与谓词映射（Python 入口，0c 编排调用）

- 证据支持率（所引原文是否真的支持该事实——论文头条指标，S 系）：
  `judge_layer.score_e1` → `data/output/scores/v0/e1/evidence-support.csv`。
- B2/B3 自由谓词映射（两框架输出的谓词是自由文本，映射到 v12 受控 59 谓词表才能
  计分）：`judge_layer.map_predicates`（映射日志存档）。
- Track B 架构中立原子事实保留率与认识论保真度（对各系统窗口 1-hop 子图评估事实蕴涵与否定/情态/归因保留）：
  `fact_retention.score_fact_retention` → `data/output/scores/<v>/e1/fact-retention-summary.json`。
- 1b 阶段补充：运行后单盲池化补漏（`expkit.synth.blind_pool.build_blind_pool` → 人工盲审 `blind_pool_sheet.csv` → `apply_blind_pool` 产 `gold/v1.1`），消除事前标注盲区偏差。

## 5 裁判校准（真实 50 题校准题集；本手册唯一需要你动手的一步）

先对校准题集（RUNBOOK-0b 第 2 步 `cli_synth calibration` 生成的
calibration-set.jsonl）做前置裁决：逐条填 human_verdict.score（0 或 1），然后：

```bash
python -m experiments.scoring.judge_calibration \
    --set experiments/data/drafting/synth/calibration-set.jsonl \
    --judges judge_a,judge_b --out experiments/data/output/scores/v0/calibration
```

agreement < 0.85（judges.json 冻结的门槛）→ 改 rubric（评分说明）或换
裁判模型，复测通过后再继续；本阶段不改 runs。

## 6 草表与收口

- `reportgen.render_e3 / render_e4` 产草表（data/output/scores/v0 下，
  仅供装置检视）。
- `python -m experiments.expkit.gate.phase0 --phase 0c` 全绿（退出码 0）。
- 汇总本阶段装置异常与降级记录（rerank 降级、span 越界计数、枚举 invalid
  计数、disputes 规模），交 1a 排期参考；数字不进论文。
