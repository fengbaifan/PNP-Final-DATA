"""抽取金标构建包（阶段 ①）：原文窗口 → 候选生成 → INCEpTION 审定记录 → 金标两表 → 赛后单盲池化。

依赖方向：
- 共享件：`schemas`、`grounding`、`sentences`（均只依赖 `expkit.gold`、`expkit.entity_types` 等底座）；
- 子包：`candidates/` → `adjudication/` → `build_tables` → `blind_pool`；
- 命令行入口：`cli_goldbuild`（亦可通过 `python -m experiments.expkit.goldbuild <子命令>` 调用）。
"""
