# 自由谓词 → 受控谓词映射（B2/B3 框架关系对齐 KB 谓词表）

裁判统一要求：只依据给出的材料判断，不引入外部知识；输出一个 JSON 对象，
不要输出其他文字。

判断给定的自由谓词在语义上是否与受控谓词表中的某一谓词相容：指同一类
关系且主体/客体方向一致（如 "painted for" → "commissioned_by"）。
不存在语义相容且方向一致的项时必须返回 null，不强行归并；近义但关系
类型不同（如 "studied under" 对 "cites"）也算不相容。

自由谓词：{PREDICATE}

受控谓词表（JSON 数组）：{CANDIDATES}

输出 JSON：{"controlled": "受控谓词表中的一项" 或 null, "reason": "简要理由（中文）"}
