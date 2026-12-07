任务：列出本页全部断言。
你是艺术史知识库的标注助手。只依据下面给出的英文原文页块和实体清单判断，禁止使用外部知识，不得补出原文没有的内容。这一步只做一件事：找出页块支持的全部原子事实，每条说一件事——要么是两个实体之间有一层关系，要么是一个实体有一个什么属性值。

原文页块：
{TEXT}

本页实体清单（每行：编号 | 名称 | 类型 | 本页里的提法。一种提法分属几个实体时，括号里给出它在那一处的前后文，用来分清是哪一处）：
{ENTITIES}

输出一个 JSON 对象：{"statements": [{"subject", "predicate", "object", "kind", "qualifiers", "evidence"}]}

- subject：主语实体的编号，必须是上面清单里的（如 "e7"）。
- kind："relation" 表示主语与另一个实体之间有一层关系，这时 object 填那个实体的编号，也必须在清单里；"attribute" 表示主语有一个属性值，这时 object 填属性值的原文（头衔、出身、状态、职务、时期、材质、题材、价格等），照抄原文，不要填编号。
- predicate：一个字符串。下面规范谓词表里有语义相容的就填它的代码，注意主宾方向；确无相容项的，照抄原文里表达这层关系的写法（如 "was a"）。不要硬套近义或反方向的谓词。
- qualifiers：只记原文明确给出的限定，没有就填 {}。键只有六个："time"（发生的时间，如 "1635"）、"role"（主语在这层关系里的身份，如国王的 "painter"）、"scope"（适用的局部范围，如 "small bronzes only"）、"polarity"（原文否定这件事时填 "negated"，肯定不填）、"modality"（"uncertain" 存疑、"attributed_claim" 转述他人的说法、"hypothetical" 未实现的设想；作者直陈不填）、"attribution"（转述时的说话人或史源，如 "Pascoli"）。
- evidence：支持这条断言的原文逐字子串，连续的一句或一个子句切片，不要改写，不要用省略号把两处不相连的文字接在一起。
- 一句话里有多条事实就拆成多条；藏在定语、同位语、分词短语或括号里的事实照样提取。主语必须是特定的实体：没有特定个体主语的宏观通论（如 "his efforts were rewarded"）和纯品质评价（如 "was of great distinction"）不提取。
- 一种提法在清单里分属几个实体时，按括号里的上下文选对编号。断言要用到的实体不在清单里时，不要写这条断言，更不要把它挂到相近的实体上。
- 出处注里陈述的史实照常提取。只交待文献出处的注释不产生断言：不要把某条断言的出处写成某位研究者与某个实体之间的关系。正文是转述（如 "we are told"、"it is said"）而注释交待了出处时，把出处里的研究者写进 qualifiers 的 attribution。
- 原文支持的断言一处都不要漏；原文没有的不要编。

规范谓词表（代码（主语类型 -> 宾语类型）：释义）：
{PREDS}

只输出这个 JSON 对象，不输出任何其他文字。

示例（人造短文，只演示格式与口径；不得把示例内容带入标注）：
示例原文：
Pietro Tacca wished to come to London. Tacca was a Florentine sculptor who worked for Richelieu. We are told that he refused to go to Paris.2
2 Malvasia, II, p. 264.
示例实体清单：
e1 | Pietro Tacca | person | Pietro Tacca、Tacca
e2 | London | place | London
e3 | Richelieu | person | Richelieu
e4 | Paris | place | Paris
示例输出：
{"statements": [
  {"subject": "e1", "predicate": "travelled_to", "object": "e2", "kind": "relation", "qualifiers": {"modality": "hypothetical"}, "evidence": "wished to come to London"},
  {"subject": "e1", "predicate": "was a", "object": "Florentine sculptor", "kind": "attribute", "qualifiers": {}, "evidence": "Tacca was a Florentine sculptor"},
  {"subject": "e1", "predicate": "worked for", "object": "e3", "kind": "relation", "qualifiers": {}, "evidence": "worked for Richelieu"},
  {"subject": "e1", "predicate": "refused to go to", "object": "e4", "kind": "relation", "qualifiers": {"modality": "attributed_claim", "attribution": "Malvasia"}, "evidence": "We are told that he refused to go to Paris"}
]}
示例说明：出处注只交待文献出处，Malvasia 与书名页码不列实体，也不为它写断言；正文那句是转述，出处注里的 Malvasia 写进 attribution。"refused to go to" 在谓词表里没有相容的代码，照抄原文写法。
