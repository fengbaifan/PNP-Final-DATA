# E4 稳定性轮次产物协议（Stage1-Run 执行时遵守）

## 这是什么

稳定性实验（E4）回答：同一输入重复跑、文本做无害改动后跑、换一个模型跑，流水线的产出有多稳定？它衡量**一致性**而非正确性——稳定地错也算稳定，所以 E4 的数字与正确性实验（E1 构建质量、E3 问答可用性）分开呈现、分开下结论。

E4 只用第 7 章。执行者与规则依据（代理会话、按 `.agents/skills` 冻结版本做语义工作）、成本记录、校验冻结与归档，同 `agent-runs.md` 执行规程第 2、4–6 条。轮次产物的一致性评分（四集 Jaccard + 成本波动）由 `scoring/stability.py` 完成。

## 1 重复重跑（`repeat`）：同一输入跑 N 遍

把流水线的 S2（逐段语义处理）+ S3（身份对齐）两个阶段在第 7 章上连跑 N 轮（缺省 3；`run_id` 从 `r1-<日期>` 起递增）。每轮产物落 `experiments/data/runs/E4/repeat/<run_id>/`，轮间比较四个集合是否一致（每集按首列作唯一键比对）：

| 文件 | 比什么 | 键 |
|---|---|---|
| `mentions.csv` | 提及（文中出现的对象名） | `name` |
| `statements.csv` | 断言（书中可判断的陈述） | `statement_id` |
| `identity-groups.csv` | 身份组（对齐后归为同一对象的名称组） | `group_key` |
| `relation-candidates.csv` | 关系候选（段落中识别出的关系表述） | `cand_key` |

另有 `cost.jsonl`（成本行 `system="E4-repeat"`）。

## 2 中性扰动（`perturb`）：改排版不改语义，看产出漂不漂

对第 7 章文本施加三种确定性格式变换、各两个参数变体（`p1`/`p2`），变换后各跑一遍 S2，与基线对比（基线 = `repeat/r1`，同配置）。三种变换：

| 变换 | 做什么 | 目录名 |
|---|---|---|
| `reflow` | 段内空白归一后按固定宽度重新折行——换行位置全变，文字不变 | `reflow-p1`, `reflow-p2` |
| `headers` | 按固定行数模拟分页，在页首插入模拟页眉行 | `headers-p1`, `headers-p2` |
| `footnotes` | 脚注标记整体移至句边界处（标记集合不变） | `footnotes-p1`, `footnotes-p2` |

实现与参数见 `expkit/stability/perturb.py`（同输入必同输出；不改变语义由装置测试约束）。产物 `experiments/data/runs/E4/perturb/<变换名>-<p1|p2>/`：`entities.csv`、`relations.csv`、`cost.jsonl`（`system="E4-perturb"`）；`_meta.json` 记变换名与变体号。

## 3 跨模型复制（`crossmodel`）：换个模型再跑一遍

用 `models.json` 的 `e4_cross` 角色（与主模型 `ours_main` **异源**的另一家模型）把第 7 章 S2 跑一轮，与基线组按同一套四集对比、另报成本差——证明方法由协议驱动，不绑死在某一个模型上。产物 `experiments/data/runs/E4/crossmodel/<run_id>/`（同 `repeat` 布局）；`_meta.json` 记所用模型。

## 冻结与重跑

同 `agent-runs.md` 执行规程第 5、6 条：`runpack.validate` 通过后目录不再修改；重跑用新 `run_id`。
