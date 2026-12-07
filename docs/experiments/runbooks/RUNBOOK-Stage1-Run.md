# RUNBOOK-Stage1-Run：系统真实运行手册

## 这是什么

实验分两阶段四步走：
- **Stage1-Run（本手册）**：运行全部参评系统、收集输出冻结至 `experiments/data/runs/`，同时生成抽取金标的候选（两个模型各抽一遍）；
- **Stage1-Dryrun**：用空跑草稿 `synth-draft`（只取两个模型都提出的候选，不是金标）空跑整条评分链验证装置（见 [RUNBOOK-Stage1-Dryrun.md](RUNBOOK-Stage1-Dryrun.md)）；
- **Stage2-Gold & Stage2-Eval**：人工审定抽取金标、核验问答金标、合表 E2 审计并经单盲池化产 `experiments/data/gold/pooled/` 出论文最终数字（完整填表与终评规范见 [RUNBOOK-Stage2-Gold-and-Eval.md](RUNBOOK-Stage2-Gold-and-Eval.md)）。

两条贯穿始终的红线：
1. **系统输出只冻结一次**：本步全部产物落 `experiments/data/runs/` 后不再重跑；此后任何重跑都换新 `run_id`，旧目录不动——评分可以反复跑，系统运行不可以。
2. **先确认模型矩阵再启动**：`experiments/configs/matrix.yaml` 与 `models.json` 的 `roles` 是全装置**唯一的实验与模型切换点**（随时可跑 `python -m experiments status` 查看当前完备度、用 `python -m experiments run --system <Sys> --track <glm|deepseek> --run-id <rid>` 自动组装底层命令）。

## 1 前置检查

1. 核对 `experiments/configs/models.json` 里的模型角色与单价：
   - 双裁判异源：`judge_a` 走本机 `claude -p` 执行 `glm-5.4`；`judge_b` 走本机 Antigravity CLI（`agy -p`）执行 `gemini-4-hydrogen`；
   - 生成候选的两个模型：`annot_a`（单发 API 侧）、`annot_b`（本机 `claude -p` 执行 `glm-5.3`）；匹配辅助 `match_assist`；
   - 问答作答与本系统主代理：`answer_open` / `answer_closed` / `ours_main` 走本机 `claude -p` 执行 `glm-5.3`；四基线 `onestep_main` / `twostage_main` / `graphrag_index` / `lightrag_index` 各绑独立环境变量（依次 `ONESTEP_DEEPSEEK_API_KEY` / `TWO_STEP_DEEPSEEK_API_KEY` / `GRAPHRAG_DEEPSEEK_API_KEY` / `LIGHTRAG_DEEPSEEK_API_KEY`），在 `experiments/configs/.env` 按批填值。
2. 验 `claude` CLI 通道：
   `CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000 claude --bare -p --output-format json --tools "" --strict-mcp-config --no-session-persistence --model glm-5.3 "只输出 JSON: {\"ok\": true}"`，确认认证通、stdout 的 `result`/`usage` 字段在（`judge_a` 同理将 `--model` 换为 `glm-5.4` 试连一次）。
3. 验 Antigravity CLI 通道（`judge_b`）：
   `agy --output-format json --model gemini-4-hydrogen -p "只输出 JSON: {\"ok\": true}"`，确认 `status == "SUCCESS"` 且 `response`、`usage` 字段正常返回。
4. 版本不在这里处理：迭代期不钉版本，需要指定版本时在 GitHub 上打 tag，做法见 [experiments/README.md](../../experiments/README.md)「版本、复现与数据入库」。

## 2 抽取金标的候选生成（`annot_a` / `annot_b` 两个模型各抽一遍）

目的：人工审定之前，让两个模型各自独立地把 32 个页块抽一遍（`annot_a` 走单发 API，`annot_b` 走本机 `claude -p` 零工具无头 agent `glm-5.3`），由程序把两份结果归并成候选：每一页一份候选文件，另有实体清单、按句分组的可读稿与汇总。候选只是提议，不是金标——两个模型都提出的候选临时充当 `Stage1-Dryrun` 空跑的分母（空跑草稿 `synth-draft`），全部候选交 `Stage2-Gold` 由人对照原文审定。设计说明见 [2026-12-05 设计说明](../../superpowers/specs/2026-12-05-gold-candidates-and-passage-adjudication-design.md)。

抽取实体先行、分两步：第 1 步两个模型各自逐页列出实体提及，程序把两份提法归并成统一的实体清单；第 3 步两个模型各自在正文加这份清单上写断言。模型只输出原文的逐字子串，位置由程序确定。按四页试跑估算，`annot_b` 每页两步合计约 2 元、约 19 分钟，并发 5 时 32 页约 2 小时，两个角色合计约 70 元。

```bash
# 1) 原文窗口：直接从 02-sources/02-Markdown 标准整章原文切出连续正文页块（20 + 12 = 32 页块，零依赖 04-knowledge）
#    窗口表是冻结的评测范围，候选生成与各版本评分共用，所以放在 data/windows/ 而不是 drafting/ 下
python -m experiments.expkit.synth.cli_synth windows \
    --markdown-dir 02-sources/02-Markdown --chapters 7,15 --n-segments 20,all \
    --out experiments/data/windows

# 2a) 第 1 步：两个模型各自逐页抽实体提及（调模型；每页每模型的原始输出落一个 JSON）
python -m experiments.expkit.synth.cli_synth extract-entities \
    --windows experiments/data/windows --chapters 7,15 \
    --out experiments/data/drafting/raw --concurrency 5

# 2b) 第 3 步：两个模型各自抽断言（调模型；某一页第 1 步的实体输出不全或没通过时跳过并点名，其余页照常）
python -m experiments.expkit.synth.cli_synth extract-statements \
    --windows experiments/data/windows --chapters 7,15 \
    --out experiments/data/drafting/raw --concurrency 5

# 2c) 第 4 步：只读原始输出生成候选（不调模型）；候选目录里没通过校验的页块在命令结束时点名
python -m experiments.expkit.synth.cli_synth candidates \
    --windows experiments/data/windows --raw experiments/data/drafting/raw \
    --chapters 7,15 --out experiments/data/drafting/candidates

# 2d) 审计抽样表预裁决与比对（E2 轨道，可后补）：两个模型各出一遍裁决草稿，再比对出一致项 merged-<层>.csv 与分歧表 disputes-<层>.csv
python -m experiments.expkit.synth.cli_synth preannotate \
    --audit experiments/data/audit --out experiments/data/drafting/drafts
python -m experiments.expkit.synth.cli_synth diff \
    --drafts experiments/data/drafting/drafts --out experiments/data/drafting/synth

# 3) 空跑草稿：只取两个模型都提出的候选，供 Stage1-Dryrun 验证评分链（它不是金标，所以不放 gold/ 下）。
#    Stage2 人工审定之后换 --mode adjudicated --records experiments/data/gold --out experiments/data/gold/adjudicated
python -m experiments.expkit.synth.cli_synth build-gold \
    --candidates experiments/data/drafting/candidates --windows experiments/data/windows \
    --mode synth-draft --out experiments/data/drafting/synth-draft

# 4) 校准题集（交用户前置裁决填 human_verdict.score 0/1）：事实保留一档读金标目录的断言（--gold），
#    证据支持、限定保持、引证有效三档读 E2 的一致项（--merged），多跳一档读问答集（--qa）
python -m experiments.expkit.synth.cli_synth calibration \
    --merged experiments/data/drafting/synth --qa experiments/data/drafting/qa/qa.jsonl \
    --gold experiments/data/drafting/synth-draft --out experiments/data/drafting/calibration-set.jsonl
```

断点续跑：`extract-entities`、`extract-statements`、`preannotate` 中断后重跑同一条命令，接着做没通过校验的页或行。只重跑其中几页加 `--pages c7-06,c7-10`；只重跑一个模型加 `--only annot_b`（抽断言仍按两个模型的实体清单建清单）。改了提示词或校验规则，就把受影响页的原始输出删掉重跑，不在旧输出上原地过滤。

## 3 索引（问答实验的检索底座：统一对齐至第 7+15 章）

- **书索引**（供 `BookRAG` / `BookPlusKB` 检索，严格限定第 7+15 章并自动去重分节文件）：
  `python -m experiments.expkit.qa.retrieval --mode book --chapters 7,15 --inputs 02-sources/02-Markdown --out experiments/.work/index/book.npz`
- **KB 纯书内事实索引**（供主条件 `KB` / `BookPlusKB` 同源公平检索，限定第 7+15 章且默认 `--kb-scope book`）：
  `python -m experiments.expkit.qa.retrieval --mode kb --kb-scope book --chapters 7,15 --inputs 04-knowledge/tables --out experiments/.work/index/kb.npz`
- **KB 含外部补足扩展索引**（可选，供扩展对照 `KB-Enriched` 验证第 7+15 章合入外部补足不损伤书内问答与拒答率）：
  `python -m experiments.expkit.qa.retrieval --mode kb --kb-scope all --chapters 7,15 --inputs 04-knowledge/tables --out experiments/.work/index/kb_enriched.npz`
- **`GraphRAG` / `LightRAG` 全章索引**：第 7+15 两章合一一次索引，同时充当 E1 基线产物与 E3 检索条件（`GraphRAG` / `LightRAG`），使六种问答条件的底层原书语料范围 100% 对齐。

## 4 系统构建运行（E1 方法对照与消融：双模型分层矩阵）

- **执行布局**：全部 E1 参评条件统一按双模型轨分层落盘至 `--out-root experiments/data/runs/deepseek`（`DeepSeek-V4.1-Flash-1017`）与 `--out-root experiments/data/runs/glm`（`glm-5.3`），一律开启 `--require-pinned-snapshot` 并自动写 `_meta.json`。主表覆盖 `Onestep` / `Twostage` / `GraphRAG` / `LightRAG` + `Ours-Full` 五系统（因 `judge_a` 与 `glm-5.3` 同族，严禁跨模型合并目录或直接比绝对分差）；`glm` 轨另跑同契约单发基线 `SingleShot-Contract`（`python -m experiments.runners.baselines.singleshot_contract --chapters 7,15 --role singleshot_contract_main --out-root experiments/data/runs/glm --run-id r1-<date> --require-pinned-snapshot`）及四个消融条件（`Ours-2Stage` / `Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext`）。
- `Onestep` / `SingleShot-Contract` / `Twostage`（脚本基线）各 3 轮：`r1-<date>` … `r3-<date>`。**两章口径**：每轮两章合一、单目录——CLI 传 `--chapters 7,15`，模型轨通过 `--role` 切换并自动写 `_meta.json`；
- `Ours-*` 代理运行按 `protocols/agent-runs.md`（路线 2 双视图分源闭环）：先执行 `python -m experiments.runners.ours.prepare_ours --track <glm|deepseek>` 生成沙箱，代理会话 cwd = 沙箱运行目录、本地读写仅限该目录，外部权威源采纳项写入 `external_provenance.jsonl`，S0 切出的每段连同逐字原文写入 `source_units.jsonl`，书内关系在 `relation_meta.csv` 填齐支持它的段 ID；**`Ours-Full` ×3、核心流程粒度消融 `Ours-2Stage` ×3**、其余三模块消融（`Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext`）各 ×1；每轮在主仓库侧经 `python -m experiments.expkit.gate.runpack <sandbox_dir> --strict-ours` 校验零错误后拷入对应 `runs/<track>/<Ours-*>/` 目录冻结；
- `GraphRAG` / `LightRAG`（两个框架基线）各 1 轮（通过 `--role graphrag_index|graphrag_glm`、`lightrag_index|lightrag_glm` 切换模型轨）；`GraphRAG` 社区报告失败按受控容忍口径在成本备注与索引日志双披露。

## 5 问答作答（E3：独立抽取金标题集、六种检索条件统一第 7+15 章）

- 题集从独立于被测 `04-knowledge/tables` 的金标目录生成（`seed=7`，50/35/15/20 共 120 题；`Stage1-Dryrun` 传 `--gold-dir experiments/data/drafting/synth-draft`，`Stage2-Gold` 审定冻结后传 `--gold-dir experiments/data/gold/adjudicated` 并对 20 道无据题做原书核验；生成后运行 `python -m experiments lint-qa` 核查无硬换行或别名遗漏）：
  `python -m experiments.expkit.qa.qa_gen --gold-dir <抽取金标目录> --windows-dir experiments/data/windows --chapters 7,15 --seed 7 --out experiments/data/gold/qa/qa.jsonl`；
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

交付物重复稳定性直接复用 E1 冻结的 `Ours-Full` ×3（不再重跑 S2+S3 中间表），跨模型协议验证并入 E1 双模型主表（6.D1）；E4 仅组装并执行 **6 个第 7 章闭卷排版扰动沙箱**（`perturb`: 3 变换 × 2 变体 `p1`/`p2`），先执行 `python -m experiments.runners.e4.prepare_e4` 组装沙箱并按 `protocols/e4-runs.md` 跑完拷入 `experiments/data/runs/E4/perturb/`。
评分可一键执行 `python -m experiments e4-eval --version <synth-draft|pooled> --track glm`（先以 `runs/glm/Ours-Full/r1` 自动切出第 7 章书内实体生成扰动配对表，再产出三轮交付物稳定性与扰动不变性）：

```bash
python -m experiments e4-eval --version synth-draft --track glm
# 等价底层原子命令（`Ours-Full` 按所在模型轨取 `runs/<track>/Ours-Full`）：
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

1. 收口执行 `python -m experiments.expkit.gate.stage1 --stage Stage2-Run --full` 全绿（退出码 0；自动核验 `deepseek`/`glm` 两轨轮次齐备、`_meta.json` 存在且同系统各轮快照一致，并检查问答作答、扰动沙箱、检索索引、审计表与两章窗口）。各系统的 run 目录在这一步经 `runpack` 校验，`Ours-*` 目录自动按严格口径校验（旁路表、带原文的段表、书内对象的段落锚点、外部快照），不必再单独跑一遍 `runpack --strict-ours`；沙箱拷回前的那次强校验照旧。
2. `experiments/data/runs/` 冻结：此后任何重跑用新 `run_id`、旧目录不改。
3. 成本台账汇总：作答/检索（`runs` 下 `cost.jsonl`）、裁判（`scores` 下 `judge-cost.jsonl`）、构建（候选生成的 `data/drafting/raw/<角色>/<步>/ch<章>/cost.jsonl`、审计预裁决的 `data/drafting/drafts/<角色>/cost.jsonl`，加框架 `usage.json` 单列）三口径分列，计价货币 CNY。
