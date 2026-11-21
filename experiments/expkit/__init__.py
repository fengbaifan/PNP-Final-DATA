"""expkit 共享库：九个功能子包。

草稿审定链（RUNBOOK-0b 第 2 步，cli_synth 串起）：
  audit/sheets（从建成知识表抽 1,250 行审计抽样表）→ synth/text_windows
  （抄各章开头连续已复核段作原文窗口）→ synth/preannotate（双模型各跑一遍：
  审计行 LLM 裁决草稿 + 窗口穷尽抽取清单，真正调模型的只有这一步）→
  synth/diff（比对两份草稿：一致=merged-*、分歧=disputes-*）→
  synth/calibration_set（挑 50 道校准题）。

runtime/   llm、embed、envload、cost、jsonio——LLM/embed 调用、密钥装载、计费、JSON IO
entity_types.py  E1 目标实体类型词表常量（九类纯标签，单一来源；
          B 系注入经 runners/common.py 再导出，金标草稿预标注直接消费）
freeze/    inputs、cli_freeze——冻结输入读取、哈希与 manifest 校验
audit/     sampling、sheets——E2 分层抽样与审计抽样表（data/audit/*.csv）
synth/     text_windows、preannotate、diff、calibration_set、cli_synth——草稿审定链
match/     matching、goldadapt、predicates——端点匹配、答案键适配、谓词方向表
qa/        qa、qa_gen、retrieval——QA 题集生成与书/KB 检索索引
analysis/  metrics、stats、spans、reportgen——E1 指标、统计检验、跨度解析、草表
stability/ perturb——E4 扰动文本
gate/      runpack、phase0——S 系运行包校验、0b/0c 完备性门槛
"""
