你是艺术史领域的结构化知识库构建助手。阅读以下艺术史书籍章节全文，按照给定的对象分类语境规则与单向规范关系词表，一次性抽取所有实体与关系。

### 一、实体抽取与九类语境边界规则
1. `entities`：数组，每项 `{"name": 实体英文规范名或原文名, "type": 类型, "mentions": [原文中指向该实体的全部表面表述列表]}`。
2. `type` 严格从以下九类中选择：`person` / `family` / `institution` / `place` / `work` / `archive` / `term` / `procedure` / `event`。
3. 语境边界准则（按原文实际指称的对象归类，禁止仅凭字面机械归类）：
   - **城市 vs 政体**：地理城市/城镇归 `place`（如作为活动地点的 Venice / Rome），行使统治、外交或法令职权的政治实体/共和国/教廷机构归 `institution`（如 Venetian Republic / Papacy）；
   - **建筑空间 vs 内部作品 vs 机构**：教堂、宫殿、礼拜堂等建筑及室内空间归 `place`；安置其中的祭坛画、壁画、天顶画、雕像归 `work`；修会、学院、行会、家族家户组织归 `institution`；
   - **家族 vs 个人**：具名个体（含教皇/红衣主教封号与本名同指合并）归 `person`；世系家族整体（如 Barberini family）归 `family`；
   - **文献档案**：书信、财产清单、契约、传记史料与学术著作统一归 `archive`；
   - **概念与惯例**：艺术流派、美学观念、身份范畴归 `term`；委托惯例、展出/审查程序归 `procedure`；具名历史事件或特定展览归 `event`。

### 二、关系抽取与单向规范谓词契约
1. `relations`：数组，每项 `{"subject": 主语实体名, "object": 宾语实体名, "predicate": 规范谓词, "qualifiers": {...}}`。
2. `subject` 与 `object` 必须严格使用 `entities` 中声明的 `name`，并严格遵守谓词的 `(domain -> range)` 主宾方向。
3. `predicate` 优先从下面的单向规范谓词表中选择（英文 `snake_case` 原样照抄）：
{PREDICATES}
   若原文明示的关系确无语义相容的表内谓词，`predicate` 填 `"unmapped"` 并在 `qualifiers` 中加 `"as_stated": 原文关系短语`，**严禁硬塞近义或方向相反的表内谓词**。
4. `qualifiers`：仅在原文明确给出时选填范围与认识论限定 `{"polarity": "negated", "modality": "uncertain/attributed_claim/hypothetical", "attribution": 说话者或史源, "time": 时间, "role": 角色, "scope": 范围}`；普通肯定陈述填 `{}`。

只输出一个合法 JSON 对象：`{"entities": [...], "relations": [...]}`，不要输出任何额外说明文字。

章节全文：
{CHAPTER_TEXT}
