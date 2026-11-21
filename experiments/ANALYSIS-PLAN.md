# 实验分析计划（真实运行前冻结）

状态：DRAFT——按 spec §2 红线 5，本文件须在 Phase 0 全矩阵运行前冻结为 FROZEN。

## 指标族与主检验

E1 六系统主指标（spec §5.4，计划 4 补齐，2026-11-06）：
- 实体：P/R/F1（类型+边界均正确）、类型准确率、边界错误分类（合并/分裂/
  错型/虚构）。
- 断言：断言检测 P/R、限定保留率。**口径（schema v2，2026-11-20）**：断言层
  含关系主张与既定属性主张（obj=明确属性值）；纯品质/技艺评价、修辞描绘、
  无实体主语叙述不属提取目标（S 系 "authorial generalization" 类评价主张
  按超范围计）；限定（否定/推测/转述/时间等）自由键记于 statements，
  保留率由裁判层语义判定（diff 不比对自由文本）。
- 关系：严格 F1（端点+谓词+方向，键=(端点对, 谓词)——同端点对多谓词拆开
  计，见分母口径已决条）、宽松 F1（端点+相容谓词贪婪一对一）、限定正确率。
  **口径（schema v2）**：窗口金标关系 = 派生视图（subj/obj 均组引用的主张
  经 `synth/deriver` 派生、限定随行；损耗计数披露于 derive-meta.json）——
  关系 recall 是断言 recall × 端点链接率的派生视图，论文如实声明；关系层
  只覆盖实体-实体边（属性主张入断言层分母、不入关系分母）。
- 证据：证据定位率（所引跨度可检索）、证据支持率（跨度语义支持该事实）——
  论文头条指标；裁判层 judge_layer.score_e1，0c 编排调用。
- 幻觉：虚构端点率，raw 与 refined 双报（见分母口径已决条）。
- 成本：tokens/调用次数/墙钟/金额（CNY 计价，见分母口径成本条），按阶段
  分解；作答/裁判/预标注三口径分列。
- 统计与校正：比例报 Wilson 95% CI，F1 用 bootstrap CI；E1 各系统、E3 各
  条件同题配对比较用 McNemar（b,c 格）；多重比较**按指标族** Holm 校正
  （族=E1 实体/断言/关系/证据/幻觉各自为一族，E3 六指标各自为一族——不
  跨实验合并族）；消融（S-S3/S-NoEvidence/S-ContextRules 对 S-Full）掉点
  报告效应量（百分点 + CI），不只报 p 值。

E4 稳定性指标族（计划 4 冻结，2026-11-06；spec §9）：
- 重复重跑：第 7 章 S2(+S3) ×3 轮（run_id r1-<date> 起）；四集
  （mentions[首列 name] / statements[statement_id] / identity-groups
  [group_key] / relation-candidates[cand_key]）组内两两 Jaccard，每集报
  pairwise + mean/min；成本波动 n/mean/std（pstdev）。
- 中性扰动：reflow/headers/footnotes ×v1/v2 六配置（确定性、语义保持由
  装置测试约束），BASE=repeat/r1 同配置；不变性口径 = entity_matched_
  fraction（matches 中 confirmed==true 计入分子，分母 max(|基线实体|,
  |扰动实体|)）+ 映射后关系 Jaccard（(subj,pred,obj) 三元组，未获映射的
  端点保留原 ID 参与比对）。
- 跨模型复制：e4_cross 角色同 pipeline 跑第 7 章 S2 ×1，与基线组按同一
  四集 Jaccard 对比 + 成本差，报分歧画像——证明方法协议驱动而非模型特异。
- 边界：稳定≠正确——E4 全部指标不构成正确性主张，与 E1/E3 分开呈现。

E3 六条件主指标（计划 3 冻结，2026-11-06）：
- 单跳正确率（规则判分）：归一化等值或词边界包含（`_is_wordish`，汉字经
  isalnum 覆盖）；Wilson 95% 区间随报。
- 多跳正确率（GEval `multi_hop_correctness`，rubric=语义等价/部分正确 0.5/
  错误 0）：双裁判独立评，|Δ|>0.5 或 0/1 翻转入 disputes.csv（0c 只记录，
  1b 统一处理）。
- 限定保留率（裁判逐项判语义保留，省略或改确定语气=未保留）。
- 无据断言忠实度（DeepEval FaithfulnessMetric 对**条件检索上下文**）：
  **空上下文一律跳过（C1 为其特例）**——闭卷无 grounding 语义可判，summary
  记 skipped 与理由；该指标只在有上下文条件间比较。
- 无据题正确拒答率（规则层 11 模式表判定 refusal，模式表为分母口径的一部分）。
- 引证有效率（可解析 span ∧ 裁判判相关）：无引用标记的题不进分母；C5/C6
  框架上下文无逐条 span——上下文条目整体作为被引对象（降级口径，条件间
  不可与 C2–C4 直接并比）；引用序号越界（上下文无该条目）不计入。
- McNemar 配对（b,c 格）：同题集跨条件两两比较，配对口径见 spec §8。

## 分母口径
- [E1 v0 合成口径·计划 4] 合成草稿 v0（Phase 0c 评分用，非金标）分母 =
  双模型（draft_a/b）合成**一致项**（disagree_fields 为空）；分歧项排除出
  分母并披露 disagreement_rate（expkit.synth.diff 逐层），不冒充人工审定金标。
  matches 草稿在 v0 下 confirmed 预置 true（待 1a 人工复核，仅装置走通用；
  v1.0 审定后重算）——0c 数字不进论文，论文数字只来自审定 experiments/data/gold/v1.0。
- [E4 分母·计划 4] 四集 Jaccard 分母=两轮首列 ID 键并集（空并集记 1.0，
  仅两空集情形）；扰动不变性分母见指标族条（confirmed 计入、max 侧实体
  数）；跨模型对比不设"应相同"预期值，只报观测 Jaccard 与成本差。
- [E3 分母] 单跳=50 题、多跳=35、限定=15、无据=20（quota 冻结，seed=7 干跑
  120/120 无缺口）；题面为谓词组轮转模板生成，**模板化风险已知**：1a 人工
  审定可改题面措辞、不得改事实与端点（边界冻结）；金标别名表参与判分。
- [E3 分母] faithfulness 分母=有上下文条目的题；引证有效率分母=带 [n] 标记
  且该条目存在的引用；qualifier 分母=qualifiers_expected 非空的题。
- [裁判成本] 作答/检索成本进 experiments/data/runs/qa/…/cost.jsonl，裁判成本进 experiments/data/output/scores/<v>/
  judge-cost.jsonl——论文成本表分开报，不混算；LightRAG 关键词抽取走框架
  内部通道不进 sink，Phase 0b 按 lightrag usage.json 单列。
- [reranker 决定] C2/C4 检索 = 本机 vLLM bge-reranker（:8001，embed
  top-20 → rerank top-5）；服务不可用降级 embed 序并在 contexts meta 与
  产物显式披露（`rerank: "skipped(…)"`），冒烟已实测降级路径；降级不静默、
  不阻塞其余条件。
- [模型占位] judge_a/judge_b/answer_open/answer_closed 装置期一律 deepseek
  占位，models.json roles 为唯一切换点（代码无硬编码模型名）；终评模型矩阵
  （裁判目标含 GPT，双裁判异源）在 Phase 0b 冻结时经用户确认后切换。
  草稿侧 2026-11-21 起方法异构：draft_b 固定走本机 claude -p（零工具无头，
  模型 glm-5.3，prices ¥/1M in/out=8/28 已补），不随终评矩阵切换；
  draft_a/e4_cross 仍占位待切。E1 分歧率披露口径随之改为「单发抽取器 vs
  agent 抽取器候选重叠率」（两侧不可交换，不作标注难度解读）。
- [已决·计划 4] 幻觉端点 grounded 精化落地（2026-11-06）：refined 口径 grounded = 金标实体 ∪ {系统实体：confirmed 匹配金标 或 name.casefold() 见于第 7/15 章文本}——B0 幽灵实体由此入分母（B0 运行器为未声明关系端点自动补幽灵实体，旧 grounded=gold∪run声明 口径下 rate 结构性为 0，raw 口径保留同报、两行并读）；CLI `--grounded-refine`（需 `--sources`）。
- [已决·计划 4] score_relations 同端点对拆键落地（2026-11-06）：严格级键=(端点对, 谓词)，金标精确三元组重复合并、计数入 gold_triple_merged 披露（真实金标 2,641 行含 126 组重复端点对，formal 子集 2,589 行 = 121 组，与基础层读数一致；重复合并不重复计分母）；宽松级=端点对+方向+相容谓词贪婪一对一消费；方向反转两级不计 TP；旧的同端点对重复 raise 守卫移除。真实审定金标首次流经评分（Phase 1b）时复核合并计数。
- [已决·schema v2] 窗口标注两层 + 关系派生视图（2026-11-20，三子智能体评审
  + 三轮试点定稿）：金标窗口标注只标 mentions + 结构化 statements（subj 须
  特定实体/概念；关系 obj=组引用、属性 obj=明确属性值；pred 受控 98 表
  ∪ unmapped；代词不列 mention；一句多主张拆多条）；独立 relations 标注层
  取消（其信息可推导或属审定产物，保留则同一事实双计分歧）；关系金标 =
  `synth/deriver` 派生（损耗披露 + unmapped 关系列队 + 人工补边出口）。
  18 判定案例回归集 tests/fixtures/extract-regression-cases.json
  （EXTRACT_REGRESSION_API=1 复跑）。原"E1 关系限定正确率答案键接线"随
  派生边限定随行自然解决，评分侧接线在 0c 编排落。
- [成本口径] cost.jsonl 的 usd 字段实为人民币计价（models.json 价格单位 ¥/1M tokens，2026-11-05 冻结）；全系统同单位、跨系统比较不受影响。论文成本表与方法节注明计价货币为 CNY，不改字段契约（NUM 五键稳定）。
- [豁免记录] B2 受控容忍的传播绑定（请求级条目凭"相邻调用方条目归因+末尾异常行逐字相同"随之归因）存在理论过宽路径（不同工作流异常行完全一致且仅中间件独报时）；真实 BadRequestError 带 request_id 可区分、无关失败通常另有含索引帧的条目会杀死容忍，风险接受，Phase 0b 首轮真实运行后复核归因计数。
- [框架基线注记] B2（GraphRAG）产物边界=finalize_graph 产物（entities/relationships parquet）：社区报告步骤对 DeepSeek 确定性失败（json_schema 型 response_format 被拒，配置层无规避开关），B2 计分不依赖社区报告，运行器受控容忍该失败并双披露（spec §5.1/§13、experiments/runners/smoke.md 修复记录，2026-11-06）。

## 冻结记录
- 输入 manifest：configs/inputs-manifest.json（Task 3 生成）
- SUT 配置快照（计划 2 冻结完毕，2026-11-05/06）：
  - models.json @0fb26f8f：chat 三角色（b01_main/index_cheap/match_assist）统一
    deepseek-flash（DeepSeek 端点，¥/1M in/out=2/8）；embed_unified=本机 vLLM
    bge-m3（localhost:8000/v1，1024 维，免计费，send_dimensions=false）；
    密钥 .env 自动装载 @ea2777bd。
  - frameworks.json：graphrag 3.3.0（官方 CLI 路线）、lightrag-hku 1.5.7（库调用路线）。
  - predicates.json v11：98 谓词（relation-domain-range.yml 派生，方向五态）。
  - 运行器参数：B1 chunk_chars=10000（纯字符窗；2026-11-21 用户裁决由 3000 调大——3000 窗 r1 实测单轮 ¥14.75≈44×B0，后经诊断修正归因为思考 tokens 计费占 ~95%、B0–B3 角色随裁统一 thinking=disabled，该轮封存为 runs/B1/_pilot-3000chars-20261121 不入正式产物，详见 spec §13 当日两行决策记录）；B2 产物边界=finalize_graph
    （受控容忍社区报告失败，@ea2777bd）；B0–B3 CLI 入口统一 inputs-manifest 预检。
- QA/裁判装置快照（计划 3 冻结，2026-11-06）：
  - deepeval==4.3.3 钉死（judge extra）；JudgeLLM 适配 `.generate(prompt,
    schema=Model)` 契约（26 调用点实测核对），GEval 全部 async_mode=False。
  - models.json roles 增 judge_a/judge_b/answer_open/answer_closed（deepseek
    占位，¥/1M in/out=2/8）+ rerank_unified（本机 bge-reranker :8001，0 价）。
  - judges.json：双裁判、temperature 0、阈值（校准 0.85/faithfulness 0.5/
    multi_hop_correctness 0.5）、分歧 gap 0.5；裁判校准装置 threshold 取自此。
  - qa-templates.json 9 谓词单跳模板 + 多跳/限定/无据生成口径；题集 seed=7
    干跑 120/120（meta 含 tables_sha256 与映射 skips：7 歧义、2,352 未匹配）。
  - 真实 API 冒烟（runners/smoke-qa.md）：全链 ≈¥0.05，C5 契约=GraphRAG
    output 目录（含 entities.parquet）。
