# E4 稳定性轮次产物协议（Stage1-Run 执行时遵守）

## 这是什么

稳定性实验（E4）回答：同一输入重复跑、文本做无害改动后跑、换一个模型跑，流水线的书内抽取产出有多稳定？它衡量**一致性**而非正确性——稳定地错也算稳定，且**全程限定闭卷书内阶段（不引入动态外部网络检索）**以纯粹测量文本与协议稳定性，与正确性实验（E1 构建质量、E3 问答可用性）分开呈现、分开下结论。

E4 只用冻结的第 7 章。各轮次均在由 `python -m experiments.runners.prepare_e4` 组装的白名单隔离沙箱中执行（代理会话 cwd = 沙箱目录，禁读主仓库与其他轮次产物）。一致性评分由 `scoring/stability.py` 完成。

## 1 重复重跑（`repeat`）：同一输入跑 N 遍

把流水线的书内 S2（逐段语义处理）+ S3（章内身份对齐）在第 7 章上独立跑 N 轮（缺省 3；`run_id` 从 `r1-<日期>` 起递增）。每轮产物落 `experiments/data/runs/E4/repeat/<run_id>/`，轮间比较四个集合是否一致（每集按首列作唯一键比对）：

| 文件 | 比什么 | 键 |
|---|---|---|
| `mentions.csv` | 提及（文中出现的对象名） | `name` |
| `statements.csv` | 断言（书中可判断的陈述） | `statement_id` |
| `identity-groups.csv` | 身份组（对齐后归为同一对象的名称组） | `group_key` |
| `relation-candidates.csv` | 关系候选（段落中识别出的关系表述） | `cand_key` |

此外，**`repeat/r1`（及可选全部 `repeat` 轮次）须同步导出书内聚合 `entities.csv`（`entity_id,name,type`）与 `relations.csv`（`relation_id,subject_id,object_id,predicate,direction,origin`，`origin=book`）**，作为第 2 节中性扰动 `stability.invariance(baseline_dir, perturbed_dir, matches_csv)` 的自包含基线参照。另有 `cost.jsonl`（成本行 `system="E4-repeat"`）。

## 2 中性扰动（`perturb`）：改排版不改语义，看产出漂不漂

由 `prepare_e4.py` 调用 `expkit/stability/perturb.py` 对第 7 章文本施加三种确定性格式变换、各两个参数变体（`p1`/`p2`），**沙箱内仅放置扰动后的 `07_CHP-7.md`（不放未扰动原文）**，各跑一遍书内抽取，与基线 `repeat/r1` 对比语义不变性。三种变换：

| 变换 | 做什么 | 目录名 |
|---|---|---|
| `reflow` | 段内空白归一后按固定宽度重新折行——换行位置全变，文字不变 | `reflow-p1`, `reflow-p2` |
| `headers` | 按固定行数模拟分页，在页首插入模拟页眉行 | `headers-p1`, `headers-p2` |
| `footnotes` | 脚注引用标记挪到其后第 1 个（`p1`）或第 2 个（`p2`）句号或换行之前；只挪标记，不增删别的字符。冻结原书的脚注引用是贴在句末标点、逗号、引号或词尾的裸数字（如 `Rome,1`、`Amsterdam1;`），按这个写法识别 | `footnotes-p1`, `footnotes-p2` |

产物落 `experiments/data/runs/E4/perturb/<变换名>-<p1|p2>/`：`entities.csv`、`relations.csv`、`cost.jsonl`（`system="E4-perturb"`）；`_meta.json` 记变换名、变体号与扰动文本哈希。

扰动对比前先做一步实体配对：扰动轮的实体名称未必与基线轮逐字相同，评分只认配上的。配对表由 `python -m experiments.expkit.stability.perturb_match --runs experiments/data/runs/E4 --baseline experiments/data/runs/E4/repeat/<run_id> --out experiments/data/output/scores/<版本>/e4/perturb-matches` 生成，每个变体一张 `<变体>.csv`，另附 `<变体>.ambiguity.csv` 歧义队列与 `perturb_matches_meta.json`。口径：离线、不调 LLM，只有名称或别名精确一致的配对自动确认；其余配对保留但不确认、不进分子，数量如实披露。已有配对表默认不覆盖，以免冲掉人工改过的确认列（重新生成加 `--force`）。

## 3 跨模型复制（`crossmodel`）：换个模型再跑一遍

用 `models.json` 的 `e4_cross` 角色（与主模型 `ours_main` **异源**的另一家模型）在隔离沙箱中把第 7 章跑一轮，与基线组按同一套四集对比、另报成本差——证明方法由协议驱动，不绑死在单一模型上。产物落 `experiments/data/runs/E4/crossmodel/<run_id>/`（同 `repeat` 布局，成本行 `system="E4-crossmodel"`）；`_meta.json` 记所用模型。

## 沙箱准备与冻结

```bash
python -m experiments.runners.prepare_e4 [--from-worktree]   # 一键生成 repeat×3 + perturb×6 + crossmodel×1 沙箱
```

`prepare_e4` 在拷贝任何沙箱之前先核对六种扰动都确实改动了第 7 章文本；哪一种是空操作就中止、不生成沙箱（此前 `footnotes` 对真实文本是空操作，两个沙箱拿到的会是原文）。

校验通过后拷入 `experiments/data/runs/E4/` 冻结，目录不再修改；重跑用新 `run_id`。
