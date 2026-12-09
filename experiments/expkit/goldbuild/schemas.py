"""模型输出与审定补录共用的 pydantic 结构：既是校验，也能导出 JSON Schema 交给模型接口。

抽实体一步输出 MentionsOutput（提及清单），抽断言一步输出 StatementsOutput（断言清单）；
审定记录（`adjudication.records`）复用这里的 `QualifiersOut`、`StatementOut` 与 `pydantic_problems`。
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from experiments.expkit.entity_types import MENTION_TYPE_ALLOWED
from experiments.expkit.gold import (
    QUALIFIER_DEFAULTS,
    QUALIFIER_KEYS,
    looks_like_entity_id,
)

_GROUP_RE = re.compile(r"^g\d+$")


def pydantic_problems(exc: ValidationError, limit: int = 10) -> list[str]:
    """把结构校验的错误写成一行一条「字段路径: 说明」，按字段定义顺序，最多 limit 条。

    pydantic 给自定义校验器的说明加前缀「Value error, 」，这里去掉，让反馈给模型的文字直接可读。
    """
    return [
        f"{'.'.join(str(x) for x in err['loc'])}: {str(err['msg']).removeprefix('Value error, ')}"
        for err in exc.errors()[:limit]
    ]


class _Output(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class QualifiersOut(_Output):
    """限定：只记原文明确写出来的；空字符串当作没写。"""
    time: str | None = None
    role: str | None = None
    scope: str | None = None
    polarity: Literal["affirmed", "negated"] | None = None
    modality: Literal["stated", "uncertain", "attributed_claim", "hypothetical"] | None = None
    attribution: str | None = None

    @field_validator("time", "role", "scope", "polarity", "modality", "attribution", mode="before")
    @classmethod
    def _blank_is_absent(cls, v):
        return None if isinstance(v, str) and not v.strip() else v

    def given(self) -> dict[str, str]:
        """落盘时留下的限定：有值、且不是默认值的那些键，按固定顺序。"""
        return {
            k: getattr(self, k)
            for k in QUALIFIER_KEYS
            if getattr(self, k) not in (None, "") and getattr(self, k) != QUALIFIER_DEFAULTS.get(k)
        }


class MentionOut(_Output):
    """一处实体提及的原始输出：原文逐字子串、类型、页内临时组号、必填的上下文。"""
    text: str = Field(min_length=1)
    type: str
    group: str
    context: str = Field(min_length=1)

    @field_validator("type")
    @classmethod
    def _type_allowed(cls, v: str) -> str:
        if v not in MENTION_TYPE_ALLOWED:
            raise ValueError("类型须为九类之一或 other")
        return v

    @field_validator("group")
    @classmethod
    def _group_shape(cls, v: str) -> str:
        v = v.lower()
        if not _GROUP_RE.fullmatch(v):
            raise ValueError("组号须形如 g1、g2……")
        return v

    @field_validator("context")
    @classmethod
    def _context_contains_text(cls, v: str, info) -> str:
        text = info.data.get("text")
        if isinstance(text, str) and text not in v:
            raise ValueError("上下文须包含提及文字")
        return v


class MentionsOutput(_Output):
    mentions: list[MentionOut]


class StatementOut(_Output):
    """一条断言的原始输出。kind 说明宾语是什么：relation 是宾语实体的编号，attribute 是属性值的原文。"""
    subject: str = Field(min_length=1)
    predicate: str = Field(min_length=1)
    object: str = Field(min_length=1)
    kind: Literal["relation", "attribute"]
    qualifiers: QualifiersOut = Field(default_factory=QualifiersOut)
    evidence: str = Field(min_length=1)

    @field_validator("subject")
    @classmethod
    def _lower_subject(cls, v: str) -> str:
        return v.lower()

    @field_validator("object")
    @classmethod
    def _lower_entity_id(cls, v: str) -> str:
        return v.lower() if looks_like_entity_id(v) else v

    @field_validator("qualifiers", mode="before")
    @classmethod
    def _null_is_empty(cls, v):
        return {} if v is None else v


class StatementsOutput(_Output):
    statements: list[StatementOut]
