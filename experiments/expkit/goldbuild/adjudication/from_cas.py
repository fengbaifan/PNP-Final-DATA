"""把在 INCEpTION 里审过的页块（导出的 UIMA CAS JSON）转成审定记录（设计说明 4.8「在 INCEpTION 里审定」）。

候选经 `adjudication.to_cas.export_page` 导进标注工具，人在里面处置，导出之后由这里转成设计说明 4.5 的审定记录：

- 候选断言：找不到了的记 `drop`；`kind`、主语、谓词、宾语、六个限定、证据引文有任何不同的记 `edit`（`set` 里只放改过的字段）；
  没改而勾了 `keep` 的记 `keep`；没改也没勾的不产生记录，建库时按页块报出来。编号栏空着的新断言记 `add`，编号顺次起 `{页块}:n{k}`。
- 提及：不见了的记 `drop`；`entity` 变了的记 `move`；编号栏空着的新提及记 `add`，它的 `entity` 是没见过的编号时，先给那个新实体记 `add`。
- 实体剩下的提及里 `entity_type` 只有一种非空取值、且与候选里不同，记 `set_type`；出现不止一种就报错。
- 合并建议：勾了 `merge` 记 `merge`（`second` 并入 `first`），勾了 `keep_apart` 记 `keep_apart`，都勾了报错。

记录的先后：迁走或删掉提及的记录排在断言决定的前面。导出文件里没有每条操作的时间，分不清勾选、改动与迁走的先后，
所以一处提及被迁走或删掉之后，证据盖到这处文字、却还以它原来所属的实体为主宾的断言，勾选与改动都不转成记录——
建库时按「还没有决定」点名，审定人核对之后在主记录文件里补一条；改写时已经把主宾换成别的实体的，算一次新的决定，照常转成 `edit`。
"""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cassis import load_cas_from_json

from experiments.expkit.entity_types import MENTION_TYPE_ALLOWED
from experiments.expkit.gold import QUALIFIER_KEYS
from experiments.expkit.goldbuild.adjudication.to_cas import MENTION_TYPE, STATEMENT_TYPE, SUGGESTION_TYPE
from experiments.expkit.goldbuild.grounding import find_all_offsets

KINDS = ("relation", "attribute")
_NEW_ENTITY_RE = re.compile(r"^c\d+-\d+:ne\d+$")
#: 找上下文时向两边各扩多少个字符，依次试过去
_GROWTH = (0, 20, 40, 80, 160, 320, 640)


class CasRecordError(ValueError):
    """导出的文件转不成审定记录：正文被改过、编号对不上、必填的栏空着、自相矛盾。"""


@dataclass(frozen=True)
class RecordStamp:
    """审定记录的署名与时间戳。"""

    by: str
    at: str

    def make(self, action: str, object_id: str, **payload: Any) -> dict[str, Any]:
        return {"object": object_id, "action": action, "by": self.by, "at": self.at, **payload}


def _text(value: Any) -> str:
    return (value or "").strip()


def _annotation_order(annotation: Any) -> tuple[int, int, str]:
    return (annotation.begin, annotation.end, _text(annotation.id))


def _hits(text: str, quote: str) -> list[tuple[int, int]]:
    return find_all_offsets(text, quote) if quote else []


def _context_for(text: str, start: int, end: int, annotation_begin: int, annotation_end: int) -> str | None:
    """这段文字在正文里出现多处时，给出一段恰好只包含这一处的上下文；只有一处时返回 None。

    先看标注所盖的范围（断言标注盖的是一句话）；这其内也不止一处时，以这处文字为中心向两边各扩一些字符，直到只剩这一处。
    """
    quote = text[start:end]
    hits = _hits(text, quote)
    if len(hits) <= 1:
        return None
    context = text[annotation_begin:annotation_end]
    if sum(1 for s, e in hits if annotation_begin <= s and e <= annotation_end) == 1:
        return context
    for growth in _GROWTH:
        left, right = max(0, start - growth), min(len(text), end + growth)
        if sum(1 for s, e in hits if left <= s and e <= right) == 1 and len(_hits(text, text[left:right])) == 1:
            return text[left:right]
    return None


def _expected_mentions(candidate: dict[str, Any]) -> dict[str, tuple[str, int, int]]:
    """候选里的提及：{提及编号: (所属实体编号, 起点, 终点)}。"""
    return {m["id"]: (entity["id"], m["start"], m["end"])
            for entity in candidate["entities"] for m in entity["mentions"]}


def _disturbed_mentions(candidate: dict[str, Any], mentions: Sequence[Any]) -> list[tuple[int, int, str]]:
    """这一页里被迁走或删掉的提及：它们原来的位置与原来所属的实体，[(起点, 终点, 实体编号)]。"""
    expected = _expected_mentions(candidate)
    kept = set()
    disturbed = []
    for annotation in mentions:
        mention_id = _text(annotation.id)
        if mention_id not in expected:
            continue
        kept.add(mention_id)
        if _text(annotation.entity) != expected[mention_id][0]:
            disturbed.append((*expected[mention_id][1:], expected[mention_id][0]))
    disturbed.extend((*start_end, owner) for mention_id, (owner, *start_end) in expected.items()
                     if mention_id not in kept)
    return disturbed


def _pinned_span(
    text: str,
    quote: str,
    hits: list[tuple[int, int]],
    annotation: Any,
    page: str,
    what: str,
) -> tuple[int, int, str | None]:
    """引文在页内的位置；出现多处时用标注所盖的那一句（或向两边扩展出的上下文）指明是哪一处，返回 (起点, 终点, 上下文)。
    只有一处时上下文为 None；筛不出唯一的一处就报错点名，不带着一处不明的证据去建库。"""
    if len(hits) == 1:
        return hits[0][0], hits[0][1], None
    context = _context_for(text, hits[0][0], hits[0][1], annotation.begin, annotation.end)
    inside = []
    if context is not None:
        places = _hits(text, context)
        inside = [(start, end) for start, end in hits if any(cs <= start and end <= ce for cs, ce in places)]
    if len(inside) != 1:
        raise CasRecordError(
            f"{page}：{what}证据引文「{quote}」在正文里有 {len(hits)} 处，连标注所盖的那一句里也不止一处，定位不了；"
            "请把引文写到只剩一处")
    return inside[0][0], inside[0][1], context


def _statement_records(
    candidate: dict[str, Any],
    statements: Sequence[Any],
    text: str,
    page: str,
    stamp: RecordStamp,
    disturbed: list[tuple[int, int, str]],
) -> list[dict[str, Any]]:
    expected = {s["id"]: s for s in candidate["statements"]}
    exported: dict[str, object] = {}
    fresh = []
    for annotation in statements:
        statement_id = _text(annotation.id)
        if not statement_id:
            fresh.append(annotation)
        elif statement_id not in expected:
            raise CasRecordError(f"{page}：导出的断言编号 {statement_id} 不是候选断言的编号；新建的断言请把编号栏留空")
        elif statement_id in exported:
            raise CasRecordError(f"{page}：导出里有两条断言都用编号 {statement_id}")
        else:
            exported[statement_id] = annotation

    records: list[dict] = []
    for cand in candidate["statements"]:
        annotation = exported.get(cand["id"])
        if annotation is None:
            records.append(stamp.make("drop", cand["id"]))
            continue
        change: dict = {}
        for feature in ("kind", "subject", "predicate", "object"):
            value = _text(getattr(annotation, feature))
            if not value:
                raise CasRecordError(f"{page}：断言 {cand['id']} 的 {feature} 栏是空的")
            if value != cand[feature]:
                change[feature] = value
        if change.get("kind", cand["kind"]) not in KINDS:
            raise CasRecordError(f"{page}：断言 {cand['id']} 的 kind 须是 relation 或 attribute")
        qualifiers = {key: _text(getattr(annotation, key)) for key in QUALIFIER_KEYS if _text(getattr(annotation, key))}
        if qualifiers != cand["qualifiers"]:
            change["qualifiers"] = qualifiers
        quote = _text(annotation.evidence)
        if not quote:
            raise CasRecordError(f"{page}：断言 {cand['id']} 的证据引文栏是空的")
        span = (cand["evidence"]["start"], cand["evidence"]["end"])
        if quote != cand["evidence"]["quote"]:
            hit = _hits(text, quote)
            if not hit:
                raise CasRecordError(f"{page}：断言 {cand['id']} 改过的证据引文「{quote}」在正文里找不到")
            change["evidence"] = quote
            start, end, context = _pinned_span(text, quote, hit, annotation, page, f"断言 {cand['id']} 改过的")
            span = (start, end)
            if context is not None:
                change["context"] = context
        if not change and annotation.keep is not True:
            continue
        # 证据盖到一处被迁走或删掉的提及，断言却还以那处提及原来所属的实体为主宾：分不清勾选、改动与迁走的先后，
        # 不采信，留给建库点名「还没有决定」
        endpoints = {_text(annotation.subject)}
        if change.get("kind", cand["kind"]) == "relation":
            endpoints.add(_text(annotation.object))
        if any(start < span[1] and span[0] < end and owner in endpoints for start, end, owner in disturbed):
            continue
        records.append(stamp.make("edit" if change else "keep", cand["id"], **({"set": change} if change else {})))

    for number, annotation in enumerate(fresh, start=1):
        object_id = f"{page}:n{number}"
        labels = (("kind", "kind"), ("subject", "主语"), ("predicate", "谓词"), ("object", "宾语"), ("evidence", "证据引文"))
        values = {feature: _text(getattr(annotation, feature)) for feature, _ in labels}
        for feature, label in labels:
            if not values[feature]:
                raise CasRecordError(f"{page}：新建的断言（记作 {object_id}）的{label}栏是空的")
        if values["kind"] not in KINDS:
            raise CasRecordError(f"{page}：新建的断言（记作 {object_id}）的 kind 须是 relation 或 attribute")
        statement = {**values, "qualifiers": {key: _text(getattr(annotation, key)) for key in QUALIFIER_KEYS
                                               if _text(getattr(annotation, key))}}
        hit = _hits(text, values["evidence"])
        if not hit:
            raise CasRecordError(f"{page}：新建的断言（记作 {object_id}）的证据引文「{values['evidence']}」在正文里找不到")
        context = _pinned_span(text, values["evidence"], hit, annotation, page, f"新建的断言（记作 {object_id}）的")[2]
        if context is not None:
            statement["context"] = context
        records.append(stamp.make("add", object_id, statement=statement))
    return records


def _mention_records(
    candidate: dict[str, Any],
    mentions: Sequence[Any],
    text: str,
    page: str,
    stamp: RecordStamp,
) -> list[dict[str, Any]]:
    expected = {mention_id: owner for mention_id, (owner, _, _) in _expected_mentions(candidate).items()}
    exported: dict[str, object] = {}
    fresh = []
    for annotation in mentions:
        mention_id = _text(annotation.id)
        if not mention_id:
            fresh.append(annotation)
        elif mention_id not in expected:
            raise CasRecordError(f"{page}：导出的提及编号 {mention_id} 不是候选提及的编号；新建的提及请把编号栏留空")
        elif mention_id in exported:
            raise CasRecordError(f"{page}：导出里有两条提及都用编号 {mention_id}")
        else:
            exported[mention_id] = annotation

    records: list[dict] = []
    for mention_id, owner in expected.items():
        annotation = exported.get(mention_id)
        if annotation is None:
            records.append(stamp.make("drop", mention_id))
            continue
        target = _text(annotation.entity)
        if not target:
            raise CasRecordError(f"{page}：提及 {mention_id} 的 entity 栏是空的")
        if target != owner:
            records.append(stamp.make("move", mention_id, to=target))

    known = {entity["id"] for entity in candidate["entities"]}
    used = set(expected) | set(known) | {s["id"] for s in candidate["statements"]}
    for annotation in fresh:
        target, type_ = _text(annotation.entity), _text(annotation.entity_type)
        if not target or not type_:
            raise CasRecordError(f"{page}：新建的提及要把 entity（所属实体的编号）与 entity_type（实体类型）都填上")
        if type_ not in MENTION_TYPE_ALLOWED:
            raise CasRecordError(f"{page}：新建的提及（{text[annotation.begin:annotation.end]!r}）的 entity_type 须为九类之一或 other")
        if target not in known:
            if not _NEW_ENTITY_RE.fullmatch(target) or target in used:
                raise CasRecordError(f"{page}：新实体的编号请写成还没用过的「{page}:ne数字」，现在是 {target}")
            used.add(target)
            known.add(target)
            records.append(stamp.make("add", target, entity={"name": text[annotation.begin:annotation.end].replace("\n", " "),
                                                               "type": type_, "mentions": []}))
    number = 0
    for annotation in fresh:
        number += 1
        while f"{page}:nm{number}" in used:
            number += 1
        used.add(f"{page}:nm{number}")
        mention = {"entity": _text(annotation.entity), "text": text[annotation.begin:annotation.end]}
        context = _context_for(text, annotation.begin, annotation.end, annotation.begin, annotation.end)
        if context is not None:
            mention["context"] = context
        records.append(stamp.make("add", f"{page}:nm{number}", mention=mention))
    return records


def _type_records(
    candidate: dict[str, Any],
    mentions: Sequence[Any],
    page: str,
    stamp: RecordStamp,
) -> list[dict[str, Any]]:
    """实体类型的改动。候选里类型留空的实体（各处提及的类型本来就不一致）各处提及仍不一致时，这里不报错也不记录，
    留给建库按「类型还空着」点名——并入一个有类型的实体也能解决，转换不该抢在前面拦住。"""
    records = []
    for entity in candidate["entities"]:
        # 这一实体在导出里还留着的提及；一处都不剩时由提及的删除记录说话，这里不再管它的类型
        left = [a for a in mentions if _text(a.entity) == entity["id"]]
        if not left:
            continue
        given = {_text(a.entity_type) for a in left if _text(a.entity_type)}
        if len(given) > 1 and entity["type"] is not None:
            raise CasRecordError(f"{page}：实体 {entity['id']} 的提及被改成了不同的类型（{'、'.join(sorted(given))}）；同一实体的提及须是同一种类型")
        if entity["type"] is not None and not given:
            raise CasRecordError(f"{page}：实体 {entity['id']} 的提及类型被清空了；同一实体的提及须是同一种类型")
        if entity["type"] is None and len(given) != 1:
            continue
        if given and given != {_text(entity["type"])}:
            type_ = next(iter(given))
            if type_ not in MENTION_TYPE_ALLOWED:
                raise CasRecordError(f"{page}：实体 {entity['id']} 的类型须为九类之一或 other，现在是 {type_}")
            records.append(stamp.make("set_type", entity["id"], type=type_))
    return records


def _suggestion_records(
    suggestions: Sequence[Any],
    page: str,
    stamp: RecordStamp,
) -> list[dict[str, Any]]:
    records = []
    for annotation in suggestions:
        first, second = _text(annotation.first), _text(annotation.second)
        if not first or not second:
            raise CasRecordError(f"{page}：有一条合并建议的 first 或 second 栏是空的")
        merge, apart = annotation.merge is True, annotation.keep_apart is True
        if merge and apart:
            raise CasRecordError(f"{page}：{first} 与 {second} 的合并建议既勾了 merge 又勾了 keep_apart，只能勾一个")
        if merge:
            records.append(stamp.make("merge", second, into=first))
        elif apart:
            records.append(stamp.make("keep_apart", second, **{"from": first}))
    return records


def records_from_cas(candidate: dict[str, Any], cas_json: Path, *, by: str, at: str) -> list[dict[str, Any]]:
    """把一个页块在 INCEpTION 里导出的 UIMA CAS JSON 转成审定记录（字典的列表，每条带 `by` 与 `at`）。"""
    with open(cas_json, "rb") as fh:
        cas = load_cas_from_json(fh)
    text = cas.get_sofa().sofaString or ""
    page = candidate["page"]
    if text != candidate["text"]:
        raise CasRecordError(f"{page}：导出的正文与候选的正文不一样（在工具里改动了正文），不能转换")

    statements = sorted(cas.select(STATEMENT_TYPE), key=_annotation_order)
    mentions = sorted(cas.select(MENTION_TYPE), key=_annotation_order)
    suggestions = sorted(cas.select(SUGGESTION_TYPE), key=lambda a: (a.begin, a.end, _text(a.first)))
    stamp = RecordStamp(by=by, at=at)

    # 迁走或删掉提及的记录排在断言决定的前面；证据盖到这些提及的断言见 _statement_records
    return (_mention_records(candidate, mentions, text, page, stamp)
            + _statement_records(candidate, statements, text, page, stamp, _disturbed_mentions(candidate, mentions))
            + _type_records(candidate, mentions, page, stamp)
            + _suggestion_records(suggestions, page, stamp))
