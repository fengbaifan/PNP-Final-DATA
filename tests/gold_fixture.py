"""读金标与建库各任务共用的测试夹具：一个人造的小金标（两章三页）、窗口表。

全部是人造的英文短文，不含书稿。金标的字段以设计说明 4.6 为准：
`entities.jsonl` 一行一个实体（`id`、`name`、`type`、`pages`、`mentions`），`statements.jsonl` 一行一条断言
（`id`、`segment_id`、`subject`、`predicate`、`object`、`kind`、`qualifiers`、`evidence`、`origin`）。
"""

import csv
import json
from pathlib import Path

#: 页块编号 → 页块（与窗口表的列一致）
GOLD_PAGES = {
    "c7-01": {"segment_id": "chp-7:07_CHP-7:l10-12", "chapter": 7, "source_file": "02-sources/02-Markdown/07_CHP-7.md",
              "line_start": 10, "line_end": 12,
              "text": ("Pietro Tacca, a Florentine sculptor, worked for the Grand Duke.\n"
                       "Later Tacca went to Rome.\n"
                       "He never went to London, and perhaps he wished to see Paris.\n")},
    "c7-02": {"segment_id": "chp-7:07_CHP-7:l20-20", "chapter": 7, "source_file": "02-sources/02-Markdown/07_CHP-7.md",
              "line_start": 20, "line_end": 20,
              "text": "Antonio Ruffo wrote to Guercino in 1660.\n"},
    "c15-01": {"segment_id": "chp-15:15_CHP-15:l3-3", "chapter": 15, "source_file": "02-sources/02-Markdown/15_CHP-15.md",
               "line_start": 3, "line_end": 3,
               "text": "Pietro Tacca died here.\n"},
}


def _mention(mid, page, text, type_):
    """一处提及：在所在页块正文里找出这处文字的位置。"""
    body = GOLD_PAGES[page]["text"]
    start = body.index(text)
    return {"id": mid, "segment_id": GOLD_PAGES[page]["segment_id"], "start": start, "end": start + len(text),
            "text": text, "type": type_}


def _statement(sid, subject, predicate, object_, kind, qualifiers, quote):
    page = sid.split(":")[0]
    body = GOLD_PAGES[page]["text"]
    start = body.index(quote)
    return {"id": sid, "segment_id": GOLD_PAGES[page]["segment_id"], "subject": subject, "predicate": predicate,
            "object": object_, "kind": kind, "qualifiers": qualifiers,
            "evidence": {"start": start, "end": start + len(quote), "quote": quote}, "origin": [sid]}


def gold_entities():
    """夹具金标的实体行：`c7-01:e1`（Pietro Tacca）是跨章的簇，在 `c7-01` 与 `c15-01` 各有一处提及。"""
    return [
        {"id": "c7-01:e1", "name": "Pietro Tacca", "type": "person", "pages": ["c7-01", "c15-01"],
         "mentions": [_mention("c7-01:m1", "c7-01", "Pietro Tacca", "person"),
                      _mention("c15-01:m1", "c15-01", "Pietro Tacca", "person")]},
        {"id": "c7-01:e2", "name": "the Grand Duke", "type": "person", "pages": ["c7-01"],
         "mentions": [_mention("c7-01:m2", "c7-01", "the Grand Duke", "person")]},
        {"id": "c7-01:e3", "name": "Rome", "type": "place", "pages": ["c7-01"],
         "mentions": [_mention("c7-01:m3", "c7-01", "Rome", "place")]},
        {"id": "c7-01:e4", "name": "London", "type": "place", "pages": ["c7-01"],
         "mentions": [_mention("c7-01:m4", "c7-01", "London", "place")]},
        {"id": "c7-01:e5", "name": "Paris", "type": "place", "pages": ["c7-01"],
         "mentions": [_mention("c7-01:m5", "c7-01", "Paris", "place")]},
        {"id": "c7-02:e1", "name": "Guercino", "type": "person", "pages": ["c7-02"],
         "mentions": [_mention("c7-02:m1", "c7-02", "Guercino", "person")]},
        {"id": "c7-02:e2", "name": "Antonio Ruffo", "type": "person", "pages": ["c7-02"],
         "mentions": [_mention("c7-02:m2", "c7-02", "Antonio Ruffo", "person")]},
    ]


def gold_statements():
    """夹具金标的断言行。成立的图谱边是 `c7-01:001`、`c7-01:002`、`c7-02:001`（最后一条的谓词在词表外）。"""
    return [
        _statement("c7-01:001", "c7-01:e1", "travelled_to", "c7-01:e3", "relation", {}, "Later Tacca went to Rome"),
        _statement("c7-01:002", "c7-01:e1", "employed_by", "c7-01:e2", "relation", {}, "worked for the Grand Duke"),
        _statement("c7-01:003", "c7-01:e1", "was a", "Florentine sculptor", "attribute", {}, "a Florentine sculptor"),
        _statement("c7-01:004", "c7-01:e1", "travelled_to", "c7-01:e4", "relation", {"polarity": "negated"},
                   "He never went to London"),
        _statement("c7-01:005", "c7-01:e1", "travelled_to", "c7-01:e5", "relation", {"modality": "hypothetical"},
                   "he wished to see Paris"),
        _statement("c7-02:001", "c7-02:e2", "wrote to", "c7-02:e1", "relation", {"time": "1660"},
                   "Antonio Ruffo wrote to Guercino in 1660"),
        _statement("c15-01:001", "c7-01:e1", "died in", "here", "attribute", {}, "Pietro Tacca died here"),
    ]


UNCHANGED = object()


def write_gold(gold_dir, *, entities=UNCHANGED, statements=UNCHANGED, matches=None):
    """把夹具金标写成一个金标目录；返回该目录。

    `entities`、`statements` 缺省用夹具里的行，可以换成改造过的行；给 `None` 表示不写这张表。
    """
    gold_dir = Path(gold_dir)
    gold_dir.mkdir(parents=True, exist_ok=True)
    for name, default, rows in (("entities.jsonl", gold_entities, entities), ("statements.jsonl", gold_statements, statements)):
        if rows is UNCHANGED:
            rows = default()
        if rows is not None:
            (gold_dir / name).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    if matches is not None:
        from experiments.expkit.match.match_table import write_matches
        write_matches(gold_dir, matches)
    return gold_dir


def write_gold_windows(windows_dir):
    """把夹具的三页写成窗口表（`windows-ch7.csv`、`windows-ch15.csv`）；返回窗口目录。"""
    windows_dir = Path(windows_dir)
    windows_dir.mkdir(parents=True, exist_ok=True)
    for chapter in (7, 15):
        with open(windows_dir / f"windows-ch{chapter}.csv", "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["segment_id", "chapter", "source_file", "line_start", "line_end", "text"])
            writer.writeheader()
            for page_id, page in GOLD_PAGES.items():
                if page["chapter"] == chapter:
                    writer.writerow({"segment_id": page["segment_id"], "chapter": chapter,
                                     "source_file": page["source_file"], "line_start": page["line_start"],
                                     "line_end": page["line_end"], "text": page["text"]})
    return windows_dir


def read_gold(gold_dir):
    from experiments.expkit.gold import load_gold
    return load_gold(Path(gold_dir))


# ---------- 候选目录（建库的测试用） ----------

def write_candidates(tmp_path, *, overrides=None):
    """三页的候选目录（`candidate_fixture` 的人造页块与两个模型的原始输出）；返回（窗口目录、候选目录）。

    `overrides` 是 `{(页块, 步骤, 角色): 输出}`，用来替换某一页某一步某个角色的输出。输出可以是一份完整的原始输出记录
    （用 `candidate_fixture.raw_record` 造，再改 `accepted` 等字段），也可以只是通过校验的那份输出本身。改了实体输出的，
    各角色断言记录里依据的实体清单会按新的实体输出重算。
    """
    from candidate_fixture import PAGES, raw_record, write_all_raw_outputs, write_raw_page, write_windows
    from experiments.expkit.goldbuild.candidates.build import build_candidates

    def record_for(raw_root, page, step, role, value):
        record = raw_record(raw_root, step, role, page=page)      # 断言记录依据的实体清单按磁盘上现有的实体输出算
        return {**record, **value} if "accepted" in value or "problems" in value else {**record, "accepted": value}

    tmp_path = Path(tmp_path)
    tmp_path.mkdir(parents=True, exist_ok=True)
    overrides = dict(overrides or {})
    windows = write_windows(tmp_path)
    raw = write_all_raw_outputs(tmp_path / "raw")
    for page in PAGES:
        def replaced(step):
            return {(step, role): record_for(raw, page, step, role, value)
                    for (p, s, role), value in overrides.items() if p == page and s == step}

        write_raw_page(raw, page, replaced("entities"))           # 先让实体输出的替换落盘，再算断言记录依据的实体清单
        write_raw_page(raw, page, {**replaced("entities"), **replaced("statements")})
    out = tmp_path / "candidates"
    build_candidates(windows, raw, out, (7, 15))
    return windows, out


def read_candidate(candidates_dir, page):
    """读某一页的候选文件。"""
    chapter, _, index = page[1:].partition("-")
    return json.loads((Path(candidates_dir) / f"ch{chapter}" / f"{index}.json").read_text(encoding="utf-8"))


# ---------- 审定记录（建库的测试用） ----------

BY, AT = "zhang", "2026-12-08T10:00:00"


def record(action, object_id, **payload):
    """一条审定记录（字典）。"""
    return {"object": object_id, "action": action, "by": BY, "at": AT, **payload}


def candidate_pages(candidates_dir):
    """候选目录里的全部页块编号，按先后。"""
    return sorted((json.loads(p.read_text(encoding="utf-8"))["page"] for p in Path(candidates_dir).glob("ch*/*.json")),
                  key=lambda p: (int(p[1:].split("-")[0]), int(p.split("-")[1])))


def same_chapter_pairs(candidates_dir):
    """候选目录里的同章合并建议，一对只列一次，按编号先后。"""
    from experiments.expkit.gold import id_key
    rows = [json.loads(line) for line in (Path(candidates_dir) / "entities.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    def chapter(page_id):
        return int(page_id[1:].split("-")[0])

    pairs = {tuple(sorted((row["id"], other), key=id_key)) for row in rows for other in row["merge_suggestions"]
             if chapter(row["id"].split(":")[0]) == chapter(other.split(":")[0])}
    return sorted(pairs, key=lambda pair: (id_key(pair[0]), id_key(pair[1])))


def keep_all_records(candidates_dir):
    """一份完整的审定记录：每条候选断言都保留、每对同章合并建议都回答「不是同一对象」、类型留空的实体都定型。"""
    records = [record("keep", s["id"]) for page in candidate_pages(candidates_dir)
               for s in read_candidate(candidates_dir, page)["statements"]]
    records += [record("keep_apart", second, **{"from": first}) for first, second in same_chapter_pairs(candidates_dir)]
    records += [record("set_type", e["id"], type=e["mentions"][0]["type"]) for page in candidate_pages(candidates_dir)
                for e in read_candidate(candidates_dir, page)["entities"] if e["type"] is None]
    return records


def without(records, *object_ids):
    """去掉针对这几个对象的记录。"""
    return [r for r in records if r["object"] not in object_ids]


def replaced(records, *new_records):
    """把针对同对象的旧记录换成新的（新记录排在最后）。"""
    objects = {r["object"] for r in new_records}
    return [r for r in records if r["object"] not in objects] + list(new_records)


def write_records(record_dir, main=(), pages=None):
    """把审定记录写成记录目录：主记录文件与各页的文件（原来有、这次没给的文件删掉）；返回目录。"""
    record_dir = Path(record_dir)
    record_dir.mkdir(parents=True, exist_ok=True)
    main_path = record_dir / "adjudication-record.jsonl"
    if main:
        main_path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in main), encoding="utf-8")
    else:
        main_path.unlink(missing_ok=True)
    for page, rows in (pages or {}).items():
        path = record_dir / "adjudication-pages" / f"{page}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return record_dir


# ---------- 任意内容的小金标（评分各环节的测试用） ----------

def make_page(page_id, text, *, segment_id=None, line_start=1):
    """一个页块：编号（如 c7-01）、正文；章从编号里取，`segment_id` 缺省写成 `chp-<章>:s<页序>`。"""
    chapter, _, index = page_id[1:].partition("-")
    return {"page": page_id, "segment_id": segment_id or f"chp-{chapter}:s{index}", "chapter": int(chapter),
            "source_file": f"{int(chapter):02d}_CHP-{chapter}.md", "line_start": line_start,
            "line_end": line_start + text.count("\n"), "text": text, "_mentions": 0}


def make_entity(page, number, name, type_, texts, *, entity_id=None):
    """一个实体行：编号 `{页块}:e{number}`，提及是 `texts` 里每一处在页块正文里的位置（都归这一个实体）。

    跨页的簇：先在一页上建实体，再用 `add_mention` 把别的页上的提法加进去。
    """
    entity = {"id": entity_id or f"{page['page']}:e{number}", "name": name, "type": type_, "pages": [page["page"]], "mentions": []}
    for text in texts:
        add_mention(entity, page, text, type_)
    return entity


def add_mention(entity, page, text, type_=None):
    """给实体加上一处提及（在 `page` 正文里定位 `text` 第一次出现的地方）。"""
    page["_mentions"] += 1
    start = page["text"].index(text)
    entity["mentions"].append({"id": f"{page['page']}:m{page['_mentions']}", "segment_id": page["segment_id"],
                               "start": start, "end": start + len(text), "text": text, "type": type_ or entity["type"]})
    if page["page"] not in entity["pages"]:
        entity["pages"].append(page["page"])
    return entity["mentions"][-1]


def make_statement(page, number, subject, predicate, object_, quote, *, kind="relation", qualifiers=None):
    """一条断言行：编号 `{页块}:{number:03d}`，证据是 `quote` 在页块正文里第一次出现的地方。"""
    start = page["text"].index(quote)
    return {"id": f"{page['page']}:{number:03d}", "segment_id": page["segment_id"], "subject": subject, "predicate": predicate,
            "object": object_, "kind": kind, "qualifiers": qualifiers or {},
            "evidence": {"start": start, "end": start + len(quote), "quote": quote}, "origin": [f"{page['page']}:{number:03d}"]}


def write_pages(windows_dir, pages):
    """把几个页块写成窗口表（按章分文件）；返回窗口目录。"""
    windows_dir = Path(windows_dir)
    windows_dir.mkdir(parents=True, exist_ok=True)
    for chapter in sorted({page["chapter"] for page in pages}):
        with open(windows_dir / f"windows-ch{chapter}.csv", "w", encoding="utf-8-sig", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=["segment_id", "chapter", "source_file", "line_start", "line_end", "text"])
            writer.writeheader()
            for page in pages:
                if page["chapter"] == chapter:
                    writer.writerow({key: page[key] for key in writer.fieldnames})
    return windows_dir


def write_custom_gold(gold_dir, entities, statements, *, matches=None):
    """用 `make_entity`、`make_statement` 造的行写成一个金标目录；返回该目录。"""
    return write_gold(gold_dir, entities=entities, statements=statements, matches=matches)
