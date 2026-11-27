# 议题跟踪器：GitHub Issues（Issue tracker: GitHub）

本仓库的议题（issue，一条待办或需求工单）和规格书（spec）都记在 GitHub Issues，所有操作通过 `gh` CLI 完成。

## Conventions（约定）

- **新建议题**：`gh issue create --title "..." --body "..."`，多行正文用 heredoc。
- **读取议题**：`gh issue view <number> --json number,title,body,labels,comments`。
- **列出议题**：`gh issue list --state open --json number,title,body,labels,comments --jq '[.[] | {number, title, body, labels: [.labels[].name], comments: [.comments[].body]}]'`，按需加 `--label` 和 `--state` 过滤。
- **挂为子议题**：`gh issue create --parent <parent> ...`，或事后 `gh issue edit <parent> --add-sub-issue <child>`（`gh` 2.94 及以上）。旧版 `gh` 用 `gh api --method POST repos/<owner>/<repo>/issues/<parent>/sub_issues -F sub_issue_id=<child-db-id>`，其中 id 的取法见下文 Wayfinding operations 一节的 Blocking。不支持子议题时，在子议题正文顶部写 `Part of #<parent>`。
- **评论**：`gh issue comment <number> --body "..."`。
- **添加或移除标签**：`gh issue edit <number> --add-label "..."`，移除用 `--remove-label "..."`。
- **关闭**：`gh issue close <number> --comment "..."`。

仓库由 `git remote -v` 推断；在克隆目录内运行时 `gh` 会自动识别。

## Pull requests as a triage surface（外部 PR 是否算请求来源）

**PRs as a request surface: no.** _（设为 `yes` 表示本仓库把外部 PR 当作功能请求，`/triage` 会读取这个开关。）_

设为 `yes` 时，PR 与议题走同一套标签和状态，改用 `gh pr` 的对应命令：

- **读取 PR**：`gh pr view <number> --comments`，看差异用 `gh pr diff <number>`。
- **列出待分诊的外部 PR**：`gh api --paginate 'repos/{owner}/{repo}/pulls?state=open' --jq '.[] | select(.author_association | IN("OWNER","MEMBER","COLLABORATOR") | not) | {number, title, author: .user.login, author_association, labels: [.labels[].name]}'`。
- **评论、打标签、关闭**：`gh pr comment`、`gh pr edit --add-label` 或 `--remove-label`、`gh pr close`。

GitHub 的议题和 PR 共用一套编号，单独一个 `#42` 可能是两者之一：先用 `gh pr view 42`，不行再用 `gh issue view 42`。

## When a skill says "publish to the issue tracker"（技能要求发布到议题跟踪器时）

新建一个 GitHub 议题。

## When a skill says "fetch the relevant ticket"（技能要求取回相关工单时）

按上文读取议题的方式读取。

## Wayfinding operations（寻路操作）

供 `/wayfinder` 使用。Map（地图）是一个议题，child ticket（子工单）是挂在它下面的议题。

- **Map（地图）**：一个带 `wayfinder:map` 标签的议题，正文为 Notes、Decisions-so-far 和 Fog 三部分。`gh issue create --label wayfinder:map`。
- **Child ticket（子工单）**：作为 GitHub 子议题挂到地图上，写法见上文“挂为子议题”一条；未启用子议题时，把子工单加进地图正文的任务列表，并在子工单正文顶部写 `Part of #<map>`。标签为 `wayfinder:<type>`，type 取 `research`、`prototype`、`grilling` 或 `task`。工单被认领后指派给推进它的开发者。
- **Blocking（阻塞）**：用 GitHub 原生的议题依赖，这是规范且在界面上可见的表示方式。添加一条边用 `gh api --method POST repos/<owner>/<repo>/issues/<child>/dependencies/blocked_by -F issue_id=<blocker-db-id>`，其中 `<blocker-db-id>` 是阻塞方的数字数据库 id（`gh api repos/<owner>/<repo>/issues/<n> --jq .id`），不是 `#number`，也不是 `node_id`。GitHub 通过 `issue_dependencies_summary.blocked_by` 报告阻塞情况，只计未关闭的阻塞方，是实时的闸门。依赖功能不可用时，退而在子工单正文顶部写一行 `Blocked by: #<n>, #<n>`。所有阻塞方都关闭后，工单即解除阻塞。
- **Frontier query（前沿查询）**：列出地图下未关闭的子工单（`gh issue list --state open`，范围限定在地图的子议题或任务列表），去掉仍有未关闭阻塞方（`issue_dependencies_summary.blocked_by > 0`，或 `Blocked by` 一行里还有未关闭的议题）或已有指派人的工单，按地图顺序取第一个。
- **Claim（认领）**：`gh issue edit <n> --add-assignee @me`，这是会话的第一次写入。
- **Resolve（解决）**：先 `gh issue comment <n> --body "<answer>"`，再 `gh issue close <n>`，最后往地图的 Decisions-so-far 追加一条上下文指针（要点加链接）。
