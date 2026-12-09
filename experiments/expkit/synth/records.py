"""审定记录（设计说明 4.5）：人对每一条候选做的决定，一行一条，只追加。

记录有两个来源：各页的文件 `adjudication-pages/<页块>.jsonl`（由 INCEpTION 的导出转成，重新导出后整页替换）与主记录文件
`adjudication-record.jsonl`（手工追加）。读入时先读各页的文件、再读主记录文件，所以主记录文件里对同一对象的决定排在后面、以它为准。

每条记录带 `object`（对象编号）、`action`（动作）、`by`（审定人）、`at`（时间）和这个动作的附带内容。对象编号的写法说明它是什么：
断言 `{页块}:{编号}`、实体 `{页块}:e{编号}`、提及 `{页块}:m{编号}`，人工补录的分别是 `n`、`ne`、`nm`，池化的是 `p`、`pe`。
这里只管结构；引用了不存在的编号由建库时（`gold_build`）报错。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator, model_validator

from experiments.expkit.entity_types import MENTION_TYPE_ALLOWED
from experiments.expkit.gold import page_order
from experiments.expkit.synth.candidates.schemas import (
    QualifiersOut,
    StatementOut,
    looks_like_entity_id,
    pydantic_problems,
)

PAGES_SUBDIR = "adjudication-pages"
MAIN_FILE = "adjudication-record.jsonl"

ACTIONS = ("keep", "edit", "drop", "add", "merge", "keep_apart", "detach", "set_type", "rename", "move")
#: 每一种对象上可以做的动作
ACTIONS_BY_KIND = {
    "statement": ("keep", "edit", "drop", "add"),
    "entity": ("merge", "keep_apart", "detach", "set_type", "rename", "drop", "add"),
    "mention": ("drop", "move", "add"),
}
KIND_NAME = {"statement": "断言", "entity": "实体", "mention": "提及"}

_ID_RE = re.compile(r"^c\d+-\d+:(ne|pe|nm|n|p|e|m)?(\d+)$")
_PAGE_FILE_RE = re.compile(r"^c\d+-\d+\.jsonl$")
_KIND_BY_PREFIX = {"": "statement", "n": "statement", "p": "statement",
                   "e": "entity", "ne": "entity", "pe": "entity", "m": "mention", "nm": "mention"}


def kind_of(object_id: str) -> str:
    """对象编号说明它是什么：statement、entity 或 mention。"""
    match = _ID_RE.fullmatch(object_id) if isinstance(object_id, str) else None
    if not match:
        raise ValueError(f"对象编号 {object_id!r} 须形如「页块:编号」（如 c7-10:e7、c7-10:010）")
    return _KIND_BY_PREFIX[match.group(1) or ""]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class StatementContent(StatementOut):
    """补录的一条断言。`context` 可选：证据引文在页块里出现多处时，给一段包含它的原文上下文来指明是哪一处。"""
    context: str | None = None

    @field_validator("context")
    @classmethod
    def _context_contains_evidence(cls, v, info):
        evidence = info.data.get("evidence")
        if v and evidence and evidence not in v:
            raise ValueError("上下文须包含证据引文")
        return v


class StatementSet(_Model):
    """改写时要换掉的字段：给了哪个换哪个，`qualifiers` 整体替换；至少给一项。"""
    subject: str | None = Field(default=None, min_length=1)
    predicate: str | None = Field(default=None, min_length=1)
    object: str | None = Field(default=None, min_length=1)
    kind: Literal["relation", "attribute"] | None = None
    qualifiers: QualifiersOut | None = None
    evidence: str | None = Field(default=None, min_length=1)
    context: str | None = None

    @field_validator("subject")
    @classmethod
    def _lower_subject(cls, v):
        return v.lower() if v else v

    @field_validator("object")
    @classmethod
    def _lower_entity_id(cls, v):
        return v.lower() if v and looks_like_entity_id(v) else v

    @field_validator("context")
    @classmethod
    def _context_contains_evidence(cls, v, info):
        evidence = info.data.get("evidence")
        if v and evidence and evidence not in v:
            raise ValueError("上下文须包含证据引文")
        return v

    @model_validator(mode="after")
    def _at_least_one(self):
        if not any(getattr(self, name) is not None for name in ("subject", "predicate", "object", "kind", "qualifiers", "evidence")):
            raise ValueError("改写至少要给出一个要换的字段")
        return self


class MentionQuote(_Model):
    """补录的一处提及：原文引文，可选的上下文（引文在页块里出现多处时用来指明是哪一处）。"""
    text: str = Field(min_length=1)
    context: str | None = None

    @field_validator("context")
    @classmethod
    def _context_contains_text(cls, v, info):
        text = info.data.get("text")
        if v and text and text not in v:
            raise ValueError("上下文须包含提及文字")
        return v


class EntityContent(_Model):
    """补录的一个实体：名称、类型，可附带若干处提及。"""
    name: str = Field(min_length=1)
    type: str
    mentions: list[MentionQuote] = Field(default_factory=list)

    @field_validator("type")
    @classmethod
    def _type_allowed(cls, v: str) -> str:
        if v not in MENTION_TYPE_ALLOWED:
            raise ValueError("类型须为九类之一或 other")
        return v


class MentionContent(MentionQuote):
    """补录的一处提及，归到一个已存在的实体。"""
    entity: str = Field(min_length=1)


class _Record(_Model):
    object: str = Field(min_length=1)
    by: str = Field(min_length=1)
    at: str = Field(min_length=1)
    #: 读入顺序，从 1 起；建库靠它判断一条决定是不是排在某次迁走提及之后
    index: int = 0
    #: 这条记录在哪个文件的第几行，报错时用
    where: str = ""

    @property
    def object_kind(self) -> str:
        return kind_of(self.object)


class Keep(_Record):
    action: Literal["keep"]


class Edit(_Record):
    action: Literal["edit"]
    set: StatementSet


class Drop(_Record):
    action: Literal["drop"]


class Add(_Record):
    """补录：断言、实体（可带提及）或提及三选一。"""
    action: Literal["add"]
    statement: StatementContent | None = None
    entity: EntityContent | None = None
    mention: MentionContent | None = None

    @model_validator(mode="after")
    def _exactly_one(self):
        given = [name for name in ("statement", "entity", "mention") if getattr(self, name) is not None]
        if len(given) != 1:
            raise ValueError(f"补录须恰好在 statement、entity、mention 三项里给一项（现在是 {given}）")
        return self


class Merge(_Record):
    action: Literal["merge"]
    into: str = Field(min_length=1)


class KeepApart(_Record):
    action: Literal["keep_apart"]
    from_entity: str = Field(min_length=1, alias="from")


class Detach(_Record):
    action: Literal["detach"]


class SetType(_Record):
    action: Literal["set_type"]
    type: str

    @field_validator("type")
    @classmethod
    def _type_allowed(cls, v: str) -> str:
        if v not in MENTION_TYPE_ALLOWED:
            raise ValueError("类型须为九类之一或 other")
        return v


class Rename(_Record):
    action: Literal["rename"]
    name: str = Field(min_length=1)


class Move(_Record):
    action: Literal["move"]
    to: str = Field(min_length=1)


Record = Annotated[
    Keep | Edit | Drop | Add | Merge | KeepApart | Detach | SetType | Rename | Move,
    Field(discriminator="action"),
]
_ADAPTER: TypeAdapter = TypeAdapter(Record)


def parse_record(obj: dict, *, where: str, index: int = 1) -> Keep | Edit | Drop | Add | Merge | KeepApart | Detach | SetType | Rename | Move:
    """校验一条记录（字典）。不合用就抛 ValueError，说明里带上它在哪一行、是什么动作、哪里不对。"""
    if not isinstance(obj, dict):
        raise ValueError(f"{where}：审定记录须是一个对象")
    try:
        record = _ADAPTER.validate_python({**obj, "index": index, "where": where})
    except ValidationError as exc:
        raise ValueError(f"{where}：{obj.get('action')} 记录不合用：{'；'.join(pydantic_problems(exc))}") from None
    try:
        kind = kind_of(record.object)
    except ValueError as exc:
        raise ValueError(f"{where}：{exc}") from None
    if record.action not in ACTIONS_BY_KIND[kind]:
        raise ValueError(f"{where}：{record.object} 是{KIND_NAME[kind]}的编号，不能用 {record.action}")
    return record


def load_records(record_dir: Path) -> list[Record]:
    """读一个审定记录目录：先各页的文件（按页块先后），再主记录文件。目录里两处都没有文件返回空表；目录不存在报错点名。"""
    record_dir = Path(record_dir)
    if not record_dir.is_dir():
        raise FileNotFoundError(f"审定记录目录不存在：{record_dir}")
    pages_dir = record_dir / PAGES_SUBDIR
    sources = sorted(pages_dir.glob("*.jsonl")) if pages_dir.is_dir() else []
    for path in sources:
        if not _PAGE_FILE_RE.fullmatch(path.name):
            raise ValueError(f"{path}：各页的记录文件须以页块编号命名（如 c7-10.jsonl），请把它移出 {PAGES_SUBDIR} 或改名")
    sources.sort(key=lambda p: page_order(p.stem))
    if (record_dir / MAIN_FILE).is_file():
        sources.append(record_dir / MAIN_FILE)
    records: list[Record] = []
    for path in sources:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            where = f"{path.parent.name}/{path.name}:{number}" if path.parent == pages_dir else f"{path.name}:{number}"
            try:
                obj = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{where} 不是合法的 JSON：{exc}") from None
            records.append(parse_record(obj, where=where, index=len(records) + 1))
    return records


def write_page_records(record_dir: Path, page: str, records: list[dict]) -> Path:
    """写某一页的记录文件（整页替换）。"""
    path = Path(record_dir) / PAGES_SUBDIR / f"{page}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8")
    return path
