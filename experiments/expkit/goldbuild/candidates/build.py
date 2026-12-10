"""候选生成（设计说明 4.1 第 4 步、4.3）：只读两个模型各步的原始输出，不调模型。

写出四样产物：每个页块一份自包含的候选 JSON（`ch{章}/{序号}.json`）、全部页块的实体清单 `entities.jsonl`、
每章一份按句分组的可读稿 `review-ch{章}.md`、汇总 `manifest.json`。同一份原始输出重复生成，编号不变。
校验重试用尽仍不过的页块不生成候选，逐项记进 `manifest.json` 的 `failed`，写完其余产物后报错点名。
重试用尽后逐条被拒的提及或断言没有进候选，逐条记在 `manifest.json` 的 `rejected_items`（页块、步骤、角色、原因、模型的原话）。
"""
from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TypedDict

from experiments.expkit.gold import PREDICATES_CONFIG
from experiments.expkit.goldbuild.candidates import review_markdown
from experiments.expkit.goldbuild.candidates.clusters import build_entity_rows
from experiments.expkit.goldbuild.candidates.entities import (
    PageEntities,
    build_page_entities,
    grounded_mentions,
    load_raw,
)
from experiments.expkit.goldbuild.candidates.extract import PageWindow
from experiments.expkit.goldbuild.candidates.statements import (
    build_statement_candidates,
    render_entity_list,
)
from experiments.expkit.goldbuild.sentences import split_sentences
from experiments.expkit.match.predicates import load as load_predicate_table
from experiments.expkit.match.predicates import symmetric_predicates
from experiments.expkit.text_windows import page_index, page_order, read_pages

STEPS = ("entities", "statements")


class CandidateManifest(TypedDict):
    """候选生成汇总（`manifest.json`）。"""

    pages: list[dict[str, Any]]
    rejected_items: list[dict[str, Any]]
    failed: list[dict[str, Any]]


def build_page_document(
    page: PageWindow,
    page_entities: PageEntities,
    statements: list[dict[str, Any]],
) -> dict[str, Any]:
    """一个页块的自包含候选文件（设计说明 4.3）。"""
    spans = split_sentences(page["text"])
    return {
        "page": page["page"],
        "segment_id": page["segment_id"],
        "chapter": page["chapter"],
        "source_file": page["source_file"],
        "line_start": page["line_start"],
        "line_end": page["line_end"],
        "text": page["text"],
        "sentences": [{"id": f"{page['page']}:s{i}", "start": b, "end": e} for i, (b, e) in enumerate(spans, start=1)],
        "entities": page_entities.entities,
        "statements": statements,
    }


def _reset_outputs(out_dir: Path, chapters: Sequence[int], pages: Sequence[str] | None = None) -> None:
    """清掉这次要重生成的产物，免得上一次留下的页块混在这一次的结果里。

    没给 pages 时按章整体清空。给了 pages（只生成几页）时只清所选页块的 JSON；输出目录里若已经有本次未选页块的
    候选，就拒绝并点名——候选生成不调模型，要更新就整体重跑，试跑几页请换一个空的输出目录。
    """
    if pages is not None:
        kept = [
            f"{folder.name}-{stale.stem}"
            for folder in sorted(out_dir.glob("ch*")) if folder.is_dir()
            for stale in sorted(folder.glob("*.json"))
            if f"{folder.name}-{stale.stem}" not in pages
        ]
        if kept:
            raise ValueError(
                "输出目录里已有本次未选页块的候选（" + "、".join(kept)
                + "）；去掉 --pages 整体重跑，或换一个空的输出目录")
    for name in ("entities.jsonl", "manifest.json"):
        (out_dir / name).unlink(missing_ok=True)
    for chapter in chapters:
        (out_dir / f"review-ch{chapter}.md").unlink(missing_ok=True)
        folder = out_dir / f"ch{chapter}"
        if folder.is_dir():
            for stale in folder.glob("*.json"):
                if pages is None or f"c{chapter}-{stale.stem}" in pages:
                    stale.unlink()


def _load_page_raw_records(
    raw_root: Path,
    roles: tuple[str, str],
    chapter: int,
    page_id: str,
) -> tuple[dict[tuple[str, str], dict[str, Any]], list[dict[str, Any]]]:
    """读取单页两步×两角色的原始输出，并把缺失或未通过项整理为 manifest_failed 条目。"""
    records: dict[tuple[str, str], dict[str, Any]] = {}
    failures: list[dict[str, Any]] = []
    for step in STEPS:
        for role in roles:
            record = load_raw(raw_root, role, step, chapter, page_id)
            if record is None:
                failures.append({"page": page_id, "step": step, "role": role, "reasons": ["缺少原始输出文件"]})
            elif record["problems"]:
                failures.append({"page": page_id, "step": step, "role": role, "reasons": list(record["problems"])})
            else:
                records[(step, role)] = record
    return records, failures


def build_candidates(
    windows_dir: Path,
    raw_root: Path,
    out_dir: Path,
    chapters: Sequence[int],
    roles: tuple[str, str] = ("annot_a", "annot_b"),
    pages: Sequence[str] | None = None,
    predicates_path: Path = PREDICATES_CONFIG,
) -> CandidateManifest:
    """写出全部候选产物，返回 `manifest.json` 的内容。有页块没生成候选时，写完后抛 ValueError 点名。"""
    windows_dir, raw_root, out_dir = Path(windows_dir), Path(raw_root), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _reset_outputs(out_dir, chapters, pages)
    vocabulary, symmetric = set(load_predicate_table(predicates_path)), symmetric_predicates(predicates_path)

    docs_by_chapter: dict[int, list[dict[str, Any]]] = {chapter: [] for chapter in chapters}
    page_entities_list: list[PageEntities] = []
    manifest_pages: list[dict[str, Any]] = []
    manifest_rejected: list[dict[str, Any]] = []
    manifest_failed: list[dict[str, Any]] = []
    for chapter in chapters:
        for page in read_pages(windows_dir / f"windows-ch{chapter}.csv", chapter):
            if pages is not None and page["page"] not in pages:
                continue
            records, failures = _load_page_raw_records(raw_root, roles, chapter, page["page"])
            if failures:
                manifest_failed.extend(failures)
                continue

            spans = split_sentences(page["text"])
            page_ent = build_page_entities(
                page["page"], chapter, page["text"], {b for b, _ in spans},
                grounded_mentions(page["text"], records[("entities", roles[0])]["accepted"]["mentions"]),
                grounded_mentions(page["text"], records[("entities", roles[1])]["accepted"]["mentions"]),
                roles,
            )
            # 抽断言那一步是看着某一版实体清单写的；第 1 步重做过，旧的断言就不能再用了
            entity_list = render_entity_list(page_ent, page["text"])
            stale = [role for role in roles if records[("statements", role)].get("entity_list") != entity_list]
            if stale:
                manifest_failed.extend(
                    {"page": page["page"], "step": "statements", "role": role,
                     "reasons": ["这份断言输出依据的实体清单已经变了，需重跑第 3 步"]}
                    for role in stale
                )
                continue
            statements = build_statement_candidates(
                page["page"], page["text"], spans, page_ent,
                records[("statements", roles[0])]["accepted"]["statements"],
                records[("statements", roles[1])]["accepted"]["statements"],
                roles=roles, symmetric=symmetric,
            )
            docs_by_chapter[chapter].append(build_page_document(page, page_ent, statements))
            page_entities_list.append(page_ent)
            manifest_pages.append({
                "page": page["page"],
                "segment_id": page["segment_id"],
                "sentences": len(spans),
                "entities": len(page_ent.entities),
                "entities_type_empty": sum(1 for e in page_ent.entities if e["type"] is None),
                "mentions": sum(len(e["mentions"]) for e in page_ent.entities),
                "statements": len(statements),
                "statements_both": sum(1 for s in statements if len(s["proposed_by"]) == 2),
                "raw_statements": {
                    role: len(records[("statements", role)]["accepted"]["statements"]) for role in roles},
            })
            # 重试用尽后逐条被拒的提及或断言：没有进候选，但逐条记在这里，连同原因与模型的原话
            manifest_rejected.extend(
                {"page": page["page"], "step": step, "role": role, **item}
                for (step, role), record in records.items() for item in record.get("rejected", [])
            )

    rows = build_entity_rows(page_entities_list)
    for chapter, docs in docs_by_chapter.items():
        folder = out_dir / f"ch{chapter}"
        for doc in docs:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{page_index(doc['page'])}.json").write_text(
                json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        # 可读稿要用全部页块的实体行：合并建议可以指向别的章的实体
        (out_dir / f"review-ch{chapter}.md").write_text(
            review_markdown.render_chapter(chapter, docs, rows, vocabulary), encoding="utf-8")
    (out_dir / "entities.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    manifest: CandidateManifest = {
        "pages": manifest_pages,
        "rejected_items": manifest_rejected,
        "failed": manifest_failed,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    if manifest_failed:
        missing = sorted({f["page"] for f in manifest_failed}, key=page_order)
        raise ValueError("以下页块没有生成候选：" + "、".join(missing))
    return manifest
