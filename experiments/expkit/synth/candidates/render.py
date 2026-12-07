"""可读稿（设计说明 4.4）：每章一份 Markdown，页块按顺序排列，逐句列出原文与它下面的全部候选断言。

只用来读，不在上面填决定。两个模型都提出的与只有一个模型提出的会标出来，但不写是哪一个模型，
免得人偏向其中一个；同一句里只差谓词写法或只差限定的几条相邻排列并标出；词表外的谓词标出来。
页块末尾列实体表，类型留空（须由人定）的实体单独标出；合并建议分成同章与跨章两类——同章的审定时须逐条决定，
跨章的可以不处理（两章各自配对，不影响计分）。
"""
from __future__ import annotations

from collections.abc import Sequence

from experiments.expkit.synth.candidates.clusters import order_key
from experiments.expkit.synth.candidates.schemas import QUALIFIER_KEYS

#: 合并建议里每处提法前后各带几个词。
SUGGESTION_CONTEXT_WORDS = 8
SAME_CHAPTER = "合并建议（同章，审定时须逐条决定）："
CROSS_CHAPTER = "合并建议（跨章，可以不处理）："


def _words_around(text: str, start: int, end: int, words: int) -> str:
    """提及本身连同它前后各 `words` 个词。前后文按空白切分再拼接，提及本身跨了行时把换行写成空格。"""
    before = text[:start].split()[-words:]
    after = text[end:].split()[:words]
    return " ".join(before + [text[start:end].replace("\n", " ")] + after)


def _flat(text: str) -> str:
    """可读稿一行一项：原文里的换行在显示时写成空格。"""
    return str(text).replace("\n", " ")


def _describe_object(statement: dict, names: dict[str, str]) -> str:
    if statement["kind"] == "relation":
        return f"{statement['object']} {_flat(names.get(statement['object'], ''))}".strip()
    return f"“{_flat(statement['object'])}”"


def _candidate_line(statement: dict, names: dict[str, str], vocabulary: set[str], siblings: Sequence[dict]) -> str:
    predicate = _flat(statement["predicate"])
    if predicate not in vocabulary:
        predicate += "（词表外）"
    qualifiers = "; ".join(
        f"{k}={_flat(statement['qualifiers'][k])}" for k in QUALIFIER_KEYS if k in statement["qualifiers"])
    origin = "都提出" if len(statement["proposed_by"]) == 2 else "单模型提出"
    line = (f"- {statement['id']} | {origin} | {statement['subject']} {_flat(names.get(statement['subject'], ''))} | "
            f"{predicate} | {_describe_object(statement, names)} | {qualifiers} | "
            f"“{_flat(statement['evidence']['quote'])}”")
    twin = any(
        other is not statement and other["subject"] == statement["subject"] and other["object"] == statement["object"]
        for other in siblings
    )
    return line + (" ≈" if twin else "")


def _distinct_forms(entity: dict) -> str:
    forms: list[str] = []
    for mention in sorted(entity["mentions"], key=lambda m: (m["start"], m["end"])):
        if mention["text"] not in forms:
            forms.append(mention["text"])
    return "、".join(_flat(x) for x in forms)


def _entity(docs_by_page: dict[str, dict], entity_id: str) -> tuple[dict, dict]:
    """按实体编号找到它所在的候选文件与实体记录。"""
    doc = docs_by_page[entity_id.split(":")[0]]
    return doc, next(e for e in doc["entities"] if e["id"] == entity_id)


def _suggestion_line(first: str, second: str, names: dict[str, str], docs_by_page: dict[str, dict]) -> str:
    head = f"- ？{first} {names[first]} 与 {second} {names[second]} 可能是同一对象"
    if any(eid.split(":")[0] not in docs_by_page for eid in (first, second)):
        return f"{head}（在 {[eid.split(':')[0] for eid in (first, second) if eid.split(':')[0] not in docs_by_page][0]}）"
    snippets = []
    for eid in (first, second):
        owner, entity = _entity(docs_by_page, eid)
        mention = entity["mentions"][0]
        snippets.append(_words_around(owner["text"], mention["start"], mention["end"], SUGGESTION_CONTEXT_WORDS))
    return f"{head}：“{snippets[0]}” / “{snippets[1]}”"


def _suggestion_lines(doc: dict, rows: Sequence[dict], docs_by_page: dict[str, dict], chapter: int) -> tuple[list[str], list[str]]:
    """本页实体的合并建议，每条一行，一对实体只列一次；返回（同章的，跨章的）。"""
    names = {r["id"]: _flat(r["name"]) for r in rows}
    same_chapter: list[str] = []
    cross_chapter: list[str] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        if row["page"] != doc["page"]:
            continue
        for other_id in row["merge_suggestions"]:
            pair = tuple(sorted((row["id"], other_id), key=order_key))
            if pair in seen:
                continue
            seen.add(pair)
            line = _suggestion_line(pair[0], pair[1], names, docs_by_page)
            if order_key(other_id)[0] == chapter:
                same_chapter.append(line)
            else:
                cross_chapter.append(line)
    return same_chapter, cross_chapter


def render_chapter(chapter: int, docs: list[dict], rows: list[dict], vocabulary: set[str]) -> str:
    """一章的可读稿：页块按顺序，每页逐句列候选，页尾列实体表、待定型的实体与合并建议。

    `rows` 是全部页块的实体行（不只是本章的）：合并建议可以指向别的章的实体。
    """
    docs_by_page = {doc["page"]: doc for doc in docs}
    blocks: list[str] = []
    for doc in docs:
        names = {e["id"]: e["name"] for e in doc["entities"]}
        per_sentence: dict[int, list[dict]] = {}
        for statement in doc["statements"]:
            index = next(i for i, s in enumerate(doc["sentences"], start=1)
                         if s["start"] <= statement["evidence"]["start"] < s["end"])
            per_sentence.setdefault(index, []).append(statement)
        both = sum(1 for s in doc["statements"] if len(s["proposed_by"]) == 2)
        lines = [
            f"## {doc['page']}（第 {chapter} 章第 {int(doc['page'].split('-')[1])} 页，"
            f"L{doc['line_start']}-L{doc['line_end']}）：{len(doc['sentences'])} 句，{len(doc['entities'])} 个实体，"
            f"{len(doc['statements'])} 条候选断言（两个模型都提出 {both} 条）"
        ]
        for index, sentence in enumerate(doc["sentences"], start=1):
            lines.append("")
            lines.append(f"**s{index}** " + doc["text"][sentence["start"]:sentence["end"]].replace("\n", " "))
            for statement in per_sentence.get(index, []):
                lines.append(_candidate_line(statement, names, vocabulary, per_sentence[index]))
        lines.append("")
        lines.append("实体表：")
        for entity in doc["entities"]:
            lines.append(f"- {entity['id']} | {_flat(entity['name'])} | {entity['type'] or '待定型'} | {_distinct_forms(entity)}")
        untyped = [e["id"] for e in doc["entities"] if e["type"] is None]
        if untyped:
            lines.append(f"待定型的实体：{'、'.join(untyped)}（没有类型，须由人定）")
        same_chapter, cross_chapter = _suggestion_lines(doc, rows, docs_by_page, chapter)
        if same_chapter:
            lines.append(SAME_CHAPTER)
            lines.extend(same_chapter)
        if cross_chapter:
            lines.append(CROSS_CHAPTER)
            lines.extend(cross_chapter)
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")
