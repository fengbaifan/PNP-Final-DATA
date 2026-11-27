# 实验分析计划（真实运行前冻结）

状态：DRAFT——本文件须在全矩阵正式评分前冻结为 FROZEN。历史修订与旧代号对照见 [log.md](log.md)。

## 指标族与主检验

E1 参评矩阵与主指标（按 2026-11-27 审查决策 6.D1–D3 更新：`Stage1-Dryrun` 开发迭代期沿用默认单轨配置验通全链路，产物不进论文；`Stage2` 正式论文主表采用 **`2 模型轨（DeepSeek-V4.1-Flash-1017 / glm-5.3 固定快照）× 5 系统`（`Onestep` / `Twostage` / `GraphRAG` / `LightRAG` 四基线 + `Ours-Full`）** 按模型分层独立评分与汇报；`glm-5.3` 轨另设同契约单发基线 **`SingleShot-Contract`**（闭合多轮代理交互与词表/边界契约缺口）及四个消融条件（`Ours-2Stage` 流程粒度消融 + `Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext` 阶段模块消融），采用窗口子图投影 + 双轨评分（图结构评分、事实保留评分），详见 `docs/superpowers/specs/2026-11-24-schema-v3-and-eval-redesign.md`）：
- **模型分层与归因纪律（6.D1）**：因裁判 `judge_a`（`glm-5.4`）与 `glm-5.3` 同族，双模型主表严格按模型轨分层独立汇报（`runs/deepseek/` vs `runs/glm/`），只检验层内系统排序一致性，不跨模型直接比较绝对分数或增益幅度；正式跑批前两模型均须通过 `--require-pinned-snapshot` 钉死具体版本快照标识。`Ours-Full` 对 `Ours-2Stage` 隔离细粒度分阶段效应，`Ours-2Stage` / `Twostage` 对 `SingleShot-Contract` 隔离多轮代理交互与两步拆解效应。
- **评测地盘（窗口子图投影 + 路线 2 双视图分源裁剪）**：全部系统在冻结的第 7+15 两整章上运行，`Ours-*`（不含纯书内两步消融 `Ours-2Stage`）保留完整 S0–S7（含受控外部对齐 S3 与外部补足 S5，外部采纳项须在 run 内落盘自包含快照 `external_provenance.jsonl`）。评分前由 `window_scope` 依据块/段溯源与 `origin` 分源切出**纯书内 37 段窗口子图 $G_{\text{win}}^{\text{book}} = (E_{\text{win}}^{\text{book}}, R_{\text{win}}^{\text{book}})$**（自动剔除 `origin="external"` 的纯外部扩展实体与外部正式边；`Ours-*` 书内关系须在 `relation_meta.csv` 登记支持它的段，且只有该段原文落在窗口文本里才计入——与分块基线同一逻辑，因为 `Ours-*` 段 ID 取自整章文件，与抽取金标窗口取自分节文件的段 ID 不重合），消除“窗口外正确产出”与“外部补充真事实”被误计为书内假阳性（FP）的双重失真；同时在 `window_membership.json` 与 `rule_layer.json` 单列 **`external_expansion` 有界扩展视图**（外部新增实体数、外部正式边数、连接窗口核心实体的外部边数、`external_provenance_rate`、`external_ungrounded_endpoint_rate`），同一次运行同时支撑公平方法对比（贡献一/二）与有界扩展自洽验证（贡献三）。基准文本对齐与跨界规则（M13/M21）：`window_scope` 统一清除整章 OCR 的 `\u00ad` 软连字符断词、`[Page N]` 页标及版次拼写异文（`Prà`/`Prato della Valle`），确保金标引文在整章输入中 100% 可达，并按句子/段落补集精确提取非空窗口外文本；跨界单元默认采用 `straddle_policy="grounded"`（实体名见于窗口文本），同步输出 `strict_in` 与 `inclusive` 敏感性差值。
- **图结构评分·实体（6.D3）**：严格簇 P/R/F1（一对一 `gold_id` 共指簇匹配 + 九类类型一致）、宽松簇 P/R/F1（免类型）、类型准确率。实体匹配采用三级漏斗（偏移/唯一别名确定性直配 → 3-gram + `bge-m3` Top-5 Blocking → 带语境 LLM 判别 + 歧义人工确认）。**边界（合并/拆分）不作 E1 比较指标**（2026-11-27 决定，理由见 `protocols/e1-entity-boundary-decomposition.md` 决策记录）：改由 `protocols/e1-boundary-case-study.md` 的可验伪案例台账（经 `expkit/audit/boundary_cases.py` 抽取与门禁校验）承载，E2 五层审计的 `entities.boundary_verdict` 单独给出建成库的 `ok / merge / split` 描述性占比（附 Wilson CI 与分层加权率）；装置中该统计已**整体移除**，论文不作“边界错误率优于基线”表述。
- **图结构评分·关系（6.D2 + M1：两个指标 + 一栏结构属性 + 前置端点匹配率，不做全量自由谓词映射）**：
  1. **前置独立指标（`endpoint_alignment`）**：单列金标关系及去重金标端点对的两端匹配率，将实体匹配损耗从关系准确率中显式剥离；
  2. **主表指标——无向端点对 P / R / F1（`endpoint_pair`，谓词无关，全部系统可计分）**：分母为窗口内去重金标无向端点对（合成草稿实测 258 条关系去重为 **255** 对，兼容 20 条对称关系、框架无向边及 `Onestep` 主动语态谓词），Precision 分母为系统自身窗口关系数，**P、R、F1 必须分列报告**，并同报两端已对齐子集上的条件召回 `recall_given_aligned`；
  3. **补充表指标——同契约三元组 P / R / F1（`strict` / `lenient` 及两端已对齐子集版 `aligned_triplet`）**：仅对接受 v12 受控词表契约的系统（`Twostage`、`SingleShot-Contract`、`Ours-*`）计分；未使用受控词表的系统（`Onestep`、`GraphRAG`、`LightRAG`）显式置 `n/a（未使用受控词表）`（`rule_layer.json` 记 `None`、`relations_d2.md` 渲染 `n/a`，严禁印 `0.00`）；另报双维限定准确率（范围限定 `time/role/scope` 与认识论限定 `polarity/modality/attribution`）；
  4. **结构有效性属性栏（`structural_validity`）**：单列谓词词表覆盖率、不同谓词写法数、关系类型复用率与字面 `unmapped` 占比（披露 `Twostage` 的 `unmapped` 严格上限），**仅解释图谱规整度，不作准确率计分或排序**；
  5. **附录误差归因（`error_attribution`）**：按“端点未对齐 / 两端已对齐但无边 / 有边但谓词或方向不符”拆分未命中原因。
- **事实保留评分·原子事实保留与认识论保真（全系统统一口径，M4/M5/M7）**：以窗口审定的抽取金标 `statements.csv`（`relational` + `attribute` 原子历史主张，排除 `generalization` 宏观通论）为测试集，提取各系统窗口子图中对应主宾实体的 1-hop 邻域描述与边（M5：两端直连边 100% 保底保留、不截断，单端关联边按原句实词重叠与确定性 SHA-256 选边并报 8/12/24 上限不变率），经已校准双异源裁判评定 **Atomic Fact Recall（原子事实保留率，0/0.5/1）**，并将认识论维度正交拆分为 **带标记事实保留率（`marked_fact_retention_rate`）** 与 **条件认识论保真率（`conditional_epistemic_fidelity_rate`：仅在已触达子集上评估否定/存疑/转述未扭曲率，不把漏抽沉默混作扭曲，M4）**，同时按裁判分列汇报（`by_judge`）并支持分歧人工裁决回填（M7）。
- **证据**：证据定位率（所引跨度可检索）、证据支持率（跨度语义支持该事实）——论文头条指标；严格限定于评定集内的 `origin != "external"` 书内关系（启用 `--windows` 时同步裁剪至窗口内书内边），外部关系的证据不进入书内证据指标，其来源快照留在 `external_provenance.jsonl` 供事后人工复核，同时避免外部 `https://` URL 被原书行号解析器误判 0 分；裁判层 `judge_layer --mode e1` 同跑双异源裁判并输出分裁判表与分歧表；`rule_layer` 的 `--sources` 传仓库根 `.`，与 `source_file` 相对仓库根的写法一致。
- **幻觉**：虚构端点率，raw 与 refined 双报（见分母口径）。
- **成本**：tokens/调用次数/墙钟/金额（显式标注 `"currency": "CNY"` 及 `cny` 字段，保留 `usd` 键向后兼容），按阶段分解；作答/裁判/预标注三口径分列。
- **统计与校正 + 抽取金标池化敏感性（M15/M16）**：比例报 Wilson 95% CI；E1 开放抽取 P/R/F1 的置信区间与双系统差值检验采用 37 个窗口段上的**成对块重采样 Bootstrap**（`stats.cluster_bootstrap_counts` / `paired_cluster_bootstrap`，完整保留系统侧可变假阳性波动，严禁套用封闭集布尔 bootstrap）；固定题本（E3 120 题、E1 金标召回项、事实保留评分 317 条主张）配对比较用 McNemar / Wilcoxon；多重比较**按指标族** Holm 校正（族=E1 图结构评分（实体）/图结构评分（关系）/事实保留评分/证据/幻觉各自为一族，E3 六指标各自为一族——不跨实验合并族）；消融（`Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext` 对 `Ours-Full`）掉点报告效应量（百分点 + CI），不只报 p 值。单盲池化合入新实体时自动向全部参评轮次同步传播精确名称配对（消除未抽中系统白吃 FN 的偏差）。

E4 稳定性指标族：
- **重复重跑**：第 7 章 S2(+S3) ×3 轮（`run_id` `r1-<date>` 起）；四集（`mentions`[首列 `name`] / `statements`[`statement_id`] / `identity-groups`[`group_key`] / `relation-candidates`[`cand_key`]）组内两两 Jaccard，每集报 pairwise + mean/min；成本波动 n/mean/std（pstdev）。
- **中性扰动**：`reflow` / `headers` / `footnotes` × `p1` / `p2` 六配置（确定性、语义保持由装置测试约束），BASE=`repeat/r1` 同配置；不变性口径 = `entity_matched_fraction`（`matches` 中 `confirmed==true` 计入分子，分母 `max(|基线实体|, |扰动实体|)`）+ 映射后关系 Jaccard（`(subj,pred,obj)` 三元组，未获映射的端点保留原 ID 参与比对）。扰动前后的实体配对由 `python -m experiments.expkit.stability.perturb_match` 离线生成（基线轮为基线侧、各扰动变体为系统侧，不调 LLM）：只有名称/别名精确一致的配对 `confirmed==true`，其余配对保留但不确认、不入分子，各变体的保留配对数与未确认数随报（`retained_pairs`、`unconfirmed_pairs`）。`footnotes` 只挪动脚注引用标记（冻结原书为句末裸数字写法），不改其他字符。
- **跨模型复制**：`e4_cross` 角色同 pipeline 跑第 7 章 S2 ×1，与基线组按同一四集 Jaccard 对比 + 成本差，报分歧画像——证明方法协议驱动而非模型特异。
- **边界**：稳定≠正确——E4 全部指标不构成正确性主张，与 E1/E3 分开呈现。

E2 全书建成库五层抽样审计指标族（`scoring/audit_score.py`）：
- **样本精确率 + 母体分层加权无偏估计**：对 `entities`(200) / `statements`(300) / `relations`(300) / `decisions`(200) / `fields`(250) 共 1,250 行样本，同报样本比例（附 Wilson 95% CI）与按 `_meta.json` `strata_population` 反加权的 Cochran 分层总体估计（附有限母体校正 95% CI），消除 `decisions` 与 `fields` 固定配额非等概抽样偏差。
- **双源分口径与跨源零污染率**：对 `relations` 与 `fields` 单列 `origin=book` vs `origin=external` 独立准确率，并报告 `fields.origin_correct`（来源口径无混写率），与 E1 `external_expansion` 闭环验证有界扩展纪律。

E3 六主条件 + 扩展验证条件主指标（六主条件：`ClosedBook` / `BookRAG` / `KB` / `BookPlusKB` / `GraphRAG` / `LightRAG`；可选扩展对照：`KB-Enriched`；`ClosedBook` 采用独立闭卷提示词 `qa_answer_closed.md`，不注入“无资料拒答”指令；`BookRAG` 索引自动去重同章分节副本）：
- **单跳正确率（规则判分）**：归一化等值或词边界包含（`_is_wordish`，汉字经 `isalnum` 覆盖）；同时单列有据题上的拒答率（`refusal_rate`）与实质答错率（`wrong_answer_rate`），Wilson 95% 区间随报。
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
- **`score_relations` 6.D2 + M1 分母口径**：主表无向端点对分母=窗口内金标关系按无向对 `{subj, obj}` 去重后的唯一对数（258 条金标去重为 **255** 对，`gold_pair_merged=3`），Precision 分母=系统自身窗口关系数；三元组补充表仅在接受词表系统（`Twostage`、`SingleShot-Contract`、`Ours-*`）上报全量金标分母与两端已对齐条件分母（`aligned_triplet`），`Onestep` / `GraphRAG` / `LightRAG` 标 `n/a（未使用受控词表）`；对称谓词在严格级与宽松级均按无向端点集配对。
- **`GraphRAG` 框架基线边界与受控容忍**：产物边界=`finalize_graph` 产物（`entities/relationships/text_units` parquet）；社区报告步骤在 DeepSeek 端点确定性失败（`json_schema` `response_format` 被拒），计分不依赖社区报告，运行器对全部 ERROR 可归因社区报告链的情形受控容忍并双披露。

## 当前冻结配置摘要

- **输入 manifest**：`configs/inputs-manifest.json`
- **模型配置与双模型矩阵（`configs/models.json` `d1_matrix` + `roles`）**：
  - `deepseek` 模型轨（快照目标 `DeepSeek-V4.1-Flash-1017`，开发期别名 `deepseek-flash`）：`onestep_main` / `singleshot_contract_deepseek` / `twostage_main` / `graphrag_index` / `lightrag_index` / `ours_deepseek`（¥2/8 per 1M tokens）；
  - `glm` 模型轨（`glm-5.3`，正式跑批前须在 `snapshot_id` 钉死带版本标识）：`ours_main` / `singleshot_contract_main` / `onestep_glm` / `twostage_glm`（经本机 `claude -p` 执行）及框架索引角色 `graphrag_glm` / `lightrag_glm`（经 OpenAI 兼容端点 `GLM_API_KEY` 执行，统一 ¥8/28 per 1M tokens）；问答作答角色 `answer_open` / `answer_closed` / 草稿角色 `draft_b` 同样走 `claude -p` 执行 `glm-5.3`；
  - 双裁判：`judge_a` = `claude -p` 执行 `glm-5.4`（¥8/28 per 1M tokens），`judge_b` = `agy -p` 执行 `gemini-4-hydrogen`（¥10.8/54.0 per 1M tokens）；
  - 单发草稿/跨模型/匹配辅助：`draft_a` / `e4_cross` / `match_assist` = `deepseek-flash`；
  - 向量与重排：`embed_unified` = 本机 vLLM `bge-m3`（`:8000/v1`，1024 维，`send_dimensions=false`，0 价），`rerank_unified` = 本机 vLLM `bge-reranker-v2-m3`（`:8001`，0 价）。
- **框架与裁判钉定**：`configs/frameworks.json`（`graphrag 3.3.0`、`lightrag-hku 1.5.7`）；`configs/judges.json`（`deepeval==4.3.3`、双裁判、`temperature 0`、校准门槛 `0.85`、分歧 `gap 0.5`）。
- **受控谓词表**：`configs/predicates.json` v12（59 个单向规范谓词，39 个展示反向名转入 `inverse_display_only`）。
- **运行器参数**：`Twostage` `chunk_chars=10000`（纯字符窗）；`Onestep` / `Twostage` / `GraphRAG` / `LightRAG` CLI 入口统一 `inputs-manifest` 预检。
