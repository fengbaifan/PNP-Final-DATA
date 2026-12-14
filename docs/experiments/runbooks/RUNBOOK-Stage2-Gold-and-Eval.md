# RUNBOOK-Stage2-Gold-and-Eval：金标审定、审计合表与正式终评手册

## 这是什么

当 `Stage1-Run`（系统输出与候选生成）和 `Stage1-Dryrun`（空跑验证评分装置）完成后，进入正式出论文数字的 `Stage2` 阶段。本手册规定**全部人工审定规范**与**正式评分收口顺序**，彻底消除“表在哪、填哪列、填完调哪个命令”的盲区。

全阶段可随时运行 `python -m experiments status` 查看每一环节的在盘状态。

---

## 1 阶段 ①：人工审定候选 → 构建 `gold/adjudicated`

审定对照的是原文片段：每一页的候选（实体提及、候选断言、同一章的合并建议）导进标注工具，人逐条处置。设计说明见 [2026-12-05 设计说明](../../superpowers/specs/2026-12-05-gold-candidates-and-passage-adjudication-design.md) 第 4.5、4.8 节。

### 1.1 输入与输出
- 输入是候选目录 `experiments/data/drafting/candidates/`：每一页一份 JSON（`ch<章>/<页序>.json`），另有 `entities.jsonl`、按句分组的可读稿 `review-ch<章>.md` 与 `manifest.json`。可读稿用来通读，不改它。
- 输出是审定记录，落在 `experiments/data/gold/` 下：在 INCEpTION 里审过的页，每页一个文件 `adjudication-pages/<页块>.jsonl`（由 `record-from-cas` 写出，重新导出后整页替换）；主记录文件 `adjudication-record.jsonl`（追加写，放不在工具里做的补充决定）。审定记录是人工成果，从产生起就该入库；`experiments/data/` 目前整体被忽略，开始审定前要给这两个位置放开忽略规则。

### 1.2 选择一种审定方式

#### 离线工作台与课堂分工

1. 教师下载 [实体与断言校验.html](../../../experiments/review/实体与断言校验.html)，用电脑上的 Chrome 或 Edge 打开。首次打开可用两页选段试做。练习里的候选为手工示例，第 15 章第 363 页第 18 句留有补录练习。练习无法导出正式审定记录。
2. 正式批次先按第一阶段手册生成候选。点「导入候选」并选择完整的 `candidates` 文件夹，核对页数后进入。工作台对照冻结窗口检查来源、全文与分句，再核对清单数量和实体引用。未提取出候选的句子也要检查遗漏。更改过候选生成方式后，重新生成候选并重新发放任务，勿沿用旧编号。
3. 点「分发任务」，勾选页块，把下载的 HTML 发给学生。教师保管「教师备份」。学生直接打开任务文件，点名称或断言看原文，逐条保留、修改、删除，在原文里拖选连续文字可补录。实体可改名、定型、拆分或调整提及归属。改动影响到的断言须重新判断。分清原文的肯定或否定、直陈、存疑、转述和未实现的设想。学生自己的疑问用「请老师复核」单独说明。
4. 学生点「导出作业」，填姓名或学号，把下载的 JSON 交给教师。作业只含建议。教师在发放时的浏览器或恢复对应备份后点「收取作业」，可以比较多人建议。载入某份作业会替换该页草稿并清除该页确认，先备份已有工作。教师处理疑问，逐句确认，核对同章合并建议。自动保存在当前浏览器中，换设备或清理浏览器数据前下载备份。工作台不联网，不自动传输文件。
5. 教师点「导出审定记录」，填审定人，取得本批完整的 `adjudication-record.jsonl`。先将它单独放进一个空目录，按第 1.4 节用同一批候选建库验证，将 `--records` 和 `--out` 指向独立的测试目录。部分页块须指定 `--pages`。核对后按第 1.1 节归档。已有人工记录时先按对象核对，避免覆盖已有决定、重复追加补录或与同批 CAS 重复登记。

工作台把同一实体在同一次导出中的命名、定型和归组分别记录，使用相同的审定人和时间。建库时同次修改合并生效，跨次仍取最后一次实体决定。学生疑问、模型名称和个人把握程度不写入金标。第 1.3 节的语义要求适用于两种方式。

#### 逐页导进 INCEpTION
1. 起一个只绑本机的实例（镜像 `ghcr.io/inception-project/inception:42.5`），遥测设为拒绝——在挂进容器 `/export` 的本机目录里放一份 `settings.properties`，写一行 `telemetry.auto-respond=REJECT`：
   ```bash
   docker run -d --name inception -p 127.0.0.1:18080:8080 -v <本机目录>:/export ghcr.io/inception-project/inception:42.5
   ```
2. 第一次使用时先导类型系统：项目 Settings › Layers › Import，导入 `export-cas` 写出的 `candidate-typesystem.xml`。CAS 文件里内嵌的类型系统不会被自动采用，不先导这一步文档导不进来。
3. 逐页导出并导入候选：
   ```bash
   python -m experiments.expkit.goldbuild export-cas \
       --candidates experiments/data/drafting/candidates --page c7-10 --out experiments/data/drafting/cas
   ```
   再到 Settings › Documents 导入 `experiments/data/drafting/cas/c7-10.cas.json`，格式选 UIMA CAS JSON 0.4.0。
4. 打开标注页（Annotation）处置这一页，规则见 1.3。
5. 导出：**在标注页的工具栏点 Export document，格式选 UIMA CAS JSON 0.4.0**，存到 `experiments/data/drafting/cas-reviewed/`。不要用 Settings › Documents 文档行里的 Export——它下载的是导入时的原文件，不带标注。
6. 转成审定记录：
   ```bash
   python -m experiments.expkit.goldbuild record-from-cas \
       --candidates experiments/data/drafting/candidates --page c7-10 \
       --cas experiments/data/drafting/cas-reviewed/c7-10.cas.json --by <审定人>
   ```

### 1.3 审定规则（严禁读取 `experiments/data/runs/` 任何参评系统输出）

以下具体控件和转换步骤适用于 INCEpTION。使用离线工作台时依照第 1.2 节直接选择对象并导出，编号由工作台填写。

- **候选断言**：每一条都要有决定。不用改的把 `keep` 勾成 Yes（只勾不改才算保留；没勾也没改的不算定过，建库时按页块报出待裁条数）；要改的直接改字段（`kind`、`subject`、`predicate`、`object`、六个限定、`evidence`），记作改写；不对的删掉。
- **补录**：先在右上角把缺省层选成 `Statement`、粒度选成 Sentence-level，再从一句话的一端拖到另一端，就建出一条盖住整句的断言，字段逐项填齐，**编号栏留空**。漏掉的实体提及同样选中文字新建：`entity` 填它所属实体的编号（新实体的编号写成还没用过的「页块:ne数字」），`entity_type` 填九类之一或 `other`。
- **实体**：同一章的合并建议（紫色的 `MergeSuggestion` 标注，横条上写着「哪个并入哪个」）每一对都要回答——勾 `merge`（并入）或 `keep_apart`（不是同一对象）。类型留空的实体，把它的提及的 `entity_type` 改成应有的类型（同一实体的提及须一致）。把一处提及的 `entity` 改成另一个实体的编号，就是把这处提及迁到那个实体。
- **迁走或删掉提及之后**，证据盖到那处文字、却还以它原来所属的实体为主宾的断言要重新决定（导出文件里没有每条操作的时间，程序分不清勾选、改动与迁走的先后）。转换时这些断言上已有的勾选与改动不会被采信：建库会按页块报出它们还没有决定，核对之后在主记录文件里补一条（仍然保留写 `keep`，要改的写 `edit`）。在 INCEpTION 里改写时已经把主宾换成别的实体的，照常转成改写，不用再补。
- **并入两个实体之后**，原来连接它们的断言主语和宾语成了同一个实体，须删除或改写，否则建库点名。
- **删除实体**（主记录文件里写 `drop`）时，它名下没有迁走的提及跟着作废。先删实体、后迁走的提及跟着新的归属留下；先迁进去、后来实体被删的提及跟着作废。
- **类型留空的实体**（两个模型给的类型不一致）不用在 INCEpTION 里先统一每一处提及：原样导出也能转换，建库会按「类型还空着」点名；统一成一种类型则记作定型。
- 改动不用手动保存，关掉浏览器再打开仍在。一页审完导出、转换之后接着审下一页。

### 1.4 建审定金标
全部页面审完后执行：

```bash
python -m experiments.expkit.goldbuild build-gold \
    --candidates experiments/data/drafting/candidates --windows experiments/data/windows \
    --mode adjudicated --records experiments/data/gold --out experiments/data/gold/adjudicated
```

缺决定时命令不会出金标，而是按页块报出：还有多少条候选断言没有决定、多少对同章合并建议没有回答、哪些实体的类型还空着、哪些断言的端点所指的实体已经一处提及都不剩、哪些断言在并入实体之后主宾成了同一个实体。没给 `--pages` 时还先核对候选目录覆盖了窗口表里的全部页块，缺一页或整章没跑都报错并点名页块；只建其中几页加 `--pages c7-06,c7-10`，这时不作这项要求。候选目录缺 `entities.jsonl` 或 `manifest.json`、`--records` 指向的目录不存在、`adjudication-pages/` 里有不以页块编号命名的文件，都直接报错点名，不建库。

**验收产物**：`experiments/data/gold/adjudicated/` 下有 `entities.jsonl` 与 `statements.jsonl`（另带 `summary.json`、`build-meta.json`），`python -m experiments status` 显示 `gold[adjudicated]: READY`；实体匹配之后同一目录下还有 `entity_matches.csv`。

---

## 2 阶段 ②：问答金标切换重生成与 20 道无据题核验

> [!IMPORTANT]
> 盘上现在没有题集：旧链路出的那一份已在 2026-12-09 删除，在那之前做空跑要用 `--qa` 指向空跑题集。`gold/adjudicated` 建成后，**必须在启动正式 E3 作答前生成 `qa.jsonl` 并完成 20 道无据题全书核验**。正式题集带着人工核验结果，一经核验不得重生成；绑定空跑草稿的空跑题集跟着空跑草稿重生成，另存到 `experiments/data/drafting/qa/`，不要覆盖正式题集。

```bash
# 1) 从正式审定金标确定性生成 120 题（单跳题把同一道题的所有正确答案都收进答案键；证据行号取自窗口表）
python -m experiments.expkit.qa.qa_gen \
    --gold-dir experiments/data/gold/adjudicated \
    --windows-dir experiments/data/windows --chapters 7,15 \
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

**验收标准**：`python -m experiments status` 显示 `无据题人工核验=20/20`（或剔除后满额一致）且来源为 `experiments/data/gold/adjudicated`，`lint-qa` 零告警（硬换行、别名、单跳题的答案没收全或与金标对不上）。

---

## 3 裁判校准门禁与 E1 初次正式评分（基于 `adjudicated`）

### 3.1 裁判校准门禁（运行正式裁判层前必过一次）
1. 若尚未生成校准集，执行（事实保留一档读 `--gold` 指的金标目录里的断言，证据支持、限定保持、引证有效三档读 E2 两份预裁决比对后的一致项，多跳一档读问答集；约 50 题）：
   ```bash
   python -m experiments.scoring.calibration_set \
       --merged experiments/data/drafting/audit-diff \
       --qa experiments/data/gold/qa/qa.jsonl \
       --gold experiments/data/gold/adjudicated \
       --out experiments/data/drafting/calibration-set.jsonl
   ```
2. 人工在 `calibration-set.jsonl` 逐条填入 `"human_verdict": {"score": 0 或 1}`；
3. 运行双裁判校准校验（门槛 `agreement >= 0.85` 与裁判名单都在 `experiments/configs/judges.json`，命令里不另传）：
   ```bash
   python -m experiments.scoring.judge_calibration \
       --set experiments/data/drafting/calibration-set.jsonl \
       --out experiments/data/output/scores/adjudicated/calibration
   ```

### 3.2 E1 实体匹配歧义确认与 `adjudicated` 评分
```bash
# 1) 运行三级漏斗匹配（正式版不加 --auto-confirm，低置信度候选落入 ambiguity 表供人工确认）
python -m experiments.expkit.match.cli_match \
    --runs experiments/data/runs \
    --gold experiments/data/gold/adjudicated \
    --windows experiments/data/windows

# 2) 人工审阅 experiments/data/gold/adjudicated/entity_matches_ambiguity.csv：
#    确认同指的行拷入 entity_matches.csv 并设 confirmed=true；随后一键跑完整 E1 评分与统计报表：
python -m experiments eval --version adjudicated
```

---

## 4 阶段 ④：E2 建成知识库五层抽样审计与合表闭环

> [!WARNING]
> `audit_score.py` 强制校验 `data/audit/*.csv` 与 `data/audit/_meta.json` 母体分层计数同源。若主库 `04-knowledge/tables/` 在抽样后发生变动，须先用 `python -m experiments.expkit.audit sheets` 重新生成五张抽样表，再启动下方预标注，避免 1,250 行白审。

```bash
# 1) 双模型（annot_a / annot_b）独立预填五层审计表（断点续跑恒开）
python -m experiments.expkit.audit preannotate \
    --audit experiments/data/audit --out experiments/data/drafting/drafts --concurrency 8

# 2) 比对两份审计预裁决草稿 -> 产出一致项 merged-<layer>.csv 与分歧表 disputes-<layer>.csv
python -m experiments.expkit.audit diff \
    --drafts experiments/data/drafting/drafts --out experiments/data/drafting/audit-diff
```

### 4.1 人工分歧裁决规范
打开 `experiments/data/drafting/audit-diff/disputes-{entities,statements,relations,decisions,fields}.csv`：
- 表中已保留原表全部可读上下文列，且双模型已一致的字段已自动预填进 `human_<字段>`；
- 人工只需针对 `differing_fields` 列点名的分歧字段，在空白的 **`human_<字段>`** 列填入合法枚举值（见 `experiments/configs/preannotate.json`）：
  - `entities`：`human_type_ok`（`ok|wrong`）、`human_boundary_verdict`（`ok|merge|split`）；
  - `statements`：`human_claim_faithful`（`yes|partial|no`）、`human_qualifiers_ok`（`ok|wrong|na`）、`human_span_ok`（`ok|wrong`）；
  - `relations`：`human_endpoints_ok` / `human_predicate_ok` / `human_direction_ok` / `human_evidence_ok`（`ok|wrong`）、`human_qualifiers_ok`（`ok|wrong|na`）、`human_verdict`（`accept|fix|reject`）；
  - `decisions`：`human_identity_ok`（`ok|wrong`）、`human_verdict`（`agree|disagree`）；
  - `fields`：`human_value_supported`（`yes|no`）、`human_origin_correct`（`yes|no`）。

```bash
# 3) 将一致项与人工分歧裁决一键合并回审定目录（漏填或枚举非法会精确报错定位）
python -m experiments.expkit.audit apply-audit \
    --audit experiments/data/audit \
    --diff experiments/data/drafting/audit-diff \
    --out experiments/data/audit

# 4) 计算 E2 母体加权估计、Wilson 95% CI 与 book/external 零污染审计表
python -m experiments e2-eval --version adjudicated
```

---

## 5 阶段 ③ 补漏收口：单盲池化（`gold/pooled`）与 E3 / E4 终评

### 5.1 E1 赛后单盲池化补漏（消除事前标注盲区）
```bash
# 1) 从各参评系统给出、而审定金标没有覆盖的实体对里匿名抽样并打乱，写成盲审表（系统来源封存至 pool_key_secret.json）
python -m experiments.expkit.goldbuild pool-build \
    --runs experiments/data/runs \
    --gold experiments/data/gold/adjudicated \
    --windows experiments/data/windows \
    --out experiments/data/drafting/blind-pool

# 2) 人工打开 experiments/data/drafting/blind-pool/blind_pool_sheet.csv，仅凭第 7/15 章原文对每条匿名命题
#    填 human_verdict = accept 或 reject（可修正 canonical_pred），严禁查看 pool_key_secret.json！
#    evidence_page、evidence_quote 是程序按主宾名称在同句里的共现预填的，采纳的项要核对或补全：
#    引文须是该页块正文的逐字子串，在页内只出现一处（出现多处就写长一些）

# 3) 合入通过项并向全体参评系统公平传播新增实体配对，生成最终 gold/pooled（每条采纳项都要有能定位的证据，
#    裁决留空、引文定位不到、两个端点解析到同一个金标实体，都会报错并点名 pool_id）
python -m experiments.expkit.goldbuild pool-apply \
    --sheet experiments/data/drafting/blind-pool/blind_pool_sheet.csv \
    --secret experiments/data/drafting/blind-pool/pool_key_secret.json \
    --gold-in experiments/data/gold/adjudicated \
    --gold-out experiments/data/gold/pooled \
    --runs experiments/data/runs \
    --windows experiments/data/windows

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
