# 领域文档（Domain Docs）

这里的领域文档指工程侧的领域模型：代码库里用的术语，以及已经定下的架构决策。工程技能在探索代码库之前，按下述规则读取它们。它与 `01-domain/` 里的研究约定是两回事，分工见文末。

## Before exploring, read these（探索之前先读）

- 根目录的 `GLOSSARY.md`（术语表）；或者
- 根目录的 `GLOSSARY-MAP.md`（如果存在）：它指向每个语境各一份的 `GLOSSARY.md`，读取与当前主题相关的那几份。
- `docs/adr/`（Architecture Decision Record，架构决策记录）：读取与你即将改动的区域有关的记录。多语境仓库还要看 `src/<context>/docs/adr/` 下的局部决策。

这些文件不存在时**直接继续**，不提示缺失，也不建议先建。`/domain-modeling` 技能（经 `/grill-with-docs` 和 `/improve-codebase-architecture` 进入）会在术语或决策真正落定时才创建它们。

## File structure（文件结构）

本仓库是单语境仓库（single-context）：

```
/
├── GLOSSARY.md   ← 术语表，按需创建
└── docs/adr/     ← 架构决策记录，按需创建
```

## Use the glossary's vocabulary（使用术语表里的说法）

输出中提到某个领域概念时（议题标题、重构提案、假设、测试名），使用 `GLOSSARY.md` 里定义的术语，不要换成术语表明确回避的同义词。

需要的概念还不在术语表里，这本身是个信号：要么你在发明项目并不使用的说法，应重新考虑；要么确实存在缺口，记下来交给 `/domain-modeling`。

## Flag ADR conflicts（指出与 ADR 的冲突）

输出与已有 ADR 相抵触时明确指出，不要悄悄覆盖：

> _与 ADR-0007（…）相抵触，但值得重开，因为……_

## 与 `01-domain/` 的分工

知识元的分类、命名和研究对象约定以 `01-domain/` 为准（入口见其 [index.md](../../01-domain/index.md)）：`taxonomy-registry.md` 规定对象的基本表达类型，`naming-conventions.md` 规定目录与稳定命名，`domain-registry.md` 与 `dimension-registry.md` 是研究结果涌现后的登记边界。那里的 Domain 指研究上涌现出的归属层，不是本文说的工程领域模型。

`GLOSSARY.md` 只收工程侧的说法，即实验装置、脚本、数据表和流水线各阶段用到的术语。涉及知识元类型、关系谓词或研究约定时，以 `01-domain/` 为准并在那里维护，术语表不另存一份定义。
