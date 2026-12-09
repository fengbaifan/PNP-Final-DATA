# 实验装置演进与决策日志

本文件记录 `experiments/` 实验装置的历史变更、新旧代号迁移对照、被覆盖的旧版设定及用户裁决依据；最新当前状态请见 [README.md](README.md)。

---

## 2026-12-09：评审留下的次要项修了四条

- **背景**：抽取金标重做的第二期提交之后，独立评审留下的 11 条次要项逐条核过必要性与改法，用户指示先修其中四条：删除实体与迁走提及的先后、主宾相同的断言、报错点名、只被测试调用的两个方法。每条先写失败的测试再改；其余七条没有动。
- **提及算不算数**：原来删除实体时顺手把它名下的提及都标成作废，之后再把其中一处迁到别的实体，这处提及无声地消失；反过来，先迁进某个实体、这个实体后来被删的，提及又留在被删的实体名下。现在一处提及只看它自己的最终决定是不是 `drop`、它最终所在的实体有没有被删：先删后迁的跟着新的归属留下，先迁后删的跟着作废。
- **主宾相同的断言**：原来把两个实体并入之后，连接它们的断言在金标里成了主宾相同，建库、赛后池化写回、读金标三处都不查（候选校验是查的）。现在三处都报错点名；并入之后须删除或改写这些断言。空跑草稿不在建库时查这一项，靠读金标时的检查。
- **报错点名**：审定记录目录不存在（原来报成「若干条待裁」）、各页的记录文件里混进不以页块编号命名的文件（原来是一处整数转换错误）、候选目录缺实体清单或汇总文件（原来按「没有」处理，跨页的簇与合并建议无声地丢掉）、合并建议指向清单外的实体（原来是 `KeyError`），现在都报错点名、不建库。
- **删掉两个方法**：读金标模块的 `mentions()` 与 `vocab_edges()` 只有测试调用，已删除；提及从实体行取，词表内的边由 `graph_edges()` 按词表筛选。
- **两处既有用例换了夹具**：「类型留空的实体并入有类型的实体也算定型」那一条，并入的原来是与它有断言相连的实体，改成并入同名的另一个实体；事实保留评分「重复限定键」那一条的金标原来是一条主宾相同的断言，改成连接两个实体的断言。
- **现状**：全仓库测试 995 通过、1 跳过（净增 12 条用例）。

## 2026-12-09：按用户指示清理旧链路留在盘上的产物

- **删了什么**：`experiments/data/drafting/drafts/`（两个模型各章的穷尽抽取，20 个文件）、`drafting/synth/`（旧草稿比对与审定表，16 个文件）、`drafting/adapted-synth-draft/`（四表空跑草稿，5 个文件）。三个目录共 41 个文件、约 3.7 MB，都未入库；旧格式的空跑评分与报表两个目录盘上本来就没有。
- **为什么现在删**：原排在全量实跑、32 页空跑草稿生成之后，用户 2026-12-09 指示先清掉。旧代码已删，这些东西没有程序读。
- **删之前的复核**：三个目录里没有被 git 跟踪的文件，12-08 之后没有改动；审定表与合并草案的人工列要么空着，要么只是程序给两模型一致的行预填的 `keep`（交叉计数：有值的全是两模型一致的行），分歧行一条都没人填过。
- **已入库的旧题集也删了**：用户随后指示一并删掉——`experiments/data/gold/qa/qa.jsonl` 与 `qa.meta.json`（旧链路出的 120 题，里面没有人工核验结果，`qa.meta.json` 记的来源目录已不存在）从工作区删除，与这次重做的其余改动一起入库。盘上现在没有题集，缺省路径读不到文件会直接报错。
- **入库口径（用户 2026-12-09）**：当前生成的临时数据资产一律不入库。`experiments/data/` 整个目录在 `.gitignore` 里，候选及其原始输出、空跑草稿、空跑题集、池化的盲审表都进不了库；早先显式入库的只有 `audit/` 的抽样表与 `windows/` 的窗口表。

## 2026-12-08：抽取金标改为先出候选、再由人对照原文审定——评分与出题侧改读两张表，旧的单阶段草稿链删除

- **背景**：候选生成这一半先做完，但评分、出题、池化与校准题集仍读旧草稿链派生的四张表。这一期把后半截接上：审定记录怎么读、由候选建金标的两种模式、评分与出题侧改读、赛后池化、标注工具导出补两样标注与导回转换、删除旧链路。设计说明见 [2026-12-05 设计说明](../docs/superpowers/specs/2026-12-05-gold-candidates-and-passage-adjudication-design.md)。
- **金标只剩两张表**：`entities.jsonl`（实体是跨页的簇，可以跨章）与 `statements.jsonl`（每条断言带证据与来历）；关系答案就是其中两个实体之间的断言，词表外的也在。读金标的代码统一经 `expkit/gold.py`，页块内偏移换算原书行号也只此一处。
- **评分口径对齐**：实体对指标取全部成立的图谱边（含词表外的关系）；原文否定与只是设想的断言不算图谱边；三元组指标金标侧只取词表内的断言，系统侧标 `unmapped` 的边不进精确率分母；限定准确率按主语、谓词、宾语配对。金标实体跨章，所以实体匹配逐章各配一次、匹配表带 `chapter`，每条断言按所在章取配对。详见 [分析计划](../docs/experiments/ANALYSIS-PLAN.md) 同日修订记录。
- **建库**：`build-gold --mode synth-draft` 只取两个模型都提出的候选（空跑用，不许写进 `gold/`）；`--mode adjudicated` 读审定记录，缺一条决定就按页块报出待裁条数。在四页真实候选上试跑时查出空跑模式会漏留属性断言的主语，已修。
- **审定**：暂定在 INCEpTION 里做。`export-cas` 导出候选与同章合并建议，`record-from-cas` 把审完导出的文件转成审定记录。往返核对用人造夹具页做了六个操作，导出后恰好得到六条记录，建出的金标与操作一致。**更正一处**：文档行里的 Export 下载的是导入时的原文件，不带标注，带标注的导出在标注页工具栏；12-07 那次「导入导出逐字段一致」走的是前一条路，拿原文件比自己，不算数，这次用标注页的导出重做了一遍。
- **赛后池化**：盲审表去掉取自系统边描述的 `context_note`（只有本系统带，会暴露身份），证据引文改由程序按主宾名称在同句里的共现预填；采纳的项须带能在页块里定位的引文（逐字子串，页内只出现一处）。端点先沿用贡献方在匹配表里的配对，其次找同名的金标实体（同名的有多个时取证据引文里有它提及的那个），都没有才新建；审定金标里已有的断言不重复加，只补配对。
- **出题与校准题集**：出题规则不变，只改读法——证据行号由断言证据在页块内的偏移经窗口表换算，别名取自各处提及的写法；题集检查给了金标目录就一定要查，目录或表不在就报错。校准题集的事实保留一档改读金标断言（旧写法裁判其实读不到原句与谓词）。
- **删除**：旧的单阶段草稿链（窗口穷尽抽取、两份草稿比对、派生器）连同提示词与测试；`diff` 子命令只剩 E2 审计用的一支。盘上的旧产物留到 32 页空跑草稿生成之后再换。
- **独立评审与修复**：十六个任务做完后做了一次独立评审，查出八条应修的问题，均已修（每条先写失败的测试）：逐章各算之后把关系的计数相加，全书归并的系统里同一条关系落进两章窗口时被算两遍——改为系统一侧按全窗口去重（见分析计划同日修订记录）；迁走提及之后「须重新决定」的检查在 INCEpTION 流程里永不触发——改为受影响断言上的勾选与改动不转成记录，由建库点名；池化端点回退到别的章的同名实体却不补提及，这条断言永远配不上——改为名称出现在引文里才沿用并补一处提及；建库的覆盖检查漏掉整章缺失；类型留空的实体没动过也转换不了；补录断言的证据多处出现时静默取第一处；空跑草稿按簇而不是按实体判断回退，会丢掉被保留断言所在的那一页；空跑手册的两条命令读的还是正式题集路径。
- **现状**：全仓库测试 983 通过、1 跳过。四页（`c7-06`、`c7-10`、`c15-03`、`c15-12`）的空跑草稿读得回，能出 52 道题并通过题集检查；32 页的全量候选、人工审定与空跑评分重跑都还没做。

## 2026-12-02：清掉配置里代码不读的键与钉定、冻结机制的遗留

- **背景**：上一条清掉 `judges.json` 里四个没人读的键后，用户要求把同类问题都清掉。做法是逐个核对 `experiments/configs` 下每个文件的每个键有没有生产代码读它（只有测试读不算），并追查钉定、冻结机制移除那次提交（`df05239d`）漏掉了什么——它只清了 `ablations.yaml` 与 `inputs-manifest.json`。
- **钉定与冻结机制的遗留**：`frameworks.json` 的 `pinned_at`；`models.json` 的 `fill_at_freeze`（原是“冻结时才填的值”清单，只剩测试在读）；`matrix.yaml` 里 `glm` 轨的 `requires_pinned_snapshot`（那道检查早已对两条轨无条件生效，这个键会让人以为 deepseek 轨不要求）。
- **其他没有代码读的键**：`matrix.yaml` 的 `paper_target`、`evaluation_scope` 下三个描述窗口的键（与 `data/windows/_meta.json` 重复）、两条轨各四个描述性的键（模型名与接口 id 和 `models.json` 的角色重复）、每个系统的 `display_name` 与 `group`、问答条件的 `order` 与 `requires_context`；`frameworks.json` 的两段接口探明说明（两个运行器的模块说明与行内注释里都有，而且更细）；题面模板文件的 `version`。`matrix.yaml` 的 `tracks` 因此改成名单 `[deepseek, glm]`。删 `display_name` 与 `group` 的同时去掉了 `SystemSpec` 里对应的字段与聚合行里的 `group`。矩阵改写前后逐键比对过：除了这些键，其余内容与顺序完全一致。
- **顺带修掉**：LightRAG 运行器读框架版本时读的是 `lightrag_hku`，配置里的键叫 `lightrag`，运行记录里的 `framework_version` 一直是空的；四个文件里六处仍指向已迁走的冒烟记录路径。
- **防再犯**：三个有读取器或校验入口的配置现在都会点名代码不读的键——`judges.json`（读取器）、`matrix.yaml`（`validate-matrix`，管到系统、模型轨、问答条件各层以及 `tracks` 的写法）、`models.json`（读取器管顶层键；角色内部的键因通道而异，不设白名单）。另加一项测试核对 `frameworks.json` 里的版本与 `pyproject.toml` 的安装钉定是同一个数。
- **没动的**：`runners/common.py` 里对占位模型名、占位版本号的拦截是安全检查，保留；`--require-pinned-snapshot` 是现行参数（检查无条件执行，名字沿用）；`predicates.json` 的 `source` / `version` / `predicates` 是派生文件自带的结构；预裁决枚举表里 `corrected_type`、`merge_target`、`audit_note` 等是留给人填的裁决列，不是配置项；客户端适配器里从没在配置里设过的可选键（`use_json_schema`、`input_mode`、`cli_args`、`dimensions`）是代码选项，不属于这一类——其中 `use_json_schema` 关系到“严格 JSON Schema 未落实”那个仍开着的问题。
- **测试**：新增 3 项行为测试（都先看着失败再实现）与 1 项数据一致性核对；原 `test_fill_at_freeze_entries_frozen` 改为直接核对每个角色的模型与单价都已填实。实验测试 492 通过、1 跳过。

## 2026-12-02：单跳题的答案键收全正确答案，题集检查对得上出题器；裁判配置只留代码会读的键

- **背景**：上一批处理留下两处待定，用户指示修复：`qa_lint` 的单跳多答案检查从不触发；`configs/judges.json` 里有四个没有代码读的键。
- **根因（单跳题）**：出题器以“一条关系”为单位出单跳题，答案键只收这一条关系的答案端。同一幅画金标记了两位作者时，只答其中另一位会被判错。题集检查里对应的那道检查读的是 `provenance.subject_id` 与 `predicate`，而出题器写的一直是 `kb_refs`——检查是 11-28 照着并不存在的字段写的，所以题错了也没人发现。排查时还发现出题器不排除被否定的关系（`polarity=negated`，即原书否认这件事；在盘空跑金标 359 条关系里有 1 条）。
- **出题器**：新增 `qa.single_hop_valid_answers`：题面问的是关系的一端，问同一端、同一谓词的各条关系都是这道题的答案，对称谓词不分方向，被否定的关系不算。单跳题按这条规则收全答案，同一道题只出一次（此前两条关系会出两道相同的题）。被否定的关系不再出任何有据题（单跳、多跳、限定）。出题入口把金标的对称标记带进了关系行。
- **题集检查**：`single_multi_answer` 改为按出题所依据的关系（`kb_refs`）用同一条规则核对，缺哪个答案就点名。另加两条，免得检查悄悄跳过：出题所依据的关系不在金标里（题集与金标不同源）时报 `single_source_relation_not_in_gold`；题出在被否定的关系上时报 `single_answer_is_denied`。
- **在盘空跑题集已重新生成**（同一种子，正式命令）：120 题的编号、题面与首选答案不变，多跳、限定、无据三类一字未动；5 道单跳题多收了同样正确的答案。修好的检查在重新生成前报这 5 道，重新生成后为 0。分析计划的 E3 单跳口径与“口径修订记录”已同步。
- **裁判配置**：删掉 `deepeval_version`（版本钉在 `pyproject.toml` 的 judge extra）、`temperature` 与 `temperature_note`（裁判经无头 CLI 通道执行、不下发采样参数，实际设置由运行记录如实写出）、`pinned_at`（钉定机制已整体移除）。`load_judges_config` 现在拒绝任何代码不读的键，配置里只剩 `judges`、`thresholds`、`dispute_score_gap` 与说明。分析计划里“裁判温度为 0”的说法改为实际情形。
- **测试**：新增 12 项，都先看着失败再实现——出题器 6 项（答案收全、同题只出一次、对称谓词两头算、被否定的关系不出题也不算答案，多跳与限定各一），题集检查 5 项（新文件 `tests/test_exp_qa_lint.py`），裁判配置 1 项；原先逐键比对配置内容的 `test_judges_cfg_schema` 改为通过读取器核对仓库里的配置。实验测试 489 通过、1 跳过。

## 2026-12-02：裁判层与出表层改为读配置，混装两个实验的模块拆开，清掉一批死代码

- **背景**：第二次全面审查后的第二批处理。用户对第一批留下的几项作了裁决：Twostage 不作消融表的比较对象；裁判配置让代码去读、删掉代码里写死的值；混装两个实验的模块按「E2 审计那部分进 `expkit/audit/`」拆开；同类死代码确认无用即可清。改动前全仓库测试 789 通过、1 跳过。
- **裁判名单、指标阈值与分歧间隔只写在 `configs/judges.json`**：此前代码里有四处写死“judge_a,judge_b”（裁判层、事实保留评分、裁判校准、总控 `e3-eval`），两个指标写死 0.5，读配置时还留着 0.85 与 0.5 的兜底值，配置写了什么并不影响运行。现在新增 `judge_layer.load_judges_config`，四个入口都从它读：不传 `--judges` 就用配置里的名单，缺哪一项就点名报错，不再拿代码里的值顶替；三个评分函数的分歧间隔改为必填。README 与两份手册里的命令去掉了重复的名单（空跑手册里只跑一个裁判的那条是有意为之，保留）。
- **哪张表里有哪些系统，由 `matrix.yaml` 的标记决定**（用户裁决：Twostage 只进主表）：此前出表层按写死的名字定消融表的比较对象和锚点，矩阵里的 `in_main_table`、`in_ablation_*` 没人读，两边还不一致。现在主表与同名的 CSV 只列标了 `in_main_table` 的（系统，模型轨），消融差值表只列标了 `in_ablation_table` 或 `in_ablation_bridge` 的条件，锚点取 `in_ablation_anchor`。要调整成员，改矩阵标记即可。两点说明：桥接条件 `SingleShot-Contract` 与四个消融条件按矩阵声明不进主表，机器可读的 `report_bundle.json` 仍保留全部系统；段级成对检验的参照系统（同轨的 `Ours-Full`，没有则 `Twostage`）是统计口径不是表成员，没有动。
- **混装两个实验的模块拆开**：`expkit/synth/preannotate.py` 与 `expkit/synth/diff.py` 原先各自同时装着窗口金标和 E2 审计两套代码。现在窗口金标一支留在 `synth/`（`preannotate.py` 507→324 行，`diff.py` 632→449 行），E2 审计一支进 `audit/preannotate.py`（审计行预裁决）与 `audit/diff.py`（审计草稿比对与合表回写）；两边共用的小件（带错误反馈重试的调用、任务级断点日志、有界线程池、成本行追加）进 `runtime/batch.py`；两个 diff 模块各自私有的读表、写表并进全装置共用的 `expkit/inputs.py`（新增 `write_csv_rows`）。随拆分改名的两个函数：`diff_fields` → `controlled_fields`，`_enums` → `adjudication_enums`。命令行子命令不变。
- **死代码**（逐个核对过调用方）：统计模块的 `bootstrap_metric_ci`、`cluster_bootstrap_counts`（生产只用 `paired_cluster_bootstrap`）；谓词表模块的 `ku_type`、`parse_domain_range`、`decide_direction`；`cost.per_formal_relation`；`embed.reranker_for_role`；`cli_match._NON_E1_SYSTEM_DIRS`；`prepare_ours.STAGE1_CONDITIONS` 与 `ablations.yaml` 里只为它存在的 `stage1_included`；`prepare_e4 --date`（传进去没人用）；`qa_lint.sanitize_qa_rows` 与 `--fix-out`（出题时已做过同样的清洗，它正是守则第 4 条禁止的“先写残表再二次回填”；无据题核验表改为一律原地回写）；`qa.gen_multi_hop` 的 `cross_segment_first` 开关（跨段优先是唯一的出题方式）；`qa_rule._citations` 里只有测试夹具走得到的分支；`iter_e1_runs` 的 `known_tracks` 参数（没有调用方传过）；拆分时顺带删掉 `preannotate._span_ok` 与 `diff.WINDOW_LAYERS` 两个无人引用的定义。
- **核实后没删的**：`rule_layer.is_schema_constrained_system` 有生产调用方；`qa_lint` 的无据题退化检查读的两个字段生成器都写了，是活的；`qa_lint` 的单跳多答案检查从不触发，原因是它读 `subject_id`、`predicate`，而生成器给单跳题只写 `kb_refs`——这是坏了的防线而不是没用的代码，留着没动，待定是修还是废。
- **测试**：新增 9 项，都先看着失败再实现——裁判配置 6 项（阈值落到真实指标对象、名单与分歧间隔取自配置、缺项点名、校准入口、事实保留入口、总控不替裁判层传名单），表成员 2 项，写出 CSV 1 项；随死函数删除 5 项；其余按新签名更新，断言不变。改动后全仓库测试 793 通过、1 跳过。

## 2026-12-01：清理没有调用方的代码——匹配模块三个旧函数、命令转发壳、两个旧渲染函数、第二个出表命令行

- **背景**：第二次全面审查后做“只删不加的清理”。逐项核对最新代码后，下面四处在生产路径上没有任何调用方，只活在测试里，或对应已经放弃的设计。
- **匹配模块**（`expkit/match/matching.py`）：删除 `propose_matches`、`write_match_draft`、`scan_duplicate_endpoints` 三个函数，以及只被它们用到的 `_MAX_ENTITIES`、`_entity_lines`。第一个是三级漏斗之前的旧匹配协议（系统实体超过 200 条就报错），第二个是把候选写成人工确认草稿的旧出口，第三个是为已放弃的“边界分解表”做的重复端点扫描。现行流程只用 `match_entities_funnel` 与 `adjudicate_match_pairs`；模块说明原先整段描述的是这三个旧函数，已改为描述现行的两级。
- **命令转发壳**：删除 `expkit/match/__main__.py`（4 行，只转调 `cli_match.main`）。匹配入口只剩 `python -m experiments.expkit.match.cli_match`，以及总控 `eval` 内部的调用。
- **旧渲染函数**（`expkit/analysis/reportgen.py`）：删除 `render_e3`、`render_e4`。E3 论文表由 `scoring/report_tables.py` 生成；`render_e4` 对应的是已取消的“四个集合各算 Jaccard”的稳定性设计，现行 E4 结果由 `scoring/stability.py` 自己写成 `stability.md`。
- **第二个出表命令行**（`scoring/report_tables.py`）：删除模块自带的 `main` 与 `__main__` 入口，出表只走总控 `python -m experiments report`（`eval` 与 `e3-eval` 内部调的是同一个函数）；随之删掉只有这个入口在用的 `argparse` 与窗口目录缺省值两条导入。
- **测试**：`test_exp_matching.py` 原有 17 项。其中 5 项是借 `write_match_draft` 的外壳测裁决逻辑和“丢弃计数”这两项现行行为，改挂到 `adjudicate_match_pairs` 与 `match_entities_funnel` 上，断言按真实行为写（比原先多了逐条比对）；6 项只测被删的函数，随之删除；6 项不涉及，原样保留，文件剩 11 项。`test_exp_reportgen.py` 删 1 项，剩 2 项。装置测试改动前 480 通过、1 跳过，改动后 473 通过、1 跳过。
- **同一份清理清单里没动的七项**：段落锚点契约、收口门禁的 `--full`、矩阵的表成员标记、裁判配置里的名单与阈值、把混装两个实验的模块拆开、实验参数收进配置、边界案例台账移出装置。它们都不是“删掉就对了”，各有取舍，待定后另行处理。

## 2026-12-01：撤销虚构端点率，E3 引证有效率对没有逐条来源的条件标 n/a

- **背景**：第二次全面审查核实了两处“名义上存在、实际恒为 0”的指标。一是 E1 的虚构端点率：raw 口径把系统自己声明的实体都算作有据，只有悬空引用才计数，恒为 0；refined 口径原本为了抓“名字在原书里根本不出现的幽灵实体”，而评测范围已改为按名称入窗，这类实体进不了评测范围，该口径量到的只剩“只靠别名入窗又没匹配上金标”的实体，与幻觉无关。二是 E3 的引证有效率：`GraphRAG` / `LightRAG` 交出的检索上下文是一整块没有文件与行号的文字，评分器把“定位不到”直接记成无效，这两个条件恒为 0；分析计划写的“整块上下文作为被引对象”从未实现。
- **撤销虚构端点率，不另造新指标**（用户裁决）：评测范围以名称入窗为准，原书从未出现的编造实体已被挡在评分之外；名称出现但并非真实体的实体（泛称、碎片）正是实体匹配要判的，已计入实体严格精确率的假阳性；关系端点没对上的比例由前置端点对匹配率承担。连带删除只为该指标存在的 `--grounded-refine` 开关与章文本入参。
- **引证有效率标 `n/a`**（用户裁决）：判定来源是 `matrix.yaml` 里原本没人读的 `span_degraded` 标记（新增读取函数 `matrix.span_degraded_conditions`）。对这两个条件，规则层的引证可定位率与裁判层的引证有效率都不计算、不调裁判、不进任何分母；论文表的引证一列印 `n/a` 与原因。带逐条来源的条件（`BookRAG` / `KB` / `BookPlusKB`）照常判定。
- **论文支撑不受影响**：三条拟验证贡献都不靠这两个数；研究问题里“引证更可靠”的比较对象是本知识库、原文检索与两者合并。改动时在盘没有正式运行、没有审定金标、没有任何评分与报表产物，不需要重跑任何产物。
- **文档**：分析计划正文（指标族、引证有效率及其分母）改为现行口径，并在口径修订记录追加同日条目；总体设计规格书 §5.4 加脚注、§8.3 与决策记录表补写；README 与空跑手册去掉 `--grounded-refine` 与旧的降级口径说明。
- **测试**：新增 4 项，全部走真实代码，只把大模型换成固定应答的替身——框架条件下不调裁判且摘要记 `n/a`、出表层印 `n/a`、规则层对这两个条件不算可定位率，以及一项对照（带来源的条件照常判定，裁判读到的是按文件与行号取回的原文）。删除随行为作废的 2 项（虚构端点率的单元用例、`--grounded-refine` 用例）。装置测试 480 项通过、1 项跳过（需手动开启的真实接口回归用例）。

## 2026-12-01：框架基线的采样设置真正下发，运行记录按实际通道写，E3 作答目录写运行记录

- **背景**：两条图框架基线的 `_meta.json` 写着“温度 0、关思考”，运行器却从没把它交给框架——记录是按角色的服务方名字推断出来的。E3 的作答目录只有 `run.json`，没有模型标识、版本、代码提交与采样设置，也不经过其他运行器都有的模型配置检查。
- **下发**：查已装框架的源码，两条通道都有透传口——GraphRAG 把配置里的 `call_args` 原样并进每一次模型调用，LightRAG 的适配函数把多余的关键字原样并入对服务端的请求。运行器现在经这两个口下发 `temperature=0` 与 `thinking=disabled`（后者走请求体）；E3 的 LightRAG 检索侧在抽关键词那次调用上同样下发。
- **记录**：改为谁下发、谁出记录。`sampling_record(role_cfg, channel)` 的通道由调用方给出，不再按服务方推断；`write_run_meta` 必须收到采样记录才能写；脚本基线与 E3 从客户端自己声明的通道取记录，框架运行器用同一份下发参数出记录。无头命令行通道即使配置里写着 `thinking: disabled` 也记未下发。
- **E3**：作答目录写 `_meta.json`，记作答模型的标识、版本、通道、代码提交、实际下发的采样设置与提示词指纹，以及该条件在检索侧用到的模型角色与索引（由接线处登记）。作答前过与其他运行器同一道模型配置检查；总控的 `e3-run` 一律要求写明模型版本代号，为此给 `answer_open` / `answer_closed` 补上 `model_track` 与 `snapshot_id`（与 `ours_main` 同为 glm-5.3）。
- **真实调用验证（用户同意后跑，DeepSeek 侧）**：两条通道各调两次，一次不下发、一次下发，提示词相同。GraphRAG 通道（按其模型层的方式调 litellm）不下发时输出 16 token、其中思考 10 token，下发后输出 5 token、没有思考 token；LightRAG 通道（走其适配函数）输出由 36 token 降到 5 token。两次回答内容相同，服务端接受并照办。GLM 侧本机没有密钥，未验证。
- **没动**：E3 的 LightRAG 条件在检索侧写死用 `lightrag_index`（deepseek 轨角色），不随模型轨切换。这是已知缺陷；这次只把角色名收到一处常量，并让运行记录如实写出它。
- **测试**：新增与改写 16 项——采样记录按通道写、交给框架的参数与直连一致、两个运行器与 E3 检索侧真正下发、E3 写运行记录并通过模型检查、作答角色登记版本代号；替身客户端补上采样通道声明。全部实验测试 478 项通过、1 项跳过。

## 2026-12-01：移除钉定提交与冻结清单，版本只以仓库 tag 为准

- **背景**：用户说明装置在迭代期，审查要找的是装置本身的问题，钉定、冻结、发布这类版本固定不是排查对象；版本最多保留一种——在仓库不更新的阶段打一个 tag，然后在该 tag 上重跑完整实验。按这个口径，原先五处做同一件事的机制（钉定提交、冻结清单及其运行器启动核对、拷进沙箱的清单、沙箱运行记录里的钉定状态、`exp-v1.0` 快照标签）属于多余的复杂度。直接起因是审查发现 `ablations.yaml` 的钉定提交停在 2026-10-29，早于 v12 词表；先把钉定值改对之后缺省路仍组装不出来，原因是冻结清单登记的是本机工作区文件的字节哈希，而 `git archive` 的输出按本机行尾设置转换，工作区里恰好是 LF 的 `01-domain/relation-domain-range.yml` 对不上——清单绑定的是冻结那台机器的行尾形态。
- **移除**：`ablations.yaml` 的 `pin_commit` 与 `sandbox_inputs`；`configs/inputs-manifest.json` 与命令 `expkit.freeze.cli_freeze`；三个运行器入口的 `verify_inputs_manifest` 启动核对；`prepare_ours` / `prepare_e4` 的 `--from-worktree` 与从 git 历史取规则的那条路、组装时的哈希核对、拷进沙箱的 `inputs-manifest.json` 与 `manifest.sandbox.json`；沙箱运行记录里的 `pin_commit` / `pin_status` / `extracted_from`。`expkit/freeze/inputs.py` 里通用的路径与读写函数搬到 `expkit/inputs.py`（仓库根、知识表与原书目录、csv / jsonl 读取、文件哈希、整章原书定位），29 个文件的导入跟着改。
- **现在的做法**：沙箱一律从组装时的工作区取规则与原文，运行记录只写规则所在的提交（`rules_commit`）与规则文件有无未提交改动（`rules_dirty`），E4 的六个扰动沙箱同样；运行产物落盘后不改写的纪律不变。方案写在 `experiments/README.md`「版本、复现与数据入库」与术语表「实验版本标签」，手册、沙箱规程与数据目录说明同步，两份历史规格书开头各加一段说明版本方式已变。
- **没动**：`.gitignore`（`experiments/data/` 仍整体忽略，到人工成果阶段由用户放开）；模型侧的配置声明 `fill_at_freeze` 与 `--require-pinned-snapshot`（属于“如实记录所用模型”，与两项缓办一起处理：图框架基线的运行元数据记了未下发的采样设置、E3 作答目录不写运行元数据）。
- **测试**：新增 `tests/test_exp_sandbox_provenance.py`（沙箱规则是工作区的原样拷贝；运行记录写规则所在提交；不在 git 仓库里照样能组装、记录写提交未知），`tests/test_exp_prepare_e4.py` 增一项（每个扰动沙箱记录规则所在提交）；删除冻结清单的往返测试与启动核对的两项测试。全部实验测试 464 项通过、1 项跳过。

## 2026-12-01：核实第三方审计的七条“实现不佳”反馈——入口不悄悄换成别的对象，不带裁判的评分不依赖裁判层的包

- **背景**：第三方审计提出“实现不佳”七条。逐条对照代码核实：六条属实（其中五条已修、一条未改并说明），一条命名债属实一半（窗口目录随后按用户裁决改名）；第 2 条看的还是 6ca53b1e 之前的代码。
- **逐条处理**：
  1. **依赖暴露**（属实，已修）：`eval` 一进来就导入裁判层模块，而事实保留评分在模块顶层导入 pydantic，pydantic 只随 judge 或 frameworks 两个 extra 带入。只装基础依赖与 experiments extra 时，`eval --skip-judges` 以 ModuleNotFoundError 失败（在屏蔽 pydantic 的解释器里复现）。改为裁判层模块到真正要跑裁判那一步才导入。新增测试在子进程里屏蔽 pydantic 与 deepeval，空跑 `validate-matrix`、`status`、`eval --skip-judges`、`report`、`diagnose`。
  2. **重复 I/O**（部分过时，未改）：窗口上下文自 6ca53b1e 起有按文件时间戳与大小为键的缓存，三种跨界规则也在同一提交删除，反馈描述的那部分重复已不存在。仍在的是：同一个运行目录在一次不带裁判的评测里被完整读取 8 次（规则层 4 次、报表 4 次）。用合成运行实测，约占该路径耗时的 16%（运行文件 1.2 MB 时 0.36 秒，3.6 MB 时 0.93 秒），全套正式矩阵合计十几到几十秒；带裁判时裁判调用以小时计，占比可忽略。没有为此改动评分核心。
  3. **GraphRAG 索引目录查找**（属实，已修）：目录查找对 GraphRAG 写成“标记文件存在，或 output 目录存在”，标记文件检查形同虚设；中断的一轮留下空 output 目录，名字又排在最后、最先被看到，会被选作索引目录。改为按框架列出 E3 检索要读的索引文件，齐全才算（GraphRAG 三张 parquet，LightRAG 图谱文件）。
  4. **e4-eval 静默回退**（属实，已修）：`--baseline-run-id` 匹配不到轮次时取排在最前的一轮当基线。基线只在要做扰动对比时才用，解析挪到那一步；找不到就报错并列出现有轮次，不拿别的轮次顶替。
  5. **run 的轨道与门禁**（属实，已修）：两条轨都正式的五个系统不传 `--track` 时静默选 deepseek；`SingleShot-Contract` 更是缺省到 0 轮的可选 deepseek 轨。改为正式轨恰好一条时才取缺省，否则要求指定；README 里的命令本来就都带 `--track`。`--require-pinned-snapshot` 开关从未被读取，运行器命令里始终带该参数；分析计划规定正式运行一律要求钉定，删掉这个不起作用的开关。
  6. **status 的细节**（属实，已修）：数据根目录原取自 `--runs` 的上一级，三个小节又各按不同规则取路径（有的按上一级、有的按仓库相对路径）。改为 `--data-root`（缺省 `experiments/data`）统一决定，`--runs` 与 `--scores` 缺省由它推出。审计表行数改用统一的读表函数，文件随读随关。
  7. **命名**（属实一半，窗口目录已改名）：正式评分与金标推导共用的窗口文件此前放在 `data/drafting/windows/`，名字只说了它的来处（草稿链的输入），没说它的角色（冻结的评测范围）。用户定为 `data/windows/`，与 `gold/`、`runs/` 平级：三个窗口文件原样移过去；各命令的缺省值统一取自生成窗口的模块（`text_windows.DEFAULT_WINDOWS_DIR`），不再各写一遍路径；收口门禁的参数由 `--drafting` 改为 `--windows`；命令示例、目录说明与运行手册一并更正。当时生成问答集的溯源信息（`gold/qa/qa.meta.json` 的 `windows_dir`）与已归档协议里的旧路径是历史记录，保持原样。`data/drafting/adapted-synth-draft` 是空跑用的合成草稿，按红线不放进 `gold/`，名字与位置如实，未动。
- **验证**：入口五条新增的 14 项测试先在改动前的代码上确认失败（依赖一项确认失败在 pydantic 的导入上），再实现到通过。窗口目录新增 4 项测试：各命令的缺省值指向同一个真实存在的目录，旧位置不留副本；门禁测试改为按窗口目录核对。全仓库 780 项测试通过、1 项跳过。

---

## 2026-12-01：核实第三方审计的九条“多余 / 过时”反馈——清单收回矩阵、消融文本入配置、计分匹配只留一份定义

- **背景**：第三方审计认为评测实验有“多余 / 过度设计”与“废弃 / 过时内容”两类问题，共九条。逐条对照代码核实：属实的修完，不属实或不该动的写明原因；其中两条反馈看的还是 36caa086 之前的代码。
- **逐条处理**：
  1. **同一份清单在代码里另抄一遍**（属实，范围比反馈列的大）：E3 问答条件、E2 审计层、E4 扰动变体这三份清单只在 `configs/matrix.yaml` 里写一次，`expkit/matrix.py` 提供读取函数，命令行、作答运行器、E4 沙箱脚本与收口门禁都从那里取；此前 `cli.py`、`qa_answer.py`、`prepare_e4.py`、`cli_synth.py`、`diff.py` 各有一份字面清单。顺带收掉的同源副本：`status` 里写死的“/6”、`e3-run` 里写死的作答角色与索引文件名、空跑核对清单里逐个抄写的六个条件。索引文件名在矩阵里由列表改为按用途取名（`book` / `kb`）。`validate-matrix` 新增两项核对：审计层与 `configs/layers.json` 的层规格是同一组；每个声明的扰动变体都有对应的扰动参数。审计层在矩阵与层规格两处各有定义（层规格带每层的抽样与裁决字段，无法由矩阵推出），所以两处互核，草稿审定链按层规格文件走。
  2. **`models.json` 的 `fill_at_freeze` 与 `pyproject.toml` 的 `FILL_PIN` 注释**（一条不删，一条改写）：`fill_at_freeze` 不是废弃的占位清单，是“冻结时要钉定的字段范围”的声明，被配置测试与运行手册第 1 步读取，正式钉定（`exp-v1.0` 标签）尚未发生，保留。`pyproject.toml` 里“FILL_PIN 已回填”指的是一个已不存在的占位符，读者无从查证，改写成事实陈述（框架版本与 `configs/frameworks.json` 一致）。
  3. **`prepare_ours.py` 硬编码散文与“魔法句子”**（部分属实）：`Ours-NoAlign` 的 verify Skill 替换文本与 `Ours-2Stage` 的停用说明是消融规则差异，却写在 Python 里，与模块说明“规则差异收敛到 `ablations.yaml`”不符，已逐字节搬进 `configs/ablations.yaml`（`skill_replacements`、`disabled_skill_note`），沙箱里写出的文本与此前完全相同。`agents_md` 是各条件通用的沙箱入口模板，不属于规则差异，留在 Python，模块说明改为如实描述。“类型数量不是提取配额”是词表文件尾部结语的锚点（结语排在被裁小节之后、没有自己的二级标题）：锚点写进配置；每个待裁的二级标题须恰好命中一处；裁完后结语必须还在，否则中止；中止时删掉已拷出的沙箱目录，不留半成品。
  4. **`report_tables.py` 重复实现评分逻辑**（属实）：实体严格匹配与关系端点对的贪婪匹配此前写了两遍。现在 `analysis/metrics.py` 的 `entity_outcomes` 与 `match_endpoint_pairs` 给出逐条匹配结果，`score_entities` / `score_relations` 的计数取各结果清单的长度，`rule_layer.window_entity_groups` 负责按窗口分组取配对，论文表的段级分解只把这些清单摊到窗口段上。此前的恒等性靠一项测试与出表前的核对护着，现在由构造保证，两者保留。顺带消除一个退化输入下的错数：两个金标端点对落到同一对系统实体时，旧计分给出假阳性 −1。
  5. **`fact_retention.py` 每条断言建三份上下文**（属实，统计量保留）：8 / 12 / 24 单端边上限不变率是分析计划 M5 规定要报的披露项。邻域改为只扫一遍系统关系、按三个上限各渲染一次；每条断言的扫描次数由 3 次降为 1 次，上下文文本与不变率不变。
  6. **`rule_layer` 写出的 md 与论文表重叠**（数量与范围有出入）：是三份不是四份。实体表与关系表是逐轮明细（分析计划与空跑手册点名复核），粒度与多轮汇总的论文表不同，保留；`summary.md` 是把 Python 字典原样印进表格的原始转储，内容全在 `rule_layer.json`，已删除。
  7. **“37 段”**（代码里已无）：`rule_layer.py` 与 `report_tables.py` 的“37 段”已在 36caa086 清掉，本次核对无残留；另清掉统计测试里沿用旧窗口数的模拟段数（37 → 32）。分析计划里的“258 条关系去重为 255 对”是旧草稿的实测值，按当前合成草稿重算为 359 条 → 345 对（对称关系 24 条），并注明正式数字以审定金标为准。
  8. **根目录 `.work/`**（属实，未删）：已被忽略，内容是 11-06 至 11-21 的一次性脚本、控制台日志、旧测试报告与诊断转储，没有人工成果，也没有在用引用。不入库且删了不可恢复，留给用户确认。
  9. **四个被跟踪的旧文件**（与实验无关属实，不是废弃内容）：`portable/verify_copy.py` 与 `workflow-copy-manifest.json` 是初始导入的逐字节证据，`06-runtime/README.md` 与 CHANGELOG 明文按历史证据保留；`06-runtime/eval/` 下两个空文件是主知识系统 `scripts/audit_rule_drift.py` 的输入占位，删了会报 `query_eval_set_missing`。均未动。
- **核实第 3 条时另外发现并修掉的问题**：`Ours-NoAlign` 沙箱在真实规则文件上组装即中止。`.agents/pipeline.md` 的阶段行匹配写成“行首 `| S3` 后跟词边界”，把过程记录表里的 `| S3–S6（…） |` 也算作 S3 行（命中 2 处）；此前只有用简化夹具的测试，没在真实规则文件上跑过。改为阶段代号后须紧跟空白或单元格边界；新增“四种消融都能在仓库当前的规则快照上裁出来”的测试，拿真实的 `.agents` 与 `01-domain` 跑。
- **同类但反馈没提、未改**：(a) `pyproject.toml` 的 `frameworks` 依赖版本与 `configs/frameworks.json` 的框架版本号是两处手写，没有一致性核对；(b) 各问答条件用哪个索引仍是 `cli.py` 里的映射，扩展对照 `KB-Enriched` 用的 `kb_enriched.npz` 只在代码里；(c) 错误诊断单 `diagnose_run_errors` 与事实保留评分取配对是整图单组口径，与计分的按窗口分组口径不同：诊断单的计数不等于评分计数，事实保留评分用的端点映射在个别跨章情形下也可与规则层不同（金标属一章、配到的系统实体只出现在另一章的窗口里时）。
- **验证**：新增的测试先在改动前的代码上确认会失败，再实现到通过（恒等性与不变率两项是对既有行为的回归护栏，改动前后都通过）。旧实现能组装的三种消融，沙箱内每个被改写的文件与新实现逐字节相同。全仓库 762 项测试通过、1 项跳过。

---

## 2026-12-01：完成四项实现审查反馈的修复——窗口归属统一、端点对分母、段级统计与消融裁定

- **背景**：协作者 11-30 按实现审查的反馈改了 `eval/window_scope.py`、`scoring/rule_layer.py`、`analysis/metrics.py`、`scoring/report_tables.py` 后中断，没有日志条目，7 个测试没跟着改。重审四项反馈：问题都属实；第 2 项里“噪声门槛由三轮极差改用标准差”的修法不采纳，留待裁决（见下）。
- **逐项处理**：
  1. **消融裁定（缺 p 值也算显著）**：裁定收成一个函数。两个条件——差值超过锚点轮间极差、段级成对检验显著——缺任何一个的数据都判“无法判定”，不再默认通过；差值方向随裁定报出（升幅不记作“模块有效”）；消融表附裁定依据与各代码含义。同一层里错误诊断单生成失败由静默跳过改为报错并点名轮次。
  2. **统计口径**：段级 Bootstrap 此前只取首轮，与表里的多轮均值对不上；协作者改成“各轮段级计数先平均再算 F1”，点估计仍不是表里的均值（两轮分母不同时，先平均计数与先各算再平均不相等）。改为各轮分别重算 F1 再对轮取均值，出表时核对区间中心与表内均值是同一个数，对不上就不出表。段级分解里假阳性落在哪一段，同样不再读系统自报的 `source_units`。噪声门槛保持三轮极差未动。
  3. **评测范围判据**：所有系统按同一条规则判窗口归属（名称出现在窗口原文），主体已由协作者实现；本次重写了编码旧行为的 7 个测试，并把协议、沙箱入口、验收门禁、README 与分析计划的说明同步过来——段落锚点不再是评分层判定窗口归属的依据，只作为 `Ours-*` 的验收契约与审计留痕。
  4. **关系精确率分母**：改为系统去重端点对数（指标与段级分解已由协作者改）；本次补上报表（主表印系统端点对数，每对平均边数进结构属性栏）、测试，以及分析计划的「口径修订记录」。
- **不采纳的修法与裁决（噪声门槛）**：三轮估不准轮间波动属实，但三轮的标准差同样估不准——模拟 20 万次，由极差和由标准差推出的波动估计，相对误差都在五成上下；并且消融与完整方法同分布时，仅“降幅超过三轮极差”这一条就有约 24%（单轮消融）、14%（三轮消融）的概率成立。**用户 12-01 裁决：门槛保持三轮极差不变**，消融差值按描述性结果报告，段级 p 值注明不含轮间波动、不作为对轮间波动的显著性结论（已写进分析计划与消融表）。另两个方向留作备选：模块消融补到多轮后做轮间层面的比较（3 对 3 轮的精确置换检验最小 p 只能到 0.10，至少 4 对 4 才能低于 0.05）；用同轨全部多轮系统合并估计轮间波动。
- **同类但反馈没提、未改**：(a) 实体匹配的候选生成仍读系统自报的别名、提及与描述；(b) 稳定性实验的基线按段 ID 里的章号切出第 7 章，段 ID 不带章号时静默退回两章全图。
- **验证**：新增与重写的测试先在改动前的代码上确认会失败，再实现到通过；全仓库 731 项测试全部通过（1 项跳过）。

---

## 2026-11-29：清除历史抢救补丁、退役评测分支与兼容壳，收窄至单一终态实现

- **用户决策**：不背历史债务、不做打补丁式实现；三步全部执行，无法直接满足终态门禁的早期单层基线与临时探针直接清理，全部配置与目录规则收窄到最终状态。
- **核心改动**：
  1. **清理一次性抢救脚本、死模块与四条退役评测分支**：删除 `expkit/synth/salvage_draft_v2_to_v3.py`、`expkit/match/goldadapt.py`（及单测）与 `configs/prompts/judge_predicate_map.md`；移除 `qa_gen.py` 的 `--tables` 泄漏兼容管道（及 `qa.gen_unsupported`）、`judge_layer.py` 的 `map-predicates` 分支、`prepare_e4.py` / `stability.py` 的旧 `repeat`/`crossmodel` 中间表分支（及 `models.json` `e4_cross` 角色）、`deriver.py` / `cli_synth.py` 的 Schema v2 `derive` 段级关系派生器。
  2. **扶正单次构建链路并移除 9 个顶层转发壳**：`GraphRAG` / `LightRAG` 运行器改为 `_collect_sidecars()` 配合 `write_run_dir()` 单次原子落盘，废除先写残表再原地改表的 `reproject_workdir()`；`window_scope.project_run_to_window` 彻底改为纯只读（移除向 `run_dir` 写 `window_membership.json` 的开关与旧分节异文硬编码）；`perturb_match` 改为直接调用 `matching` 漏斗而不再伪装成 E1 系统；删除 `experiments/runners/*.py` 顶层 9 个模块兼容壳，统一子包路径。
  3. **收敛 `matrix.yaml` 唯一矩阵真源与严格双轨目录规则**：删除重复的 `configs/stage1-manifest.json` 与 `models.json` 顶层 `d1_matrix`，门禁 `gate/stage1.py` 统一从 `matrix.yaml` 读取；`run_bundle.iter_e1_runs` 与 `experiments/cli.py` 严格只接受双轨分层 `runs/<track>/<System>/<run_id>`；清理无 `_meta.json` 且含原地修补痕迹的 8 轮早期单层试跑及 `.work/` 早期探针，并在 `experiments/AGENTS.md` 写入第 4 条防复发守则。

---

## 2026-11-29：核实并修复协作者审查反馈的 7 项工程与统计问题

- **逐条核实与修复**：
  1. **裁判层缓存属性名崩溃（属实，已修）**：`JudgeLLM` 原仅设 `self._client`，现补齐 `.client` 读写属性并在 `JudgeRuntime.build` 直接注入 `cache_namespace`，修复 `fact_retention` / `judge_layer` / `eval` 默认路径下的 `AttributeError`；
  2. **`eval` 无条件重跑冲掉人工确认（属实，已修）**：`cli_match` 在非 `--replace-all` 下自动继承既有 `confirmed=true/false` 人工裁决与池化增补行；`python -m experiments eval` 在目标轮次已有确认记录时默认直接复用匹配表（新增 `--rematch` 供显式重算）；
  3. **类型错误未进入严格 P/R 分母（部分属实：计数三分桶符合对账设计，但严格 P/R 分母确实漏计 `type_errors`，已修）**：保留 `tp / fp / fn / type_errors` 互斥计数对账，将 `score_entities`、`aggregate_entity_scores` 与 `report_tables` 段级 Bootstrap 的严格 P/R 分母修正为 `|sys|` 与 `|gold|`；
  4. **三元组召回分母少算（属实，已修）**：`score_relations` 改为先在纯金标空间按 `(subj, obj, pred, dir)` 去重锁定恒定 `gold_n`，再对已对齐三元组列表做下标级一对一匹配，修复同端点异方向边与跨章同 `sys_id` 合并吞分母及 `gold_n` 随 `g2s` 漂移问题；
  5. **双草稿角色 JSON 结构化输出配置（部分属实，按通道实况修正）**：DeepSeek API 不支持 `json_schema` 严格模式（会报 400），已为 `draft_a` 与 `match_assist` 补齐原生支持的 `"json_mode": "json_object"` 与 `"thinking": "disabled"`；`draft_b` 走第三方代理 CLI 固定 `--tools "" --max-turns 1`，不宜强开工具式 `--json-schema`，已在 `claude_cli.py` 补上 `structured_output` 兼容兜底；
  6. **`cli_match --embed` 崩溃（属实，已修两处）**：在 `embed.py` 补齐 `embedder_for_role` / `reranker_for_role`，并在 `cli_match.py` 解包 `ec.embed(texts)[0]` 向量列表；
  7. **受控谓词数文档漂移（属实，已修）**：`predicates.json` 实为 81 个单向规范谓词（`relation-types.yml` 含 73 个 `inverse_display_only`），已同步更新 `experiments/README.md`、`docs/experiments/ANALYSIS-PLAN.md`、`RUNBOOK-Stage1-Run.md` 与 `GLOSSARY.md`。

---

## 2026-11-28：根治抽取金标窗口对 `04-knowledge` 的越界依赖与字典序跳页缺陷（方案 A）

- **问题发现**：旧版 `cli_synth windows`（`text_windows.py`）通过读取 `04-knowledge/tables/{segments.jsonl,s2-coverage.csv}` 选取评测窗口，不仅在命令行接口上暴露被测知识库路径招致数据泄漏嫌疑，更因 `s2-coverage.csv` 按字符串字典序排列 `segment_id`（`l102` 排在 `l11` 与 `l21` 前面）导致第 7 章漏掉中间 `Page 172–177` 整整 6 页正文、两章段落阅读顺序颠倒、指向早期分节碎文件而非参评系统读取的整章主文件，且混入 1 段竖排插图倒印 OCR 乱码（`SROTPLUCS`）。
- **彻底修复**：
  1. **纯 `02-sources` 自然页切窗**：重写 `expkit/synth/text_windows.py` 与 `cli_synth windows`，移除 `--tables` 与 `--coverage`，直接从参评系统同源的标准整章文件 `02-sources/02-Markdown/{07_CHP-7,15_CHP-15}.md` 按 `--- [Page N] ---` 自然阅读顺序切出第 7 章前 20 个连续正文页块（`L12–L472`，`p.169–188`）与第 15 章全部 12 个连续正文页块（`L7–L246`，`p.361–372`），客观滤除半标题隔页与图版乱码页，实现与 `04-knowledge` 100% 物理隔离；
  2. **重跑双模型预标注与下游草稿链**：在 32 个连续页块上完整重跑 `draft_a` 与 `draft_b` 穷尽抽取、`diff` 并集审定表与顺读工作台 `review-windows.md`、草稿答案键 `adapted-synth-draft`（776 实体 / 359 关系 / 435 断言）、120 道问答题集 `qa.jsonl`（在 `qa_gen.py` 源头剔除全大写标题冗余别名并确保无据题至少含一方行动主体，实现 `lint-qa` 零告警）及空跑统计报表。

---

## 2026-11-28：面向 ESWA 主投完成实验装置全栈重构与工程止血

- **用户决策**：主投目标选定 **Expert Systems with Applications (ESWA)**；对测评实验部分执行完整的修复与代码架构重构，解决基线/消融配置分散、双轨路径断裂、局部重跑丢数据、缺断点续跑与统计报表断路问题。
- **核心改动**：
  1. **单一声明式矩阵与跨配置门禁（`configs/matrix.yaml` + `configs/ablations.yaml` + `expkit/matrix.py`）**：将 10 个参评条件（含 `SingleShot-Contract` 与 `Ours-2Stage`）、双模型轨（`deepseek` / `glm`）、轮次配额、受控词表契约及行级证据标记收敛至唯一真源，自动与 `models.json`、`stage1-manifest.json` 交叉校验；`gate/stage1.py` 新增 `Stage2-Run` 双轨完备性与同源 `_meta.json` 校验。
  2. **双模型分层路径统一与冻结目录零污染（`expkit/run_bundle.py::iter_e1_runs`）**：统一识别平铺 `runs/<Sys>/<rid>`、单轨子根与双轨总根 `runs/<track>/<Sys>/<rid>`；`cli_match.py` 新增 `track` 列隔离并改为按 `(track, system)` 增量 upsert 更新（修复 `--systems` 局部重跑清空全表的隐患）；`rule_layer` 与 `cli_match` 停止向 `data/runs/` 反向写 `window_membership.json`（改落 `scores/<ver>/e1/window_membership/`）；`fact_retention` / `judge_layer` 遇到空运行目录显式报错而非静默输出空汇总，并修复 `fact_retention` 跨系统全局缓存计数混写问题。
  3. **请求级 SQLite 断点续跑缓存与单步 Debug 开关（`expkit/runtime/cache.py`）**：新增无外部依赖的 `SqliteCallCache` 与透明代理 `CachedClient`（按 `namespace` 严格隔离不同运行轮次，同轮内按递增 `call_seq` 区分重试槽位），默认接入脚本基线、`qa_answer` 与双裁判评分器（`--no-cache` 可关）；补齐 `--limit`、`--limit-chunks`、`--question-ids`、`--dump-prompts` 调试开关。
  4. **运行器职责分层、文档归档至 `docs/experiments/` 与结构化消融裁剪**：`runners/` 拆分为 `baselines/`（抽出 `EntityRelationAssembler` 公共后处理组装器）、`frameworks/`、`ours/`、`qa/`、`e4/` 五个子包，顶层保留 `sys.modules` 透明模块别名兼容全部既有导入；面向人工阅读的 `ANALYSIS-PLAN.md`、`runbooks/`（操作手册与冒烟记录）及 `reviews/`（审查记录）统一迁入 `docs/experiments/`，运行时代理会话规程 `experiments/protocols/` 保留在实验装置原处；`prepare_ours.py` 废除脆弱的中文原句匹配替换，改为按 Markdown 阶段表行号与二级标题结构化裁剪，并在 Skill 顶部与文末双置消融横幅。
  5. **QA 判分修复、ESWA 统计制表与统一总控 CLI（`scoring/report_tables.py` + `experiments/cli.py`）**：修复 `qa.normalize_answer` 未折叠 OCR 硬换行及前导冠词 `the ` 误判，在 `qa_gen.py` 源头折叠换行并自动补无冠词别名，新增 `expkit/qa/qa_lint.py`（含 20 道无据题导出/回写核验表闭环）；新增 `report_tables.py` 正式接通 37 段成对块 Bootstrap CI、McNemar 精确检验、指标族内 Holm 步降校正、M14 消融极差噪声裁定与细粒度错误诊断单 `error_diagnosis.md`。
  6. **六阶段执行闭环补齐与文档分层（`docs/experiments/runbooks/RUNBOOK-Stage2-Gold-and-Eval.md` + `cli_synth apply-audit`）**：升级 `diff_audit` 在 `disputes-<layer>.csv` 保留原表上下文并预填一致字段，新增 `cli_synth apply-audit` 将一致项与人工分歧裁决合表回写以打通 E2 `audit_score.py`；在 `python -m experiments` 补齐六阶段实时状态面板 `status`、框架双轨 `.work/` 自动隔离，以及 `e2-eval` / `e3-index` / `e3-run` / `e3-eval` / `e4-eval` 批处理入口；新增 `docs/experiments/runbooks/RUNBOOK-Stage2-Gold-and-Eval.md` 并按六阶段闭环重写 `experiments/README.md`。

---

## 2026-11-28：更正「glm 无法钉版本」误判（解除 glm 轨假阻断）与通道 thinking 裁定

- **误判来源**：2026-11-27 落地 6.D1 时，Agent 判定 `glm-5.3` 无日期后缀、视为浮动别名，遂在 `models.json` 六个 glm 角色写入 `snapshot_id = "UNPINNED_ALIAS:glm-5.3"`，并让 `check_models(require_pinned_snapshot=True)` 拒绝该前缀——结果是**正式双模型矩阵被自家门禁锁死**。用户澄清：`glm-5.3` 不是别名，而是该提供方的唯一版本代号。**判定标准错误**：门禁当时按"id 长得像不像别名"判断，而不是按"有没有声明"。
- **清理**：
  1. `models.json` 六处 `UNPINNED_ALIAS:glm-5.3` → `"glm-5.3"`；`snapshot_id` 语义恢复为"提供方的版本代号本身"。
  2. `runners/common.py:check_models` 门禁改为只拒**空值或占位标记**（`unpinned/alias/tbd/fill_freeze/placeholder/todo`），并明写"不按 id 形状判断"，防止同类误判复发。
  3. 顺带查出同源错误：`ours_deepseek.model` 被填成版本串 `DeepSeek-V4.1-Flash-1017`，而 DeepSeek 端点 `/v1/models` 只接受 `deepseek-flash` / `deepseek-v4-pro` 两个 id → 该角色按原配置必然请求失败；已改回 `deepseek-flash`，版本仍由 `snapshot_id` 表达。新增不变量测试：deepseek 侧全部角色共用同一 API id。
  4. **通道 thinking 裁定落地**（用户 2026-11-28 裁定）：走 CLI 的参评系统一律保持通道默认（不注入、不禁用），走 API 的一律 `thinking=disabled`。补齐 `graphrag_glm` / `lightrag_glm` / `ours_deepseek` 的 `"thinking": "disabled"`（此前三项缺失，GLM 框架角色实际以默认思考运行，与同轨 CLI 系统不齐）。新增不变量测试覆盖两轨全部参评角色。
  5. 表述同步：`ANALYSIS-PLAN.md`、`README.md`、`runners/RUNBOOK-Stage1-Run.md` 去掉"钉死具体版本快照"的隐含日期要求。
- **不视为缺陷、不作改动的**：GraphRAG / LightRAG 是业界框架，只能走 API（无法包成 CLI）；其与 CLI 系统的通道差异按**结构性差异**在论文中声明，不当作系统对比缺陷，也不因此删轨。`e4_cross` / `match_assist` / `draft_a` 非参评系统，配置不动（`e4_cross` 属 2026-11-27 取消后保留的兼容路径）。
- **遗留（非配置问题）**：本机缺 `GLM_API_KEY`，`graphrag_glm` / `lightrag_glm` 即使门禁通过仍无法本地起跑，补密钥后方可。

---

## 2026-11-28：核实 S6「温度不可设」并修正 run 元数据记号

- **核实结论（`claude -p` 确实无法设置 temperature，且比"无法设置"更彻底）**：
  1. 本机 `claude --version` = 2.1.331，`claude --help` 中 `temperature|top_p|top-k|seed` 零命中 → CLI 无此开关；
  2. Anthropic Messages API 迁移文档 `2026-10-21`「Sampling parameters are removed」：带 `temperature`/`top_p`/`top_k` 的请求**即使为默认值也返回 400**，SDK 与 CLI 已移除这三个参数，缺省按 **`temperature=1.0`** 采样（platform.claude.com/docs/en/api/migration-2026-10-21）；
  3. 第三方 claude_code provider 实现同样注记 "The CLI does not expose a temperature parameter."
- **装置改动**：
  1. `runners/common.py` 删除硬写的 `"temperature": 0.0`，新增 `sampling_record(role_cfg)`：OpenAI 兼容通道记 `0.0`（`llm.py` 确已下发），`claude-cli`/`agy-cli` 记 `null`，`provider` 缺失亦记 `null`；同时落 `temperature_note` 写明依据。语义：`null` = 未下发，实际生效为服务端默认，**不得读作 0.0（贪婪解码）**。
  2. `configs/judges.json` 的 `temperature: 0.0` → `null` + `temperature_note`（两名裁判均走无头 CLI）。
  3. `claude_cli.py` / `agy_cli.py` / `llm.py` 的 docstring 与行内注释改为"CLI 无此开关、不转发"，并载明 API 2026-10-21 的 400 行为。
  4. 测试：`tests/test_exp_runners_common.py` 新增 2 例锁死三态语义，`tests/test_exp_models_cfg.py` 断言改 `is None`；全量 723 passed。
- **论文表述约束**：不得再声称"全系统温度统一设为 0"。正确口径为"基线经 OpenAI 兼容端点固定 `temperature=0`；Ours 与裁判经 CLI 通道，该通道不暴露采样参数（API 侧已移除），实际为服务端默认 1.0"。若要全系统采样一致，只能把 Ours 改回 API 通道或全体放弃温度控制——研究设计选择，非代码问题。

---

## 2026-11-27：落地实验审查第三部分四项议题决策（议题1方案B / 议题2方案A / 议题3方案① / 议题4全局减负整合；议题5、6暂缓）

- **用户裁决**：
  - **议题 1（M2 / 6.D5）采用方案 B**：交付口径保持全书同一性归并，评测配对与实体计分按章窗口分组执行；
  - **议题 2（M8 + M9 + M11）采用方案 A**：E3 下游问答语料、检索索引与题集统一收敛至第 7+15 章，并从独立于被测 `04-knowledge/tables` 的窗口金标生成自然名称题集；
  - **议题 3（M6 + M3）采用方案 ① 轻量方案**：不改外部基线提示词补行级证据，证据质量因果检验严格限定在共享同一行级契约的 `Ours-Full` vs `Ours-2Stage` 消融上（主表外部基线标 `n/a`）；同时在 `fact_retention` 暴露纯结构版主表与含描述完整版上限参照；
  - **议题 4（M14 + M17 + M18 + m1）采用全局减负整合方案**：取消无金标锚点的 `E4/crossmodel` 与只停在中间表的 `E4/repeat`，最终交付物重复稳定性直接复用 E1 `Ours-Full` ×3，省出算力补入核心流程粒度消融 `Ours-2Stage` ×3，并以 `Ours-Full` ×3 极差作单轮模块消融噪声门槛；
  - **议题 5（M12/M19 窗口便利样本与 E2 沙箱加审）、议题 6（M7/M16 人工校准与池化配额规模）**：暂不处理。
- **装置改动**：
  1. **按窗口分组实体配对与微平均聚合（6.D5 / M2）**：`expkit/match/match_table.py` 新增 `infer_gold_chapter` 与 `partition_gold_by_window`；`cli_match.py` 在多章窗口下按章独立投影并一对一竞争裁决（使全书单条 `rome` 可同时在 `ch7` 与 `ch15` 锁定 Tier 1 精确匹配）；`metrics.aggregate_entity_scores`、`scoring/rule_layer.py` 与 `synth/blind_pool.py` 同步按窗口一对一计分后微平均聚合 `tp/fp/fn/type_errors`，严格保持对账恒等式与 6.D2 的 255 端点对分母不变。
  2. **E3 收敛第 7+15 章与独立窗口金标出题（M8 / M9 / M11）**：`expkit/qa/retrieval.py` 为 `--mode book` 与 `--mode kb` 补齐 `--chapters` 过滤；`expkit/qa/qa_gen.py` 新增 `generate_from_window_gold` 主管道（`--gold-dir` + `--windows-dir` + `--chapters 7,15`，保留 `--tables` 兼容）与泛称指代过滤器 `is_specific_named_entity`，使用原书自然实体名消除 `KB` 双语括号词汇特权，将行号精确映射至 `07_CHP-7.md` / `15_CHP-15.md`，在 `gen_multi_hop` 优先选取跨段 2-hop 链（重生 `data/gold/qa/qa.jsonl` 120/120 零缺口，35 道多跳题全数为跨段整合题），并对 20 道无据题执行第 7、15 章全文零同段/相邻段共现核验（附 `human_book_verified: false` 待 `Stage2-Gold` 终审）。
  3. **事实保留纯结构版 vs 完整版双跑与证据归因边界（M3 / M6）**：`scoring/fact_retention.py` 新增 `score_fact_retention_dual` 与 `--context-mode {full,structure-only,both}` 及 `by_statement_kind` 拆分，通过 `_verdict_cache` 对无描述系统实现 100% 零额外调用复用；`ANALYSIS-PLAN.md` 与 `README.md` 写明证据支持因果归因边界。
  4. **稳定性与消融全局减负整合（M14 / M17 / M18 / m1）**：`scoring/stability.py` 改为按显式表头列名取键（缺列抛 `ValueError`，m1）、双空集合 `jaccard` 返回 `None`（M18）、新增最终交付物轮间稳定性 `deliverable_stability`（`--deliverable-runs`）与两章基线自动切第 7 章 `chapter_book_subgraph`（同步接入 `perturb_match.py`）；`runners/prepare_e4.py` 默认仅生成 6 个 `perturb` 隔离沙箱（保留 `--include-legacy-groups` 兼容）；`configs/stage1-manifest.json`、`expkit/gate/stage1.py` 与 `tests/test_exp_stage1.py` 增列 `"Ours-2Stage": 3` 并精简 E4 期待项。

---

## 2026-11-27：解决实验审查第二部分 9 项确定性优化与装置缺陷（M4 / M5 / M7代码层 / M10 / M13+M21 / M15 / M16代码层 / M20 / BookRAG索引去重）

- **背景问题**：在对 `experiments/reviews/2026-11-26-experiment-design-review.md` 的 M1–M21 开展全栈排查后，按用户指示先行落地全部无需研究路线取舍的确定性指标修正与装置硬伤修复：
  1. **M13 + M21（分节稿与整章稿软连字符/异文归一化 + 非空窗口外补集 + 跨界规则敏感性）**：查明整章文件含 `\u00ad` 软连字符断词与版次拼写异文（`Prà`/`Prato della Valle`）且 `s2-coverage.csv` 呈词典序排列，导致原 `window_scope.load_window_context` 锚定失败、`outside_norm_text` 实测恒为空。修改 `expkit/eval/window_scope.py`：统一清除 `\u00ad\s*`、`[Page N]` 与版次异文（317 条合成草稿引文在整章输入中 100% 可达，新增 `verify_window_quotes_reachable`），按句/段补集精确提取非空窗口外文本（第 7 章 >4 万字符），显式化 `straddle_policy ∈ {grounded, strict_in, inclusive}` 并在 `window_membership.json` 与 `rule_layer.json` 输出三种规则敏感性。
  2. **M4 + M5（事实保留评分正交分解与确定性相关性选边）**：`scoring/fact_retention.py` 与 `configs/prompts/judge_fact_retention.md` 新增 `fact_present` 判定，将认识论指标拆分为 `marked_fact_retention_rate`（带标记事实保留率）与 `conditional_epistemic_fidelity_rate`（已触达子集上的条件未扭曲率，不再将漏抽沉默混作扭曲）；`build_statement_subgraph_context` 改为两端直连边 100% 保底不截断、单端关联边按原句实词重叠 + SHA-256 确定性排序（消除 CSV 文件顺序与规模惩罚，且不借受控词表防偏见），记录 8/12/24 上限不变率。
  3. **M10（闭卷问答独立提示词与拒答/错答拆分）**：新增 `configs/prompts/qa_answer_closed.md` 并在 `runners/qa_answer.py` 为 `ClosedBook` 独立挂载（移除“只依资料作答、无资料答书中无据”指令，并在 `run.json` 留痕 `prompt_template` 与哈希）；`scoring/qa_rule.py` 在有据题上显式拆分 `correct`、`refusal` 与 `wrong_answer`。
  4. **M15（开放抽取段级成对块重采样 Bootstrap）**：`expkit/analysis/stats.py` 新增 `cluster_bootstrap_counts` 与 `paired_cluster_bootstrap`（在 37 个窗口段上成对重采样保留系统侧可变假阳性波动与双侧检验 p 值），明确警示封闭集 `bootstrap_metric_ci` 不得用于开放抽取。
  5. **M7（代码层缺陷修复）**：`expkit/synth/calibration_set.py` 默认纳入 `fact_retention`、兼容双参 `spans.make_resolver` 填充真实原文（`cli_synth.py` 默认接线仓库根 resolver），并消除 `multi_hop_correctness` 全量 `actual_output == gold_answer` 自评恒对缺陷；`scoring/judge_layer.py` 的 `--mode e1` 改为同跑全部指定裁判并输出 `evidence-support-by-judge.csv` 与 `evidence-disputes.csv`，E3 与事实保留评分均新增 `by_judge` 分裁判独立汇总与 `--resolved-disputes` 分歧人工裁决回填入口。
  6. **M16（单盲池化跨系统漏配 bug）**：修复 `expkit/synth/blind_pool.py::apply_blind_pool` 仅向抽中样本的 `contributors` 补写 `entity_matches.csv` 的缺陷，改为自动扫描同批全部参评系统轮次，按一对一约束同步传播新增池化实体的精确名称配对并统计 `propagated_rescues_by_system`。
  7. **`BookRAG` 整章/分节双重索引修复**：`expkit/qa/retrieval.py` 新增 `select_canonical_markdown_files`，当整章主文件 `<NN>_CHP-<N>.md` 存在时自动跳过同章 `_intro` / `_sec_*` / `_visual-transcription` 分节副本。
  8. **M20（可复现元数据、全角色冻结清单与显式 CNY 币种）**：`runners/common.py::write_run_meta` 新增 `git_commit`、`cli`、`cost_currency: "CNY"`，五套基线运行器统一落盘 `_meta.json`（两框架附记 `framework_version`）；`cost.py` 及全部客户端/框架成本行显式写入 `"currency": "CNY"` 与 `cny` 字段（保留 `usd` 兼容）；`configs/models.json` `fill_at_freeze` 补齐全部 22 个角色。

---

## 2026-11-27：落地实验设计审查三项阻断性问题修复（B1 对照策略 / B2+M1 关系口径 / B3 边界案例台账）

- **背景问题**：依据协作者审查反馈 `experiments/reviews/2026-11-26-experiment-design-review.md` 的 B1–B3 及 6.D1–D3 定案，对实验设置、运行器、评分器、门禁与权威文档完成跑批前装置级修复（不触发真实系统跑批，既有 `Stage1` 开发期产物保持不动）：
  1. **B1（6.D1 模型规格与交互形态混绑）**：`configs/models.json` 新增 `d1_matrix` 双阶段分层矩阵与 GLM/DeepSeek 两侧角色（`onestep_glm` / `twostage_glm` / `graphrag_glm` / `lightrag_glm` / `ours_deepseek`），为全部参评角色补入 `model_track` 与 `snapshot_id`，并在 `runners/common.py` 新增 `require_pinned_snapshot` 正式跑批快照守卫与 `_meta.json` 运行元数据落盘；新增同契约单发基线 `runners/singleshot_contract.py`（配 `configs/prompts/singleshot_contract.md`，完整注入九类语境边界与 v12 81 个规范谓词，严格命名为 `SingleShot-Contract` 以闭合多轮代理交互与契约不对称缺口）；现有四基线运行器全部支持 `--role`、`--chapters` 与 `--require-pinned-snapshot`；`runners/prepare_ours.py` 与 `protocols/agent-runs.md` 新增同代理交互形态的 `Ours-2Stage` 两阶段粒度消融。
  2. **B2 + M1（6.D2 关系词表契约不公与未对齐端点混入分母）**：重构 `expkit/analysis/metrics.py::score_relations`、`scoring/rule_layer.py` 与 `expkit/analysis/reportgen.py::render_e1_relations`（评分时自动同步输出四部分表格 `relations_d2.md`）——①前置单列金标关系与去重端点对的两端匹配率（`endpoint_alignment`）；②主表采用谓词无关无向端点对 P/R/F1（`endpoint_pair`，合成草稿 258 条金标去重为 255 对，P 与 R 分列，并报两端已对齐条件召回）；③三元组 `strict`/`lenient`（含两端已对齐条件分母版 `aligned_triplet`）仅对接受词表契约的系统（`Twostage`、`SingleShot-Contract`、`Ours-*`）计分，未使用受控词表系统（`Onestep`、`GraphRAG`、`LightRAG`）显式置 `None` 并渲染 `n/a（未使用受控词表）`（严禁写 `0.00`）；④新增结构有效性属性栏 `structural_validity`（词表覆盖率、谓词写法数、复用率、字面 `unmapped` 占比，只解释不计分）与附录误差二分归因 `error_attribution`；`judge_layer --mode map-predicates` 退出正式评分流程。
  3. **B3（6.D3 实体边界错误退出比较指标位、改走案例台账 + E2 占比）**：在既有移除 `classify_entity_errors` 伪统计的基础上，新增 `expkit/audit/boundary_cases.py`（支持从 143 个 S3 `reconcile_s3_*.py` 机械抽取 10 列边界案例草表，并按 `protocols/e1-boundary-case-study.md` §4/§7 强校验 ≥40 例、T1–T6 各 ≥3 例、段级出处 100% 齐全、`rival_reading`/`falsifier` 非空、`artifact` 路径存在及论文文本无“边界优于基线”越界措辞）；`scoring/audit_score.py` 的实体层新增 `boundary_merge_error` 与 `boundary_split_error` 描述性占比（附 Wilson 95% CI 与分层母体加权估计）；权威规格书、ANALYSIS-PLAN、README、RUNBOOK 与 GLOSSARY 全量同步。

---

## 2026-11-27：统一实验装置的用词

- **背景问题**：对照现行文档的实际用法做了一次命名审查，按用户裁决统一。此前有四处说法不统一或容易读错：评分的两轨用任意字母 `Track A` / `Track B` 命名；“金标”一词兼指抽取的评分依据和问答的题集，“金标草稿审定链”“E4 的金标侧”还把它用在不是金标的东西上；评分前的实体匹配在文档里时叫“对齐”时叫“匹配”，与 S3 的身份对齐撞名；另有几组同义词并存。
- **用户裁决**：`Track A/B` 改平常话；金标区分抽取与问答两种，术语由我方拟定；冒烟记录不改；`Ours-NoContext` 暂不动；其余建议统一更改。
- **改动**：①`Track A` 改称图结构评分，`Track B` 改称事实保留评分（规格 2026-11-24 是定稿文档，保留旧称；`fact_retention.py` 模块说明注明“规格里称 Track B”）。②金标分**抽取金标**（E1 用，有审定金标 `adjudicated` 和池化金标 `pooled` 两种状态）与**问答金标**（E3 用的题集与参考答案），泛指两种时仍说金标。随之改正三处误用：“草稿审定链”“金标草稿审定链”“合成草稿审定链”统一为“草稿审定链”；E4 扰动匹配里的“金标侧”改为“基线侧”；“金标标注 Schema v3”并入已有的“窗口标注 Schema v3”。`adjudicated` 的中文名统一为“审定金标”，此前“正式金标”“事前金标”并存。③评测里的“实体对齐”“对齐命令”“对齐产物”“端点对齐”统一为“实体匹配”“匹配命令”“匹配表”，“对齐”只留给 S3 的身份对齐。④严格评分的放宽一级统一叫“宽松”，实体那级括注“免类型”，去掉“松弛”和中文句里的“Relaxed”。⑤“认识论保真度”统一为“认识论保真率”，“赛后单盲补漏”写全为“单盲池化补漏”，“被评系统”统一为“参评系统”。⑥README 里“建成 KB 审计”改为“建成知识库的审计”，`KB` 只作 E3 的条件名。术语表同步：登记两个金标术语和“实体匹配”，删去四个由系统名直接组成的基线角色名，给 `KB`、`GraphRAG`、`LightRAG` 和“金标”“实体匹配”写了避免使用的说法。
- **范围**：README、ANALYSIS-PLAN、两份协议（`agent-runs.md`、`e1-entity-boundary-decomposition.md`）、两份手册，以及代码说明、命令描述、两份提示词和测试说明里的同一些词，共 27 个文件 118 处，每条替换都要求原句在文件里恰好出现一次，全部对上才落盘。没动的：冒烟记录、往期计划与规格、评审文档和 11-25 的新旧代号对照表，都是当时的写法；代码和提示词里其余“金标”字样，它们都出现在只处理抽取金标的地方，逐处加前缀没有收益。
- **口径变化**：无，只改说法。两份提示词里改的只是称呼（“实体匹配助手”“事实保留评分”“认识论保真率”“参评系统”），判定规则没有动。
- **验证**：装置测试 369 通过、1 跳过；仓库审计 5 条，与改动前逐字节相同；现行文档里的旧用词逐项查零。
- **未做**：`Ours-NoContext` 名不副实（去掉的是“按语境辨认边界”的规则，语境还在），按用户指示暂不动；冒烟记录里的退役代号按用户指示不改。

---

## 2026-11-27：抽取基线 `Oneshot` 改名 `Onestep`

- **背景问题**：脚本基线 `Oneshot` 想说的是“整章文本一次发给模型，直接抽出实体与关系”，但在大模型语境里 one-shot 通常指“提示里给一个例子”，容易读错。用户提出 `onestep` 和 `joint-extract` 两个候选，定用 `Onestep`：`GraphRAG`、`LightRAG` 也是一次提示同时抽实体和关系，“联合抽取”不是这条基线独有的特征；`Onestep` 点出的是它真正的区别，并与 `Twostage` 形成一次对两次的对照。它的环境变量本来就叫 `ONESTEP_DEEPSEEK_API_KEY`，改名后系统名与环境变量一致，本机 `.env` 不用动。
- **改动**：系统名（运行目录名与 `cost.jsonl` 的 `system` 字段）、阶段标签（`cost.jsonl` 的 `stage` 字段，含重试行 `onestep-retry`）、模型角色名 `onestep_main`、运行器 `runners/onestep.py`、提示词 `prompts/onestep.md`、测试 `tests/test_exp_onestep.py`，以及 README、ANALYSIS-PLAN、两份协议、真跑手册和根目录 `GLOSSARY.md` 里的写法。已冻结的三轮运行数据只改目录名和 `cost.jsonl` 的两个标签字段，其余 12 个文件与改名前逐字节相同；改之前整份备份在仓库外。匹配表和规则层评分用空跑手册的两条命令重算，不手改。
- **口径变化**：无。匹配表三份文件与改名前只差系统名；规则层评分里原有取值逐项比对全部不变，`cost/stages` 下的阶段键随标签改名，另多出每轮 6 个 `window_scope` 丢弃原因字段——旧评分算于这些字段进代码之前。
- **验证**：装置测试 369 通过、1 跳过，与改名前相同；仓库审计 5 条，与改名前逐字节相同；改名后的运行器可以导入，命令行入口正常。
- **未做**：`Twostage` 没动，与 `Onestep` 一个 step 一个 stage，不完全对仗。冒烟记录、往期计划和 11-25 的新旧代号对照表里的 `Oneshot` 是当时的写法，保留。

---

## 2026-11-27：读匹配表收成一处，某一轮没有已确认配对即拒评

- **背景问题**：实体对齐命令把配对写进金标目录的 `entity_matches.csv`，按系统与轮次逐轮隔离；读这张表的有规则层、Track B、单盲池化三处，各写一份“哪些行算这一轮的”，判定条件互不相同，防线只在规则层有、而且不全。用四基线八轮的真实数据配替身裁判实跑：匹配表的轮次编号对不上、整表没有一行确认、只有表头这三种情形下，Track B 与单盲池化都照常出数；某一轮有行但零确认时三个入口都照常出数，该轮的指标整轮为 0，唯一的痕迹是 Track B 汇总里 `auto_zero_statements` 等于总数。这种输入会出现——对齐命令无条件覆盖匹配表，带 `--systems` 只写子集，给新系统单独生成匹配表之后，其余系统再评分就是全 0。
- **用户裁决**（架构走查卡片二的核对结论）：需要调整，但只做必要的部分——把“取某一轮的已确认配对”收成一处供三个入口调用，规则定为“这一轮有实体，却没有一条已确认配对落进它的窗口子图，就拒评并点名轮次”；不新建编排模块让五个入口共用一副骨架（第 1 项落地后各入口只剩目录遍历，而且单盲池化按设计只取首轮、对齐命令产出匹配表而不消费它）。
- **改动**：新增 `expkit/match/match_table.py`，对外只有 `confirmed_pairs_for_run`——给匹配表的行、轮次、这一轮评测范围内的系统实体（可选金标实体），返回这一轮已确认且落进评测范围的配对，取不到即抛 `ValueError` 并按情形指路（缺行→先运行对齐命令；有行未确认→先完成人工确认，或空跑时加 `--auto-confirm`；已确认却落不进来→核对匹配表、金标与评分是否同一轮目录、同一窗口口径）。规则层、Track B、单盲池化三处各自那份选取代码删除，都改走它。不分轮次的早期单轮夹具表（没有 `system` / `run_id` 的值）照旧整表适用。
- **口径变化**（都是装置缺陷修复级别）：①Track B 与单盲池化：某一轮没有已确认配对落进评测范围即拒评，Track B 在构造裁判之前就停下，不产生调用。②规则层补齐三种此前静默算 0 的情形——某一轮有行但零确认、只有表头的空表、元数据列着这一轮而表里没有它的行。③规则层不再读 `entity_matches_meta.json`：此前元数据里列了某一轮，该轮没有配对也能放行，现在一律按同一条规则拒评。④带轮次列的匹配表里，`system` 或 `run_id` 留空的行不再被单盲池化当成对所有轮次都有效。
- **验证**：装置测试 370 项通过、1 项跳过（原 359 项，新增 11 项：共用模块 8 项，三个命令入口各 1 项）；共用模块做过变异检查，五个关键条件逐个改坏，各有用例变红。真实数据上四基线八轮，规则层评分、Track B（替身裁判）、单盲池化在健康匹配表上的 8 个产物文件、约 54 万字节，改动前后逐字节相同。五种坏匹配表乘三个入口共 15 格：改动前 13 格照常出数，改动后剩 2 格，都是单盲池化在“只坏了某一系统第 2 轮”时的情形——它按设计只读每个系统的首轮，坏的那一轮本来就不读。现有测试动了两处夹具：`test_grounded_refine` 直接调 `score_run` 时匹配表为空，补了一个有已确认配对的真实实体，断言未改；另一处手拼的 `gold` 字典删去已经不存在的 `matched_runs` 键。
- **未做**：收口清单仍未把 Track B 产物列为必备（是否连同谓词映射表、E2 评分产物一起列，待定）；对齐命令无条件覆盖匹配表、`--systems` 只写子集的问题仍在，变化是它留下的残局现在会被评分入口拦下；单盲池化只取首轮（设计如此，未动）。

---

## 2026-11-27：run 目录的读取收成一处（新增运行产物模块），验收与评分共用同一份事实

- **背景问题**：一轮运行的产物放在一个 run 目录里，共十个契约文件。此前“目录里有哪些文件、每张表有哪些列、哪些对象算外部、外部对象有没有快照背书、书内对象有没有段落锚点”这些事没有唯一的归属：读取方有九处（窗口投影、验收、规则层评分、Track B、裁判层的证据支持率与谓词映射、实体对齐、单盲池化、E4 评分与扰动配对）各写一份，写入方有三处各抄一遍表头，“什么算外部”这条规则写了三遍。后果是同一道防线有的入口有、有的入口没有：规则层遇到限定表重复键会报错，Track B 却取后一行；实体对齐、单盲池化、谓词映射不带窗口目录时读的是原始表，外部扩展对象也在内（单盲池化的命令说明却写着“自动排除 external”）；收口检查对 `Ours-*` 目录只按普通口径校验，缺旁路表的轮次能过门禁、到评分才被拒；目录里没有 `entities.csv`、限定表有重复键这类问题，各入口的处理也互不相同。
- **用户裁决**（架构走查后分三轮确认，共二十四个决定）：新增一个模块独占“打开 run 目录”；范围取“读取收口 + 规则合一 + 写方引用同一份列清单”；E4 的六个扰动轮与 E1 同契约、一并归它，E4 的四张集合表与 E3 作答目录不收；模块只认 run 目录本身，不懂金标与窗口；连带统一五处口径（见下条）；`window_membership.json` 的写入、两个框架运行器的写盘逻辑、测试夹具的集中、给代理会话看的协议文本这次都不动；不另写实施计划文档，不并行设计接口。
- **改动**：新增 `expkit/run_bundle.py`，对外只有两个动作——`is_run_dir`（目录里有 `entities.csv` 才算一轮）与 `load_run_bundle`（打开一轮，返回运行产物；严格模式下产物残缺即报错并点名文件，宽松模式只给校验面用、把问题收齐）。文件名、列清单和三条规则（什么算外部、快照是否背书、书内对象有没有段级溯源）只在它里面定义。九处读取方与三处写入方全部改走它，各自那份读取代码与表头字面量删除；`window_scope` 与 `runpack` 的对外函数签名不变。术语同时定下：**轮次**（一个参评系统在冻结输入上的一次执行）、**run 目录**（存放一轮产物的地方；不再说“运行目录”，它指代理执行时的工作目录）、**运行产物**（一轮落在自己 run 目录里的全部契约文件）。
- **口径变化**（都是装置缺陷修复级别）：①不带窗口目录时，实体对齐、单盲池化、谓词映射与规则层同一口径，只留书内对象；②限定表重复键统一报错并点名（Track B 此前取后一行）；③收口检查对 `Ours-*` 目录自动按严格口径校验，评分侧的拒评范围不扩大；④没有 `entities.csv` 的目录不算一轮，是一轮但缺 `relations.csv`、文件读不动就报错并点名文件；⑤同名却缺契约必备列的文件不算契约文件（E4 基线轮里有一张 E4 自己的 `mentions.csv`，键是 `name`），忽略并记录，校验面报“不是契约文件”。
- **两处需要知道的边界**：①“不算一轮”时跳过还是报错，仍由各入口自己决定——规则层认定系统目录下的每个子目录都是一轮，照旧报错（有测试断言这一点）；枚举目录的其余入口照旧跳过。②裁判层给证据支持率评分时，目录里有证据表却缺 `relations.csv` 的情形此前按“无可评关系”继续，现在按产物残缺报错。
- **验证**：装置测试 359 项通过、1 项跳过（原 331 项，新增 29 项）；全仓库测试 675 项通过、1 项跳过。现有测试只动了 `tests/test_exp_stage1.py` 的夹具——`Ours-*` 目录原先只有三个核心文件，过不了严格口径，改为经正式写方写出齐全的一轮，断言未改，另加一条“缺旁路表的 `Ours-*` 轮次过不了收口检查”。真实数据上，四基线八轮改动前后用同样四条命令各跑一遍：窗口对齐表、规则层评分、不带窗口的对齐表、单盲池化共 20 个文件、约 212 万字节，逐字节相同。验证过程中有一次操作失误：一条变异检查在拦截被临时拿掉后走到了真实裁判的评分环节（`claude -p`，`glm-5.4`，一份短提示词），约三分半后中止、无产出，是否产生计费无法从本地确认；该用例随后加了“一碰即断的裁判替身”，不会再走到真实模型。
- **未做**：`window_membership.json` 仍写进 `runs/` 目录且没有代码读取；Track B 的命令入口缺“匹配表全未确认即报错”的防线；“评哪些轮”仍散在各入口（单盲池化只取首轮）；成本台账与草稿断点日志两项走查候选未动。

---

## 2026-11-26：关系描述纳入书内限定、双重证据归书内、四处过头话改实

- **用户裁决**（针对评审清单里的小缺口，原话“14 项：补、15 项：是、16 项：改、13 项：暂不改、.claude：忽略本地设置文件、旧沙箱：删除”）：第 14 项补规则、第 15 项双重证据记书内、第 16 项改写过头话、第 13 项引出的设计问题（校验码只覆盖引文）暂不改；本机 `.claude` 设置文件由主仓库审计忽略（系统侧改动与用户原话记 `06-runtime/governance/CHANGELOG.md` 同日条目）；`experiments/.work/ours` 下 4 个 11-19 旧沙箱删除。用户同时确立通用做法：当前实现发生变化时，不必保留旧产物。
- **改动**：①关系描述与实体描述一样只写两章书内陈述——关系描述同样进入 Track B 的邻域上下文，此前规则只管实体描述；协议、沙箱入口、2026-11-24 规格 §4 同步。②书内与外部证据同时支持一条关系时记 `origin=book`，外部证据以 `prov_ids` 附在该行、在来源快照里以该关系为登记对象——若记成外部，这条关系会被排除出书内评分而少算；同三处同步。③四处过头话改实：“与基线 100% 相同原书信息源”改为“在同一份冻结原书输入上比较，S3 的外部身份核对属方法本身、另行披露”；“保证事后离线 100% 可复现核查”改为“供事后人工复核，不承诺离线复现”；“KB 与原书检索 100% 同源”改为“事实只取原书来源”；“外部证据由快照独立核验”改为“不进入书内证据指标，留供事后人工复核”。新增三项文字契约测试守住 ①–③。
- **沙箱里的规则副本与“唯一 Skill 根”检查**：`experiments/.work/ours/{S-ContextRules,S-Full,S-NoEvidence,S-S3}/r1-20261119` 各 53 个生成文件、`work/` 为空，删除后检查在本机通过；但新沙箱生成后会再次触发，因为沙箱要把规则快照复制进仓库目录。用户随后裁决“让扫描器跳过 .work”：`scripts/skill_registry.py` 检查“唯一 Skill 根”时跳过 `.work` 工作目录（系统侧记录见 `06-runtime/governance/CHANGELOG.md` 同日条目）。
- **验证**：实验装置测试 331 项（0 失败、1 跳过）；全仓库测试 651 项全部通过（1 跳过）——本机此前常驻的失败清零。另在 `experiments/.work` 下临时放置一份含 8 个 `SKILL.md` 的规则副本（模拟生成的沙箱），升级链审计四项检查与全仓库测试仍全部通过，测后已删除。
- **旧产物清理**（用户裁决“提交并清理掉旧产物”，依“当前实现发生变化时，不必保留旧产物”）：删除 `experiments/data/runs/Twostage/_legacy-pre-v12-r1-20261121`（旧提示词下的一轮运行）、`experiments/data/runs/Twostage/_pilot-3000chars-20261121`（3000 字符窗口的试跑）、`experiments/.work/legacy-adapted-pre-v3`（Schema v3 之前的适配草稿）、`experiments/.work/walkthrough`（11-22 走通流程用的临时脚本与旧评分、旧副本）。四处都不入库，合计约 4.7 MB、150 个文件，均为生成物，没有人工裁决；规格 2026-10-30 §13 里 2026-11-21 的决策记录按历史保留。`runs/` 现只剩现行口径的 8 轮；`experiments/.work/pilot_v2` 是付费试点数据，未动。

---

## 2026-11-26：外部来源快照的校验码改为门禁实查，两条存量失败测试修正

- **背景问题**：协议规定 `external_provenance.jsonl` 每行的 `sha256` 为 `excerpt_quote` 的 UTF-8 哈希，但验收门禁只查其余六个必填键、不查这个字段，占位值也能通过（装置自己的测试样例就写着 `abc123`、`h`）。
- **判断**：属代码实现问题——设计已经规定，门禁没有落实；不是设计问题。设计本身另有一处可议：校验码只覆盖引文、不覆盖抓取到的原页面，因此只能说明“引文没被改动”，不能说明“页面确实这样写”；是否调整当时留给用户裁决（裁决见上一节：暂不改）。
- **改动**：`runpack.validate` 把 `sha256` 列为必填键并逐行核对它与引文是否对得上，严格与非严格口径都查；引文带不带首尾空白两种取法都认（代理常对去掉首尾空白的引文取哈希）。协议与沙箱入口写出确切公式 `hashlib.sha256(excerpt_quote.encode('utf-8')).hexdigest()`。两份测试样例里的占位哈希换成真实哈希，新增四项回归测试（错误哈希被拦、缺哈希被拦、首尾空白两种写法都放行、协议与沙箱入口给出公式）。
- **顺带修正两条存量失败测试**（都是测试自身的问题，被测代码无误）：`test_audit_relation_consistency` 仍按词表升级前的规矩断言 `commissioner_of` 可存储，改为 v12 的单向存储契约（只存 `commissioned_by`，`commissioner_of` 仅为展示用的反向名）；`test_build_cards_preview` 的 CRLF 样例在 CRLF 检出（如 Windows 的 `autocrlf`）下被测试自己写成 `\r\r\n`，改为先归一化再转换。全仓库失败由 4 个降到 2 个。
- **剩余两个失败当时待用户裁决**（都是规则与现行做法的冲突，不是代码错误；处理见上一节）：本机被全局忽略的 `.claude/settings.local.json` 触发主仓库的“不得有重复客户端入口”检查；沙箱里复制的规则快照（`experiments/.work/ours/*/.agents/skills/`）触发“唯一 Skill 根”检查。

---

## 2026-11-26：“无证据”消融写明只免行级证据，缺段落锚点的产物改为拒评

- **背景问题**：“无证据”消融（去掉“每条正式关系必须引用原文证据”这条纪律的那个参评条件）的说明只写了“不绑定证据”，没有区分两样东西：段落锚点（每条关系记着出自哪一段）和行级证据（精确到行号的引文）。执行的代理若理解成两样都不填，评分时这一轮的关系会被全部丢掉——验收门禁会拒绝，但跳过门禁直接评分就是静默的 0，看起来像“去掉证据纪律后关系全丢了”。两样东西的职责不同：段落锚点是评分层判断一条关系是否落在评测范围内的依据，四个基线有对应的分块溯源；行级证据才是这条消融要检验的纪律。
- **用户裁决**：段落锚点照常保留，只免掉行级证据；保留段落锚点不属于给消融条件放水。
- **改动**：消融定义、沙箱入口、`ABLATION.md`、协议四处统一写明边界；验收门禁新增“书内实体也必须有段落锚点”（此前只查书内关系），与评分层口径一致；评分层的窗口投影遇到缺段落锚点的 `Ours-*` 产物直接报错拒评（所有经过窗口投影的评分入口都受保护），并把被丢弃的书内关系按原因计数写进 `window_membership.json` 与 `rule_layer.json`。
- **验证**：新增测试 7 项，缺段落锚点的样例在验收与评分两处都被拦下；四个基线八轮的配对表逐字节不变，评分除新增的三个丢弃计数外与改动前相同。`Ours-*` 尚未运行，没有数字受影响。

---

## 2026-11-26：稳定性实验的三处断点（收尾检查认不出轮次目录、脚注扰动没有改动、扰动配对表无从生成）

- **背景问题**：三处都还没造成错误数字，因为稳定性实验还没跑，但照原样去跑会出问题。①阶段收尾的完备性检查找稳定性实验各轮目录用的是不带日期的名字，而组装沙箱的脚本按协议生成带日期的名字，两边对不上，实验跑完也宣布不了收口。②“脚注扰动”只认 `[1]` 这种脚注标记，冻结第 7 章的脚注引用却是句末的裸数字，改完和原文一模一样，两轮等于原样重跑。③扰动对比要先给扰动前后的实体配对，评分命令只读现成的配对表，此前没有任何命令能生成它。
- **改动**：①收尾检查对各轮目录按轮次前缀认领。②脚注标记规则改为识别原书写法（词尾、句末标点、引号、逗号后的裸数字），并排除三种形似的东西：行首的 OCR 页码（`i78`、`I88`）、千分位（`30,000`）、缩写加编号（`MS. B.344`）；挪动时只挪标记，落点会粘连数字或与别的标记并成一个的不挪，每段挪完再核对一次，不满足就整段不动；组装沙箱前先核对六种扰动都确实改了文本，空操作即中止且不留半成品。③新增 `python -m experiments.expkit.stability.perturb_match`，以基线轮实体为金标侧、各扰动变体为系统侧，离线跑与 E1 同一套实体对齐；每个变体落一张配对表和一张歧义队列，另有汇总；评分命令的两个扰动参数改为必须同给，缺配对表的变体在报错输出里点名。配对口径：离线下只有名称或别名精确一致的配对自动确认，其余保留但不确认、不进分子，保留配对数与未确认数随结果报出；已有配对表默认不覆盖。
- **验证**：新增测试 11 项。冻结第 7 章上脚注引用识别出 141 处（改前 0 处），两个变体分别改动 88 段中的 33 段和 34 段，去掉标记后与原文逐字相同、标记清单不变、结果确定；用故意失效的扰动运行组装脚本，脚本在拷贝任何沙箱之前中止。配对命令在样例上只确认名称逐字一致的那一对，名称少了名的实体留进歧义队列，接上评分后匹配比例正是 1/3；真实命令行上配对命令、评分命令与带日期目录的收尾检查都正常。稳定性实验的沙箱尚未生成过，无需重建。

---

## 2026-11-26：Track B 认识论保真度的“无标记”取值改为 `stated`（此前把普通陈述句都算成带标记）

- **背景问题**：`fact_retention.is_marked_epistemic` 用 `modality != "factual"` 判断断言带不带认识论标记，裁判说明也写“普通肯定事实即 modality 为 factual”；但字段规范与金标的默认值是 stated，factual 不在取值表里。结果普通陈述句全被当成带标记：金标草稿 317 条断言里 300 条是普通陈述句，全部进入认识论保真度的分母；裁判若对它们回答 null（不适用），代码记成“未保留”。用替身裁判实测，系统语气全部保住时该指标会报 0.054 到 1.000 之间的某个数（取决于裁判怎么读普通句），而不是定义里的“带标记子集上的保留率”。Track B 此前没有跑过，没有数字被污染。
- **改动**：`experiments/scoring/fact_retention.py` 把无标记取值定为 stated（factual 是早期夹具的写法，同样视为无标记），缺列或空值按 stated 处理，呈现给裁判的缺省值同步改为 stated；`configs/prompts/judge_fact_retention.md` 的两处判定条件改为 stated。新增回归测试 3 项（`tests/test_exp_fact_retention.py`）。
- **验证**：真实金标草稿上带标记 17 条、普通 300 条，无误判；替身裁判的两种行为下参与计算的都是 17 条、保真率 1.000（改动前为 317 条，保真率 0.054 或 1.000）。

---

## 2026-11-26：E2 审计抽样表按 v12 知识表整表重抽（不在旧行上同步字段）

- **背景问题**：2026-11-24 词表升级到 v12 时，审计表的关系层被原地同步字段，`_meta.json` 的分层母体计数没有同步——记录的是旧词表下的 130 个分组，现行表是 119 个，300 行样本里 26 行所在的 5 个分组在计数表里不存在。新写的 E2 评分器 `audit_score.py` 遇到这种行会悄悄剔除后照常出加权估计（只有 274 行进入）。重抽时还查出实体层裁决列有三套不一致的口径：`configs/layers.json` 留着旧设计遗留的 `gold_entity`，`configs/preannotate.json` 用的是 `merge_target`，入库的审计表是手工改出的第三种（缺 `corrected_type`）。
- **用户裁决**：方法或代码变动后不在数据产物上打补丁，删旧产物、用生成命令重跑。
- **改动**：①删除五张审计表与 `_meta.json`，用 `expkit.audit.sheets.build_sheets`（seed 20261030，层规格取 `configs/layers.json`）从现行 `04-knowledge/tables/` 整表重抽；②`configs/layers.json` 实体层的 `gold_entity` 改为 `merge_target`，使生成器写出的裁决列与 `preannotate.json` 的字段集一致，改后再重抽一次；③`audit_score.py` 加防线——审计表里有行所属的层在 `_meta.json` 的 `strata_population` 里没有计数时直接报错，不论该行是否已裁定；④新增回归测试 `tests/test_exp_audit_score_guard.py`（3 项）与 `tests/test_exp_audit_configs.py`（2 项：生成器裁决列等于预标注字段、入库审计表等于生成器配置的产物）。
- **结果**：实体、断言、对齐决定、字段四层抽出的行与此前逐行且顺序相同；关系层换样（300 行中保留 88 行、新抽 212 行），73 个分组全部有母体计数。相对入库版本：实体表新增 `corrected_type` 列；断言表 `qualifiers` 一列由双引号 JSON 写法变回生成器一直输出的单引号写法（只是写法差异，生成器未改）。同配置连跑两次产物逐行相同；`_meta.json` 五层记录的知识表哈希与现行表一致；评分器在新表上运行无报错，18 项指标全部处于待裁定状态。
- **未做**：E2 审的是尚未打的 `exp-v1.0` 快照，打标签后若知识表有变，须在人工审定开始前再删表重抽一次。E3 书索引重复、E3 的 `GraphRAG` / `LightRAG` 两章索引覆盖不了题集两项，按用户指示暂不处理。

---

## 2026-11-26：`Ours-*` 窗口归属改为与分块基线同一逻辑（`source_units.jsonl` 列为必供）

- **背景问题**：金标 37 段窗口取自分节文件的 S0 切分（如 `chp-7:07_CHP-7_sec_i:l205-213`），而 `Ours-*` 沙箱与四基线读的都是整章文件（`07_CHP-7.md`、`15_CHP-15.md`），两者排版不同——37 个窗口段的文本在整章文件里逐字都找不到。四基线的窗口投影靠 `source_units.jsonl` 里的分块原文做文本包含判断，不受影响；`Ours-*` 却被写成“按段 ID 命中窗口段”，协议又没有要求带原文的段表，结果完全合规的 `Ours-*` 产物在窗口投影里被清零（实测 0 实体 0 关系）且严格门禁不报错。
- **用户裁决**：`Ours-*` 按四基线相同方式处理——多交 `source_units.jsonl`（每段带逐字原文），评分层按段原文判定窗口归属，投影算法不改；协议删去“精确段级溯源”“提及偏移锚点精确对齐”两处不成立的表述（`Ours-*` 实体匹配实际走名称/别名精确匹配与第二级召回，同 `GraphRAG` / `LightRAG`）；`rule_layer` 的 `--sources` 改传仓库根 `.`。
- **改动**：`runpack --strict-ours` 把 `source_units.jsonl` 列为必备，并校验 `entity_meta.source_units`、`relation_meta.source_units`、`mentions.segment_id` 引用的段都在其中；`prepare_ours` 沙箱入口、`protocols/agent-runs.md`、README、两份 RUNBOOK、ANALYSIS-PLAN 与 2026-11-24 规格 §4 同步；`rule_layer` 在整批证据 0 行可解析时向 stderr 给出路径基准提示（评分与定位率口径不变）。新增回归测试 `tests/test_exp_ours_window_provenance.py`（6 项）。
- **验证**：四基线 8 轮的匹配表与评分在改动前后逐字节相同。按整章文件分段、用金标名称构造的模拟 `Ours-*` 产物（上限性质，非真实运行）走真实命令行：不带段表时门禁拒绝（1 条错误），跳过门禁直接评分得 0 实体 0 关系；带段表时门禁零错误，585 个实体进入窗口、匹配 549 个（实体严格 F1 0.92），248 条关系进入窗口（严格 F1 0.85），证据定位率 1.0，外部关系不计分。
- **遗留（全体系统共有，不在本次范围）**：`window_scope.load_window_context` 无法在整章文件中定位窗口末段，窗口外文本恒为空，来源单元的跨界判断只凭窗口文本。用同源分段近似修正后，`Twostage` r1 实体精确率由 0.647 变为 0.713、召回由 0.566 变为 0.490，`GraphRAG` r1 窗口内实体由 889 个变为 816 个（F1 变化在 ±0.02 内；修正口径是近似，非定论），正式评分前须统一处置。

---

## 2026-11-26：路线 2 双视图分源裁剪与 E1–E4 自包含全可复现闭环

- **背景问题**：`Ours-Full`（原 `S-Full`）除原书语义抽取外还包含 S3/S5 外部知识核证与补充（`origin=external`）。原方案将 `external` 实体与关系直接混入 37 段纯书内窗口金标评测分母，导致外部真事实被误计为假阳性（压低 P/F1）、外部 `https://` URL 被行号解析器判为 0 分（压低证据定位/支持率），且现存 `qa.jsonl` 中有 36/120 题抽自 `origin=external` 造成跨条件信息源不公。
- **用户裁决（路线 2 + 四大实验自包含全可复现闭环）**：
  1. **E1 双视图分源与外部快照门禁**：保留 `Ours-*` 完整 S0–S7 运行，强制外部采纳项写入 `external_provenance.jsonl` 快照清册，`relation_meta.csv` 升格为必供文件（`origin=book` 必填原书 `segment_id`），`entity_meta.description` 严格只写书内陈述；`window_scope` 默认切出纯书内窗口子图 $G_{\text{win}}^{\text{book}}$ 驱动 `cli_match` / `rule_layer` / `judge_layer --mode e1` / `fact_retention` / `blind_pool`，同时单列 `external_expansion` 统计块，新增 `runpack --strict-ours` 强校验门禁；
  2. **E2 自动统计评分器**：新增 `scoring/audit_score.py`（及 `reportgen.render_e2`），输出五层样本精确率（Wilson 95% CI）、Cochran 分层母体加权无偏估计与 `book/external` 分口径及 `origin_correct` 零污染率；
  3. **E3 题集去污染与双模 KB 索引**：`qa.py` 有据题强制限定 `origin=="book"` 且原书 `.md` 行号可解析，按 `seed=7` 重生 120 题；`retrieval --mode kb` 新增 `--kb-scope {book,all}`（主表 `KB` / `BookPlusKB` 默认 `book` 同源公平对比，可选 `KB-Enriched` 用 `all` 验证外部扩展无副作用），修复 `KB` 条目顶层 `source_file/source_span` 透传与外部引证分桶；
  4. **E4 沙箱与扰动闭环 + 全 CLI 补齐**：新增 `runners/prepare_e4.py` 组装 10 个闭卷隔离沙箱，明确 `repeat/r1` 同步导出书内 `entities.csv` / `relations.csv` 衔接 `perturb` 不变性，并为 `judge_layer`（`e1`/`map-predicates`）、`fact_retention`、`blind_pool` 补齐命令行入口。

---

## 2026-11-25：全局代号体系自明化重构（消除命名撞车与历史债务）

按用户裁决，将全目录、条件名、运行器、模型角色、阶段门禁、版本号与文档同步升级为自明命名体系（仅保留顶层实验组 `E1–E4` 与 `cost.jsonl` 的 `usd` 字段契约）：

| 维度 | 旧代号（已退役） | 新名称（当前唯一权威） |
|---|---|---|
| E1 四个抽取基线（目录 / `cost.system` / 运行器） | `B0` (`b0_naive.py`) / `B1` (`b1_twostage.py`) / `B2` (`b2_graphrag.py`) / `B3` (`b3_lightrag.py`) | `Oneshot` (`oneshot.py`) / `Twostage` (`twostage.py`) / `GraphRAG` (`graphrag_runner.py`) / `LightRAG` (`lightrag_runner.py`) |
| E1 本项目流水线四条件与沙箱脚本 | `S-Full` / `S-S3` / `S-NoEvidence` / `S-ContextRules`（`prepare_srun.py`） | `Ours-Full` / `Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext`（`prepare_ours.py`） |
| E3 下游问答六个检索条件 | `C1` / `C2` / `C3` / `C4` / `C5` / `C6` | `ClosedBook` / `BookRAG` / `KB` / `BookPlusKB` / `GraphRAG` / `LightRAG` |
| 两阶段四步流程与手册/门禁 | `0b` (`RUNBOOK-0b.md`) / `0c` (`RUNBOOK-0c.md`) / `1a` / `1b`；`gate/phase0.py` + `phase0-manifest.json` | `Stage1-Run` (`RUNBOOK-Stage1-Run.md`) / `Stage1-Dryrun` (`RUNBOOK-Stage1-Dryrun.md`) / `Stage2-Gold` / `Stage2-Eval`；`gate/stage1.py` + `stage1-manifest.json` |
| 草稿与正式金标版本目录 | `v0` / `adapted-v0*`；`gold/v1.0` / `gold/v1.1` | `synth-draft` / `adapted-synth-draft`；`gold/adjudicated` / `gold/pooled` |
| E4 稳定性扰动后缀 | `reflow/headers/footnotes - v1/v2` | `reflow/headers/footnotes - p1/p2` |
| `models.json` 角色名与提示词文件名 | `b0_main` / `b1_main` / `b2_index` / `b3_index` / `s_main`；`b0.md` / `b1_*.md` | `oneshot_main` / `twostage_main` / `graphrag_index` / `lightrag_index` / `ours_main`；`oneshot.md` / `twostage_*.md` |

---

## 2026-11-25：GraphRAG（原 B2）实体类型归一透传修复

- **问题**：`B2/r1-20261121` 在 2026-11-21 运行时的 `settings.yaml` 已按 2026-11-20 裁决注入九类实体标签，`entities.parquet` 中全部 1,549 个实体也已产出合法九类标签（大写，如 `PERSON`、`WORK`），但 `b2_graphrag.py` 的 `adapt()` 按旧“B2 免类型”口径将 `type` 硬编码置空，`reproject_workdir()` 也未回填 `type`，导致 Schema v3 双口径评测中 B2 的 Strict Entity F1 被迫归零。
- **修复**：`b2_graphrag.py` 新增 `_norm_type()` 将框架大写类型 `strip().lower()` 归一为九类小写标签，`adapt()` / `_build_index()` 改为如实透传；`reproject_workdir()` 零 API 成本从 `entities.parquet` 将 `type` 回填至既有 `entities.csv`（不动 `relations.csv` 与 `cost.jsonl`）。评分侧 B2 与 B3 均同报 Strict（类型一致）与 Relaxed（免类型）双口径实体 F1。

---

## 2026-11-24：架构升级（v12 单向规范词表 + 窗口标注 Schema v3 + 双轨公平评测 + 终评模型切换）

- **权威增补规格**：`docs/superpowers/specs/2026-11-24-schema-v3-and-eval-redesign.md`
- **主要变更**：
  1. **生产输出契约 v12**（覆盖旧 98 受控谓词表）：域值域受控谓词由 98 收口为 **81 个单向规范谓词**（移除 26 个反向名、新增 9 个拆分与纳管谓词；`relation-types.yml` 共 73 个展示反向名转入 `inverse_display_only`）；`located_at` 按端点类型分流至 `active_at / located_in / housed_at`（作品→地点泛空间保底留 `located_at`）；`book-statements.jsonl` 拆分 `statement_kind ∈ {relational, attribute, generalization}`；`relations.csv` 增补 `polarity / modality / attribution`；导出包新增 `entity-attributes.jsonl`。
  2. **窗口标注 Schema v3**（覆盖 2026-11-20 Schema v2）：由 LLM 输出字符偏移改为输出精确原文子串 `surface / quote` 与同段 `occurrence`，由 `expkit/synth/grounding.py` 确定性反算 `[start_char, end_char]`；`diff.py` 改为同段字符跨度 IoU 一对一配对并生成并集审定表 `review-windows-*.csv` 与跨段聚类草稿 `cluster-draft.csv`；运行后经 `expkit/synth/blind_pool.py` 单盲池化产 `gold/v1.1`。
  3. **公平评测流水线**：`window_scope.py` 基于旁路溯源表切出 37 段窗口子图；`matching.py::match_entities_funnel` 解除 200 实体限制；`rule_layer.py` + `fact_retention.py` 构成 Track A + Track B 双轨评分。
  4. **终评模型角色绑定切换（2026-11-24 用户裁决）**：`s_main` / `answer_open` / `answer_closed` 经本机 `claude -p` 执行 `glm-5.3`；双裁判异源定为 `judge_a` 经 `claude -p` 执行 `glm-5.4`、`judge_b` 经本机 `agy -p`（`runtime/agy_cli.py`）执行 `gemini-4-hydrogen`。覆盖此前 2026-11-19 的“10 个 chat 角色全 deepseek 占位”配置。

---

## 2026-11-22：draft_b `claude -p` 通道定版

- **通道实跑定版（2026-11-22 用户裁决）**：thinking 保持开启（agent 方式需要；不换模型、不回归单发 API）。实测 `glm-5.3` 经此通道思考不可省（`MAX_THINKING_TOKENS=0` 被代理层忽略；`CLAUDE_CODE_EXTRA_BODY` 直塞请求体可关但不用），大段思考需求 6–12 万 tokens。
- **配套三修复入 `claude_cli.py` 与 `models.json` `draft_b` 角色**：
  - `cli_env` 抬 `CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000`（官方对认不出的模型默认 32000、上限 128000，不抬必截断）；
  - `cli_timeout_s=2400`（思考保留下单段生成 10–25 分钟）；
  - 超时树杀（Windows 垫片链 `python→cmd.exe→claude.exe` 下 `subprocess.run` 超时只杀 `cmd.exe`、`claude.exe` 残留持管道致排空永久悬挂，改 `Popen + taskkill /T`）。
- **成本对照**：thinking 开启下 `extract` 全量 37 段预算量级 ¥50–70（关思考对照 ~¥6，已裁决接受）；实跑 37/37 段完成花费 ¥35.62（37 次调用零重试、六类校验零非法、span 越界 62 处披露，产出 1,405 mentions / 1,091 statements 落 `data/drafting/drafts/draft_b/`）。

---

## 2026-11-21：草稿通道异构与命令拆分

- **draft_b 执行通道改本机 `claude -p`（2026-11-21 用户决定）**：改经 `expkit/runtime/claude_cli.py` 走本机 `claude -p`（`--bare` 零工具无头 agent，模型 `glm-5.3`，认证走本机 claude 用户配置；提示词单轮原样、重试反馈摊平转录，终验与输出契约与 `draft_a` 完全相同），与 `draft_a` 单发 API 构成方法异构双草稿，降低两侧同错的相关风险；其计价 ¥/1M in/out = 8/28 补入 `models.json`（货币口径 CNY）。`draft_b` 固定走 `claude -p` 通道，不随单发 API 终评矩阵切换。
- **命令拆分**：原单命令捆绑拆分为 `extract`（`extract_windows` 逐段穷尽抽取，金标推进）与 `preannotate`（`fill_audit` 逐行填审计抽样表裁决草稿，E2 轨道可后补），解除过度耦合。

---

## 2026-11-20：窗口标注 Schema v2（已被 2026-11-24 Schema v3 演进覆盖）与两项裁决

### 1. 已覆盖的窗口标注 Schema v2 设定（历史基线）

- **两层标注**：`mentions` + 结构化 `statements`；**独立 `relations` 标注层取消**——其全部信息或可由 `statements+mentions` 推导、或属审定产物，保留只会同一事实标两遍、分歧双计。
- **statements 有主体**：`{text, subj, obj, pred, pred_free, qualifiers, span}`；`subj` 必须特定实体/概念（组引用）；内容 =【与另一实体的关系】（`obj`=组引用）或【既定属性】（`obj`=明确属性值）；纯品质/技艺评价、修辞描绘、无实体主语叙述不提取（即使谓语形式陈述）；语法位置无关——定语内离散事实照提。
- **谓词标注期受控（旧 98 表，已被 v12 的 81 单向规范谓词覆盖）**：`pred ∈ 受控 98 表 ∪ unmapped`（属性断言与无相容项关系走 `unmapped + pred_free`，不硬塞）；`mention type ∈ 九类 ∪ other`；代词不列 mention；`qualifiers` 自由键按需填、无则省略；一句话多属性/多关系/多端点拆多条。
- **关系金标 = 派生视图**（`synth/deriver`，0b 装置组件）：`subj`/`obj` 均组引用的主张派生为边、限定随行；属性/端点无效/`unmapped` 全计数披露（`derive-meta.json`，链接损耗率出处）；方向不在此层（1a 审定）。口径（ANALYSIS-PLAN）：E1 关系 recall 是断言 recall × 端点链接率的派生视图，论文如实声明；断言层含属性主张，S 系 `"authorial generalization"` 类评价主张按目标本体计为超范围。
- **回归测试集与校验**：三轮试点（密集段，累计 ≈¥2.4）18 判定案例固化于 `tests/fixtures/extract-regression-cases.json`；提示词/准则改动后设 `EXTRACT_REGRESSION_API=1` 复跑真实 API 回归（≈¥0.35/次，默认跳过）。few-shot 人造短文示例与校验规则的自洽由 `test_exp_preannotate` 的 `fewshot_selfconsistent` 守卫。
- 原待裁决“E1 关系限定正确率接线”随 v2 自然解决：派生边 qualifiers 随行继承，评分侧接线在 0c 编排时落。
- 当时里程碑：四批装置就绪，装置测试 226 passed + 1 skipped。

### 2. 当日用户裁决

- **① `extract.md` 与 B2/B3 实体类型词表对齐（spec §5.2）**：`extract.md` 注入九类类型词表；B2/B3 框架索引注入与 B1 同源的九类纯标签（`expkit/entity_types.py`，经 `runners/common.py` 再导出），直接替换框架默认词表（B2 替换 graphrag 默认 4 类、B3 整体替换内置 11 类指导），排除词汇 handicap；只传标签不传边界规则，few-shot 等其余框架行为原生。`smoke-phase0.md`（¥0.10）中“类型词表待裁决”项随之完结，旧三层提示词冒烟产物仅保留接口结论。
- **② 基线按批独立密钥（按批计费隔离）**：B0–B3 分别绑定 `ONESTEP_DEEPSEEK_API_KEY`、`TWO_STEP_DEEPSEEK_API_KEY`、`GRAPHRAG_DEEPSEEK_API_KEY`、`LIGHTRAG_DEEPSEEK_API_KEY`。

---

## 2026-11-19：术语收窄、目录重构与两章合一运行口径

- **术语收窄与目录重构（217 passed）**：金标仅指 `data/gold/` 下答案键；审计抽样表迁 `data/audit/`、草稿链迁 `data/drafting/`、层码 `G-*` 改全词、模型角色 `gold_synth_a/b` 改 `draft_a/draft_b`。
- **占位模型矩阵（已被 2026-11-24 终评切换覆盖）**：`models.json` 12 角色中 10 个 chat 角色全 `deepseek` 占位，embed/rerank 为本机 `bge`（免计费）；S 系沙箱执行机制（`runners/prepare_srun`）就绪。
- **E1 真实运行的两章口径（2026-11-19 用户裁决）**：B0–B3 每轮两章合一、单目录 `<B*>/r<N>-<date>/`——经 `run()` 传入第 7+15 章拼接文本，与 S 系及 gate/测试夹具保持一致；CLI `--chapter` 单章仅作冒烟/排查用。
