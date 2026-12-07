任务：列出本页全部实体提及。
你是艺术史知识库的标注助手。只依据下面给出的英文原文页块判断，禁止使用外部知识，不得补出原文没有的内容。这一步只做一件事：找出页块里全部实体提及，并把指向同一个对象的多处提法归到同一个编号。实体之间的关系与属性不在这提取。

原文页块：
{TEXT}

输出一个 JSON 对象：{"mentions": [{"text", "type", "group", "context"}]}

- text：原文里的名词性实体表述，**必须逐字复制**，禁止改写拼写、词序或标点。**实体不只是人物和地点**：艺术作品（绘画、雕塑、壁画、喷泉、雕像、建筑构件、书）、发生的事件（即位、摄政、暗杀、某次委托）、文献（书信、合同、账目、档案这类当时的文书）、机构（宫廷、政府、修会）、术语，凡是原文里出现的都要列，一处都不要漏。不得是代词（he、she、it、they、who、his 等）；纯品质描述短语（如 "a work of great distinction"）不是实体表述，不列。泛指一类人或物的说法（如 "Italian artists"、"many works"）没有指到特定对象，不列。年份、日期、时间跨度（如 1601、1620–1623）不是实体，不列。页块开头或结尾那一行若只是页码加书名（如 174 PATRONS AND PAINTERS），那是页眉页脚，不是实体，不列。出处注里交待文献出处的写法（如 "Passeri, p. 28"、"Heikamp, 1963, pp. 12–14"），其中的作者姓名、书名、页码都不是实体，不列。代词回指不单列，它指代的对象以正文里的名词性表述为准。
- type：九类之一：{TYPES}。含义：person 人物；family 家族与支系；institution 有组织身份的机构、团体、政治实体（宫廷、政府、修会、学院）；place 地理位置与建筑空间（城市、地区、街道、宫殿、教堂、房间）；work 艺术作品、建筑构件、设计对象（绘画、雕塑、壁画、草图、喷泉）；archive 文献与档案（书信、手稿、合同、名册、史料、著作）；term 概念与术语；procedure 程序、机制、惯例；event 事件（即位、摄政、暗杀、某次委托这类发生的事）。确实无法归入九类的有意义对象填 "other"，不要漏掉，也不要硬塞。
- group：页内临时组号，g1、g2、g3……按首次出现的先后编号。同一个对象在本页的多处提法（全名、简称、头衔、描述性说法，如 "Pietro Tacca" 与 "Tacca"）用同一个组号；不同的对象用不同的组号。
- context：必填。一段连续的原文片段，包含这处提及本身，并带上它前面和后面各 1–3 个词，全部逐字复制；贴着页块开头或结尾、取不到的那一边可以没有。同一种写法在页块里出现多次时，靠 context 分清是哪一处；同一句里同一个对象的重复出现不必每一处都列。
- 出处注（正文句末注号所对应的注释，一般是页块末尾以注号开头的几行）分两种情况。注释自己陈述了史实的（某年某人做了什么、某封信是写给谁的、某件作品现在藏在哪里），其中的人物、作品、事件，以及当时的书信、合同、账目这类文书，照常列出，和正文里的实体一样对待。只交待文献出处的部分（研究者或编者的姓名、书名、刊名、卷次、页码、出版年、收藏单位与档案编号）只是作者在说明依据，不是实体，不列。
- 页块里有的实体一处都不要漏；页块里没有的不要编。

只输出这个 JSON 对象，不输出任何其他文字。

示例（人造短文，只演示格式与口径；不得把示例内容带入标注）：
示例原文：
Pietro Tacca wished to come to London. Later Tacca worked for the Grand Duke, while Fernando Tacca stayed in Florence. The Grand Duke had earlier employed Giambologna on an equestrian statue of Cosimo, drawings for which are kept in the Gondi archives. His appointment as court sculptor was recorded in a letter of 1620.1
1 Passeri, p. 28. The letter, addressed to the Chancellor, is kept in the Uffizi; see also Heikamp, 1963, pp. 12–14.
示例输出：
{"mentions": [
  {"text": "Pietro Tacca", "type": "person", "group": "g1", "context": "Pietro Tacca wished to come"},
  {"text": "London", "type": "place", "group": "g2", "context": "come to London."},
  {"text": "Tacca", "type": "person", "group": "g1", "context": "Later Tacca worked for"},
  {"text": "the Grand Duke", "type": "person", "group": "g3", "context": "worked for the Grand Duke, while"},
  {"text": "Fernando Tacca", "type": "person", "group": "g4", "context": "while Fernando Tacca stayed"},
  {"text": "Florence", "type": "place", "group": "g5", "context": "stayed in Florence."},
  {"text": "The Grand Duke", "type": "person", "group": "g3", "context": "The Grand Duke had earlier"},
  {"text": "Giambologna", "type": "person", "group": "g6", "context": "earlier employed Giambologna on"},
  {"text": "an equestrian statue of Cosimo", "type": "work", "group": "g7", "context": "employed Giambologna on an equestrian statue of Cosimo, drawings"},
  {"text": "the Gondi archives", "type": "archive", "group": "g8", "context": "are kept in the Gondi archives."},
  {"text": "His appointment as court sculptor", "type": "event", "group": "g9", "context": "His appointment as court sculptor was recorded"},
  {"text": "a letter of 1620", "type": "archive", "group": "g10", "context": "was recorded in a letter of 1620."},
  {"text": "The letter", "type": "archive", "group": "g10", "context": "28. The letter, addressed to"},
  {"text": "the Chancellor", "type": "person", "group": "g11", "context": "addressed to the Chancellor, is kept"},
  {"text": "the Uffizi", "type": "place", "group": "g12", "context": "is kept in the Uffizi; see also"}
]}
示例说明：Tacca 是 Pietro Tacca 的简称，用同一个组号 g1；Fernando Tacca 是另一个人，姓名相近也用不同的组号；the Grand Duke 出现两次，是同一个对象，两处各写一行，靠各自的 context 分清是哪一处。雕像、任命这件事、档案与书信也都是实体，各有自己的组号。出处注里，The letter 就是正文里的 a letter of 1620，用同一个组号 g10；这行注释自己陈述了史实（信是写给 the Chancellor 的、信收藏在 the Uffizi），所以这两处照常列出；Passeri、Heikamp 以及书名页码只是在交待文献出处，不列。
