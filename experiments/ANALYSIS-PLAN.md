# 实验分析计划（真实运行前冻结）

状态：DRAFT——按 spec §2 红线 5，本文件须在 Phase 0 全矩阵运行前冻结为 FROZEN。

## 指标族与主检验
（待填：E1 六系统主指标、E3 六条件主指标、消融效应量、Holm 校正范围）

## 分母口径
（待填：每指标的分母定义与排除项）
- [决策悬置] B0 运行器为未声明关系端点自动补幽灵实体，故 rule_layer 的 grounded=gold∪run声明 口径下 hallucinated_endpoint_rate 结构性为 0（B0 幻觉信号由实体侧 fp/spurious 承载）；grounded 精化（端点须有来源提及支撑：匹配金标或名称见于章节文本）待计划 3/4 接线时裁决。
- [框架基线注记] B2（GraphRAG）产物边界=finalize_graph 产物（entities/relationships parquet）：社区报告步骤对 DeepSeek 确定性失败（json_schema 型 response_format 被拒，配置层无规避开关），B2 计分不依赖社区报告，运行器受控容忍该失败并双披露（spec §5.1/§13、experiments/runners/smoke.md 修复记录，2026-11-06）。

## 冻结记录
- 输入 manifest：configs/inputs-manifest.json（Task 3 生成）
- SUT 配置快照：（计划 2 填）
