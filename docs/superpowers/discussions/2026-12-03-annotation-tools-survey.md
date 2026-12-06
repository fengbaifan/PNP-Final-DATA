# 标注工具调研

> 调研于 2026-12-03 至 12-04 完成，回答四个问题：除 INCEpTION 之外，当前仍活跃或主流的文本标注工具有哪些；本项目模型输出的候选能否方便地导入这些工具，用的是什么格式；有没有标注工具或可视化工具能在关系上带极性、模态、时间；如果自己做界面，有什么可用的积木；INCEpTION 本身能否把候选导进去并用来裁决（12-04 补做的单页块实测，结果并入第 3.3 节与第 4 章）。
>
> 做法：先由几个调研代理分头读一手来源（官方文档、源码、包仓库、论文原文），再由我把承重结论回原始来源逐条重取；然后对 Label Studio、Potato 和 INCEpTION 各做一次单页块实测（INCEpTION 的一次由后台代理执行，我回看截图与日志核实），实测结论对照截图、接口响应文件和补测复核。文中「已对源码核实」「已对全文核实」指我回原始来源核过；只由调研代理读到、我没能复核的条目标「未独立复核」。证据限度见第 7 节。

## 0 结论

**哪些工具还活跃。** 免费、通用、仍在活跃维护的文本标注工具只有三个：Label Studio、Potato 和 INCEpTION。Potato 是本次新查到的，此前的一份调研因仓库地址记错而漏掉了它。Argilla 已声明不再增加新功能；doccano 的仓库约八个月没有推送，PyPI 上三年多没发新版；brat 的官网版本停在 2012 年；Mephisto 已归档。商业软件 Prodigy 在售，个人版 390 美元终身，但它的关系界面是为短片段设计的。见第 2 节。

**候选导入顺不顺手。** 顺手。Label Studio 和 Potato 各做了一次实测，用的都是第 7 章的页块和对应的草稿：经一个两三百行的转换脚本导入，字符偏移几乎全部可靠，送进去的跨度和关系原样存回。两个工具的安装都在一分钟到三分钟之间。见第 3.1、3.2 节的实测部分和第 4.1 节。

**导入之后卡在哪。** 两个工具在同样的地方卡住，都是结构性的：

1. **关系上不能挂字段。** 极性、模态、时间这些限定只能挂在实体跨度上，挂不到关系上。
2. **关系进不了裁决。** Label Studio 免费版没有审查流程；Potato 的裁决页只列跨度，关系一栏写的是「No annotator answered relations on this item.」。
3. **两份候选不能带着关系并排。** Label Studio 一次只显示一份预标注；Potato 要把两份草稿登记成两个「机器标注人」再用脚本写进去，并排的仍然只有跨度。
4. **密度。** 一个页块约 60 条关系时，弧线铺满正文，没法读。
5. **端点落点。** 断言的端点是实体组编号，落到哪一条提及上数据本身没有定死；实测中约三分之一的端点要靠兜底规则才能落到提及上。

**关系上带极性、模态、时间的工具。** 现成的文本标注工具里只查到 INCEpTION 满足：关系层可以加特征，极性、模态、时间各做一个，选中关系就能填改；弧线可以设成只在选中时才显示。Label Studio 和 Potato 是实测不行；doccano、Prodigy、brat 是文档或源码上不行。INCEpTION 的字段导入后能在界面上显示和编辑，已对一个带 14 个字段的断言层实测；关系层带字段仍只核了手册和源码。见第 4.2 节。

**用什么格式导入。** 同时满足「公认」「关系上能带字段」「工具直接导入」的格式只查到 UIMA CAS：它是 INCEpTION 的原生交换格式，可以按规格直接手写成 JSON，也有现成的 Python 库读写，不必自写转换。其他工具没有既公认又不丢字段的导入格式。INCEpTION 实测：类型系统要先经 Settings › Layers › Import 导入一次（文档里内嵌的类型定义不被采用），之后 UIMA CAS JSON 文档直接导入，不改动的往返导出逐条一致；有一处格式坑，`Sentence.id` 必须写成字符串。见第 3.3 节和第 4.3 节。

**INCEpTION 实测的结果。** 能导入，但不适合用来审定同句多条候选：锚在同一句上的候选显示成被截断的横条，主语和宾语看不全，要逐条点选、在右侧面板里滚动看字段；两份草稿作为两个标注者带进去之后裁决页是空的，并排裁决没有走通。见第 3.3 节。

**自己做界面的积木。** 没有维护中、可直接嵌入、带关系弧线的开源组件；Python 的轻量页面框架都能承载「逐条确认、修改、删除、存本地」；文献里有自写页面审定大模型预标注的先例。见第 5 节。

**建议。** 审定对象是「带限定的断言」而不是「跨度加弧线」，所以自己做一个专用小页面更直接；现成工具只用它擅长的那部分，即实体跨度的多人核对。INCEpTION 实测之后，不建议把断言层的审定交给它。这是判断，理由和另外两条路见第 6 章。

## 1 问题与判据

**本项目的候选长什么样**：32 个英文页块，每块约 3,400 字符。实体提及带字符偏移和类型，按实体组编号归并，一个实体组对应一条或多条提及。断言指一条关系或属性陈述，带证据区间；关系是有向的，谓词是词表代码或自由文本。断言另有极性、模态、时间、归因等限定字段。候选来自两份草稿，需要区分来源。审定方式是一个人核对修改，可能再加一个复核人；环境是 Windows、离线优先。

**判据**（选型时逐条核对）：

1. 候选导入：能否把带字符偏移的实体和带方向的关系作为「预标注」一次导入。预标注指模型先给出、供人核对修改的初始标注。
2. 多来源：两份候选能否同时显示并区分来源。
3. 表达能力：实体、有向关系、关系上的多个限定字段、重叠跨度。
4. 人工修订：预标注是直接可改，还是要先复制成人工标注。
5. 导出：是否保留字符偏移、来源、标注人和修改记录。
6. 裁决：多人各标一份后由第三人合并定稿的功能是否具备。
7. 界面定制：定制机制是什么，边界在哪。
8. 维护状态、许可证、Windows 离线安装。

## 2 还活跃的标注工具

### 2.1 总表

读取日期为 2026-12-04。表里每一格的依据见第 3 章的逐工具说明。

| 工具 | 许可证 | 最近更新 | 关系标注 | 导入预标注 | 多人标注与裁决 | 自定义界面 | 安装 |
|---|---|---|---|---|---|---|---|
| Label Studio（社区版） | Apache-2.0 | 1.23.2 版（2026-09-29）；仓库 2026-12-03 有推送 | 有；关系上不能挂字段 | 有，任务带 `predictions`，可多份，只读；一次显示一份 | 可多账号；分派、重叠份数、审查、一致率、金标准都是企业版功能 | XML 标签配置；可嵌入界面是企业版功能 | pip，Python 3.10 以上 |
| Potato | GPL-3.0-or-later | 2.15.0 版（2026-12-02） | 有，2.1.0 版起；关系上不能挂字段 | 有，条目带 `predictions`，可直接改 | 各自标注；有裁决页，但只处理跨度 | 自写 HTML 布局与样式表；关系字段面板和裁决表单改不了 | pip，Python 3.9 以上；默认不向外发请求 |
| INCEpTION（对照基准） | Apache-2.0 | 42.5 版（2026-11-24） | 有；关系上可以带多个字段；每个跨度层只能接一个关系层 | 有，导入带标注的文档 | 有裁决页；一致率按特征算，覆盖关系层 | 弧线的显示时机、叠放、着色规则可配 | Windows 安装包 |
| doccano | MIT | 仓库 2026-04-14；PyPI 最新 1.8.4 版（2023-07-20）；GitHub 有 v1.8.5 发布记录（2026-01-11） | 有 | 有，`JSONL(Relation)` 格式 | 有成员页；「共享标注」开关未独立复核；裁决未查到 | 未查到 | pip 或 Docker |
| Prodigy（商业软件） | 买断制 | 1.18.8 版（2026-09-08） | 有 | 有，流内预置 | 有 `review` 配方 | HTML、CSS、JavaScript | pip，可完全离线 |
| Argilla | Apache-2.0 | 仓库 2026-11-23 有推送 | 没有细查 | 没有细查 | — | — | 已声明不再加新功能 |
| brat | MIT（官网首页写明） | 官网版本 v1.3（2012-11-08）；仓库 2024-07-03 有推送 | 有 | 有 | 未查到 | 可嵌入可视化 | 需 Python 2；Windows 建议用虚拟机 |
| Mephisto | MIT | 仓库已归档 | — | — | — | — | 不建议 |

## 3 逐工具核实

每个工具先列文档与源码上查到的事实，做了实测的再列实测结果。Label Studio、Potato、INCEpTION 三个工具的导入格式都用同一个页块（`chp-7:07_CHP-7:l115-139`）举例：前两个的例子摘自试跑保存的导入文件，INCEpTION 的例子是我按规格手写的文件，都有省略。

### 3.1 Label Studio（社区版）

#### 文档与源码

- **维护状态**：许可证 Apache-2.0；仓库 [HumanSignal/label-studio](https://github.com/HumanSignal/label-studio) 28,817 星，最近推送 2026-12-03（GitHub 仓库接口）；最新正式版 1.23.2，2026-09-29 发布，要求 Python 3.10 以上（PyPI）。
- **候选导入**：任务用 JSON 导入，把模型候选写进 `predictions` 数组，每份预测带 `model_version`；文本跨度用 `start`、`end` 字符偏移加 `labels`。官方示例就是一个任务里放两份来自不同模型的预标注。来源：[导入预标注文档](https://labelstud.io/guide/predictions.html)。
- **预标注是只读的**：「Predictions cannot be modified and are always read-only.」项目设置里打开「在标注流和快速视图里向标注者显示预测」后，预标注自动复制成人工标注，人在副本上改。来源：[导入预标注文档](https://labelstud.io/guide/predictions.html)。
- **区域级控件只认对象标签下的区域**：给区域挂字段的配置（`<Choices perRegion="true">`、`<TextArea perRegion="true">`）能通过校验。区域级控件绑定「当前高亮的区域」，并要求该区域所属对象标签名等于控件的 `toName`（`web/libs/editor/src/mixins/PerRegion.js` 里的判断是 `if (region.parent.name !== self.toname) return false;`，已对源码核实）；关系不在这个体系里。
- **标注流只复制第一份预标注**：源码里写的是复制 `predictions[0]`，即接口返回的第一份，不按分数挑（`web/libs/datamanager/src/sdk/lsf-sdk.js`，已对源码核实）。
- **免费版没有裁决**：官方文档写明「The annotation review workflow is only available in Label Studio Enterprise Edition.」官方功能对比页上，下列各项社区版一栏都是叉：「Set how many annotators must label each sample.」「Assign tasks to certain annotators or reviewers.」「Assign reviewers to review, fix and update annotations.」「Define how annotator consensus is calculated using pre-defined agreement metrics.」「Mark which annotations should be included in a Ground Truth dataset.」来源：[审查标注质量文档](https://labelstud.io/guide/quality.html)、[功能对比页](https://labelstud.io/guide/label_studio_compare.html)。
- **免费版多人**：可以建多个账号，「In Label Studio Community Edition, all users have access to the same functionality and can see all projects.」没有角色和权限（「If you require role-based access and permissions, consider upgrading to Label Studio Enterprise.」）。默认一个人提交后其他人就拿不到该任务：项目字段「每个任务的最多标注份数」默认是 1，字段说明写的是「If the number of annotations per task is equal or greater to this value, the task is completed (is_labeled=True)」；给标注人派下一个任务时，没有企业版项目配置时走的分支是只取未完成的任务（源码注释「otherwise, filtering out completed tasks is sufficient」，随后是 `filter(is_labeled=False)`）。来源：[账户文档](https://labelstud.io/guide/signup.html)、1.23.2 版安装包里的 `projects/models.py` 与 `projects/functions/next_task.py`（已对源码核实）。
- **界面定制**：标注界面用 XML 标签配置。「Build fully customized labeling and evaluation interfaces with React. Embed into your own applications.」在企业版一栏；独立的前端库已弃用：「the Label Studio frontend has been deprecated as a separate library and is no longer supported as a standalone distribution」。来源：[功能对比页](https://labelstud.io/guide/label_studio_compare.html)、[自定义界面文档](https://labelstud.io/guide/frontend.html)。

#### 导入格式

标注界面用 XML 配置，任务、预测和导出都是 JSON。

**标注配置**（试跑保存的 `label_config.xml`）。关系类型在 `<Relations>` 里逐个列出；官方文档的示例也不写 `name`：

```xml
<View>
  <Text name="text" value="$text"/>
  <Labels name="entity_label" toName="text">
    <Label value="family" background="#B37FEB"/>
    <Label value="person" background="#FFA39E"/>
    <Label value="place" background="#D94C4C"/>
  </Labels>
  <Relations>
    <Relation value="spouse_of" background="#FFC53D"/>
    <Relation value="unmapped" background="#BBBBBB"/>
  </Relations>
</View>
```

**导入**（`tasks.json` 里的一个任务）。一个页块一个任务，每份草稿是一份预测。关系结果和实体结果并列放在同一个 `result` 数组里，用 `from_id`、`to_id` 指向实体结果的 `id`。预测里的关系可以自带编号，后端原样存回，不做校验：

```json
{
  "data": {"segment_id": "chp-7:07_CHP-7:l115-139", "text": "…页块全文…"},
  "predictions": [
    {"model_version": "draft_a", "result": [
      {"id": "am0001", "from_name": "entity_label", "to_name": "text", "type": "labels",
       "value": {"start": 58, "end": 65, "text": "Gonzaga", "labels": ["family"]}},
      {"id": "am0002", "from_name": "entity_label", "to_name": "text", "type": "labels",
       "value": {"start": 69, "end": 75, "text": "Mantua", "labels": ["place"]}},
      {"id": "am0003", "from_name": "entity_label", "to_name": "text", "type": "labels",
       "value": {"start": 77, "end": 87, "text": "her sister", "labels": ["person"]}},
      {"id": "am0004", "from_name": "entity_label", "to_name": "text", "type": "labels",
       "value": {"start": 101, "end": 109, "text": "Vincenzo", "labels": ["person"]}},
      {"id": "ar0000", "from_name": "relation", "to_name": "text", "type": "relation",
       "from_id": "am0003", "to_id": "am0004", "direction": "right", "labels": ["spouse_of"]},
      {"id": "ar0001", "from_name": "relation", "to_name": "text", "type": "relation",
       "from_id": "am0001", "to_id": "am0002", "direction": "right", "labels": ["unmapped"]}
    ]},
    {"model_version": "draft_b", "result": ["…写法相同…"]}
  ]
}
```

**导出**（人工标注里的关系结果）。只剩五个键，没有编号：

```json
{"from_id": "bm0000", "to_id": "bm0059", "type": "relation", "direction": "right", "labels": ["cites"]}
```

导出 JSON 里人工标注和预测分开放；人工标注带 `parent_prediction`，官方 API 文档对它的说明是「Points to the prediction from which this annotation was created」。来源：[创建标注的 API 文档](https://api.labelstudio.io/api-reference/api-reference/annotations/create)、[导出文档](https://labelstud.io/guide/export.html)。

这里的关系只说明「从哪个跨度到哪个跨度、叫什么名字」，没有任何可以放极性、模态、时间的位置。

#### 单页块实测

环境是 Windows 11、Python 3.12.11；导入第 7 章的全部 20 个页块，每块两份预测（第 15 章的 12 块没有导入）；界面验证用的是 `chp-7:07_CHP-7:l115-139` 这一页块。脚本、截图、接口响应和报告都在 `%TEMP%\pnp-ls-trial-20261204\`。

- **安装**：1.23.2 版，159 个包，187 秒（安装日志）。
- **导入**：20 个任务、40 份预测，服务端自报的导入用时约 0.2 秒。读回后逐条比对，2,166 个跨度和 1,280 条关系全部原样存回，正文逐字节一致。draft_b 有 1 条提及没有字符偏移，连带 3 条关系没有端点，这 4 条没有送入。
- **字符偏移可靠**：draft_a 1,035/1,035、draft_b 1,131/1,132 满足「原文取子串等于提及文本」，唯一的例外是 draft_b 有一条提及没给偏移。
- **端点怎么落到提及上要自己定规则**：断言的端点是实体组编号，一个实体组常对应多条提及。试跑的规则是取与断言证据区间重叠的那条提及，没有重叠就退回该组的第一条提及。结果 draft_a 有 339 个端点、draft_b 有 482 个端点靠退回规则落地，约占全部端点的三分之一。也就是说，现有数据不能唯一确定「这条断言连到哪一处提及」，导入任何工具之前都得先定这件事。
- **界面**：
  - 一个页块约 60 条关系时，弧线和关系标签铺满正文、互相重叠，正文很难读（截图 `main_01_default_view.png`）。
  - 两份预标注不能叠在同一正文上，只能轮播切换，或点「Compare All」并排分栏；并排时只高亮跨度、不画关系弧，栏名只有编号（截图 `main_03_b2_compare_all_two_predictions.png`）。
  - 关系弧线不能用鼠标点选，只能在右侧的关系列表里选。
  - 同一对提及只能保留一条关系：两条关系落在一对端点上时，前端只留第一条（一份预测的 62 条关系到界面上剩 58 条）。
  - 字段只能挂在实体跨度上：选中实体跨度后，页面底部出现「区域级字段」一栏，可以填；选中一条关系时这一栏不出现任何控件，右侧信息面板仍是空提示（截图 `ls_probe_span_clicked_scrolled.png`、`ls_probe3_relation_selected_scrolled.png`）。给关系预填的字段后端能存下，界面不显示也不报错。
  - 选中一份预测时没有提交按钮，要回到自己的草稿才能提交。
- **导出**：人工标注的 `parent_prediction` 指向来源预测，能取到模型版本。跨度编号与预测保持不变（73 个全部一致），所以每个人工区域能追到模型预测；关系没有编号，追踪关系只能靠两端的实体编号。导出里的 `result_count` 是 74，而实际结果有 131 条，统计时要自己数。
- **统计与上报要自己关**：官方提供 `COLLECT_ANALYTICS=False` 关闭使用统计；此外服务默认带着两个 Sentry 错误上报地址，启动时会向 PyPI 查新版本，前端会加载外部脚本。试跑的启动脚本把这些全部关掉或拦截，日志里没有任何外发记录。离线使用必须自己处理这一步。
- **Windows 上的坑**：默认配置下服务起不来（sentry-sdk 3.0.2 不认 `send_default_pii`），把 `SENTRY_DSN` 置空可以绕开；任何子命令不带数据目录都会在用户目录下建文件；绑定地址由 `--internal-host` 决定（默认 0.0.0.0），不是 `--host`。

### 3.2 Potato

#### 文档与源码

- 现行仓库是 [davidjurgens/potato](https://github.com/davidjurgens/potato)，官网 [potatoannotator.com](https://www.potatoannotator.com/)。此前一份调研记的地址 `One-AI-Consulting/Potato` 已不存在。
- **维护状态**：PyPI 包 `potato-annotation` 最新 2.15.0 版，2026-12-02 发布，2026-11-30 还连发了 2.14.1 和 2.14.2；许可证 GPL-3.0-or-later（PyPI）。作为工具使用不涉及再分发，许可证不构成障碍。
- **候选导入**：条目上用一个字段带预标注，字段名由配置的 `pre_annotation.field` 指定；示例是 `"predictions": {"entities": [{"start": 0, "end": 5, "label": "ORG", "confidence": 0.85}, …]}`。官方说明「span pre-annotations can include attribute values」。`allow_modification: true` 时标注人可以直接改，「`allow_modification: true` is what makes the task a correction rather than a review」。要留意的一点：「Pre-annotations are a starting point rather than an annotation, so an item that nobody opens exports empty even though it arrived with predictions attached.」来源：[跨度标注文档](https://www.potatoannotator.com/docs/annotation-types/span-annotation)。
- **关系**：跨度连接「Create typed directional relationships between two annotated text spans in Potato.」，页面标着「New in v2.1.0」；连接类型可设为有向，文档写明「For directed links, the first span selected is the source and the last is the target」。关系的预标注文档没写，但源码 `potato/server_utils/link_prelabels.py` 的模块说明写明：预测拆成两部分，跨度交给跨度预标注接口，关系引用这些跨度的编号；「These are prelabels: shown while the annotator has no spans of their own on the item, flagged `prelabel`, and stored as theirs only when they move on (or edit)」。来源：[跨度连接文档](https://www.potatoannotator.com/docs/annotation-types/span-linking)、源码（已对源码核实）。
- **关系方案不带字段**：2.15.0 版的方案登记里，跨度连接方案只接受四个必填键和一个可选的显示键，没有 `attributes`（源码 `potato/server_utils/schemas/registry.py`，已核实）；在连接方案里写 `attributes`，严格校验时会报「A span_link scheme does not read it」。
- **裁决**：「a review page at `/adjudicate` where designated reviewers resolve the items annotators disagreed on」，每条决定记录最终答案、备注和错误类别，「Potato writes the decisions to disk after every submission」。一致率按条目算两两一致的百分比；`num_annotators_per_item` 决定每条分给几个人。来源：[裁决文档](https://www.potatoannotator.com/docs/features/adjudication)。
- **界面定制**：「Custom layout files: Create your own HTML template with full control over styling」。布局文件必须包含样式块和 `<div class="annotation_schema">` 容器；表单靠四个属性与配置对上，「a mismatch in any of them means the annotation never reaches the output file」；点击处理函数是固定的。定制的是「问题」部分，被标注的材料由 `instance_display` 另行控制。来源：[布局定制文档](https://www.potatoannotator.com/docs/features/layout-customization)。
- **安装与离线**：Python「3.9 or higher」，系统「macOS, Linux, or Windows」，`pip install potato-annotation`。离线指南写明模板已全部本地化：「Potato now serves all 14 templates locally. Verified live: 62 requests, zero external.」来源：[安装文档](https://www.potatoannotator.com/docs/getting-started/installation)、[离线指南](https://www.potatoannotator.com/docs/guides/air-gapped-annotation)。
- **对大模型预标注的态度**：官方指南提醒「annotators rubber-stamp the model's suggestions, importing its errors into your "gold" data」，并建议「Don't pre-fill on the items you use to measure agreement; measure on un-suggested items」。这与 12-02 调研里 LAPras 一文的实验结果方向一致。来源：[大模型预标注指南](https://www.potatoannotator.com/docs/guides/llm-pre-annotation)。

#### 导入格式

条目是一个 JSON 对象，预标注放在由 `pre_annotation.field` 指定的字段里。跨度连接的预标注分两部分：`spans` 只列作端点的跨度，`links` 用下标引用它们。下面摘自试跑保存的 `items.json`，是同一页块带 draft_a 预标注的条目；转换脚本把实体组编号放进了跨度的 `attributes`，把限定字段放进了连接的 `properties`：

```json
{
  "id": "l115-139__a",
  "text": "…页块全文…",
  "predictions": {
    "entities": [
      {"start": 58, "end": 65, "label": "family", "text": "Gonzaga", "attributes": {"entity_group": "E2"}},
      {"start": 69, "end": 75, "label": "place", "text": "Mantua", "attributes": {"entity_group": "E3"}},
      {"start": 77, "end": 87, "label": "person", "text": "her sister", "attributes": {"entity_group": "E4"}},
      {"start": 101, "end": 109, "label": "person", "text": "Vincenzo", "attributes": {"entity_group": "E5"}}
    ],
    "relations": {
      "spans": [
        {"start": 77, "end": 87, "label": "person"},
        {"start": 101, "end": 109, "label": "person"},
        {"start": 58, "end": 65, "label": "family"},
        {"start": 69, "end": 75, "label": "place"}
      ],
      "links": [
        {"spans": [0, 1], "type": "spouse_of", "directed": true,
         "properties": {"polarity": "affirmed", "modality": "stated", "time": "", "evidence": "…"}},
        {"spans": [2, 3], "type": "unmapped", "directed": true,
         "properties": {"pred_free": "located in", "polarity": "affirmed", "modality": "stated",
                        "time": "", "evidence": "…"}}
      ]
    }
  }
}
```

走预标注这条路，服务端会把 `properties` 里的限定字段丢弃，读回时连接上只剩颜色、跨度标签、位置和文字；以机器标注人身份经接口写入时，这些字段能原样存回，但界面没有显示和修改它们的入口（实测）。所以这个格式同样放不下能在界面上编辑的极性、模态、时间。

#### 单页块实测

环境同上；2.15.0 版，35 个包，54 秒。试跑了两个项目：A 把同一页块做成两个条目、各带一份预标注；B 在同一条目上放一份预标注，再加两个机器标注人。界面验证用的是同一个页块。脚本、截图、日志和报告都在 `%TEMP%\pnp-potato-trial-20261204\`。

- **导入**：跨度方案放 10 个实体类型和 2 个文本属性，连接方案放 56 个有向连接类型，严格校验通过。接口读回：条目 A 有 53 个跨度、40 条连接，条目 B 有 72 个跨度、62 条连接，全部带预标注标记，没有悬空连接。
- **字符偏移可靠**：两份草稿满足「原文取子串等于提及文本」的分别是 1,035/1,035 和 1,131/1,131，另有 1 条提及没给偏移；浏览器里去掉覆盖层后的正文与原文逐字相等。
- **端点规则**：试跑取实体组里起始位置最靠前的那条提及作为端点，并把全部提及都导成跨度、带上实体组编号属性。这样 40 条和 62 条关系全部落下了，但落点是否合适没有验证。
- **界面**：
  - 跨度下方有类型和实体组两个标签，可以删除；点开后有属性面板，可以改。
  - 关系的弧线画在正文上方的一条带里，40 条就挤在一起、标签互相遮挡（截图 `a1_item_a_annotator_x_preannotation_viewport.png`）。
  - 选中一条关系时两端加粗，没有任何字段面板；字段只能在实体跨度的属性面板里改，改不到关系上。
  - 删除一个跨度会级联删掉连在它上面的关系。
  - 裁决页把各方的跨度以虚线框叠在正文上，按人分组，可以整组采纳。关系不进裁决页：虽然每一方都存了 40 到 62 条关系，关系方案下面写的仍是「No annotator answered relations on this item.」，裁决表单每行只显示类型，不显示跨度的文字（截图 `a8_4_adjudication_relations_decision_form.png`）。登记了机器标注人时显示三方来源（截图 `b2_3_adjudication_annotator_groups_with_tool_badges.png`）。
  - 两份候选怎么并排：预标注字段只认一个。要把两份草稿放进同一条目并区分来源，得把它们登记成两个「机器标注人」，再以这两个身份用接口写入；裁决页会显示三方，后两方带 TOOL 标记。做成两个条目各带一份，则是两条队列项，不会合并。
- **导出**：保留起止偏移、编号、属性，以及连接的类型、方向和所连的跨度；机器标注人带来源信息。人工采纳的预标注在导出里只标为人工，看不出采纳自哪一份；改动记录只有跨度的增、改、删，没有关系操作。
- **网络**：标注页 107 个请求、裁决页 28 到 29 个，全部发往本机，没有任何外部请求。
- **界面定制**：样式表注入已验证生效；可调的还有界面尺寸、标签颜色与快捷键、弧线的开关与位置、自写页面模板。改不了的是关系字段面板、裁决表单和弧线的堆叠方式。
- **Windows 上的坑**：用接口写跨度时不带某个键会被当成删除，而且照样返回成功；必须在条目完成之前一次写完；只读启动目录里的文件；生成的页面模板写进了安装目录；控制台默认 GBK。

### 3.3 INCEpTION（对照基准）

#### 文档与源码

- 仓库已迁到 [eclipse-inception/inception](https://github.com/eclipse-inception/inception)，属 Eclipse 基金会项目；Apache-2.0，738 星，2026-12-03 有推送。官网首页：「Download INCEpTION 42.5 Released 2026-11-24」。来源：[官网](https://eclipse-inception.github.io/)。
- **安装**：「The native desktop installers for Windows (.msi) and macOS (.dmg) are the recommended option for most users.」
- **导入带标注的文档**：可导入的格式有三十多种，包括 brat、CoNLL-U、WebAnno TSV、UIMA CAS JSON 等；官方推荐「UIMA CAS JSON 0.4.0 is the recommended format when possible — it preserves all annotation data with full fidelity」。文档也提醒：「When pre-annotated data is imported or when the behaviors settings are changed, it is possible that annotations exist」且不符合当前行为设置。
- **关系上可以带字段**（手册与源码核实；字段在界面上的显示与编辑已实测，实测用的是锚在句子上的断言层，不是关系层）：INCEpTION 里每一层都有特征，手册的原话是「Each layer has features — fields that hold the actual labels.」关系层也一样：手册里有「constrain the value of a feature on a relation layer based on features of the relation endpoints」的说法，查询和一致率也都按关系层上的特征来写。特征类型有字符串、布尔、整数、浮点；带标签集的字符串特征显示成单选、下拉或自动补全，「There is also the option to have multi-valued string features」。源码上，关系层生成类型时把该层定义的全部特征一并写入（主分支 `RelationLayerSupportImpl.java` 的 `generateTypes`）。所以极性、模态、时间可以做成关系层上的三个特征。选中一条标注后，右侧显示它的特征：「Once an annotation has been created or if an annotation is selected, the Annotation box shows the features of the annotation.」
- **弧线的显示方式可调**：渲染模式有三档，其中「When selected」是只在选中关系或它的端点时才画弧线；关系能否叠放、能否跨句可以配置（「Depending on the layer behavior configuration, relation annotations can stack, can cross each other, and can cross sentence boundaries.」）；每一层可以写着色规则，按特征值决定标注的颜色。
- **关系的限制**：「Note that only a single relation layer can connect to any given span layer.」「Relations between spans of different layers are not supported.」所以本项目的 56 个谓词要放在同一个关系层里用标签区分。手册另提到一个实验开关，打开后关系层可以连接不同的跨度层。
- **裁决**：「agreements merge for you, so you only decide the real disagreements.」一致率只对跨度和关系层计算，按特征给出。裁决页的详细工作方式见 [12-02 调研](2026-12-02-llm-preannotation-gold-adjudication-survey.md) 第 7 节。
- 另有一个实验性的大模型助手：「The assistant sidebar on the annotation page allows you to integrate an LLM-based AI assistant into INCEpTION.」
- 来源除官网外均为 [42.5 版用户手册](https://eclipse-inception.github.io/releases/42.5/docs/user-guide.html)；源码取自仓库主分支的 `inception/inception-layer-relation` 模块（`RelationLayerSupportImpl.java`、`RelationLayerTraitsEditor.java`）。

#### 导入格式

推荐格式是 UIMA CAS JSON，它是 Apache UIMA 的标准表示。INCEpTION 手册对它的说明是导入、导出都支持，且「All built-in and custom layers」；它的 `inception-io-json` 模块依赖的正是 Apache UIMA 的这个 JSON 库（`uimaj-io-json`）。

**长什么样。** 它就是一个普通的 JSON 文件，顶层三个键：`%TYPES` 是内嵌的类型系统，`%FEATURE_STRUCTURES` 是全部对象的数组，`%VIEWS` 列出每个对象属于哪个视图。每个对象先写编号 `%ID` 和类型 `%TYPE`，再写各特征的值；指向别的对象的特征名前加 `@`。正文放在类型为 `uima.cas.Sofa` 的对象的 `sofaString` 里。下面是我按规格手写的文件的一段，省去了文档元数据、其余实体和部分特征：

```json
{
  "%TYPES": {
    "custom.Entity": {
      "%NAME": "custom.Entity", "%SUPER_TYPE": "uima.tcas.Annotation",
      "value": {"%NAME": "value", "%RANGE": "uima.cas.String"},
      "entity_group": {"%NAME": "entity_group", "%RANGE": "uima.cas.String"}
    },
    "custom.Statement": {
      "%NAME": "custom.Statement", "%SUPER_TYPE": "uima.tcas.Annotation",
      "Governor": {"%NAME": "Governor", "%RANGE": "custom.Entity"},
      "Dependent": {"%NAME": "Dependent", "%RANGE": "custom.Entity"},
      "predicate": {"%NAME": "predicate", "%RANGE": "uima.cas.String"},
      "polarity": {"%NAME": "polarity", "%RANGE": "uima.cas.String"},
      "modality": {"%NAME": "modality", "%RANGE": "uima.cas.String"}
    }
  },
  "%FEATURE_STRUCTURES": [
    {"%ID": 1, "%TYPE": "uima.cas.Sofa", "sofaNum": 1, "sofaID": "_InitialView",
     "mimeType": "text", "sofaString": "174 PATRONS AND PAINTERS\n…（页块全文）"},
    {"%ID": 4, "%TYPE": "custom.Entity", "@sofa": 1, "begin": 58, "end": 65,
     "value": "family", "entity_group": "E2"},
    {"%ID": 5, "%TYPE": "custom.Entity", "@sofa": 1, "begin": 69, "end": 75,
     "value": "place", "entity_group": "E3"},
    {"%ID": 10, "%TYPE": "custom.Statement", "@sofa": 1, "begin": 69, "end": 75,
     "@Governor": 4, "@Dependent": 5, "statement_id": "chp-7:07_CHP-7:l115-139#2",
     "predicate": "unmapped", "polarity": "affirmed", "modality": "stated", "time": ""}
  ],
  "%VIEWS": {"_InitialView": {"%SOFA": 1, "%MEMBERS": [4, 5, 10]}}
}
```

和 Label Studio、Potato 相比，这里的关系是一个带特征的对象，极性、模态、时间是它的普通字符串特征，想加字段就在类型里加一行。

- **可以直接手写，不需要转换库。** 我按这个格式，用上述页块的草稿手写了一份文件，只用了 Python 标准库；再用 `dkpro-cassis` 读回，实体、关系和各字段与草稿表逐条一致，读回后重新写出的文件结构与手写的相同。
- **要守的几条约定**：类型名和特征名必须与 INCEpTION 项目里层的名字一致；关系的两端写在 `Governor` 和 `Dependent` 两个特征里，关系的起止偏移要等于目标端的偏移（手册的 CAS Doctor 一节：「the offsets of relations match the target of the relation」）；偏移按 UTF-16 计，规格写明「Character offsets used in the JSON format are expected to be based on the UTF-16 code units」，Python 这类按码点计数的实现读写时要换算，这个页块没有基本平面之外的字符，所以与按码点计的偏移相同。来源：[uima-uimaj-io-jsoncas](https://github.com/apache/uima-uimaj-io-jsoncas)。
- **它是草案格式。** Apache 的发布说明写的是「an early public release based on the JSON serialization of the Apache UIMA CAS draft specification version 0.4.0」，并提醒「not yet recommended … where data needs to be stored or archived over an extended period of time」。所以它适合用来导入 INCEpTION，金标不宜只以这个格式长期保存。来源：[uima-uimaj-io-jsoncas 的发布说明](https://github.com/apache/uima-uimaj-io-jsoncas/blob/main/RELEASE_NOTES.md)。
- **层配置只需定义一次。** INCEpTION 的层配置可以导出后再导入（「Both types of files can be imported back into INCEpTION.」）。
- **实测得到的四条约定（2026-12-04）**：其一，文档里内嵌的 `%TYPES` 不被采用，直接导入报 “JsonParseException: Type not found in type system: custom.EntityMention”；要先把类型系统写成 UIMA TypeSystem XML，经 Settings › Layers › Import 导入，层与全部字段自动建好，断言层的重叠设置（Overlap）默认是 `Any`，即同一句上可以叠放多条。其二，`Sentence.id` 必须写成字符串：INCEpTION 内建的 `Sentence` 类型把它声明为字符串，写成整数导入时报 “JsonParseException: Feature of type uima.cas.String cannot be set from a JSON value of type VALUE_NUMBER_INT”。其三，偏移按 UTF-16 码元计，在实测的两个页块上逐条对上（两个页块都没有基本平面之外的字符）。其四，文件里带了 `Sentence` 标注，INCEpTION 就按文件里的句子算，不再自己分句（容器日志 “Imported CAS with [690] tokens and [13] sentences”，13 正是文件里的句子数），词元是导入时自动补的。

#### 单页块实测

环境是 Windows 11、Docker Desktop 29.9.2；镜像 `ghcr.io/inception-project/inception:42.5`（镜像 ID `8ce448124759`，1.03 GB），页脚版本 “INCEpTION -- 42.5 (2026-11-24 16:04:52, build 164c7bfa)”。容器只绑 `127.0.0.1` 的一个端口，只挂载试跑目录里的数据目录；遥测设为拒绝（`telemetry.auto-respond=REJECT`），未设错误上报地址。拉镜像用了 44 分钟（本机到 ghcr.io 很慢，多次重试），启动约 14 秒。浏览器 2,363 个请求全部指向本机，容器日志里没有非本机地址。截图、日志、脚本都在 `%TEMP%\pnp-inceptron-spike-20261204\`。

- **输入**：第 7 章两个页块（`l115-139` 最密、`l209-231` 中等），各三份 UIMA CAS JSON（草稿 a、草稿 b、两稿并集）。建模是 `Sentence` 分句，`custom.EntityMention` 实体提及跨度，`custom.Statement` 锚在所在句子上的跨度，带候选编号、来源、断言类型、主语、谓词、宾语、词表外写法、极性、模态、归因、时间、角色、范围、证据引文共 14 个字段；断言不连到具体提及。
- **导入**：按上面的四条约定走通。新建项目用 “Blank project (no layers)” 模板；导入类型系统后，层列表里出现 `EntityMention` 与 `Statement`，`Statement` 的类型是 Span、允许重叠（截图 `37-layers-after-ts-import.png`、`38-layer-1-Statement.png`）。中等页块的并集文件（13 句、85 个提及、58 条断言）导入成功（截图 `40-median-union-import-with-layers-after-import.png`）。
- **可读性**：实体提及的标签清楚。锚在同一句上的多条断言默认收成正文右缘的一摞黄色横条，右缘被截断，横条上露出候选编号、证据引文开头、断言类型、模态和主语，宾语看不到（截图 `50-annotate-median-editor.png`）。点选一条后，该句的全部断言展开成一行一条的长条，不换行、右缘截断，把正文挤开并部分遮住；右侧面板逐个列出字段，要看全需要滚动（截图 `52-select-stmt-selected.png`）。左栏可以按位置分组浏览（截图 `52-select-stmt-grouped-by-position.png`）。最密页块（并集 97 条）没有导入截图。
- **导出**：标注页工具栏的 “Export document”，格式选 UIMA CAS JSON 0.4.0；Documents 页的 Export 只导出源文件。读回后与输入逐条比对：正文 3,434 字符相同；13 句、85 个提及、58 条断言的偏移、文本与全部字段（含候选编号与来源）逐条相同；多出 690 个自动切的词元和 1 条文档元数据（日志 `51-compare-roundtrip-median-union.txt`）。采纳、改字段、删除、新建之后的导出没有验证。项目备份归档可以导出，结构是 `exportedproject.json`、`source/`、`annotation/<文档>/INITIAL_CAS.json` 与各标注者的 JSON、`annotation_ser/<文档>/*.ser`、`log/`、`event.log`。
- **两份草稿作为两个标注者**：按项目备份归档的结构构造一个项目包（源文档只带分句，加两名标注者各自的标注 JSON，状态都记为完成），用 “Import project” 并勾选 “Create missing users” 导入：两名标注者 `draft_a`、`draft_b` 被自动创建、获得标注者权限，Monitoring 页上两人都是完成状态（截图 `71-import-two-drafts-after.png`、`82-two-drafts-monitoring-before.png`）。以裁决人身份打开裁决页，文档里没有任何标注（截图 `86-curation-editor.png`）：归档里只放了每名标注者的 JSON，没有放 Java 序列化文件 `annotation_ser/*.ser`，INCEpTION 不回退去读 JSON。一致合并、分歧标红、缺一方标紫，都没有验证到。标注页工具栏里只看到导出，没有看到给标注者本人导入的入口（没有逐一排查）。另外，管理员兼有标注者身份而自己的标注未完成时，裁决页会提示 “Annotation has not finished on any documents yet.”。
- **清理**：容器与它创建的两个匿名卷已删除并核对；镜像保留；试跑目录约 611 MB，其中含书稿文本的副本。

### 3.4 doccano

- **维护状态**：MIT 许可证，10,822 星，最近推送 2026-04-14（GitHub 仓库接口）。PyPI 上的最新版是 1.8.4，发布于 2023-07-20，三年多没有发过新版；GitHub 上最新的发布记录是 [v1.8.5](https://github.com/doccano/doccano/releases/tag/v1.8.5)，2026-01-11 发布，没有同步到 PyPI（GitHub 发布接口）。
- **关系导入**：导入格式目录里有 `JSONL(Relation)`，官方示例每行是 `{"text": …, "entities": [{"id": 0, "start_offset": 0, "end_offset": 6, "label": "ORG"}, …], "relations": [{"from_id": 0, "to_id": 1, "type": "foundedAt"}, …]}`。来源：仓库源码 `backend/data_import/pipeline/catalog.py` 与 `examples/relation_extraction/example.jsonl`（已对源码核实）。
- **关系上带不了字段**：源码 `backend/labels/models.py` 里，关系只有 `from_id`、`to_id`、`type` 和指向例目的外键（已对源码核实）。
- **两个限制**：跨度只有起止偏移和标签两个属性字段，不能在跨度上挂属性或备注；重叠跨度默认被丢弃（项目设置 `allow_overlapping` 默认为否）。来源：仓库源码 `backend/labels/models.py`、`backend/data_import/pipeline/labels.py`（已对源码核实）。
- **候选导入**：官方工作流写明可以导入已标注的数据集；另有走 Web API 的自动标注功能，映射格式只列了文本分类、序列标注、序列到序列三类。来源：[文档首页](https://doccano.github.io/doccano/)、[自动标注配置](https://doccano.github.io/doccano/advanced/auto_labelling_config/)。
- **多人**：项目有「成员」页，v1.8.5 的发布说明里有「Assign examples to members」；「共享标注」开关是调研代理读到的，未独立复核；裁决功能没有查到。来源：[v1.8.5 发布记录](https://github.com/doccano/doccano/releases/tag/v1.8.5)。
- **安装**：pip 安装，Python 3.8 以上，四条命令启动。来源：[文档首页](https://doccano.github.io/doccano/)。

### 3.5 Prodigy（商业软件）

- **价格**：个人版「$390 USD」，「per lifetime license (excl. tax)」；公司版「$490 USD」，「per seat, in packs of 5 seats (excl. tax)」。定价页没有学术档；2022 年维护者在官方论坛答复「We still offer free licenses for researchers and student. Could you send us an email to contact@explosion.ai?」，现行政策需要发邮件确认。来源：[购买页](https://prodi.gy/buy)、[论坛帖](https://support.prodi.gy/t/have-academic-licenses-for-students-been-discontinued/5188)。
- **维护状态**：更新日志最新一条是「v1.18.8 2026-09-08」。来源：[更新日志](https://prodi.gy/docs/changelog)。
- **关系导入**：`rel.manual` 配方；「stream in examples with pre-defined "tokens", "relations" and optional "spans", Prodigy will accept and pre-highlight them」；方向「from the "head" to the "child"」。文档里关系的写法是 `{"head": 8, "head_span": {…}, "child": 0, "child_span": {…}, "label": "COREF"}`，只有头、尾和一个标签，带不了极性、模态、时间。来源：[依存与关系文档](https://prodi.gy/docs/dependencies-relations)。
- **对长文本的提醒**：维护者在论坛说明没有内置的关系预标注配方，外部文件转成它的格式后可以载入 `rel.manual`；并且「the `relations` UI has been designed to work with shorter snippets」，「it is recommended to split long texts into meaningful snippets before doing the annotation」。本项目的页块每块约 3,400 字符，用它需要切分。来源：[论坛帖](https://support.prodi.gy/t/inquiry-on-using-relation-extraction-model-for-annotation-in-prodigy/7254)。
- **裁决**：`review` 配方把各标注人的结果按输入哈希归到一起，可以设置全员一致时自动接受，文档提醒「you may risk accepting examples where both models make a mistake but agree」。来源：[review 文档](https://prodi.gy/docs/review)。
- **界面定制、离线**：可用 HTML、CSS 和 JavaScript 自写界面；「Prodigy installer for Python 3.8+ on macOS, Linux and Windows」，「you can even operate it on an entirely air-gapped machine without internet connection」。来源：[购买页](https://prodi.gy/buy)、[自定义界面文档](https://prodi.gy/docs/custom-interfaces)。

### 3.6 Argilla

- 仓库首页的声明：「The original authors have moved on to exciting new projects! The codebase is mature and stable, having served users reliably for years. While we won't be adding new features going forward, we're committed to solve bug fixes and publish patches as needed.」并征求接手维护的人。来源：[argilla-io/argilla 仓库](https://github.com/argilla-io/argilla) 的 README（经 GitHub 接口取原文核实）。Apache-2.0，5,222 星，最近推送 2026-11-23。
- 是否支持关系标注、候选怎么导入，没有细查的必要。

### 3.7 brat

- 官网：「Current version: v1.3 Crunchy Frog (2012-11-08).」服务端「requires version 2.5 (or higher in the 2.x series) of python to run」；「the easiest way to run a brat server is in a virtual machine running a UNIX-like operating system such as Ubuntu」。来源：[官网](http://brat.nlplab.org/index.html)、[安装页](http://brat.nlplab.org/installation.html)。
- 仓库 [nlplab/brat](https://github.com/nlplab/brat) 1,881 星，最近推送 2024-07-03，未归档。许可证是 MIT，依据是官网首页的「Open source ( MIT License )」；GitHub 接口没能识别许可证类型。
- **属性只能挂在跨度上**：手册写的是选中跨度后，在跨度的标注对话框里「setting additional aspects of the annotation such as attribute values (if available)」。v1.3p1 的 `client/src/visualizer.js` 里，属性的目标取不到跨度时直接报「Annotation …, referenced from attribute …, does not exist.」。所以关系上带不了极性、模态、时间。来源：[手册](http://brat.nlplab.org/manual.html)、源码。
- **可视化可以嵌入别的网页**：官方嵌入页写明「This document provides an example of how to embed brat visualisations into any homepage and how it can be used as a stand-alone server-less visualisation of the output of your own tools or to illustrate examples of text annotations.」同一页的示例数据里有实体（即跨度）、属性和关系三种标注；页面提醒被嵌入的文档要符合 XHTML，否则显示不正常。来源：[嵌入页](http://brat.nlplab.org/embed.html)（已对官网核实）。
- 有一篇 2026 年的论文用它来修正模型预标注的依存弧：「the pre-annotated output was converted to brat's standoff format at ten sentences per document, corrected in the web interface, and exported back to CoNLL-U」（[arXiv 2609.06266](https://arxiv.org/abs/2609.06266)，已对全文核实）。

### 3.8 其他

- **Mephisto**：[facebookresearch/Mephisto](https://github.com/facebookresearch/Mephisto) 是 Meta 出的众包任务管理工具集，MIT；GitHub 标记为已归档，最近推送 2024-12-13。
- **没有查到**：此前列过的 FLAT 和 Tagger，按名字没定位到与描述相符、仍在维护的仓库。
- **没有细查**：TeamTat、Universal Data Tool，以及 Labelbox、John Snow Labs、SuperAnnotate 等商业平台。

## 4 横向对照

### 4.1 三个工具的实测对照

| | Label Studio 1.23.2 | Potato 2.15.0 | INCEpTION 42.5 |
|---|---|---|---|
| 安装 | 159 个包，187 秒 | 35 个包，54 秒 | Docker 镜像 1.03 GB，本机拉取 44 分钟，启动约 14 秒 |
| 转换脚本 | 300 行 | 258 行，另加 66 行的注入脚本 | 不需要：类型系统写成 UIMA TypeSystem XML 先导入层，再直接导入 UIMA CAS JSON 文档 |
| 标注导入 | 第 7 章 20 个页块 1,280 条关系全部存回 | 一个页块 102 条关系全部存回 | 一个页块（中等密度）的并集文件：13 句、85 个提及、58 条断言全部导入 |
| 导入后能直接改 | 不能，预标注只读，复制成人工标注后才能改 | 能 | 能 |
| 断言上挂字段 | 不能；实体跨度可以 | 不能；实体跨度可以 | 能：实测用的是锚在句子上的断言层，14 个字段都能显示和编辑；关系层带字段未实测 |
| 两份候选并排 | 只能并排看跨度，不画关系 | 登记机器标注人后在裁决页并排看跨度，不列关系 | 没有走通：两名标注者建出来了，裁决页里没有标注 |
| 裁决 | 免费版没有 | 有，只处理跨度 | 有裁决页；这次没有验证到 |
| 来源追溯 | 人工标注指向来源预测，跨度编号不变，关系没有编号 | 机器标注人可追；人工采纳的预标注不能直接追 | 候选编号与来源作为字段导入，不改动的往返导出逐条保留 |
| 外发请求 | 要自己关统计、错误上报和版本检查 | 默认零外发 | 遥测可关；浏览器 2,363 个请求全部指向本机 |
| 许可证 | Apache-2.0 | GPL-3.0-or-later | Apache-2.0 |

### 4.2 关系上能否带极性、模态、时间

| 工具 | 关系上能否带字段 | 依据 |
|---|---|---|
| INCEpTION | 能。关系层可以加多个特征，类型可以是带标签集的字符串、文本、布尔、数字 | 42.5 版手册；主分支源码。字段的导入、显示与编辑已实测（锚在句子上的断言层），关系层带字段未实测，见 3.3 |
| Label Studio | 不能 | 实测：选中关系不出现任何字段控件 |
| Potato | 不能 | 实测与源码：跨度连接方案没有 `attributes` |
| doccano | 不能。关系只有起止编号和类型 | 源码 `backend/labels/models.py` |
| Prodigy | 不能。文档里的关系只有头、尾和一个标签 | [关系文档](https://prodi.gy/docs/dependencies-relations) |
| brat | 不能。属性只能挂在跨度上 | v1.3p1 的 `client/src/visualizer.js` |

现成的文本标注工具里，只查到 INCEpTION 满足。它在手册里还有两处正对着实测中的问题：弧线可以设成只在选中时才画，关系可以叠放、按特征值着色。用它时有两条事实要留意：

- 关系连的是两个跨度标注，不是实体组。断言的端点是实体组编号，所以「落到哪一条提及」仍然要先定规则。
- 一个跨度层只能接一个关系层，56 个谓词要放在同一层里用标签区分。

可视化方面，文本标注类工具的可视化受上面同一条限制。通用的图可视化库不受限：边可以带数据，并按数据改线型、颜色和文字，例如 Cytoscape.js 的边有 `line-style`（「may be solid, dotted, or dashed」）和 `line-color`，Mermaid 的流程图有带文字的虚线箭头（`A-. text .-> B`）。但图里看不到证据原文，只能当辅助视图。来源：[Cytoscape.js 文档](https://js.cytoscape.org/)、[Mermaid 流程图文档](https://mermaid.js.org/syntax/flowchart.html)。

### 4.3 导入格式的认可程度

这里关心的是：落盘格式能不能本身就是工具直接认的，或足够公认、转换起来最省事，避免「自定义格式加自写转换」。不同的工具认不同的导入格式。同时满足「公认」「关系上能带字段」「工具直接导入」的格式只查到一个：UIMA CAS。

| 格式 | 认可程度 | 关系上带字段 | 能直接导入的工具 | 现成的读写方式 |
|---|---|---|---|---|
| UIMA CAS（JSON 或 XMI） | Apache UIMA 的标准表示，有公开规格，有 Java 和 Python 两种实现 | 能 | INCEpTION。手册对 JSON 0.4.0 的说明是导入、导出都支持，且「All built-in and custom layers」 | Python 库 `dkpro-cassis`，读写 XMI 和 JSON |
| WebAnno TSV 3.x | INCEpTION 生态内的文本格式 | 能 | INCEpTION | 没有现成库 |
| brat | 轻量标注格式里最通用 | 不能，关系只有类型 | brat；INCEpTION 要打开实验开关，导入时映射到内建的跨度和关系层 | 纯文本，写起来简单 |
| Label Studio、Potato 的任务 JSON | 各工具自有 | 不能 | 各自 | 试跑里各写过一个 |

- `dkpro-cassis`：Apache-2.0，最新 0.12.0 版（2026-09-19），要求 Python 3.10 以上，自 2018 年起持续发布。自述支持「Deserializing/serializing UIMA CAS from/to XMI」「Deserializing/serializing UIMA CAS from/to JSON」「Primitive and reference features and arrays of primitives and references」。来源：[PyPI](https://pypi.org/project/dkpro-cassis/)、[接口文档](https://cassis.readthedocs.io/en/latest/api.html)。
- UIMA CAS JSON 的写法、要守的约定和它是草案格式这一点，见第 3.3 节。

## 5 自己做界面的积木

### 5.1 可嵌入的界面组件

**没有一个维护中、可直接嵌入、带关系弧线的文本标注组件。**

| 名称 | 许可证 | 最近发布 | 关系弧线 | 现状 |
|---|---|---|---|---|
| Label Studio 前端（npm 包 `@heartexlabs/label-studio`） | Apache-2.0 | 1.8.0，2023-06-06 | 有 | 官方声明自 1.11.0 起「不再作为独立库支持」；代码并回主仓库，没有公开发布的包；独立仓库已归档，最后一次推送是 2024-04-18 |
| Recogito 文本标注器（`@recogito/text-annotator`） | BSD-3-Clause | 4.3.7，2026-10-12 | 无 | 活跃；维护者明确说不支持关系：2025-02-14 回复「Relationships are not supported in the text annotator.」，2026-04-27 回复「there is no plan for a relationship feature (similar to RecogitoJS) at this point」 |
| Recogito 旧库（`recogito-js`） | BSD-3-Clause | — | 曾有 | 已废弃 |
| Annotorious（`@annotorious/annotorious`） | BSD-3-Clause | 3.10.0，2026-11-18 | 只做图像 | 活跃，不适用于文本关系 |
| brat 可视化 | 见 3.7 | 官网版本 2012 年 | 有 | 可嵌入，只用于显示；仓库 2024-07-03 之后没有推送 |

来源：npm 注册表元数据（Annotorious 的包描述是「Add image annotation functionality to any web page with a few lines of JavaScript」）；[Label Studio 自定义界面文档](https://labelstud.io/guide/frontend.html)；Recogito 文本标注器的[议题 188](https://github.com/recogito/text-annotator-js/issues/188)与[议题 257](https://github.com/recogito/text-annotator-js/issues/257)；GitHub 仓库接口（独立仓库的归档状态）。

### 5.2 Python 原生的轻量页面方案

| 名称 | 许可证 | 最新版 | 对本场景的适用性（调研代理的判断） |
|---|---|---|---|
| NiceGUI | MIT | 4.1.0，2026-11-24 | 适合：按钮和表格事件回调，自带持久化 |
| Panel | BSD | 1.11.2，2026-12-01 | 适合：表格可就地改单元格 |
| Streamlit | Apache-2.0 | 1.68.0，2026-12-01 | 可用：每次交互整个脚本重跑，状态要自己管；默认上报使用统计 |
| Gradio | Apache-2.0 | 6.33.0，2026-12-01 | 可用：逐条按钮要自己拼 |
| FastAPI 加静态 HTML | MIT | 0.165.1，2026-12-03 | 不提供界面部件，页面和保存接口全手写 |

版本与许可证取自 PyPI。

### 5.3 文献先例

用自写的轻量页面或表格审定大模型预标注的先例存在；**专门审「实体加关系」的公开先例没有查到**。下列引文均已对 arXiv 全文核实。

- factgenie（[arXiv 2407.17863](https://arxiv.org/abs/2407.17863)）：「Software-wise, factgenie is a combination of a Flask backend and an HTML-based frontend.」跨度标注。
- EASE（[arXiv 2305.14169](https://arxiv.org/abs/2305.14169)）：「provides modular annotation units for building customized annotation interfaces and also provides multiple back-end options that suggest annotations」，后端可以查询大语言模型接口。
- MSNER（[arXiv 2405.11519](https://arxiv.org/abs/2405.11519)）：「an efficient annotation tool that leverages automatic pre-annotations for faster manual refinement」。
- MEGAnno+（[arXiv 2402.18050](https://arxiv.org/abs/2402.18050)）：在笔记本里核对大模型标签，「programmatic interfaces and UI widgets」。
- 事件本体扩展（[arXiv 2306.02130](https://arxiv.org/abs/2306.02130)）：建议以 Excel 表格呈现给标注人，「as presented to the annotators in an Excel spreadsheet」。
- 对照：也有工作用现成工具，例如用 Potato 做实验界面（[arXiv 2507.15821](https://arxiv.org/abs/2507.15821)），用 brat 修正模型预标注（见 3.7）。

### 5.4 自写这条路要做的几块

候选装载（稳定编号、来源、字符偏移对回原文）；三级展示（页块、句子、候选）；四种操作（确认、修改、删除、补录）并记审定人、时间和原候选编号；本地持久化与断点续做；导出；复核视图；校验；本机启动；备份。关系弧线是可选的一块，现成的库都不提供；可以先用「主语、关系、宾语加端点高亮」代替。

## 6 判断与建议

这一章是我的判断，不是查证结果；依据是前面的第 2 到第 5 章。

### 6.1 实测说明了什么

- 通用工具的数据模型是「跨度加弧线」。实体提及（跨度加类型）它能完整表达，关系它能表达「哪两个跨度、什么谓词、哪个方向」。它表达不了的是：关系上的限定字段；把两份候选并成一行来裁；按句子组织工作单位。
- 这三点恰好是 [12-02 调研](2026-12-02-llm-preannotation-gold-adjudication-survey.md) 建议的审定流程要改的地方（按原文片段审定、可改可补；实体层先定）。所以问题不在于选哪一个工具，而在于工具的工作对象和审定对象对不上。
- 导入本身已经不是障碍：两个试跑的转换脚本各两三百行，字符偏移可靠。
- 密度和落点是数据带来的：每块约 60 条关系，总是把弧线全画出来的界面读不了（INCEpTION 可以设成选中才画，未实测；它实测时不画弧线、把候选锚在句子上，同样不好读）；实体组到提及的落点，换工具也解决不了，改成按统一实体编号审定才能绕开。

### 6.2 三条路

| 路 | 适合什么 | 代价与限制 |
|---|---|---|
| 自写专用页面 | 按「页块、句子、候选」三级审断言：确认、改写、删除、补录、合并两稿，带来源标记，直接产出交给 `build-gold` 的文件 | 第 5.4 节列的几块都要自己写；关系用「主语、谓词、宾语」一行来表示，不画弧线；多人的分工和复核流程要自己设计 |
| 现成工具只管实体层 | 实体提及和类型由两三个人各自核对，工具负责并排与合并；断言层仍在表格或专用页面里做 | 要写导入和导出两个脚本；Potato 的裁决页可以直接用，Label Studio 免费版没有裁决；关系和限定字段不进工具 |
| INCEpTION | 想全程用现成工具，并且需要多人裁决；它是查到的唯一能在关系上带限定字段的工具 | 已实测：导入可行（先导类型系统，再导文档）；同句叠放的候选显示成被截断的横条，不好读；两份草稿的并排裁决没有走通；每个跨度层只能接一个关系层（有实验开关可放开）；关系连的是跨度标注，端点落点问题仍在 |

### 6.3 我的建议

- **主路线走自写专用页面。** 理由有三：审定对象是带限定的断言，两个实测的工具都在同样的地方表达不了；两份候选要并起来裁，两个工具都做不到带着关系并排；每块约 60 条关系的密度下，按句子分组的列表比弧线可读。先例见第 5.3 节，框架见第 5.2 节。
- **如果决定用工具只做实体层**，免费的首选 Potato：活跃、默认零外发、有裁决页、预标注可以直接改、布局可改。Label Studio 适合「一个人、对着一份预测核对跨度」的情形，来源追溯比 Potato 清楚，但要自己关统计与上报，默认配置在 Windows 上起不来。
- **INCEpTION 实测之后，不建议把断言层的审定交给它。** 导入这一环是通的：把类型系统写成 UIMA TypeSystem XML 先导入层，再把每个页块写成一份 UIMA CAS JSON 导入，不需要自写转换，不改动的往返导出逐条一致。卡住的是另外两件事：同一句上叠放的候选在它的编辑器里显示成被截断的横条，主语和宾语看不全；两份草稿作为两个标注者带进去之后裁决页是空的，并排裁决没有走通（见第 3.3 节）。实测验证了下面一点设计上的考虑，另有一点仍然只是推断：
  - 端点：关系连的是跨度标注而不是实体组，「落到哪一条提及」仍要先定规则。
  - 建模（部分已验证）：把每条断言做成锚在所在句子上的跨度标注，谓词、极性、模态、时间做成它的特征，断言只记统一实体编号、不连到具体提及——这一种已实测能导入、能编辑。把主语和宾语用两个「槽位特征」指向实体跨度的做法没有验证。手册写明槽位特征把标注连到别的跨度上，并以弧线显示（「Not all arcs displayed in the annotation view are belonging to chain or relation layers. Some are induced by Link Features.」）。这样审定单位天然是证据片段，与 12-02 调研的建议一致。
  - 落盘格式（已按实测修订）：类型系统写一份；管线把每个页块写成一个 CAS 文件，实体提及是一个跨度层，断言是锚在句子上的另一个跨度层；人工审定的结果记成一份独立的审定记录，金标表由候选文件加审定记录生成。导入环节没有自写转换，代价是 `expkit/synth` 里读 CSV 的比对与建库步骤要改成读 CAS。
- **动手之前要先定三件事，都是你的决定**（第 1、2 两项已定，见设计说明 `docs/superpowers/specs/2026-12-05-gold-candidates-and-passage-adjudication-design.md`；第 3 项等做界面时再定）：
  1. 审定单位按行还是按原文片段。（2026-12-05 用户已定：按原文片段，两份草稿只当候选来源。）
  2. 实体组到提及的落点规则。实测中约三分之一的端点要靠兜底规则；或者改成按统一实体编号审定，不落到具体提及。（设计说明采用后一种。）
  3. 限定字段要不要在界面里改。不改的话，界面可以简单很多，限定字段留在表格里处理。
- **无论走哪条路都适用的一条：** 预填的候选会被盲目接受。Potato 的官方指南提醒「annotators rubber-stamp the model's suggestions, importing its errors into your "gold" data」，并建议留一部分不加预标注的页块来量一致性。这与 12-02 调研里 LAPras 一文的实验结果方向一致。

## 7 证据限度与没查到的

- **取数来源与日期**：案头核实做于 2026-12-03 和 2026-12-04。星数、推送时间、归档状态和发布记录取自 GitHub 接口的原始返回；版本、发布时间和许可证取自 PyPI 与 npm 注册表的元数据；引文都对过原页面、原源码或论文全文。
- **取数通道的限度**：本机连不上 github.com 和 raw.githubusercontent.com，GitHub 接口的匿名额度又几次用尽，所以源码和接口数据有一部分是经镜像站和读取通道从服务端取的。brat 仓库里的许可证文件没能取到，它的许可证以官网首页的声明为依据。
- **仍只由调研代理读到的**：doccano 的「共享标注」开关。没有细查的有：TeamTat、Universal Data Tool，以及 Labelbox、John Snow Labs、SuperAnnotate 等商业平台能不能给关系挂属性；Wikibase 一类按「陈述」组织关系的编辑器，它不是文内标注工具。
- **实测的范围**：Label Studio 与 Potato 的两次实测都只用了第 7 章的 20 个页块和对应的草稿。两份草稿覆盖两章共 32 个页块，第 15 章的 12 块没有进实测，所以偏移核对的结论只对第 7 章成立。Label Studio 与 Potato 的界面只看了一个页块（`chp-7:07_CHP-7:l115-139`，两份草稿在这块上分别是 40 条和 62 条关系）。INCEpTION 的实测只导入了一个页块（`chp-7:07_CHP-7:l209-231`，两稿并集 58 条断言），界面上看的是标注页与一次空的裁决页。版本各一个：Label Studio 1.23.2、Potato 2.15.0、INCEpTION 42.5。读回和导出的比对用脚本做，界面上的判断依据是无头浏览器的截图。
- **没有量的东西**：没有量人审一个页块要花多久，也没有比较「带预标注」和「不带预标注」的差别；文中的安装和导入耗时都是机器耗时。
- **没有实测的**：INCEpTION 的关系层带字段、最密页块的可读性、裁决页上两份草稿并排（归档导入后裁决页为空，没有走通）、做过改动之后的导出；它在裁决页上的行为仍以 12-02 调研第 7 节的文档阅读为准。Prodigy 是商业软件，只读了文档。
- **试跑留下的东西**：脚本、截图、接口响应、日志和各一份报告都在仓库之外的临时目录，`%TEMP%\pnp-ls-trial-20261204\`（约 1.5 GB）和 `%TEMP%\pnp-potato-trial-20261204\`（约 0.4 GB），另有核对 JSON CAS 用的小目录 `%TEMP%\pnp-cassis-check-20261204\`（约 13 MB），系统清理临时文件时会一起消失。INCEpTION 试跑的目录是 `%TEMP%\pnp-inceptron-spike-20261204\`（约 611 MB，含书稿文本副本；这次设了 `PLAYWRIGHT_BROWSERS_PATH`，没有再写共享缓存），另在本机 Docker 里留下镜像 `ghcr.io/inception-project/inception:42.5`（1.03 GB）。前两次试跑有两处越出了临时目录：Potato 试跑把 Chromium 装进了本机共享的 Playwright 浏览器缓存（约 745 MB，仍在），Playwright 顺带清掉了一份它判定无人使用的旧版 `chromium-1223`（本机登记在册的 Playwright 安装没有一个需要这个版本）；Label Studio 试跑在用户目录下留了一个只含自动编号文件的文件夹，复核时已删除。复现时要把浏览器目录也指到临时目录（设置 `PLAYWRIGHT_BROWSERS_PATH`）。
