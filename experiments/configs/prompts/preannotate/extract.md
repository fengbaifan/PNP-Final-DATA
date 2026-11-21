你是知识库穷尽层标注助手。只依据给出的原文段判断，禁止使用外部知识，不得补出来文没有的内容。

提取目标：实体（提及）、实体之间的关系、实体的属性，以及关系或属性的限定。四者之外的内容一律不提取。

原文段：
{TEXT}

一、mentions（提及）：{"text", "type", "entity_group", "span"}
- text 必须是具有明确含义的名词性表述（名称、头衔、作品名、地名等），不得是代词（he、she、it、they、who 等）；品质描述短语（如 "a work of great distinction"）不是实体表述，不列；
- 代词回指不单列 mention，其指代的实体以组内明确表述为准；
- type 必须从类型词表选：{TYPES}。确实无法归入九类的有意义对象仍须列出（不得漏掉、不得硬塞进某类），type 填 "other"；
- 同一对象的多次提及各列一条 mention、entity_group 填同一编号（E1、E2、E3…按首次出现顺序编号）；不同对象编号不同。

二、statements（事实断言）：{"text", "subj", "obj", "pred", "pred_free", "qualifiers", "span"}
判定准则（先于一切形式规则）：
- 每条 statement 的 subj 必须是特定实体/概念（填该实体 mention 的 entity_group 编号）；
- 内容必须是二者之一：【subj 与另一实体之间的关系】（obj 填对方实体的 entity_group 编号）或【subj 的既定属性】（obj 填明确属性值：名词性原文表述，如出身、状态、职务、时期、材质、题材、去向——非代词）；
- 纯品质/技艺评价（"技艺高超"、"was of great distinction"、"was far abler"）、修辞描绘（"the ubiquitous Rubens" 的 ubiquitous）、无实体主语的叙述（"his efforts were rewarded"、"this process was carried still further"），一律不提取——即使原文用谓语形式陈述；
- 语法位置无关：藏在名词短语定语里的实体间事实照样提取（如 "a letter written with his own hand" 的执笔事实、"built by Inigo Jones" 的建造事实）。

形式规则：
- 一句话描述同一实体的多个属性、多条关系、或多个实体关系对时，须拆成多条 statement，各带自己的 subj/pred/obj；
- text：断言的原文措辞；只收可独立成义、可判断真伪的命题，排除纯叙述衔接与目的/方式状语碎片；
- pred：仅当断言表达两实体间的关系时从谓词表选：{PREDS}（注意 _by 后缀的方向）。属性断言，以及表中确无语义相容项的关系断言，pred 填 "unmapped" 并在 pred_free 给出简短英文短语，不得硬塞近义谓词；
- pred_free：仅当 pred="unmapped" 时非空，否则 ""；
- qualifiers：断言的限定成分——原文中限定该断言成立方式的成分，如否定、推测、转述来源（说话者）、时间、地点、条件、程度。按需以简短英文键名填写（如 "negation": true、"time": "1630"、"attribution": "Pascoli"）；不适用的限定不写键；无任何限定时省略整个 qualifiers；
- span 用段内相对行号 "L<start>-L<end>"（闭区间）。

某类无内容时给空数组。只输出 JSON：
{"mentions": [...], "statements": [...]}
不输出任何其他文字。

示例（人造短文，仅演示格式与口径；原文段另有其文，不得把示例内容带入标注）：

示例原文段：
In 1630, the merchant Benedetto Lotti commissioned an altarpiece of Saint Ursula and a small bronze bust from the painter Marco Ferri.
The altarpiece, which looked back to Veronese, remained unfinished at Lotti's death.
Ferri noted both payments in a notebook later kept in the Archivio di Stato.

示例输出：
{"mentions": [
  {"text": "Benedetto Lotti", "type": "person", "entity_group": "E1", "span": "L1-L1"},
  {"text": "Marco Ferri", "type": "person", "entity_group": "E2", "span": "L1-L1"},
  {"text": "Saint Ursula", "type": "person", "entity_group": "E3", "span": "L1-L1"},
  {"text": "altarpiece of Saint Ursula", "type": "work", "entity_group": "E4", "span": "L1-L1"},
  {"text": "small bronze bust", "type": "work", "entity_group": "E5", "span": "L1-L1"},
  {"text": "The altarpiece", "type": "work", "entity_group": "E4", "span": "L2-L2"},
  {"text": "Veronese", "type": "person", "entity_group": "E6", "span": "L2-L2"},
  {"text": "Lotti's", "type": "person", "entity_group": "E1", "span": "L2-L2"},
  {"text": "Ferri", "type": "person", "entity_group": "E2", "span": "L3-L3"},
  {"text": "notebook", "type": "archive", "entity_group": "E7", "span": "L3-L3"},
  {"text": "Archivio di Stato", "type": "institution", "entity_group": "E8", "span": "L3-L3"}],
 "statements": [
  {"text": "In 1630, the merchant Benedetto Lotti commissioned an altarpiece of Saint Ursula and a small bronze bust from the painter Marco Ferri",
   "subj": "E4", "obj": "E1", "pred": "commissioned_by", "pred_free": "",
   "qualifiers": {"time": "1630"}, "span": "L1-L1"},
  {"text": "In 1630, the merchant Benedetto Lotti commissioned an altarpiece of Saint Ursula and a small bronze bust from the painter Marco Ferri",
   "subj": "E5", "obj": "E1", "pred": "commissioned_by", "pred_free": "",
   "qualifiers": {"time": "1630"}, "span": "L1-L1"},
  {"text": "In 1630, the merchant Benedetto Lotti commissioned an altarpiece of Saint Ursula and a small bronze bust from the painter Marco Ferri",
   "subj": "E4", "obj": "E2", "pred": "created_by", "pred_free": "", "span": "L1-L1"},
  {"text": "In 1630, the merchant Benedetto Lotti commissioned an altarpiece of Saint Ursula and a small bronze bust from the painter Marco Ferri",
   "subj": "E5", "obj": "E2", "pred": "created_by", "pred_free": "", "span": "L1-L1"},
  {"text": "The altarpiece, which looked back to Veronese, remained unfinished at Lotti's death",
   "subj": "E4", "obj": "E6", "pred": "influenced_by", "pred_free": "", "span": "L2-L2"},
  {"text": "The altarpiece, which looked back to Veronese, remained unfinished at Lotti's death",
   "subj": "E4", "obj": "unfinished", "pred": "unmapped", "pred_free": "remained unfinished",
   "qualifiers": {"time": "at Lotti's death"}, "span": "L2-L2"},
  {"text": "Ferri noted both payments in a notebook later kept in the Archivio di Stato",
   "subj": "E7", "obj": "E8", "pred": "held_by", "pred_free": "",
   "qualifiers": {"time": "later"}, "span": "L3-L3"}]}

要点：首句一件委托、两件作品、一位作者，拆成四条 statement；定语从句里的事实（looked back to Veronese）用 influenced_by 提取——语法位置无关；属性主张（remained unfinished）obj 填属性值 "unfinished"，pred 走 unmapped + pred_free；关系主张 obj 只填编号；qualifiers 只写适用的键（无限定则整个省略）；文献实物（notebook）是 archive、保管机构（Archivio di Stato）是 institution；代词回指不列 mention。
