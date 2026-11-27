"""expkit 共享库：十个功能子包。

草稿审定链（RUNBOOK-Stage1-Run 第 2 步，cli_synth 串起）：
  audit/sheets（从建成知识表抽 1,250 行审计抽样表）→ synth/text_windows
  （抄各章开头连续已复核段作原文窗口）→ synth/preannotate（双模型各跑一遍：
  审计行 LLM 裁决草稿 + 窗口穷尽抽取清单）→ synth/diff（比对两份草稿与并集审定表）→
  synth/calibration_set（挑 50 道校准题）→ synth/blind_pool（赛后单盲池化补漏）。

runtime/   llm、claude_cli、agy_cli、embed、envload、cost、jsonio——模型调用、密钥装载、计费、JSON IO
entity_types.py  E1 目标实体类型词表常量（九类纯标签，单一来源；
          基线注入经 runners/common.py 再导出，金标草稿预标注直接消费）
run_bundle.py  运行产物——打开一个 run 目录的唯一入口：契约文件名、列清单，以及“什么算外部”
          “快照是否背书”“书内对象有没有段级溯源”三条事实只在这里定义；gate/runpack 与各评分入口
          （eval/window_scope、scoring/*、match/cli_match、synth/blind_pool、stability/*）都从它取
freeze/    inputs、cli_freeze——冻结输入读取、哈希与 manifest 校验
audit/     sampling、sheets——E2 分层抽样与审计抽样表（data/audit/*.csv）
synth/     text_windows、grounding、preannotate、diff、deriver、calibration_set、blind_pool、cli_synth——草稿审定链
eval/      window_scope——37 段金标窗口子图确定性裁剪
match/     matching、cli_match、match_table、goldadapt、predicates——三级漏斗端点匹配及 CLI、匹配表读方
          （取某一轮的已确认配对，取不到即拒评）、答案键适配、规范谓词表
qa/        qa、qa_gen、retrieval——QA 题集生成与书/KB 检索索引
analysis/  metrics、stats、spans、reportgen——E1 指标、统计检验、跨度解析、草表
stability/ perturb、perturb_match——E4 扰动文本（p1/p2）与扰动前后实体配对表
gate/      runpack、stage1——运行包校验（对 run 目录；Ours-* 目录在收口检查里自动按严格口径）、Stage1-Run / Stage1-Dryrun 完备性门槛
"""
