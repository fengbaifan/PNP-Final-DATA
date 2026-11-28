# E4 稳定性轮次产物协议（2026-11-27 全局减负整合版）

## 这是什么

稳定性实验（E4）回答：同一输入重复跑、文本做无害排版改动后跑，流水线的**最终书内交付物（实体与正式关系图谱）**有多稳定？它衡量**一致性**而非正确性——稳定地错也算稳定，且**全程限定书内对象（自动剔除动态外部扩展 `origin=external`）**以纯粹测量文本与协议稳定性，与正确性实验（E1 构建质量、E3 问答可用性）分开呈现、分开下结论。

按 2026-11-27 审查整合方案（消除 M17/M18 并省出算力补入 `Ours-2Stage` ×3）：
1. **最终交付物重复重跑稳定性（复用 E1 `Ours-Full` ×3）**：不再在 E4 单独重跑 3 轮只停在 S2/S3 中间表的 `E4/repeat`，而是直接对 E1 冻结的 3 轮完整交付物 `experiments/data/runs/Ours-Full/r1..r3`（`entities.csv` + `relations.csv` 书内子集）执行离线精确实体配对，两两计算 `entity_matched_fraction` 与映射后 `relations_jaccard` + 轮间对窗口金标的 F1 标准差；
2. **排版中性扰动不变性（`perturb` ×6 隔离沙箱）**：由 `python -m experiments.runners.prepare_e4` 组装 6 个第 7 章白名单隔离沙箱，以 `Ours-Full/r1` 自动切出的第 7 章书内子图为基线测定排版不变性；
3. **跨模型协议驱动验证（并入 E1 双模型主表 6.D1）**：不再单设无金标锚点的 `E4/crossmodel` 中间候选 Jaccard，改由 E1 的 `DeepSeek-V4.1-Flash-1017` 与 `glm-5.3` 双模型轨 `Ours-Full` 在窗口金标上的同口径得分与交付物重叠度直接检验“方法由协议驱动而非模型特异”。

## 1 最终交付物重复稳定性（复用 E1 `Ours-Full` ×3）

由 `scoring/stability.py --deliverable-runs experiments/data/runs/Ours-Full`（Stage2 双模型下传 `experiments/data/runs/glm/Ours-Full`）直接读取三轮书内 `entities.csv` 与 `relations.csv`：
- 两两轮次做离线 Tier 1 精确名称/别名实体一对一配对，报告 `entity_matched_fraction`（mean / min）；
- 将后一轮关系端点映射至前一轮实体 ID 后计算三元组 `(subj, predicate, obj)` 的 `relations_jaccard`（mean / min；双空并集记 `null` 而非 `1.0`）；
- 同步汇总三轮在 E1 窗口金标上的实体/关系 F1 均值、标准差与极差（`max - min`），作为单轮模块消融（`Ours-NoAlign` / `Ours-NoEvidence` / `Ours-NoContext`）宣称有效掉点的最小噪声基线门槛。

## 2 中性扰动（`perturb`）：改排版不改语义，看最终图谱漂不漂

由 `prepare_e4.py` 调用 `expkit/stability/perturb.py` 对冻结第 7 章文本施加三种确定性格式变换、各两个参数变体（`p1`/`p2`），**沙箱内仅放置扰动后的 `07_CHP-7.md`（不放未扰动原文）**，各跑一遍闭卷书内抽取，与 `Ours-Full/r1`（由 `stability.chapter_book_subgraph(..., chapter=7)` 自动切出第 7 章书内子图）对比语义不变性。三种变换：

| 变换 | 做什么 | 目录名 |
|---|---|---|
| `reflow` | 段内空白归一后按固定宽度重新折行——换行位置全变，文字不变 | `reflow-p1`, `reflow-p2` |
| `headers` | 按固定行数模拟分页，在页首插入模拟页眉行 | `headers-p1`, `headers-p2` |
| `footnotes` | 脚注引用标记挪到其后第 1 个（`p1`）或第 2 个（`p2`）句号或换行之前；只挪标记，不增删别的字符。冻结原书的脚注引用是贴在句末标点、逗号、引号或词尾的裸数字（如 `Rome,1`、`Amsterdam1;`），按这个写法识别 | `footnotes-p1`, `footnotes-p2` |

产物落 `experiments/data/runs/E4/perturb/<变换名>-<p1|p2>/`：`entities.csv`、`relations.csv`、`cost.jsonl`（`system="E4-perturb"`）；`_meta.json` 记变换名、变体号与扰动文本哈希。

扰动对比前先生成离线实体配对表（自动把两章合一基线裁剪至第 7 章书内实体）：
`python -m experiments.expkit.stability.perturb_match --runs experiments/data/runs/E4 --baseline experiments/data/runs/Ours-Full/<r1目录> --out experiments/data/output/scores/<版本>/e4/perturb-matches`。

## 沙箱准备与冻结

```bash
python -m experiments.runners.prepare_e4 [--from-worktree]   # 默认一键生成 perturb×6 隔离沙箱（兼容旧中间表加 --include-legacy-groups）
```

`prepare_e4` 在拷贝任何沙箱之前先核对六种扰动都确实改动了第 7 章文本；哪一种是空操作就中止、不生成沙箱。校验通过后拷入 `experiments/data/runs/E4/perturb/` 冻结，目录不再修改。
