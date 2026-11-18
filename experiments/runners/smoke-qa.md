# QA 与裁判层真实 API 冒烟记录（计划 3 · Task 14）

日期：2026-11-06。驱动脚本 `experiments/.work/smoke/run_*.py`（不入库，gitignored）；
产物统一在 `experiments/.work/smoke/qa/`。模型全部为 deepseek 占位角色
（judge_a / answer_closed = deepseek-flash；embed/rerank = 本机）。密钥只走
环境变量（configs/.env 经 envload 物化）。预算口径：每步 < ¥1、总 ≤ ¥5。

## 1 环境检查

| 项 | 结果 |
|---|---|
| deepseek 密钥 | 在（client 初始化时 envload 物化；探针在初始化前查看为空属正常时序） |
| embed :8000/v1/models | HTTP 401（服务在线，鉴权拒绝探针 token——在线判定成立） |
| reranker :8001/v1/models | 连接拒绝——服务未启动，**该步记 SKIP**（降级路径由离线测试与本次 Step 3 实测覆盖，不阻塞其余步骤） |

## 2 裁判适配器（judge_a 真调用，混合中英输入）

输入：中文问题/答案 + 英文书证跨度（`02-sources/02-Markdown/01_CHP-1.md` `lines 68–70`，
resolver 实际解析出原文）。5 类指标各 1 次：

| 指标 | 结果 | 裁判调用 |
|---|---|---|
| EvidenceSupportMetric（事实 vs 书证跨度） | score 1（supported） | 1 |
| CitationValidityMetric（答案断言 vs 被引资料） | score 1.0 | 1 |
| QualifierPreservationMetric（“据 Haskell 所记”保留） | score 1.0 | 1 |
| FaithfulnessMetric（DeepEval 内置） | score 1.0 | 2（断言抽取+裁决两段） |
| GEval（multi_hop_correctness，async_mode=False） | score 1.0 | 3（含评分理由生成） |

计 8 次调用、¥0.0195。**接口假设核验**：DeepEval 4.3.3 内部以
`.generate(prompt, schema=Model)` 调自定义模型，JudgeLLM 结构化输出一次通过；
GEval 同步路径（async_mode=False）与 FaithfulnessMetric(model=JudgeLLM) 均按
计划假设接通，无版本出入。

## 3 检索（真实 embed + rerank 降级实测）

- mini 书索引：第 7 章前 3,000 字符（`07_CHP-7.md`）→ 3 chunks → `book-mini.npz`；
- mini KB 索引：`serialize_kb_facts` 真实表前 200 条 → `kb-mini.npz`；
- `retrieve_c2` 中文查询：命中 5 条，**rerank 未启动 → 降级路径实测触发**，
  `rerank: "skipped(重试耗尽（3 次）：network: HTTPConnectionPool(host='localhost', port…)"`——
  显式披露口径符合设计（embed 序直接取 top-5），无静默。
- 本机 embed 免费（bge-m3 :8000），耗时 1.4 s。

## 4 作答（3 题 × C1/C3，answer_closed=deepseek-flash）

题取自 Task 6 干跑题集（single/multi/qualifier 各 1）。产物布局
`{out}/COND/role/run_id/{answers.csv, contexts.jsonl, cost.jsonl, run.json}` 全部就位：

| 条件 | tokens in/out | usd | contexts |
|---|---|---|---|
| C1 | 709 / 706 | ¥0.0071 | 3 题均 0 items（“闭卷作答，无资料”） |
| C3 | 2,386 / 986 | ¥0.0127 | 每题 5 items，meta.rerank 记录降级 |

## 5 C5/C6 框架上下文（计划 2 冒烟索引实测，Step 0 假设验证点）

- C6 LightRAG（workdir `experiments/.work/smoke/b3/smoke-b3`）：mix 模式
  only_need_context 真跑成功，关键词抽取触发 1 次真实 index_cheap 调用
  （llm_response_cache 存 `mix:keywords:…`），返回 11,342 字符上下文。
  **注意**：该次调用走框架内部 `openai_complete_if_cache` 通道，token 不进
  本项目 cost sink——Phase 0b 编排时按 lightrag usage.json 单列成本。
- C5 GraphRAG：**首次误传索引根目录**（`smoke-b2-3000/`）报
  `entities.parquet` 不存在；更正为 `smoke-b2-3000/output/`（含 5 个
  parquet 的产物目录）后成功，返回 9,604 字符（Entities/Relationships/
  Sources 表格，实体带描述）。适配器契约 = 「含 entities.parquet 的
  GraphRAG output 目录」，已在 README 用法中写明。查询侧向量库为装配时
  以 embed_unified 现建（B2 产物无描述嵌入列，计划 Step 0 已核实）。

## 6 校准干跑（fixture 8 条真跑 judge_a）

agreement = 0.875（≥ 0.85 门槛，PASS；唯一分歧为 cal-004 裁判判 relevant、
人判 0——边界样例）。judge 侧累计 14 次调用、¥0.0316。数字仅为装置验证，
不进论文；真实 50 条校准题集在 0c（计划 4）。

## 汇总

| 步骤 | usd |
|---|---|
| 裁判适配器 | ¥0.0195 |
| 作答 C1+C3 | ¥0.0197 |
| 校准干跑（含前步累计口径的增量约 ¥0.012） | — |
| **合计（judge sink 累计 + 作答）** | **≈ ¥0.051**（预算 ¥5 内，每步远低于 ¥1） |

问题与处置：① reranker 未启动 → 记 SKIP + 降级实测，未阻塞；② C5 首次
路径误用 → 用法更正并回写 README，无代码改动；其余无异常。冒烟不修改
任何 runner/scoring 代码。
