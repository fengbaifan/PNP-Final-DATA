"""运行器分层导览（2026-11-28 重构）。

子包职责分离：
- `baselines/`：脚本化抽取基线（`onestep`、`singleshot_contract`、`twostage`）与公共后处理组装器 `postprocess`
- `frameworks/`：第三方图框架运行器与检索适配（`graphrag_runner`、`lightrag_runner`、`framework_retrieval`）
- `ours/`：`Ours-*` 完整系统与消融沙箱准备（`prepare_ours`，由 `configs/ablations.yaml` 声明式驱动）
- `qa/`：E3 下游六条件统一作答器（`qa_answer`）
- `e4/`：E4 排版中性扰动沙箱准备（`prepare_e4`）
- `common.py`：跨子包底层运行元数据、JSON 提取与 run_bundle 落盘

操作手册与冒烟日志已独立归档至 `docs/experiments/runbooks/`；顶层 `experiments.runners.<name>` 保留零开销模块别名，
确保全部既有导入路径与 `python -m experiments.runners.<name>` 命令 100% 兼容。
"""
