# S 系代理运行协议（Phase 0b——模型切换后的系统真实运行阶段——执行时遵守）

## 这是什么

论文的方法对照实验（E1）在同一冻结输入（第 7、15 两章原文）上比较多套构建
系统的产出。其中四套是**基线**，都有命令行入口（见 experiments/README.md
「用法」）：B0（朴素一次成型脚本）、B1（两阶段脚本）、B2（GraphRAG 框架）、
B3（LightRAG 框架）。**另一套就是本项目自己的构建流水线本身**：它的工作方式
是代理会话逐段阅读原文、做语义判断，没有可调用的程序入口，所以由一个代理
会话（Claude Code）按本文件执行。本文件是该会话的操作规程，也是用户审计
执行是否合规的依据。

配套的稳定性轮次协议（第 7 章重复/扰动/跨模型）见 `e4-runs.md`，不归本文件。

## 背景知识：流水线阶段与对象类型

流水线分八个阶段（S0–S7）：S0 来源切分、S1 全书实体候选、S2 逐段语义处理
（提及、断言、证据绑定）、S3 身份对齐（判断两个名称是否同一对象）、S4 知识元
登记、S5 外部补足、S6 关系裁决、S7 发布验证。本协议的四种运行都只处理冻结的
第 7/15 章。

- **知识元（KU）**：流水线登记的知识对象，id 形如 `units/<type>/<slug>`。
- **九类对象**：person（人物）、family（家族）、institution（机构与政治实体）、
  place（地点与建筑空间）、work（作品）、archive（文献与档案）、term（概念
  术语）、procedure（程序惯例）、event（事件）。
- **formal 关系**：S6 裁决为"正式通过"的关系（相对待证/否决）；评分层只认
  formal。

## 四种运行

| 运行名 | 与完整流水线的差异 | 检验什么 |
|---|---|---|
| S-Full | 无差异：完整执行 S0–S7（限于两章） | 完整方法的水平 |
| S-S3 | 跳过 S3 身份对齐；实体只按名称精确匹配（casefold 后去重），其余照常 | 对齐阶段的贡献 |
| S-NoEvidence | S2 不要求证据跨度绑定（evidence.csv 允许缺省），其余照常 | 证据绑定的贡献与代价 |
| S-ContextRules | 保留九类词表，但去掉"按语境辨认边界"的规则，按名称字面分类 | 语境规则的贡献 |

"按语境辨认边界"指 `01-domain/taxonomy-registry.md` 中的语境规则，例如：
"威尼斯"指城市时是 place、"威尼斯共和国"作统治主体时是 institution；建筑
空间（place）与其内部绘画雕塑（work）分开；家族（family）与单个人物
（person）、家户组织（institution）的边界（治理记录 REV-016/036，规则正文
以 taxonomy-registry.md 为准）。S-ContextRules 消融即不做这些语境判断。

目录名约定：第三个消融用 **S-NoEvidence** 而非 "S-Evidence"，使"除
S-NoEvidence 外应提供 evidence.csv"这类规则自明，代码无须特判。

## 沙箱执行环境（prepare_srun）

S 系运行在自包含沙箱目录中执行，用白名单机制防止读到全书表、金标或历史产物。
准备命令（仓库根）：

```bash
python -m experiments.runners.prepare_srun                   # 四条件各生成 r1-<今日>
python -m experiments.runners.prepare_srun S-S3 r2-20261201  # 指定条件与 run_id
```

沙箱位置 `experiments/.work/sruns/<运行名>/<run_id>/`（gitignored，随用随生成，
不入库），内容：沙箱版 `AGENTS.md`（入口规则：只读本目录、产物只写本目录、
优先级声明）、本协议副本 `PROTOCOL.md`、`ABLATION.md`（消融定义）、
`ablation.patch`（相对钉定 commit 的规则裁剪 diff，消融审计依据）、
`PROVENANCE.json`（取材 commit 与冻结哈希复验记录）、冻结原文（保持
02-sources 原路径）与 `.agents/`、`01-domain/` 规则快照（按条件裁剪）。
白名单只含两章原文与规则快照；全书知识表、金标、其余章节、原书索引一概不进沙箱
（S1 候选来自两章阅读本身，不使用索引种子）。

执行方式：代理会话 cwd = 沙箱运行目录，读取权限仅限该目录。运行目录根即产物
落盘处（布局同正式 `experiments/data/runs/`，`system` 字段=条件目录名，
自明一致），中间产物写 `work/`。校验（`runpack.validate`）与拷入正式
`experiments/data/runs/<运行名>/<run_id>/` 在主仓库侧执行；重跑用 prepare_srun
生成新 run_id 的沙箱，各轮互不可见前一轮产物。钉定 commit 记录在各沙箱
`PROVENANCE.json`（当前 provisional，以 main 的 exp-v1.0 tag 为正式钉定；
tag 后哈希不符须重建沙箱）。

## 执行规程

1. **输入与前置校验**：只使用 `experiments/configs/inputs-manifest.json`
   登记并冻结哈希的第 7/15 章文本与字段契约。执行前先调
   `experiments.expkit.freeze.inputs` 的 `verify_manifest` 复验；哈希不符
   立即停止，不得带病执行。
2. **执行者与依据**：代理会话（Claude Code），执行模型定为 `glm-5.3`（渠道与计价口径同 `configs/models.json` 的 `s_main` / `draft_b`，¥/1M in/out=8/28；2026-11-24 用户裁决，不再绑定 `b0_main`/`b1_main` 的 `deepseek-flash`）；按 `.agents/skills/` 的冻结版本（指定 commit 的快照）完成语义工作。
3. **产物落盘**：写 `experiments/data/runs/<运行名>/<run_id>/`（目录名即
   S-Full / S-S3 / S-NoEvidence / S-ContextRules），文件布局与基线一致，
   逐文件规则见下节"产物细则"。沙箱执行时产物先写沙箱运行目录根，校验通过后
   由主仓库侧拷入正式 experiments/data/runs/（见上节）。
4. **成本记录**：cost.jsonl 每个阶段一行。tokens 按代理上下文用量如实估算，
   note 字段标 `estimated`（是估算不是精确账单——如实呈现，不虚报）；金额按
   models.json 价格计算（字段名 usd，实为人民币计价）。`system` 字段必须等于
   run 目录的父目录名（评分层 cost 守卫同口径，此处提前到打包期拦截）。
5. **校验与冻结**：调 `experiments.expkit.gate.runpack` 的 `validate`
   （Python API，无命令行），返回的 errors 为空即通过；通过后该 run 目录
   **不再修改**，重跑用新 run_id。validate 拦截（errors）：必备文件缺失、
   id 重复、qualifiers/evidence 引用不存在的 relation_id、cost 行缺 stage
   或数值键。仅提示（warnings，不阻断）：evidence.csv 缺失、关系端点未在
   entities.csv 声明——幻觉端点的最终裁决属评分层指标，不在此拦截。
6. **归档**：执行记录写 `experiments/data/runs/<运行名>/<run_id>/_meta.json`：代理会话要点、
   规则快照的 commit hash、对称谓词的方向判断依据（键 `direction_decisions`）、
   消融差异说明（键 `ablation_delta`）。
7. **run_id 格式**：`r<N>-<yyyymmdd>`（如 r1-20261101）；重复轮次递增 N。

## 产物细则：流水线产出 → run 文件的对应（硬门槛）

评分层只读 run 目录里的表格；流水线的中间产物按下表投影，表外的中间状态留
在过程记录里，不进 run 目录。S2 语义工作限于第 7/15 章段落，**全书表
（04-knowledge/tables/）不读入**——防止用既有全书结果污染测试章运行。

| 文件 | 必备性 | 内容与来源 |
|---|---|---|
| entities.csv | 必备 | 两章产出的 KU：**`name` 统一用 KU 英文规范名 `name_en`**（与英文原书、窗口金标及 B0–B3 保持同语种，若 `name_en` 为空才退 `canonical_name`），`type` 用九类单数形式，`entity_id` 用 KU 路径 |
| entity_meta.csv | 强烈建议（S 系必供） | 列 `entity_id,name_en,name_zh,aliases,source_units,description`：`name_zh` 填中文规范名，`aliases` 分号拼接候选表别名与该章提及去重原形，`source_units` 填出现的 `segment_id` 分号列表 |
| mentions.csv | 强烈建议（S 系必供） | 列 `mention_id,entity_id,segment_id,surface_form,start_char,end_char`：两章 S2 `mentions.csv` 经 S3/S4 映射到 `entity_id` 的记录，驱动 Tier 1 偏移锚点精确对齐 |
| relations.csv | 必备 | 只收 S6 裁决 `formal` 的关系（谓词须属 v12 单向规范谓词表）；`origin` 列取 `book/external`；`direction` 对对称谓词记 `<->`、其余规范谓词记 `->` |
| qualifiers.csv | 非空才写 | 取 S6 `formal` 关系的认识论限定（非默认项：`polarity=negated`、`modality≠stated`、`attribution` 非空）与范围限定（`time/role/scope` 非空），逐键一行 |
| evidence.csv | 除 S-NoEvidence 外应提供 | 每条 `formal` 关系对应 `source_file/source_span`（指向冻结输入的原文位置）；缺失时 validate 仅记 warning |
| cost.jsonl | 必备 | 见规程第 4 条 |
