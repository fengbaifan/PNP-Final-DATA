"""E1 目标实体类型词表（单一来源）：九类纯标签。

来源为 01-domain/taxonomy-registry.md 的 type 键（spec §5.1/§5.2 公平性
控制）。消费方：
- runners/common.py 再导出（GraphRAG 经 settings.yaml entity_types、LightRAG 经
  entity_types_guidance() 注入框架索引——只传标签不传释义，边界规则是
  Ours-*处理变量，不进框架基线）；
- expkit/synth/preannotate 的 extract_windows（2026-11-20 用户裁决：
  金标草稿预标注注入同一词表并对输出做枚举校验——标注必须对齐抽取
  目标；无法归入九类的有意义对象不丢不塞，type 填 "other" 待人工裁决）。
"""
from __future__ import annotations

ENTITY_TYPE_LABELS: tuple[str, ...] = (
    "person", "family", "institution", "place",
    "work", "archive", "term", "procedure", "event",
)

# 预标注 mention type 的合法值 = 九类 + 待决出口 other（与 B 系注入的
# 纯标签不同侧：这里是金标草稿的目标口径，other 是"记录待决"机制）。
MENTION_TYPE_ALLOWED: frozenset[str] = frozenset(ENTITY_TYPE_LABELS) | {"other"}
