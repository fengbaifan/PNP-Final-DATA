# 抽取格式与金标结构外部调研（2026-11-22 至 11-23）

参与：用户 × Claude Code 会话（experiments 分支）。触发背景：2026-11-22 用 draft_b 单侧草稿走通「金标 × B0–B3 基线 → E1 指标」评分链后，暴露四类口径问题（匹配器不对称、精确率被压低、关系不可比、span 行号异常）；用户假设主因在抽取格式设计或金标数据结构设计，要求先充分调研外部热门/高引项目（含 2024–2026 最新工作），再回头分析本项目设定是否需要优化。本文是两轮调研（经典基线 + 2024–2026 补充）的完整记录与对照分析，**所有优化建议均为待裁决项，未实施**。

术语约定（首次出现随文解释）：**金标** = 评分用的正确答案集；**S 系** = 本项目 S0–S7 语义流水线（被评主角）；**B 系** = 四条对照基线（B0 朴素一次成型、B1 常规两阶段抽取、B2 微软 GraphRAG 框架索引、B3 LightRAG 框架索引）；**E1/E2/E3/E4** = 构建/质量审计/下游问答/稳定性四组实验；**draft_b** = 金标草稿的 agent 侧抽取通道（本机 claude CLI 无头 + glm-5.3，与单发 API 的 draft_a 构成方法异构双草稿）；**窗口** = 第 7/15 章开头连续已复核段的原文标注地盘（20+17 段，E1 召回率分母）；**schema v2** = 2026-11-20 定稿的两层窗口标注格式（mentions 提及层 + 结构化 statements 断言层，关系金标由断言派生）；**span** = 提及/断言在段内的原文定位。引用约定：正文以 [R#] 指向第 7 节的编号条目，条目按正文首次出现顺序排列。

## 1. 本项目实证基础（调研要解释的对象）

2026-11-22 全量抽取（37/37 段、¥35.62、六类校验零非法）与评分链走通后，机械核验得到以下事实，是本次调研的问题来源：

| # | 症状 | 量化证据 |
|---|---|---|
| ① | 匹配器不对称 | 评分用 NFKC 大小写归一的名称精确匹配；金标实体为原文表面名，B3（名即原文串）天然占优，B0/B1 输出规范名（如 Don Antonio Ruffo）对金标短名（Ruffo）记漏报 |
| ② | 精确率被压低 | 金标只覆盖窗口（37 段），B 系跑全章 → 窗口外产出全部计为误报，对所有系统方向一致、比例不等（B2 的 1,549 实体宇宙被压得最狠） |
| ③ | 关系不可比 | strict 三元组真阳性全线 0–6：端点需双侧名称匹配（匹配率 21–44%）× 金标 25% 边为 unmapped 空谓词 × B2/B3 谓词为自由文本（需裁判层映射，未跑）× 方向未裁定 |
| ④ | span 异常 | 行号标称逐字命中率仅 26.3%；逐段最优平移分析：22/37 段 +1 行、14 段 0、1 段 -2（模型大体按 0 基计数，与页标行无干净对应）；+1 修正后 68.2%；91.6% 提及文本逐字在段内（可机械重锚），8.4% 为改写 |

另两项金标质量量化：statement.text 逐字来自段原文 93.9%（引号形态归一后）；962 个金标实体名中 220 个（23%）是其他金标名的子串（表面名合并 ≠ 实体同一，真实实体数被高估）。

## 2. 经典基线调研（2017–2023 高引项目）

| 项目 | 引用量级 | 实体身份 | span 编码 | 关系层 | 评测口径 |
|---|---|---|---|---|---|
| DocRED [R1][R2]（文档级关系抽取事实标准，ACL 2019） | 数千 | 共指簇：vertex 挂全部提及，跨句 | 句号 + 字符偏移，机械可验证（切片 == 提及文本） | 封闭 96 谓词；三元组挂证据句号 | (头,关系,尾) micro-F1，端点按簇对齐不经名称 |
| TACRED [R3][R4]（句级关系抽取标准，2017；Alt 等 2020 修订） | 数千 | 主宾实体带类型与 span | 字符偏移 | 封闭谓词表 | 严格 micro-F1（边界+类型） |
| ACE 2005 [R5] / OntoNotes [R6]（经典信息抽取） | 数千 | 实体 = 提及簇 | 字符偏移 | 关系/事件锚定提及 | MUC/B³/CEAF 等共指簇级评测指标 |
| UIE [R7]（统一信息抽取，ACL 2022） | 886+ | SEL 结构化抽取语言（spotting 找实体、associating 连关系） | 文本即结构（生成式） | schema 提示统一 | 沿用各基准口径 |
| GLiNER [R8]（零样本通用 NER，NAACL 2024） | 数百 | 平坦 span 列表 | token 索引 [start, end, label] | — | 贪心 span 匹配 |
| RE-DocRED [R9]（EMNLP 2022） | 226+ | 同 DocRED | 同 DocRED | 同 DocRED | 见下方金标完备性教训 |

评测口径与标注实践的三条领域共识：其一，span 一律用偏移量（字符或 token）且验证器机械核验切片与字符串相等，无人使用无编号行号——LLM 计数与定位不可靠是已研究对象 [R10][R11][R12][R13]；其二，实体身份 = 共指簇，系统与金标对齐走提及重叠/偏移而非名称字符串，边界松弛匹配作为显式第二口径并报 [R14]；其三，金标不完备会系统性压评测——RE-DocRED [R9] 证明 DocRED 的 recommend-revise 标注漏掉约 64.6% 的关系三元组，重标 4,053 篇后四个基线模型的 F1 提高 12 点以上；受控词表逃生口的参照带见 SemEval-2010 Task 8 的 "Other" 桶约 17% [R15]。TREC 池化方法（召回用穷尽池、精确率用抽样）[R16] 与本项目「窗口 = 召回地盘、E2 审计 = 精确率」的设计同构。

## 3. 2024–2026 补充调研

### 3.1 GraphRAG/LightRAG 作为基线时，别人怎么评

| 工作 | 评测设计 | 关键细节 |
|---|---|---|
| GraphRAG [R17]（Microsoft 2024） | LLM 裁判赢率（全面性/多样性/赋能） | 无金标、无精确率/召回率 |
| LightRAG [R18]（EMNLP 2025） | QA 赢率/多跳对比 | 同上 |
| GraphRAG-Bench [R19]（2025，约 70 引） | 三层：图构建/检索/生成 | 构建层指标 = 非孤立节点比（结构指标），仍非金标 P/R |
| Dissecting GraphRAG [R20] + KAPipe [R21]（TACL 2026 + 配套开源管线） | 模块化拆解：三元组抽取 → KG 组织（实体链接 + 共指为显式管线模块）→ 检索 → QA，召回型指标 | 2026 年研究级形态的参照系 |
| WildGraphBench [R22]（2026） | 真实野源语料基准 | 引 LightRAG 作对比 |
| 实践侧 [R23][R24]（少数真做三元组 F1 的工程复盘） | 对抽取三元组建金标算 F1 | 评测侧归一化（大小写/空白/实体规范化）不改模型输出即可使 Triple F1 变动 15–34%（**实践证据，非同行评审**）；结论「实体识别尚可、关系抽取是瓶颈」 |

含义：本项目「建真金标 + 构建层精确率/召回率」比 GraphRAG 评测主流更严格，是差异化贡献；但 15–34% 的外部量化证据坐实匹配/归一化设计是测量仪器本身，必须作为一等实验变量披露。

### 3.2 2026 方法收敛点：封闭本体 + 结构化生成

Ilves 2026 [R25]（KALM@ACL 2026 / KGLLM@LREC 2026）给出封闭本体 6 实体类型 / 96 关系类型 + 结构化生成的抽取评测框架——与本项目「九类 / 98 谓词表」几乎同构，验证规模选择在主流带上。Ontology-grounded 系列——Feng 等 2024 [R26]（以 Wikidata 模式引导 LLM 建图）、ODKE+ [R27]（Apple，本体导引开放域抽取与入库）、ontology-to-tools [R28]（2026，把本体编译成可执行工具、运行时强制语义约束）——显示本体约束正从提示词软约束走向可执行约束。KGI-Bench [R29]（2026）针对往既有知识图谱集成数据的管线做基准，与本项目「S 系对既有知识表增量构建 vs B 系从零构建」的问题形态同构。FactCheck 基准 [R30]（2026）做知识图谱事实的 LLM 校验，与 E2 审计 + 裁判校准互补。claude CLI 的 --json-schema 结构化输出在本机已验证可用。

### 3.3 长上下文没有淘汰分块，但改变了分块方式

lost-in-the-middle 效应 [R10] 在 2026 年的工程实践中依然被反复证实 [R31][R32]；Snowflake 2025 工程报告 [R31]：长上下文模型下检索/分块策略仍是准确率关键；late chunking [R33]（长上下文嵌入模型先读全文再切边界，2024 提出、2026 成为基准复盘中的折中主流）；Zep 的上下文化分块 [R32] 报告比朴素分块得到更富的实体/关系图。未找到权威的「全文单遍 vs 分块」抽取对照研究——2026 年仍是开放问题。本项目 B1 自家数据（3000 → 10000 字符窗，抽取密度 11.0 → 5.8 实体/千字符）与 lost-in-middle 方向一致。

## 4. 对照分析：四症状的根因判定

| 症状 | 根因归属 | 判定 |
|---|---|---|
| ④ span 异常 | 格式设计：无编号行号 + 校验器只查数值范围不查接地 | 用户假设成立——设计缺陷 |
| ① 匹配器不对称 | 结构设计两处叠加：金标实体为段内组 + 表面名（跨段共指延到 1a）；B 系产物无提及/span 可锚（B0/B1 只有规范化名表，B2/B3 框架产物） | 用户假设大体成立——canonical 的 LLM 辅助匹配（spec §5.3）方向对，但结构上没给匹配器可用的锚 |
| ② 精确率被压低 | 实操偏差而非设计：项目设计本为「窗口 = 召回、E2 = 精确率」（TREC 池化 [R16] 同构），压低出在走通时用全章产出对窗口金标算精确率 | 假设不成立——缺的是评分层一个窗口限定精确率口径 |
| ③ 关系不可比 | 混合：谓词异构是「S 系 vs 开放框架」对照的固有张力（已有免类型/透传 + 裁判映射规划）；金标 25% unmapped 偏高（领域参照带约 17% [R15]）暴露谓词表覆盖需迭代 | 部分成立 |

整体判定：四症状中两个是真结构缺陷（span 编码、实体身份/提及接地缺失——恰好都是金标数据结构问题，与用户判断一致），一个是评分口径实操，一个是已规划但可加速的对照张力。两层 schema（提及 + 有主体断言 + 限定随行）本身与领域实践同构（ACE 式提及层 [R5] + Wikidata 式主张层 [R26]），不需要推倒；要修的是编码与身份两个字段级设计。

## 5. 优化建议（分级，全部待裁决，未实施）

P0 机械修复（不动契约、零 API 成本）：其一，抽取校验器加 span 接地检查（切片文本须包含提及文本，NFKC + 引号归一），0 基漂移会被当场拦截；其二，已产出数据机械重锚（91.6% 逐字提及按文本反搜重写行号，确定性可审计，其余交 1a）；其三，评分层加窗口限定精确率口径，消掉跨窗口误报噪声。

P1 小契约变更（需裁决；涉 extract.md 提示词与回归集复跑约 ¥0.35）：其四，提示词预编号行（L1|…）或改字符偏移（DocRED [R1]/GLiNER [R8] 式，最彻底）；其五，B0/B1 运行契约补每实体至少一个支撑提及 + span，使实体对齐升级为提及重叠式（DocRED 同构），名称匹配降级为 B2/B3 专用通道。

P2 金标结构（落在 1a，正好是该阶段的工作定义）：其六，金标实体身份定为跨段共指簇（簇 id + 多提及列表，DocRED vertices 同构），23% 子串变体通胀随之消解；其七，对 218 条 unmapped 谓词做归因（补表/改判属性/真 unmapped），以 RE-DocRED [R9] 式迭代压到约 17% 参照带 [R15] 内；其八，双草稿 diff 落地后 v0 分母声明窗口内完备（RE-DocRED 教训），防草稿数字被当完备金标引用。

2026 调研带来的三处升级：结构化输出从「未启用（契约不变原则）」升级为建议启用（Ilves 2026 [R25] 同构先例 + ontology-grounded 收敛 [R26][R27][R28] + 本机 --json-schema 已验，直接压制解析重试与格式漂移）；共指/实体链接从「1a 延后」加码为管线内可选轻量阶段（KAPipe [R21] 把共指/链接做成显式模块是 2026 参照形态）；匹配敏感性升为一等方法贡献（外部 15–34% 证据 [R23] + 本会话跨轮泄漏/不对称发现 → 论文把匹配协议与严格/松弛双口径 [R14] 作为评测方法贡献写，显式报告哪些数字在哪个匹配口径下成立）。叙事红利：GraphRAG-Bench [R19] 三层框架（构建/检索/生成）正好对应 E1/E3 分层；KGI-Bench [R29] 提供 S 系增量构建的现成问题表述；窗口抽取提示词可低成本注入章节级上下文（上下文化分块方向 [R32][R33]）。

## 6. 局限

15–34% 归一化敏感性数字来自实践文章 [R23][R24]，检索摘要转引、非同行评审；Ilves 2026 的类型/关系规模来自 LREC 工作坊页摘要 [R25]；检索面限于英文公开网络（arXiv/ACL Anthology/GitHub/工程博客），未覆盖中文社区与付费墙内文献；结论截至 2026-11-23，GraphRAG 评测方法演进快，投稿前宜复查。

## 7. 参考来源

编号与正文 [R#] 一一对应，按首次出现顺序排列；条目含作者/项目、年份、载体与链接。

- [R1] DocRED：Yao 等（ACL 2019），DocRED: A Large-Scale Document-Level Relation Extraction Dataset。论文 https://aclanthology.org/P19-1074.pdf ；预印本 https://arxiv.org/abs/1906.06127
- [R2] DocRED 数据与代码仓库：thunlp/DocRED。https://github.com/thunlp/DocRED
- [R3] TACRED 数据集项目页（Stanford）。https://nlp.stanford.edu/projects/tacred/
- [R4] TACRED 修订（两篇）：其一，TACRED Revisited：Alt、Gabryszak、Hennig（ACL 2020），TACRED Revisited: A Thorough Evaluation of the TACRED Relation Extraction Task。https://aclanthology.org/2020.acl-main.142 ；其二，Re-TACRED：Stoica、Platanios、Póczos（AAAI 2021），Re-TACRED: Addressing Shortcomings of the TACRED Dataset。预印本 https://arxiv.org/abs/2104.08398
- [R5] ACE 2005 多语训练语料（LDC 目录页，LDC2006T06）。https://catalog.ldc.upenn.edu/LDC2006T06
- [R6] OntoNotes 5.0（LDC 目录页，LDC2013T19）。https://catalog.ldc.upenn.edu/LDC2013T19
- [R7] UIE：Lu 等（ACL 2022），Unified Structure Generation for Universal Information Extraction。https://aclanthology.org/2022.acl-long.395 ；预印本 https://arxiv.org/abs/2203.12277
- [R8] GLiNER：Zaratiana 等（NAACL 2024），GLiNER: Generalist Model for Named Entity Recognition。预印本 https://arxiv.org/abs/2311.08526 ；仓库 https://github.com/urchade/GLiNER
- [R9] RE-DocRED：Tan 等（EMNLP 2022），Revisiting DocRED — Addressing the False Negative Problem in Relation Extraction。https://aclanthology.org/2022.emnlp-main.580 ；预印本 https://arxiv.org/abs/2205.12696 ；仓库 https://github.com/tonytan48/Re-DocRED
- [R10] lost-in-the-middle：Liu 等（TACL 2024），Lost in the Middle: How Language Models Use Long Contexts。https://arxiv.org/abs/2307.03172
- [R11] LLM 作为 span 标注器：Large Language Models as Span Annotators（2025）。https://arxiv.org/html/2504.08697v1
- [R12] TSA：Yeom 等（WMT 2025），Tagged Span Annotation for Detecting Translation Errors in Reasoning LLMs。https://aclanthology.org/2025.wmt-1.62.pdf
- [R13] 行号引用法：A Method for Line Number Referencing in Large Language Models（2025）。https://www.tdcommons.org/cgi/viewcontent.cgi?article=9830&context=dpubs_series
- [R14] 边界松弛评测：Comparative evaluation of boundary-relaxed annotation（ACL 2023）。https://aclanthology.org/2023.acl-long.458.pdf
- [R15] SemEval-2010 Task 8：Hendrickx 等，Multi-Way Classification of Semantic Relations Between Pairs of Nominals（"Other" 桶占比参照）。https://aclanthology.org/S10-1004/
- [R16] TREC 评测方法（池化与指标定义文档）。https://trec.nist.gov/pubs/trec16/appendices/measures.pdf
- [R17] GraphRAG：Edge 等（2024），From Local to Global: A Graph RAG Approach to Query-Focused Summarization。https://arxiv.org/abs/2404.16130
- [R18] LightRAG：Guo 等（EMNLP 2025），LightRAG: Simple and Fast Retrieval-Augmented Generation。预印本 https://arxiv.org/abs/2410.05779 ；仓库 https://github.com/hkuds/lightrag
- [R19] GraphRAG-Bench：Xiao 等（2025），GraphRAG-Bench: Challenging Domain-Specific Reasoning in Knowledge Graph-Based RAG。https://arxiv.org/abs/2506.02404
- [R20] Dissecting GraphRAG：Nishida 等（TACL 2026），Dissecting GraphRAG: A Modular Analysis of Knowledge Structuring for Factoid Question Answering。https://direct.mit.edu/tacl/article/doi/10.1162/TACL.a.615/136549/Dissecting-GraphRAG-A-Modular-Analysis-of
- [R21] KAPipe（Dissecting GraphRAG 配套模块化管线）仓库与文档。https://github.com/norikinishida/kapipe ；https://github.com/norikinishida/kapipe/blob/main/docs/pipelines/graphrag_pipeline.md
- [R22] WildGraphBench：Benchmarking GraphRAG with Wild-Source Corpora（2026）。https://arxiv.org/html/2602.02053v1
- [R23] Local LLMs for Graph RAG Extraction: What Actually Works（graph-praxis 实践复盘，15–34% 归一化敏感性出处；非同行评审）。https://medium.com/graph-praxis/local-llms-for-graph-rag-extraction-what-actually-works-388233dd9eda
- [R24] How Do We Know If The Knowledge Graph Is Any Good?（J. Yu 实践复盘，评测前归一化做法；非同行评审）。https://medium.com/@yu-joshua/how-do-we-know-if-the-knowledge-graph-is-any-good-e9e52444f449
- [R25] 封闭本体抽取评测：Ilves（KALM@ACL 2026 / KGLLM@LREC 2026），Large Language Models for Knowledge Graph Extraction（6 实体类型 / 96 关系类型封闭本体 + 结构化生成）。https://aclanthology.org/2026.kallm-1.21.pdf ；https://lrec.elra.info/lrec2026-ws-kgllm-21
- [R26] Ontology-grounded KGC：Feng 等（2024），Ontology-grounded Automatic Knowledge Graph Construction by LLM under Wikidata schema。https://arxiv.org/abs/2412.20942
- [R27] ODKE+：Khorshidi 等（Apple，投 EMNLP 2025），Ontology-Guided Open-Domain Knowledge Extraction with LLMs。https://arxiv.org/abs/2509.04696
- [R28] Ontology-to-tools：Zhou 等（2026），Ontology-to-tools compilation for executable semantic constraint enforcement in LLM agents。https://arxiv.org/abs/2602.03439
- [R29] KGI-Bench：Evaluation of Pipelines for Data Integration into Knowledge Graphs（2026）。https://arxiv.org/html/2605.22304v1
- [R30] FactCheck 基准：Benchmarking Large Language Models for Knowledge Graph Fact Validation（2026）。https://arxiv.org/html/2602.10748v1
- [R31] Snowflake 工程报告（2025）：How Retrieval & Chunking Impact Finance RAG。https://www.snowflake.com/en/blog/engineering/impact-retrieval-chunking-finance-rag
- [R32] Zep 文档：Chunking Large Documents with Contextualized Retrieval。https://help.getzep.com/chunking-large-documents
- [R33] Late chunking：Günther 等（Jina AI，2024），Late Chunking: Contextual Chunk Embeddings Using Long-Context Embedding Models。https://arxiv.org/abs/2409.04701 ；仓库 https://github.com/jina-ai/late-chunking
- 补遗（正文未编号引用）：Amazon Diagnostic Knowledge Graphs（2026，自动基准构建与确定性评测）。https://cdn.amazon.science/27/c2/e665b6c6464084c56366ab03a92a/scipub-approval152129-47812220-diagnostic-knowledge-graphs-automated-benchmark-construction-and-deterministic-evaluation-for-multistep-reasoning-agents.pdf
