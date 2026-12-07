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

from experiments.expkit.gold import page_index, read_pages
from experiments.expkit.match.predicates import load as load_predicate_table
from experiments.expkit.match.predicates import symmetric_predicates
from experiments.expkit.synth.candidates import render
from experiments.expkit.synth.candidates.clusters import build_entity_rows
from experiments.expkit.synth.candidates.entities import GroundedMention, build_page_entities
from experiments.expkit.synth.candidates.locate import locate_mentions
from experiments.expkit.synth.candidates.sentences import split_sentences
from experiments.expkit.synth.candidates.statements import build_statement_candidates, render_entity_list

CONFIGS = Path(__file__).resolve().parents[3] / "configs"
STEPS = ("entities", "statements")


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


def build_page_document(page: dict, pe, statements: list[dict]) -> dict:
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
        "entities": pe.entities,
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


def build_candidates(
    windows_dir: Path,
    raw_root: Path,
    out_dir: Path,
    chapters: Sequence[int],
    roles: tuple[str, str] = ("annot_a", "annot_b"),
    pages: Sequence[str] | None = None,
) -> dict:
    """写出全部候选产物，返回 `manifest.json` 的内容。有页块没生成候选时，写完后抛 ValueError 点名。"""
    windows_dir, raw_root, out_dir = Path(windows_dir), Path(raw_root), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    _reset_outputs(out_dir, chapters, pages)
    predicates = CONFIGS / "predicates.json"
    vocabulary, symmetric = set(load_predicate_table(predicates)), symmetric_predicates(predicates)

    docs_by_chapter: dict[int, list[dict]] = {chapter: [] for chapter in chapters}
    page_entities: list = []
    manifest_pages: list[dict] = []
    manifest_rejected: list[dict] = []
    manifest_failed: list[dict] = []
    for chapter in chapters:
        for page in read_pages(windows_dir / f"windows-ch{chapter}.csv", chapter):
            if pages is not None and page["page"] not in pages:
                continue
            failed: dict[tuple[str, str], list[str]] = {}
            records: dict[tuple[str, str], dict] = {}
            for step in STEPS:
                for role in roles:
                    record = load_raw(raw_root, role, step, chapter, page["page"])
                    if record is None:
                        failed[(step, role)] = ["缺少原始输出文件"]
                    elif record["problems"]:
                        failed[(step, role)] = list(record["problems"])
                    else:
                        records[(step, role)] = record
            if failed:
                manifest_failed.extend(
                    {"page": page["page"], "step": step, "role": role, "reasons": reasons}
                    for (step, role), reasons in failed.items()
                )
                continue

            spans = split_sentences(page["text"])
            pe = build_page_entities(
                page["page"], chapter, page["text"], {b for b, _ in spans},
                grounded_mentions(page["text"], records[("entities", roles[0])]["accepted"]["mentions"]),
                grounded_mentions(page["text"], records[("entities", roles[1])]["accepted"]["mentions"]),
                roles,
            )
            # 抽断言那一步是看着某一版实体清单写的；第 1 步重做过，旧的断言就不能再用了
            entity_list = render_entity_list(pe, page["text"])
            stale = [role for role in roles if records[("statements", role)].get("entity_list") != entity_list]
            if stale:
                manifest_failed.extend(
                    {"page": page["page"], "step": "statements", "role": role,
                     "reasons": ["这份断言输出依据的实体清单已经变了，需重跑第 3 步"]}
                    for role in stale
                )
                continue
            statements = build_statement_candidates(
                page["page"], page["text"], spans, pe,
                records[("statements", roles[0])]["accepted"]["statements"],
                records[("statements", roles[1])]["accepted"]["statements"],
                roles=roles, symmetric=symmetric,
            )
            docs_by_chapter[chapter].append(build_page_document(page, pe, statements))
            page_entities.append(pe)
            manifest_pages.append({
                "page": page["page"],
                "segment_id": page["segment_id"],
                "sentences": len(spans),
                "entities": len(pe.entities),
                "entities_type_empty": sum(1 for e in pe.entities if e["type"] is None),
                "mentions": sum(len(e["mentions"]) for e in pe.entities),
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

    rows = build_entity_rows(page_entities)
    for chapter, docs in docs_by_chapter.items():
        folder = out_dir / f"ch{chapter}"
        for doc in docs:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{page_index(doc['page'])}.json").write_text(
                json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        # 可读稿要用全部页块的实体行：合并建议可以指向别的章的实体
        (out_dir / f"review-ch{chapter}.md").write_text(
            render.render_chapter(chapter, docs, rows, vocabulary), encoding="utf-8")
    (out_dir / "entities.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    manifest = {"pages": manifest_pages, "rejected_items": manifest_rejected, "failed": manifest_failed}
    (out_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    if manifest_failed:
        missing = sorted({f["page"] for f in manifest_failed},
                         key=lambda p: (int(p[1:].split("-")[0]), int(page_index(p))))
        raise ValueError("以下页块没有生成候选：" + "、".join(missing))
    return manifest
