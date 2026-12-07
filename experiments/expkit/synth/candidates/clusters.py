"""跨页簇与实体清单（设计说明 4.3 的 `entities.jsonl`）：每个页块的每个实体一行，给人和程序看跨页的合并。

- 默认并簇只认一种证据：两个实体的名称去掉敬称、冠词与所有格之后相同、类型相容、并且名称里都有专有名词。
  纯称谓或类名（the King、the Pope）不自动合并，因为它们在不同页多半指不同的对象。
- 没有自动合并、但提法同姓或名称有包含关系的实体，列进 merge_suggestions（连同页内的合并建议），留给人在审定时决定。
"""
from __future__ import annotations

from collections.abc import Sequence

from experiments.expkit.synth.candidates.entities import PageEntities
from experiments.expkit.synth.candidates.names import core_name, has_proper_noun, name_tokens

def order_key(entity_id: str) -> tuple[int, int, int]:
    """实体编号的先后：章、页、页内编号（c7-01:e5 → (7, 1, 5)）。"""
    page, number = entity_id.split(":e")
    chapter, index = page[1:].split("-")
    return (int(chapter), int(index), int(number))


def _types_compatible(x: str | None, y: str | None) -> bool:
    return x is None or y is None or x == y


def _proper_tokens(entity: dict) -> set[tuple[str, ...]]:
    """实体里含专有名词的提法，各取其名称里的词。"""
    return {
        name_tokens(m["text"])
        for m in entity["mentions"]
        if has_proper_noun(m["text"], starts_sentence=False)
    }


def _related_by_name(a: set[tuple[str, ...]], b: set[tuple[str, ...]]) -> bool:
    """任取一对提法，词集合有包含关系或最后一个词相同（同姓）。"""
    return any(
        x and y and (set(x) <= set(y) or set(y) <= set(x) or x[-1] == y[-1])
        for x in a for y in b
    )


def build_entity_rows(pages: Sequence[PageEntities]) -> list[dict]:
    """把各页的统一实体归成跨页的簇，返回 `entities.jsonl` 的行，按（章、页、实体编号）排序。"""
    entries = [(pg, entity) for pg in pages for entity in pg.entities]
    parent = list(range(len(entries)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, (pg_i, ei) in enumerate(entries):
        for j in range(i + 1, len(entries)):
            pg_j, ej = entries[j]
            if pg_i is pg_j:
                continue
            name = core_name(ei["name"])
            if (
                name and name == core_name(ej["name"])
                and _types_compatible(ei["type"], ej["type"])
                and pg_i.proper[ei["id"]] and pg_j.proper[ej["id"]]
            ):
                parent[find(i)] = find(j)

    members: dict[int, list[int]] = {}
    for i in range(len(entries)):
        members.setdefault(find(i), []).append(i)
    cluster_of: dict[str, str] = {}
    cross_chapter: dict[str, bool] = {}
    for group in members.values():
        first = min((entries[i][1]["id"] for i in group), key=order_key)
        cross_chapter[first] = len({entries[i][0].chapter for i in group}) > 1
        for i in group:
            cluster_of[entries[i][1]["id"]] = first

    suggestions: dict[str, set[str]] = {e["id"]: set() for _, e in entries}
    for pg in pages:
        for x, y in pg.suggestions:
            suggestions[x].add(y)
            suggestions[y].add(x)
    for i, (pg_i, ei) in enumerate(entries):
        for j in range(i + 1, len(entries)):
            pg_j, ej = entries[j]
            if pg_i is pg_j or find(i) == find(j) or not _types_compatible(ei["type"], ej["type"]):
                continue
            if _related_by_name(_proper_tokens(ei), _proper_tokens(ej)):
                suggestions[ei["id"]].add(ej["id"])
                suggestions[ej["id"]].add(ei["id"])

    return [
        {
            "id": e["id"],
            "page": e["id"].split(":")[0],
            "name": e["name"],
            "type": e["type"],
            "cluster": cluster_of[e["id"]],
            "cross_chapter": cross_chapter[cluster_of[e["id"]]],
            "merge_suggestions": sorted(suggestions[e["id"]], key=order_key),
        }
        for _, e in sorted(entries, key=lambda entry: order_key(entry[1]["id"]))
    ]
