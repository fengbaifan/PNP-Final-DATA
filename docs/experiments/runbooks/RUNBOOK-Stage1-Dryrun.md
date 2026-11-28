# RUNBOOK-Stage1-Dryrun：评分空跑手册（本阶段数字不进论文）

## 这是什么

系统输出已在 `Stage1-Run` 冻结（前置：`RUNBOOK-Stage1-Run.md` 第 7 步完备性检查全绿、`experiments/data/runs/` 已冻结）。本步用**合成草稿 `synth-draft`**（双模型预标注的一致项，非金标）对冻结输出把整条评分链跑一遍——目的是验证装置、校准裁判、提前暴露口径问题。**本步产出的任何数字不得进入论文正文**：论文数字只来自 `Stage2-Gold` 审定后的 `experiments/data/gold/adjudicated/` 与 `Stage2-Eval` 单盲池化后的 `experiments/data/gold/pooled/`。

歧义项只记「待人工」日志，统一延迟至 `Stage2-Gold` / `Stage2-Eval` 一次处理，不重复消耗人工触点。（提示：日常串联匹配、评分与报表可直接执行 `python -m experiments eval --version synth-draft [--skip-judges]`，无需逐条手敲下文底层命令。）

## 1 草稿适配与实体匹配（产 `experiments/data/drafting/adapted-synth-draft/`，非金标）

- **草稿适配（Schema v3 四表答案键生成）**：`synth-draft` 分母 = 双模型**一致项**（`diff` 步 `merged-windows-*` 中 `disagree_fields` 为空的行）；分歧项排除并保留在 `review-windows-*` 待 `Stage2-Gold` 审定。适配产物落 `experiments/data/drafting/adapted-synth-draft/`——命令内置红线护栏，禁止写入 `experiments/data/gold/`：

  ```bash
  python -m experiments.expkit.synth.cli_synth build-gold \
      --synth experiments/data/drafting/synth --chapters 7,15 \
      --mode synth-draft --out experiments/data/drafting/adapted-synth-draft
  ```

- **实体匹配（按 `system` + `run_id` 轮次隔离生成 `entity_matches.csv`）**：
  - 离线零 API 成本空跑（Tier 1 跨度/唯一名称精确锁定预置 `confirmed=true`，Tier 2 低置信候选与多配对落败项不预置、进入 `entity_matches_ambiguity.csv`）：

    ```bash
    python -m experiments.expkit.match.cli_match --runs experiments/data/runs \
        --gold experiments/data/drafting/adapted-synth-draft \
        --windows experiments/data/drafting/windows \
        --no-llm --auto-confirm
    ```

  - 若启用 `match_assist` 角色执行 Tier 3 带语境 LLM 消歧，去掉 `--no-llm`（可选加 `--embed` 接入本机 `bge-m3`）；`Stage2-Eval` 正式评分时不传 `--auto-confirm`，由人工对歧义项确认后再运行规则层。

## 2 规则层（E1 构建质量，确定性重算）

```bash
python -m experiments.scoring.rule_layer --runs experiments/data/runs \
    --gold experiments/data/drafting/adapted-synth-draft \
    --out experiments/data/output/scores/synth-draft/e1 \
    --windows experiments/data/drafting/windows \
    --predicates experiments/configs/predicates.json \
    --sources . --grounded-refine
```

- `--sources` 是 `evidence.csv` 里 `source_file` 的解析基准：`Ours-*` 协议规定 `source_file` 相对仓库根，故传 `.`。传 `02-sources/02-Markdown` 会全部解析失败、定位率静默为 0（此时命令会在 stderr 给出警告）。
- 幻觉端点率（`hallucinated_endpoints`）双口径并读：raw 与 refined（`hallucinated_endpoints_refined`）；
- 复核 `relations_d2.md`（6.D2 + M1 口径：前置端点对匹配率、无向端点对 P/R/F1、同契约三元组 P/R/F1、结构有效性属性栏与误差归因）及 `gold_triple_merged` 合并计数。

## 3 裁判层（E3 问答 × 六条件）

对 `ClosedBook` / `BookRAG` / `KB` / `BookPlusKB` / `GraphRAG` / `LightRAG` 逐条件运行：

```bash
python -m experiments.scoring.judge_layer \
    --answers experiments/data/runs/qa/<COND>/<role>/<run_id>/answers.csv \
    --contexts experiments/data/runs/qa/<COND>/<role>/<run_id>/contexts.jsonl \
    --qa experiments/data/gold/qa/qa.jsonl \
    --out experiments/data/output/scores/synth-draft/e3/judge/<COND>
```

- `faithfulness`（忠实度）空上下文一律跳过（`ClosedBook` 闭卷天然如此），只在有上下文条件间比较；
- `GraphRAG` / `LightRAG` 引证降级口径：框架上下文无逐条原文跨度，上下文条目整体作为被引对象——不可与 `BookRAG` / `KB` / `BookPlusKB` 直接并比；
- `disputes.csv`（双裁判分歧）只记录不处理（`Stage2-Eval` 统一裁决）。

## 4 E1 裁判补充、事实保留评分、E2 分层审计与单盲池化（全 CLI 入口）

```bash
# E1 书内窗口证据支持率（自动排除 origin=external 外部链接）
python -m experiments.scoring.judge_layer --mode e1 \
    --runs experiments/data/runs --windows experiments/data/drafting/windows \
    --judges judge_a --out experiments/data/output/scores/synth-draft/e1

# 注：按 2026-11-27 审查决策 6.D2，关系轨改为"无向端点对主表 + 同契约三元组补充表 + 结构有效性属性栏"，
# 不做全量自由谓词映射（judge_layer --mode map-predicates 已退出正式评分流程，防判官映射误差混入系统得分）。

# E1 事实保留评分：原子事实保留率与认识论保真率（纯书内窗口子图）
python -m experiments.scoring.fact_retention \
    --runs experiments/data/runs \
    --gold experiments/data/drafting/adapted-synth-draft \
    --windows experiments/data/drafting/windows \
    --out experiments/data/output/scores/synth-draft/e1

# E2 全书建成库五层母体加权与 book/external 零污染审计（Stage2-Eval 填妥裁决列后出正式数）
python -m experiments.scoring.audit_score \
    --audit experiments/data/audit \
    --out experiments/data/output/scores/synth-draft/e2
```

- `Stage2-Eval` 阶段单盲池化补漏（仅抽纯书内窗口未匹配候选，自动排除 `origin=external`）：
  `python -m experiments.expkit.synth.blind_pool build --runs experiments/data/runs --gold experiments/data/gold/adjudicated --windows experiments/data/drafting/windows --out experiments/data/gold/pooled` → 人工盲审 `blind_pool_sheet.csv` → `python -m experiments.expkit.synth.blind_pool apply --sheet ... --secret ... --gold-in experiments/data/gold/adjudicated --gold-out experiments/data/gold/pooled`。

## 5 裁判校准（50 题校准题集；本手册唯一需要人工前置填表的一步）

先对 `calibration-set.jsonl` 逐条填 `human_verdict.score`（0 或 1），然后：

```bash
python -m experiments.scoring.judge_calibration \
    --set experiments/data/drafting/synth/calibration-set.jsonl \
    --judges judge_a,judge_b --out experiments/data/output/scores/synth-draft/calibration
```

`agreement < 0.85`（`judges.json` 冻结门槛）→ 改 rubric 或换裁判模型，复测通过后再继续；本步不改 `runs/`。

## 6 汇总报表与收口

- 运行 `python -m experiments report --version synth-draft`（底层调用 `experiments.scoring.report_tables`），在 `experiments/data/output/reports/synth-draft/` 下生成带段级 Bootstrap CI、McNemar 与 Holm 校正的草表（`e1_main_table.md`、`e1_ablation_delta.md`、`e3_qa_table.md`）与细粒度错误诊断单 `error_diagnosis.md`（仅供装置检视与 Debug）。
- `python -m experiments.expkit.gate.stage1 --stage Stage1-Dryrun` 全绿（退出码 0）。
- 汇总装置异常与降级记录（rerank 降级、span 越界计数、枚举 invalid 计数、disputes 规模），交 `Stage2-Gold` 排期参考；数字不进论文。
