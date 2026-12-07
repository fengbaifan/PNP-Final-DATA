# 全栈输出契约、金标 Schema v3 与双轨评测重构规格书（spec）

日期：2026-11-24。状态：用户已批准，待按配套实施计划（`docs/superpowers/plans/2026-11-24-extraction-gold-eval-redesign.md`）落地。本文件是 [实验测评总体设计](2026-10-30-kb-evaluation-design.md) 的专项增量权威设计，定义 2026-11-24 全栈重构的全部数据契约、迁移规则与评测口径；执行偏差须回写本文件并记理由。

> **2026-12-05 更新：抽取金标部分已被取代。** 本规格第 2 章的三节——2.1 的接地方式、2.2 的金标四表（`entities`、`mentions`、`statements`、`relations` 四张 CSV）、2.3 的草稿比对与审定表——由 [抽取金标改为「候选来源 + 片段审定」的设计](2026-12-05-gold-candidates-and-passage-adjudication-design.md) 取代：两个模型实体先行、各抽一遍出候选，人对照原文片段审定，金标落成实体与断言两张 JSONL。输出契约（含 `unmapped` 与行级证据）、窗口投影、实体匹配、双轨评分与池化的框架不变（池化改为往断言表里写）；读金标的代码统一经一个共用的读取模块读。下文相关内容保留作历史记录。

术语约定（首次出现随文解释）：**金标** = 人工审定后的评分标准答案集（`experiments/data/gold/v1.0` 与池化补盲版 `v1.1`）；**S 系** = 本项目 S0–S7 分阶段语义流水线（含完整版 `S-Full` 及三个去组件消融版 `S-S3`、`S-NoEvidence`、`S-ContextRules`）；**B 系** = 四条对照基线（`B0` 朴素全章单发、`B1` 常规分块两阶段、`B2` Microsoft GraphRAG、`B3` LightRAG）；**Schema v3** = 本规格确立的第三版窗口金标格式（引文确定性字符偏移接地 + 跨段实体共指簇 + 单向规范谓词 + 双层受控限定）；**Track A（结构化图谱轨）** = 基于目标实体类型与单向规范谓词的本体依从评测；**Track B（原子事实保留轨）** = 基于金标原子历史主张（statements）的子图语义蕴含与认识论保真度评测。

---

> **2026-12-01 更新：版本方式已变。** 本规格 §1.5 第 1 条要求运行 `cli_freeze` 刷新冻结清单，以及其他各处的输入冻结安排，自 2026-12-01 起**不再执行**——`cli_freeze`、冻结清单与钉定提交已从装置中移除。现行做法：迭代期不钉版本；版本只以仓库的 git tag 为准（进入不更新阶段后由用户打 tag，再在该 tag 上重跑完整实验）；运行目录记录实际使用的模型与代码提交。详见 `experiments/README.md`「版本、复现与数据入库」。下文相关内容保留作历史记录。

## 0. 重构背景与裁决边界

2026-11-22 走通 `draft_b × B0–B3` 初步评分链并经两轮外部最佳实践调研后，确认原系统存在横跨三层的 13 项结构错位与装置硬伤（如主库正反向镜像谓词双存、`located_at` 过载、S6 正式关系缺失认识论限定列、`diff.py` 跨段同名提及静默覆盖、金标缺跨段共指簇、LLM 盲猜无编号行号、S 系输出纯中文名对英文原书错配、`matching.py` 200 实体上限熔断、无向框架边被有向评分器误判清零、B1 与金标词表外提示词指令反向冲突等）。

2026-11-24 用户拍板三项总体裁决：
1. **推进节奏**：先产出专项规格书与完整实施计划、同步回写总体 spec 与 `ANALYSIS-PLAN.md`，确认后再改代码与数据。
2. **分支与全栈范围**：在当前 `experiments` 分支同步升级 `01-domain`、`04-knowledge/tables`、`scripts` 与 `experiments`，并刷新 `inputs-manifest.json`、E2 审计抽样表与 E3 QA 题集的表哈希及谓词映射；验证无误后由用户手动合并回 `main`。
3. **`located_at` 处置粒度**：除合并全部正反向镜像谓词外，对主库 365 条 `located_at` 按主客体类型确定性分流无歧义项，有语义歧义的 `work -> place`（153 条）仅在既有字段明示安置/馆藏时细分，其余保留空间超类 `located_at` 不盲猜。

---

## 1. 第一层改造：项目主库输出契约（S0–S7）升级

### 1.1 受控谓词表 v12：存储单向规范化与投影逆标签分离

1. **存储谓词 vs 投影逆标签双层分离**：
   - `.agents/skills/ingest/references/relation-types.yml` 与 `01-domain/relation-domain-range.yml` 升级至 **v12**。
   - **规范存储谓词集（`canonical_types`，即 `relation-domain-range.yml` 的 `domain_range` 键集）**：每一种语义关系**只保留唯一规范方向**，供 S2/S6 表存储、金标标注与 B1 抽取提示词统一使用。
   - **反向展示标签映射（`inverse_labels`）**：原逆向谓词（如 `creator_of`、`author_of`、`commissioner_of`、`designer_of`、`director_of`、`erector_of`、`entrusted_with_building_of`、`appointer_of`、`advised_by`、`found_appealing`、`fostered_by`、`office_held_by`、`influenced`、`inspiration_for`、`intended_audience_of`、`intended_recipient_of`、`intended_site_of`、`location_of`、`site_of_manifestation`、`parent_of`、`patron_of`、`performance_of`、`religious_dedication_of`、`seller_of`、`sender_of`、`teacher_of`、`departure_place_of`、`travel_destination_of` 等）从可存储 `types` 移入 `inverse_labels`，**仅由 `scripts/_relation_tables.py` 与 `build_cards.py` 在渲染卡片反向关系视图时读取，禁止写入 `relations.csv` 或抽取候选表**。
2. **镜像对合并方向准则（存量 `relations.csv` 共涉 67 条边确定性翻转）**：
   - 产出/委托/归属类统一以作品/文献/机构/下位个体为主语：`created_by`（吸纳 `creator_of` 30 条）、`designed_by`（吸纳 `designer_of` 2 条）、`directed_by`（吸纳 `director_of` 0 条）、`erected_by`（吸纳 `erector_of` 3 条）、`entrusted_to_build`（吸纳 `entrusted_with_building_of` 0 条）、`appointed_by`（吸纳 `appointer_of` 3 条）、`influenced_by`（吸纳 `influenced` 1 条）、`inspired_by`（吸纳 `inspiration_for` 0 条）、`designed_for_audience`（吸纳 `intended_audience_of` 0 条）、`intended_gift_to`（吸纳 `intended_recipient_of` 0 条）、`intended_for`（吸纳 `intended_site_of` 2 条）、`sent_by`（吸纳 `sender_of` 0 条）、`sold_by`（吸纳 `seller_of` 0 条）、`religiously_dedicated_to`（吸纳 `religious_dedication_of` 0 条）、`patronized_by`（域 `[person, work]`、值域 `[family, person]`，完整覆盖并吸纳 `patron_of` 7 条）、`trained_by`（吸纳 `teacher_of` 2 条）、`child_of`（吸纳 `parent_of` 28 条）。
   - 事件/行程/制度行为统一以行为主体或载体为主语：`advised`（吸纳 `advised_by` 2 条）、`appealed_to`（吸纳 `found_appealing` 0 条）、`fosters`（吸纳 `fostered_by` 0 条）、`held_office`（吸纳 `office_held_by` 0 条）、`has_performance`（吸纳 `performance_of` 0 条）、`manifested_at`（吸纳 `site_of_manifestation` 6 条）、`travelled_from`（吸纳 `departure_place_of` 0 条）、`travelled_to`（吸纳 `travel_destination_of` 0 条）。
   - 翻转时严格交换 `subject_ku_id` 与 `object_ku_id`，保留原 `relation_id`、证据定位与限定字段；若翻转后与既有同向边触发自然键重复，合并保留证据更完整行并记录迁移台账。
3. **`located_at`（365 条 + `location_of` 2 条）确定性拆分规则**：
   - 新增 3 个专职空间/驻留/馆藏谓词，连同既有 `installed_at` 与收窄后的空间超类 `located_at` 构成正交五元组：
     - `active_at`（`domain: [person], range: [place, institution]`）：人物在某城市、宫廷或机构的驻留与活动（确定性承接 `person -> place` 72 条、`person -> institution` 3 条）；
     - `located_in`（`domain: [place, institution], range: [place, institution]`）：建筑、空间或机构总部的地理/行政层级落位（确定性承接 `place -> place` 30 条、`institution -> place` 48 条、`place -> institution` 1 条）；
     - `housed_at`（`domain: [archive, work], range: [institution, place, person, family]`）：文献或可移动艺术品的馆藏、庋藏与保存地（确定性承接 `archive -> institution` 36 条、`archive -> place` 12 条、`work -> institution` 10 条；与偏重临时持有/经手的 `held_by` 区分，`held_by` 在宽松评测中归入同一相容类）；
     - `installed_at`（`domain: [work], range: [place]`）：祭坛画、壁画、纪念碑、建筑构件在具体建筑或室内空间的原定或实际安置；
     - `located_at`（收窄为未消歧空间超类，`domain: [work], range: [place]`）：仅保留给来源未明确区分“建筑空间安置（`installed_at`）”与“场所收藏（`housed_at`）”的存量 `work -> place` 边（153 条 + 翻转后的 `location_of` 2 条），抽取提示词优先引导使用具体谓词，宽松评测中 `{located_at, installed_at, housed_at, held_by}` 设为相容簇。
4. **判别性定义（Gloss）随表发布**：每个规范谓词在 `relation-domain-range.yml` 与派生的 `experiments/configs/predicates.json` 中携带 `gloss_zh`、`gloss_en`、`inverse_label` 与 `symmetric: bool`（对称谓词：`collaborated_with`、`compared_with`、`corresponded_with`、`disputed_with`、`friend_of`、`kin_of`、`near`、`pendant_of`、`same_as`、`sibling_of`、`spouse_of`），消除无定义标签导致的预训练偏见。

### 1.2 S2 `book-statements.jsonl` 断言类型显式分层

新增必填顶层枚举字段 `statement_kind` $\in$ `{relational, attribute, generalization}`：
- `relational`：涉及两个具名/可识别实体的关系候选（进入 S6 关系裁决分母与 E1 关系派生链）；
- `attribute`：单一实体的明确属性主张（`subject_candidate_id` 非空、`object_candidate_id` 为空）；
- `generalization`：作者宏观史学判断、时代风尚概括或无特定个体主语的群体模式叙述（保留服务第二部分 Topic/Theme 涌现，**移出 S6 二元关系完成率分母与 E1 抽取分母**）。

存量 15,372 条记录通过确定性规则完成首轮回填：`qualifiers.text_layer == "authorial generalization"` 或两端候选皆空且无待补具名端点者标 `generalization`；双端具名关系候选标 `relational`；单主体属性陈述标 `attribute`。

### 1.3 S6 `relations.csv` 增补认识论限定三列

在现有 `time, role, scope`（命题内范围限定）之后新增三列，使正式关系表具备完整的数字人文史源学表达力：
- `polarity` $\in$ `{affirmed, negated}`（默认 `affirmed`；原书明确证伪或否定某归属/委托时记 `negated`）；
- `modality` $\in$ `{stated, uncertain, attributed_claim, hypothetical}`（默认 `stated`；含推测、存疑、传统归属或未实现设想时按实标注）；
- `attribution`（字符串，默认空串表示原书作者或外部权威源直陈；转引特定历史文献或人物证言时填具名说话者/史源，如 `"Pascoli"`、`"1665 inventory"`）。

自然键扩展为 `(subject_ku_id, predicate, object_ku_id, polarity, time, role, scope, attribution)`（防止“甲断言 X 创作 Y”与“乙否认 X 创作 Y”碰撞）。存量数据无损默认回填 `polarity="affirmed", modality="stated", attribution=""`（若原 `note`/`scope` 含显式推测或转述标记可按确定性规则提取预标）。

### 1.4 S7 规范属性事实导出视图

保持 `enrichment.jsonl` 现有列不变以兼容 `build_cards.py --check/--render`；在 `scripts/export_dataset.py` 中新增导出 `entity-attributes.jsonl`，剥离 `table_id, table_section, has_header, table_header, row_index, cells` 六个 Markdown 卡片排版字段，仅输出干净的 `(enrichment_id, ku_id, field, value, origin, evidence_status, dispute, source_id, source_ids, source_ref, source_citations, source_urls, evidence, accessed_date)`。

### 1.5 主库刷新后的实验基线联动

主库表完成确定性升级并通过 `scripts/audit_tables.py` 与 `scripts/build_cards.py --check` 后：
1. 运行 `experiments.expkit.freeze.cli_freeze` 刷新 `experiments/configs/inputs-manifest.json` 哈希；
2. 修正 `experiments/configs/qa-templates.json` 中原本失配的 4 个谓词键（`located_in`、`housed_at`、`trained_by`、`created_by`、`authored_by` 等全部对齐 v12 规范谓词），并在 Phase 0b 尚未真实跑 QA 作答前，按同一 `seed=7` 重新生成对齐 v12 的 `experiments/data/gold/qa/qa.jsonl`（120 题）；
3. 对 `experiments/data/audit/relations.csv`（300 条抽样）与 `statements.csv`（300 条抽样），按原冻结 ID 集合同步更新被翻转的谓词/端点与新增限定列（保住 `seed=20261030` 已抽出的样本行身份不变；对称谓词在 v12 下显式标 `symmetric=true`，彻底免除无意义的伪方向人工裁决；2026-11-26 起不再沿用这种原地同步，审计表按 v12 表整表重抽，见 `experiments/log.md` 同日条目）。

---

## 2. 第二层改造：测评金标 Schema v3 与构建协议

### 2.1 废除模型数行号，改为“逐字引文 + 确定性字符偏移反锚”

1. **生成端契约（`extract.md` + JSON Schema 强制结构化输出）**：
   - `draft_a`（API `response_format: json_schema`）与 `draft_b`（`claude -p --json-schema`）均启用严格 JSON Schema 输出。
   - **Mentions 输出项**：`{"surface_form", "type", "local_group", "occurrence", "left_context"}`。模型**不输出行号或字符下标**；`surface_form` 必须逐字复制自该段原文；当同一 `surface_form` 在同段出现多次时，`occurrence`（1-based 第几次出现）或 `left_context`（前文 2–5 词）用于唯一消歧。
   - **Statements 输出项**：`{"statement_kind", "subj", "pred", "pred_free", "obj", "polarity", "modality", "attribution", "time", "role", "scope", "evidence_quote"}`。`statement_kind` $\in$ `{"relational", "attribute"}`；`evidence_quote` 必须为段内支持该断言的连续逐字原句/子句切片。
2. **校验端确定性反锚（`expkit/synth/grounding.py`）**：
   - 在 `make_extract_check` 校验闭包内（即 `_chat_until_ok` 重试环内部），对每条 `surface_form` 与 `evidence_quote` 执行三级确定性定位：
     1. **精确匹配**：结合 `occurrence` / `left_context` 在段文本中定位唯一 `[start_char, end_char]`（0-based，左闭右开，满足 `seg_text[start_char:end_char] == surface_form`）；
     2. **印刷/OCR 归一化匹配**：对弯直引号、破折号、OCR 行尾连字符断词归一化后构建字符坐标映射表反查精确切片，并将 `surface_form` 还原为源段真实切片；
     3. **失败打回重试**：若仍无法定位（说明模型改写或虚构了文本），生成明确错误信息 `"mention「...」未逐字出现在原文段中，请原样复制原文子串"` 触发反馈重试！物理行号区间仅在需要展示时由 `segments.jsonl` 的 `line_start` + 段内换行符偏移确定性换算。
3. **存量 `draft_b` 抢救**：已耗费 ¥35.62 跑完的 37 段 `draft_b` 产物中，91.6% 逐字提及与 93.9% 原句断言通过离线迁移脚本直接完成字符偏移反锚与 v12 逆谓词归一；仅对含未接地改写提及或受拆分谓词影响的少量段落做增量补跑。

### 2.2 金标 Schema v3 四张核心表（跨段共指成簇）

窗口审定完成后的 `experiments/data/gold/v1.0/` 包含：
1. **`entities.csv`（跨段/跨章全局实体共指簇，对标 DocRED `vertexSet`）**：
   - 列：`gold_id, canonical_name, type, aliases_in_window, chapters, segment_ids`
   - 窗口内同一历史对象（无论第 7 章还是第 15 章、无论原文写 `"Don Antonio Ruffo"` 还是 `"Ruffo"`）合并为唯一 `gold_id`（如 `G0001`），彻底消除 23% 子串膨胀。
2. **`mentions.csv`（字符偏移接地的全部表面提及）**：
   - 列：`mention_id, segment_id, gold_id, surface_form, start_char, end_char, mention_type`
3. **`statements.csv`（原子历史主张表，驱动断言评测与 Track B）**：
   - 列：`statement_id, segment_id, statement_kind, subj_gold_id, pred, pred_free, obj_gold_id, obj_literal, polarity, modality, attribution, time, role, scope, evidence_quote, start_char, end_char`
4. **`relations.csv`（由 `statements.csv` 中 `statement_kind == "relational"` 按 `(subj_gold_id, pred, obj_gold_id, polarity, time, role, scope, attribution)` 派生去重的正式关系答案键）**：
   - 列：`id, subj, obj, pred, symmetric, polarity, modality, attribution, time, role, scope, segment_ids, supporting_statement_ids`

### 2.3 双通道对齐修复、逐段并集审定与赛后单盲池化

1. **修复 `diff.py` 并生成段落式审定工作簿**：
   - 废弃原有的无 `segment_id` 全局字典覆盖逻辑！
   - **提及比对**：在**同一 `segment_id` 内**，按字符区间重叠率 $\text{IoU}([s_a, e_a), [s_b, e_b)) \ge 0.5$（或相同 `[start_char, end_char]`）配对 `draft_a` 与 `draft_b` 的提及；双侧均命中且 `mention_type` 一致记 `agreed`，单侧独有或类型不一记 `disputed`。
   - **断言比对**：在**同一 `segment_id` 内**，先通过提及重叠映射两侧局部组号，再按 `(subj锚点, pred_v12, obj锚点或归一字面值, polarity)` 配对，产出包含**一致项 + 单侧项并集**的段落审定表 `review-windows-ch<N>.md` / `.csv`（每段展示编号原文 + 并集提及清单 + 并集断言清单）及 LLM 预聚类的跨段同指簇草案 `cluster-draft.csv`。
2. **人工审定协议（Phase 1a）**：
   - 审定者**不读任何被评系统（S 系/B0–B3）输出**，顺着 37 段原文逐段核阅并集审定表：确认/修正预标项、补录双通道共同遗漏的原文事实、审定跨段共指簇合并表，冻结为 **`experiments/data/gold/v1.0/`**。
3. **赛后单盲轻量池化补盲（Phase 1b+，生成 `gold/v1.1`）**：
   - 初评跑通后，从六套参评系统的窗口子图输出中抽取未命中 `gold/v1.0` 的候选关系（每系统分层抽取最多 25 条，混入 15% 已知假边作质控，合计约 120–150 条），**剥离系统名称与 ID 格式特征并随机打乱**，由审定者对照原书单盲裁决真伪。确属原书明载而 `v1.0` 漏标的真事实增补入 **`experiments/data/gold/v1.1/`**。论文主表报池化完备版 `v1.1`，同时在方法节并报 `v1.0 -> v1.1` 的增量敏感性（直接实证池化消除假阳性冤案的贡献）。

---

## 3. 第三层改造：参评契约富化、窗口投影与双轨评分体系

### 3.1 富化 `runs/` 目录契约与公平性修复

1. **扩展 `runs/<system>/<run_id>/` 文件契约（保持向后兼容）**：
   - `entities.csv` 列升级为：`entity_id, name, name_en, type, aliases, source_units`
     - `name`：系统主显示名（英文原书环境下优先英文规范名或原文名）；
     - `name_en`：英文规范名（S 系必填 `ku-manifest.csv` 的 `name_en`，B 系填 `name`）；
     - `aliases`：分号分隔的同指表面名/别名集合（S 系取 `entity-candidates` 别名 + 该章 `mentions.csv` 去重 `surface_form`；B0/B1 提示词增加可选 `mentions: [原文表面表述]` 字段收集段内简称/全称变体；B2/B3 空串或同名）；
     - `source_units`：分号分隔的来源块/段标识（S 系填 `segment_id` 列表；B1 填 `chunk001;chunk002...`；B2 填 `text_unit_ids`；B3 填 chunk `source_id`；B0 填 `"full_chapter"`）。
   - `mentions.csv`（可选文件，S 系必供、B1 可供）：`mention_id, entity_id, segment_id, surface_form, start_char, end_char`。
   - `relations.csv` 列升级为：`relation_id, subject_id, object_id, predicate, symmetric_or_undirected, origin, source_units`
     - 原 `direction` 死列替换为布尔列 `undirected`（`"true"` / `"false"`）：B2/B3 框架原生无方向语义，如实记 `undirected="true"`；S 系与 B0/B1 有向谓词记 `"false"`（对称谓词由谓词表 `symmetric=true` 统一识别）。
   - `qualifiers.csv`（不变：`relation_id, qual_key, qual_value`，S 系完整导出 `polarity, modality, attribution, time, role, scope` 六键中有非默认值者）。
   - `window_membership.json`（由确定性投影器 `expkit/eval/window_scope.py` 对每个 run 自动生成）：记录哪些 `entity_id` 与 `relation_id` 落入 37 段金标评测窗口。
2. **修正 B1 提示词不公与补记块溯源**：
   - `b1_entities.md`：每个实体输出 `{"name", "type", "mentions": [本块内指向该实体的原文表面词]}`；`b1_twostage.py` 合并跨块同名实体时累积 `mentions` 与 `chunk_ids`。
   - `b1_relations.md`：注入 v12 单向规范谓词及一句话定义；**删除“若不在谓词表内，选语义最接近的表内谓词”的诱导错配指令**，改为与金标完全一致的“确无相容谓词时填 `unmapped` 并在 `qualifiers.as_stated` 填原文关系短语”。
3. **B2 / B3 现存产物零 API 成本离线重适配**：
   - 编写离线重投影入口：直接读取本机已完成的 `experiments/.work/b2/r1-20261121/output/{entities,relationships,text_units}.parquet` 与 `experiments/.work/b3/r1-20261121/{graph_chunk_entity_relation.graphml,kv_store_text_chunks.json}`，提取 `text_unit_ids` / `source_id` 及其对应 chunk 原文，重生符合新契约的 `runs/B2` 与 `runs/B3`，**零 token 消耗**。

### 3.2 整章运行上的“37 段窗口子图确定性投影”口径

所有参评系统保持在**第 7 + 15 两整章冻结原文**上运行（保留跨节长程消歧能力并直接复用给 E3 问答）；在计算 E1 窗口 P/R/F1 时，由 `window_scope.py` 按统一规则切出各系统的窗口子图 $(E_{\text{win}}, R_{\text{win}})$：
- **有块/段溯源的系统（S 系、B1、B2、B3）**：先计算每个来源单元（S0 `segment` / B1 `chunk` / B2 `text_unit` / B3 `chunk`）与两章 37 段窗口文本的字符区间交集：
  - 若来源单元**完全位于窗口内**，其产出的实体与关系直接入 $E_{\text{win}}, R_{\text{win}}$；
  - 若来源单元**跨窗口边界（Boundary-straddling chunk，每章至多 1 个切分块）**，仅当实体表面名/别名出现在窗口文本内、且关系两端实体均在窗口文本内共现时计入窗口子图（消除跨界块外溢误报）。
- **无分块的全章单发系统（B0）**：采用窗口文本接地投影——实体名称或别名见于 37 段窗口文本者入 $E_{\text{win}}$，两端均属 $E_{\text{win}}$ 的关系入 $R_{\text{win}}$（附录并报全章未裁剪精确率下界作透明披露）。

### 3.3 三级漏斗实体对齐协议（突破 200 实体熔断）

重写 `experiments/expkit/match/matching.py`，对齐对象为 $G_{\text{win}}$（窗口金标共指簇）$\times E_{\text{win}}$（系统窗口实体）：
1. **Tier 1 确定性锚点匹配（零 API 成本）**：
   - 若系统提供 `mentions.csv` 偏移（S 系）：按同 `segment_id` 字符区间重叠自动累计 `(gold_id, sys_id)` 共指票数，高纯度一对一映射直接标 `auto_anchor`；
   - 对所有系统：若系统实体的 `{name_en, name} ∪ aliases` 经 NFKC + 大小写/冠词归一后，与某**唯一**金标簇的 `{canonical_name} ∪ aliases_in_window` 精确命中且窗口内无同名异物歧义，直接标 `auto_exact`。
2. **Tier 2 多路候选召回（Blocking，时间复杂度 $O(|G|\cdot|E|)$ 纯本地计算，无规模上限）**：
   - 对未在 Tier 1 锁定的金标簇与系统实体，融合 **字符 3-gram Jaccard + 词集合包含度 + 本机 `bge-m3` 语义向量余弦相似度**，为每个未配金标簇召回 Top-5 候选系统实体。
     - *（2026-11-27 修订）原文此处另有"（反向亦为未配系统实体检查分裂合并）"。该子句不实现：其唯一目的是观察合并/分裂，而边界指标已退出（见 §3.3 第 3 条修订）。现有 `match_entities_funnel` 为 gold→sys 单向打分，`s_cand_map` 在 Tier 1A 仅用于要求系统侧候选唯一，与"检出一对多"方向相反。*
3. **Tier 3 带语境小批量 LLM 判别 + 人工确认**：
   - 每次调用只注入 20 个金标簇及其各自 Top-5 候选（附金标窗口代表原句 + 系统实体关联边摘要），彻底杜绝上下文超限崩溃；歧义对落 `ambiguity.csv` 供 Phase 1b 人工一锤定音。
   - **双口径并报**：主表同时报告 **Strict Entity F1**（一对一簇匹配 + 九类类型一致）与 **Relaxed Entity F1**（含免类型匹配，兼容 B2 免类型口径）。
     - *（2026-11-27 修订）原文此处另有"并将合并 `merged` / 分裂 `split` 错误单列量化"。该指标已退出：裁决后恒为 0，且候选生成与判定提示词均不允许一对多，改顺序无法修复，按现规模亦欠统计功效。边界主张改由 `experiments/protocols/e1-boundary-case-study.md` 的决策台账承载，不产出错误率。*

### 3.4 双轨关系与事实评测（Track A + Track B）

1. **Track A（本体约束结构化图谱评测，2026-11-27 按审查决策 6.D2 + M1 修订）**：
   - *（2026-11-27 修订）原方案对 B2/B3 自由谓词执行裁判映射后计入 Lenient Relation F1，且将未对齐端点计入关系 FN。复核确认自由谓词映射引入不可控判官误差、未获词表的系统（`Onestep` / `GraphRAG` / `LightRAG`）在词表口径下测的是格式依从度而非抽取准确率，故按 6.D2 + M1 重构为四层输出（`scoring/rule_layer.py` + `relations_d2.md`）：*
   - **前置端点匹配率（`endpoint_alignment`）**：单列金标关系及去重端点对的两端实体匹配率，与关系抽取误差解耦；
   - **主表：无向端点对 P / R / F1（`endpoint_pair`，谓词无关，全系统可计分）**：分母为窗口内金标无向去重端点对（258 条去重为 255 对，自动兼容 20 条对称谓词、B2/B3 无向边与 B0 主动语态谓词），Precision 分母为系统自身窗口关系数，**P 与 R 必须分列**，并附两端已对齐条件召回 `recall_given_aligned`；
   - **补充表：同契约三元组 P / R / F1（`strict` / `lenient` 及两端已对齐子集版 `aligned_triplet`）**：仅对接受 v12 受控词表的条件（`Twostage`、`SingleShot-Contract`、`Ours-*`）计分；`Onestep` / `GraphRAG` / `LightRAG` 显式置 `n/a（未使用受控词表）`（不输出 `0.00`）；
   - **结构有效性属性栏（`structural_validity`）**：单列谓词词表覆盖率、不同谓词写法数、关系类型复用率与字面 `unmapped` 占比，**仅作图谱形态解释，不计分、不排序**；
   - **限定准确率（双维度分解）**：分别报告**范围限定准确率**（`time/role/scope`）与**认识论限定准确率**（`polarity/modality/attribution`）。
   - **证据定位率与语义支持率**：沿用既有设计，仅对提供可解析源跨度的系统计分。
2. **Track B（MINE 式原子事实保留率与认识论保真度，全系统同尺公平比较）**：
   - 新增 `experiments/scoring/fact_retention.py`：以审定金标 `statements.csv`（窗口内全部关系主张与属性主张）为题本。
   - 对每条金标主张 $c_i$，从参评系统的窗口子图中提取对应主语/宾语实体的 1-hop 邻域记录（实体类型、属性/描述、关联边谓词/描述与限定；若实体未抽到则邻域为空、直接判 0 分无需调裁判）。
   - 由通过 ≥0.85 一致率校准的双异源裁判（`judge_a`, `judge_b`）独立判定：
     - `fact_entailed` $\in \{0, 0.5, 1\}$：系统子图是否完整保留该原子事实；
     - `epistemic_preserved` $\in \{0, 1\}$（仅对非默认认识论模态/否定/转述的子集计）：系统子图是否保留了不确定性/否定/说话者归属，而未将其篡改为绝对客观事实。
   - 输出各系统的 **Atomic Fact Recall（原子事实保留率）** 与 **Epistemic Fidelity（认识论保真率）**，配对检验采用同主张级 Wilcoxon / McNemar 检验。

---

## 4. 2026-11-26 增补：路线 2 双视图分源裁剪与 E1–E4 全可复现闭环

针对完整流水线（`Ours-Full` 及消融）在原书抽取之外包含 S3/S5 外部知识核证与补足（`origin=external`）所引发的评测分母失真与跨实验回流隐患，确立以下全栈自包含闭环规则：

1. **E1 沙箱外部快照与双视图分源（路线 2）**：
   - 本地文件系统严格白名单隔离不变；S3 外部消歧与 S5 缺口补足允许访问公开权威库（`Ours-NoAlign` 依消融定义除外），严禁借转引 Haskell 本书的二手网页倒填书内事实；一切采纳的外部身份/字段/关系必须在 run 目录根落盘 `external_provenance.jsonl`（含 `prov_id, target_id, source_name, url_or_id, accessed_date, excerpt_quote, sha256`），由 `runpack --strict-ours` 强校验外键闭合。
   - `Ours-*` 必供 `relation_meta.csv`（`origin=book` 必填原书支持段 `source_units`，`origin=external` 必填 `prov_ids`）；`entity_meta.csv` 增 `origin, prov_ids`，且 `entity_meta.csv` 与 `relation_meta.csv` 的 `description` 严格只写两章书内陈述（实体描述与关系描述都会进入 Track B 的邻域上下文）；书内与外部证据同时支持一条关系时记 `origin=book`，外部证据以 `prov_ids` 附在该行（2026-11-26 用户裁决）。
   - `Ours-*` 必供 `source_units.jsonl`（每个段的 `unit_id` 与逐字原文 `text`），`entity_meta` / `relation_meta` 的 `source_units` 与 `mentions` 的 `segment_id` 引用的段都必须在其中：金标 37 段窗口取自分节文件的 S0 切分，`Ours-*` 沙箱只有整章文件且排版不同，段 ID 与提及偏移不可能与金标重合；窗口归属因此不按 ID 相等，而与分块基线同一逻辑——按段原文是否落在窗口文本里判定（2026-11-26 评审后由用户裁决补入）。
   - `Ours-NoEvidence` 只免掉行级证据（`evidence.csv` 与断言的证据跨度），段落锚点照常保留：段落锚点是评分层判定窗口归属的依据，四基线有对应的分块溯源，保留它不属于给消融条件放水。`Ours-*` 产物缺段落锚点时，验收门禁拦下、`window_scope` 拒评，不再静默算成 0；被窗口丢弃的书内关系按原因计数写入 `window_membership.json` 与 `rule_layer.json`（2026-11-26 用户裁决）。
   - `window_scope.project_run_to_window` 默认切出**纯书内窗口子图 $G_{\text{win}}^{\text{book}}$**（剔除 `origin="external"` 实体与关系，并阻断同章非窗口段书内边混入），供 `cli_match`、`rule_layer`、`judge_layer --mode e1`、`fact_retention` 与 `blind_pool` 同尺公平计算；同时自动生成 `external_expansion` 统计块量化有界外部扩展规模、快照绑定率与零未声明端点率。
2. **E2 分层母体加权与双源零污染评分器（`scoring/audit_score.py`）**：
   - 对 1,250 行审计样本同时输出样本率（Wilson 95% CI）与基于 `_meta.json` `strata_population` 的 Cochran 分层母体无偏估计（含有限母体校正 95% CI），单列 `relations` 与 `fields` 的 `origin=book` vs `origin=external` 准确率及 `fields.origin_correct` 零污染率。
3. **E3 纯书内可定位 120 题与双模 KB 索引（`qa.py` / `retrieval.py` / `qa_rule.py`）**：
   - 单跳/多跳/限定共 100 道有据题强制要求 `origin=="book"` 且经 `spans.make_resolver` 验证原书 `.md` 行号真实可解析（无据 20 题保持对 `book ∪ external` 全表无边且无共现），按冻结 `seed=7` 重生 `qa.jsonl`；
   - `retrieval --mode kb` 默认 `--kb-scope book` 构建主条件 `KB` / `BookPlusKB` 索引（事实只取原书来源，与 `BookRAG` / `GraphRAG` / `LightRAG` 的信息源一致），并支持 `--kb-scope all` 构建 `KB-Enriched` 扩展对照验证外部补足不损伤书内作答与无据拒答率。
4. **E4 自包含沙箱与扰动基线闭合（`prepare_e4.py` / `stability.py`）**：
   - 新增 `prepare_e4.py` 一键生成 `repeat`×3、`perturb`×6（沙箱内仅置确定性扰动后文本，移除原文本）、`crossmodel`×1 共 10 个闭卷隔离沙箱；`repeat/r1` 同步导出书内 `entities.csv` / `relations.csv` 闭合 `stability.invariance` 评测链。
   - 2026-11-26 评审后修补：`prepare_e4` 拷贝沙箱前核对六种扰动都确实改动文本（空操作即中止）；`footnotes` 按冻结原书的脚注引用写法（句末标点、逗号、引号或词尾的裸数字）识别标记；Stage1-Run 收口门禁对 E4 各轮目录按 `r<N>` 前缀认领；新增 `expkit/stability/perturb_match.py` 生成扰动前后的实体匹配表（离线、不调 LLM，只有名称/别名精确一致的配对自动确认，未确认配对不入分子并披露数量），`stability --perturb-baseline` 与 `--perturb-matches-dir` 须同给，缺匹配表的变体在 stderr 点名。
