"""expkit 共享库：九个功能子包（模块名与旧平铺版一致，仅归组移动）。

runtime/   llm、embed、envload、cost、jsonio——LLM/embed 调用、密钥装载、计费、JSON IO
freeze/    inputs、cli_freeze——冻结输入读取、哈希与 manifest 校验
audit/     sampling、packets——E2 分层抽样与裁决包（G-*.csv）
synth/     panels、panel_packets、preannotate、synthdiff、calibpack——合成金标链
match/     matching、goldadapt、predicates——端点匹配、金标适配、谓词方向表
qa/        qa、qa_gen、retrieval——G-QA 题集生成与书/KB 检索索引
analysis/  metrics、stats、spans、reportgen——E1 指标、统计检验、跨度解析、草表
stability/ perturb——E4 扰动文本
gate/      runpack、phase0——S 系运行包校验、0b/0c 完备性门槛
"""
