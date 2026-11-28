# 预标注真实 API 小冒烟记录（计划 4 · Task 14）

日期：2026-11-06。驱动脚本 `experiments/.work/smoke/run_phase0_smoke.py`
（不入库，gitignored）；产物在 `experiments/.work/smoke/phase0/`。角色
draft_a（deepseek 占位）。预算 ≤¥1，实际 **¥0.1006**。密钥只走环境
变量（configs/.env 经 envload 物化；脚本不打印密钥值）。

## 步骤与结果

| 步骤 | 内容 | 结果 |
|---|---|---|
| 1 原文窗口 | `text_windows` 第 7 章 n_segments=1（离线） | 段 `chp-7:07_CHP-7_intro:l11-15`，374 字符 |
| 2 窗口抽取 | `extract_windows` 真跑该段 | mentions 21 行 / statements 2 行 / relations 8 行；span 越界 0；1 次调用 |
| 3 审计填充 | `fill_audit` 真跑 audit/relations.csv 前 2 行 | 2 行全部一次通过枚举校验（verdict=accept ×2），重试用尽后仍非法字段 0；2 次调用 |

成本：extract ¥0.0947（316 in / 11,753 out——大 JSON 输出主导）、audit
¥0.0060（1,185 / 450）、合计 ¥0.1006。全程无异常、无重试触发。

## 预检发现并修复：cost_row 接口适配

冒烟预检发现 `preannotate._cost` 原按 FakeClient 签名 `(usage, **kw)` 调用，
而真实 `ChatClient.cost_row` 必填 `(usage, system, run_id, stage, seconds)`——
已改为关键字调用（两侧兼容）并给 chat 调用加计时（seconds 入成本行）。
单测（FakeClient 注入）不受伤；此为冒烟的第一个产出（接口假设核验）。

## 装置发现（待 0b 前裁决，不在本任务改）

1. **类型词表未注入 extract 提示词**：模型自由输出 PER/DATE/MISC 等
   CoNLL 风格类型，非本项目九类词表（person/institution/family/place/
   work/event/term/archive/procedure）。diff_windows 的 mentions 规范化键只用
   mention_text，不影响对齐；但转正式金标前需二选一：extract.md 注入
   九类词表，或加类型映射层。RUNBOOK-0b 第 2 步执行前裁决。
   → **已裁决并实现（2026-11-20，用户裁决：注入）**：extract.md 注入
   九类词表（`expkit/entity_types.py` 单一来源）+ 输出枚举校验（词表外
   重试一次、仍非法置空计数入 `type_invalid`；无法归类填 `other` 待决）；
   同日第二项用户裁决补 **few-shot 人造短文示例**（非两章原文，防标注
   污染；自洽性由单测守卫）。
   本页冒烟产物对应旧无词表提示词，接口验证结论仍有效；真实 0b 重跑
   即新提示词。
2. **窗口抽取的关系谓词为自由文本**（"of"/"reported to" 等）：符合穷尽层
   设计（relations 审计层的 predicate_ok 裁决即为此设），与 E1 的
   predicates.json 映射口径分离，无需改。
3. **输出 token 主导成本**：单段抽取 11,753 out tokens（¥0.095）——
   0b 全量两章 ×40 段 ×双模型 ×（抽取+五层审计）成本预估须按此量级
   外推（约 ¥8–15/章/角色量级），排期时纳入降级预案参考。

数字仅为装置验证，不进论文。

---

# 2026-11-21 draft_b claude -p 通道真连冒烟（方法异构双草稿装置）

日期：2026-11-21。驱动脚本 `experiments/.work/smoke/run_draftb_claude_smoke.py`
（不入库，gitignored）；产物在 `experiments/.work/smoke/phase0-claude/`。角色
draft_b（本机 claude -p 零工具无头，模型 glm-5.3，¥/1M in/out=8/28，经
`expkit/runtime/claude_cli.py`）。窗口段与 2026-11-06 旧冒烟（draft_a
deepseek）同段对位；提示词已换 schema v2，抽取数字不直接可比。

## 步骤与结果

| 步骤 | 内容 | 结果 |
|---|---|---|
| 1 子集 | windows-ch7 第 1 段（374 字符）+ 审计五层各 1 行 | 段 `chp-7:07_CHP-7_intro:l11-15`（同旧冒烟） |
| 2 窗口抽取 | `extract_windows` 真跑，1 次调用未触发重试 | mentions 14 行 / statements 10 行；span 越界 0；invalid 六类全 0；列名与 EXTRACT_COLUMNS 一致；谓词受控（quoted_in/authored_by；unmapped+pred_free 正确配对）；2549 in / 21,549 out / 302.6s / **¥0.6238** |
| 3 审计填充 | `fill_audit` 五层各 1 行 | 判定字段全部合法；4/5 层重试一次后仍有 1 个非法字段（置空计数，见发现 2）、fields 层一次通过；17.7–51.7s/行 |

成本合计 **¥0.7398**（extract 0.6238 + audit 0.1160）。全程无异常。
usd 与 8/28 单价精确对账通过（如 extract = 2549×8/1M + 21549×28/1M）。

## 预检发现并修复：Windows npm 垫片拉起

首跑 `FileNotFoundError (WinError 2)`：本机 claude 为 npm 安装的
`claude.CMD` 垫片（`%APPDATA%\Roaming\npm\`），Git Bash 可执行而
CreateProcess（shell=False）不能直接跑 .cmd。已修：`claude_cli._resolve_cli`
解析 which 真实路径，`.cmd`/`.bat` 经 `ComSpec /d /s /c` 转发（提示词走
stdin 不进命令行，无批处理转义面）；补单测 `test_cmd_shim_launches_
via_comspec`。与 2026-11-06 冒烟发现 cost_row 接口适配同性质：单测
monkeypatch 探不出的真实环境契约。

## 装置发现（待 0b 前裁决，不在本次改）

1. **通道墙钟显著长于单发 API**：extract 单调用 302.6s（21.5K out）、
   audit 单调用 17–25s（glm 经 claude 无头通道）。0b 顺序执行全量
   （37 段 + 1250 行）预估 ≈18–20h 墙钟、≈¥50–65——draft_b 排期按
   此口径，必要时分层并行。
2. **glm-5.3 倾向填 audit_note 自由文本**：该字段各层枚举均为 `[""]`
   （非空即非法），4/5 层因此触发反馈重试一次、仍非空被置空计 invalid——
   判定字段本身全合法，属模型风格而非契约违约。选项：(a) 维持现状
   （备注本就不要求，代价 = 审计行双倍调用）；(b) `fill_audit` 对 `[""]`
   字段跳过枚举校验、保留模型备注（1a 人工可读；diff 仍只比枚举字段，
   比对语义不破坏）。
3. **重试行的成本行只记末次 usage**：`_chat_until_ok` 无论重试成败只返回
   末次调用的 tokens（秒数已累计、tokens 未累计），首调 tokens 不入
   cost.jsonl——两侧通病，draft_b 重试率高时 0b 台账系统性低估。
   修复约 3 行（逐次累加 usage），待与发现 2 一并裁决。（2026-11-21 注：
   已随并行化落地修复——usage 跨尝试累加，见 preannotate.py
   _chat_until_ok。）

数字仅为装置验证，不进论文。
