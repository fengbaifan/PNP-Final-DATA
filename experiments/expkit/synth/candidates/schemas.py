"""两个抽取步骤的模型输出结构（pydantic）：既是校验，也能导出 JSON Schema 交给模型接口。

抽实体一步输出 MentionsOutput（提及清单），抽断言一步输出 StatementsOutput（断言清单）。
模型解析用 json_repair，几乎不会解析失败，所以合不合用全靠这里：多出字段、类型不对、组号不规范、
上下文不含提及文字、宾语该是编号却不是，都在这里挡下来，写成的说明会原样反馈给模型重试。
"""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from experiments.expkit.entity_types import MENTION_TYPE_ALLOWED

#: 限定只有这六个键。前三个是范围上的限定，后三个是认识上的限定。
QUALIFIER_KEYS = ("time", "role", "scope", "polarity", "modality", "attribution")
#: 等于「没写」的取值：没写 polarity 就是肯定，没写 modality 就是作者直陈。
_QUALIFIER_DEFAULTS = {"polarity": "affirmed", "modality": "stated"}

_GROUP_RE = re.compile(r"^g\d+$")
_ENTITY_ID_RE = re.compile(r"^e\d+$", re.IGNORECASE)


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
            if getattr(self, k) not in (None, "") and getattr(self, k) != _QUALIFIER_DEFAULTS.get(k)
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
        return v.lower() if _ENTITY_ID_RE.fullmatch(v) else v

    @field_validator("qualifiers", mode="before")
    @classmethod
    def _null_is_empty(cls, v):
        return {} if v is None else v


class StatementsOutput(_Output):
    statements: list[StatementOut]


def looks_like_entity_id(value: str) -> bool:
    """一个字符串长得像实体编号（如 e18、E3）。"""
    return bool(_ENTITY_ID_RE.fullmatch(value))
