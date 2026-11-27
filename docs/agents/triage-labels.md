# 分诊标签（Triage Labels）

技能用五个规范的分诊（triage，即逐条判定议题由谁、何时处理的流程）角色来表述状态。本文件把这些角色映射到本仓库议题跟踪器里实际使用的标签名。

| 技能中的角色 | 本仓库的标签 | 含义 |
| --- | --- | --- |
| `needs-triage` | `needs-triage` | 等待维护者评估这条议题 |
| `needs-info` | `needs-info` | 等待提出者补充信息 |
| `ready-for-agent` | `ready-for-agent` | 已完整说明，可交给无人值守（AFK）的智能体 |
| `ready-for-human` | `ready-for-human` | 需要人来实施 |
| `wontfix` | `wontfix` | 不予处理 |

技能提到某个角色时（例如“打上可供 AFK 智能体处理的分诊标签”），使用表中对应的标签名。

要改用别的命名，直接修改“本仓库的标签”一列。
