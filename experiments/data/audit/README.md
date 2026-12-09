# audit/：E2 审计抽样表（从建成知识库输出抽样，非金标）

五层共 1,250 行，seed 20261030 冻结：entities 200 / statements 300 /
relations 300 / decisions 200 / fields 250。每行 = 从 `04-knowledge/tables/`
对应知识表分层抽出的一行事实，行尾附空白裁决列。

生成方式：`expkit.audit.sheets.build_sheets` 按 `configs/layers.json`（层规格、裁决列与 seed）从当前 `04-knowledge/tables/` 抽取，各层裁决列须与 `configs/preannotate.json` 的字段集一致（由 `tests/test_exp_audit_configs.py` 守住）。2026-11-26 按词表 v12 升级后的知识表整表重抽（同 seed 20261030）：实体、断言、对齐决定、字段四层抽出的行与此前逐行相同；关系层因分组随 v12 变化而换样（300 行中 212 行为新抽）。此前“保留旧行、原地同步字段”的做法不再使用——知识表变化后一律删表重抽，不在旧行上改；E2 审的是抽样时的知识表，若知识表有变，须在人工审定开始前再重抽一次。

裁决流程：`annot_a`/`annot_b` 先逐行出 **LLM 裁决草稿**（LLM as a judge，
`fill_audit`），`diff` 比对双草稿，人工终审。E2 头条数字 = **人工裁决**的
查准率（考题来自系统输出、答案锚定原书，故只测查准不测查全，也不得用作
E1 金标）；judge–人一致率经校准题集作辅助指标报告（门槛 0.85）。

重建（知识表变化后）：先确认五张表的裁决列尚无内容，删除五张表与 `_meta.json`，再运行 `python -m experiments.expkit.audit sheets --tables 04-knowledge/tables --out experiments/data/audit`（底层调用 `expkit.audit.sheets.build_sheets`，层规格与 `seed` 取自 `configs/layers.json`）。重抽后运行 `scoring/audit_score.py`：审计表与 `_meta.json` 不同源时会直接报错。
