# E4 稳定性轮次产物协议（Phase 0b 执行时遵守）

1. 重复重跑：第 7 章 S2(+S3) ×N 轮（缺省 N=3，run_id r1-<date> 递增）。
   产物 runs/E4/repeat/<run_id>/：mentions.csv[name]、statements.csv[statement_id]、
   identity-groups.csv[group_key]、relation-candidates.csv[cand_key]、cost.jsonl。
   （语义工作按 .agents/skills 冻结版本执行；四集为 S2/S3 中间产物投影，列以
   首列为键；cost 行 system="E4-repeat"。）
2. 中性扰动：BASE=repeat/r1 同配置，对第 7 章文本施 perturb.transform 三变换
   ×2 版本后各跑 S2；产物 runs/E4/perturb/<name>-<v>/{entities.csv,relations.csv,
   cost.jsonl}（布局同 agent-runs 第 3 条；_meta.json 记 transform 名与版本）。
3. 跨模型复制：e4_cross 角色（models.json）跑第 7 章 S2 一轮；
   runs/E4/crossmodel/<run_id>/（同 repeat 布局）；_meta.json 记 model。
4. 冻结同 agent-runs 第 5/6 条；重跑用新 run_id。
