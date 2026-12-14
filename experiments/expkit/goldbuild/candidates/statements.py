"""抽断言这一步的三件事（设计说明 4.2 第 3 步、4.3 候选断言）：

- 给模型看的实体清单：只列去重后的提法，不带位置；同一种提法在本页分属不止一个实体时附一小段上下文。
- 断言输出的校验：结构用 pydantic，再逐条查主语、宾语是不是清单里的编号、证据能不能在正文里定位。
- 两个模型的断言归并成候选：只合并完全相同的（对称谓词的主宾互换也算相同），其余各留一条并排，由人判断。
"""
from __future__ import annotations

import re
from collections.abc import Sequence

from pydantic import ValidationError

from experiments.expkit.gold import looks_like_entity_id
from experiments.expkit.goldbuild.candidates.entities import PageEntities
from experiments.expkit.goldbuild.grounding import find_evidence_span
from experiments.expkit.goldbuild.schemas import StatementsOutput, pydantic_problems
from experiments.expkit.goldbuild.sentences import split_sentences

_TOKEN_RE = re.compile(r"\S+")


def _sentence_of(spans: Sequence[tuple[int, int]], position: int) -> int:
    return next(i for i, (b, e) in enumerate(spans) if b <= position < e)


def collision_context(page_text: str, sentence_span: tuple[int, int], start: int, end: int, words: int = 3) -> str:
    """提及所在那一句里，它前后各至多 `words` 个词（按空白分词）连同它自己的原文。"""
    tokens = [(sentence_span[0] + m.start(), sentence_span[0] + m.end())
              for m in _TOKEN_RE.finditer(page_text[sentence_span[0]:sentence_span[1]])]
    hit = [i for i, (tb, te) in enumerate(tokens) if tb < end and te > start]
    if not hit:
        return page_text[start:end]
    return " ".join(page_text[tokens[k][0]:tokens[k][1]]
                    for k in range(max(0, hit[0] - words), min(len(tokens), hit[-1] + words + 1)))


def render_entity_list(pe: PageEntities, page_text: str) -> str:
    """第 3 步给模型看的实体清单，一行一个实体：编号 | 名称 | 类型 | 本页提法。

    原文里的换行在清单里写成空格：名字或提法跨了行，也不能把这一行拆成两行。
    """
    spans = split_sentences(page_text)
    owners: dict[str, set[str]] = {}
    for entity in pe.entities:
        for m in entity["mentions"]:
            owners.setdefault(m["text"], set()).add(entity["id"])
    lines = []
    for entity in pe.entities:
        forms: list[str] = []
        shown: set[str] = set()
        for m in sorted(entity["mentions"], key=lambda m: (m["start"], m["end"])):
            text = m["text"].replace("\n", " ")
            if len(owners[m["text"]]) > 1:
                sentence = spans[_sentence_of(spans, m["start"])]
                context = collision_context(page_text, sentence, m["start"], m["end"]).replace("\n", " ")
                forms.append(f"{text}（{context}）")
            elif text not in shown:
                shown.add(text)
                forms.append(text)
        name = entity["name"].replace("\n", " ")
        lines.append(f"{entity['id'].split(':')[1]} | {name} | {entity['type'] or '待定'} | {'、'.join(forms)}")
    return "\n".join(lines)


def check_statements(obj: dict, page_text: str, pe: PageEntities) -> tuple[list[str], dict]:
    """校验抽断言一步的输出：结构有错就只返回结构错误；通过了再逐条查编号与证据。返回（问题清单，归一后的对象）。"""
    try:
        parsed = StatementsOutput.model_validate(obj)
    except ValidationError as exc:
        return pydantic_problems(exc), obj
    known = {e["id"].split(":")[1] for e in pe.entities}
    problems: list[str] = []
    normalized: list[dict] = []
    for i, st in enumerate(parsed.statements):
        if st.subject not in known:
            problems.append(f"statements.{i}: 主语 {st.subject} 不在实体清单里")
        if st.kind == "relation" and st.object not in known:
            problems.append(f"statements.{i}: 宾语 {st.object} 不在实体清单里")
        if st.kind == "relation" and st.subject == st.object:
            problems.append(f"statements.{i}: 关系的主语和宾语是同一个实体（{st.subject}）")
        if st.kind == "attribute" and looks_like_entity_id(st.object):
            problems.append(f"statements.{i}: kind 是 attribute，宾语却长得像实体编号（{st.object}）；"
                             f"两个实体之间的关系用 relation")
        if not find_evidence_span(page_text, st.evidence):
            problems.append(f"statements.{i}: 证据引文未逐字出现在页块正文中")
        normalized.append({
            "subject": st.subject, "predicate": st.predicate, "object": st.object, "kind": st.kind,
            "qualifiers": st.qualifiers.given(), "evidence": st.evidence,
        })
    return problems, {"statements": normalized}


def build_statement_candidates(
    page_id: str,
    page_text: str,
    sentence_spans: Sequence[tuple[int, int]],
    pe: PageEntities,
    a: Sequence[dict],
    b: Sequence[dict],
    roles: tuple[str, str] = ("annot_a", "annot_b"),
    symmetric: set[str] = frozenset(),
) -> list[dict]:
    """把两个模型在本页的断言归并成候选断言，按原文顺序编号 `{页块}:001`……"""
    known = {e["id"] for e in pe.entities}

    def full(entity_id: str) -> str:
        if f"{page_id}:{entity_id}" not in known:
            raise ValueError(f"{page_id}：断言引用了实体清单里没有的编号 {entity_id}")
        return f"{page_id}:{entity_id}"

    prepared = []
    for order0, (role, statements) in enumerate(((roles[0], a), (roles[1], b))):
        for st in statements:
            span = find_evidence_span(page_text, st["evidence"])
            if span is None:
                raise ValueError(f"{page_id}：断言的证据引文未逐字出现在页块正文中：{st['evidence']!r}")
            subject = full(st["subject"])
            object_ = full(st["object"]) if st["kind"] == "relation" else st["object"]
            endpoints = (frozenset((subject, object_))
                         if st["kind"] == "relation" and st["predicate"] in symmetric else (subject, object_))
            # 每句都要保留自己的证据。限定的书写顺序不影响语义。
            sentence = _sentence_of(sentence_spans, span[0])
            key = (sentence, endpoints, st["predicate"], st["kind"], tuple(sorted(st["qualifiers"].items())))
            prepared.append({
                "key": key, "role": role, "subject": subject, "object": object_, "kind": st["kind"],
                "predicate": st["predicate"], "qualifiers": dict(st["qualifiers"]),
                "span": span, "order": order0,
            })

    groups: dict[tuple, list[dict]] = {}
    for item in prepared:
        groups.setdefault(item["key"], []).append(item)
    candidates = []
    for group in groups.values():
        representative = min(group, key=lambda item: item["order"])
        evidence = max(group, key=lambda item: (item["span"][1] - item["span"][0], -item["order"]))
        start, end = evidence["span"]
        candidates.append({
            "id": "", "subject": representative["subject"], "predicate": representative["predicate"],
            "object": representative["object"], "kind": representative["kind"],
            "qualifiers": representative["qualifiers"],
            "evidence": {"start": start, "end": end, "quote": page_text[start:end]},
            "proposed_by": [role for role in roles if any(item["role"] == role for item in group)],
            "_sentence": _sentence_of(sentence_spans, start), "_start": start, "_end": end,
            "_order": representative["order"],
        })
    candidates.sort(key=lambda c: (c["_sentence"], c["_start"], c["_end"], c["_order"]))
    for number, candidate in enumerate(candidates, start=1):
        candidate["id"] = f"{page_id}:{number:03d}"
        for internal in ("_sentence", "_start", "_end", "_order"):
            del candidate[internal]
    return candidates
