你是知识库构建助手。阅读以下书籍章节片段与给定的实体表（到本块为止的累计实体），只对实体表内的实体抽取片段中明示的关系。

要求：
1. subject/object 必须使用实体表中列出的实体名（原文照抄，不改写、不引入表外名称），并严格遵守谓词的主语->宾语方向。
2. predicate 优先从下面的单向规范谓词表中选择（英文 snake_case 原样照抄）：
{PREDICATES}
   若原文关系确无语义相容的表内谓词，predicate 填 "unmapped" 并在 qualifiers 中加 "as_stated": 原文关系短语，**严禁硬塞近义或方向相反的表内谓词**。
3. qualifiers：按原文明确信息选填 {"polarity": "negated", "modality": "uncertain/attributed_claim/hypothetical", "attribution": 说话者, "time": 时间, "role": 角色, "scope": 范围}，无限定填 `{}`。
4. 只输出一个 JSON 对象：{"relations": [{"subject": 实体名, "object": 实体名, "predicate": 谓词, "qualifiers": {}}]}，不要其他文字。

实体表（每行一个：name (type)）：
{ENTITIES}

章节片段：
{CHUNK}
