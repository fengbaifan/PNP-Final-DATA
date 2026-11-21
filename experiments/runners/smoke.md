# 真实 API 冒烟记录（计划 2 Task 14，Step 3–5）

- 日期：2026-11-06；分支 experiments；执行切片：第 7 章前 3,000 字符
  （`common.load_chapter_text(7)[:3000]`，原文已存 `experiments/.work/smoke/ch7_head3000.txt`）。
- 所有冒烟 run 目录统一写 `experiments/.work/smoke/`（gitignored，非 Phase 0b 正式
  产物位置 `experiments/data/runs/`）；B2/B3 索引工作目录在其下自建 `b2/`、`b3/` 子目录。
- 冒烟不修改任何 runner/expkit 代码；驱动脚本在 `experiments/.work/smoke/run_*.py`（不入库）。
- **配置时间线注记（2026-11-20）**：本页 B2/B3 冒烟（Step 5/6）跑在框架出厂
  默认实体词表上（graphrag 默认 4 类、LightRAG 内置 11 类指导）。2026-11-20 起
  两 runner 注入九类纯标签（spec §5.2 词表对齐，`runners/common.py`
  `ENTITY_TYPE_LABELS` 单一来源）——本页冒烟产物/数字对应旧词表配置，接口
  验证结论仍有效，实体词表口径以新配置为准；真实 0b 重跑即新配置。
- **密钥注记（2026-11-20）**：本页各步冒烟跑在统一 `DEEPSEEK_API_KEY` 上。
  同日起 B0–B3 四批基线改绑按批独立密钥（依次 `ONESTEP_DEEPSEEK_API_KEY` /
  `TWO_STEP_DEEPSEEK_API_KEY` / `GRAPHRAG_DEEPSEEK_API_KEY` /
  `LIGHTRAG_DEEPSEEK_API_KEY`；models.json 角色随拆 b01_main→b0_main/b1_main、
  index_cheap→b2_index/b3_index，模型与价格不变），真实 0b 重跑即新密钥。

## 环境事实（2026-11-05/06 主会话实测 + 本次冒烟复验）

- 密钥：`experiments/configs/.env`（DEEPSEEK_API_KEY、EMB_API_KEY）。本次复验
  `envload.load_local_env()` 返回装载 `['EMB_API_KEY', 'DEEPSEEK_API_KEY']`，
  ChatClient 构造前自动装载已接线（提交 ea2777bd：构造与 check_models 前
  load_local_env，setdefault 语义，真实环境变量优先）。全程未 export、未打印密钥值。
- chat 端点：DeepSeek `https://api.deepseek.com/v1`；/v1/models 200，
  `deepseek-flash`（DeepSeek-V4.1-Flash）在列。价格已冻结（提交 0fb26f8f）：
  ¥/1M tokens in/out = 2/8；cost 行 usd 字段即按该价格计的计价数。
- embedding 端点：本机 vLLM `http://localhost:8000/v1`，bge-m3，1024 维，
  max_model_len 8192，免计费。本次复验探针 200、dim=1024。
- send_dimensions=false 修复（提交 ea2777bd）：vLLM 对 bge-m3 拒绝 dimensions
  参数（非 Matryoshka），B3 已改为不传；models.json `embed_unified.send_dimensions=false`。
- 框架版本（importlib.metadata 核实）：graphrag 3.3.0、lightrag-hku 1.5.7；Python 3.13.3。
- 离线测试基线：131 passed（冒烟后已复跑确认，见文末）。

## Step 1：spans 定位率复核（无 API）

按计划 Task 3 Step 4 的原读数方法复算（`relations.csv` 2,641 行 →
`metrics.evidence_localization_rate`，resolver=base REPO_ROOT）：

- 读数：`localized=1211, total=2641, rate=0.4585`（45.85%）
- 与 Task 3 当时读数 1,211/2,641=45.85% **完全一致**，无漂移。

## Step 2：B0 朴素基线（smoke-b0）

- 输入：3,000 字符切片；调用 1 次（stage=oneshot，无重试）。
- tokens：in 909 / out 18,494；计价 0.14977；耗时 83.8s。
- 产物：`experiments/.work/smoke/B0/smoke-b0/`（entities/relations/qualifiers/cost.jsonl）；
  实体 44、关系 39。
- runpack.validate：errors=[]；warnings 1 条（evidence.csv 缺失——B0 运行器本就不写
  evidence，属预期提示）。cost 行 system="B0" 与目录一致。

## Step 3：B1 两阶段基线（smoke-b1）

- 输入：同切片（chunk_chars=3000 → 1 块）；调用 2 次（entities、relations 各一）。
- tokens：entities 1,045/13,400（0.10929，67.8s）；relations 1,557/19,728
  （0.160938，101.9s）；合计计价 0.270228。
- 产物：`experiments/.work/smoke/B1/smoke-b1/`；实体 34、关系 17、qualifiers 10。
- runpack.validate：errors=[]；warnings 1 条（evidence.csv 缺失，同 B0 预期）。

## Step 4：LLM 辅助匹配（smoke-match）

- 金标：手写 5 个真实出现在切片中的实体（Salvator Rosa、G. B. Ricciardi、
  Girolamo Forabosco、Don Antonio Ruffo——person；Messina——place；id 用 KU 路径风格）。
- 系统侧：B0 冒烟产物 44 实体；match_assist=deepseek-flash；调用 1 次
  （双侧 ≤200 → 单次调用路径）。
- tokens：in 883 / out 480；计价 0.005606；耗时 2.5s。
- 结果：proposals 5、dropped 0（全部 exact、confidence=1.0，名称类型一一对应）。
- 草稿产物：`experiments/.work/smoke/match/smoke-match/matches-draft.csv`
  （5 行，confirmed 全空）+ `ambiguity.csv`（0 条）；成本行另存同目录 cost.jsonl。

## Step 5：B3 LightRAG 库调用首调（smoke-b3）

- 输入：同切片；真实首调，无重试、无异常。
- 接口假设验证：`initialize_storages()/finalize_storages()` 生命周期正常；
  embedding 维度走探针路径（models.json 无 embedding_dim 键）实测 1024，
  nano-vectordb 以 1024 维初始化；send_dimensions=false 下全程无 dimensions 400；
  `usage.json` 按协议落盘（llm/embed 两个 tracker）。
- tokens：chat 7,267/2,818（2 次调用，计价 0.037078，73.1s）；embed 2,289 in
  （6 次调用，免计费）。
- usage.json 原文：`{"llm": {"prompt_tokens": 7267, "completion_tokens": 2818,
  "calls": 2}, "embed": {"prompt_tokens": 2289, "completion_tokens": 0, "calls": 6}}`。
- 产物：`experiments/.work/smoke/B3/smoke-b3/`（runs 布局：实体 20、关系 19；
  entity_type 透传为框架自带词表 person/location/concept）；workdir
  `experiments/.work/smoke/b3/smoke-b3/`（graphml/kv_store/vdb/usage.json/lightrag.log）。
- runpack.validate：errors=[]；warnings 1 条（evidence.csv 缺失，B3 口径预期 N/A）。

## Step 6：B2 GraphRAG 官方 CLI 首调（smoke-b2-3000）——失败（接口假设被证伪）

- 输入：同 3,000 字符切片；workdir `experiments/.work/smoke/b2/smoke-b2-3000/`。
- 结果：`graphrag index` exit=1，runner 按设计抛 RuntimeError（returncode≠0 不读产物），
  `experiments/.work/smoke/B2/` 布局目录未写。失败确定性定位（见下），未做 8,000
  字符放大重试——放大条件是"框架最低输入量失败或产出 0 实体"，本次两者都不成立
  （text_units 65/65 全部处理，output/entities.parquet 25 实体、
  relationships.parquet 40 关系已落盘），同一失败在 8k 下必然复现，只多花钱。
- 失败链条（indexing-engine.log + metrics/*.jsonl 全文核实）：
  1. create_final_documents / extract_graph / extract_covariates / create_communities /
     create_final_text_units / finalize_graph 全部成功（extract_graph 65/65 单元）。
  2. **create_community_reports 失败**：graphrag 3.3.0 的
     `community_reports_extractor.py:84` 传 `response_format=CommunityReportResponse`
     （pydantic 模型），graphrag_llm `lite_llm_completion.py:42`
     `litellm.enable_json_schema_validation = True` 使 litellm 把 pydantic 转成
     **json_schema** 型 response_format；DeepSeek 返回 400
     `"This response_format type is unavailable now"`（litellm.BadRequestError，
     日志中 46 条 traceback、5 次请求全败）。
  3. 失败后下游工作流以 `KeyError: 'community'` 收尾，管道 exit=1。
- 独立探针复现（诊断第 1 轮，同错误逐字一致，证明确定性而非瞬时故障）：
  - `response_format={"type":"json_object"}` → **200 可用**；
  - `response_format={"type":"json_schema",…}` → **400 同款错误**。
- 配置层无规避开关：CommunityReportsConfig 字段仅
  `completion_model_id/model_instance_name/graph_prompt/text_prompt/max_length/
  max_input_length`，无 JSON 模式开关；CLI 亦无 --skip-workflows 旗标
  （仅 root/method/verbose/dry-run/cache/skip-validation）。修复需代码级任务。
- 实际费用（框架 metrics jsonl 自报，失败路径照样落盘——metrics.writer=file 假设验证）：
  deepseek-flash 8 次请求 3 成 5 败，成功部分 tokens 6,731/23,286，计价 0.19975；
  bge-m3 1 次 13 tokens 免计费；探针约 0.0002。均在 ¥0.5 内。
- 接口假设核验结果：settings.yaml 模板被 3.3.0 接受、`${ENV}` 替换（密钥未落盘、
  鉴权成功）、input.type=text 扫描 input/*.txt、extract_graph 内置提示词、
  parquet 产物与列名（id/title/…、id/source/target/…）全部证实。

## 费用合计（价格冻结口径 ¥/1M in/out=2/8，cost 行 usd 字段）

| 步骤 | 调用 | tokens in/out | 计价 |
|---|---|---|---|
| B0 | 1 | 909 / 18,494 | 0.14977 |
| B1 | 2 | 2,602 / 33,128 | 0.270228 |
| 匹配 | 1 | 883 / 480 | 0.005606 |
| B3 chat | 2 | 7,267 / 2,818 | 0.037078 |
| B3 embed | 6 | 2,289 / 0 | 0（免计费） |
| B2 chat（失败运行） | 8（3 成 5 败） | 6,731 / 23,286 | 0.19975 |
| B2 embed | 1 | 13 / 0 | 0（免计费） |
| response_format 探针 | 2 | ~30 / ~20 | ~0.0002 |
| **合计** | | | **≈0.6626** |

- 每步均 <¥0.5，总费用 ≈¥0.66 << ¥5 预算上限。

## 总结：接口假设验证与 Phase 0b 影响

证实（可直跑）：

1. envload 自动装载（ea2777bd）全程有效：四个真实调用步骤均未手动 export 密钥。
2. deepseek-flash 端点稳定；B0/B1 提示→JSON 解析→runs 布局→runpack 校验
   （errors=[]）全链路通过；B0 空结果重试路径未触发（一次成功）。
3. matching 单次调用路径（双侧 ≤200）、id/match_type/confidence 校验、
   dropped 计数、matches-draft.csv + ambiguity.csv 两份草稿落盘全部按设计工作。
4. lightrag-hku 1.5.7 假设全部证实：initialize_storages 必需且正常、
   openai_embed.func 解包调用、维度探针实测 1024、send_dimensions=false 全程
   无 dimensions 400、usage.json 落盘、doc_status FAILED 检查未触发（一次成功）。
5. graphrag 3.3.0 大部分假设证实：settings.yaml 模板、${ENV} 替换、metrics.writer=file
   （失败路径也落盘用量，成本可核）、input.type=text、内置提示词 extract_graph、
   parquet 产物布局。

证伪（Phase 0b 阻断项）：

1. **"DeepSeek OpenAI 兼容端点足以支撑 graphrag 3.3.0 标准法全流程索引"被证伪**：
   community reports 步骤的 json_schema 型 response_format 被 DeepSeek 400 拒绝
   （json_object 可用）；确定性复现；配置与 CLI 层均无规避开关。
   B2 在修复前不可进 Phase 0b 全矩阵。
2. graphrag 部分失败行为模式确认：community reports 失败后下游 KeyError('community')、
   整体 exit=1，但 finalize_graph 的 entities/relationships.parquet 已完整落盘
   （25 实体/40 关系）——若 Phase 0b 决定"B2 只需实体/关系产物"，存在
   "容忍该步失败、读部分产物"的口径选项（需改 runner 的失败判定，属代码任务）。

遗留（另开任务，不在冒烟范围）：

- B2 修复候选方向（择一，均需代码任务）：graphrag_llm 层禁用
  enable_json_schema_validation；或 community reports 步骤换 response_format
  策略（json_object + 自由解析）；或评估容忍 community reports 失败、
  以 finalize_graph 产物为 B2 产物边界的口径变更（社区报告非 B2 实体/关系
  评分所需）。
- B1 实体类型出现词表外值（如 `decoration | procedure`）：模型输出未过九类
  约束属 B1 设计口径（无分类边界规则），评分侧免类型/宽松口径已覆盖，仅记录
  不处理。

## 冒烟后回归

- `python -m pytest tests/test_exp_*.py -q`：**131 passed**（与冒烟前基线一致，
  冒烟未改任何 runner/expkit 代码，仅新增本记录文件）。

## 终审补充核对（计划 2 整计划终审，2026-11-06）

Task 12 实现注记要求的重复端点对真实核对（离线、零 API）：

- 对照源 `04-knowledge/tables/relations.csv`（全书关系表，2,641 行）：全量 **126 组**重复
  端点对（4.8%）；**formal 子集（2,589 行）= 121 组（4.7%）**——与基础层接线
  备注的原读数 121 组完全一致（原口径为 formal-only），量级呼应成立。
- 冒烟产物：B0 39 行 3 组、B1 17 行 0 组、B2-tol 40 行 0 组、B3 19 行 0 组
  （B0 朴素一次成型无去重故有少量重复；两阶段/框架基线天然去重）。
- 结论：匹配协议的重复端点裁决预备（scan_duplicate_endpoints）就位，真实
  量级已锚定；分组不裁定合并/拆键，裁决属 Phase 1a（口径见 ANALYSIS-PLAN
  分母节"决策悬置"条）。

## 修复记录：B2 受控容忍社区报告失败（2026-11-06，计划 2 遗留问题）

**决策**：B2 的产物边界定为 **finalize_graph 产物**（output/entities.parquet +
relationships.parquet）。索引 exit≠0 时，仅当全部 ERROR 条目可归因社区报告链
且两张 parquet 在（finalize_graph 已完成）时容忍并继续读产物；否则照旧抛错。
理由：社区报告不在 B2 计分口径内（spec §5.1——B2 只消费实体/关系 parquet），
产物边界的成立与社区报告的失败原因无关（response_format、限流耗尽等同样容忍）。

**源码依据**（Step 6 失败的三条规避路线已逐一证伪，一句话带过）：

- `enable_json_schema_validation` flag 只管响应侧校验，litellm 把 pydantic
  response_format 无条件转 json_schema(strict) 型请求参数，flag 关不掉转换；
- `community_reports_extractor.py:84` 硬编码 `response_format=CommunityReportResponse`，
  自定义 text_prompt/graph_prompt 只换提示词、换不了 response_format；
- CommunityReportsConfig 无 JSON 选项、config 模型无 skip/workflow 字段、
  CLI 无 --skip-workflows，配置层无规避开关。

**实现**（experiments/runners/b2_graphrag.py + tests/test_exp_b2.py，TDD）：
归因按工作流归属、不按错误消息文本匹配——ERROR 条目（含 traceback 上下文）
含社区报告链标识（community_reports_extractor / summarize_communities /
create_community_reports，或下游连带 KeyError('community')）直接归因；请求
中间件层（with_logging）的请求级条目无工作流帧，由紧随其后的调用方条目给出
归属且须末尾异常行逐字相同（同一异常传播的因果绑定）；其余任何 ERROR 一律
不得容忍。容忍时 workdir/index.log 追加 `TOLERATED: community-reports failure,
artifact boundary=finalize_graph (N errors attributed…)` 标记行，notes 通道经
run() 并入首条 cost 行 note（`…; tolerated: community-reports failure (N errors
attributed)`），双披露禁止静默。新增离线测试 6 个（容忍成功/不可归因抛错/
parquet 缺失抛错/传播绑定失败抛错/exit=0 不变/cost note 并入），全套
**137 passed**（131 基线 + 6）。另：workdir 复用清理从 metrics/output 扩到
logs/（旧 ERROR 会污染失败归因）。

**真实重跑冒烟（smoke-b2-tol，2026-11-06）**：复用 workdir
`experiments/.work/smoke/b2/smoke-b2-3000`（cache/ 保留——3 次成功响应全部
缓存命中，无新增缓存文件；社区报告 5 请求再次 400 失败，DeepSeek 对失败请求
不计费，**实际新增 API 花费 ≈0**）。结果：

- 产物：`experiments/.work/smoke/B2/smoke-b2-tol/`（runs 布局：**实体 25、
  关系 40**，与首次失败运行落盘的 finalize_graph 产物一致）；
- runpack.validate：errors=[]（warnings 1 条：evidence.csv 缺失，B2 口径预期）；
- cost 行（框架自报累计口径，含缓存回放的用量记账）：index-llm
  tokens 6,731/23,287、3 calls、计价 0.199758；index-embed 13/0、1 call、
  0（本机免计费）、耗时 54.989s；首行 note=
  `framework-metrics-jsonl; tolerated: community-reports failure (17 errors
  attributed)`；
- workdir/index.log 标记行：`TOLERATED: community-reports failure, artifact
  boundary=finalize_graph (17 errors attributed to community-reports chain,
  exit=1)`——重跑引擎日志 17 条 ERROR 全部归因社区报告链，与首次失败一致。

Phase 0b 影响：Step 6 的证伪项 1（B2 不可进全矩阵）解除——B2 以
finalize_graph 产物边界进入 Phase 0b；B2 cost 行与产物披露口径见上。
