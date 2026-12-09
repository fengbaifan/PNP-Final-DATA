"""把一个页块的候选导出成 UIMA CAS JSON（设计说明 4.8），供 INCEpTION 这类标注工具导入。

建模：句用内建的句子类型；提及、断言、合并建议各是一个跨度类型；断言锚在证据起点所在的那一句上，合并建议锚在
`first` 首次提及所在的那一句上，字段都是各自的特征，不连到具体提及。断言上有一个 `keep` 勾选栏、合并建议上有
`merge` 与 `keep_apart` 两个勾选栏，供人在 INCEpTION 里审定（导出后再由 `cas_records` 转成审定记录）。
类型系统另存一份 XML（`cas_typesystem.xml`），导入工具时要先导入它。
偏移直接给码点下标，dkpro-cassis 写 JSON 时自己换成 UTF-16 码元数、读回时换回来（INCEpTION 按 UTF-16 计）。
特征不能叫 `type`（cassis 里的保留名），所以提及的类型叫 `entity_type`。
"""
from __future__ import annotations

import json
import shutil
from collections.abc import Sequence
from pathlib import Path

from cassis import Cas, load_typesystem

from experiments.expkit.gold import chapter_of
from experiments.expkit.synth.candidates.clusters import order_key
from experiments.expkit.synth.candidates.schemas import QUALIFIER_KEYS

TYPESYSTEM_XML = Path(__file__).resolve().parent / "cas_typesystem.xml"
SENTENCE_TYPE = "de.tudarmstadt.ukp.dkpro.core.api.segmentation.type.Sentence"
MENTION_TYPE = "custom.EntityMention"
STATEMENT_TYPE = "custom.Statement"
SUGGESTION_TYPE = "custom.MergeSuggestion"


def write_typesystem(out_xml: Path) -> Path:
    """把类型系统 XML 抄到目标位置（建立上级目录），返回路径。"""
    out_xml = Path(out_xml)
    out_xml.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(TYPESYSTEM_XML, out_xml)
    return out_xml


def _read_page(candidates_dir: Path, page: str) -> dict | None:
    chapter, _, index = page[1:].partition("-")
    path = candidates_dir / f"ch{chapter}" / f"{index}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def _flat(text: str) -> str:
    return text.replace("\n", " ")


def merge_suggestions(candidates_dir: Path, page: str) -> list[dict]:
    """一个页块要导出的同章合并建议，每对一条：`first`（编号较前的那个实体）在这一页上，按编号先后。

    `first` 在别的页块上的建议由那一页导出；跨章的建议不作要求，不导。每条带 `first`、`second`（实体编号）、
    `summary`（编号加名称）与 `context`（`second` 在别的页块上时，它在那儿首次出现的那一句话；同一页则留空）。
    """
    candidates_dir = Path(candidates_dir)
    rows = [json.loads(line) for line in (candidates_dir / "entities.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    page_of = {row["id"]: row["page"] for row in rows}
    names = {row["id"]: _flat(row["name"]) for row in rows}
    pairs = set()
    for row in rows:
        if row["page"] != page:
            continue
        for other in row["merge_suggestions"]:
            if other not in page_of:
                raise ValueError(f"实体 {row['id']} 的合并建议指向清单里没有的实体 {other}；"
                                 f"{candidates_dir / 'entities.jsonl'} 被改动过，请重新生成候选")
            first, second = sorted((row["id"], other), key=order_key)
            if first.split(":")[0] == page and chapter_of(page_of[second]) == chapter_of(page):
                pairs.add((first, second))
    out = []
    for first, second in sorted(pairs, key=lambda pair: (order_key(pair[0]), order_key(pair[1]))):
        context = ""
        other_page = page_of[second]
        if other_page != page:
            doc = _read_page(candidates_dir, other_page)
            if doc is not None:
                entity = next(e for e in doc["entities"] if e["id"] == second)
                start = min(m["start"] for m in entity["mentions"])
                sentence = next(s for s in doc["sentences"] if s["start"] <= start < s["end"])
                context = f"{other_page}：{_flat(doc['text'][sentence['start']:sentence['end']])}"
        out.append({"first": first, "second": second,
                    "summary": " ← ".join(f"{eid} {names[eid]}" for eid in (first, second)), "context": context})
    return out


def export_page(candidate_json: Path, out_json: Path, *, suggestions: Sequence[dict] = ()) -> Path:
    """把一个页块的候选文件导出成 UIMA CAS JSON，返回写出路径。

    `suggestions` 是 `merge_suggestions` 给出的这一页的同章合并建议；不给就不导合并建议。
    """
    candidate_json, out_json = Path(candidate_json), Path(out_json)
    doc = json.loads(candidate_json.read_text(encoding="utf-8"))
    typesystem = load_typesystem(TYPESYSTEM_XML.read_text(encoding="utf-8"))
    sentence_type = typesystem.get_type(SENTENCE_TYPE)
    mention_type = typesystem.get_type(MENTION_TYPE)
    statement_type = typesystem.get_type(STATEMENT_TYPE)
    suggestion_type = typesystem.get_type(SUGGESTION_TYPE)

    def sentence_at(position: int) -> dict:
        return next(s for s in doc["sentences"] if s["start"] <= position < s["end"])

    cas = Cas(typesystem, sofa_string=doc["text"], sofa_mime="text/plain")
    for sentence in doc["sentences"]:
        cas.add(sentence_type(begin=sentence["start"], end=sentence["end"], id=sentence["id"]))
    for entity in doc["entities"]:
        for mention in entity["mentions"]:
            cas.add(mention_type(
                begin=mention["start"], end=mention["end"], id=mention["id"], entity=entity["id"],
                entity_type=mention["type"] or "", proposed_by=";".join(mention["proposed_by"]),
            ))
    for statement in doc["statements"]:
        sentence = sentence_at(statement["evidence"]["start"])
        qualifiers = statement.get("qualifiers") or {}
        cas.add(statement_type(
            begin=sentence["start"], end=sentence["end"], id=statement["id"], kind=statement["kind"],
            subject=statement["subject"], predicate=statement["predicate"], object=statement["object"],
            **{key: qualifiers.get(key) or "" for key in QUALIFIER_KEYS},
            evidence=statement["evidence"]["quote"], proposed_by=";".join(statement["proposed_by"]), keep=False,
        ))
    entities = {entity["id"]: entity for entity in doc["entities"]}
    for suggestion in suggestions:
        if suggestion["first"] not in entities:
            raise ValueError(f"合并建议 {suggestion['first']} ← {suggestion['second']} 的前一个实体 {suggestion['first']} 不在这一页的候选里"
                             f"（{candidate_json}）；候选文件与实体清单不一致，请重新生成候选")
        anchor = sentence_at(min(m["start"] for m in entities[suggestion["first"]]["mentions"]))
        cas.add(suggestion_type(
            begin=anchor["start"], end=anchor["end"], first=suggestion["first"], second=suggestion["second"],
            summary=suggestion["summary"], context=suggestion.get("context", ""), merge=False, keep_apart=False,
        ))

    out_json.parent.mkdir(parents=True, exist_ok=True)
    cas.to_json(path=out_json, pretty_print=True)
    return out_json
