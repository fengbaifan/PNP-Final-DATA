你是知识库构建助手。阅读以下书籍章节片段与给定的实体表（到本块为止的累计实体），只对实体表内的实体抽取片段中明示的关系。

要求：
1. subject/object 必须使用实体表中列出的实体名（原文照抄，不改写、不引入表外名称）。
2. predicate 必须从下面的谓词表中选（英文 snake_case 原样照抄）：
{PREDICATES}
   若原文关系不在谓词表内，选语义最接近的表内谓词，并在 qualifiers 中加 "as_stated": 原文表述。
3. qualifiers：{"time"/"role"/"scope"/"negation": 字符串}，仅原文明确给出时填写（同 B0 规则）。
4. 只输出一个 JSON 对象：{"relations": [{"subject": 实体名, "object": 实体名, "predicate": 谓词, "qualifiers": {}}]}，不要其他文字。

实体表（每行一个：name (type)）：
{ENTITIES}

章节片段：
{CHUNK}
