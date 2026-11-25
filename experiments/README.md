# 实验装置（experiments 分支）

依据 spec：`docs/superpowers/specs/2026-10-30-kb-evaluation-design.md`。
本目录为论文实验工件：`expkit/` 共享库，`scoring/` 评分层（6 个 CLI 入口 + 两件仅评分层使用的库件：
judges.py 的 DeepEval 适配器与 judge_metrics.py 的自定义指标类），`configs/` 冻结配置，
`experiments/data/gold/` 金标（qa/ 题集与 v1.0/ 审定答案键——**金标 = 直接给出标准答案的答案键**），
`experiments/data/drafting/` 金标草稿审定链（链上产物都
不是金标），`experiments/data/audit/` E2 审计抽样表（从系统输出
抽样判对错，非金标），`experiments/data/runs/` 系统输出（冻结一次），
`experiments/data/output/scores/<version>/` 评分输出，
`experiments/data/output/reports/` 论文表图（以上数据产物统一住
`data/`，data/ 之外是装置）。规则层测试：`pytest tests/test_exp_*.py`。

expkit 九个功能子包：runtime（LLM 调用与计费）、freeze（输入冻结）、
audit（审计抽样表）、synth（草稿审定链）、match（端点匹配与答案键适配）、
qa（题集与检索索引）、analysis（指标与统计）、stability（E4 扰动）、
gate（运行包校验与 0b/0c 门槛）；每包一句平常话的导览见
`expkit/__init__.py`。

## 总览（先读这节）

**两阶段执行**（spec §1–§2）：Phase 0 全量真实运行——系统输出与金标解耦，
`experiments/data/runs/` 只冻结一次；用双模型合成草稿 v0 跑通全评分链（0b 运行、0c 评分空跑，
**数字不进论文**）→ Phase 1 人工审定金标 v1.0（分歧优先、不读系统输出）后
**仅重跑评分层**出论文数字。人工触点最小集见 spec §1。

**实验矩阵**：

| 实验 | 内容 | 载体 |
|---|---|---|
| E1 | 构建方法对照+消融：B0/B1/B2/B3 四基线 + S-Full 与三消融（S-S3/S-NoEvidence/S-ContextRules），第 7+15 章冻结输入 | `runners/b0–b3` + `protocols/agent-runs.md` |
| E2 | 建成 KB 审计五层样本（entities/statements/relations/decisions/fields）分层抽样人工审计（LLM 裁决草稿辅助） | `expkit/audit` + `experiments/data/audit/` |
| E3 | 下游 QA：同一题集（单跳50/多跳35/限定15/无据20）在 C1–C6 六条件下配对比较 | `expkit/qa` + `runners/qa_answer` |
| E4 | 稳定性：重复重跑 ×3、中性扰动、跨模型复制；**稳定≠正确** | `expkit/stability` + `scoring/stability` + `protocols/e4-runs.md` |

**人工裁决支柱 → 测评结果**：人工只动手三处（评价依据），论文数字全部由
评分层对系统产出算出（测评结果）——

| 支柱（人工） | 产物 | 支撑的数字 |
|---|---|---|
| ① 抽取标注答案：原文窗口穷尽标注后审定 | `data/gold/v1.0` | E1 六系统 P/R/F1、证据支持率等 |
| ② 问答标准答案：120 题参考答案 | `data/gold/qa` | E3 六条件正确率、忠实度、拒答率等 |
| ③ 抽取结果直接判断：1,250 行审计终审 | `data/audit/` 裁决列 | E2 全书库查准率（裁决完即得，不经评分层） |

E4 稳定性不依赖任何答案（稳定≠正确），独立第四组。另有零头触点：裁判
校准 ~50 题（人机一致率门槛 0.85）与几个小裁决队列（草稿分歧、匹配歧义、
裁判分歧），全量清单见 spec §1「人工触点最小集」。

**文档地图**（要什么信息看哪里）：

| 要什么 | 看哪 |
|---|---|
| 2026-11-24 Schema v3 + v12 单向规范词表 + 双轨公平评测增补规格 | `docs/superpowers/specs/2026-11-24-schema-v3-and-eval-redesign.md` |
| 设计、两阶段架构、完整性红线、决策记录 | `docs/superpowers/specs/2026-10-30-kb-evaluation-design.md` |
| 指标族与分母口径（真实运行前冻结） | `ANALYSIS-PLAN.md` |
| 真实执行步骤（模型切换后启动） | `runners/RUNBOOK-0b.md` / `runners/RUNBOOK-0c.md` |
| S 系代理运行与 E4 轮次协议 | `protocols/agent-runs.md` / `protocols/e4-runs.md` |
| 命令用法 | 本文件「用法」节 |
| 四批实施过程与终审记录 | `docs/superpowers/plans/` 四份计划 |
| 真实 API 冒烟记录 | `runners/smoke*.md` |

文档分工（目录语义）：`runners/` 里的 RUNBOOK 与冒烟记录是**给人看的**操作
手册与核验记录——跑系统要看的一切都在 runners/；`protocols/` 是**给代理会话的**
执行规程（S 系沙箱运行、E4 轮次）。

## 术语表（表达必要但不通用的代号，首次使用处亦有随文解释）

| 代号 | 一句话解释 |
|---|---|
| 0b / 0c | 两阶段执行的前后半：0b=切终评模型后真实跑全部被评系统、输出冻结进 experiments/data/runs/；0c=用合成草稿 v0 把评分链空跑一遍验证装置（数字不进论文） |
| 1a / 1b | 1a=人工审定金标（分歧优先、不读系统输出）→ 冻结 experiments/data/gold/v1.0；1b=审定后仅重跑金标依赖的评分层 |
| v0 / v1.0 | 合成草稿 v0（双模型一致项草稿，**非金标**，0c 空跑专用） / 人工审定的正式金标（论文数字唯一来源） |
| entities / statements / relations / decisions / fields | 审计五层样本层名：实体（提及）、断言、关系、对齐决定、字段 |
| E1–E4 | 四组实验：E1 构建方法对照+消融、E2 建成 KB 审计、E3 下游问答、E4 稳定性 |
| C1–C6 | 问答实验六种检索条件：闭卷 / 书 / KB / 书+KB / GraphRAG / LightRAG |
| merged-* / disputes-* | 双模型草稿比对产物：一致项（=合成草稿 v0 分母） / 分歧优先队列（人工先看） |
| draft_a / draft_b | 合成草稿两侧角色名（2026-11-21 起方法异构：draft_a 单发 API、draft_b 本机 claude -p 零工具无头〔模型 glm-5.3〕；draft_a 仍走 models.json roles 切换） |
| judge_a / judge_b | 评分裁判双模型角色名 |
| exp-v1.0 | main 上钉住全书知识表快照的 git tag（实验输入冻结基线） |
| LLM as a judge（LLM 裁判） | 用模型对产出做判定：审计行裁决草稿（fill_audit）与 E3 问答裁判（judge_a/b）两处用法；头条结论仍须人工裁决，或以校准题集报 judge–人一致率（门槛 0.85）作辅助 |

**当前状态**（2026-11-22，随里程碑更新）：draft_b claude -p 通道实跑定版
（thinking 保留 + 上限 128k + 超时 2400s + 树杀，依据见「用法」节草稿
审定链注记及 spec §13）；**extract 全量 37/37 段完成**（¥35.62、37 次调用
零重试、六类校验零非法、span 越界 62 处披露），draft_b 侧金标草稿就绪
（1,405 mentions / 1,091 statements，canonical 落 data/drafting/drafts/
draft_b/）；待 draft_a 侧与 diff。
此前 2026-11-21：draft_b 执行通道改本机 claude -p
（Claude Code 无头零工具，模型 glm-5.3；与 draft_a 单发 API 构成方法异构
双草稿，依据与约束见「用法」节草稿审定链注记及 spec §13 决策记录）。
此前 2026-11-20：四批装置全部就绪；**同日完成
窗口标注 schema v2**（两层 + 关系派生视图，三子智能体评审 + 三轮试点
定稿，见下节；装置测试 226 passed + 1 skipped（真实 API 回归默认跳过））。
此前：2026-11-19 术语收窄与目录重构（217 passed：金标仅指 data/gold/
下答案键，审计抽样表迁 data/audit/、草稿链迁 data/drafting/、层码 G-*
改全词、模型角色 gold_synth_a/b 改 draft_a/draft_b）；models.json 12
角色：10 个 chat 角色（基线/
裁判/作答/草稿/跨模型）全 deepseek 占位，
embed/rerank 为本机 bge（免计费）。S 系沙箱执行机制就绪（`runners/prepare_srun`，
钉定 commit provisional 待 exp-v1.0 tag，见 `protocols/agent-runs.md`
「沙箱执行环境」节）。
**下一步（用户驱动）**：切换 models.json 为终评矩阵 → main 打 `exp-v1.0` tag +
`cli_freeze` 复验 → 按 RUNBOOK-0b 真实执行（runs 一次冻结）→ RUNBOOK-0c。
（2026-11-20 两项已裁决并实现：①"extract.md 注入九类类型词表"=注入；
②**窗口标注 schema v2**——经三子智能体独立评审（方法论/红队/代码库实测）
与三轮真实试点（密集段，累计 ≈¥2.4）定稿，详见「用法」节草稿审定链注记。）

## 2026-11-24 架构升级：v12 单向规范关系词表 + 窗口标注 Schema v3 + 双轨公平评测

详见权威增补规格 `docs/superpowers/specs/2026-11-24-schema-v3-and-eval-redesign.md`：

- **生产输出契约 v12（单向规范存储 + 双向视图投影）**：存储态受控谓词由 98 压缩为 **59 个单向规范谓词**（39 个展示反向名转入 `inverse_display_only`，仅在卡片与可读视图按需投影）；`located_at` 按端点类型确定性分流至 `active_at / located_in / housed_at`（作品→地点泛空间保底留 `located_at`）；`book-statements.jsonl` 显式拆分 `statement_kind ∈ {relational, attribute, generalization}`，`relations.csv` 增补认识论列 `polarity / modality / attribution`；导出包新增剥离 UI 列宽布局字段的 `entity-attributes.jsonl`。
- **金标标注 Schema v3（原文引文优先 + 确定性字符偏移 + 并集审定 + 跨段聚类）**：LLM 仅输出精确原文子串 `surface / quote` 与同段第几次出现 `occurrence`，由 `expkit/synth/grounding.py` 100% 确定性反算 `[start_char, end_char]`（已将 `draft_b` 既有 37 段草稿零成本抢救接地 99.15% mentions / 94.41% statements）；`diff.py` 改为同段字符跨度 IoU 一对一配对并生成并集审定表 `review-windows-*.csv` 与跨段聚类草稿 `cluster-draft.csv`；运行后经 `expkit/synth/blind_pool.py` 做剥离系统标签的单盲池化补漏产 `gold/v1.1`。
- **公平可复现评测流水线**：
  1. **窗口子图确定性裁剪（`expkit/eval/window_scope.py`）**：保留两整章冻结运行不变，按块/段溯源旁路表（`entity_meta.csv / relation_meta.csv / source_units.jsonl`；B2/B3 已由 `.work/` parquet/json 零成本离线重投影）切出 37 段窗口子图再计精确率与 F1；
  2. **可扩展三级漏斗对齐（`expkit/match/matching.py::match_entities_funnel`）**：Tier 1 跨度/唯一名称精确锁定 → Tier 2 字符 3-gram + 词项 + 可选向量 Top-K 召回 → Tier 3 注入描述与一度邻接上下文分批消歧，消除 200 实体上限瓶颈；
  3. **双轨评分**：**Track A（结构化图质量，`scoring/rule_layer.py`）** 同报严格/免类型实体 F1、对称谓词与框架无向边友好的严格/宽松关系 F1 及范围/认识论限定分维准确率；**Track B（架构中立事实保留率，`scoring/fact_retention.py`）** 基于系统窗口 1-hop 子图评估原子事实保留率与否定/情态/归因认识论保真度。

## 2026-11-20 窗口标注 schema v2（历史基线，已被上方 Schema v3 演进覆盖）

- **两层标注**：mentions + 结构化 statements；**独立 relations 标注层取消**
  ——其全部信息或可由 statements+mentions 推导、或属审定产物，保留只会
  同一事实标两遍、分歧双计。
- **statements 有主体**：{text, subj, obj, pred, pred_free, qualifiers, span}；
  subj 必须特定实体/概念（组引用）；内容 =【与另一实体的关系】（obj=组引用）
  或【既定属性】（obj=明确属性值）；纯品质/技艺评价、修辞描绘、无实体主语
  叙述不提取（即使谓语形式陈述）；语法位置无关——定语内离散事实照提。
- **谓词标注期受控**：pred ∈ 受控 98 表 ∪ unmapped（属性断言与无相容项
  关系走 unmapped + pred_free，不硬塞）；mention type ∈ 九类 ∪ other；
  代词不列 mention；qualifiers 自由键按需填、无则省略；一句话多属性/
  多关系/多端点拆多条。
- **关系金标 = 派生视图**（`synth/deriver`，0b 装置组件）：subj/obj 均组
  引用的主张派生为边、限定随行；属性/端点无效/unmapped 全计数披露
  （derive-meta.json，链接损耗率出处）；方向不在此层（1a 审定）。
  口径（ANALYSIS-PLAN）：E1 关系 recall 是断言 recall × 端点链接率的
  派生视图，论文如实声明；断言层含属性主张，S 系 "authorial
  generalization" 类评价主张按目标本体计为超范围。
- **回归测试集**：三轮试点 18 判定案例固化于
  `tests/fixtures/extract-regression-cases.json`；提示词/准则改动后设
  `EXTRACT_REGRESSION_API=1` 复跑真实 API 回归（≈¥0.35/次，默认跳过）。
- 原待裁决"E1 关系限定正确率接线"随 v2 自然解决：派生边 qualifiers 随行
  继承，评分侧接线在 0c 编排时落。

## 用法

装置级命令：

```bash
python -m experiments.expkit.freeze.cli_freeze            # 冻结输入 manifest（真实运行前一次）
python -m experiments.scoring.rule_layer --runs experiments/data/runs \
    --gold experiments/data/gold/<v>
    --out experiments/data/output/scores/<v> [--sources <dir>]
pytest tests/test_exp_*.py -v                       # 装置测试
```

基线运行器（E1 的 B0/B1 脚本化、B2/B3 框架；均从仓库根运行，密钥自动装载）：

```bash
python -m experiments.runners.b0_naive    --chapter 7 --run-id r1            # 朴素一次成型基线
python -m experiments.runners.b1_twostage --chapter 7 --run-id r1 [--chunk-chars 10000]
python -m experiments.runners.b2_graphrag --chapter 7 --run-id r1 [--workdir <dir>]
python -m experiments.runners.b3_lightrag --chapter 7 --run-id r1 [--workdir <dir>]
```

- 通用参数：`--chapter` 章号、`--run-id` 运行标识（缺省 r1）、`--out-root` runs 根
  （缺省 `experiments/data/runs`，产物布局 `<out-root>/<B*>/<run_id>/`，`system` 字段=目录名）。
- **E1 真实运行的两章口径（2026-11-19 用户裁决，B0–B3 各轮同守）**：每轮
  两章合一、单目录 `<B*>/r<N>-<date>/`——经 `run()` 传入两章拼接文本
  （`load_chapter_text(7) + "\n\n" + load_chapter_text(15)`），与 S 系
  "一轮一目录覆盖两章"、gate/测试夹具的每轮一目录一致；CLI 的
  `--chapter` 单章用法只用于冒烟/排查，不用于 E1 真实运行（同 run_id
  二次调用会整目录覆写，评分层按两章全量金标给每个 run 目录打分，
  分章目录会系统性减半 B 系召回）。
- B2/B3 的 `--workdir` 缺省 `experiments/.work/b{2,3}/<run_id>`（gitignored，框架索引
  大产物不入库；复用时自动清 metrics/output/logs、保留 LLM 缓存）。
- B2 受控容忍口径：DeepSeek 端点不支持 json_schema response_format，社区报告链失败
  且 finalize_graph 产物完整时按产物边界继续并在 cost note 与 index.log 双披露
  （详见 `runners/smoke.md` 修复记录节）。
- **B2/B3 实体类型词表对齐（2026-11-20 用户裁决，spec §5.2）**：两框架索引注入
  与 B1 同源的九类纯标签，直接替换框架默认词表（B2 替换 graphrag 默认 4 类、
  B3 整体替换内置 11 类指导）——对比实验目标一致，排除词汇 handicap；只传标签
  不传边界规则（规则属 S 系处理变量），few-shot 等其余框架行为原生。标签单一
  来源 `runners/common.py` 的 `ENTITY_TYPE_LABELS`；评分侧 B2 免类型/B3 透传
  口径不变。
- LLM 辅助匹配（`expkit/match/matching.py`）无 CLI，按 `protocols/agent-runs.md`
  协议驱动（含重复端点对扫描与阶段→产物投影）；真实 API 冒烟记录见
  `runners/smoke.md`。
- **S 系（S-Full 与三消融）无 CLI——被评系统就是 S0–S7 语义流水线本身**：
  执行环境用 `prepare_srun` 生成自包含沙箱（白名单只含两章冻结原文与规则快照，
  裁剪 diff 与取材 commit 随沙箱留痕，详见 `protocols/agent-runs.md`
  「沙箱执行环境」节）：

  ```bash
  python -m experiments.runners.prepare_srun   # 四条件各生成 r1-<今日>；重跑指定 <S-名> <新run_id>
  ```

  随后由代理会话（Claude Code 执行 `glm-5.3`，对应 `models.json` 的 `s_main`；2026-11-24 用户裁决；cwd = 沙箱运行目录，
  读取权限仅限该目录）按 `protocols/agent-runs.md` 执行——复验冻结输入 →
  按 .agents/skills 冻结版本完成第 7/15 章语义工作（消融差异见协议第 2 条）→
  产物写沙箱运行目录根（布局同 `experiments/data/runs/<S-名>/<run_id>/`，即
  B 系布局，实体 id 用 KU 路径，成本为代理上下文用量估算、note 标 estimated）→
  主仓库侧 `runpack.validate`（Python API，无 CLI）通过后拷入正式
  `experiments/data/runs/` 冻结，重跑用新 run_id（`r<N>-<yyyymmdd>`）；
  会话要点与消融差异写 `_meta.json`。轮次按 RUNBOOK-0b §4：S-Full ×3、三消融各 ×1。

QA 题集与 C1–C6 作答（计划 3；题集生成需要 04-knowledge/tables）：

```bash
python -m experiments.expkit.qa.qa_gen --tables 04-knowledge/tables \
    --out experiments/data/gold/qa/qa.jsonl --seed 7 \
    [--n-single 50 --n-multi 35 --n-qualifier 15 --n-unsupported 20]
python -m experiments.expkit.qa.retrieval --mode book --inputs 02-sources/02-Markdown \
    --out experiments/.work/index/book.npz        # C2/C4 书索引（全书）
python -m experiments.expkit.qa.retrieval --mode kb --inputs 04-knowledge/tables \
    --out experiments/.work/index/kb.npz          # C3/C4 KB 事实索引
python -m experiments.runners.qa_answer \
    --qa experiments/data/gold/qa/qa.jsonl --condition C3 \
    --answer-role answer_closed --kb-index experiments/.work/index/kb.npz \
    [--run-id r1] [--out-root experiments/data/runs/qa]
```

- 条件参数：C1 无检索参数；C2 `--book-index`；C3 `--kb-index`；C4 两者；
  C5 `--b2-index-dir`（指向**含 entities.parquet 的 GraphRAG output 目录**，
  即 `<workdir>/output`）；C6 `--b3-workdir`（LightRAG 工作目录）。
- 作答角色：C1 用 `answer_closed`，C2–C6 用 `answer_open`（models.json 角色名）。
- reranker（本机 vLLM bge-reranker `:8001`）：C2/C4 检索 embed top-20 → rerank
  top-5；服务不可用自动降级 embed 序并在 contexts meta 与产物显式披露
  （`rerank: "skipped(…)"`），不静默。

评分层（规则 + 裁判 + 校准）：

```bash
python -m experiments.scoring.qa_rule --answers <run>/answers.csv \
    --contexts <run>/contexts.jsonl --qa experiments/data/gold/qa/qa.jsonl \
    --out experiments/data/output/scores/<v>/rule/<COND>
python -m experiments.scoring.judge_layer --answers <run>/answers.csv \
    --qa experiments/data/gold/qa/qa.jsonl \
    --out experiments/data/output/scores/<v>/e3/judge [--judges judge_a,judge_b]
python -m experiments.scoring.judge_calibration \
    --set tests/fixtures/calibration-set-example.jsonl \
    --judges judge_a --out experiments/data/output/scores/<v>/calibration
```

- E3 产物：`judgements.jsonl / disputes.csv / summary.json / judge-cost.jsonl`
  （裁判成本独立于作答成本，论文成本表分开报）。E1 证据支持率与 B2/B3 自由
  谓词映射经 `judge_layer.score_e1 / map_predicates`（Python 入口，0c 编排调用）。
- 模型角色绑定（2026-11-24 终评切换）：`answer_open` / `answer_closed` 经本机 `claude -p`（`runtime/claude_cli.py`）执行 `glm-5.3`；双裁判异源定为 `judge_a` 经本机 `claude -p` 执行 `glm-5.4`、`judge_b` 经本机 Antigravity CLI（`agy -p`，`runtime/agy_cli.py`）执行 `gemini-4-hydrogen`；`configs/models.json` 的 `roles` 仍为**唯一切换点**，代码无硬编码模型名。
- 真实 API 冒烟记录见 `runners/smoke-qa.md`（裁判/检索/作答/C5/C6/校准全链，
  总花费 ≈¥0.05）。

E4 稳定性 + 合成草稿 + Phase 0b/0c 装置（计划 4；除 preannotate 外全部离线可测）：

```bash
python -m experiments.scoring.stability --runs experiments/data/runs/E4 \
    --out experiments/data/output/scores/v0/e4 \
    [--groups "repeat/*,crossmodel/*"]   # 四集 Jaccard + 成本波动（稳定≠正确）
# 草稿审定链（RUNBOOK-0b 第 2 步逐条执行；除 2a/2b 外均离线）：
python -m experiments.expkit.synth.cli_synth windows \
    --tables 04-knowledge/tables --coverage 04-knowledge/tables/s2-coverage.csv \
    --chapters 7,15 --n-segments 20,17 \
    --out experiments/data/drafting/windows   # 1) 抄各章开头连续已复核段原文
                                        #    （第 15 章整章仅 17 个已复核段，取全量）
python -m experiments.expkit.synth.cli_synth extract \
    --windows experiments/data/drafting/windows --chapters 7,15 \
    --out experiments/data/drafting/drafts   # 2a) 双模型各穷尽抽取窗口一遍（金标推进）
python -m experiments.expkit.synth.cli_synth preannotate \
    --audit experiments/data/audit --out experiments/data/drafting/drafts
                                        # 2b) 审计表预裁决（E2 轨道，可后补）
python -m experiments.expkit.synth.cli_synth diff \
    --drafts experiments/data/drafting/drafts --chapters 7,15 \
    --out experiments/data/drafting/synth                       # 3) 比对：一致/分歧分堆
python -m experiments.expkit.synth.cli_synth derive \
    --dir experiments/data/drafting/drafts/draft_a/windows-ch7 \
    --out experiments/data/drafting/synth/derived-rel-a-ch7.csv # 3b) 关系视图派生（schema v2）
python -m experiments.expkit.synth.cli_synth calibration \
    --merged experiments/data/drafting/synth --qa experiments/data/gold/qa/qa.jsonl \
    --out experiments/data/drafting/synth/calibration-set.jsonl  # 4) 挑 50 道校准题
python -m experiments.expkit.gate.phase0 --phase 0b \
    --runs experiments/data/runs --scores experiments/data/output/scores \
    --indexes .work/index --audit experiments/data/audit \
    --drafting experiments/data/drafting      # 0b/0c 门槛（不全绿退出码非 0）
```

- 扰动文本：`expkit/stability/perturb.py`（reflow/headers/footnotes ×v1/v2，确定性、
  语义保持由测试约束）；E4 轮次产物布局见 `protocols/e4-runs.md`。
- 草稿审定链 = AI 先写答案草稿、人工后审定：两条调模型命令以 draft_a/b
  两角色各跑一遍（成本行 system="synth"，落 experiments/data/drafting/
  drafts/<role>/）——2a `extract`（`extract_windows` 逐段穷尽抽取，金标
  推进）、2b `preannotate`（`fill_audit` 逐行填审计抽样表裁决草稿，E2
  轨道可后补；2026-11-21 拆分，原单命令捆绑属过度耦合）。两角色
  为方法异构（2026-11-21 用户决定）：draft_a 单发 API（deepseek），
  draft_b 经 `expkit/runtime/claude_cli.py` 走本机 claude -p（--bare
  零工具无头 agent，模型 glm-5.3，认证走本机 claude 用户配置；提示词
  单轮原样、重试反馈摊平转录，终验与输出契约与 draft_a 完全相同）；
  其计价 ¥/1M in/out=8/28（2026-11-21 补入 models.json，货币口径同全表 CNY）。
  **2026-11-22 通道定版（用户裁决 thinking 保持开启——agent 方式需要；
  不换模型、不回归单发 API）**：实测 glm-5.3 经此通道思考不可省
  （MAX_THINKING_TOKENS=0 被代理层忽略；CLAUDE_CODE_EXTRA_BODY 直塞请求
  体可关但不用），大段思考需求 6–12 万 tokens。配套三修复入 claude_cli.py
  与 models.json draft_b 角色：cli_env 抬 CLAUDE_CODE_MAX_OUTPUT_TOKENS=
  128000（官方对认不出的模型默认 32000、上限 128000，不抬必截断）、
  cli_timeout_s=2400（思考保留下单段生成 10–25 分钟）、超时树杀
  （Windows 垫片链 python→cmd.exe→claude.exe 下 subprocess.run 超时只杀
  cmd.exe、claude.exe 残留持管道致排空永久悬挂，改 Popen + taskkill /T）。
  thinking 开启下 extract 全量 37 段预算量级 ¥50–70（关思考对照 ~¥6，
  已裁决接受）。
  动机：一致项免人工直进 v0 分母，方法异构降低两侧同错的相关风险。
  **extract 窗口抽取 = schema v2 两层**（2026-11-20 定稿，全貌与依据见上方
  「窗口标注 schema v2」节）：mentions + 结构化 statements（subj 必须特定
  实体、关系 obj=组引用/属性 obj=明确属性值、pred 受控 98 表∪unmapped、
  qualifiers 自由键按需、代词不列 mention、一句多主张拆多条、评价/描绘/
  无实体主语不提取）；九类词表单一来源 `expkit/entity_types.py`（B2/B3 经
  `runners/common.py` 再导出消费同一常量）；输出校验带反馈重试一次，重试
  用尽置空/丢行并计数入 `_meta.json` 的 `invalid`；few-shot 人造短文示例
  （非两章原文，防标注污染）与校验规则的自洽由单测守卫
  （test_exp_preannotate 的 fewshot_selfconsistent）；提示词语义准则的
  18 判定案例回归集见 `tests/fixtures/extract-regression-cases.json`。
  第 3 步 `diff` 比对（statements 键 = 组规范化 (subj, pred|free:pred_free,
  obj)，组号经各侧 mentions 对齐）；第 3b 步 `derive` 派生关系视图（损耗
  披露 derive-meta.json）；第 4 步 `calibration_set` 自一致项挑 50 道校准题
  （human_verdict 留空待用户前置裁决）。枚举值配置
  `configs/preannotate.json`；非法值重试一次后留空计数，不中断。
- 计划 4 占位角色：draft_a（合成草稿·单发侧）与 e4_cross
  （E4 跨模型）同为 deepseek 占位，唯一切换点同上；真实异源模型随终评矩阵
  在 0b 冻结时确认。draft_b 已于 2026-11-21 固定为 claude -p 通道
  （glm-5.3，见上条），不随终评矩阵切换。
- 真实 0b/0c 执行手册：`runners/RUNBOOK-0b.md` / `RUNBOOK-0c.md`（模型切换
  后才启动；0b 产物只冻结一次，0c 数字不进论文）。预标注小冒烟见
  `runners/smoke-phase0.md`（¥0.10；其"类型词表待裁决"项已于 2026-11-20
  裁决为注入并随 schema v2 定稿重写，冒烟产物对应旧三层提示词，接口结论
  仍有效）。

## 密钥与模型

LLM 经 OpenAI 兼容接口调用（DeepSeek chat + 本机 bge-m3 embed），密钥只走环境变量
（角色→变量见 configs/models.json 的 api_key_env）。基线四批各绑独立密钥（2026-11-20
起，按批计费隔离）：B0 `ONESTEP_DEEPSEEK_API_KEY`、B1 `TWO_STEP_DEEPSEEK_API_KEY`、
B2 `GRAPHRAG_DEEPSEEK_API_KEY`、B3 `LIGHTRAG_DEEPSEEK_API_KEY`（B3 含 C6 LightRAG
检索的关键词抽取调用）；裁判/作答/跨模型/匹配辅助等其余角色共用
`DEEPSEEK_API_KEY`（草稿侧仅 draft_a 用它；draft_b 走本机 claude -p，
不吃 api_key_env，认证与模型〔glm-5.3〕来自本机 claude 用户配置），
向量与重排用 `EMB_API_KEY`。
C2 重排用本机 vLLM `:8001` bge-reranker（免计费、无密钥校验，`EMB_API_KEY` 占位复用；
服务不可用时检索降级为 embed 序并在产物显式披露）。
运行器（common.check_models）与 ChatClient 构造时自动装载 `experiments/configs/.env`
（其次仓库根 `.env`），已设的真实环境变量优先；`.env` 已被 .gitignore 忽略（不入库）。
框架索引（GraphRAG/LightRAG）复用相同环境变量。任何文件不得写入密钥。
