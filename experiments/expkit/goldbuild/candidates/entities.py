"""页内实体归并（设计说明 4.2 第 2 步）：两个模型各自抽出的提及 → 同一页块里的统一实体清单。

「宁拆勿错并」：一旦这里因单侧模型误判把同姓异人或草稿与成品并成一个编号，抽断言那一步两个模型都无法再把它们分开；
而拆开的实体在审定时只需一条合并决定就能合回来。所以自动合并只认两种证据：
- 两个模型都把这两处归为同一组；
- 去掉敬称、冠词与所有格之后名称相同、类型相同、并且名称里有专有名词。
只有单个模型做的归并保持拆开，记成页内合并建议，留给人在审定时逐条决定。

原始输出读取（`load_raw`）与从原始输出重建本页统一实体清单（`page_entities_from_raw`）也放在这里，
供第 3 步在线抽断言（`extract.py`）与第 4 步离线成包（`build.py`）共用，避免 `extract` 反向依赖 `build`。
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from experiments.expkit.goldbuild.candidates.locate import locate_mentions
from experiments.expkit.goldbuild.candidates.names import core_name, has_proper_noun
from experiments.expkit.goldbuild.sentences import split_sentences
from experiments.expkit.text_windows import page_index

#: 配对阈值：字符区间的交叠长度除以并集长度。
PAIR_OVERLAP = 0.5


@dataclass(frozen=True)
class GroundedMention:
    """已经落到正文位置的一处提及。`group` 是模型自己起的页内临时组号。"""
    text: str
    type: str
    group: str
    start: int
    end: int


@dataclass
class PageEntities:
    """一个页块的统一实体清单。"""
    page_id: str
    chapter: int
    #: 每个实体：id、name、type（各处提及类型不一致时为 None）、mentions（id、start、end、text、type、proposed_by）
    entities: list[dict]
    #: 页内合并建议：可能是同一对象的实体编号对，按编号里的数字排序
    suggestions: list[tuple[str, str]]
    #: 实体编号 → 名称里有没有专有名词
    proper: dict[str, bool]


@dataclass
class _Record:
    """归并过程中的一条提及：同一处位置上、同一类型的一条。"""
    span: tuple[int, int]
    text: str
    type: str
    groups: dict[str, str]      # 角色 → 组号；只有提出它的角色才有键
    roles: list[str]


def _overlap_ratio(a: tuple[int, int], b: tuple[int, int]) -> float:
    inter = max(0, min(a[1], b[1]) - max(a[0], b[0]))
    if inter == 0:
        return 0.0
    union = (a[1] - a[0]) + (b[1] - b[0]) - inter
    return inter / union if union > 0 else 0.0


def pair_by_overlap(a: Sequence[GroundedMention], b: Sequence[GroundedMention]) -> list[tuple[int, int]]:
    """跨角色把同一处提及配对：区间重叠度不低于 PAIR_OVERLAP 的，从高分到低分一对一配对。

    不看类型是否相同（同位置而类型不同的也要配上、各留一条）；但重叠度相同时先配类型相同的一对——
    一个模型把同一处列成两种类型、另一个模型只列一种时，两边都有的那种类型要配在一起。
    """
    candidates = []
    for ia, ra in enumerate(a):
        for ib, rb in enumerate(b):
            ratio = _overlap_ratio((ra.start, ra.end), (rb.start, rb.end))
            if ratio >= PAIR_OVERLAP:
                candidates.append((ratio, ra.type != rb.type, ia, ib))
    # 重叠度从高到低；重叠度相同时类型相同的在前；再按列出顺序
    candidates.sort(key=lambda c: (-c[0], c[1], c[2], c[3]))
    used_a: set[int] = set()
    used_b: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for _, _, ia, ib in candidates:
        if ia in used_a or ib in used_b:
            continue
        used_a.add(ia)
        used_b.add(ib)
        pairs.append((ia, ib))
    pairs.sort()          # 返回时按列出顺序排列；配对的先后只用于决定谁和谁配
    return pairs


def _entity_number(entity_id: str) -> int:
    return int(entity_id.rsplit(":e", 1)[1])


def build_page_entities(
    page_id: str,
    chapter: int,
    page_text: str,
    sentence_starts: set[int],
    a: Sequence[GroundedMention],
    b: Sequence[GroundedMention],
    roles: tuple[str, str] = ("annot_a", "annot_b"),
) -> PageEntities:
    """把两个模型在本页的提及归并成统一实体清单。"""
    ra, rb = roles
    pairs = pair_by_overlap(a, b)
    paired_a = {ia for ia, _ in pairs}
    paired_b = {ib for _, ib in pairs}

    records: list[_Record] = []
    for ia, ib in pairs:
        ma, mb = a[ia], b[ib]
        if ma.type == mb.type:
            span = (ma.start, ma.end) if (ma.end - ma.start) >= (mb.end - mb.start) else (mb.start, mb.end)
            records.append(_Record(span, page_text[span[0]:span[1]], ma.type, {ra: ma.group, rb: mb.group}, [ra, rb]))
        else:
            records.append(_Record((ma.start, ma.end), ma.text, ma.type, {ra: ma.group}, [ra]))
            records.append(_Record((mb.start, mb.end), mb.text, mb.type, {rb: mb.group}, [rb]))
    for ia, m in enumerate(a):
        if ia not in paired_a:
            records.append(_Record((m.start, m.end), page_text[m.start:m.end], m.type, {ra: m.group}, [ra]))
    for ib, m in enumerate(b):
        if ib not in paired_b:
            records.append(_Record((m.start, m.end), page_text[m.start:m.end], m.type, {rb: m.group}, [rb]))
    records.sort(key=lambda r: (r.span, r.type))

    n = len(records)
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x: int, y: int) -> None:
        parent[find(x)] = find(y)

    def same_on(p: _Record, q: _Record, role: str) -> bool:
        """这个角色把 p、q 两处归为同一组（它两处都提出了）。"""
        g = p.groups.get(role)
        return g is not None and g == q.groups.get(role)

    proper = [has_proper_noun(r.text, r.span[0] in sentence_starts) for r in records]
    for i in range(n):
        for j in range(i + 1, n):
            p, q = records[i], records[j]
            both_agree = all(same_on(p, q, role) for role in roles)
            same_name = (
                core_name(p.text) and core_name(p.text) == core_name(q.text)
                and p.type == q.type and proper[i] and proper[j]
            )
            if p.span == q.span or both_agree or same_name:
                union(i, j)

    members: dict[int, list[int]] = {}
    for i in range(n):
        members.setdefault(find(i), []).append(i)
    entity_of: dict[int, str] = {}
    entities: list[dict] = []
    for k, root in enumerate(sorted(members, key=lambda r: min(records[i].span[0] for i in members[r])), start=1):
        entity_id = f"{page_id}:e{k}"
        types = {records[i].type for i in members[root]}
        entities.append({
            "id": entity_id,
            "name": max((records[i].text for i in members[root]), key=len),
            "type": next(iter(types)) if len(types) == 1 else None,
            "mentions": [],
        })
        for i in members[root]:
            entity_of[i] = entity_id

    entity_by_id = {e["id"]: e for e in entities}
    for i, rec in enumerate(records):       # records 已按 (区间, 类型) 排好，提及编号就按这个顺序
        entity_by_id[entity_of[i]]["mentions"].append({
            "id": f"{page_id}:m{i + 1}",
            "start": rec.span[0],
            "end": rec.span[1],
            "text": rec.text,
            "type": rec.type,
            "proposed_by": list(rec.roles),
        })

    suggestions: set[tuple[str, str]] = set()
    for i in range(n):
        for j in range(i + 1, n):
            if entity_of[i] == entity_of[j]:
                continue
            agreeing = sum(same_on(records[i], records[j], role) for role in roles)
            if agreeing == 1:
                suggestions.add(tuple(sorted((entity_of[i], entity_of[j]), key=_entity_number)))
    proper_entities = {e["id"]: any(proper[i] for i in range(n) if entity_of[i] == e["id"]) for e in entities}
    return PageEntities(page_id, chapter, entities, sorted(suggestions, key=lambda s: tuple(map(_entity_number, s))),
                        proper_entities)


# ---------- 原始输出读取与本页统一实体重建（第 2 步） ----------

def load_raw(raw_root: Path, role: str, step: str, chapter: int, page: str) -> dict | None:
    """读某一页某一步某个角色的原始输出文件；没有文件返回 None。"""
    path = Path(raw_root) / role / step / f"ch{chapter}" / f"{page_index(page)}.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def grounded_mentions(page_text: str, mentions: Sequence[dict]) -> list[GroundedMention]:
    """把通过了校验的提及原始输出落到正文位置上；原样重复的几条并成一条。"""
    spans = locate_mentions(page_text, mentions)
    grounded: list[GroundedMention] = []
    seen: set[tuple[int, int, str, str]] = set()
    for m, span in zip(mentions, spans):
        start, end = span
        key = (start, end, m["type"], m["group"])
        if key in seen:
            continue
        seen.add(key)
        grounded.append(GroundedMention(text=page_text[start:end], type=m["type"], group=m["group"],
                                        start=start, end=end))
    return grounded


def page_entities_from_raw(raw_root: Path, page: dict, roles: tuple[str, str] = ("annot_a", "annot_b")) -> PageEntities:
    """读两个角色在第 1 步的原始输出，重建这一页的统一实体清单。

    缺文件抛 FileNotFoundError，没通过校验抛 ValueError，都点名页块与角色。
    """
    sides: list[list[GroundedMention]] = []
    for role in roles:
        record = load_raw(raw_root, role, "entities", page["chapter"], page["page"])
        if record is None:
            raise FileNotFoundError(f"{page['page']}：第 1 步 {role} 的原始输出文件不存在")
        if record["problems"]:
            raise ValueError(f"{page['page']}：第 1 步 {role} 的原始输出没有通过校验：{'；'.join(record['problems'])}")
        sides.append(grounded_mentions(page["text"], record["accepted"]["mentions"]))
    spans = split_sentences(page["text"])
    return build_page_entities(page["page"], page["chapter"], page["text"], {b for b, _ in spans}, sides[0], sides[1], roles)
