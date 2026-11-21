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
