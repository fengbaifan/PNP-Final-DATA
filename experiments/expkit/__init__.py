"""expkit 共享库：实验矩阵真源、运行产物协议与九个功能子包。

抽取金标链（cli_synth 串起；设计说明见 docs/superpowers/specs/2026-12-05-gold-candidates-and-passage-adjudication-design.md）
分两支，共用 runtime/batch 的批量调用件：
  金标一支：synth/text_windows（从整章原文按自然页切出连续正文页块作原文窗口）→ synth/candidates（两个模型实体先行、各抽一遍，
  只读原始输出生成候选）→ synth/gold_build（由候选加审定记录建金标的两张表）→ synth/calibration_set（挑约 50 道裁判校准题）
  → synth/blind_pool（赛后单盲池化补漏）；
  E2 审计一支：audit/sheets（从建成知识表抽 1,250 行审计抽样表）→ audit/preannotate（双模型各出一遍裁决草稿）
  → audit/diff（比对两份审计草稿，人工裁完分歧后合表回写）。

matrix.py  声明式实验矩阵（configs/matrix.yaml）加载与跨配置（与 `models.json` 的角色定义、`layers.json` 的层规格）一致性校验；
          问答条件、审计层、E4 扰动变体与 E3 索引文件名这几份清单只从 matrix.yaml 取
runtime/   llm、claude_cli、agy_cli、cache、embed、envload、cost、jsonio、batch——模型调用、SQLite 请求级断点缓存、计费、JSON IO、批量调用小件（带反馈重试、任务级断点日志、有界线程池）
gold.py    读金标目录的唯一入口：两张表（entities.jsonl、statements.jsonl）、实体匹配表、窗口表里的页块与页块内偏移换算原书行号；
          各版本金标目录的清单也在这里
entity_types.py  E1 目标实体类型词表常量（九类纯标签，单一来源；
          基线注入经 runners/common.py 再导出，候选生成的实体步直接消费）
run_bundle.py  运行产物与统一双轨目录扫描（RunRef / iter_e1_runs）——打开一个 run 目录的唯一入口：契约文件名、
          列清单，以及“什么算外部”“快照是否背书”“书内对象有没有段级溯源”三条事实只在这里定义；gate/runpack 与各评分入口
          （eval/window_scope、scoring/*、match/cli_match、synth/blind_pool、stability/*）都从它取
inputs.py  仓库根、知识表目录与原书目录的位置，以及 csv 读写与 jsonl 读取、文件哈希、整章原书定位——全装置共用的路径与读写
audit/     sampling、sheets、preannotate、diff、boundary_cases——E2 分层抽样、审计表、审计行预裁决与双草稿比对合表、边界案例台账校验
synth/     text_windows、grounding、candidates、records、cas_records、gold_build、calibration_set、blind_pool、cli_synth——
          抽取金标的金标一支（窗口、候选、审定记录、建库、校准题、池化）与总入口 cli_synth
eval/      window_scope——32 个整章自然页块窗口子图确定性裁剪（评分阶段只读 runs/，成员清单落 scores/）
match/     matching、cli_match、match_table、predicates——三级漏斗端点匹配（支持双轨隔离与增量 upsert）及读方
qa/        qa、qa_gen、qa_lint、retrieval——QA 题集生成、题面与别名的质量审计、无据题人工核验表的导出与回写、书/KB 检索索引
analysis/  metrics、stats、spans、reportgen——E1 指标、成对块 Bootstrap / McNemar / Holm 统计检验、跨度解析、分项报表
stability/ perturb、perturb_match——E4 扰动文本（p1/p2）与扰动前后实体配对表
gate/      runpack、stage1——运行包校验与 Stage1-Dryrun / Stage2-Run（双轨）完备性门槛
"""
