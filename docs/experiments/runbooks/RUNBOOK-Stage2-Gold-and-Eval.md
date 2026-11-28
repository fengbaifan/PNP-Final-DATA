# RUNBOOK-Stage2-Gold-and-Eval：金标审定、审计合表与正式终评手册

## 这是什么

当 `Stage1-Run`（系统输出与双模型预标注）和 `Stage1-Dryrun`（空跑验证评分装置）完成后，进入正式出论文数字的 `Stage2` 阶段。本手册规定**全部人工审定填表规范**与**正式评分收口顺序**，彻底消除“表在哪、填哪列、填完调哪个命令”的盲区。

全阶段可随时运行 `python -m experiments status` 查看每一环节的待审行数与完成状态。

---

## 1 阶段 ①：抽取金标人工审定 → 构建 `gold/adjudicated`

### 1.1 在盘输入文件
位于 `experiments/data/drafting/synth/windows-ch7/` 与 `windows-ch15/`：
- **顺读对照工作台（辅助阅读，不改此文件）**：`review-windows.md`（按原文段落顺序展示逐字原文、双模型候选提及与候选断言）；
- **待填表 1**：`review-windows-mentions.csv`（双模型同段并集提及底表）；
- **待填表 2**：`review-windows-statements.csv`（双模型同段并集断言底表）；
- **待填表 3**：`cluster-draft.csv`（跨段共指实体簇预合并草案）。

### 1.2 人工填表规则（严禁读取 `experiments/data/runs/` 任何参评系统输出）
1. **`review-windows-mentions.csv` 与 `review-windows-statements.csv`**：
   - 双模型完全一致的行（`consensus_status == "agreed"`）已自动预填 `human_action = keep`；
   - 人工只需筛选 **`human_action` 为空**的分歧行（`only_a` / `only_b` / `type_mismatch`），对照 `review-windows.md` 原文逐行填入：
     - `keep`：原文确有该实体提及或原子断言（若 `type_mismatch`，确认保留行的 `mention_type` 正确，必要时直接修正 `mention_type` 为九类受控标签之一）；
     - `drop`：属泛称、代词误抽、幻觉或越界推导，予以剔除。
   - **硬门禁**：若有任何一行 `human_action` 既非 `keep` 也非 `drop`，下一步 `build-gold --mode adjudicated` 会立即报错并精确指出文件名与行号。
2. **`cluster-draft.csv`（跨段/跨章共指消解）**：
   - 检查自动预聚类的 `G0001...` 是否存在同人异名未合并或误合并；
   - **同章或跨章合并**：将次簇行的 `human_merge_into` 填为主簇标识（**跨章同一实体合并时，两章对应行须显式填入同一个全局目标 ID，如 `GLOBAL_RUFFO`**；未填 `human_merge_into` 的簇会自动按 `windows-ch7:G0001` / `windows-ch15:G0001` 加章前缀防撞号）；
   - **实体类型纠偏**：若预聚类默认类型有误，在 `human_type_override` 填入正确九类标签（留空则沿用 `type` 列）。

### 1.3 派生审定金标四表
两章三表全部填妥后执行：

```bash
python -m experiments.expkit.synth.cli_synth build-gold \
    --synth experiments/data/drafting/synth --chapters 7,15 \
    --mode adjudicated --out experiments/data/gold/adjudicated
```

**验收产物**：`experiments/data/gold/adjudicated/{entities,mentions,statements,relations}.csv` 四张表齐全，`python -m experiments status` 显示 `gold[adjudicated]: READY`。

---

## 2 阶段 ②：问答金标切换重生成与 20 道无据题核验

> [!IMPORTANT]
> 开发期在盘的 `qa.jsonl` 源自草稿 `adapted-synth-draft`。`gold/adjudicated` 建成后，**必须在启动正式 E3 作答前重生成 `qa.jsonl` 并完成 20 道无据题全书核验**。

```bash
# 1) 从正式审定金标确定性生成 120 题（自动折叠跨行换行并补齐前导 the 无冠词别名）
python -m experiments.expkit.qa.qa_gen \
    --gold-dir experiments/data/gold/adjudicated \
    --windows-dir experiments/data/drafting/windows --chapters 7,15 \
    --seed 7 --out experiments/data/gold/qa/qa.jsonl

# 2) 导出 20 道无据题（unsupported）人工原书核验表
python -m experiments lint-qa \
    --qa experiments/data/gold/qa/qa.jsonl \
    --gold experiments/data/gold/adjudicated \
    --export-unsupported experiments/data/gold/qa/unsupported_review.csv
```

**人工核验动作**：打开 `experiments/data/gold/qa/unsupported_review.csv`（生成器已确保两实体在第 7、15 章无金标边且无同段/相邻段共现），检索全书索引与其余章节确认两实体确无直接交往：
- 确认全书无据：`human_verdict` 填 `verified_unsupported`；
- 若其他章节实有交往记录：`human_verdict` 填 `drop`（回写时自动剔除并同步更新 `qa.meta.json`）。

```bash
# 3) 回写人工核验结果并运行题集零隐患复核
python -m experiments lint-qa \
    --qa experiments/data/gold/qa/qa.jsonl \
    --apply-unsupported experiments/data/gold/qa/unsupported_review.csv

python -m experiments lint-qa \
    --qa experiments/data/gold/qa/qa.jsonl \
    --gold experiments/data/gold/adjudicated
```

**验收标准**：`python -m experiments status` 显示 `无据题人工核验=20/20`（或剔除后满额一致）且来源为 `experiments/data/gold/adjudicated`，`lint-qa` 零硬换行/别名告警。

---

## 3 裁判校准门禁与 E1 初次正式评分（基于 `adjudicated`）

### 3.1 裁判校准门禁（运行正式裁判层前必过一次）
1. 若尚未生成校准集，执行：
   ```bash
   python -m experiments.expkit.synth.cli_synth calibration \
       --merged experiments/data/drafting/synth \
       --qa experiments/data/gold/qa/qa.jsonl \
       --out experiments/data/drafting/synth/calibration-set.jsonl
   ```
2. 人工在 `calibration-set.jsonl` 逐条填入 `"human_verdict": {"score": 0 或 1}`；
3. 运行双裁判校准校验（冻结门槛：`agreement >= 0.85`）：
   ```bash
   python -m experiments.scoring.judge_calibration \
       --set experiments/data/drafting/synth/calibration-set.jsonl \
       --judges judge_a,judge_b \
       --out experiments/data/output/scores/adjudicated/calibration
   ```

### 3.2 E1 实体匹配歧义确认与 `adjudicated` 评分
```bash
# 1) 运行三级漏斗匹配（正式版不加 --auto-confirm，低置信度候选落入 ambiguity 表供人工确认）
python -m experiments.expkit.match.cli_match \
    --runs experiments/data/runs \
    --gold experiments/data/gold/adjudicated \
    --windows experiments/data/drafting/windows

# 2) 人工审阅 experiments/data/gold/adjudicated/entity_matches_ambiguity.csv：
#    确认同指的行拷入 entity_matches.csv 并设 confirmed=true；随后一键跑完整 E1 评分与统计报表：
python -m experiments eval --version adjudicated
```

---

## 4 阶段 ④：E2 建成知识库五层抽样审计与合表闭环

> [!WARNING]
> `audit_score.py` 强制校验 `data/audit/*.csv` 与 `data/audit/_meta.json` 母体分层计数同源。若主库 `04-knowledge/tables/` 在抽样后发生变动并重打了 `exp-v1.0` 快照，须先用 `python -m experiments.expkit.audit.sheets` 重新生成五张抽样表，再启动下方预标注，避免 1,250 行白审。

```bash
# 1) 双模型（draft_a / draft_b）独立预填五层审计表（断点续跑恒开）
python -m experiments.expkit.synth.cli_synth preannotate \
    --audit experiments/data/audit --out experiments/data/drafting/drafts --concurrency 8

# 2) 对齐双模型审计草稿 -> 产出一致项 merged-<layer>.csv 与分歧表 disputes-<layer>.csv
python -m experiments.expkit.synth.cli_synth diff \
    --only audit --drafts experiments/data/drafting/drafts \
    --chapters 7,15 --out experiments/data/drafting/synth
```

### 4.1 人工分歧裁决规范
打开 `experiments/data/drafting/synth/disputes-{entities,statements,relations,decisions,fields}.csv`：
- 表中已保留原表全部可读上下文列，且双模型已一致的字段已自动预填进 `human_<字段>`；
- 人工只需针对 `differing_fields` 列点名的分歧字段，在空白的 **`human_<字段>`** 列填入合法枚举值（见 `experiments/configs/preannotate.json`）：
  - `entities`：`human_type_ok`（`ok|wrong`）、`human_boundary_verdict`（`ok|merge|split`）；
  - `statements`：`human_claim_faithful`（`yes|partial|no`）、`human_qualifiers_ok`（`ok|wrong|na`）、`human_span_ok`（`ok|wrong`）；
  - `relations`：`human_endpoints_ok` / `human_predicate_ok` / `human_direction_ok` / `human_evidence_ok`（`ok|wrong`）、`human_qualifiers_ok`（`ok|wrong|na`）、`human_verdict`（`accept|fix|reject`）；
  - `decisions`：`human_identity_ok`（`ok|wrong`）、`human_verdict`（`agree|disagree`）；
  - `fields`：`human_value_supported`（`yes|no`）、`human_origin_correct`（`yes|no`）。

```bash
# 3) 将一致项与人工分歧裁决一键合并回审定目录（漏填或枚举非法会精确报错定位）
python -m experiments.expkit.synth.cli_synth apply-audit \
    --audit experiments/data/audit \
    --synth experiments/data/drafting/synth \
    --out experiments/data/audit

# 4) 计算 E2 母体加权估计、Wilson 95% CI 与 book/external 零污染审计表
python -m experiments e2-eval --version adjudicated
```

---

## 5 阶段 ③ 补漏收口：单盲池化（`gold/pooled`）与 E3 / E4 终评

### 5.1 E1 赛后单盲池化补漏（消除事前标注盲区）
```bash
# 1) 从全体参评系统窗口子图的未匹配候选中匿名抽样并打乱（系统来源封存至 pool_key_secret.json）
python -m experiments.expkit.synth.blind_pool build \
    --runs experiments/data/runs \
    --gold experiments/data/gold/adjudicated \
    --windows experiments/data/drafting/windows \
    --out experiments/data/gold/pooled

# 2) 人工打开 experiments/data/gold/pooled/blind_pool_sheet.csv，仅凭第 7/15 章原文对每条匿名命题
#    填 human_verdict = accept 或 reject（可修正 canonical_pred），严禁查看 pool_key_secret.json！

# 3) 合入通过项并向全体参评系统公平传播新增实体配对，生成最终 gold/pooled
python -m experiments.expkit.synth.blind_pool apply \
    --sheet experiments/data/gold/pooled/blind_pool_sheet.csv \
    --secret experiments/data/gold/pooled/pool_key_secret.json \
    --gold-in experiments/data/gold/adjudicated \
    --gold-out experiments/data/gold/pooled \
    --runs experiments/data/runs \
    --windows experiments/data/drafting/windows

# 4) 基于 gold/pooled 重跑 E1 终评与 ESWA 论文统计主表/消融表
python -m experiments eval --version pooled
```

### 5.2 E3 下游问答与 E4 稳定性正式终评
```bash
# E3：构建检索底座 -> 批量跑齐六条件作答 -> 批量跑规则层+双裁判层并生成配对 McNemar/Holm 表
python -m experiments e3-index
python -m experiments e3-run --run-id r1-stage2 --track glm
python -m experiments e3-eval --version pooled --run-id r1-stage2

# E4：自动定位单轨/双轨 Ours-Full 基线，计算三轮交付物稳定性 + 第 7 章 6 类扰动不变性
python -m experiments e4-eval --version pooled --track glm

# 汇总刷新全部 ESWA 论文报表与细粒度错误诊断单
python -m experiments report --version pooled
```
