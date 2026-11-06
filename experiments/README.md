# 实验装置（experiments 分支）

依据 spec：`docs/superpowers/specs/2026-10-30-kb-evaluation-design.md`。
本目录为论文实验工件：`expkit/` 共享库，`scoring/` 评分入口，`configs/` 冻结配置，
`gold/<version>/` 金标，`runs/` 系统输出（冻结一次），`scores/<version>/` 评分输出，
`reports/` 论文表图。规则层测试：`pytest tests/test_exp_*.py`。

## 用法

```bash
python -m experiments.expkit.cli_freeze            # 冻结输入 manifest（真实运行前一次）
python -m experiments.scoring.rule_layer --runs runs --gold gold/<v> --out scores/<v>
pytest tests/test_exp_*.py -v                       # 装置测试
```

## 密钥与模型

LLM 经 OpenAI 兼容接口调用（DeepSeek chat + 本机 bge-m3 embed），密钥只走环境变量：
`DEEPSEEK_API_KEY`、`EMB_API_KEY`（见 configs/models.json 的 api_key_env）。
运行器（common.check_models）与 ChatClient 构造时自动装载 `experiments/configs/.env`
（其次仓库根 `.env`），已设的真实环境变量优先；`.env` 已被 .gitignore 忽略（不入库）。
框架索引（GraphRAG/LightRAG）复用相同环境变量。任何文件不得写入密钥。
