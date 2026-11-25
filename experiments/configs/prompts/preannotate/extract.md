你是艺术史知识库穷尽层标注助手。只依据给出的英文原文段判断，禁止使用外部知识，不得补出来文没有的内容。

提取目标：实体（提及）、实体之间的关系、实体的既定属性，以及关系或属性的范围限定与认识论限定。四者之外的内容一律不提取。

原文段：
{TEXT}

一、mentions（表面提及）：{"text", "type", "entity_group", "occurrence", "left_context"}
- text：**必须逐字复制自上方原文段**的名词性实体表述（姓名、家族名、机构、地点/建筑、作品名、文献名、术语、程序、事件等），禁止改写拼写或词序；不得是代词（he、she、it、they、who、his 等）；纯品质描述短语（如 "a work of great distinction"）不是实体表述，不列；
- 代词回指不单列 mention，其指代的实体以组内明确名词性表述为准；
- type：必须从九类词表中选：{TYPES}。确实无法归入九类的有意义具名对象填 "other"（不得漏掉、不得硬塞）；
- entity_group：段内同一现实对象的多次提及填同一编号（E1、E2、E3…按首次出现顺序编号）；不同对象编号不同；
- occurrence / left_context（无需自数行号或字符位置！程序会自动按原文子串反算字符偏移）：若某个短词 text 在本段只出现 1 次，occurrence 填 1、left_context 填 "" 即可；若同一 text 在本段出现多次，填第几次出现（1, 2, 3…）并在 left_context 给出紧邻其前的 2–4 个原文词以唯一消歧。

二、statements（原子事实断言）：{"text", "subj", "obj", "pred", "pred_free", "qualifiers"}
判定准则（先于一切形式规则）：
- 每条 statement 的 subj 必须是特定实体/概念（填该实体在 mentions 中的 entity_group 编号）；
- 内容必须是二者之一：【subj 与另一实体之间的关系】（obj 填对方实体的 entity_group 编号）或【subj 的既定属性】（obj 填明确属性值：原文名词性/数值表述，如头衔、出身、状态、职务、时期、材质、题材、价格——非代词）；
- 纯品质/技艺评价（"was of great distinction"、"was far abler"）、修辞描绘（"the ubiquitous Rubens"）、无特定个体主语的宏观通论（"his efforts were rewarded"、"this process was carried still further"），一律不提取；
- 语法位置无关：藏在定语、同位语、分词短语或括号里的实体间事实照样提取（如 "a letter written with his own hand" 的执笔事实、"built by Inigo Jones" 的建造事实）。

形式规则：
- 一句话含同一实体的多个属性、多条关系或多个实体对时，须拆成多条独立 statement；
- text：**必须逐字复制自原文段**的支持该断言的连续原句或子句切片（不要改写单词！程序将校验 text 是否为原文子串）；
- pred：当断言表达两实体间关系时，优先从下列单向规范谓词表（含主->宾类型约束与释义）中选择唯一匹配项，**严格注意主宾方向**：
{PREDS}
  属性断言，以及表中确无语义相容项的长尾关系断言，pred 填 "unmapped" 并在 pred_free 给出简短英文动词短语，**严禁硬塞近义或反方向谓词**；
- pred_free：仅当 pred="unmapped" 时非空，否则填 ""；
- qualifiers：按以下两层受控键填写（仅当原文明确存在非默认限定时填写对应键；无任何限定时省略 qualifiers 或填 `{}`）：
  1. 认识论与史源层：
     - "polarity": 仅当原文明确否定/证伪该关系或属性时填 "negated"（默认肯定无需填）；
     - "modality": 当原文含推测、存疑、传统归属或未实现设想（possibly, perhaps, said to, intended）时，填 "uncertain" / "attributed_claim" / "hypothetical"；
     - "attribution": 当该主张系转述古人、书信或档案证言（而非作者直陈）时，填说话者或史源名（如 "Pascoli"、"Gualandi"）；
  2. 命题范围层：
     - "time": 发生年份、时期或时点（如 "1630"、"at Lotti's death"）；
     - "role": 担任的具体角色或身份；
     - "scope": 适用的局部构件、特定版本或条件范围。

某类无内容时给空数组。只输出一个合法 JSON 对象：
{"mentions": [...], "statements": [...]}
不输出任何其他文字。

示例（人造短文，仅演示格式与口径；不得把示例内容带入标注）：

示例原文段：
In 1630, the merchant Benedetto Lotti commissioned an altarpiece of Saint Ursula and a small bronze bust from the painter Marco Ferri.
The altarpiece, which looked back to Veronese, remained unfinished at Lotti's death, though Pascoli doubted whether Ferri ever began the bust.
Ferri noted both payments in a notebook later kept in the Archivio di Stato.

示例输出：
{"mentions": [
  {"text": "Benedetto Lotti", "type": "person", "entity_group": "E1", "occurrence": 1, "left_context": "the merchant"},
  {"text": "altarpiece of Saint Ursula", "type": "work", "entity_group": "E4", "occurrence": 1, "left_context": "commissioned an"},
  {"text": "Saint Ursula", "type": "person", "entity_group": "E3", "occurrence": 1, "left_context": "altarpiece of"},
  {"text": "small bronze bust", "type": "work", "entity_group": "E5", "occurrence": 1, "left_context": "and a"},
  {"text": "Marco Ferri", "type": "person", "entity_group": "E2", "occurrence": 1, "left_context": "the painter"},
  {"text": "The altarpiece", "type": "work", "entity_group": "E4", "occurrence": 1, "left_context": ""},
  {"text": "Veronese", "type": "person", "entity_group": "E6", "occurrence": 1, "left_context": "looked back to"},
  {"text": "Lotti's", "type": "person", "entity_group": "E1", "occurrence": 1, "left_context": "unfinished at"},
  {"text": "Pascoli", "type": "person", "entity_group": "E9", "occurrence": 1, "left_context": "though"},
  {"text": "Ferri", "type": "person", "entity_group": "E2", "occurrence": 1, "left_context": "whether"},
  {"text": "the bust", "type": "work", "entity_group": "E5", "occurrence": 1, "left_context": "ever began"},
  {"text": "Ferri", "type": "person", "entity_group": "E2", "occurrence": 2, "left_context": ""},
  {"text": "notebook", "type": "archive", "entity_group": "E7", "occurrence": 1, "left_context": "in a"},
  {"text": "Archivio di Stato", "type": "institution", "entity_group": "E8", "occurrence": 1, "left_context": "in the"}],
 "statements": [
  {"text": "In 1630, the merchant Benedetto Lotti commissioned an altarpiece of Saint Ursula and a small bronze bust from the painter Marco Ferri",
   "subj": "E4", "obj": "E1", "pred": "commissioned_by", "pred_free": "",
   "qualifiers": {"time": "1630"}},
  {"text": "In 1630, the merchant Benedetto Lotti commissioned an altarpiece of Saint Ursula and a small bronze bust from the painter Marco Ferri",
   "subj": "E5", "obj": "E1", "pred": "commissioned_by", "pred_free": "",
   "qualifiers": {"time": "1630"}},
  {"text": "In 1630, the merchant Benedetto Lotti commissioned an altarpiece of Saint Ursula and a small bronze bust from the painter Marco Ferri",
   "subj": "E4", "obj": "E2", "pred": "created_by", "pred_free": ""},
  {"text": "In 1630, the merchant Benedetto Lotti commissioned an altarpiece of Saint Ursula and a small bronze bust from the painter Marco Ferri",
   "subj": "E5", "obj": "E2", "pred": "created_by", "pred_free": ""},
  {"text": "altarpiece of Saint Ursula",
   "subj": "E4", "obj": "E3", "pred": "has_subject", "pred_free": ""},
  {"text": "The altarpiece, which looked back to Veronese, remained unfinished at Lotti's death",
   "subj": "E4", "obj": "E6", "pred": "influenced_by", "pred_free": ""},
  {"text": "The altarpiece, which looked back to Veronese, remained unfinished at Lotti's death",
   "subj": "E4", "obj": "unfinished", "pred": "unmapped", "pred_free": "remained unfinished",
   "qualifiers": {"time": "at Lotti's death"}},
  {"text": "though Pascoli doubted whether Ferri ever began the bust",
   "subj": "E5", "obj": "E2", "pred": "created_by", "pred_free": "",
   "qualifiers": {"modality": "uncertain", "attribution": "Pascoli"}},
  {"text": "Ferri noted both payments in a notebook later kept in the Archivio di Stato",
   "subj": "E7", "obj": "E8", "pred": "housed_at", "pred_free": "",
   "qualifiers": {"time": "later"}}]}

要点：首句一件委托、两件作品、一位作者拆成四条关系 statement，作品题材（Saint Ursula）用 has_subject 提取；定语从句里的事实（looked back to Veronese）用 influenced_by 提取；属性主张（remained unfinished）obj 填属性值 "unfinished"、pred 走 unmapped + pred_free；存疑或转述（Pascoli doubted）在 qualifiers 中标 modality="uncertain" 与 attribution="Pascoli"；档案收藏于档案馆用 housed_at；所有 text 均逐字取自原文段，无需手写行号。
