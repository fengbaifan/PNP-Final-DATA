# 实验分析计划（真实运行前冻结）

状态：DRAFT——本文件须在全矩阵正式评分前冻结为 FROZEN。历史修订与旧代号对照见 [log.md](../../experiments/log.md)。

## 指标族与主检验

E1 参评矩阵与主指标（按 2026-11-27 审查决策 6.D1–D3 更新：`Stage1-Dryrun` 开发迭代期验通全链路，产物不进论文；`Stage2` 正式论文主表采用 **`2 模型轨（DeepSeek-V4.1-Flash-1017 / glm-5.3 固定快照）× 5 系统`（`Onestep` / `Twostage` / `GraphRAG` / `LightRAG` 四基线 + `Ours-Full`）** 按模型分层独立评分与汇报；`glm-5.3` 轨另设同契约单发基线 **`SingleShot-Contract`**（闭合多轮代理交互与词表/边界契约缺口）及四个消融条件（`Ours-2Stage` 流程粒度消融 + `Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext` 阶段模块消融），采用窗口子图投影 + 双轨评分（图结构评分、事实保留评分），详见 `docs/superpowers/specs/2026-11-24-schema-v3-and-eval-redesign.md`）：
- **模型分层与归因纪律（6.D1）**：因裁判 `judge_a`（`glm-5.4`）与 `glm-5.3` 同族，双模型主表严格按模型轨分层独立汇报（`runs/deepseek/` vs `runs/glm/`），只检验层内系统排序一致性，不跨模型直接比较绝对分数或增益幅度；正式跑批前两模型均须通过 `--require-pinned-snapshot`——该门禁只核验 `snapshot_id` 已声明确切版本代号（空值或占位标记即拒绝），**不要求 id 带日期后缀**：`glm-5.3` 就是该提供方的唯一版本代号，`DeepSeek-V4.1-Flash-1017` 是 DeepSeek 侧的版本代号（其 API `model` 字段仍填端点接受的 `deepseek-flash`）。`Ours-Full` 对 `Ours-2Stage` 隔离细粒度分阶段效应，`Ours-2Stage` / `Twostage` 对 `SingleShot-Contract` 隔离多轮代理交互与两步拆解效应。
- **评测地盘（窗口子图投影 + 路线 2 双视图分源裁剪）**：全部系统在冻结的第 7+15 两整章上运行，`Ours-*`（不含纯书内两步消融 `Ours-2Stage`）保留完整 S0–S7（含受控外部对齐 S3 与外部补足 S5，外部采纳项须在 run 内落盘自包含快照 `external_provenance.jsonl`）。评分前由 `window_scope` 按 `origin` 分源切出**纯书内 32 个连续页块窗口子图 $G_{\text{win}}^{\text{book}} = (E_{\text{win}}^{\text{book}}, R_{\text{win}}^{\text{book}})$**（窗口直接按自然页分隔切自 `02-sources/02-Markdown/{07_CHP-7,15_CHP-15}.md`，第 7 章前 20 个连续正文页 + 第 15 章全部 12 个连续正文页，零依赖 `04-knowledge`；自动剔除 `origin="external"` 的纯外部扩展实体与外部正式边；窗口归属对所有系统是同一条规则，只看冻结原文——实体的任一名称形式以词边界出现在窗口原文即入窗，关系两端实体都入窗即入窗，不读任何系统自报的块、段或提及溯源，已知局限是窗口外的同名实体会被计入），消除“窗口外正确产出”与“外部补充真事实”被误计为书内假阳性（FP）的双重失真；同时在 `scores/<version>/e1/window_membership/` 与 `rule_layer.json` 单列 **`external_expansion` 有界扩展视图**（评分全程保持 `data/runs/` 只读不反向写文件；统计外部新增实体数、外部正式边数、连接窗口核心实体的外部边数、`external_provenance_rate`、`external_ungrounded_endpoint_rate`），同一次运行同时支撑公平方法对比（贡献一/二）与有界扩展自洽验证（贡献三）。文本比对统一清除软连字符断词、页标并折叠空白；窗口与系统读取的是同一份整章原文，金标引文在其中 100% 可达（M13）。
- **图结构评分·实体（6.D3 + 6.D5）**：严格簇 P/R/F1（一对一 `gold_id` 共指簇匹配 + 九类类型一致）、宽松簇 P/R/F1（免类型）、类型准确率。实体匹配采用三级漏斗（偏移/唯一别名确定性直配 → 3-gram + `bge-m3` Top-5 Blocking → 带语境 LLM 判别 + 歧义人工确认）。**配对粒度与交付粒度分离（6.D5 / M2 方案 B）**：系统交付保持全书同一性归并，评测配对与实体计分按章窗口分组独立执行（`ch7` 与 `ch15` 各自一对一竞争裁决后微平均聚合 `tp/fp/fn/type_errors`），使跨窗高频枢纽实体（如 `Rome`、`Venice`、`Paris`）在两章窗口各自一对一锁定，消除全局互斥造成的系统性压制。**边界（合并/拆分）不作 E1 比较指标**（2026-11-27 决定，理由见 `protocols/e1-entity-boundary-decomposition.md` 决策记录）：改由 `protocols/e1-boundary-case-study.md` 的可验伪案例台账（经 `expkit/audit/boundary_cases.py` 抽取与门禁校验）承载，E2 五层审计的 `entities.boundary_verdict` 单独给出建成库的 `ok / merge / split` 描述性占比（附 Wilson CI 与分层加权率）；装置中该统计已**整体移除**，论文不作“边界错误率优于基线”表述。
- **图结构评分·关系（6.D2 + M1：两个指标 + 一栏结构属性 + 前置端点匹配率，不做全量自由谓词映射）**：
  1. **前置独立指标（`endpoint_alignment`）**：单列金标关系及去重金标端点对的两端匹配率，将实体匹配损耗从关系准确率中显式剥离；
  2. **主表指标——无向端点对 P / R / F1（`endpoint_pair`，谓词无关，全部系统可计分）**：分母为窗口内去重金标无向端点对（兼容对称关系、框架无向边及 `Onestep` 主动语态谓词；开发期合成草稿 `adapted-synth-draft` 实测 359 条关系去重为 **345** 对、其中对称关系 24 条，正式数字以审定金标为准），Precision 分母为系统在窗口内去重后的无向端点对数（同一对实体的多条谓词边只算一对；关系条数与每对平均边数只在结构属性栏披露），**P、R、F1 必须分列报告**，并同报两端已对齐子集上的条件召回 `recall_given_aligned`；
  3. **补充表指标——同契约三元组 P / R / F1（`strict` / `lenient` 及两端已对齐子集版 `aligned_triplet`）**：仅对接受 v12 受控词表契约的系统（`Twostage`、`SingleShot-Contract`、`Ours-*`）计分；未使用受控词表的系统（`Onestep`、`GraphRAG`、`LightRAG`）显式置 `n/a（未使用受控词表）`（`rule_layer.json` 记 `None`、`relations_d2.md` 渲染 `n/a`，严禁印 `0.00`）；另报双维限定准确率（范围限定 `time/role/scope` 与认识论限定 `polarity/modality/attribution`）；
  4. **结构有效性属性栏（`structural_validity`）**：单列关系条数、端点对数、每对平均边数、谓词词表覆盖率、不同谓词写法数、关系类型复用率与字面 `unmapped` 占比（披露 `Twostage` 的 `unmapped` 严格上限），**仅解释图谱规整度，不作准确率计分或排序**；
  5. **附录误差归因（`error_attribution`）**：按“端点未对齐 / 两端已对齐但无边 / 有边但谓词或方向不符”拆分未命中原因。
- **事实保留评分·原子事实保留与认识论保真（全系统统一口径，M3/M4/M5/M7）**：以窗口审定的抽取金标 `statements.csv`（`relational` + `attribute` 原子历史主张，排除 `generalization` 宏观通论，同步给出 `by_statement_kind` 拆分）为测试集，提取各系统窗口子图中对应主宾实体的 1-hop 邻域与边（M5：两端直连边 100% 保底保留、不截断，单端关联边按原句实词重叠与确定性 SHA-256 选边并报 8/12/24 上限不变率）。为消除输出模式中是否含节点/边描述字段的不对称（M3），`fact_retention --context-mode both` 拆出两版同报：**（a）纯结构版（`structure_only`，仅节点名、类型、别名、边与限定，禁用自由文本描述）作公平比较主表；（b）完整子图版（`full_subgraph`，含描述）作信息上限参照并单列 `description_gain`**（对无描述系统自动 100% 缓存复用判分，零额外 API 开销）。经已校准双异源裁判评定 **Atomic Fact Recall（原子事实保留率，0/0.5/1）**，并将认识论维度正交拆分为 **带标记事实保留率（`marked_fact_retention_rate`）** 与 **条件认识论保真率（`conditional_epistemic_fidelity_rate`：仅在已触达子集上评估否定/存疑/转述未扭曲率，不把漏抽沉默混作扭曲，M4）**，同时按裁判分列汇报（`by_judge`）并支持分歧人工裁决回填（M7）。
- **证据（M6 轻量归因边界）**：证据定位率（所引跨度可检索）、证据支持率（跨度语义支持该事实）——严格限定于评定集内的 `origin != "external"` 书内关系（启用 `--windows` 时同步裁剪至窗口内书内边），外部关系的证据留在 `external_provenance.jsonl` 供事后人工复核；裁判层 `judge_layer --mode e1` 同跑双异源裁判并输出分裁判表与分歧表；`rule_layer` 的 `--sources` 传仓库根 `.`。**因果归因纪律（M6 方案 ①）**：外部基线（`Onestep` / `Twostage` / `SingleShot-Contract` / `GraphRAG` / `LightRAG`）未采用行级证据契约，主表证据栏对其标 `n/a（未提供行级证据契约）` 仅作系统功能属性展示，**严禁用于论证“分阶段提升了证据支持质量”**；“细粒度分阶段与独立对齐/验证提升证据定位率与语义支持率”的因果检验，**唯一锚定在共享同一行级证据契约的 `Ours-Full`（×3）对 `Ours-2Stage`（×3）同契约消融对照上**。
- **虚构实体**：不单列指标。评测范围以名称入窗为准，原书从未出现的编造实体不进入评分；名称出现但并非真实体的实体（泛称、碎片）由实体匹配判为未命中，计入实体严格精确率的假阳性；关系端点没对上的比例见前置端点对匹配率。2026-12-01 撤销原“虚构端点率”，理由见文末修订记录。
- **成本**：tokens/调用次数/墙钟/金额（显式标注 `"currency": "CNY"` 及 `cny` 字段，保留 `usd` 键向后兼容），按阶段分解；作答/裁判/预标注三口径分列。
- **统计、轮间噪声门槛与池化敏感性（M14/M15/M16）**：比例报 Wilson 95% CI；E1 开放抽取 P/R/F1 的置信区间与双系统差值检验采用 32 个连续页块窗口上的**成对块重采样 Bootstrap**（`stats.paired_cluster_bootstrap`，完整保留系统侧可变假阳性波动，严禁套用封闭集布尔 bootstrap）；多轮系统每一轮各做一份段级分解，重采样后各轮分别重算 F1 再对轮取均值，区间的中心因此就是表里的多轮均值，出表时程序核对两者一致；区间与 p 值只反映窗口段抽样带来的不确定性，不含轮间波动；固定题本（E3 120 题、E1 金标召回项、事实保留评分原子主张集）配对比较用 McNemar / Wilcoxon；多重比较**按指标族** Holm 校正（族=E1 图结构评分（实体）/图结构评分（关系）/事实保留评分/证据各自为一族，E3 六指标各自为一族——不跨实验合并族）。**消融轮次与噪声门槛（M14）**：核心流程粒度消融 `Ours-2Stage` 与 `Ours-Full` 均独立运行 **×3 轮** 报均值与标准差；单轮阶段模块消融（`Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext`）宣称有效掉点时，其点估计降幅 $|\Delta|$ 必须超过 `Ours-Full` 三轮极差噪声上界 $\Delta_{\text{noise}} = \max_r F1_r - \min_r F1_r$ 且成对段聚类 Bootstrap 经 Holm 校正后的双侧 p 值小于 0.05（比“95% CI 不跨零”更严），否则归为轮间波动不显著；两个条件里任何一个缺数据（统计层没算出 p 值、锚点不足两轮）都判“无法判定”，不默认通过，差值的方向随裁定报出（升幅超过极差不记作“模块有效”）。消融差值按描述性结果报告：锚点极差只由三轮得出，估不准轮间波动；段级检验的 p 值也不含轮间波动，不作为对轮间波动的显著性结论（2026-12-01 裁决：门槛保持三轮极差不变）。单盲池化合入新实体时自动向全部参评轮次按窗口同步传播精确名称配对。

E4 稳定性指标族（2026-11-27 全局减负整合版，M17/M18）：
- **最终交付物重复重跑稳定性（M18，直接复用 E1 `Ours-Full` ×3）**：不再单跑停留在 S2/S3 中间表的 `E4/repeat`，由 `stability --deliverable-runs` 对 `Ours-Full` 三轮最终书内交付物（`entities.csv` + `relations.csv`）做离线精确名称/别名实体一对一配对，报告轮间 `entity_matched_fraction`（mean/min）、映射后三元组 `relations_jaccard`（mean/min，双空并集记 `None` 严禁记 `1.0`）、窗口金标 F1 轮间标准差及成本波动 n/mean/std（pstdev）。
- **中性扰动不变性**：`reflow` / `headers` / `footnotes` × `p1` / `p2` 六个第 7 章闭卷隔离沙箱（`prepare_e4` 组装 6 个沙箱），以 `Ours-Full/r1` 自动切出的第 7 章书内子图（`baseline_chapter=7`）为基线；不变性口径 = `entity_matched_fraction`（`confirmed==true` 计入分子，分母 `max(|基线第7章书内实体|, |扰动实体|)`）+ 映射后关系 Jaccard。扰动前后的实体配对由 `python -m experiments.expkit.stability.perturb_match` 离线生成，保留配对数与未确认数随报。
- **跨模型协议驱动验证（M17，并入 E1 双模型主表 6.D1）**：取消无金标锚点的 `E4/crossmodel` 中间表 Jaccard，改由 E1 的 `DeepSeek-V4.1-Flash-1017` 与 `glm-5.3` 双模型轨 `Ours-Full` 在窗口金标上的同口径得分及跨轨交付物重叠度检验“方法由协议驱动而非模型特异”。
- **边界**：稳定≠正确——E4 全部指标不构成正确性主张，与 E1/E3 分开呈现。

E2 全书建成库五层抽样审计指标族（`scoring/audit_score.py`）：
- **样本精确率 + 母体分层加权无偏估计**：对 `entities`(200) / `statements`(300) / `relations`(300) / `decisions`(200) / `fields`(250) 共 1,250 行样本，同报样本比例（附 Wilson 95% CI）与按 `_meta.json` `strata_population` 反加权的 Cochran 分层总体估计（附有限母体校正 95% CI），消除 `decisions` 与 `fields` 固定配额非等概抽样偏差。
- **双源分口径与跨源零污染率**：对 `relations` 与 `fields` 单列 `origin=book` vs `origin=external` 独立准确率，并报告 `fields.origin_correct`（来源口径无混写率），与 E1 `external_expansion` 闭环验证有界扩展纪律。

E3 六主条件 + 扩展验证条件主指标（M8/M9/M10/M11 方案 A：语料、检索索引与题集三者 100% 统一收敛至**第 7+15 章**；六主条件 `ClosedBook` / `BookRAG` / `KB` / `BookPlusKB` / `GraphRAG` / `LightRAG`；可选扩展对照 `KB-Enriched`；`ClosedBook` 采用独立闭卷提示词 `qa_answer_closed.md`；`BookRAG` 与 `KB` 检索索引均加 `--chapters 7,15` 构建并去重分节副本）：
- **独立题源与自然题面（M8/M9）**：120 道题由 `qa_gen --gold-dir` 从独立于被测 `04-knowledge/tables` 的窗口金标（`Stage1-Dryrun` 用 `adapted-synth-draft`、`Stage2` 用人工审定的 `gold/adjudicated`）及第 7、15 章原文确定性生成，题面使用原书自然实体名（彻底消除 `KB` 特有的 `中文名（English name）` 词汇匹配特权）；多跳题优先选取双边来自不同段落的**跨段关系整合题**（`provenance.cross_segment=true`）作正面能力测试；无据题在排除全部金标边/断言后进一步扫描第 7、15 章全文验证零同段/相邻段共现，并在 `Stage2-Gold` 经人工对照两章原文终审确认。
- **单跳正确率（规则判分）**：归一化等值（折叠内部换行与多空白，支持前导定冠词 `the ` 剥离等价匹配，配合 `qa_lint.py` 题集检查）或词边界包含（`_is_wordish`，汉字经 `isalnum` 覆盖）；答案键收全金标为这道题给出的所有正确答案——题面问的是同一端、同一谓词的各条关系都是答案，对称谓词不分方向，答其中任何一个都得 1 分，同一道题只出一次；同时单列有据题上的拒答率（`refusal_rate`）与实质答错率（`wrong_answer_rate`），Wilson 95% 区间随报。
- **多跳正确率**（GEval `multi_hop_correctness`，rubric=语义等价/部分正确 0.5/错误 0）：双裁判独立评，$|Δ|>0.5$ 或 0/1 翻转入 `disputes.csv`（`Stage1-Dryrun` 只记录，`Stage2-Eval` 统一处理）。
- **限定保留率**（裁判逐项判语义保留，省略或改确定语气=未保留）。
- **无据断言忠实度**（DeepEval `FaithfulnessMetric` 对**条件检索上下文**）：**空上下文一律跳过（`ClosedBook` 为其特例）**——闭卷无 grounding 语义可判，`summary` 记 `skipped` 与理由；该指标只在有上下文条件间比较。
- **无据题正确拒答率**（规则层 11 模式表判定 refusal，模式表为分母口径的一部分）。
- **引证有效率**（可解析 span ∧ 裁判判相关）：无引用标记的题不进分母；只对检索上下文带逐条文件与行号来源的条件计分（`BookRAG` / `KB` / `BookPlusKB`）；`GraphRAG` / `LightRAG` 交出的检索上下文是一整块没有逐条来源的文字（`matrix.yaml` 标 `span_degraded`），引用标记无从定位，这一项对它们标 `n/a`、不进分母、不调裁判，也不与带来源的条件并比；引用序号越界（上下文无该条目）不计入。
- **McNemar 配对**（b,c 格）：同题集跨条件两两比较。

## 分母口径

- **E1 `synth-draft` 合成口径**：合成草稿 `synth-draft`（`Stage1-Dryrun` 评分用，非金标）分母 = 双模型（`draft_a`/`draft_b`）一致项；分歧项进入并集审定表供 `Stage2-Gold` 人工审定。`Stage1-Dryrun` 数字不进论文，论文数字只来自审定金标 `experiments/data/gold/adjudicated` 及单盲池化后的 `experiments/data/gold/pooled`。E1 草稿分歧率披露口径为「单发抽取器 vs agent 抽取器候选重叠率」（两侧不可交换，不作标注难度解读）。
- **E4 分母**：`deliverable_repeat` 复用 E1 `Ours-Full` 三轮最终书内交付物，两两比对实体配对率与三元组 Jaccard（双空并集返回 `None`，不记 `1.0`）；`perturb` 六变体全程在闭卷隔离沙箱（`prepare_e4`）中运行第 7 章，基线由 `Ours-Full/r1` 按 `baseline_chapter=7` 自动切出第 7 章书内子图（`confirmed` 计入、`max` 侧实体数）。
- **E3 分母**：语料、索引与题集统一限定于**第 7+15 章**（论文结论显式限定于两章评测地盘）；单跳=50 题、多跳=35（优先跨段整合题）、限定=15、无据=20（quota 冻结，`seed=7` 120/120 无缺口）；**有据题（100 题）100% 取自独立窗口金标且对应 `07_CHP-7.md` / `15_CHP-15.md` 行号跨度可解析**；无据题（20 题）要求无任何金标边/断言、无同段共现且在第 7、15 章全文无同段或相邻段共现，并经 `Stage2-Gold` 人工核验两章原文。主条件 `BookRAG` 与 `KB`（`--kb-scope book`）均传 `--chapters 7,15` 构建，与 `GraphRAG` / `LightRAG` 共享完全相同的两章信息源；扩展对照 `KB-Enriched` 传 `--kb-scope all --chapters 7,15`。`Stage2-Gold` 人工审定可改题面措辞、不得改事实与端点；窗口金标别名表参与判分。`faithfulness` 分母=有上下文条目的题；引证有效率分母=带 `[n]` 标记且该条目存在的引用（只对检索上下文带逐条来源的 `BookRAG` / `KB` / `BookPlusKB` 计分；`GraphRAG` / `LightRAG` 标 `n/a`，不进分母）；`qualifier` 分母=`qualifiers_expected` 非空的题。
- **裁判与作答成本**：作答/检索成本进 `experiments/data/runs/qa/.../cost.jsonl`，裁判成本进 `experiments/data/output/scores/<version>/e3/judge/.../judge-cost.jsonl`——论文成本表分开报，不混算；`LightRAG` 关键词抽取按其 `usage.json` 单列。`cost.jsonl` 的 `usd` 字段实为人民币（CNY）计价（`models.json` 价格单位 ¥/1M tokens），全系统同单位，论文成本表注明计价货币为 CNY。
- **重排降级口径**：`BookRAG` / `KB` / `BookPlusKB` 检索走本机 vLLM `bge-reranker`（`:8001`，embed top-20 → rerank top-5）；服务不可用降级 embed 序并在 `contexts.jsonl` `meta` 显式披露（`rerank: "skipped(…)"`），不静默。
- **`score_relations` 6.D2 + M1 分母口径**：主表无向端点对分母=窗口内金标关系按无向对 `{subj, obj}` 去重后的唯一对数（开发期合成草稿实测：359 条金标关系去重为 **345** 对，`gold_pair_merged=14`；正式数字以审定金标为准），Precision 分母=系统在窗口内去重后的无向端点对数（同一对实体的多条边只算一对，关系条数只作描述）；三元组补充表仅在接受词表系统（`Twostage`、`SingleShot-Contract`、`Ours-*`）上报全量金标分母与两端已对齐条件分母（`aligned_triplet`），`Onestep` / `GraphRAG` / `LightRAG` 标 `n/a（未使用受控词表）`；对称谓词在严格级与宽松级均按无向端点集配对。
- **`GraphRAG` 框架基线边界与受控容忍**：产物边界=`finalize_graph` 产物（`entities/relationships/text_units` parquet）；社区报告步骤在 DeepSeek 端点确定性失败（`json_schema` `response_format` 被拒），计分不依赖社区报告，运行器对全部 ERROR 可归因社区报告链的情形受控容忍并双披露。

## 当前冻结配置摘要

- **主投刊物与声明式实验矩阵真源**：主投 *Expert Systems with Applications*（ESWA）；参评系统、模型轨、轮次与词表/证据契约唯一真源见 `configs/matrix.yaml`，消融裁剪规格见 `configs/ablations.yaml`（由 `expkit/matrix.py` 自动校验与 `models.json` 一致）；论文汇总表与成对统计检验（段级成对 Bootstrap CI、McNemar、指标族内 Holm 校正、M14 消融极差门槛）由 `scoring/report_tables.py`（或 `python -m experiments report`）统一生成。
- **版本**：迭代期不钉版本，版本以仓库 tag 为准（见 [experiments/README.md](../../experiments/README.md)「版本、复现与数据入库」）。
- **模型角色配置（`configs/models.json` `roles`）**：
  - `deepseek` 模型轨（版本代号 `DeepSeek-V4.1-Flash-1017` 记 `snapshot_id`；端点 API id 为 `deepseek-flash`，`model` 字段填此 id）：`onestep_main` / `singleshot_contract_deepseek` / `twostage_main` / `graphrag_index` / `lightrag_index` / `ours_deepseek`（¥2/8 per 1M tokens）；
  - `glm` 模型轨（`glm-5.3`，其版本代号本身即唯一版本，写入 `snapshot_id` 即可；`model` 填端点接受的 id）：`ours_main` / `singleshot_contract_main` / `onestep_glm` / `twostage_glm`（经本机 `claude -p` 执行）及框架索引角色 `graphrag_glm` / `lightrag_glm`（经 OpenAI 兼容端点 `GLM_API_KEY` 执行，统一 ¥8/28 per 1M tokens）；问答作答角色 `answer_open` / `answer_closed` / 草稿角色 `draft_b` 同样走 `claude -p` 执行 `glm-5.3`；
  - 双裁判：`judge_a` = `claude -p` 执行 `glm-5.4`（¥8/28 per 1M tokens），`judge_b` = `agy -p` 执行 `gemini-4-hydrogen`（¥10.8/54.0 per 1M tokens）；
  - 单发草稿与匹配辅助：`draft_a` / `match_assist` = `deepseek-flash`；
  - 向量与重排：`embed_unified` = 本机 vLLM `bge-m3`（`:8000/v1`，1024 维，`send_dimensions=false`，0 价），`rerank_unified` = 本机 vLLM `bge-reranker-v2-m3`（`:8001`，0 价）。
- **框架与裁判**：`configs/frameworks.json`（`graphrag 3.3.0`、`lightrag-hku 1.5.7`）；`configs/judges.json`（异源双裁判的名单、校准门槛 `0.85`、多跳正确率与忠实度两个裁判指标的及格线 `0.5`、分歧间隔 `0.5`；配置里的每个键都有代码读，多出来的键读取器会报错）。DeepEval 的版本钉在 `pyproject.toml` 的 judge extra（`deepeval==4.3.3`）；裁判经无头 CLI 通道执行、不下发采样参数，实际设置由运行记录如实写出。
- **受控谓词表**：`configs/predicates.json` v12（81 个单向规范谓词，73 个展示反向名转入 `inverse_display_only`）。
- **运行器参数**：`Twostage` `chunk_chars=10000`（纯字符窗）。

## 口径修订记录

正式跑批开始前改过的口径，逐条注明改动时是否已经见过该指标的数值。冻结后只许在此追加，不改上文的历史条目。

- **2026-12-01（实现审查四项反馈的修复）**。改动时在盘的状态：没有正式运行（`data/runs/` 为空）、没有审定金标、没有任何评分与报表产物；只见过开发期空跑按旧口径出的数（基于已清理的单层试跑与未审定草稿，不进入论文）。四项改动的依据都是指标定义与实现审查，不是看数之后的选择。
  - **窗口归属统一为一条规则**：此前 `Onestep` 按名称是否出现在窗口文本判定，其余系统按各自自报的块、段溯源判定，同一实体在不同系统上“是否在窗口内”的标准不同，精确率分母因此不可比。改为全部系统只看冻结原文：实体的名称出现在窗口原文即入窗，关系两端实体都入窗即入窗。已知局限：窗口外的同名实体会被计入。段级 Bootstrap 里假阳性落在哪一段，同样不再读自报溯源。
  - **端点对精确率分母改为去重端点对数**：此前金标侧按去重端点对计，系统侧却按关系条数计，同一对实体写三条边会被多扣两次，写得多细会影响这一项，与“谓词无关、全系统可比”的指标定义不符。改为两侧都按去重端点对计；每对平均边数只在结构属性栏披露。
  - **段级 Bootstrap 计入全部轮次**：此前只用首轮，与表里的多轮均值对不上。改为各轮分别计入后对轮取均值，出表时程序核对区间中心与表内均值是同一个数。
  - **消融裁定缺数据时判“无法判定”**：此前缺 p 值也算通过。改为两个条件缺任何一个都不默认通过，并报出差值方向。裁定第二个条件的写法同时与实现对齐：上文原写“95% CI 不跨零”，实现用的是 Holm 校正后的 p 值小于 0.05，更严；按实现对齐，不改实现。
  - **噪声门槛保持三轮极差不变**（口径没改，记下读法）：实现审查反馈提议改用标准差，不采纳，因为三轮的标准差同样估不准轮间波动。消融差值按描述性结果报告，段级检验的 p 值不作为对轮间波动的显著性结论；若论文要对“模块有效”下显著性结论，须先把模块消融补到多轮再另定轮间层面的比较方法。
- **2026-12-01（第二次全面审查后的两处口径处理）**。改动时在盘的状态与上一条相同：没有正式运行、没有审定金标、没有任何评分与报表产物；这两项见过的数只有开发期空跑里恒为 0 的值。两处改动都依据指标定义与实现审查，不是看数之后的选择。
  - **撤销“虚构端点率”**：raw 口径把系统自己声明的实体都算作有据，只有悬空引用才计数，所以恒为 0（2026-11-26 设计审查的次要问题第 3 条已指出并建议删除）；refined 口径原本为了抓“名字在原书里根本不出现的幽灵实体”，而评测范围已改为按名称入窗，这类实体进不了评测范围，该口径也就失去了对象。评测范围内剩下的可疑实体是“名称出现了但不是真实体”（泛称、碎片），这正是实体匹配要判的，已计入实体严格精确率的假阳性；关系端点没对上的比例由前置端点对匹配率承担。因此不另造新指标，统计指标族相应去掉幻觉一族；E3 问答里的无据断言率与无据题正确拒答率不在此列，照旧。
  - **引证有效率对无逐条来源的条件标 `n/a`**：`GraphRAG` / `LightRAG` 交出的检索上下文是一整块没有文件与行号的文字，答案里的引用标记无从定位到原文。此前实现把“定位不到”直接记成无效，这两个条件因此恒为 0，等于把“不提供可定位出处”算成了“引证全部无效”，违反“无对应契约的基线标 `n/a`、不混算成 0 分”的约定。上文原写的“整块上下文作为被引对象”没有实现；实现它得到的也只是“为这道题检索来的上下文是否相关”，与其他条件不可比，所以不实现。改为按 `matrix.yaml` 的 `span_degraded` 标记处理：规则层的引证可定位率与裁判层的引证有效率对这两个条件都不计算、不调裁判、不进任何分母，论文表里印 `n/a`。研究问题里“引证更可靠”的比较对象是本知识库、原文检索与两者合并，不受影响。
- **2026-12-02（单跳题的答案键收全正确答案）**。改动时在盘的状态：没有任何 E3 作答与裁判评分产物，没见过单跳正确率的数值；见过的只有开发期空跑题集的答案键本身。改动的依据是对出题器与题集检查的缺陷排查，不是看数之后的选择。
  - **答案键收全同一道题的所有正确答案**：此前单跳题以一条关系为单位出题，答案键只收这一条关系的答案端。同一幅画金标记了两位作者时，只答其中另一位会被判错；题集检查里对应的那道检查读的是出题器从不写的字段，所以从未报过。改为：题面问的是关系的一端，问同一端、同一谓词的各条关系都是这道题的答案，对称谓词不分方向，答其中任何一个都得 1 分；同一道题只出一次。出题器与题集检查共用同一条规则，检查对不上时点名，不悄悄跳过。
  - **被否定的关系不出有据题、也不算答案**：`polarity=negated` 是原书否认这件事，此前出题器没有排除它（在盘空跑金标 359 条关系里有 1 条）。三类有据题（单跳、多跳、限定）都不再从被否定的关系出题。
  - **在盘空跑题集已按新规则重新生成**（同一种子）：120 题的编号、题面与首选答案都没变，只有 5 道单跳题多收了同样正确的答案；重新生成前用修好的检查查出这 5 道，重新生成后为 0。
