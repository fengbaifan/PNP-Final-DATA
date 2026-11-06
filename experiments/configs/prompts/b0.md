你是知识库构建助手。阅读以下艺术史书籍章节全文，一次性抽取所有实体与关系。

要求：
1. entities：数组，每项 {"name": 实体名原文, "type": 类型}；type 从 person/family/institution/place/work/archive/term/procedure/event 中选。
2. relations：数组，每项 {"subject": 实体名, "object": 实体名, "predicate": 关系谓词(英文snake_case), "qualifiers": {"time"/"role"/"scope"/"negation": 字符串(仅原文明确给出时)}}。

只输出一个 JSON 对象：{"entities": [...], "relations": [...]}，不要其他文字。

章节全文：
{CHAPTER_TEXT}
