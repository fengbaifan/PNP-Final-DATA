"""expkit 共享库：实验矩阵真源、运行产物协议与九个功能子包。

草稿审定链（`docs/experiments/runbooks/RUNBOOK-Stage1-Run.md` 第 2 步，cli_synth 串起）：
  audit/sheets（从建成知识表抽 1,250 行审计抽样表）→ synth/text_windows
  （从整章原文按自然页切出连续正文页块作原文窗口）→ synth/preannotate（双模型各跑一遍：
  审计行 LLM 裁决草稿 + 窗口穷尽抽取清单）→ synth/diff（比对两份草稿与并集审定表）→
  synth/calibration_set（挑 50 道校准题）→ synth/blind_pool（赛后单盲池化补漏）。

matrix.py  声明式实验矩阵（configs/matrix.yaml）加载与跨配置（与 `models.json` 的角色定义、`layers.json` 的层规格）一致性校验；
          问答条件、审计层、E4 扰动变体与 E3 索引文件名这几份清单只从 matrix.yaml 取
runtime/   llm、claude_cli、agy_cli、cache、embed、envload、cost、jsonio——模型调用、SQLite 请求级断点缓存、计费、JSON IO
entity_types.py  E1 目标实体类型词表常量（九类纯标签，单一来源；
          基线注入经 runners/common.py 再导出，金标草稿预标注直接消费）
run_bundle.py  运行产物与统一双轨目录扫描（RunRef / iter_e1_runs）——打开一个 run 目录的唯一入口：契约文件名、
          列清单，以及“什么算外部”“快照是否背书”“书内对象有没有段级溯源”三条事实只在这里定义；gate/runpack 与各评分入口
          （eval/window_scope、scoring/*、match/cli_match、synth/blind_pool、stability/*）都从它取
inputs.py  仓库根、知识表目录与原书目录的位置，以及 csv / jsonl 读取、文件哈希、整章原书定位——全装置共用的路径与读法
audit/     sampling、sheets、boundary_cases——E2 分层抽样、审计表与边界案例台账校验
synth/     text_windows、grounding、preannotate、diff、deriver、calibration_set、blind_pool、cli_synth——草稿审定链
eval/      window_scope——32 个整章自然页块窗口子图确定性裁剪（评分阶段只读 runs/，成员清单落 scores/）
match/     matching、cli_match、match_table、predicates——三级漏斗端点匹配（支持双轨隔离与增量 upsert）及读方
qa/        qa、qa_gen、qa_lint、retrieval——QA 题集生成、题面/别名质量审计清洗与书/KB 检索索引
analysis/  metrics、stats、spans、reportgen——E1 指标、成对块 Bootstrap / McNemar / Holm 统计检验、跨度解析、分项报表
stability/ perturb、perturb_match——E4 扰动文本（p1/p2）与扰动前后实体配对表
gate/      runpack、stage1——运行包校验与 Stage1-Dryrun / Stage2-Run（双轨）完备性门槛
"""
