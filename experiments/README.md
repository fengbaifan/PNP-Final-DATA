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

QA 题集与 C1–C6 作答（计划 3；题集生成需要 04-knowledge/tables）：

```bash
python -m experiments.expkit.qa_gen --tables 04-knowledge/tables \
    --out gold/qa/qa.jsonl [--counts single=50,multi=35,qualifier=15,unsupported=20] [--seed 7]
python -m experiments.expkit.retrieval --mode book --inputs 02-sources/02-Markdown \
    --out experiments/.work/index/book.npz        # C2/C4 书索引（全书）
python -m experiments.expkit.retrieval --mode kb --inputs 04-knowledge/tables \
    --out experiments/.work/index/kb.npz          # C3/C4 KB 事实索引
python -m experiments.runners.qa_answer --qa gold/qa/qa.jsonl --condition C3 \
    --answer-role answer_closed --kb-index experiments/.work/index/kb.npz \
    [--run-id r1] [--out-root experiments/runs/qa]
```

- 条件参数：C1 无检索参数；C2 `--book-index`；C3 `--kb-index`；C4 两者；
  C5 `--b2-index-dir`（指向**含 entities.parquet 的 GraphRAG output 目录**，
  即 `<workdir>/output`）；C6 `--b3-workdir`（LightRAG 工作目录）。
- 作答角色：C1 用 `answer_closed`，C2–C6 用 `answer_open`（models.json 角色名）。
- reranker（本机 vLLM bge-reranker `:8001`）：C2/C4 检索 embed top-20 → rerank
  top-5；服务不可用自动降级 embed 序并在 contexts meta 与产物显式披露
  （`rerank: "skipped(…)"`），不静默。

评分层（规则 + 裁判 + 校准）：

```bash
python -m experiments.scoring.qa_rule --answers <run>/answers.csv \
    --contexts <run>/contexts.jsonl --qa gold/qa/qa.jsonl --out scores/<v>/rule/<COND>
python -m experiments.scoring.judge_layer --answers <run>/answers.csv \
    --qa gold/qa/qa.jsonl --out scores/<v>/e3/judge [--judges judge_a,judge_b]
python -m experiments.scoring.judge_calibration --pack tests/fixtures/calibration-pack-example.jsonl \
    --judges judge_a --out scores/<v>/calibration
```

- E3 产物：`judgements.jsonl / disputes.csv / summary.json / judge-cost.jsonl`
  （裁判成本独立于作答成本，论文成本表分开报）。E1 证据支持率与 B2/B3 自由
  谓词映射经 `judge_layer.score_e1 / map_predicates`（Python 入口，0c 编排调用）。
- 模型占位：judge_a/judge_b/answer_open/answer_closed 装置期一律 deepseek 占位，
  `configs/models.json` 的 roles 为**唯一切换点**；终评模型矩阵（裁判目标含 GPT）
  在 Phase 0b 冻结时确认后改 roles 表即可，代码无硬编码模型名。
- 真实 API 冒烟记录见 `runners/smoke-qa.md`（裁判/检索/作答/C5/C6/校准全链，
  总花费 ≈¥0.05）。

## 密钥与模型

LLM 经 OpenAI 兼容接口调用（DeepSeek chat + 本机 bge-m3 embed），密钥只走环境变量：
`DEEPSEEK_API_KEY`、`EMB_API_KEY`（见 configs/models.json 的 api_key_env）。
C2 重排用本机 vLLM `:8001` bge-reranker（免计费、无密钥校验，`EMB_API_KEY` 占位复用；
服务不可用时检索降级为 embed 序并在产物显式披露）。
运行器（common.check_models）与 ChatClient 构造时自动装载 `experiments/configs/.env`
（其次仓库根 `.env`），已设的真实环境变量优先；`.env` 已被 .gitignore 忽略（不入库）。
框架索引（GraphRAG/LightRAG）复用相同环境变量。任何文件不得写入密钥。
