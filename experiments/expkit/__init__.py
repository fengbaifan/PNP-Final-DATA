"""expkit 共享库：九个功能子包。

合成金标链（RUNBOOK-0b 第 2 步，cli_synth 串起）：
  audit/sheets（抽 1,250 条审计抽样表）→ synth/text_windows（抄各章 20 段
  原文窗口）→ synth/preannotate（双模型各填一遍：质检判断 + 穷尽列清单，
  真正调模型的只有这一步）→ synth/diff（比对两份草稿：一致=merged-*、
  分歧=disputes-*）→ synth/calibration_set（挑 50 道校准题）。

runtime/   llm、embed、envload、cost、jsonio——LLM/embed 调用、密钥装载、计费、JSON IO
freeze/    inputs、cli_freeze——冻结输入读取、哈希与 manifest 校验
audit/     sampling、sheets——E2 分层抽样与审计抽样表（gold/audit/G-*.csv）
synth/     text_windows、preannotate、diff、calibration_set、cli_synth——合成金标链
match/     matching、goldadapt、predicates——端点匹配、金标适配、谓词方向表
qa/        qa、qa_gen、retrieval——G-QA 题集生成与书/KB 检索索引
analysis/  metrics、stats、spans、reportgen——E1 指标、统计检验、跨度解析、草表
stability/ perturb——E4 扰动文本
gate/      runpack、phase0——S 系运行包校验、0b/0c 完备性门槛
"""
