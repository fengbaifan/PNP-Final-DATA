# `Ours-*` 代理运行协议（`Stage1-Run` 系统真实运行阶段执行时遵守）

## 这是什么

论文的方法对照实验（E1）在同一冻结输入（第 7、15 两章原文）上比较 8 套构建系统的产出。其中四套是**基线**，都有命令行入口（见 `experiments/README.md`「用法」）：`Onestep`（朴素全章单发脚本）、`Twostage`（分块两阶段脚本）、`GraphRAG`（官方 CLI 框架）、`LightRAG`（库调用框架）。**另一组就是本项目自己的构建流水线本身（`Ours-*`）**：它的工作方式是代理会话逐段阅读原文、做语义判断并执行受控外部核证与补足，由代理会话（Claude Code）按本文件执行。本文件是该会话的操作规程，也是用户审计执行是否合规的依据。

配套的稳定性轮次协议（第 7 章重复/扰动/跨模型）见 `e4-runs.md`，不归本文件。

## 背景知识：流水线阶段与双视图分源闭环（路线 2）

流水线分八个阶段（S0–S7）：S0 来源切分、S1 实体候选、S2 逐段语义处理（提及、断言、证据绑定）、S3 身份对齐、S4 知识元登记、S5 外部补足、S6 关系裁决、S7 发布验证。本协议的四种运行均以冻结的第 7/15 章为唯一原书输入。

- **知识元（KU）**：流水线登记的知识对象，id 形如 `units/<type>/<slug>`。
- **九类对象**：`person`（人物）、`family`（家族）、`institution`（机构与政治实体）、`place`（地点与建筑空间）、`work`（作品）、`archive`（文献与档案）、`term`（概念术语）、`procedure`（程序惯例）、`event`（事件）。
- **formal 关系**：S6 裁决为“正式通过”的关系（相对待证/否决）；评分层只认 `formal`。
- **段 ID 与抽取金标不重合**：抽取金标的 32 个连续页块窗口直接按自然页分隔切自标准整章原文（如 `chp-7:07_CHP-7:l12-29`），而本运行 S0 由代理会话自主切分语义段，切出的段 ID 与抽取金标页块 ID 不会相同。评分层因此不读段 ID、提及偏移和段原文，对所有系统用同一条规则判定窗口归属：实体的名称出现在窗口原文里即在窗口内，关系两端实体都在窗口内即在窗口内。段落锚点是验收契约与审计留痕的要求（见下表），不参与窗口归属。
- **双视图分源铁律（`origin ∈ {book, external}`）**：
  1. **主评测视图（`origin=book`）**：仅收录两章原书明确提及的实体与原书陈述支持的关系，经 `window_scope` 裁剪至 32 页块窗口后，与四条纯离线基线在同一份冻结原书输入上比较 P/R/F1、事实保留评分与书内证据定位/支持率——被评产物同出于原书，但 S3 的外部身份核对属于方法本身、执行模型也带有自身知识，因此不称“信息源完全相同”，论文另行如实披露；
  2. **有界扩展视图（`origin=external`）**：S5/S6 通过公开权威规范库、馆藏目录或辞书补充的外部关系与 `candidate-backlog` 新建端点必须显式标 `origin=external`，并逐条写入自包含快照清册 `external_provenance.jsonl`；评分器自动将其单列为 `external_expansion` 统计，**既不混入书内抽取金标的假阳性分母，也禁止反向泄漏进书内实体描述、关系描述或原书关系**。

## 五种运行（完整方法 + 流程粒度消融 + 三个阶段模块消融）

| 运行名 | 与完整流水线的差异 | 检验什么 |
|---|---|---|
| `Ours-Full` | 无差异：完整执行 S0–S7（限于两章原书 + 受控外部对齐/补足并落盘外部快照；6.D1 双模型主表在 `glm-5.3` 与 `DeepSeek-V4.1-Flash-1017` 各跑并分层汇报） | 完整方法的水平（主视图评书内抽取，扩展视图验有界补足） |
| `Ours-2Stage` | 同模型（`glm-5.3`）、同代理交互形态与同输出契约的**两阶段粒度消融**（6.D1）：不走 S0–S7 八阶段细粒度交接与 S3/S5 外部检索，压缩为两步——第 1 步原书分段并按九类语境边界直接产出实体与书内描述，第 2 步在已建实体上直接产出绑定行级证据的 v12 规范 `formal` 关系（纯书内 `origin=book`） | 控制模型与代理交互形态后，S0–S7 细粒度分阶段本身相对两步法的边际贡献 |
| `Ours-NoAlign` | 跳过 S3 身份对齐（不做跨名语义消歧与外部身份核对）；实体只按名称精确匹配（casefold 后去重），其余照常 | 对齐阶段的贡献 |
| `Ours-NoEvidence` | 免掉行级证据：不要求 formal 关系绑定行号证据、不要求断言带证据跨度（`evidence.csv` 缺省）；**段落锚点照常保留**——每条书内实体与关系仍须注明出自哪一段（`source_units.jsonl` 与 `entity_meta.csv`、`relation_meta.csv` 的 `source_units` 照常必供），其余照常 | 证据绑定的贡献与代价 |
| `Ours-NoContext` | 保留九类词表，但去掉“按语境辨认边界”的规则，按名称字面分类 | 语境规则的贡献 |

“按语境辨认边界”指 `01-domain/taxonomy-registry.md` 中的语境规则，例如：“威尼斯”指城市时是 `place`、“威尼斯共和国”作统治主体时是 `institution`；建筑空间（`place`）与其内部绘画雕塑（`work`）分开；家族（`family`）与单个人物（`person`）、家户组织（`institution`）的边界。`Ours-NoContext` 消融即不做这些语境判断。

## 沙箱执行环境与外部检索可复现边界（`prepare_ours`）

`Ours-*` 运行在自包含沙箱目录中执行，用白名单机制防止读到全书表、金标或历史产物。准备命令（仓库根）：

```bash
python -m experiments.runners.ours.prepare_ours [--track glm] [--from-worktree]             # 五条件各生成 r1-<今日>
python -m experiments.runners.ours.prepare_ours Ours-NoAlign r2-20261201 --track glm        # 指定条件与 run_id
```

- **本地文件系统硬隔离**：代理会话 cwd = 沙箱运行目录，本地文件读写权限**严格仅限该沙箱目录**；全书知识表（`04-knowledge/`）、金标（`experiments/data/gold/`）、其余章节、原书索引及兄弟沙箱一概禁止访问（S1 候选完全来自两章阅读本身）。
- **受控外部检索与防回流红线**：
  1. 除 `Ours-NoAlign`（依消融定义禁止外部身份核对）外，S3 外部身份对齐与 S5 缺口补足允许访问公开权威外部源（Wikidata、Wikipedia、Getty ULAN/AAT、VIAF、Treccani DBI、OPAC SBN、馆藏目录等）；
  2. **防同源回流铁律**：严禁搜索本仓库/项目名，**严禁将转引或复述 Haskell《Patrons and Painters》的外部网页当作 `origin=book` 依据，或借外部词条倒填原书 S2 未抽出的书内断言/关系**；外部查得的事实一律标 `origin=external`；
  3. **自包含快照归档**：凡产出了任何 `origin=external` 的实体或关系，必须在 run 根目录写出 `external_provenance.jsonl`（每行必填：`prov_id, target_id, source_name, url_or_id, accessed_date, excerpt_quote, sha256`，其中 `sha256` 按公式 `hashlib.sha256(excerpt_quote.encode('utf-8')).hexdigest()` 计算，即 `excerpt_quote` 的 UTF-8 哈希——主仓库侧门禁会逐行核对，对不上即拒绝打包；抓取过程缓存存 `work/external_cache/`），供事后逐条回到原出处人工复核。校验码只覆盖引文、不覆盖抓取到的页面，网页内容日后也可能变化，因此不承诺离线复现。

## 执行规程

1. **输入与前置校验**：只使用 `manifest.sandbox.json`（与 `experiments/configs/inputs-manifest.json` 同源）登记并冻结哈希的第 7/15 章文本与字段契约。哈希不符立即停止。
2. **执行者与依据**：代理会话（Claude Code），执行模型定为 `glm-5.3`（渠道与计价口径同 `configs/models.json` 的 `ours_main` / `draft_b`，¥/1M in/out=8/28）；按沙箱内 `.agents/skills/` 快照完成语义工作。
3. **产物落盘**：最终投影表写沙箱运行目录根，中间产物写 `work/`。主仓库侧通过 `python -m experiments.expkit.gate.runpack <sandbox_dir> --strict-ours` 强校验零错误后，拷入正式 `experiments/data/runs/<glm|deepseek>/<运行名>/<run_id>/`（不拷 `work/` 与沙箱壳文件）。
4. **成本记录**：`cost.jsonl` 每个阶段一行（S0–S7 实际执行阶段分列，含 S5 外部补足开销）。tokens 按代理上下文用量如实记录，`note` 标 `estimated`；金额按 `models.json` 价格计算（字段名 `usd`，实为 CNY）。`system` 字段必须等于条件目录名。
5. **冻结**：通过 `runpack.validate(..., strict_ours=True)` 并拷入 `experiments/data/runs/` 后**不再修改**，重跑用新 `run_id`。
6. **归档**：执行记录写 `_meta.json`：代理会话要点、规则快照 commit hash、对称谓词方向判断依据（`direction_decisions`）、消融差异说明（`ablation_delta`）、外部检索范围摘要（`external_sources_summary`）。
7. **`run_id` 格式**：`r<N>-<yyyymmdd>`（如 `r1-20261126`）；重复轮次递增 `N`。

## 产物细则：流水线产出 → run 文件的对应（硬门槛）

| 文件 | 必备性 | 内容与来源 |
|---|---|---|
| `entities.csv` | 必备 | 两章产出的全部 KU（含书内提及 KU 与 S5/S6 `candidate-backlog` 新建外部端点 KU）：列 `entity_id,name,type`，**`name` 统一填英文规范名 `name_en`**（若空退 `canonical_name`），`type` 用九类单数形式，`entity_id` 用 KU 路径 |
| `entity_meta.csv` | `Ours-*` 必供 | 列 `entity_id,name_en,name_zh,aliases,source_units,description,origin,prov_ids`：两章原文有提及记 `origin=book`（`source_units` 填该实体出现的 `source_units.jsonl` 段 ID 分号列表），纯外部扩展端点记 `origin=external`（`prov_ids` 绑定 `external_provenance.jsonl`）；**`description` 严格只写两章书内陈述摘要（纯外部实体留空）**，防止外部百科文本泄漏进事实保留评分的邻域评测 |
| `mentions.csv` | `Ours-*` 必供 | 列 `mention_id,entity_id,segment_id,surface_form,start_char,end_char`：两章书内 S2 `mentions.csv` 经 S3/S4 映射到 `entity_id` 的记录，`segment_id` 取 `source_units.jsonl` 的段 ID、字符偏移相对该段原文；供审计与后续对齐留痕，因段 ID 与偏移同抽取金标不重合，不参与评分层的跨度锚定，实体匹配走名称/别名精确匹配与第二级召回 |
| `source_units.jsonl` | `Ours-*` 必供 | 每行一段：`{"unit_id","text"}`，`text` 为该段在整章文件中的逐字原文；`entity_meta.source_units`、`relation_meta.source_units`、`mentions.segment_id` 引用的段都必须在其中；验收时校验这些引用，审计与人工复核据此定位原书段落 |
| `relations.csv` | 必备 | 列 `relation_id,subject_id,object_id,predicate,direction,origin`：只收 S6 裁决 `formal` 的关系（谓词须属 v12 单向规范谓词表）；`origin` 严格区分 `book` 与 `external`；`direction` 对对称谓词记 `<->`、其余规范谓词记 `->` |
| `relation_meta.csv` | `Ours-*` 必供 | 列 `relation_id,undirected,source_units,description,origin,prov_ids`：`undirected` 填 `false`；**`origin=book` 的关系 `source_units` 必填支持该边的原书 `segment_id` 分号列表**（供验收校验与审计定位原书段落）；`origin=external` 的关系 `source_units` 留空、`prov_ids` 必填对应 `external_provenance.jsonl` 的 `prov_id`；**`description` 同样严格只写两章书内陈述**（关系描述与实体描述一样进入事实保留评分的邻域上下文，不得写入外部来源的补充、确定性或背景）；书内与外部证据同时支持一条关系时记 `origin=book`，外部证据以 `prov_ids` 附在该行，并在 `external_provenance.jsonl` 中以该关系的 `relation_id` 为 `target_id` 登记，不得因外部来源也支持而改记 `external` |
| `qualifiers.csv` | 非空才写 | 取 S6 `formal` 关系的认识论限定（非默认项：`polarity=negated`、`modality≠stated`、`attribution` 非空）与范围限定（`time/role/scope` 非空），逐键一行 |
| `evidence.csv` | 除 `Ours-NoEvidence` 外必供 | **仅收录 `origin=book` 正式关系**的原书定位 `item_id,source_file,source_span`（`source_file` 为 `02-sources/02-Markdown/...` 相对路径，`source_span` 为 `L<start>-L<end>` 行号区间）；外部关系证据统一归入 `external_provenance.jsonl`。`Ours-NoEvidence` 只免掉本文件，不免掉段落锚点 |
| `external_provenance.jsonl` | 含 `external` 项时必供 | 每行一条外部采纳快照 JSON：`{"prov_id","target_id","source_name","url_or_id","accessed_date","excerpt_quote","sha256"}` |
| `cost.jsonl` | 必备 | 见规程第 4 条 |
