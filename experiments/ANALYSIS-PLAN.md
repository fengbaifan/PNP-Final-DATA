# 实验分析计划（真实运行前冻结）

状态：DRAFT——本文件须在全矩阵正式评分前冻结为 FROZEN。历史修订与旧代号对照见 [log.md](log.md)。

## 指标族与主检验

E1 八个参评系统主指标（`Onestep` / `Twostage` / `GraphRAG` / `LightRAG` 四基线 + `Ours-Full` / `Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext`，采用窗口子图投影 + 双轨评分（图结构评分、事实保留评分），详见 `docs/superpowers/specs/2026-11-24-schema-v3-and-eval-redesign.md`）：
- **评测地盘（窗口子图投影 + 路线 2 双视图分源裁剪）**：全部系统在冻结的第 7+15 两整章上运行，`Ours-*` 保留完整 S0–S7（含受控外部对齐 S3 与外部补足 S5，外部采纳项须在 run 内落盘自包含快照 `external_provenance.jsonl`）。评分前由 `window_scope` 依据块/段溯源与 `origin` 分源切出**纯书内 37 段窗口子图 $G_{\text{win}}^{\text{book}} = (E_{\text{win}}^{\text{book}}, R_{\text{win}}^{\text{book}})$**（自动剔除 `origin="external"` 的纯外部扩展实体与外部正式边；`Ours-*` 书内关系须在 `relation_meta.csv` 登记支持它的段，且只有该段原文落在窗口文本里才计入——与分块基线同一逻辑，因为 `Ours-*` 段 ID 取自整章文件，与抽取金标窗口取自分节文件的段 ID 不重合），消除“窗口外正确产出”与“外部补充真事实”被误计为书内假阳性（FP）的双重失真；同时在 `window_membership.json` 与 `rule_layer.json` 单列 **`external_expansion` 有界扩展视图**（外部新增实体数、外部正式边数、连接窗口核心实体的外部边数、`external_provenance_rate`、`external_ungrounded_endpoint_rate`），同一次运行同时支撑公平方法对比（贡献一/二）与有界扩展自洽验证（贡献三）。已知局限：抽取金标窗口取自分节文件，各系统读的是排版不同的整章文件，装置目前无法在整章文件中定位窗口边界，窗口外文本为空，来源单元的跨界判断只凭窗口文本——这是全体系统共有的仪器误差（近似修正下的量级见 `log.md` 2026-11-26「Ours-* 窗口归属」条），正式评分前须统一处置。
- **图结构评分·实体**：严格簇 P/R/F1（一对一 `gold_id` 共指簇匹配 + 九类类型一致）、宽松簇 P/R/F1（免类型）、类型准确率、边界错误分类（合并/分裂/错型/虚构）。实体匹配采用三级漏斗（偏移/唯一别名确定性直配 → 3-gram + `bge-m3` Top-5 Blocking → 带语境 LLM 判别 + 歧义人工确认）。
- **图结构评分·关系**：v12 59 单向规范谓词严格 F1（键=(端点簇对, 规范谓词, 极性)；`symmetric=true` 谓词按无向端点集配对；`GraphRAG` / `LightRAG` 无受控有向谓词在严格级报 N/A）、宽松 F1（相容谓词簇或裁判映射命中；对称谓词及 `undirected=true` 的 `GraphRAG` / `LightRAG` 框架边按无向端点集 `frozenset({subj, obj})` 贪婪一对一消费）、双维限定准确率（范围限定 `time/role/scope` 与认识论限定 `polarity/modality/attribution` 分列并报）。
- **事实保留评分·原子事实保留与认识论保真（全系统统一口径）**：以窗口审定的抽取金标 `statements.csv`（`relational` + `attribute` 原子历史主张，排除 `generalization` 宏观通论）为测试集，提取各系统窗口子图中对应主宾实体的 1-hop 邻域描述与边，经已校准双异源裁判评定 **Atomic Fact Recall（原子事实保留率，0/0.5/1）** 与 **Epistemic Fidelity（认识论保真率：否定/存疑/转述子集不扭曲为绝对事实的比例）**。
- **证据**：证据定位率（所引跨度可检索）、证据支持率（跨度语义支持该事实）——论文头条指标；严格限定于评定集内的 `origin != "external"` 书内关系（启用 `--windows` 时同步裁剪至窗口内书内边），外部关系的证据不进入书内证据指标，其来源快照留在 `external_provenance.jsonl` 供事后人工复核，同时避免外部 `https://` URL 被原书行号解析器误判 0 分；裁判层 `judge_layer --mode e1` 调用；`rule_layer` 的 `--sources` 传仓库根 `.`，与 `source_file` 相对仓库根的写法一致。
- **幻觉**：虚构端点率，raw 与 refined 双报（见分母口径）。
- **成本**：tokens/调用次数/墙钟/金额（CNY 计价，`cost.jsonl` 字段名保留 `usd`），按阶段分解；作答/裁判/预标注三口径分列。
- **统计与校正 + 抽取金标池化敏感性**：比例报 Wilson 95% CI，F1 用 bootstrap CI；E1 各系统、E3 各条件同题配对比较用 McNemar / Wilcoxon；多重比较**按指标族** Holm 校正（族=E1 图结构评分（实体）/图结构评分（关系）/事实保留评分/证据/幻觉各自为一族，E3 六指标各自为一族——不跨实验合并族）；消融（`Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext` 对 `Ours-Full`）掉点报告效应量（百分点 + CI），不只报 p 值。论文主表报赛后单盲池化补漏后的 `gold/pooled`，同时披露 `gold/adjudicated -> gold/pooled` 差值与严格/宽松匹配敏感性。

E4 稳定性指标族：
- **重复重跑**：第 7 章 S2(+S3) ×3 轮（`run_id` `r1-<date>` 起）；四集（`mentions`[首列 `name`] / `statements`[`statement_id`] / `identity-groups`[`group_key`] / `relation-candidates`[`cand_key`]）组内两两 Jaccard，每集报 pairwise + mean/min；成本波动 n/mean/std（pstdev）。
- **中性扰动**：`reflow` / `headers` / `footnotes` × `p1` / `p2` 六配置（确定性、语义保持由装置测试约束），BASE=`repeat/r1` 同配置；不变性口径 = `entity_matched_fraction`（`matches` 中 `confirmed==true` 计入分子，分母 `max(|基线实体|, |扰动实体|)`）+ 映射后关系 Jaccard（`(subj,pred,obj)` 三元组，未获映射的端点保留原 ID 参与比对）。扰动前后的实体配对由 `python -m experiments.expkit.stability.perturb_match` 离线生成（基线轮为基线侧、各扰动变体为系统侧，不调 LLM）：只有名称/别名精确一致的配对 `confirmed==true`，其余配对保留但不确认、不入分子，各变体的保留配对数与未确认数随报（`retained_pairs`、`unconfirmed_pairs`）。`footnotes` 只挪动脚注引用标记（冻结原书为句末裸数字写法），不改其他字符。
- **跨模型复制**：`e4_cross` 角色同 pipeline 跑第 7 章 S2 ×1，与基线组按同一四集 Jaccard 对比 + 成本差，报分歧画像——证明方法协议驱动而非模型特异。
- **边界**：稳定≠正确——E4 全部指标不构成正确性主张，与 E1/E3 分开呈现。

E2 全书建成库五层抽样审计指标族（`scoring/audit_score.py`）：
- **样本精确率 + 母体分层加权无偏估计**：对 `entities`(200) / `statements`(300) / `relations`(300) / `decisions`(200) / `fields`(250) 共 1,250 行样本，同报样本比例（附 Wilson 95% CI）与按 `_meta.json` `strata_population` 反加权的 Cochran 分层总体估计（附有限母体校正 95% CI），消除 `decisions` 与 `fields` 固定配额非等概抽样偏差。
- **双源分口径与跨源零污染率**：对 `relations` 与 `fields` 单列 `origin=book` vs `origin=external` 独立准确率，并报告 `fields.origin_correct`（来源口径无混写率），与 E1 `external_expansion` 闭环验证有界扩展纪律。

E3 六主条件 + 扩展验证条件主指标（六主条件：`ClosedBook` / `BookRAG` / `KB` / `BookPlusKB` / `GraphRAG` / `LightRAG`；可选扩展对照：`KB-Enriched`）：
- **单跳正确率（规则判分）**：归一化等值或词边界包含（`_is_wordish`，汉字经 `isalnum` 覆盖）；Wilson 95% 区间随报。
- **多跳正确率**（GEval `multi_hop_correctness`，rubric=语义等价/部分正确 0.5/错误 0）：双裁判独立评，$|Δ|>0.5$ 或 0/1 翻转入 `disputes.csv`（`Stage1-Dryrun` 只记录，`Stage2-Eval` 统一处理）。
- **限定保留率**（裁判逐项判语义保留，省略或改确定语气=未保留）。
- **无据断言忠实度**（DeepEval `FaithfulnessMetric` 对**条件检索上下文**）：**空上下文一律跳过（`ClosedBook` 为其特例）**——闭卷无 grounding 语义可判，`summary` 记 `skipped` 与理由；该指标只在有上下文条件间比较。
- **无据题正确拒答率**（规则层 11 模式表判定 refusal，模式表为分母口径的一部分）。
- **引证有效率**（可解析 span ∧ 裁判判相关）：无引用标记的题不进分母；`GraphRAG` / `LightRAG` 框架上下文无逐条 span——上下文条目整体作为被引对象（降级口径，条件间不可与 `BookRAG` / `KB` / `BookPlusKB` 直接并比）；引用序号越界（上下文无该条目）不计入。
- **McNemar 配对**（b,c 格）：同题集跨条件两两比较。

## 分母口径

- **E1 `synth-draft` 合成口径**：合成草稿 `synth-draft`（`Stage1-Dryrun` 评分用，非金标）分母 = 双模型（`draft_a`/`draft_b`）一致项；分歧项进入并集审定表供 `Stage2-Gold` 人工审定。`Stage1-Dryrun` 数字不进论文，论文数字只来自审定金标 `experiments/data/gold/adjudicated` 及单盲池化后的 `experiments/data/gold/pooled`。E1 草稿分歧率披露口径为「单发抽取器 vs agent 抽取器候选重叠率」（两侧不可交换，不作标注难度解读）。
- **E4 分母**：全程在闭卷隔离沙箱（`prepare_e4`）中运行，不引入动态外部网络检索；四集 Jaccard 分母=两轮首列 ID 键并集（空并集记 1.0，仅两空集情形）；`repeat/r1` 同步导出书内 `entities.csv` / `relations.csv` 作 `perturb` 六变体的语义不变性基线（`confirmed` 计入、`max` 侧实体数）；跨模型对比不设“应相同”预期值，只报观测 Jaccard 与成本差。
- **E3 分母**：单跳=50 题、多跳=35、限定=15、无据=20（quota 冻结，`seed=7` 120/120 无缺口）；**有据题（单跳/多跳/限定共 100 题）100% 强制限定 `origin=="book"` 且原书 `.md` 行号跨度可解析**，彻底杜绝外部网站关系混入题集造成对纯书索引基线的信息源不公；无据题（20 题）要求在 `book ∪ external` 全表无任何状态边且无同段共现。主条件 `KB` / `BookPlusKB` 默认采用 `--kb-scope book` 纯书内索引（与 `BookRAG` / `GraphRAG` / `LightRAG` 绝对同源公平对比），扩展对照 `KB-Enriched` 采用 `--kb-scope all` 验证合入外部补足后书内问答与拒答率不退化。`Stage2-Gold` 人工审定可改题面措辞、不得改事实与端点（边界冻结）；抽取金标别名表参与判分。`faithfulness` 分母=有上下文条目的题；引证有效率分母=带 `[n]` 标记且该条目存在的引用；`qualifier` 分母=`qualifiers_expected` 非空的题。
- **裁判与作答成本**：作答/检索成本进 `experiments/data/runs/qa/.../cost.jsonl`，裁判成本进 `experiments/data/output/scores/<version>/e3/judge/.../judge-cost.jsonl`——论文成本表分开报，不混算；`LightRAG` 关键词抽取按其 `usage.json` 单列。`cost.jsonl` 的 `usd` 字段实为人民币（CNY）计价（`models.json` 价格单位 ¥/1M tokens），全系统同单位，论文成本表注明计价货币为 CNY。
- **重排降级口径**：`BookRAG` / `KB` / `BookPlusKB` 检索走本机 vLLM `bge-reranker`（`:8001`，embed top-20 → rerank top-5）；服务不可用降级 embed 序并在 `contexts.jsonl` `meta` 显式披露（`rerank: "skipped(…)"`），不静默。
- **幻觉端点 grounded 精化口径**：refined 口径 `grounded` = 抽取金标实体 $\cup$ {系统实体：`confirmed` 匹配上抽取金标 或 `name.casefold()` 见于第 7/15 章文本}——`Onestep` / `Twostage` 幽灵实体由此入分母（raw 口径保留同报、两行并读）；CLI `--grounded-refine`（需 `--sources`）。
- **`score_relations` 同端点对拆键与无向边口径**：严格级键=`(端点对, 谓词)`（`symmetric=true` 对称谓词按无向端点集配对），抽取金标精确三元组重复合并、计数入 `gold_triple_merged` 披露；宽松级支持相容谓词簇，且对对称谓词及 `undirected=true` 的 `GraphRAG` / `LightRAG` 边免除方向惩罚。
- **`GraphRAG` 框架基线边界与受控容忍**：产物边界=`finalize_graph` 产物（`entities/relationships/text_units` parquet）；社区报告步骤在 DeepSeek 端点确定性失败（`json_schema` `response_format` 被拒），计分不依赖社区报告，运行器对全部 ERROR 可归因社区报告链的情形受控容忍并双披露。

## 当前冻结配置摘要

- **输入 manifest**：`configs/inputs-manifest.json`
- **模型配置**：`configs/models.json`
  - 基线：`onestep_main` / `twostage_main` / `graphrag_index` / `lightrag_index` = `deepseek-flash`（`thinking="disabled"`，¥2/8 per 1M tokens，各绑独立密钥环境变量）；
  - 本系统与作答：`ours_main` / `answer_open` / `answer_closed` / `draft_b` = `claude -p` 执行 `glm-5.3`（¥8/28 per 1M tokens）；
  - 双裁判：`judge_a` = `claude -p` 执行 `glm-5.4`（¥8/28 per 1M tokens），`judge_b` = `agy -p` 执行 `gemini-4-hydrogen`（¥10.8/54.0 per 1M tokens）；
  - 单发草稿/跨模型/匹配辅助：`draft_a` / `e4_cross` / `match_assist` = `deepseek-flash`；
  - 向量与重排：`embed_unified` = 本机 vLLM `bge-m3`（`:8000/v1`，1024 维，`send_dimensions=false`，0 价），`rerank_unified` = 本机 vLLM `bge-reranker-v2-m3`（`:8001`，0 价）。
- **框架与裁判钉定**：`configs/frameworks.json`（`graphrag 3.3.0`、`lightrag-hku 1.5.7`）；`configs/judges.json`（`deepeval==4.3.3`、双裁判、`temperature 0`、校准门槛 `0.85`、分歧 `gap 0.5`）。
- **受控谓词表**：`configs/predicates.json` v12（59 个单向规范谓词，39 个展示反向名转入 `inverse_display_only`）。
- **运行器参数**：`Twostage` `chunk_chars=10000`（纯字符窗）；`Onestep` / `Twostage` / `GraphRAG` / `LightRAG` CLI 入口统一 `inputs-manifest` 预检。
