# 实验分析计划（真实运行前冻结）

状态：DRAFT——本文件须在全矩阵正式评分前冻结为 FROZEN。历史修订与旧代号对照见 [log.md](log.md)。

## 指标族与主检验

E1 八个参评系统主指标（`Oneshot` / `Twostage` / `GraphRAG` / `LightRAG` 四基线 + `Ours-Full` / `Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext`，采用窗口子图投影 + Track A/B 双轨制，详见 `docs/superpowers/specs/2026-11-24-schema-v3-and-eval-redesign.md`）：
- **评测地盘（窗口子图投影）**：全部系统在冻结的第 7+15 两整章上运行，评分前由 `window_scope` 依据块/段溯源（`Ours-*` `segment_id`、`Twostage` `chunk_ids`、`GraphRAG` `text_unit_ids`、`LightRAG` chunk `source_id`、`Oneshot` 窗口文本接地）投影至 37 段金标窗口子图 $(E_{\text{win}}, R_{\text{win}})$，消除窗口外正确产出被误计为假阳性的失真。
- **Track A·实体**：严格簇 P/R/F1（一对一 `gold_id` 共指簇匹配 + 九类类型一致）、松弛簇 P/R/F1（免类型）、类型准确率、边界错误分类（合并/分裂/错型/虚构）。对齐采用三级漏斗（偏移/唯一别名确定性直配 → 3-gram + `bge-m3` Top-5 Blocking → 带语境 LLM 判别 + 歧义人工确认）。
- **Track A·关系**：v12 59 单向规范谓词严格 F1（键=(端点簇对, 规范谓词, 极性)；`symmetric=true` 谓词按无向端点集配对；`GraphRAG` / `LightRAG` 无受控有向谓词在严格级报 N/A）、宽松 F1（相容谓词簇或裁判映射命中；对称谓词及 `undirected=true` 的 `GraphRAG` / `LightRAG` 框架边按无向端点集 `frozenset({subj, obj})` 贪婪一对一消费）、双维限定准确率（范围限定 `time/role/scope` 与认识论限定 `polarity/modality/attribution` 分列并报）。
- **Track B·原子事实保留与认识论保真（全系统统一口径）**：以窗口审定金标 `statements.csv`（`relational` + `attribute` 原子历史主张，排除 `generalization` 宏观通论）为测试集，提取各系统窗口子图中对应主宾实体的 1-hop 邻域描述与边，经已校准双异源裁判评定 **Atomic Fact Recall（原子事实保留率，0/0.5/1）** 与 **Epistemic Fidelity（认识论保真率：否定/存疑/转述子集不扭曲为绝对事实的比例）**。
- **证据**：证据定位率（所引跨度可检索）、证据支持率（跨度语义支持该事实）——论文头条指标；裁判层 `judge_layer.score_e1` 调用。
- **幻觉**：虚构端点率，raw 与 refined 双报（见分母口径）。
- **成本**：tokens/调用次数/墙钟/金额（CNY 计价，`cost.jsonl` 字段名保留 `usd`），按阶段分解；作答/裁判/预标注三口径分列。
- **统计与校正 + 金标池化敏感性**：比例报 Wilson 95% CI，F1 用 bootstrap CI；E1 各系统、E3 各条件同题配对比较用 McNemar / Wilcoxon；多重比较**按指标族** Holm 校正（族=E1 Track A 实体/Track A 关系/Track B 事实保留/证据/幻觉各自为一族，E3 六指标各自为一族——不跨实验合并族）；消融（`Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext` 对 `Ours-Full`）掉点报告效应量（百分点 + CI），不只报 p 值。论文主表报赛后单盲池化补漏后的 `gold/pooled`，同时披露 `gold/adjudicated -> gold/pooled` 差值与严格/松弛匹配敏感性。

E4 稳定性指标族：
- **重复重跑**：第 7 章 S2(+S3) ×3 轮（`run_id` `r1-<date>` 起）；四集（`mentions`[首列 `name`] / `statements`[`statement_id`] / `identity-groups`[`group_key`] / `relation-candidates`[`cand_key`]）组内两两 Jaccard，每集报 pairwise + mean/min；成本波动 n/mean/std（pstdev）。
- **中性扰动**：`reflow` / `headers` / `footnotes` × `p1` / `p2` 六配置（确定性、语义保持由装置测试约束），BASE=`repeat/r1` 同配置；不变性口径 = `entity_matched_fraction`（`matches` 中 `confirmed==true` 计入分子，分母 `max(|基线实体|, |扰动实体|)`）+ 映射后关系 Jaccard（`(subj,pred,obj)` 三元组，未获映射的端点保留原 ID 参与比对）。
- **跨模型复制**：`e4_cross` 角色同 pipeline 跑第 7 章 S2 ×1，与基线组按同一四集 Jaccard 对比 + 成本差，报分歧画像——证明方法协议驱动而非模型特异。
- **边界**：稳定≠正确——E4 全部指标不构成正确性主张，与 E1/E3 分开呈现。

E3 六条件主指标（`ClosedBook` / `BookRAG` / `KB` / `BookPlusKB` / `GraphRAG` / `LightRAG`）：
- **单跳正确率（规则判分）**：归一化等值或词边界包含（`_is_wordish`，汉字经 `isalnum` 覆盖）；Wilson 95% 区间随报。
- **多跳正确率**（GEval `multi_hop_correctness`，rubric=语义等价/部分正确 0.5/错误 0）：双裁判独立评，$|Δ|>0.5$ 或 0/1 翻转入 `disputes.csv`（`Stage1-Dryrun` 只记录，`Stage2-Eval` 统一处理）。
- **限定保留率**（裁判逐项判语义保留，省略或改确定语气=未保留）。
- **无据断言忠实度**（DeepEval `FaithfulnessMetric` 对**条件检索上下文**）：**空上下文一律跳过（`ClosedBook` 为其特例）**——闭卷无 grounding 语义可判，`summary` 记 `skipped` 与理由；该指标只在有上下文条件间比较。
- **无据题正确拒答率**（规则层 11 模式表判定 refusal，模式表为分母口径的一部分）。
- **引证有效率**（可解析 span ∧ 裁判判相关）：无引用标记的题不进分母；`GraphRAG` / `LightRAG` 框架上下文无逐条 span——上下文条目整体作为被引对象（降级口径，条件间不可与 `BookRAG` / `KB` / `BookPlusKB` 直接并比）；引用序号越界（上下文无该条目）不计入。
- **McNemar 配对**（b,c 格）：同题集跨条件两两比较。

## 分母口径

- **E1 `synth-draft` 合成口径**：合成草稿 `synth-draft`（`Stage1-Dryrun` 评分用，非金标）分母 = 双模型（`draft_a`/`draft_b`）一致项；分歧项进入并集审定表供 `Stage2-Gold` 人工审定。`Stage1-Dryrun` 数字不进论文，论文数字只来自审定金标 `experiments/data/gold/adjudicated` 及单盲池化后的 `experiments/data/gold/pooled`。E1 草稿分歧率披露口径为「单发抽取器 vs agent 抽取器候选重叠率」（两侧不可交换，不作标注难度解读）。
- **E4 分母**：四集 Jaccard 分母=两轮首列 ID 键并集（空并集记 1.0，仅两空集情形）；扰动不变性分母见指标族条（`confirmed` 计入、`max` 侧实体数）；跨模型对比不设“应相同”预期值，只报观测 Jaccard 与成本差。
- **E3 分母**：单跳=50 题、多跳=35、限定=15、无据=20（quota 冻结，`seed=7` 120/120 无缺口）；`Stage2-Gold` 人工审定可改题面措辞、不得改事实与端点（边界冻结）；金标别名表参与判分。`faithfulness` 分母=有上下文条目的题；引证有效率分母=带 `[n]` 标记且该条目存在的引用；`qualifier` 分母=`qualifiers_expected` 非空的题。
- **裁判与作答成本**：作答/检索成本进 `experiments/data/runs/qa/.../cost.jsonl`，裁判成本进 `experiments/data/output/scores/<version>/e3/judge/.../judge-cost.jsonl`——论文成本表分开报，不混算；`LightRAG` 关键词抽取按其 `usage.json` 单列。`cost.jsonl` 的 `usd` 字段实为人民币（CNY）计价（`models.json` 价格单位 ¥/1M tokens），全系统同单位，论文成本表注明计价货币为 CNY。
- **重排降级口径**：`BookRAG` / `KB` / `BookPlusKB` 检索走本机 vLLM `bge-reranker`（`:8001`，embed top-20 → rerank top-5）；服务不可用降级 embed 序并在 `contexts.jsonl` `meta` 显式披露（`rerank: "skipped(…)"`），不静默。
- **幻觉端点 grounded 精化口径**：refined 口径 `grounded` = 金标实体 $\cup$ {系统实体：`confirmed` 匹配金标 或 `name.casefold()` 见于第 7/15 章文本}——`Oneshot` / `Twostage` 幽灵实体由此入分母（raw 口径保留同报、两行并读）；CLI `--grounded-refine`（需 `--sources`）。
- **`score_relations` 同端点对拆键与无向边口径**：严格级键=`(端点对, 谓词)`（`symmetric=true` 对称谓词按无向端点集配对），金标精确三元组重复合并、计数入 `gold_triple_merged` 披露；宽松级支持相容谓词簇，且对对称谓词及 `undirected=true` 的 `GraphRAG` / `LightRAG` 边免除方向惩罚。
- **`GraphRAG` 框架基线边界与受控容忍**：产物边界=`finalize_graph` 产物（`entities/relationships/text_units` parquet）；社区报告步骤在 DeepSeek 端点确定性失败（`json_schema` `response_format` 被拒），计分不依赖社区报告，运行器对全部 ERROR 可归因社区报告链的情形受控容忍并双披露。

## 当前冻结配置摘要

- **输入 manifest**：`configs/inputs-manifest.json`
- **模型配置**：`configs/models.json`
  - 基线：`oneshot_main` / `twostage_main` / `graphrag_index` / `lightrag_index` = `deepseek-flash`（`thinking="disabled"`，¥2/8 per 1M tokens，各绑独立密钥环境变量）；
  - 本系统与作答：`ours_main` / `answer_open` / `answer_closed` / `draft_b` = `claude -p` 执行 `glm-5.3`（¥8/28 per 1M tokens）；
  - 双裁判：`judge_a` = `claude -p` 执行 `glm-5.4`（¥8/28 per 1M tokens），`judge_b` = `agy -p` 执行 `gemini-4-hydrogen`（¥10.8/54.0 per 1M tokens）；
  - 单发草稿/跨模型/匹配辅助：`draft_a` / `e4_cross` / `match_assist` = `deepseek-flash`；
  - 向量与重排：`embed_unified` = 本机 vLLM `bge-m3`（`:8000/v1`，1024 维，`send_dimensions=false`，0 价），`rerank_unified` = 本机 vLLM `bge-reranker-v2-m3`（`:8001`，0 价）。
- **框架与裁判钉定**：`configs/frameworks.json`（`graphrag 3.3.0`、`lightrag-hku 1.5.7`）；`configs/judges.json`（`deepeval==4.3.3`、双裁判、`temperature 0`、校准门槛 `0.85`、分歧 `gap 0.5`）。
- **受控谓词表**：`configs/predicates.json` v12（59 个单向规范谓词，39 个展示反向名转入 `inverse_display_only`）。
- **运行器参数**：`Twostage` `chunk_chars=10000`（纯字符窗）；`Oneshot` / `Twostage` / `GraphRAG` / `LightRAG` CLI 入口统一 `inputs-manifest` 预检。
