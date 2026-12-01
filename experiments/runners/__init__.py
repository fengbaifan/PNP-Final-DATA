"""运行器分层结构：

- `baselines/`：脚本化抽取基线（`onestep`、`singleshot_contract`、`twostage`）与公共后处理组装器 `postprocess`
- `frameworks/`：第三方图框架运行器与检索适配（`graphrag_runner`、`lightrag_runner`、`framework_retrieval`）
- `ours/`：`Ours-*` 完整系统与消融沙箱准备（`prepare_ours`，由 `configs/ablations.yaml` 声明式驱动）
- `qa/`：E3 下游六条件统一作答器（`qa_answer`）
- `e4/`：E4 排版中性扰动沙箱准备（`prepare_e4`）
- `common.py`：跨子包底层运行元数据、JSON 提取与 run_bundle 落盘
"""
