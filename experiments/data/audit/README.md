# audit/：E2 审计抽样表（从建成知识库输出抽样，非金标）

五层共 1,250 行，seed 20261030 冻结：entities 200 / statements 300 /
relations 300 / decisions 200 / fields 250。每行 = 从 `04-knowledge/tables/`
对应知识表分层抽出的一行事实，行尾附空白裁决列。

裁决流程：`draft_a`/`draft_b` 先逐行出 **LLM 裁决草稿**（LLM as a judge，
`fill_audit`），`diff` 比对双草稿，人工终审。E2 头条数字 = **人工裁决**的
查准率（考题来自系统输出、答案锚定原书，故只测查准不测查全，也不得用作
E1 金标）；judge–人一致率经校准题集作辅助指标报告（门槛 0.85）。

重建（如源表变化需重抽样时才用）：`expkit.audit.sheets.build_sheets`
（Python API，层规格在 `configs/layers.json`）。层键 2026-11-19 由
G-ENT…G-FLD 改为全词，抽样行与 seed 不变。
