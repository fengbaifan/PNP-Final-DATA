# 实验分析计划（真实运行前冻结）

状态：DRAFT——按 spec §2 红线 5，本文件须在 Phase 0 全矩阵运行前冻结为 FROZEN。

## 指标族与主检验
（E1 六系统主指标、消融效应量、Holm 校正范围：待计划 4 补）

E3 六条件主指标（计划 3 冻结，2026-11-06）：
- 单跳正确率（规则判分）：归一化等值或词边界包含（`_is_wordish`，汉字经
  isalnum 覆盖）；Wilson 95% 区间随报。
- 多跳正确率（GEval `multi_hop_correctness`，rubric=语义等价/部分正确 0.5/
  错误 0）：双裁判独立评，|Δ|>0.5 或 0/1 翻转入 disputes.csv（0c 只记录，
  1b 统一处理）。
- 限定保留率（裁判逐项判语义保留，省略或改确定语气=未保留）。
- 无据断言忠实度（DeepEval FaithfulnessMetric 对**条件检索上下文**）：
  **空上下文一律跳过（C1 为其特例）**——闭卷无 grounding 语义可判，summary
  记 skipped 与理由；该指标只在有上下文条件间比较。
- 无据题正确拒答率（规则层 11 模式表判定 refusal，模式表为分母口径的一部分）。
- 引证有效率（可解析 span ∧ 裁判判相关）：无引用标记的题不进分母；C5/C6
  框架上下文无逐条 span——上下文条目整体作为被引对象（降级口径，条件间
  不可与 C2–C4 直接并比）；引用序号越界（上下文无该条目）不计入。
- McNemar 配对（b,c 格）：同题集跨条件两两比较，配对口径见 spec §8。

## 分母口径
（每指标分母定义与排除项；E1 侧待计划 4 补）
- [E3 分母] 单跳=50 题、多跳=35、限定=15、无据=20（quota 冻结，seed=7 干跑
  120/120 无缺口）；题面为谓词组轮转模板生成，**模板化风险已知**：1a 人工
  审定可改题面措辞、不得改事实与端点（边界冻结）；金标别名表参与判分。
- [E3 分母] faithfulness 分母=有上下文条目的题；引证有效率分母=带 [n] 标记
  且该条目存在的引用；qualifier 分母=qualifiers_expected 非空的题。
- [裁判成本] 作答/检索成本进 runs/qa/…/cost.jsonl，裁判成本进 scores/<v>/
  judge-cost.jsonl——论文成本表分开报，不混算；LightRAG 关键词抽取走框架
  内部通道不进 sink，Phase 0b 按 lightrag usage.json 单列。
- [reranker 决定] C2/C4 检索 = 本机 vLLM bge-reranker（:8001，embed
  top-20 → rerank top-5）；服务不可用降级 embed 序并在 contexts meta 与
  产物显式披露（`rerank: "skipped(…)"`），冒烟已实测降级路径；降级不静默、
  不阻塞其余条件。
- [模型占位] judge_a/judge_b/answer_open/answer_closed 装置期一律 deepseek
  占位，models.json roles 为唯一切换点（代码无硬编码模型名）；终评模型矩阵
  （裁判目标含 GPT，双裁判异源）在 Phase 0b 冻结时经用户确认后切换。
- [决策悬置] B0 运行器为未声明关系端点自动补幽灵实体，故 rule_layer 的 grounded=gold∪run声明 口径下 hallucinated_endpoint_rate 结构性为 0（B0 幻觉信号由实体侧 fp/spurious 承载）；grounded 精化（端点须有来源提及支撑：匹配金标或名称见于章节文本）待计划 3/4 接线时裁决。
- [决策悬置] score_relations 的同端点对重复计数守卫保持不改：真实金标 2,641 行含 126 组重复端点对（formal 子集 2,589 行 = 121 组，与基础层读数一致；2026-11-06 复核）。同端点对拆键决策（键加谓词维度或裁决合并）留待计划 3/4 在真实审定金标首次流经评分时裁定（基础层计划接线备注⑤）。
- [成本口径] cost.jsonl 的 usd 字段实为人民币计价（models.json 价格单位 ¥/1M tokens，2026-11-05 冻结）；全系统同单位、跨系统比较不受影响。论文成本表与方法节注明计价货币为 CNY，不改字段契约（NUM 五键稳定）。
- [豁免记录] B2 受控容忍的传播绑定（请求级条目凭"相邻调用方条目归因+末尾异常行逐字相同"随之归因）存在理论过宽路径（不同工作流异常行完全一致且仅中间件独报时）；真实 BadRequestError 带 request_id 可区分、无关失败通常另有含索引帧的条目会杀死容忍，风险接受，Phase 0b 首轮真实运行后复核归因计数。
- [框架基线注记] B2（GraphRAG）产物边界=finalize_graph 产物（entities/relationships parquet）：社区报告步骤对 DeepSeek 确定性失败（json_schema 型 response_format 被拒，配置层无规避开关），B2 计分不依赖社区报告，运行器受控容忍该失败并双披露（spec §5.1/§13、experiments/runners/smoke.md 修复记录，2026-11-06）。

## 冻结记录
- 输入 manifest：configs/inputs-manifest.json（Task 3 生成）
- SUT 配置快照（计划 2 冻结完毕，2026-11-05/06）：
  - models.json @47807cbd：chat 三角色（b01_main/index_cheap/match_assist）统一
    deepseek-flash（DeepSeek 端点，¥/1M in/out=2/8）；embed_unified=本机 vLLM
    bge-m3（localhost:8000/v1，1024 维，免计费，send_dimensions=false）；
    密钥 .env 自动装载 @822fab91。
  - frameworks.json：graphrag 3.3.0（官方 CLI 路线）、lightrag-hku 1.5.7（库调用路线）。
  - predicates.json v11：98 谓词（relation-domain-range.yml 派生，方向五态）。
  - 运行器参数：B1 chunk_chars=3000（纯字符窗）；B2 产物边界=finalize_graph
    （受控容忍社区报告失败，@822fab91）；B0–B3 CLI 入口统一 inputs-manifest 预检。
- QA/裁判装置快照（计划 3 冻结，2026-11-06）：
  - deepeval==4.3.3 钉死（judge extra）；JudgeLLM 适配 `.generate(prompt,
    schema=Model)` 契约（26 调用点实测核对），GEval 全部 async_mode=False。
  - models.json roles 增 judge_a/judge_b/answer_open/answer_closed（deepseek
    占位，¥/1M in/out=2/8）+ rerank_unified（本机 bge-reranker :8001，0 价）。
  - judges.json：双裁判、temperature 0、阈值（校准 0.85/faithfulness 0.5/
    geval 0.5）、分歧 gap 0.5；裁判校准装置 threshold 取自此。
  - qa-templates.json 9 谓词单跳模板 + 多跳/限定/无据生成口径；题集 seed=7
    干跑 120/120（meta 含 tables_sha256 与映射 skips：7 歧义、2,352 未匹配）。
  - 真实 API 冒烟（runners/smoke-qa.md）：全链 ≈¥0.05，C5 契约=GraphRAG
    output 目录（含 entities.parquet）。
