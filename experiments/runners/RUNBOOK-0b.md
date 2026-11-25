# RUNBOOK-0b：系统真实运行手册（模型切换后执行）

## 这是什么

实验分两步走：先用占位模型把整套装置建好、冒烟验通（已完成），再换成终评
模型做一次真实全量运行。本手册管后者的**前一半：跑系统、收集输出**；后一半
（评分空跑）见 RUNBOOK-0c.md。

两条贯穿始终的红线：

1. **系统输出只冻结一次**：本阶段全部产物落 `experiments/data/runs/` 后不再重跑；
   此后任何重跑都换新 run_id，旧目录不动——评分可以反复跑，系统运行不可以。
2. **先切模型再启动**：占位模型跑出来的输出，换模型后整体作废（双重成本），
   所以本手册在用户切换目标模型并确认后才启动。

## 1 前置检查

1. 切换 `experiments/configs/models.json`。这张表的 roles 是全装置**唯一的
   模型切换点**——代码只认角色名（judge_a、b0_main……），没有硬编码模型名，
   换模型只改这张表。需改为终评目标矩阵：
   - judge_a / judge_b（双裁判，2026-11-24 已定异源）：`judge_a` 走本机 `claude -p` 执行 `glm-5.4`；`judge_b` 走本机 Antigravity CLI（`agy -p`）执行 `gemini-4-hydrogen`；
   - draft_a（合成草稿·单发 API 侧）、e4_cross（稳定性跨模型复制）：异源；
     draft_b（合成草稿·agent 侧）固定走本机 `claude -p` 执行 `glm-5.3`；
   - answer_open / answer_closed（问答作答，开卷/闭卷，2026-11-24 已定）：与 `draft_b` 一致走本机 `claude -p` 执行 `glm-5.3`；b0_main / b1_main / b2_index / b3_index / match_assist 按终评矩阵定。
   同步更新各角色 prices（单价）。文件顶部的 `fill_at_freeze` 清单列出换
   模型时必须逐项重冻结的字段（每个角色 3 条：模型名 + 输入/输出单价）。
   密钥按批隔离（2026-11-20 起）：B0–B3 四批各绑独立环境变量（依次
   `ONESTEP_DEEPSEEK_API_KEY` / `TWO_STEP_DEEPSEEK_API_KEY` /
   `GRAPHRAG_DEEPSEEK_API_KEY` / `LIGHTRAG_DEEPSEEK_API_KEY`），运行前在
   `experiments/configs/.env` 按批填值；换模型不动该绑定。
2. 验 claude CLI 通道（draft_b 专用，2026-11-21 起；2026-11-22 定版）：
   `claude --version` 确认在 PATH；再跑一次零工具无头试连（与
   `expkit/runtime/claude_cli.py` 同一 flags，**须带 draft_b 角色的 cli_env
   环境开关**——上限不抬会在大段截断，见 §2 2a 注）——
   `CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000 claude --bare -p --output-format \
   json --tools "" --strict-mcp-config --no-session-persistence \
   --model glm-5.3 "只输出 JSON: {\"ok\": true}"`，
   确认认证通、stdout 的 result/usage 字段在（`judge_a` 同理将 `--model` 换为 `glm-5.4` 试连一次）。
2b. 验 Antigravity CLI 通道（`judge_b` 专用，2026-11-24 起）：
   若本机尚未安装 `agy` CLI（仅安装桌面版 Antigravity App 时默认不含 CLI），先在 PowerShell 执行官方安装：
   `irm https://antigravity.google/cli/install.ps1 | iex`，随后执行试连：
   `agy --output-format json --model gemini-4-hydrogen -p "只输出 JSON: {\"ok\": true}"`，
   确认 `status == "SUCCESS"` 且 `response`、`usage` 字段正常返回。
3. 在 main 分支打 `exp-v1.0` 标签：把全书知识表（04-knowledge/tables/）
   钉成实验输入冻结基线，实验不再受后续构建进度影响。
4. 复验输入冻结：`python -m experiments.expkit.freeze.cli_freeze`——重算
   输入文件哈希并与 manifest 比对，一致才继续。

## 2 草稿审定链（draft_a/b 双模型独立预标注）

目的：人工审定之前，先让两侧各自独立预标注一份答案草稿——即"AI 先写答案
草稿、人工后审定"。两侧为方法异构（2026-11-21 用户决定）：draft_a 走单发
API（deepseek），draft_b 走本机 claude -p（零工具无头 agent，模型 glm-5.3，
经 `expkit/runtime/claude_cli.py` 换装；提示词/校验/产物契约与 draft_a 完全
相同，仅执行通道不同——一致项免人工直进 v0，方法异构降低两侧同错的相关
风险）。两侧一致的部分临时充当 0c 空跑的评分分母（合成草稿 v0，非金标），
分歧的部分排成队列、留给人工优先细审。

四条命令逐条执行（1、3、4 步离线，2 步调模型；产物目录语义见
`experiments/data/drafting/README.md`）：

```bash
# 1) 原文窗口：抄第 7/15 章开头各约 20 个连续已复核段的原文（穷尽标注的
#    地盘，支撑召回率统计；其余段落以后只做精确率样本）。第 15 章整章仅
#    17 个已复核段，逐章显式指定取全量
python -m experiments.expkit.synth.cli_synth windows \
    --tables 04-knowledge/tables --coverage 04-knowledge/tables/s2-coverage.csv \
    --chapters 7,15 --n-segments 20,17 --out experiments/data/drafting/windows
#    自查：windows-ch7.csv 20 行、windows-ch15.csv 17 行，
#    _meta.json 有 texts_sha256

# 2a) 窗口穷尽抽取（金标推进，先跑）：逐段调模型，Schema v3 两层（mentions +
#    结构化 statements：引文优先 surface/quote + occurrence 确定性反算字符偏移，
#    含 statement_kind 与 polarity/modality/attribution，pred 受控 v12 单向 59 表∪unmapped）；
#    draft_a / draft_b 各跑一遍（draft_b 已由 salvage_draft_v2_to_v3 零成本抢救 99.15% mentions）
#    （draft_b 经 claude -p 通道，计价 ¥/1M in/out=8/28，货币口径同全表 CNY）
#    2026-11-22 定版口径：draft_b thinking 保留（用户裁决，agent 方式需要；
#    MAX_THINKING_TOKENS=0 经代理层无效）——单段生成 10–25 分钟（思考
#    6–12 万 tokens），超时 2400s 与输出上限 128000 已入 models.json 角色
#    cli_env/cli_timeout_s；全量 37 段预算量级 ¥50–70、数小时级时长，
#    断点续跑随时可停可续
python -m experiments.expkit.synth.cli_synth extract \
    --windows experiments/data/drafting/windows --chapters 7,15 \
    --out experiments/data/drafting/drafts --concurrency 8
# 2b) 审计抽样表预裁决（E2 轨道，可后补）：逐行填 experiments/data/audit/ 五层
#    entities…fields .csv 出 LLM 裁决草稿
python -m experiments.expkit.synth.cli_synth preannotate \
    --audit experiments/data/audit --out experiments/data/drafting/drafts
#    并发 --concurrency（两命令同参，默认 5）由探针定（初判 8）：先跑
#    .work/probe_draft_b_concurrency.py 实测吞吐/错误率后回填此值；断点
#    progress.jsonl 恒开，与并发无关
#    自查：experiments/data/drafting/drafts/{draft_a,draft_b}/ 各有五层 .csv 与
#    windows-ch*/ 两份抽取 CSV（mentions/statements）；cost.jsonl 的
#    system=synth；invalid 计数与 span 越界计数在控制台与 _meta.json
#    如实披露，不静默

# 3) 比对两份草稿：一致项写 merged-*（即合成草稿 v0 分母），分歧项写 disputes-*
#    （人工细审的优先队列），各层分歧率分别打印；窗口 statements 键 =
#    组规范化 (subj, pred|free:pred_free, obj)；金标推进先行时加
#    --only windows 只比窗口（审计侧后补后重跑全量）
python -m experiments.expkit.synth.cli_synth diff \
    --drafts experiments/data/drafting/drafts --chapters 7,15 \
    --out experiments/data/drafting/synth

# 3b) 关系视图派生（schema v2：关系金标由此派生，0c 空跑与 1a 各跑一次）：
#     每个 windows-ch* 目录一条命令，损耗计数写同目录 derive-meta.json
python -m experiments.expkit.synth.cli_synth derive \
    --dir experiments/data/drafting/drafts/draft_a/windows-ch7 \
    --out experiments/data/drafting/synth/derived-rel-a-ch7.csv

# 4) 校准题集：从双模型一致项挑 50 道考判卷 AI 的题（交用户前置裁决填
#    human_verdict.score 0/1，RUNBOOK-0c 第 5 步使用）
python -m experiments.expkit.synth.cli_synth calibration \
    --merged experiments/data/drafting/synth --qa experiments/data/gold/qa/qa.jsonl \
    --out experiments/data/drafting/synth/calibration-set.jsonl
#    自查：calibration-set.jsonl 约 50 行、human_verdict.score 全为 null；
#    calibration-meta.json 记 requested/actual（不足如实缩）
```

断点续跑（2026-11-21 并行化起）：extract / preannotate 任一命令中断后
**重跑同一条命令即续**——各输出单位旁 progress.jsonl 记录已完成行/段，重跑只补未完成项。这不
算重跑、不换 run_id；产物齐了才进入"只冻结一次"的冻结语义。前提：审计
表与窗口输入未变（键为行号/segment_id，两者均 seed/哈希冻结入库）。注
意：解析重试用尽的段重跑会重新计费该段调用（首次尝试的费用已如实入
cost.jsonl 台账，重复支出可审计）。

审计抽样表输入（experiments/data/audit/ 五层 entities…fields .csv，共 1,250 行）已按
seed 20261030 生成入库，0b 直接使用；如需重建：
`expkit.audit.sheets.build_sheets`（Python API，读 configs/layers.json 层规格）。
层键 2026-11-19 由 G-ENT…G-FLD 改为全词，抽样行与 seed 不变。

输出布局：`experiments/data/drafting/drafts/{draft_a,draft_b}/`（草稿）、
`experiments/data/drafting/synth/`（merged + disputes + calibration-set）。分歧率与
枚举 invalid 计数如实记录，不静默。

## 3 索引（问答实验的检索底座）

- **书索引**：全书原文的向量索引，供"查书"条件（C2/C4）检索：
  `retrieval --mode book --inputs 02-sources/02-Markdown --out .work/index/book.npz`
- **KB 事实索引**：知识表（exp-v1.0 快照）的向量索引，供"查知识库"条件
  （C3/C4）：`retrieval --mode kb --inputs <快照 tables> --out .work/index/kb.npz`
- **B2/B3 全章索引**：两章合一一次索引（口径见 §4；2026-11-19 起 B3 已按
  `run()` 传两章拼接文本执行，CLI `--chapter` 仅冒烟用）——两个框架的图索引
  同时充当 E1 基线产物与 E3 检索条件（C5/C6），
  两处复用；复用工作目录时保留 LLM 缓存省成本；成本三口径分列，LightRAG
  按其 usage.json 单列。

## 4 六系统构建运行（E1 方法对照）

- B0 / B1（两条脚本基线）各 3 轮：`--run-id r1-<date>` … `r3-<date>`
  （轮次递增，供稳定性统计）。**两章口径（2026-11-19 用户裁决，B0–B3 同守）**：
  每轮两章合一、单目录——`run()` 传 `load_chapter_text(7) + "\n\n" +
  load_chapter_text(15)` 拼接文本；CLI `--chapter` 单章调用会整目录覆写
  同 run_id 产物，只用于冒烟/排查；
- S 系代理运行按 `protocols/agent-runs.md`（含「沙箱执行环境」节）：先
  `python -m experiments.runners.prepare_srun` 生成沙箱（每轮一个，重跑生成新
  run_id 的沙箱），代理会话 cwd = 沙箱运行目录、读取权限仅限该目录；S-Full ×3、
  三消融（S-S3/S-NoEvidence/S-ContextRules）各 ×1；每 run 在主仓库侧
  `runpack.validate` 通过后拷入正式 `experiments/data/runs/` 冻结；
- B2 / B3（两个框架基线）各 1 轮；B2 社区报告失败按受控容忍口径双披露
  （该步骤在 DeepSeek 端点必然失败，属已冻结口径：按框架产物边界继续，
  在成本备注与索引日志两处披露）。

## 5 问答作答（E3：同一题集、六种检索条件）

- 题集**一次生成、禁止重生成**（重新生成=换题集，前功尽弃）：
  `qa_gen --tables <exp-v1.0 快照>`；随机种子 seed=7，题量配额冻结为
  50/35/15/20（单跳/多跳/限定/无据，共 120 题）；
- C1–C6 逐条件 `qa_answer`——同一题集、检索来源不同，作配对比较：

| 条件 | 检索来源 |
|---|---|
| C1 | 无检索（闭卷） |
| C2 | 书索引 |
| C3 | KB 事实索引 |
| C4 | 书 + KB 双索引 |
| C5 | GraphRAG 图索引（传其 output 目录） |
| C6 | LightRAG 图索引（传其 workdir） |

  作答模型：C1 用 answer_closed（闭卷），C2–C6 用 answer_open（开卷）；
  命令与参数见 README「QA 题集与 C1–C6 作答」节。

## 6 稳定性轮次（E4）

按 `protocols/e4-runs.md`：repeat ×3（第 7 章 S2+S3）、perturb 3 变换 ×2 版本
（`perturb.transform` 产扰动文本后跑 S2）、crossmodel ×1（e4_cross 角色）。
评分：`python -m experiments.scoring.stability --runs experiments/data/runs/E4 \
--out experiments/data/output/scores/v0/e4`。

## 7 收口

1. `python -m experiments.expkit.gate.phase0 --phase 0b` 全绿（退出码 0）——
   完备性门槛，逐项核对上述所有产物是否齐全，任何缺失退出码非 0。
2. `experiments/data/runs/` 冻结：此后任何重跑用新 run_id、旧目录不改。
3. 成本台账汇总：作答/检索（runs 下 cost.jsonl）、裁判（scores 下
   judge-cost.jsonl）、构建（data/drafting/drafts 下 cost.jsonl（system=synth）+
   框架 usage.json 单列）三口径分列，不得混算；计价货币 CNY。
