# RUNBOOK-Stage1-Run：系统真实运行手册

## 这是什么

实验分两阶段四步走：
- **Stage1-Run（本手册）**：运行全部参评系统、收集输出冻结至 `experiments/data/runs/`，同时跑双模型草稿审定链；
- **Stage1-Dryrun**：用合成草稿 `synth-draft` 空跑整条评分链验证装置（见 [RUNBOOK-Stage1-Dryrun.md](RUNBOOK-Stage1-Dryrun.md)）；
- **Stage2-Gold & Stage2-Eval**：人工审定抽取金标、核验问答金标、合表 E2 审计并经单盲池化产 `experiments/data/gold/pooled/` 出论文最终数字（完整填表与终评规范见 [RUNBOOK-Stage2-Gold-and-Eval.md](RUNBOOK-Stage2-Gold-and-Eval.md)）。

两条贯穿始终的红线：
1. **系统输出只冻结一次**：本步全部产物落 `experiments/data/runs/` 后不再重跑；此后任何重跑都换新 `run_id`，旧目录不动——评分可以反复跑，系统运行不可以。
2. **先确认模型矩阵再启动**：`experiments/configs/matrix.yaml` 与 `models.json` 的 `roles` 是全装置**唯一的实验与模型切换点**（随时可跑 `python -m experiments status` 查看当前完备度、用 `python -m experiments run --system <Sys> --track <glm|deepseek> --run-id <rid>` 自动组装底层命令）。

## 1 前置检查

1. 核对 `experiments/configs/models.json` 终评目标矩阵与单价（`fill_at_freeze` 清单）：
   - 双裁判异源：`judge_a` 走本机 `claude -p` 执行 `glm-5.4`；`judge_b` 走本机 Antigravity CLI（`agy -p`）执行 `gemini-4-hydrogen`；
   - 合成草稿异构：`draft_a`（单发 API 侧）、`draft_b`（本机 `claude -p` 执行 `glm-5.3`）；跨模型复制 `e4_cross`；
   - 问答作答与本系统主代理：`answer_open` / `answer_closed` / `ours_main` 走本机 `claude -p` 执行 `glm-5.3`；四基线 `onestep_main` / `twostage_main` / `graphrag_index` / `lightrag_index` 各绑独立环境变量（依次 `ONESTEP_DEEPSEEK_API_KEY` / `TWO_STEP_DEEPSEEK_API_KEY` / `GRAPHRAG_DEEPSEEK_API_KEY` / `LIGHTRAG_DEEPSEEK_API_KEY`），在 `experiments/configs/.env` 按批填值。
2. 验 `claude` CLI 通道：
   `CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000 claude --bare -p --output-format json --tools "" --strict-mcp-config --no-session-persistence --model glm-5.3 "只输出 JSON: {\"ok\": true}"`，确认认证通、stdout 的 `result`/`usage` 字段在（`judge_a` 同理将 `--model` 换为 `glm-5.4` 试连一次）。
3. 验 Antigravity CLI 通道（`judge_b`）：
   `agy --output-format json --model gemini-4-hydrogen -p "只输出 JSON: {\"ok\": true}"`，确认 `status == "SUCCESS"` 且 `response`、`usage` 字段正常返回。
4. 在 `main` 分支打 `exp-v1.0` 标签：钉住全书知识表快照基线。
5. 复验输入冻结：`python -m experiments.expkit.freeze.cli_freeze`——重算输入文件哈希并与 manifest 比对，一致才继续。

## 2 草稿审定链（`draft_a` / `draft_b` 双模型独立预标注）

目的：人工审定之前，让异构两侧各自独立预标注一份答案草稿（`draft_a` 走单发 API，`draft_b` 走本机 `claude -p` 零工具无头 agent `glm-5.3`）。两侧一致项临时充当 `Stage1-Dryrun` 空跑的评分分母（合成草稿 `synth-draft`，非金标），并集与分歧项排成审定表留给 `Stage2-Gold` 人工细审。

```bash
# 1) 原文窗口：直接从 02-sources/02-Markdown 标准整章原文切出连续正文页块（20 + 12 = 32 页块，零依赖 04-knowledge）
python -m experiments.expkit.synth.cli_synth windows \
    --markdown-dir 02-sources/02-Markdown --chapters 7,15 --n-segments 20,all \
    --out experiments/data/drafting/windows

# 2a) 窗口穷尽抽取（Schema v3 + v12 受控 81 个单向规范谓词表∪unmapped，断点续跑恒开）
python -m experiments.expkit.synth.cli_synth extract \
    --windows experiments/data/drafting/windows --chapters 7,15 \
    --out experiments/data/drafting/drafts --concurrency 8

# 2b) 审计抽样表预裁决（E2 轨道，可后补）
python -m experiments.expkit.synth.cli_synth preannotate \
    --audit experiments/data/audit --out experiments/data/drafting/drafts

# 3) 比对两份草稿：产出 merged-*、disputes-*（含原文上下文与 human_<字段> 裁决列）、review-windows-*、review-windows.md 与 cluster-draft.csv
python -m experiments.expkit.synth.cli_synth diff \
    --drafts experiments/data/drafting/drafts --windows experiments/data/drafting/windows \
    --chapters 7,15 --out experiments/data/drafting/synth

# 3b) 构建空跑草稿答案键四表（供 Stage1-Dryrun 验证评分链；Stage2 人工审定后换 --mode adjudicated --out experiments/data/gold/adjudicated）
python -m experiments.expkit.synth.cli_synth build-gold \
    --synth experiments/data/drafting/synth --chapters 7,15 \
    --mode synth-draft --out experiments/data/drafting/adapted-synth-draft

# 4) 校准题集：从一致项挑 50 道校准题（交用户前置裁决填 human_verdict.score 0/1）
python -m experiments.expkit.synth.cli_synth calibration \
    --merged experiments/data/drafting/synth --qa experiments/data/gold/qa/qa.jsonl \
    --out experiments/data/drafting/synth/calibration-set.jsonl
```

断点续跑：`extract` / `preannotate` 中断后重跑同一条命令即按 `progress.jsonl` 续跑未完成项，不换 `run_id`。

## 3 索引（问答实验的检索底座：统一对齐至第 7+15 章）

- **书索引**（供 `BookRAG` / `BookPlusKB` 检索，严格限定第 7+15 章并自动去重分节文件）：
  `python -m experiments.expkit.qa.retrieval --mode book --chapters 7,15 --inputs 02-sources/02-Markdown --out experiments/.work/index/book.npz`
- **KB 纯书内事实索引**（供主条件 `KB` / `BookPlusKB` 同源公平检索，限定第 7+15 章且默认 `--kb-scope book`）：
  `python -m experiments.expkit.qa.retrieval --mode kb --kb-scope book --chapters 7,15 --inputs <快照 tables> --out experiments/.work/index/kb.npz`
- **KB 含外部补足扩展索引**（可选，供扩展对照 `KB-Enriched` 验证第 7+15 章合入外部补足不损伤书内问答与拒答率）：
  `python -m experiments.expkit.qa.retrieval --mode kb --kb-scope all --chapters 7,15 --inputs <快照 tables> --out experiments/.work/index/kb_enriched.npz`
- **`GraphRAG` / `LightRAG` 全章索引**：第 7+15 两章合一一次索引，同时充当 E1 基线产物与 E3 检索条件（`GraphRAG` / `LightRAG`），使六种问答条件的底层原书语料范围 100% 对齐。

## 4 系统构建运行（E1 方法对照与消融：6.D1 两阶段矩阵）

- **阶段策略（6.D1）**：
  1. `Stage1` 开发迭代期：沿用 `models.json` 默认角色跑通全链路、配合 `Stage1-Dryrun` 验通评分装置（此阶段产物仅验装置可运行，不进入论文数字）；
  2. `Stage2` 正式双模型矩阵：主表按模型轨分层独立落盘至 `--out-root experiments/data/runs/deepseek`（`DeepSeek-V4.1-Flash-1017`）与 `--out-root experiments/data/runs/glm`（`glm-5.3` 即该提供方的唯一版本代号，无需日期后缀；启动时传 `--require-pinned-snapshot` 仅核验已声明版本，不按 id 形状判断），覆盖 `Onestep` / `Twostage` / `GraphRAG` / `LightRAG` + `Ours-Full` 五系统（因 `judge_a` 与 `glm-5.3` 同族，严禁跨模型合并目录或直接比绝对分差）；`glm` 轨另跑同契约单发基线 `SingleShot-Contract`（`python -m experiments.runners.singleshot_contract --chapters 7,15 --role singleshot_contract_main --out-root experiments/data/runs/glm --run-id r1-<date>`）及四个消融条件（`Ours-2Stage` / `Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext`）。
- `Onestep` / `SingleShot-Contract` / `Twostage`（脚本基线）各 3 轮：`r1-<date>` … `r3-<date>`。**两章口径**：每轮两章合一、单目录——CLI 传 `--chapters 7,15`（或 `run()` 传 `load_chapter_text(7) + "\n\n" + load_chapter_text(15)` 拼接文本；单章 `--chapter` 仅用于冒烟/排查），模型轨通过 `--role` 切换并自动写 `_meta.json`；
- `Ours-*` 代理运行按 `protocols/agent-runs.md`（路线 2 双视图分源闭环）：先执行 `python -m experiments.runners.prepare_ours` 生成沙箱，代理会话 cwd = 沙箱运行目录、本地读写仅限该目录，外部权威源采纳项写入 `external_provenance.jsonl`，S0 切出的每段连同逐字原文写入 `source_units.jsonl`，书内关系在 `relation_meta.csv` 填齐支持它的段 ID；**`Ours-Full` ×3、核心流程粒度消融 `Ours-2Stage` ×3**、其余三模块消融（`Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext`）各 ×1；每轮在主仓库侧经 `python -m experiments.expkit.gate.runpack <sandbox_dir> --strict-ours` 校验零错误后拷入对应 `runs/` 目录冻结；
- `GraphRAG` / `LightRAG`（两个框架基线）各 1 轮（通过 `--role graphrag_index|graphrag_glm`、`lightrag_index|lightrag_glm` 切换模型轨）；`GraphRAG` 社区报告失败按受控容忍口径在成本备注与索引日志双披露。

## 5 问答作答（E3：独立窗口金标题集、六种检索条件统一第 7+15 章）

- 题集从独立于被测 `04-knowledge/tables` 的窗口金标生成（`seed=7`，50/35/15/20 共 120 题；`Stage1-Dryrun` 传 `--gold-dir experiments/data/drafting/adapted-synth-draft`，`Stage2-Gold` 审定冻结后传 `--gold-dir experiments/data/gold/adjudicated` 并对 20 道无据题做原书核验；生成后运行 `python -m experiments lint-qa` 核查无硬换行或别名遗漏）：
  `python -m experiments.expkit.qa.qa_gen --gold-dir <窗口金标目录> --windows-dir experiments/data/drafting/windows --chapters 7,15 --seed 7 --out experiments/data/gold/qa/qa.jsonl`；
- 六条件逐一执行 `qa_answer`：

| 条件 | 检索来源 | 作答角色 |
|---|---|---|
| `ClosedBook` | 无检索（闭卷） | `answer_closed` |
| `BookRAG` | 书索引（`--book-index`） | `answer_open` |
| `KB` | 知识库事实索引（`--kb-index`） | `answer_open` |
| `BookPlusKB` | 书 + KB 双索引（`--book-index` + `--kb-index`） | `answer_open` |
| `GraphRAG` | GraphRAG 图索引（`--graphrag-index-dir <workdir>/output`） | `answer_open` |
| `LightRAG` | LightRAG 图索引（`--lightrag-workdir <workdir>`） | `answer_open` |

## 6 稳定性轮次（E4：全局减负整合版）

交付物重复稳定性直接复用 E1 冻结的 `Ours-Full` ×3（不再重跑 S2+S3 中间表），跨模型协议验证并入 E1 双模型主表（6.D1）；E4 仅组装并执行 **6 个第 7 章闭卷排版扰动沙箱**（`perturb`: 3 变换 × 2 变体 `p1`/`p2`），先执行 `python -m experiments.runners.prepare_e4` 组装沙箱并按 `protocols/e4-runs.md` 跑完拷入 `experiments/data/runs/E4/perturb/`。
评分可一键执行 `python -m experiments e4-eval --version <synth-draft|pooled> --track glm`（底层自动兼容双轨 `runs/<track>/Ours-Full` 与单层 `runs/Ours-Full`，先以 `Ours-Full/r1` 自动切出第 7 章书内实体生成扰动配对表，再产出三轮交付物稳定性与扰动不变性）：

```bash
python -m experiments e4-eval --version synth-draft --track glm
# 等价底层原子命令（双轨下将 runs/Ours-Full 替换为 runs/<track>/Ours-Full）：
python -m experiments.expkit.stability.perturb_match --runs experiments/data/runs/E4 \
    --baseline experiments/data/runs/glm/Ours-Full/r1-<日期> \
    --out experiments/data/output/scores/synth-draft/e4/perturb-matches
python -m experiments.scoring.stability \
    --deliverable-runs experiments/data/runs/glm/Ours-Full \
    --runs experiments/data/runs/E4 \
    --out experiments/data/output/scores/synth-draft/e4 \
    --perturb-baseline experiments/data/runs/glm/Ours-Full/r1-<日期> \
    --perturb-matches-dir experiments/data/output/scores/synth-draft/e4/perturb-matches
```

- 配对表离线生成、不调模型：只有名称或别名精确一致的配对自动确认，其余留歧义队列、不进分子，数量写进 `perturb_matches_meta.json`；已有配对表默认不覆盖，重新生成加 `--force`。
- `--perturb-baseline` 与 `--perturb-matches-dir` 须同给；某个扰动变体缺配对表时评分照常进行，但会在报错输出里点名该变体，不要忽略。
- `prepare_e4` 会先核对六种扰动都确实改动了第 7 章文本再生成沙箱；提示某种扰动是空操作时先查 `expkit/stability/perturb.py`，不要绕过。

## 7 收口

1. 开发迭代期执行 `python -m experiments.expkit.gate.stage1 --stage Stage1-Run` 全绿（退出码 0）；Stage2 正式双模型分层跑批收口执行 `python -m experiments.expkit.gate.stage1 --stage Stage2-Run` 全绿（自动核验 `deepseek`/`glm` 两轨轮次齐备、`_meta.json` 存在且同系统各轮快照一致）。各系统的 run 目录在这一步经 `runpack` 校验，`Ours-*` 目录自动按严格口径校验（旁路表、带原文的段表、书内对象的段落锚点、外部快照），不必再单独跑一遍 `runpack --strict-ours`；沙箱拷回前的那次强校验照旧。
2. `experiments/data/runs/` 冻结：此后任何重跑用新 `run_id`、旧目录不改。
3. 成本台账汇总：作答/检索（`runs` 下 `cost.jsonl`）、裁判（`scores` 下 `judge-cost.jsonl`）、构建（`data/drafting/drafts` 下 `cost.jsonl` + 框架 `usage.json` 单列）三口径分列，计价货币 CNY。
