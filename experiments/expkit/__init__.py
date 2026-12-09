"""expkit 共享库：实验矩阵真源、运行产物协议、底座契约与九个功能子包。

阶段 ① 抽取金标链（`python -m experiments.expkit.goldbuild`，设计说明见 docs/superpowers/specs/2026-12-05-gold-candidates-and-passage-adjudication-design.md）：
  text_windows（从整章原文按自然页切出连续正文页块作原文窗口）→ goldbuild/candidates（两个模型实体先行、各抽一遍，
  只读原始输出生成候选）→ goldbuild/adjudication（INCEpTION CAS 导出与审定记录回转）→ goldbuild/build_tables（建金标两张表）
  → goldbuild/blind_pool（赛后单盲池化补漏）；
阶段 ④ E2 审计链（`python -m experiments.expkit.audit`）：
  audit/sheets（从建成知识表抽 1,250 行审计抽样表）→ audit/preannotate（双模型各出一遍裁决草稿）
  → audit/diff（比对两份审计草稿，人工裁完分歧后合表回写）；
裁判校准题集位于 `scoring/calibration_set.py`（与 `scoring/judge_calibration.py` 相邻）。

matrix.py       声明式实验矩阵（configs/matrix.yaml）加载与跨配置一致性校验；
                问答条件、审计层、E4 扰动变体与 E3 索引文件名这几份清单只从 matrix.yaml 取
inputs.py       仓库根、知识表目录与原书目录的位置，以及 csv 读写与 jsonl 读取、文件哈希、整章原书定位——全装置共用的路径与读写
entity_types.py E1 目标实体类型词表常量（九类纯标签，单一来源；
                基线注入经 runners/common.py 再导出，候选生成的实体步直接消费）
text_windows.py 原文窗口切分、窗口表读取（read_pages / load_pages）、页块编号排序与页块内偏移换算原书行号（自带 main）
gold.py         金标两表（entities.jsonl、statements.jsonl）的字段/限定/编号契约与只读加载入口；各版本金标目录清单也在这里
run_bundle.py   运行产物与统一双轨目录扫描（RunRef / iter_e1_runs）——打开一个 run 目录的唯一入口；gate/runpack 与各评分入口
                （eval/window_scope、scoring/*、match/cli_match、goldbuild/blind_pool、stability/*）都从它取
runtime/        llm、claude_cli、agy_cli、cache、embed、envload、cost、jsonio、batch——模型调用、SQLite 请求级断点缓存、计费、JSON IO、批量调用小件
goldbuild/      抽取金标构建包：cli_goldbuild（含 __main__.py）、schemas、grounding、sentences、candidates/、adjudication/、build_tables、blind_pool
audit/          cli_audit（含 __main__.py）、sampling、sheets、preannotate、diff、boundary_cases——E2 分层抽样、审计表、预裁决、比对合表与边界案例台账校验
eval/           window_scope——32 个整章自然页块窗口子图确定性裁剪（评分阶段只读 runs/，成员清单落 scores/）
match/          matching、cli_match、match_table（含 entity_matches.csv 读写契约与轮次配对筛选）、predicates——三级漏斗端点匹配
qa/             qa、qa_gen、qa_lint、retrieval——QA 题集生成、题面与别名的质量审计、无据题人工核验表的导出与回写、书/KB 检索索引
analysis/       metrics、stats、spans、reportgen——E1 指标、成对块 Bootstrap / McNemar / Holm 统计检验、跨度解析、分项报表
stability/      perturb、perturb_match——E4 扰动文本（p1/p2）与扰动前后实体配对表
gate/           runpack、stage1——运行包校验与 Stage1-Dryrun / Stage2-Run（双轨）完备性门槛
"""
