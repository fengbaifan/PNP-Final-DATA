# 测评实验实现审查（设置 / 执行 / 管理）

**审查对象**：`experiments/` 全部装置代码（15,218 行 Python）、62 个测试文件、8 个既有 run 目录、`ANALYSIS-PLAN.md`、`README.md`、`protocols/`、`reviews/2026-11-26-experiment-design-review.md`。

**审查视角**：不是设计审查（已有 11-26 那份），而是**实现审查**——文档声称已落地的东西，代码和数据里是否真的成立了。

**一句话结论**：代码工程质量高于同类项目（run 契约单一真源、多处在错误路径上主动拒评、62 个测试文件）；真正的问题不是"代码乱"，是**三层错位**：

1. **论文层与装置层之间没有可执行通路**：论文要的表（含 CI、含配对检验）在流水线里产不出来。
2. **规则层有三套并存的世界观**：`AGENTS.md` 的 S0–S7、`experiments/` 的 E1–E4、`docs/superpowers/specs/` 的三份规格，互相引用且已漂移。
3. **产物层多时代共存**：8 个 run 目录与当前代码契约不同代，而读方按新契约读时**静默降级**而不是报错。

下面按"不修会怎样"分级。

---

## S 级：不修则主表数字不可用或不可复现

### S1. 主表里最强的条件不是一个程序

**事实**
- `protocols/agent-runs.md` §执行规程 2/5/6：`Ours-*` 由「代理会话（Claude Code）」执行，产物是会话写出的 CSV，`_meta.json` 里的"会话要点"由 agent 自述。
- 同文件 §4：成本「tokens 按代理上下文用量**如实记录**，note 标 `estimated`」——即成本是 agent 自报的估算值。
- `runners/prepare_ours.py:43`：`PIN = "0908338…"`，状态注明「provisional，正式钉定以 main 打 exp-v1.0 tag 为准」——tag 尚不存在。
- `data/runs/` 下 8 个 run 目录，**0 个 `_meta.json`**。

**为什么是问题**：四条基线是 API 调用，成本来自 `usage` 字段；Ours 的成本来自 agent 自述。论文的成本表若并排放这两列，"本方法更省"这个主张的测量基础不对等。更根本的是：**主表最强的那一行无法重跑**。E4 稳定性用三轮重复来"证明"稳定，但那三轮也是三次人工会话，测的是会话间差异，不是方法稳定性。

**审稿人会问**：「请提供可运行代码与固定随机种子。」目前无法回答。

**处置方向**（三选一，必须先定）
- A. 写一个可执行的参考实现（哪怕弱于 agent 会话），主表用它；agent 会话降级为"协议可行性演示"。**唯一能过 EMNLP 的路。**
- B. 论文证据类型改为"协议 + 案例研究"，主表改用 E2 审计（人工裁决）为主。适合 Sci Rep / JCOCH。
- C. 保留现状，但把主表措辞降为"系统级比较"，并公开全部会话转录（现在没有转录）。

### S2. 统计层是空转的

**事实**：`grep` 全仓，以下函数**只被 tests 调用，评分链零引用**：
`cluster_bootstrap_counts`、`paired_cluster_bootstrap`、`bootstrap_metric_ci`、`mcnemar_exact`、`mcnemar_table`、`holm`。

而 `ANALYSIS-PLAN.md` §M14/M15 写的是「已落地」。实际产物 `data/output/scores/synth-draft/e1/rule_layer.json` 里没有任何 CI 字段；`judge_layer.score_e1` 是唯一的区间输出（`judge_layer.py:233`），且它对"双裁判均值再四舍五入"的 `k_int` 套 Wilson 公式——Wilson 的前提是 n 次独立伯努利试验，不是"两个裁判分的平均再取整"。

**为什么是问题**：37 个窗口段、系统间差 0.02–0.05 的 F1，没有 CI 就没有结论。Holm 校正没接线，意味着"按指标族校正"这句话在论文里无法兑现。

**处置方向**：新增唯一的**报告阶段**（见 B5），CI 与检验只在这一层产生，输入是 `rule_layer.json` + gold + windows，输出论文表。评分器不再承担统计。

### S3. 评测仪器随被测对象变形

三处叠加，方向一致：**输出越丰富、溯源越细的系统，越容易被判对**。

| 位置 | 机制 | 后果 |
|---|---|---|
| `expkit/eval/window_scope.py:361-389` | `has_provenance` 为真走段级溯源判归属；为假（Onestep）走"实体名是否出现在窗口文本" | 同一实体在不同系统上"是否在窗口内"的判据不同 → P 的分母不同 |
| `expkit/match/matching.py:316-347, 487-529` | 候选生成吃系统自己的 `aliases` / `mentions` / `description` | 别名/提及多的系统更容易 Tier-1 精确锁定 → tp 更高 |
| `expkit/match/matching.py:441-484` | Tier1A 跨度锚定要求 `segment_id` + 字符偏移可比 | 协议自己写明 Ours 段 ID 与金标不重合（`agent-runs.md` §16），该档对 Ours 结构性不可用 |

**为什么是问题**：这不是"公平性修辞"，是分母问题。EMNLP 审稿人对"评测函数依赖被测系统自报字段"极其敏感——它等价于让考生自己划定阅卷范围。

**处置方向**：把"是否进入评测范围"改成**只依赖金标与冻结原文的确定性规则**（窗口文本接地 + 金标别名表），完全不读系统自报的 provenance；匹配候选只用金标侧别名表 + 名称字串/向量，不读系统 meta。

### S4. "冻结一次"没有机制保证

**事实**
- `runners/twostage.py:107`：`run_dir.mkdir(parents=True, exist_ok=True)`，所有表以 `"w"` 写 → 同 `run_id` 重跑**静默覆盖**已冻结的一轮。
- `scoring/rule_layer.py:86`：`project_run_to_window(...)` 默认 `write_membership=True`（`window_scope.py:307`）→ **评分步骤往冻结的 run 目录里写文件**。同一轮用不同 `--windows` 评两次，目录内容就变了。
- 现存 8 个 run 无 `_meta.json`；`cost.jsonl` 只有 `usd`（实为 CNY），没有当前代码写的 `cny`/`currency` 键 → 现存产物与代码不同代。

**处置方向**：run 写完即生成 `MANIFEST.sha256` 并置只读；评分一律 `write_membership=False`，membership 落到 `scores/` 下；`run_id` 强制含配置指纹（见 B4）。

### S5. glm 轨曾被自家门禁锁死（2026-11-28 更正：误判，已解除）

**原判断（错误）**：`snapshot_id = "UNPINNED_ALIAS:glm-5.3"` 被门禁拒绝 → 正式矩阵无法启动；据此建议"拿到可钉版本，否则删掉 glm 轨"。

**更正**：`glm-5.3` 不是浮动别名，而是该提供方的**唯一版本代号**，没有日期后缀是正常形态。原门禁按"id 长得像不像别名"判断（要求带日期后缀的隐含标准），把可执行的矩阵判成了不可执行；`UNPINNED_ALIAS:` 前缀是实现层自造记号，本身就把判断固化成了配置事实。**这是实现者与本审查共同的误判，不是提供方限制。**

**已清理**
- 六处 `snapshot_id` 恢复为 `"glm-5.3"`；`check_models(require_pinned_snapshot=True)` 改为只拒**空值与占位标记**（`unpinned/alias/tbd/fill_freeze/placeholder/todo`），docstring 明写"不按 id 形状判断"，防复发。
- 顺带查出**同源错误**：`ours_deepseek.model` 被填成版本串 `DeepSeek-V4.1-Flash-1017`。实测 `GET https://api.deepseek.com/v1/models` 只返回 `deepseek-flash`（name=DeepSeek-V4.1-Flash）与 `deepseek-v4-pro` 两个 id，**该角色按原配置必然请求失败**——版本串只能放 `snapshot_id`，`model` 必须是对端接受的 id。已改回 `deepseek-flash`，并加不变量测试锁死"同提供方角色共用一个 API id"。
- `thinking` 按通道统一（见下），`graphrag_glm` / `lightrag_glm` / `ours_deepseek` 此前缺 `"thinking": "disabled"`，GLM 框架角色会以默认思考运行，与同轨 CLI 系统不齐，已补齐。

**仍然成立、但定性不同的两点**
1. 同一 glm 轨内确实并存两条服务路径：CLI（`onestep_glm` / `twostage_glm` / `ours_main` / `singleshot_contract_main`）与 OpenAI 兼容 API（`graphrag_glm` / `lightrag_glm`）。但 GraphRAG / LightRAG 是第三方框架，**无法包成 CLI 代理**，这不是可修的缺陷，而是必须声明的结构性差异；按用户裁定，它不影响系统间对比（同轨内各系统的通道是固定的、不随评分变化）。
2. 通道级采样与思考已可判定：CLI 通道 temperature 不可设（S6）、thinking 保持默认；API 通道 `temperature=0`、`thinking=disabled`。**论文需如实写"两种通道，各自内部设定一致"，不能写"全系统统一设定"。**

**真正待办（一条，非配置）**：本机缺 `GLM_API_KEY`，glm 轨的两条框架索引即使门禁通过仍起不来。

**处置方向**：不再建议删轨。若要压缩算力，唯二选项是（a）单轨主表，放弃跨模型稳健性；（b）全系统统一走 API，牺牲 Ours 的 agent 形态与 `SingleShot-Contract` 的交互桥设计。二者都是研究设计取舍，不是缺陷修复。

### S6. 温度是编造的（2026-11-28 核实并已修复）

**事实**：`runners/common.py:122` 硬写 `"temperature": 0.0`；`expkit/runtime/claude_cli.py:32` 明写「temperature 仍无 CLI 控制手段，收下忽略」。所有走 `claude -p` 的角色（Ours、`judge_a`、`answer_open/closed`、`draft_b`）温度不受控，而 `_meta.json` 记录 0.0。

**核实结论：确实无法设置，且比"无法设置"更彻底。** 三条证据：

1. 本机 `claude --version` = 2.1.331，`claude --help` 中 `temperature|top_p|top-k|seed` **零命中**（grep 退出码 1），即 CLI 层面不存在该开关。
2. Anthropic 官方 Messages API 迁移文档 `2026-10-21` 节「Sampling parameters are removed」逐字：

> "In `2026-10-21`, a request that sends `temperature`, `top_p`, or `top_k` returns a 400 error, even at the parameter's default value."
> "As of the latest major versions, the SDK and the CLI no longer have the three parameters."
> "Without these parameters, a request samples with their defaults, including a `temperature` of 1.0."

即协议侧已移除该参数，**带上即 400**，缺省按 **1.0** 采样（不是 0.0）。

3. 第三方 provider 实现（zeroclaw `claude_code` 模块）同样注记："The CLI does not expose a temperature parameter. Only default values are accepted."

**为什么这比"写错一个字段"严重**：0.0 是**贪婪解码**的记号，1.0 是原生分布采样。把"未设置（=1.0）"记成 0.0，等于向读者承诺了一个不存在的确定性；审稿人按 `_meta.json` 复现会预期单次可重复输出，而实际同一提示每次都可能不同。E4 的"三轮稳定"由此被误读为"装置稳定"，实为"采样 + 会话双重随机"。

**修复（本次已改）**
- `runners/common.py`：删掉硬写的 `"temperature": 0.0`，改为 `sampling_record(role_cfg)`——只记真正下发的值：OpenAI 兼容通道记 `0.0`（`llm.py` 确实把它放进 payload），`claude-cli` / `agy-cli` 记 `null`，并附 `temperature_note` 说明依据；`provider` 缺失（通道不可核对）也记 `null`，不再默认填 0.0。
- `configs/judges.json`：`"temperature": 0.0` → `null` + `temperature_note`（两名裁判都走无头 CLI）。
- `claude_cli.py` / `agy_cli.py` / `llm.py`：docstring 与行内注释改为"CLI 无此开关、不转发"，并写明 API 2026-10-21 的 400 行为。
- `tests/test_exp_runners_common.py` 新增 2 个测试锁死语义（CLI→`None`、API→`0.0`、无 provider→`None`）；`tests/test_exp_models_cfg.py` 断言同步改 `is None`。全量 723 passed。

**仍需上位处理的判断**：`temperature` 不再是可调的"控制变量"，这直接影响论文写法——**不能声称"温度统一设为 0"**。正确表述是"基线经 OpenAI 兼容端点固定 `temperature=0`；Ours 与裁判经 CLI 通道，该通道不暴露采样参数（Anthropic 侧 API 已移除，带参即 400），实际取服务端默认"——并且要注明本仓 `claude-cli` 角色实际经第三方代理执行 GLM，**该代理的默认采样值未经核实**，只能声明"未设置"，不能声明具体值。若要求全系统采样一致，只能把 Ours 改回 API 通道，或全系统都放弃温度控制——这是研究设计选择，不是代码问题。

---

## A 级：主表数字有系统性偏差，可降级但必须处理

### A1. 类型错误被双向豁免，P/R 分母被动缩小
`expkit/analysis/metrics.py:18-19`：`fp = |sys| - tp - type_errors`、`fn = |gold| - tp - type_errors`。类型不符的匹配**既不算 tp，也不算 fp/fn**，从 P 和 R 的分母里同时消失。注释称"保守口径"，方向恰好相反。
后果：声明空 `type` 的系统（Onestep / Twostage 的幽灵实体 `type=""`）在 strict P/R 上不吃任何惩罚。可被读成"留空类型是最优策略"。
**改**：按 MUC 惯例计 1 FP + 1 FN；或保留现口径但同报一列把 `type_errors` 计入 fp/fn 的敏感性。

### A2. 端点对 precision 的分母是"关系条数"，测的是拆边粒度
`metrics.py:122`：`p = tp / len(sys_rels)`。同一对实体挂 3 条谓词（Ours 有 qualifiers 与多谓词），只有 1 条能消费金标对，其余 2 条计 FP；只出 1 条的系统全对。这测的是"关系拆得细不细"，不是"抽得准不准"。
**改**：precision 分母改为**系统去重端点对数**；"每对平均边数"移入结构属性栏。

### A3. 三元组 recall 的分母悄悄少算
`metrics.py:201-209`：端点未对齐的计入 `unmapped_n`，但 `(端点对, 谓词)` 重复的被 `continue` 掉，既不进 `aligned_gold_triplets_n` 也不进 `unmapped_n` → `gold_n = aligned + unmapped` 小于 `len(gold_rels)`。量小（258→255），但恒等式一核就露。
**改**：`gold_n = len(gold_rels)`，另报 `merged`。

### A4. E3 上下文预算不对齐（可能是 E3 结论的主因）
`runners/qa_answer.py:154-162`：BookRAG/KB = embed top20 → rerank top5；GraphRAG/LightRAG = 框架原生上下文**一整个字符串**（可数千 token）。且 KB 的 item 是卡片摘要，BookRAG 是原文块——"表示"与"预算"双混杂。
**改**：每个条件报平均上下文 token 数；加一个 token 预算对齐的对照，或至少做 top-k 敏感性（k=5/10/20）。

### A5. E3 题集的具体缺陷（已逐条核对 `data/gold/qa/qa.jsonl`）

| 缺陷 | 量化 | 后果 |
|---|---|---|
| 单跳题 1-to-many | 50 道中 **7 道（14%）** 的金标关系存在其它同样正确的答案 | 答对另一种，判错 |
| 多跳题中间点不唯一 | 35 道中 **11 道（31%）** | 金标本身有歧义 |
| OCR 换行进入题面/别名 | **12/120** 道（如 `"Mattia\nPreti"`），而 `qa.py:25 normalize_answer` 不折叠内部空白 | 模型正常写 `Mattia Preti` → 判错 |
| 冠词/全大写/描述性别名 | **22/120** 道（`the Bentivoglio`、`the Italian architect`、`ANGELO QUERINI`） | 答 `Bentivoglio` → 判错 |
| 无据题退化 | 如「`Algarotti's own pictures` 与 `Charles I's pictures` 之间有何交往」——两个作品集合问"交往" | 模型合理作答被判幻觉；且"书中无据"≠"无据"，世界知识正确作答被记失败 |

**改**：出题后加一道自动 lint（多答案组 / 空白折叠 / 冠词剥离 / 端点类型约束 / 退化谓词），unsupported 的失败拆成"拒答 / 用书外知识作答 / 编造"三态。

### A6. 事实保留的裁判口径产生非法取值
`scoring/fact_retention.py:399`：dispute 仅在 `gap > 0.5` 或 `{0,1}` 时记。于是 **0 与 0.5 被平均成 0.25**——这个值不在 0/0.5/1 刻度上，且没有任何记录。`fact_retention.py:503`：`cache_reused_calls` 是全局计数，却写进每个系统的分块（per-system 字段装全局值）。
**改**：dispute 判据改为"任何不相等"，或改用加权 kappa / ICC 报一致性；per-system 计数单独算。

### A7. E2 的"分层加权无偏估计"当前没生效
`data/audit/_meta.json` 只有 `seed` 与 `layers`，**没有 `strata_population`** → `audit_score.py:55` 的 `if strata_cols and strata_pop` 为假 → 加权估计与 orphan 校验都不执行，报告里那一列永远是 `—`，**且不报错**。
即使补上，覆盖不全的层会被静默剔除并重新归一（只校验"样例行不在母体"，不校验"母体层无样本"）。
**改**：缺 `strata_population` 直接 fail；报 coverage（有样本层数/总层数、覆盖母体占比）；<100% 拒绝出加权数。

---

## B 级：执行与管理，决定三个月后还能不能重建这张表

### B1. 没有断点续跑
`runners/twostage.py:156-219` 逐块串行，失败即整轮重跑。项目自己已记录过一次事故：「r2 第 43 块关系空响应击穿整轮（约 2.5 小时成本随进程丢失）」，当时的修复只是"重试一次 + 成本即时落盘"，没有 checkpoint。
**改**：内容寻址缓存，key = `sha256(prompt_template + rendered_input + model_snapshot + role)`，命中即复用；失败块可单独重试；run 目录按块增量落盘。

### B2. 同一布局错误，三个评分器三种失败模式
双模型布局 `--out-root experiments/data/runs/deepseek` 会产生 `runs/deepseek/Onestep/r1/`——比评分器期望的层级深一层：

| 入口 | 行为 |
|---|---|
| `rule_layer.score_run` | `RunBundleError` 抛错（正确） |
| `judge_layer.score_e1:182-186` | 静默跳过，写出 `note="evidence N/A"` 的 CSV（**错误**） |
| `fact_retention.main:636-659` | 静默产出空 summary 并打印 "summary written"（**错误**） |

**改**：统一一个 `--runs` 解析器，输出显式 `(track, system, run)` 三元组，解析失败即 fail。

### B3. 门禁只查文件存在性
`expkit/gate/stage1.py:44-58` 只确认 `r{i}` 目录存在 + `runpack` 通过。不校验多轮是否同源（commit / 模型快照 / 提示词哈希），不校验轮次唯一。任意年代的产物都能通过"Stage1-Run 完备"。

### B4. 计划未冻结，但数据已产生，且口径改过两轮
`ANALYSIS-PLAN.md:3` 状态仍是 **DRAFT**；而 `data/runs/` 已有 8 个 run、`scores/` 已有 synth-draft 结果，2026-11-27 又改了关系口径与边界统计。审稿人视角这就是 metric shopping 的入口。
**改**：立刻冻结 v1.0（保留 DRAFT 快照），并写一份**指标变更时间线**，逐条注明"改动时是否已看到该指标的数值"。这是唯一能防守的写法。

### B5. 报告层缺位（这是"混乱感"的最大来源）
`expkit/analysis/reportgen.py:10` 的 `render_summary` 把整个 block 用 `{val}` 印进 markdown——嵌套 dict 直接变成单引号 Python repr。实体表没有专门表格（只有关系轨 `relations_d2.md` 是像样的）。论文表只能手工从 JSON 抄。
**四个评分器 → 四个互不相干的出口**（`rule_layer.json` / `fact-retention-summary.json` / `qa_rule summary.json` / `audit_summary.json`），**没有一个出口是论文表**。

### B6. 文档四套入口 + 两套阶段编号
`AGENTS.md`（S0–S7）→ `.agents/pipeline.md` → `experiments/README.md`（E1–E4 / Stage1/Stage2）→ `docs/superpowers/specs/`（3 份）→ `experiments/AGENTS.md`（9 行守则）。`S` 编号指被评系统内部阶段，`E` 编号指评测实验，两套都用"阶段"称呼，新人必然混淆。

### B7. 成本字段 `usd` 存的是人民币
`llm.py:106-115`：`"usd": amt, "cny": amt`；`cost.py:6` 的 `NUM` 里没有 `cny`，`cny` 只是 `usd` 的拷贝。复现包公开后会被按美元解读。

---

## 重构顺序（按"是否影响分母与对照组"排，而不是按代码整洁度）

| 步 | 动作 | 产出 | 为什么这个顺序 |
|---|---|---|---|
| 0 | 画一张数据流现状图，标出所有出口 | 一张图 | 现在有 4 个出口、没有一个通向论文表；看不清这点，后面每一步都在加层 |
| 1 | 立 `experiments/runs.yaml`：系统 × 模型 × 轮次 × 配置指纹 | 一份实验定义，所有命令由它生成 | 解决 S4/B3/B4（S5 已于 2026-11-28 解除） |
| 2 | 修 S3：评测范围与匹配改成"仪器与被测无关" | 新的 `window_scope` + `matching` 入口 | 改分母，必须在跑正式矩阵前 |
| 3 | 加 `report` 阶段 + 统计（S2/A1–A3） | 论文表 CSV+MD，带 CI 与配对检验 | 让"数字"第一次有唯一来源 |
| 4 | 题集 lint + 度量恒等式（A5/A7） | 题集与审计表可自检 | 便宜、收益直接 |
| 5 | 决定 Ours 的证据类型（S1） | 论文的证据结构 | 唯一需要研究判断而非工程的事，但决定投哪本刊 |

**关于投稿的现实判断**：以当前证据结构（单本书两章便利样本、主系统不可执行、统计未接线），投 EMNLP 主会风险很高——它要的是可复现系统 + 有推断力的评测。Sci Rep / JCOCH 更现实，且这套"窗口内穷尽标注 + 分层审计 + 双源裁剪"的**评测装置本身**就足以作为方法贡献单独成文。

---

## 必须保留的判断

这份代码不是"乱写的"。`run_bundle` 把十个契约文件、外部定义、快照背书、段级溯源四条事实收敛到一处；`window_scope` / `rule_layer` / `match_table` 在缺配对、缺溯源、cost 的 system 与目录不一致时都主动拒评而不是静默算 0。这些是很多成熟项目都没有的。

**混乱感来自层次增殖，不是来自质量**：每发现一个方法论问题就加一层（Layer / Track / 阶段 / 消融 / 池化 / 扰动），但缺少一个"只保留能进论文的东西"的收敛动作。你现在的处境是：装置比论文需要的更复杂，而论文需要的那一步（统计与报告）恰好没做。
