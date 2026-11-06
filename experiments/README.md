# 实验装置（experiments 分支）

依据 spec：`docs/superpowers/specs/2026-10-30-kb-evaluation-design.md`。
本目录为论文实验工件：`expkit/` 共享库，`scoring/` 评分入口，`configs/` 冻结配置，
`gold/<version>/` 金标，`runs/` 系统输出（冻结一次），`scores/<version>/` 评分输出，
`reports/` 论文表图。规则层测试：`pytest tests/test_exp_*.py`。

## 用法

装置级命令：

```bash
python -m experiments.expkit.cli_freeze            # 冻结输入 manifest（真实运行前一次）
python -m experiments.scoring.rule_layer --runs runs --gold gold/<v> --out scores/<v> [--sources <dir>]
pytest tests/test_exp_*.py -v                       # 装置测试
```

基线运行器（E1 的 B0/B1 脚本化、B2/B3 框架；均从仓库根运行，密钥自动装载）：

```bash
python -m experiments.runners.b0_naive    --chapter 7 --run-id r1            # 朴素一次成型基线
python -m experiments.runners.b1_twostage --chapter 7 --run-id r1 [--chunk-chars 3000]
python -m experiments.runners.b2_graphrag --chapter 7 --run-id r1 [--workdir <dir>]
python -m experiments.runners.b3_lightrag --chapter 7 --run-id r1 [--workdir <dir>]
```

- 通用参数：`--chapter` 章号、`--run-id` 运行标识（缺省 r1）、`--out-root` runs 根
  （缺省 `experiments/runs`，产物布局 `<out-root>/<B*>/<run_id>/`，`system` 字段=目录名）。
- B2/B3 的 `--workdir` 缺省 `experiments/.work/b{2,3}/<run_id>`（gitignored，框架索引
  大产物不入库；复用时自动清 metrics/output/logs、保留 LLM 缓存）。
- B2 受控容忍口径：DeepSeek 端点不支持 json_schema response_format，社区报告链失败
  且 finalize_graph 产物完整时按产物边界继续并在 cost note 与 index.log 双披露
  （详见 `runners/smoke.md` 修复记录节）。
- LLM 辅助匹配（`expkit/matching.py`）与 S-Full/S 系代理运行无 CLI，按
  `protocols/agent-runs.md` 协议驱动（含重复端点对扫描与阶段→产物投影）；
  真实 API 冒烟记录见 `runners/smoke.md`。

## 密钥与模型

LLM 经 OpenAI 兼容接口调用（DeepSeek chat + 本机 bge-m3 embed），密钥只走环境变量：
`DEEPSEEK_API_KEY`、`EMB_API_KEY`（见 configs/models.json 的 api_key_env）。
运行器（common.check_models）与 ChatClient 构造时自动装载 `experiments/configs/.env`
（其次仓库根 `.env`），已设的真实环境变量优先；`.env` 已被 .gitignore 忽略（不入库）。
框架索引（GraphRAG/LightRAG）复用相同环境变量。任何文件不得写入密钥。
