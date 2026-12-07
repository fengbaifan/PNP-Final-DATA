# RUNBOOK-Stage1-Dryrun：评分空跑手册（本阶段数字不进论文）

## 这是什么

系统输出已在 `Stage1-Run` 冻结（前置：`RUNBOOK-Stage1-Run.md` 第 7 步完备性检查全绿、`experiments/data/runs/` 已冻结）。本步用**空跑草稿 `synth-draft`**（两个模型都提出的候选，非金标）对冻结输出把整条评分链跑一遍——目的是验证装置、校准裁判、提前暴露口径问题。**本步产出的任何数字不得进入论文正文**：论文数字只来自 `Stage2-Gold` 审定后的 `experiments/data/gold/adjudicated/` 与 `Stage2-Eval` 单盲池化后的 `experiments/data/gold/pooled/`。

歧义项只记「待人工」日志，统一延迟至 `Stage2-Gold` / `Stage2-Eval` 一次处理，不重复消耗人工触点。（提示：日常串联匹配、评分与报表可直接执行 `python -m experiments eval --version synth-draft [--skip-judges]`，无需逐条手敲下文底层命令。）

## 1 空跑草稿与实体匹配（草稿在 `experiments/data/drafting/synth-draft/`，非金标）

- **空跑草稿（两张表 `entities.jsonl`、`statements.jsonl`）**：只取两个模型都提出的候选断言，连同它们的实体（按默认簇归并；类型留空的实体临时取首处提及的类型）。只提出一次的候选不进空跑草稿，留给 `Stage2-Gold` 审定。草稿落 `experiments/data/drafting/synth-draft/`——它不是金标，命令不许写进 `experiments/data/gold/`：

  ```bash
  python -m experiments.expkit.synth.cli_synth build-gold \
      --candidates experiments/data/drafting/candidates --windows experiments/data/windows \
      --mode synth-draft --out experiments/data/drafting/synth-draft
  ```

- **实体匹配（按轨、`system`、`run_id` 与章隔离生成 `entity_matches.csv`）**：金标实体是跨页的簇，可以跨章，所以逐章各配一次，表里每一行带 `chapter`。
  - 离线零 API 成本空跑（Tier 1 跨度/唯一名称精确锁定预置 `confirmed=true`，Tier 2 低置信候选与多配对落败项不预置、进入 `entity_matches_ambiguity.csv`）：

    ```bash
    python -m experiments.expkit.match.cli_match --runs experiments/data/runs \
        --gold experiments/data/drafting/synth-draft \
        --windows experiments/data/windows \
        --no-llm --auto-confirm
    ```

  - 若启用 `match_assist` 角色执行 Tier 3 带语境 LLM 消歧，去掉 `--no-llm`（可选加 `--embed` 接入本机 `bge-m3`）；`Stage2-Eval` 正式评分时不传 `--auto-confirm`，由人工对歧义项确认后再运行规则层。

## 2 规则层（E1 构建质量，确定性重算）

```bash
python -m experiments.scoring.rule_layer --runs experiments/data/runs \
    --gold experiments/data/drafting/synth-draft \
    --out experiments/data/output/scores/synth-draft/e1 \
    --windows experiments/data/windows \
    --predicates experiments/configs/predicates.json \
    --sources .
```

- `--sources` 是 `evidence.csv` 里 `source_file` 的解析基准：`Ours-*` 协议规定 `source_file` 相对仓库根，故传 `.`。传 `02-sources/02-Markdown` 会全部解析失败、定位率静默为 0（此时命令会在 stderr 给出警告）。
- 复核 `relations_d2.md`（6.D2 + M1 口径：前置端点对匹配率、无向端点对 P/R/F1、同契约三元组 P/R/F1、结构有效性属性栏与误差归因）及 `gold_triple_merged` 合并计数。

## 3 裁判层（E3 问答 × 六条件）

空跑用的题集是绑定空跑草稿的那一份，在 `experiments/data/drafting/qa/qa.jsonl`（生成命令见 `experiments/README.md` 阶段 ②，把 `--gold-dir` 换成空跑草稿目录、`--out` 换成这个路径）；空跑草稿重新生成时它跟着重新生成，不覆盖 `experiments/data/gold/qa/` 的正式题集。对 `ClosedBook` / `BookRAG` / `KB` / `BookPlusKB` / `GraphRAG` / `LightRAG` 逐条件运行：

```bash
python -m experiments.scoring.judge_layer \
    --answers experiments/data/runs/qa/<COND>/<role>/<run_id>/answers.csv \
    --contexts experiments/data/runs/qa/<COND>/<role>/<run_id>/contexts.jsonl \
    --qa experiments/data/drafting/qa/qa.jsonl \
    --out experiments/data/output/scores/synth-draft/e3/judge/<COND>
```

- `faithfulness`（忠实度）空上下文一律跳过（`ClosedBook` 闭卷天然如此），只在有上下文条件间比较；
- `GraphRAG` / `LightRAG` 的引证有效率标 `n/a`：框架检索上下文没有逐条原文跨度，引用标记无从定位，不调裁判、不记 0 分——引证一列只在 `BookRAG` / `KB` / `BookPlusKB` 之间比较；
- `disputes.csv`（双裁判分歧）只记录不处理（`Stage2-Eval` 统一裁决）。

## 4 E1 裁判补充、事实保留评分、E2 分层审计与单盲池化（全 CLI 入口）

```bash
# E1 书内窗口证据支持率（自动排除 origin=external 外部链接）
python -m experiments.scoring.judge_layer --mode e1 \
    --runs experiments/data/runs --windows experiments/data/windows \
    --judges judge_a --out experiments/data/output/scores/synth-draft/e1

# 注：按 2026-11-27 审查决策 6.D2，关系轨采用"无向端点对主表 + 同契约三元组补充表 + 结构有效性属性栏"，不做自由谓词映射。

# E1 事实保留评分：原子事实保留率与认识论保真率（纯书内窗口子图）
python -m experiments.scoring.fact_retention \
    --runs experiments/data/runs \
    --gold experiments/data/drafting/synth-draft \
    --windows experiments/data/windows \
    --out experiments/data/output/scores/synth-draft/e1

# E2 全书建成库五层母体加权与 book/external 零污染审计（Stage2-Eval 填妥裁决列后出正式数）
python -m experiments.scoring.audit_score \
    --audit experiments/data/audit \
    --out experiments/data/output/scores/synth-draft/e2
```

- `Stage2-Eval` 阶段单盲池化补漏（只抽纯书内的未命中实体对，自动排除 `origin=external`）。盲审表里不出现系统名称与内部编号，`evidence_page`、`evidence_quote` 由程序按主宾名称在同句里的共现预填，采纳的项必须带着能在页块里定位的证据引文：
  `python -m experiments.expkit.synth.blind_pool build --runs experiments/data/runs --gold experiments/data/gold/adjudicated --windows experiments/data/windows --out experiments/data/drafting/blind-pool` → 人工盲审 `blind_pool_sheet.csv` → `python -m experiments.expkit.synth.blind_pool apply --sheet experiments/data/drafting/blind-pool/blind_pool_sheet.csv --secret experiments/data/drafting/blind-pool/pool_key_secret.json --gold-in experiments/data/gold/adjudicated --gold-out experiments/data/gold/pooled --runs experiments/data/runs --windows experiments/data/windows`。

## 5 裁判校准（约 50 题校准题集；本手册唯一需要人工前置填表的一步）

校准题集由 [RUNBOOK-Stage1-Run.md](RUNBOOK-Stage1-Run.md) 第 2 节的 `calibration` 命令抽出来（事实保留一档读空跑草稿的断言，证据支持、限定保持、引证有效三档读 E2 的一致项，多跳一档读问答集）。先对 `calibration-set.jsonl` 逐条填 `human_verdict.score`（0 或 1），然后：

```bash
python -m experiments.scoring.judge_calibration \
    --set experiments/data/drafting/calibration-set.jsonl \
    --out experiments/data/output/scores/synth-draft/calibration
```

`agreement < 0.85`（`judges.json` 里的门槛）→ 改 rubric 或换裁判模型，复测通过后再继续；本步不改 `runs/`。

## 6 汇总报表与收口

- 运行 `python -m experiments report --version synth-draft`（底层调用 `experiments.scoring.report_tables`），在 `experiments/data/output/reports/synth-draft/` 下生成带段级 Bootstrap CI、McNemar 与 Holm 校正的草表（`e1_main_table.md`、`e1_ablation_delta.md`、`e3_qa_table.md`）与细粒度错误诊断单 `error_diagnosis.md`（仅供装置检视与 Debug）。
- `python -m experiments.expkit.gate.stage1 --stage Stage1-Dryrun` 全绿（退出码 0）。
- 汇总装置异常与降级记录（rerank 降级、span 越界计数、枚举 invalid 计数、disputes 规模），交 `Stage2-Gold` 排期参考；数字不进论文。
