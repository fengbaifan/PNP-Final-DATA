# 大模型预标注与人工裁决构建金标：标注流程与一致性证据的外部调研（2026-12-02）

调研日期：2026-12-02。执行方式：后台调研员按问题清单逐条打开一手来源（论文 PDF、官方文档、官方仓库）核对，所有数字与协议都附原文短引；线索与原文不符之处如实写明。本文脱离其他文件独立可读。

## 0. 导言

**要回答的问题。** 本项目的知识图谱构建评测需要一份「穷尽式」金标（金标 = 评分用的正确答案集）：在 32 个原文页块上标出全部实体提及、实体间关系与属性，再经人工审定。现行做法是用同一段提示词让两个大模型（调用通道不同）各抽取一遍作为两份「草稿」，程序比对后完全相同的断言自动保留，不同的交人逐行裁决，人只能选「保留」或「删除」。实测两份草稿逐字一致率只有 22%，人工仍要裁 1,600 多行；差别主要不在对错而在抽取口径（抽多少、谓词用受控词表还是自由文本、实体边界怎么切、一句话拆几条）。另有配套的「池化」步骤：各系统评完分后，把没匹配上金标的系统输出抽样交人裁决，通过的并入金标。本次调研只补两件事：**标注与人工裁决的工作流程**，以及**用模型之间的一致性减少人工到底有没有证据**。

**与此前两轮调研的分工。** 2026-11-19 的方法学纪要（`2026-11-19-gold-methodology-minutes.md` 第五节）列了五种评测范式；2026-11-23 的格式与金标结构调研（`2026-11-23-extraction-format-and-gold-survey.md`）覆盖了数据表示、span 编码、实体身份与评测口径。这两轮已覆盖的内容本文不重查，只在核实中发现原引用有误时更正。

**对既有线索与引用的更正（均经原文核对）。** 其一，CaRB 是 EMNLP-IJCNLP 2019 的论文（ACL Anthology 编号 D19-1651），不是 ACL 2019 [S6]。其二，SynthIE 是 EMNLP 2023 主会论文（2023.emnlp-main.96），不是 ACL 2023；它不用多次采样的自我一致性做筛选，而是「反向任务」——先有 Wikidata 三元组集再生成文本，目标集由构造保证 [S8]。其三，任务线索里的「TACRED 与 Re-TACRED（Alt 等，LREC 2020）」把两篇不同论文混在一起：报告原数据集缺陷比例的是 Alt、Gabryszak、Hennig 的「TACRED Revisited」（ACL 2020）[S3]，重标注整个数据集并命名 Re-TACRED 的是 Stoica、Platanios、Póczos（AAAI 2021）[S4]；11-23 调研的 [R4] 条目（作者、载体、arXiv 编号 2002.11765 三项都不对，该编号是一篇研究网络传播动力学的物理论文），原文件已换成正确条目。其四，KGGen 的第一作者是 Belinda Mo（Stanford），不是 Cartwright [S9]。其五，11-23 调研写「RE-DocRED 证明 DocRED 漏掉约 7.9% 关系」有误：7.9 是每篇文档的平均句数，原文结论是约 64.6% 的三元组在原 DocRED 中缺失 [S2]。其六，11-19 纪要写「TACRED 约 50% 测试样本标注有问题且主要是漏标」不够准确，详见第 2.3 节 [S3][S4]。其中第三、五、六三项所指的旧文档内容已于 2026-12-03 直接换成正确说法；改动前逐条回原始来源复核，又查出同处三处错误，一并改正：11-19 纪要给 Re-DocRED 标的 arXiv:2306.09697 是同组作者后来的另一篇论文；「重标后模型排名改变」没有原文依据（表 6 四个模型的相对次序在两套数据上一致）；11-23 调研 [R9] 条目的仓库链接指向 Huang 等（ACL 2022）那篇 96 篇文档从零重标论文的代码仓库，Re-DocRED 的数据地址是 https://github.com/tonytan48/Re-DocRED [S2]。

**来源标准与用量。** 只用一手来源；每条事实后标 [S#]，第 6 节给 URL；关键数字附英文原样短引与所在节或表。打不开或读不到的条目写「未核实」。本次共约 50 次检索或抓取，其中约 20 次因线索编号错误、接口拒绝或网络错误作废，超出原定 25–40 次的上限，超出的部分全部来自上述线索错误；未做任何涉及本项目信息的检索。**承重引文的独立复核**：主会话在调研员交稿后重新抓取 DocRED、RE-DocRED、TACRED Revisited、Re-TACRED、CaRB、LAPras 六篇的 PDF，抽成文本后逐条检索第 1 节结论所引的原句与数字，并经 arXiv HTML 核对 Pangakis 等、经官方手册页面核对 INCEpTION、经 arXiv HTML 核对 KGGen。次日又把 RE-DocRED、TACRED Revisited、Re-TACRED 三篇重新下载核对（表格换两种抽取模式重读以确认行列对应，作者、载体、编号与仓库重开 arXiv、ACL Anthology、Crossref 与 GitHub 页面核对，另取 TACRED 原始论文核对第 2.3 节的引文），核对中改正了少量与原文有出入的数字和短引，现第 2.2、2.3 节及结论摘要所引均与原文一致；未复核的是 SynthIE、CoAnnotating、FreeAL、SelfCheckGPT、infAP 与 EMNLP 2024 综述五项。

## 1. 结论摘要（面向决策）

1. DocRED 的构建流程是「机器推荐 → 人工修正并补充 → 资深标注员复审」三遍迭代，先标实体与共指、再做实体链接、最后在推荐候选上标关系并勾选证据句；标注员须先通过培训测试；论文自己没有做漏标分析 [S1]。
2. RE-DocRED 的重标注协议是每条候选三元组由两名标注员各判一次、第三人裁决分歧，共两轮；第一轮 Fleiss kappa 0.73、接受率 79.0%，第二轮 kappa 0.66、接受率 42.6%；重标后每篇三元组从 12.3 升到 34.7（约 64.6% 原先缺失），模型 F1 普涨 12 点以上但四个模型的排序未变 [S2]。
3. TACRED Revisited 的「超过一半需改标」只针对被 49 个模型中至少一半判错的困难子集（测试集 1,923 条；连同随机对照组共选 2,350 条，占测试集 15.2%），随机对照子集的改标率只有 8.9%；改标里 49% 是正例改成无关系、36% 是无关系改成正例；两名受训标注员加第三人裁决，kappa 0.87（测试）/0.80（开发）[S3]。
4. Re-TACRED 对整个数据集重标（清理后保留 91,467 句），23.9% 的句子标签与原版不同，其中 75.3% 是「无关系」改成「有关系」（即原版漏标）；上岗须资格测试满分、每 5 句混 1 句已知答案的对照句、准确率低于 80% 的标注员整体剔除；标注者间一致率 82.3%、Fleiss kappa .77；模型 F1 平均提升 14.3% [S4]。
5. TACRED 系列与 DocRED 都是「实体对（或实体簇）给定、标注员从候选标签里选」的校验式任务，不是从零抽取；候选标签来自 distant supervision、实体链接和模型预测，并且刻意不告诉标注员标签来源 [S1][S3][S5]。
6. CaRB 让众包工人在通过「教程兼资格考试」后逐句写三元组，去掉明显错误后直接当金标；论文与官方仓库 README 都没有定义「canonical / all」两个集合（未能核实）；它的匹配要求关系短语至少有一个共同词，而同一份专家金标换一种匹配方案 F1 可从 95.8 变成约 60 [S6][S7]。
7. 大模型合成数据的质量评估样本量都很小：SynthIE 用反向生成后只人工评估 50 个数据点（Wiki-cIE Text 精确率 84.8%、微平均召回 78.5%）[S8]；KGGen 对每种方法随机抽 100 条三元组人工判有效性，大模型裁判只用 60 对人工打分校准（一致 90.2%）[S9]。
8. 直接研究「大模型预标注 + 人工校验」的 CHI 2024 论文发现：大模型标错时，把错误标签展示给人会显著拉低人的准确率；展示标签并没有省时（有标签 13.20 秒、无标签 12.06 秒）[S10]。
9. Pangakis 等在 27 个任务上得到中位 F1 0.707、九个任务精确率或召回率低于 0.5，结论是大模型标注必须用 250–1,250 条人工标注验证；同一模型多次采样完全一致的样本准确率高 19.4 个百分点，但 85.1% 的样本都完全一致，所以一致性只适合用来排人工复核的优先级 [S13]。
10. CoAnnotating 与 FreeAL 都是为训练数据而非金标服务：CoAnnotating 用多次采样的熵把低不确定样本交给模型、其余交人，下游 F1 比随机分配高（56.9 对 53.2），并发现模型自报置信度不可靠 [S11]；FreeAL 让大模型标注、小模型过滤，无任何人工，三个 NER 任务零样本 F1 提升 4.33 / 12.9 / 23.1 点但仍低于全监督微调 [S12]。
11. SelfCheckGPT 证明多次采样的一致性与人工事实性标注相关（篇章级 Pearson 最高 78.32），但其前提是「模型有知识才会一致」，论文没有讨论「一致但错误」的情形 [S14]。
12. 裁决工具与不完全判定：INCEpTION 的裁决页把所有标注者一致的自动并入、分歧标红、未全覆盖标紫，裁决人可以一键采纳任一标注者的条目，也可以自己新建标注 [S17]；infAP 给出不完全判定下估计 AP 的方法，但要求池是随机子样本 [S16]；Buckley 等 2007 的池化偏倚论文未能获取，未核实；EMNLP 2024 的大模型标注综述只给分类学，没有推荐流程 [S15]。

## 2. 问题 1：穷尽式关系抽取与知识图谱金标的标注流程

### 2.1 DocRED（Yao 等，ACL 2019）[S1]

**流程。** 原文 2.1 节「Human-Annotated Data Collection」写明四个阶段："(1) Generating distantly supervised annotation for Wikipedia documents. (2) Annotating all named entity mentions in the documents and coreference information. (3) Linking named entity mentions to Wikidata items. (4) Labeling relations and corresponding supporting evidence." 第 2 阶段是人工「review, correct and supplement」NER 模型给出的提及推荐，再把指向同一实体的提及合并成共指簇；第 4 阶段在实体簇上标关系，并要求标注员「further select all sentences that support the reserved relation instances as supporting evidence」，且「Relations reserved must be reflected in the document, without relying on external world knowledge」。

**人数、培训与遍数。** 原文没有给出每篇文档由几人标注，只规定第 2、4 阶段各做三遍："(1) Generating named entity using named entity recognition (NER) models, or relation recommendations using distant supervision and RE models. (2) Manually correcting and supplementing recommendations. (3) Reviewing and further modifying the annotation results from the second pass for better accuracy and consistency." 培训方面："To ensure the annotators are well trained, a principled training procedure is adopted and the annotators are required to pass test tasks before annotating the dataset. And only carefully selected experienced annotators are qualified for the third pass annotation."

**为什么不从零标。** 原文直言穷举实体对会导致「intensive workload」，且「it is not feasible for annotators to label relations from scratch」，所以采用推荐—修正：每篇平均从实体链接推荐 19.9 条、从 RE 模型推荐 7.8 条，标注员「review the recommendations, remove the incorrect relation instances and supplement omitted ones」，最终实体链接推荐的 57.2%、模型推荐的 48.2% 被保留。注意人工可以补充推荐里没有的关系。

**一致性。** 论文没有报告标注者间一致性系数，而是用「人类性能」间接说明：从测试集随机抽 100 篇，让另一批众包工人用同样的推荐方式重标，以原标注为真值，表 5 人类 RE 的 F1 为 88.0（P 89.7、R 86.3），RE+Sup 为 73.4，原文称「the ceiling performance on DocRED and the inter-annotator agreement are relatively high」。

**自认的漏标问题。** DocRED 论文本身没有做假阴性分析；漏标问题由 RE-DocRED 首次量化（见 2.2）。

**对本情境的含义。** 主流文档级金标从一开始就把「模型推荐 + 人工校验并补充」作为可扩展的流程，而不是人工从零穷举；人工校验被明确允许补充推荐之外的关系，这与本项目「只能保留或删除」不同。

### 2.2 RE-DocRED（Tan 等，EMNLP 2022，Revisiting DocRED）[S2]

**重标注协议。** 第 3 节：每一轮三步——"(1) Training scorer models; (2) Scoring all possible triples; and (3) Human verification"。先用当前金标训练多个打分模型，对每篇文档所有可能的实体对枚举三元组并打分（阈值 0.9），各模型预测合并成候选池；然后「The human annotators are asked to read the document and check whether the triples can be inferred from the document. Each triple will be annotated by two annotators, and a third annotator will resolve the conflicting annotations.」原 DocRED 的正例默认视为正确、不重标：「By default, the original positive triples from DocRED are treated as correct and are not re-annotated.」此外还用逻辑规则（逆关系、共现关系）补三元组。培训细节原文未写，只说「ask human annotators to examine the recommended triples」。

**两轮与关键数字（3.2 节）。** 「For the first round, we annotated 4,053 documents that include all training and evaluation documents. On average, we recommended 11.9 triples for each document and 9.4 triples were accepted, with an acceptance rate of 79.0%. The Fleiss Kappa ... for round 1 annotation is 0.73」；第二轮只针对 1,000 篇评测文档：「14.1 triples were recommended and only 6.0 triples were accepted, with an acceptance rate of only 42.6%. The Fleiss Kappa coefficient for round 2 annotation is 0.66.」重标前后每篇平均三元组：表 5 给出 DocRED 训练集 12.5、开发集 12.3，Re-DocRED 训练集 28.1、开发集 34.6、测试集 34.9（正文写两套评测集平均 34.7）；原文结论「approximately 64.6% of all triples are missing in the original DocRED dataset」。

**对模型排名的影响。** 表 6 四个模型在 Re-DocRED 上的 Ign_F1 比 DocRED 高 13.19–15.46 点（「the performance of the baseline models on Re-DocRED increased by more than 12 F1 points」），但四个模型的相对次序在两套数据上一致——未预训练时测试集 Ign_F1 为 JEREX < ATLOP < DocuNET < KD-DocRE，用远程监督数据预训练后 ATLOP 与 DocuNET 互换，两套数据上同样互换；用 DocRED 训练的模型在 Re-DocRED 上召回只有 32.07，用 Re-DocRED 训练则为 69.40（4.3 节）。

**对本情境的含义。** 这是「模型输出池化 → 人工校验 → 并入金标」的直接先例，而且明确做了两轮：第二轮接受率从 79% 跌到 42.6%，说明候选池越接近穷尽，人工通过率越低、成本越高；原正例不重标则意味着这种池化只补召回、不修精确率。

### 2.3 TACRED、TACRED Revisited 与 Re-TACRED [S3][S4][S5]

**原 TACRED 的做法（Zhang 等，EMNLP 2017）[S5]。** 第 3 节：「We make use of Mechanical Turk to annotate each sentence in the source corpus that contains one of these query entities. For each sentence, we ask crowd workers to annotate both the subject and object entity spans and the relation types.」即先给定查询实体，再由众包工人在含该实体的句子上标主宾实体跨度与关系类型。标注细则在补充材料里，本次未读。TACRED Revisited 转述其质量验证：原论文基于「300 randomly sampled examples (93.3%」的人工验证报告高准确率，众包工人之间的标签一致性「moderate at κ = 0.54 for 761 randomly selected mention pairs」[S3，第 2 节]。

**TACRED Revisited（Alt、Gabryszak、Hennig，ACL 2020）——「一半样本有问题」的真实范围 [S3]。** 摘要原话：「We find that label errors account for 8% absolute F1 test error, and that more than 50% of the examples need to be relabeled. On the relabeled test set the average F1 score of a large baseline model set improves from 62.1 to 70.1.」但摘要把范围写在前面一句：「we first validate the most challenging 5K examples in the development and test sets using trained annotators」。流程如下。

- 选样（3.1 节）：用 49 个 RE 模型预测开发集与测试集，按「与真值不同的模型数」排序；「Challenging」组是被至少一半模型判错的例子，「Control」组是每类关系随机抽最多 20 个被至少 39 个模型判对的例子；共选测试集 2,350 条（15.2%）、开发集 3,655 条（16.2%）。
- 校验（3.2 节）：给标注员看高亮主宾跨度的句子和一组候选标签，候选包含原众包标签、各模型预测、类型匹配的其他关系与「无关系」，「with no indication of a label's origin」；「Annotators are asked to assign no relation or up to two positive labels from this set.」「Any disagreements are subsequently resolved by a third annotator, who is also allowed to consider the original ground truth label.」标注员资质：「All annotators are educated in general linguistics, have extensive prior experience in annotating data for information extraction tasks, and are trained in applying the task guidelines in a trial annotation of 500 sentences selected from the development set.」
- 结果（表 2、3.3 节）：「the annotators revised 960 (49.9%) of the Challenging Test examples, and 1,610 (52.1%) of the Challenging Dev examples」；对照组「much lower, at 8.9% for Test and 8.1% for Dev」；改标方向：「Approximately 49% of the time an example's label was changed to no relation during validation, 36% of the time from no relation to a positive label, and the remaining 15% it was changed to or extended with a different relation type.」一致性（表 3）：两名重标员之间 kappa 测试 0.87、开发 0.80；重标结果与原众包标签之间只有 0.55（测试）、0.53（开发），困难组只有 0.44（测试）与 0.43（开发）。

所以「约一半有问题」成立于困难子集，而不是整个测试集；而且在这个子集里最大的错误类型是把不该有的关系标成了正例（49%），漏标只占 36%——「主要是漏标」的说法对这篇论文不成立。

**Re-TACRED（Stoica、Platanios、Póczos，AAAI 2021）——全量重标 [S4]。** 原文摘要：「After verification, we observed that 23.9% of TACRED labels are incorrect.」第 4.1 节：「Our labels disagree with the original TACRED labels in 23.9% of sentences. Out of the modified labels, 75.3% correspond to NO RELATION that are switched to one of the other relations and 16.1% correspond to other relations switching to NO RELATION. The remaining 8.6% correspond to switching between different non-negative relations.」即在全量层面，改动主要是补漏标（75.3%），这与 TACRED Revisited 困难子集的分布相反，引用时应区分。

流程与质量控制（3.2 节）：候选标签按主宾实体类型过滤，「we impose a maximum size of 9 relations for each sentence」，另设 WRONG TYPES 标签；上岗资格「at least 500 previous tasks approved on Amazon Mechanical Turk (AMT), and an overall approval rate」95% 以上，再加自定义资格测试，「A perfect score of 100% was required to pass」；过程控制：「for every five sentences presented to annotators, we made sure that one was a control sentence whose true label was known」，只接受准确率高于 80% 的标注员的数据，「On average, this eliminated approximately 10% of the annotators」，全量约用 2,000 条对照句。质量：「an average agreement rate of 82.3% between annotators throughout the whole dataset. Moreover, our inter-annotator Fleiss' Kappa over all annotations is .77」。每句由几人标注原文未明示。重标后保留 91,467 句、40 种关系；三个模型 F1 分别 +13.2、+14.0、+15.6（表 2，SpanBERT 69.7 → 85.3），原文称平均提升 14.3%。

**对本情境的含义。** 两篇论文合起来给出一个可借鉴的双层做法：用「多模型分歧度」挑出困难子集重点校验，同时保留随机对照组来估计基线错误率；标注员看到的是去来源化的候选标签，以降低锚定；裁决人可以引入原标签作参考，且允许给一个实体对标两个关系（多标签）。本项目「两份草稿 + 人工只能保留或删除」缺少的正是对照组与补充/改写两个自由度。

### 2.4 CaRB（Bhardwaj、Aggarwal、Mausam，EMNLP-IJCNLP 2019）[S6][S7]

**标注流程。** 第 3 节：「We ask workers over Amazon Mechanical Turk (MTurk) to annotate extractions for the 1,282 sentences in dev and test splits of OIE2016. The workers annotate tuples in the form (arg1, rel, arg2), and also annotate location and time attributes for each tuple, when possible.」培训即资格考试：「we train workers using a tutorial that doubles up as a qualification test. Their performance in the test is automatically graded. Only workers that pass this are allowed to move on to the main task.」任务拆三步：「(1) identifying the relation, (2) identifying the arguments for that relation, and (3) optionally identifying the location and time attributes for the tuple」，训练分四条准则（Completeness、Assertedness、Informativeness、Atomicity）。后处理：「We post-process the data to remove obvious incorrect annotations, like ones with a missing arg1 or rel. We also follow the convention of ending a relation with a preposition instead of beginning arg2 with one, so all prepositions are shifted to rel.」

**「canonical / all」两个集合：未核实。** 论文正文没有出现「多人各写一遍后汇总成 canonical（多人一致）与 all（并集）」的描述，也没有给出每句由几人标注；官方仓库 README（本次用页面抓取读取）同样没有这些词，只列出 `data/gold/test.tsv` 与默认金标文件 `./oie_corpus/all.oie` [S7]。仓库内的 BENCHMARKS.md 两次抓取失败（超时、连接重置），该文件是否定义这两个集合未能核实。因此本节只能确认 CaRB 的金标是「众包逐句抽取 + 去明显错误」，不能确认一致项与并集的拆分规则。

**质量评估。** 5.1 节：两位作者对 OIE2016 开发集 50 句「first independently annotate tuples from these sentences, achieving an agreement F1 score of 83. They then resolve the differences and merge these independent sets. This is taken as an expert gold」，再用它评 CaRB 与 OIE2016：表 4（词级匹配）CaRB P 0.87 / R 0.71 / F1 0.78，OIE2016 0.65 / 0.55 / 0.60；表 5（词面匹配）CaRB 0.74 / 0.73 / 0.73。排序核验（5.3 节）：随机抽 100 个测试句，四名受过训练的众包工人比较 ClausIE 与 PropS 的输出，多数意见为准。

**对本情境的含义。** CaRB 的金标构建完全不做人工裁决合并：一名合格工人写一遍、程序去明显错误即为金标，质量靠对 50 句的专家集回测来证明，而不是靠多人一致。这与本项目「两份草稿逐字比对」是两种相反的口径选择。

### 2.5 「实体先给定、只在给定实体上标关系」是不是主流做法

是。TACRED 给定查询实体、工人标主宾跨度与关系 [S5]；TACRED Revisited 与 Re-TACRED 的重标都是主宾跨度高亮、从候选关系里选 [S3][S4]；DocRED 第 4 阶段在已标好的实体簇上标关系，并明说从零标不可行 [S1]；RE-DocRED 直接枚举全部实体对交人判 [S2]。CaRB 是例外（工人自己找关系与论元），但它是开放抽取基准，没有受控谓词表 [S6]。本次未检索 2024–2026 年的新数据集，不能断言近年做法。

## 3. 问题 2：用大模型生成或预标注信息抽取数据集的近年做法

### 3.1 SynthIE（Josifoski、Sakota、Peyrard、West，EMNLP 2023）[S8]

**做法。** 线索所说「用多次采样的自我一致性做筛选」在论文中不存在。SynthIE 的思路是「反向任务」：先从 Wikidata 过滤出与 REBEL 可比的 2.7M 子集，按均匀覆盖关系分布采样「coherent triplet sets」，再让 GPT-3.5 系列（code-davinci-002、text-davinci-003）根据三元组集写文本，得到 Wiki-cIE Code（约 180 万训练样本）与 Wiki-cIE Text（1 万验证、5 万测试）。目标三元组集由构造给定，所以不需要对模型输出做一致性筛选；论文只比较了零样本/少样本提示、示范数量、温度与 top-p 等生成参数。

**质量评估与数字。** 3.5 节人工评估：「We randomly selected 50 data points from REBEL's test set and synthetically generated the text for the corresponding triplet sets」，然后「we extract the triplets actually expressed in each of the three versions of the text by human annotation and compare them against the corresponding target set」。结果（表 2）：「Wiki-cIE Text reaching 84.8% precision and 78.5% and 72.1% in micro- and macro-recall, respectively. Second, REBEL texts score low in precision (29.4%), suggesting that over 70% of the information in REBEL text is absent from the target set. On the other hand, a micro-recall score of 56%, implies that REBEL's gold annotations are actually wrong 44% of the time.」另外为评测模型，作者对 REBEL 测试集「manually annotate 360 randomly selected samples」，原 REBEL 标注对这个人工集只有 F1 73.8。

**对本情境的含义。** 即便是「由构造保证答案」的合成数据，作者仍只用 50 个数据点做人工评估，并在过程中发现现有基准 REBEL 的金标有 44% 是错的——金标不完备在这个领域是常态而非例外。

### 3.2 KGGen（Mo 等，arXiv 2502.09956v2，2025-11）[S9]

**质量评估怎么做。** 配套基准 MINE-1（5.1 节）：100 篇由大模型生成的维基风格文章，「To assess the quality of these KGs, we extract 15 facts from each article using an LLM-based extraction prompt ... We manually verify that the 15 facts are accurate and contained in the article.」评图时用嵌入检索取最相近的节点及其两跳邻域，交给大模型判该事实能否由子图推出（0/1）；「The final MINE-1 score for a KG extractor is the percentage of the 15 facts scored as 1, averaged across all 100 articles. While LLM-based evaluation introduces potential biases, we validated its reliability by manually scoring 60 randomly selected fact-KG pairs and comparing them to LLM judgments, achieving 90.2% agreement and a correlation of 0.80.」另有直接的三元组有效性抽查（6.4 节、表 1）：「randomly selected 100 triples from each method and manually evaluated their validity」，结果 KGGen 98/100、GraphRAG 0/100、OpenIE 55/100。MINE-1 得分：Claude Sonnet 3.5 73%、GPT-4o 66%、Gemini 2.0 Flash 44%，平均「KGGen scored 66.07% on average, significantly outperforming GraphRag 47.80% and OpenIE 29.84%」。

**对本情境的含义。** 知识图谱构建论文通行的确实是「抽样人工评估精确率」（每法 100 条），而用大模型当裁判时只用 60 对人工打分校准；样本量远小于本项目的人工审定规模。

### 3.3 「大模型预标注 + 人工校验」的实证研究：LAPras（Wang、Kim、Rahman 等，CHI 2024）[S10]

**做法。** 三步：「Step 1: LLMs predict labels and generate explanations. Step 2: Verifier assesses LLM labels and explanations. Step 3: Human annotators re-annotate instances with lowest verifier scores.」大模型用 GPT-3.5 单次标注并给出自解释；验证器是只用 200 条已标注数据训练的随机森林，「can achieve much higher accuracy than baseline methods that use LLM uncertainty metrics」；人工只重标验证器打分最低的那部分。任务为文本分类（SNLI、SemEval2016 立场检测），不是信息抽取。

**人工是校验还是从头标。** 校验：被试看到大模型标签（部分条件还看到解释），在其基础上重标。三个处理：无辅助、只给标签、给标签加解释。

**有没有省时。** 没有省时。5.2.2 节：「annotation time was slower when LLM labels were shown (13.20 seconds) than without any assistance (12.06 seconds, 8.7% faster)」；给标签加解释的条件「statistically significantly slower than the other treatments」。

**有没有质量变化与锚定效应。** 有，而且方向取决于大模型对不对。SNLI 上平均准确率：给标签加解释 74.15%、只给标签 72.07%、无辅助 70.44%；立场检测任务三种处理无显著差异。分组看：「For the instances [where] LLM was correct, participants were more accurate with more assistance. In contrast, when LLM was incorrect, showing the wrong LLM labels hurted human accuracy.」这就是预标注把人带偏的直接证据；解释的质量也随标签对错变化（标签错时解释连贯性更差）。相关工作里对更早的非大模型预标注文献的转述（高质量预标注省时且不降质、低质量预标注几乎无益）属于二手引用，本次未读原文。

### 3.4 其他相关证据

- **Pangakis、Wolken、Fasching（2023）[S13]** 的五步流程实际就是「预标注 + 校验」的规范化版本（见 4.3），但对象是社会科学文本分类，不涉及抽取。
- **RE-DocRED [S2]** 用三个训练好的模型各自预测再合并成候选池，相当于「多模型各标一遍取并集」再交人；接受率从 79.0%（第一轮）降到 42.6%（第二轮）。
- **EMNLP 2024 综述 [S15]**（Tan 等，Large Language Models for Data Annotation and Synthesis: A Survey）4.1 节只把评估方法分为人工比对、LLM-as-judge、规则/外部源/LLM 筛选三类，其中「In scenarios requiring extensive datasets, the quality of LLM-generated annotations is compared to gold standard labels within a small, labeled subset」；没有给出推荐流程，也没有讨论锚定效应。

## 4. 问题 3：用多模型或多次采样的一致性减少人工校验，证据是什么

### 4.1 CoAnnotating（Li 等，EMNLP 2023）[S11]

**做法。** 对每个样本用 k 个不同提示词让 ChatGPT 标 k 次，用两种方式估计不确定性：自评置信度（提示末尾加「please give a confidence score on a scale of 0 to 1」）与标签分布的熵；把不确定性最低的 n 个样本交给大模型、其余交人，与随机分配比较；整体表述为在「maximizing annotation quality and minimizing [cost]」之间求帕累托前沿。数据是六个分类任务（AG News、TREC、立场检测、对话、MRPC、TempoWiC），评估指标是用这些标注训练的 RoBERTa 的测试 F1，人工成本按「5 independent annotators with a wage of $15/hour」估算，没有实测时间。

**效果。** 摘要称「up to 21% performance improvement over random baseline」；正文：「entropy-guided allocation using self-evaluation and entropy results in a better-annotated dataset, reflected by its higher test F1 (56.9) than the random allocation baseline (53.2)」（TempoWiC，40% 交给模型），并称「More often than not, entropy-guided allocation is better than confidence-guided allocation」。

**关键警告。** 「ChatGPT's self-reported confidence scores ... are not consistently a good estimate for its annotation quality. For AG News ..., most of the data (94.3%) has high self-reported confidence ranging from 0.8 to 1 ... For MRPC, there is a decreasing trend where data instances with higher confidence scores in fact have a poorer alignment with gold labels.」

**对本情境的含义。** 一致性（熵）与正确性负相关是成立的，但 CoAnnotating 用它决定「哪些交给模型标」，人始终是金标来源；它没有主张「一致的就不用人看」。

### 4.2 FreeAL（Xiao、Dong、Zhao 等，EMNLP 2023，arXiv 2311.15614）[S12]

**做法与效果。** 大模型作主动标注者，下游小模型（RoBERTa-Base）作过滤器：小模型从大模型的标注中经鲁棒自训练筛出高质量示范池，反馈给大模型做下一轮上下文学习的标签修正，循环两轮，全程无人工。表 3（GPT-3.5-Turbo 行，八个数据集）零样本 ICL → FreeAL：SST-2 92.47 → 95.91（+3.44），SUBJ 55.65 → 90.27（+34.6），CoNLL（NER）66.47 → 70.80（+4.33），MA 59.71 → 60.93（+1.22），BC5CDR-Chemical 67.85 → 80.77（+12.9），BC5CDR-Disease 29.60 → 52.70（+23.1）；全监督微调的 RoBERTa 仍更高（CoNLL 63.96、BC5-D 75.38）。注意该表表头在文本抽取时多出一个杂词「Human」，按摘要所说的「eight benchmark datasets」对齐为 8 列。

**对本情境的含义。** FreeAL 的目标是训练数据增广而不是金标；它没有任何人工校验，评价完全依赖既有金标测试集，因此不能作为「用一致性替代人工」的证据，只能说明大小模型互筛可以改善训练标签。

### 4.3 Pangakis、Wolken、Fasching（2023）：自动标注必须验证 [S13]

**结论与条件。** 原文第 1 节：「Our primary argument is that a researcher using an LLM for automated annotation must always validate the LLM's performance against a subset of high-quality human-annotated labels.」验证规模（脚注 7）：「the number of samples annotated should range between 250 and 1,250 random text samples」，稀有类别需更多。五步流程（第 2 节）：写任务说明/编码手册（同一手册给人和模型）→ 模型标注人标子集 → 比较精确率/召回率/F1 → 人工在环修订手册 → 在留出的人标样本上复测，留出集表现决定能否全量使用。27 个任务（11 个数据集）结果：表 1 中位准确率 0.850、中位 F1 0.707，精确率中位 0.650、召回率中位 0.829；「nine of the 27 tasks had either precision or recall below 0.5」，最差 F1 0.059；同一数据集内任务间 F1 可差 0.552。所以「可接受」的条件不是模型整体多强，而是**在本任务的留出人标集上**指标达标。

**一致性与正确性。** 3.1 节：让模型「classify each sample at least three times with a temperature above 0」（他们用 0.6、至少 7 次），一致性 = 与众数标签相同的比例；「Across tasks, accuracy is 19.4 percentage points higher for text samples labeled with a consistency score of 1.0 compared with those labeled with a consistency score less than 1.0. The true positive rate and true negative rate are 16.4 percentage points and 21.4 percentage points higher, respectively, for fully consistent classifications. Of all the labeled samples, 85.1% have a consistency score of 1.0. Therefore, consistency scores offer a useful way of identifying edge cases or more difficult annotations.」表 2 用例 2 就是「manually review annotations with consistency scores lower than 1.0」。

**对本情境的含义。** 这是「一致项自动过、分歧项交人」最直接的文献依据，但有两点限制：一是 85.1% 的样本都完全一致，一致项里仍含错误（否则准确率应是 100%，而图 3 显示一致样本的准确率在 60%–90% 多之间），所以一致项只能减少复核量，不能免除对一致项的抽样验证；二是它测的是同一模型多次采样，与本项目「两个不同通道各一次」的情形不同。

### 4.4 SelfCheckGPT（Manakul、Liusie、Gales，EMNLP 2023）[S14]

**一致性与事实性的关系。** 前提句（第 3 节）：「when an LLM has been trained on a given concept, the sampled responses are likely to be similar and contain consistent facts. However, for hallucinated facts, stochastically sampled responses are likely to diverge and may contradict one another.」数据：238 篇 GPT-3 生成的 WikiBio 传记、1,908 句，人工标注中 39.9% 严重不准确、33.1% 轻微不准确、27.0% 准确，其中 201 句由两人标注（分歧取更差标签）。结果（表 2）：句子级检测非事实句以 Prompt 变体最好（AUC-PR 93.42），篇章级与人工评分的相关性「achieving the highest Pearson correlation of 78.32」；用更多采样一致提升但收益递减。

**「一致但错误」有没有讨论。** 没有。Limitations 节只列了三点：语料限于 WikiBio 人物、事实性只到句级（一句可混合事实与非事实）、Prompt 变体计算开销大。模型对某个概念「有一致的错误认识」的情形未被分析。

**对本情境的含义。** 多次采样一致性是幻觉检测的有效信号，但它的解释力建立在「模型知识不足时才会不一致」之上；对于两份草稿都漏掉（双漏）或都以同一口径误判的情形，一致性检测不到。

### 4.5 「模型之间一致是否预示正确、错误是否相关」的专门研究

未检索到专门研究「不同模型之间错误相关性」的原始论文（本次未做专门检索，受检索预算限制）。间接证据只有上面三篇：同一模型多次采样一致 → 准确率高 19.4 个百分点 [S13]；熵与人工标签一致度负相关，但自报置信度不可靠 [S11]；采样一致性与人工事实性评分相关 [S14]。

## 5. 问题 4：开放抽取结果与受控词表怎样对齐

**CaRB 的匹配方式 [S6]。** 第 4 节：建立金标三元组 × 系统三元组的全对匹配表，每对算一个匹配分；召回取每行（每条金标）的最大值再平均（允许多对一的 multi-match，以免惩罚把多条金标塞进一条输出的系统），精确率则一对一按最佳匹配分配（惩罚冗余输出）。匹配分用「tuple match」：「CaRB matches relation with relation, and arguments with arguments」，而 OIE2016 把三元组串成句子做词面匹配；「To avoid spurious matches, CaRB considers only matches with atleast one common word in the relation field.」n 元组的额外论元统一并入 arg2；关系短语的介词统一挪到谓词末尾（见 2.4）。也就是说 CaRB 对自由文本谓词的处理是**词面重叠**，没有语义规范化。

**匹配引入的误差。** 同一篇论文给出量化：原 OIE2016 作者报告其金标对专家标注 F1 95.8，CaRB 作者按自己的匹配只得约 60，「We surmise that this discrepancy is due to the different gold-prediction scoring schemes used」——原方案只要求谓词与论元的语法核心词一致（head match），「a much laxer scheme than ours」；脚注 3 还提到 OIE2016 仓库后来把匹配改成了词面匹配。

**专门基准或工具（2023–2026）。** 本次未检索，未查到。

**对本情境的含义。** 开放抽取基准对自由文本谓词与金标谓词的匹配，通行做法仍是词面重叠而非语义对齐；匹配方案本身的差异足以让同一金标的 F1 相差 30 多点，这与 11-23 调研引用的「归一化使 Triple F1 变动 15–34%」互相印证，应作为评测协议的一等变量披露。

## 6. 问题 5：金标不完备时的评测做法

**infAP（Yilmaz 与 Aslam，TREC 2006 版本）[S16]。** 动机句：「Recently, Buckley and Voorhees showed that average precision and other current evaluation measures are not robust to incomplete relevance judgments, and they proposed a new measure ... bpref.」新方法「Inferred average precision (infAP) estimates the full collection average precision from the pool subsample directly」，把 AP 定义为一个随机实验的期望，再用池的随机子样本估计；前提是子样本是从池中**均匀随机**抽取（「we uniformly sample from the depth-100 pool」）。TREC 8 上的结果：30% 抽样时 inferred MAP 对真实 MAP 的 RMS 0.0188、相关系数 0.9958，而 bpref 的 RMS 0.0695、0.9874；10% 抽样时 0.0269 / 0.9893 对 0.1477 / 0.9766。CIKM'06 正式版（dl.acm.org/doi/10.1145/1183614.1183633）本次未打开。

**Buckley 等 2007（Bias and reciprocity in the pooling method）。** 两次检索未命中原始文件，TREC 2007（TREC-16）论文集目录页中也无此文（已抓取目录核对）；未核实。只能从 infAP 论文的转述得知 Buckley 与 Voorhees 证明了常用指标对不完全判定不稳健并提出 bpref（二手，未在原文核实）。

**知识图谱构建类论文的通行做法。** 本次核实的两篇：KGGen 对每种方法随机抽 100 条三元组人工判有效性，并用 60 对人工打分校准大模型裁判 [S9]；SynthIE 对 50 个数据点人工评估 [S8]。更接近本项目形态的先例是 RE-DocRED 的「模型输出池化 → 两人 + 裁决 → 并入金标」[S2] 与 TACRED Revisited 的「按多模型分歧度选样校验 + 随机对照组」[S3]。

**「池化后分数系统性上升」的量化或纠正。** 本次未找到直接量化池化导致系统分数上升的原始文献（Buckley 2007 未获取）。相关但方向不同的是：补全金标后模型分数普遍上升——TACRED Revisited 49 个模型平均 F1 62.1 → 70.1 [S3]，Re-TACRED 三模型平均提升 14.3% [S4]，RE-DocRED 四模型 +12 点以上但排序不变 [S2]。infAP 提供的纠正思路是：对未判定样本不默认为错，而是按已判定子样本的相关率推断 [S16]。

**对本情境的含义。** 项目事后池化若只针对「未匹配金标的系统输出」抽样，抽样就不是随机子样本，infAP 式推断不成立，只能作为定性补证；更稳妥的做法是像 TACRED Revisited 那样同时保留随机对照子集估计基线错误率，并像 RE-DocRED 那样披露池化轮次与接受率。

## 7. 问题 6：多人标注的裁决工具怎样做（INCEpTION 40.3 用户手册）[S17]

**基本流程。** 手册「Curation」节：「The curation page is a special page that allows curators to review and correct annotations made by annotators.」文档状态有 in-progress、finished、curation-in-progress、curation-finished；「When an annotator is done with a document, they mark it as Finished to indicate that it can be reviewed by the curator ... When the curator has adjudicated a document, they also mark the document as Finished.」

**自动合并与分歧高亮。** 「When a document is opened for the first time in the curation page, the application analyzes agreements and disagreements between annotators. All annotations on which all annotators agree are automatically copied to the Annotation pane. Any annotations on which the annotators disagree are skipped.」各标注者面板按状态着色（表 5）：绿色「Accepted by the curator」、青色「Rejected by the curator」、橙色「Annotators agree: the annotators all agree but curator has not accepted the annotation yet」、红色「Annotators disagree」、紫色「Annotation is incomplete: not all annotators have provided a annotation for this position and the curator has not yet taken any action」。注意「全员一致」只是预合并，仍需裁决人确认。

**合并策略。** 默认「Merge completely agreeing non-stacked annotations」：某位置所有标注者都标了且标签相同才合并，缺一人或标签不同都不合并；另有「Merge incomplete agreeing non-stacked annotations」（标签相同即合并，即使有人没标）与「Merge using thresholds」（用户阈值、置信度阈值、top-voted，支持堆叠标注的多标签）。还有「Anonymized curation」：裁决页只显示「Anonymized annotator 1」等代号，不显示标注者姓名（顺序不随机）。

**裁决人能做什么。** 分割模式：上半部是裁决人自己的完整标注编辑器，下半部是各标注者的只读面板，「Clicking on an annotation in any of the annotator's panes transfers the respective annotation to the Annotation pane」，也可右键「Merge all XXX」整类合并，且「As a curator, you can also create new annotations on this page」。一个值得注意的限制：某个句子单元要算「Curated」，裁决人必须对任一标注者标过的每个位置都有自己的标注，「It is not possible to mark a unit as curated in which an annotator has made an annotator, but the curator has not (e.g. because the curator considers the annotator's annotation to be entirely wrong and misplaced)」。集成模式：标注者的结果以建议形式直接显示在文档上，裁决人接受或同位覆盖，不能显式拒绝。

**按句或按文档呈现全部候选。** 有：分割模式按文档打开，左侧「Units」边栏按句子编号列出并用颜色表示状态；每句下方并排显示全部标注者的标注。不是逐行列表。

**WebAnno 与 brat。** 本次未查其官方文档，未核实。

**对本情境的含义。** 成熟裁决工具的三个默认设计都与本项目「逐行、只能保留或删除」不同：按句/按文档而非按行呈现；一致项预合并但仍可复核，分歧项与「有人没标」用不同颜色区分（后者正是双草稿「一份少抽 26%」的情形）；裁决人可以新建、改写，不限于取舍既有候选。

## 8. 与本情境的对照

| 本项目做法 | 有先例支持的部分 | 与先例相反或先例中不存在的部分 |
|---|---|---|
| 两份草稿逐行比对，完全相同的自动保留 | 一致项预合并：INCEpTION 默认策略（全员一致才合并）[S17]；同模型多次采样一致样本准确率高 19.4 个百分点，可用来排复核优先级 [S13]；多模型预测合并成候选池再交人 [S2] | 没有先例用「两个不同通道、同一段提示词、各一次」的逐字一致作为筛选条件；先例中的一致性都来自同一模型多次采样或多个训练好的模型的标签分布 [S11][S13][S14]；DocRED、TACRED 系列的人工校验单位是「候选标签是否成立」而非「两条断言是否逐字相同」[S1][S3][S4] |
| 人工只能「保留」或「删除」 | 「review the recommendations, remove the incorrect」的校验式任务本身是主流 [S1][S3][S5] | DocRED 明确要求人工「supplement omitted ones」[S1]；TACRED Revisited 允许一个实体对标给两个正标签、裁决人可参考原标签 [S3]；RE-DocRED 事后用逻辑规则补三元组 [S2]；INCEpTION 裁决人可新建标注、从任一面板采纳 [S17]；LAPras 证明展示错误预标签会拉低人的准确率 [S10]，所以 TACRED Revisited 刻意隐去标签来源 [S3]、INCEpTION 提供匿名裁决 [S17] |
| 事后池化：系统未匹配输出抽样人工裁决，通过者并入金标 | RE-DocRED 两轮「模型候选池 → 两人 + 第三人裁决 → 并入」，接受率 79.0% → 42.6%，原正例不重标 [S2]；KG 类论文抽样人工判精确率（每法 100 条）[S9]；infAP 对不完全判定的指标估计 [S16] | 先例都保留随机对照组估计基线错误率 [S3]；infAP 要求池是随机子样本 [S16]；池化偏倚的原始文献（Buckley 2007）本次未能核实，池化对多产出系统的偏袒方向无法给出一手依据 |

**总体判断。** 「模型推荐 + 人工校验」本身有充分先例，且先例一致把人工视为可补充、可改写的审定者而非二选一的过滤器；「一致即过、分歧交人」只在同模型多次采样的意义上有量化证据，而且该证据同时表明一致项仍需抽样验证（85.1% 的样本一致但准确率并非 100%）[S13]。本项目 22% 的逐字一致率与 1,600 行待裁，按 CaRB 的匹配敏感性 [S6] 与 TACRED Revisited 的「去来源化候选标签 + 对照组」[S3] 两点看，更像是比对单位与呈现方式的问题，而不是草稿质量的问题；这一点是本次调研最值得带回的判断。

## 9. 没查到或不确定的条目

1. CaRB「canonical（多人一致）/ all（并集）」两个集合的定义、规模与用途：论文正文与官方仓库 README 均无此描述，仓库 BENCHMARKS.md 两次抓取失败，未核实。
2. Buckley、Dimova、Hoekstra、Muresan、Soboroff（2007）「Bias and reciprocity in the pooling method」：两次检索未命中，TREC-16 论文集目录中无此文，未核实；仅从 infAP 论文转述得知 Buckley & Voorhees 关于不完全判定的结论（二手）。
3. WebAnno、brat 官方文档中的多标注者合并与裁决流程：未查。
4. 2023–2026 年开放抽取谓词规范化的专门基准或工具：未检索。
5. 直接研究「不同模型之间一致是否预示正确、错误是否相关」的原始论文：未检索；只有同模型多次采样一致性的间接证据 [S11][S13][S14]。
6. RE-DocRED 标注员的培训细节与每篇文档的标注人数（只写了每个三元组两人 + 第三人裁决）；DocRED 每篇文档的标注人数；Re-TACRED 每句的标注人数：原文均未明示。
7. FreeAL 的 ACL Anthology 编号（2023.emnlp-main.896）来自检索结果，PDF 下载损坏，本文引用的是 arXiv 2311.15614v1 全文。
8. SelfCheckGPT 的人工标注者间一致性数值（Cohen's kappa）在文本抽取中缺失，未引用。
9. Törnberg（2024）的大模型标注「最佳实践」：只在 EMNLP 2024 综述 [S15] 与 LAPras [S10] 中见到引用，未读原文。
10. 非大模型时代「预标注锚定效应」的原始文献：只在 LAPras 相关工作中见到二手引用（其编号 [20, 51, 61, 65, 79]），未读原文。
11. SynthIE「多次采样自我一致性筛选」：线索有误，论文实为反向生成；若存在使用自我一致性筛选封闭 IE 合成数据的工作，本次未找到。

## 10. 参考来源

按正文首次出现顺序编号；URL 均为本次实际打开或尝试打开的地址。

- [S1] Yuan Yao, Deming Ye, Peng Li, Xu Han, Yankai Lin, Zhenghao Liu, Zhiyuan Liu, Lixin Huang, Jie Zhou, Maosong Sun. DocRED: A Large-Scale Document-Level Relation Extraction Dataset. ACL 2019. https://aclanthology.org/P19-1074/ （PDF https://aclanthology.org/P19-1074.pdf ，已读全文）
- [S2] Qingyu Tan, Lu Xu, Lidong Bing, Hwee Tou Ng, Sharifah Mahani Aljunied. Revisiting DocRED — Addressing the False Negative Problem in Relation Extraction. EMNLP 2022. https://aclanthology.org/2022.emnlp-main.580/ （已读全文）
- [S3] Christoph Alt, Aleksandra Gabryszak, Leonhard Hennig. TACRED Revisited: A Thorough Evaluation of the TACRED Relation Extraction Task. ACL 2020. https://aclanthology.org/2020.acl-main.142/ （已读全文）
- [S4] George Stoica, Emmanouil Antonios Platanios, Barnabás Póczos. Re-TACRED: Addressing Shortcomings of the TACRED Dataset. AAAI 2021. 预印本 https://arxiv.org/abs/2104.08398 （已读 arXiv 全文 v1；AAAI 版出处经 Crossref 登记记录核对——DOI 10.1609/aaai.v35i15.17631，Proceedings of the AAAI Conference on Artificial Intelligence 第 35 卷第 15 期，第 13843–13850 页；AAAI 网站页面有反爬拦截，未打开）
- [S5] Yuhao Zhang, Victor Zhong, Danqi Chen, Gabor Angeli, Christopher D. Manning. Position-aware Attention and Supervised Data Improve Slot Filling. EMNLP 2017（TACRED 原始论文）. https://aclanthology.org/D17-1004/ （已读正文；标注细则在补充材料，未读）
- [S6] Sangnie Bhardwaj, Samarth Aggarwal, Mausam. CaRB: A Crowdsourced Benchmark for Open IE. EMNLP-IJCNLP 2019. https://aclanthology.org/D19-1651/ （已读全文）
- [S7] CaRB 官方仓库 dair-iitd/CaRB 的 README. https://github.com/dair-iitd/CaRB （已读页面；BENCHMARKS.md 抓取失败）
- [S8] Martin Josifoski, Marija Sakota, Maxime Peyrard, Robert West. Exploiting Asymmetry for Synthetic Training Data Generation: SynthIE and the Case of Information Extraction. EMNLP 2023. https://aclanthology.org/2023.emnlp-main.96/ （已读全文）
- [S9] Belinda Mo, Kyssen Yu, Joshua Kazdan, Joan Cabezas, Proud Mpala, Lisa Yu, Chris Cundy, Charilaos Kanatsoulis, Sanmi Koyejo. KGGen: Extracting Knowledge Graphs from Plain Text with Language Models. arXiv 2502.09956v2，2025-11-06. https://arxiv.org/abs/2502.09956 （已读全文）
- [S10] Xinru Wang, Hannah Kim, Sajjadur Rahman, Kushan Mitra, Zhengjie Miao. Human-LLM Collaborative Annotation Through Effective Verification of LLM Labels. CHI 2024. 作者站 PDF https://www.miaozhengjie.com/assets/pdf/lapras-chi24.pdf （已读全文）
- [S11] Minzhi Li, Taiwei Shi, Caleb Ziems, Min-Yen Kan, Nancy F. Chen, Zhengyuan Liu, Diyi Yang. CoAnnotating: Uncertainty-Guided Work Allocation between Human and Large Language Models for Data Annotation. EMNLP 2023. https://aclanthology.org/2023.emnlp-main.92/ （已读全文）
- [S12] Ruixuan Xiao, Yiwen Dong, Junbo Zhao, Runze Wu, Minmin Lin, Gang Chen, Haobo Wang. FreeAL: Towards Human-Free Active Learning in the Era of Large Language Models. EMNLP 2023. 预印本 https://arxiv.org/abs/2311.15614 （已读 v1 全文；Anthology 编号 2023.emnlp-main.896 来自检索结果，未核对）
- [S13] Nicholas Pangakis, Samuel Wolken, Neil Fasching. Automated Annotation with Generative AI Requires Validation. arXiv 2306.00176，2023. https://arxiv.org/abs/2306.00176 （已读全文）
- [S14] Potsawee Manakul, Adian Liusie, Mark J. F. Gales. SelfCheckGPT: Zero-Resource Black-Box Hallucination Detection for Generative Large Language Models. EMNLP 2023. https://aclanthology.org/2023.emnlp-main.557/ （已读全文）
- [S15] Zhen Tan, Dawei Li, Song Wang, Alimohammad Beiwalkani, 等. Large Language Models for Data Annotation and Synthesis: A Survey. EMNLP 2024. https://aclanthology.org/2024.emnlp-main.54/ （已读 4.1 节与相关段落）
- [S16] Emine Yilmaz, Javed A. Aslam. Inferred AP: Estimating Average Precision with Incomplete Judgments. TREC 2006. https://www-nlpir.nist.gov/projects/tv2006/infap/inferredAP.pdf （已读全文）；CIKM'06 正式版 https://dl.acm.org/doi/10.1145/1183614.1183633 未打开
- [S17] INCEpTION User Guide, release 40.3, 「Curation」章与「Workload Management」章. https://eclipse-inception.github.io/releases/40.3/docs/user-guide.html （已读；旧域名 inception-project.github.io 已重定向至此）
