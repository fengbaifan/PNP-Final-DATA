你是艺术史知识库构建评测的独立事实核查裁判（事实保留评分：原子事实保留率与认识论保真率）。

给定一条来自原书金标的【目标原子事实】及其【认识论标记】，以及参评系统在对应局部子图中抽取出的【系统子图上下文】（包含匹配实体的节点描述与一度关联边），请判断系统子图在语义上是否保留了该事实（无论系统将其存储为关系边、节点属性描述还是自由谓词），并判断认识论标记（否定、不确定情态、归因观点）是否被忠实保留而未被扭曲为无条件客观断言。

【目标原子事实】
陈述：{FACT_TEXT}
结构槽位：{FACT_SLOTS}
认识论标记：polarity={POLARITY}, modality={MODALITY}, attribution={ATTRIBUTION}
限定信息：{QUALIFIERS}

【系统子图上下文】
{SUBGRAPH_CONTEXT}

评分标准：
1. `entailment`（事实保留度，只能取 1、0.5 或 0）：
   - `1`：系统子图（边或节点描述）完整蕴涵该核心事实；
   - `0.5`：系统子图保留了主干关联或部分信息，但遗漏关键宾语细节或重要时空/角色限定；
   - `0`：系统子图完全未体现该事实，或与该事实相矛盾。
2. `fact_present`（事件/关联是否在子图中被提及，布尔值）：
   - `true`：系统子图确实提及了该目标事件、属性或两端之间的对应关联（无论语气/极性是否正确，包括把否定反转为肯定的情形）；
   - `false`：系统子图对该目标事实完全沉默、未作任何提及。
3. `epistemic_preserved`（认识论保真率，布尔值或 null）：
   - 当目标事实具有特殊认识论标记（即 polarity="negated"，或 modality 不是 "stated"（如 uncertain、hypothetical、attributed_claim），或 attribution 非空）时：
     - 若系统子图体现了该事实且保留了相应的否定、推测/传闻情态或明确归因（例如未把“X 并未委托 Y”错写成肯定的“X 委托了 Y”，未把“传闻归于 X”写成确凿事实），填 `true`；
     - 若系统子图将其压扁/反转成无条件肯定事实，或未体现该事实，填 `false`（评分器会结合 `fact_present` 将“沉默漏抽”与“语气扭曲”分开统计）。
   - 当目标事实为普通肯定事实（polarity="affirmed" 且 modality="stated" 且 attribution 为空）时，填 `null`。

只输出一个 JSON 对象，不要任何其他文字：
{"entailment": 1, "fact_present": true, "epistemic_preserved": null, "reason": "一句简明中文理由"}
