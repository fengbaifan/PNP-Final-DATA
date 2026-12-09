"""候选生成各任务共用的测试夹具：一段仿书的英文页块、两个模型的实体与断言原始输出、窗口表的写法。

第 7 章的夹具页（PAGE_TEXT）刻意放了几种要区分的情形：同一对象的全名与简称、同一种写法指两个对象
（Richelieu 既是红衣主教又是城堡；两处 the King 分属两个实体）、一个模型独有的提法、只有单侧模型做的归并。
"""

import csv
import json
from pathlib import Path

SENTS = [
    "Don Antonio Ruffo wrote to Guercino in 1660.",
    "Later, Ruffo commissioned a picture, and the King praised it.",
    "Pietro Tacca wished to come to London, but he stayed in Florence.",
    "Tacca was a Florentine sculptor who worked for Richelieu.",
    "The chateau at Richelieu was described in London in 1635, and the King admired it.",
]
PAGE_TEXT = "\n".join(SENTS) + "\n"     # 314 个字符；句子区间 [(0,44), (45,106), (107,172), (173,230), (231,313)]
PAGE2_TEXT = "Pietro Tacca went to Rome with Antonio Ruffo.\nFerdinando Tacca stayed.\nThe King agreed.\n"

# 每项是 (text, type, group, context)：模型第 1 步的一条提及原始输出
MENTIONS_A = [
    ("Don Antonio Ruffo", "person", "g1", "Don Antonio Ruffo wrote to"),
    ("Guercino", "person", "g2", "wrote to Guercino in"),
    ("Ruffo", "person", "g1", "Later, Ruffo commissioned"),
    ("the King", "person", "g3", "and the King praised"),
    ("Pietro Tacca", "person", "g4", "Pietro Tacca wished"),
    ("London", "place", "g5", "come to London, but"),
    ("Florence", "place", "g6", "stayed in Florence."),
    ("Tacca", "person", "g4", "Tacca was a Florentine"),
    ("Richelieu", "person", "g7", "worked for Richelieu."),
    ("Richelieu", "place", "g8", "chateau at Richelieu was"),
    ("London", "place", "g5", "described in London in"),
    ("the King", "person", "g3", "and the King admired"),
]
MENTIONS_B = [
    ("Don Antonio Ruffo", "person", "g1", "Don Antonio Ruffo wrote to"),
    ("Guercino", "person", "g2", "wrote to Guercino in"),
    ("Ruffo", "person", "g1", "Later, Ruffo commissioned"),
    ("a picture", "work", "g3", "commissioned a picture, and"),
    ("the King", "person", "g4", "and the King praised"),
    ("Pietro Tacca", "person", "g5", "Pietro Tacca wished"),
    ("London", "place", "g6", "come to London, but"),
    ("Florence", "place", "g7", "stayed in Florence."),
    ("Tacca", "person", "g8", "Tacca was a Florentine"),
    ("Richelieu", "person", "g9", "worked for Richelieu."),
    ("Richelieu", "place", "g10", "chateau at Richelieu was"),
    ("London", "place", "g11", "described in London in"),
]
MENTIONS_2 = [
    ("Pietro Tacca", "person", "g1", "Pietro Tacca went to"),
    ("Rome", "place", "g2", "went to Rome with"),
    ("Antonio Ruffo", "person", "g3", "with Antonio Ruffo."),
    ("Ferdinando Tacca", "person", "g4", "Ferdinando Tacca stayed."),
    ("The King", "person", "g5", "The King agreed."),
]

# 模型第 3 步的断言原始输出；编号是第 3 步清单里的页内短编号
STATEMENTS_A = [
    {"subject": "e5", "predicate": "travelled_to", "object": "e6", "kind": "relation",
     "qualifiers": {"modality": "hypothetical"}, "evidence": "wished to come to London"},
    {"subject": "e8", "predicate": "was a", "object": "Florentine sculptor", "kind": "attribute",
     "qualifiers": {}, "evidence": "Tacca was a Florentine sculptor"},
    {"subject": "e8", "predicate": "worked for", "object": "e9", "kind": "relation",
     "qualifiers": {}, "evidence": "worked for Richelieu"},
    {"subject": "e1", "predicate": "corresponded_with", "object": "e2", "kind": "relation",
     "qualifiers": {"time": "1660"}, "evidence": "Don Antonio Ruffo wrote to Guercino in 1660"},
    {"subject": "e4", "predicate": "praised", "object": "e3", "kind": "relation",
     "qualifiers": {}, "evidence": "the King praised it"},
]
STATEMENTS_B = [
    {"subject": "e5", "predicate": "travelled_to", "object": "e6", "kind": "relation",
     "qualifiers": {"modality": "hypothetical"}, "evidence": "Pietro Tacca wished to come to London"},
    {"subject": "e8", "predicate": "was a", "object": "Florentine sculptor", "kind": "attribute",
     "qualifiers": {}, "evidence": "Tacca was a Florentine sculptor"},
    {"subject": "e9", "predicate": "employed", "object": "e8", "kind": "relation",
     "qualifiers": {}, "evidence": "worked for Richelieu"},
    {"subject": "e2", "predicate": "corresponded_with", "object": "e1", "kind": "relation",
     "qualifiers": {"time": "1660"}, "evidence": "Don Antonio Ruffo wrote to Guercino in 1660"},
    {"subject": "e4", "predicate": "praised", "object": "e3", "kind": "relation",
     "qualifiers": {"modality": "uncertain"}, "evidence": "the King praised it"},
]


def write_windows(tmp_path) -> Path:
    """写一份两章的窗口表：第 7 章两页（夹具页、第二页），第 15 章一页。返回窗口目录。"""
    out = tmp_path / "windows"
    out.mkdir()
    pages = {7: [(PAGE_TEXT, "chp-7:07_CHP-7:l1-9"), (PAGE2_TEXT, "chp-7:07_CHP-7:l12-20")],
             15: [("Pietro Tacca died here.\n", "chp-15:15_CHP-15:l3-5")]}
    header = ["segment_id", "chapter", "source_file", "line_start", "line_end", "text"]
    for ch, rows in pages.items():
        with open(out / f"windows-ch{ch}.csv", "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=header)
            w.writeheader()
            for text, seg in rows:
                lo, hi = seg.split(":l")[1].split("-")
                w.writerow({"segment_id": seg, "chapter": ch,
                            "source_file": f"02-sources/02-Markdown/{ch:02d}_CHP-{ch}.md",
                            "line_start": lo, "line_end": hi, "text": text})
    return out


def ground(raw, page_text):
    """把四元组形式的提及原始输出经 locate_mentions 落地成 GroundedMention；落不了地就直接让测试失败。"""
    from experiments.expkit.goldbuild.candidates.entities import GroundedMention
    from experiments.expkit.goldbuild.candidates.locate import locate_mentions
    spans = locate_mentions(page_text, [{"text": t, "context": c} for t, _, _, c in raw])
    assert all(isinstance(s, tuple) for s in spans), spans
    return [GroundedMention(text=page_text[s:e], type=ty, group=g, start=s, end=e)
            for (s, e), (_, ty, g, _) in zip(spans, raw)]


def fixture_page_entities():
    """夹具页上两个角色的实体归并结果。"""
    from experiments.expkit.goldbuild.candidates.entities import build_page_entities
    from experiments.expkit.goldbuild.sentences import split_sentences
    return build_page_entities("c7-01", 7, PAGE_TEXT, {b for b, _ in split_sentences(PAGE_TEXT)},
                               ground(MENTIONS_A, PAGE_TEXT), ground(MENTIONS_B, PAGE_TEXT))


# ---------- 原始输出与候选目录（Task 9 起的测试用） ----------
RAW_STEPS = (("entities", "annot_a"), ("entities", "annot_b"), ("statements", "annot_a"), ("statements", "annot_b"))

#: 夹具的三个页块：页块编号 →（章，原始输出文件里的序号，segment_id，正文）
PAGES = {
    "c7-01": (7, "01", "chp-7:07_CHP-7:l1-9", PAGE_TEXT),
    "c7-02": (7, "02", "chp-7:07_CHP-7:l12-20", PAGE2_TEXT),
    "c15-01": (15, "01", "chp-15:15_CHP-15:l3-5", "Pietro Tacca died here.\n"),
}


def raw_accepted(step, role):
    """某一步、某个角色在夹具页上通过了校验的原始输出对象。"""
    if step == "entities":
        return {"mentions": [dict(zip(("text", "type", "group", "context"), m))
                             for m in (MENTIONS_A if role == "annot_a" else MENTIONS_B)]}
    return {"statements": STATEMENTS_A if role == "annot_a" else STATEMENTS_B}


def raw_accepted_for(page, step, role):
    """某页某一步某个角色通过了校验的原始输出对象。"""
    if page == "c7-01":
        return raw_accepted(step, role)
    if page == "c7-02":
        return GOOD[(step, "c7-02")]
    if step == "entities":
        return {"mentions": [{"text": "Pietro Tacca", "type": "person", "group": "g1", "context": "Pietro Tacca died"}]}
    return {"statements": []}


def entity_list_for(raw_root, page) -> str:
    """按磁盘上这一页两个角色的第 1 步输出，算出抽断言那一步给模型看的实体清单。"""
    from experiments.expkit.goldbuild.candidates.entities import page_entities_from_raw
    from experiments.expkit.goldbuild.candidates.statements import render_entity_list
    chapter, _, segment_id, text = PAGES[page]
    pe = page_entities_from_raw(raw_root, {"page": page, "segment_id": segment_id, "chapter": chapter, "text": text})
    return render_entity_list(pe, text)


def raw_record(raw_root, step, role, page="c7-01", accepted=None, problems=None, **overrides):
    """一页原始输出文件的内容；accepted 缺省取通过校验的那一份。

    抽断言的记录自动带上它依据的实体清单（entity_list，按磁盘上这一页两个角色的第 1 步输出算出）。
    overrides 可以改写或增补任意字段。
    """
    _, _, segment_id, _ = PAGES[page]
    if accepted is None and problems is None:
        accepted = raw_accepted_for(page, step, role)
    record = {"page": page, "segment_id": segment_id, "accepted": accepted, "problems": problems,
              "usage": {"prompt_tokens": 1, "completion_tokens": 1}, "seconds": 0.1}
    if step == "statements" and accepted is not None:
        record["entity_list"] = entity_list_for(raw_root, page)
    record.update(overrides)
    return record


def write_raw_page(raw_root, page, records=None) -> Path:
    """写一页的四个原始输出文件。

    records 可覆盖 {(step, role): 记录、None（不写）或 "keep"（不动磁盘上已有的那一份）}。
    """
    chapter, index, _, _ = PAGES[page]
    for step, role in RAW_STEPS:
        override = (records or {}).get((step, role))
        if override == "keep":
            continue
        rec = override if override is not None else raw_record(raw_root, step, role, page=page)
        d = raw_root / role / step / f"ch{chapter}"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{index}.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
    return raw_root


def write_raw_outputs(raw_root, records=None) -> Path:
    """写 c7-01 的四个原始输出文件。"""
    return write_raw_page(raw_root, "c7-01", records)


def write_all_raw_outputs(raw_root) -> Path:
    """写夹具三个页块的全部原始输出文件。"""
    for page in PAGES:
        write_raw_page(raw_root, page)
    return raw_root


def candidates_dir_with_page_one(tmp_path) -> Path:
    """用夹具的四个原始输出写出只有 c7-01 一页的候选目录，返回候选目录。"""
    from experiments.expkit.goldbuild.candidates.build import build_candidates
    out = tmp_path / "candidates"
    build_candidates(write_windows(tmp_path), write_raw_outputs(tmp_path / "raw"), out, (7,), pages=["c7-01"])
    return out


# ---------- 调模型两步的假客户端（Task 10 起） ----------
def _mentions(rows):
    return {"mentions": [dict(zip(("text", "type", "group", "context"), m)) for m in rows]}


#: 夹具两页上「合格」的回复：抽实体的回复按角色各给一份（由调用方用 good= 指定），这里是 annot_a 的那一份。
GOOD = {
    ("entities", "c7-01"): _mentions(MENTIONS_A),
    ("entities", "c7-02"): _mentions(MENTIONS_2),
    ("statements", "c7-01"): {"statements": STATEMENTS_A},
    ("statements", "c7-02"): {"statements": [
        {"subject": "e1", "predicate": "travelled_to", "object": "e2", "kind": "relation", "qualifiers": {}, "evidence": "went to Rome"}]},
}
BAD_MENTIONS = _mentions([("Paris", "person", "g1", "Paris")])
BAD_STATEMENTS = {"statements": [
    {"subject": "e8", "predicate": "was a", "object": "e18", "kind": "attribute", "evidence": "Tacca was a Florentine sculptor"}]}


class FakeCandidateClient:
    """按提示词第一行区分步骤，按页块正文识别页块。replies 里列出的回复按次序先用，用完后回 good。"""

    def __init__(self, good=None, replies=None):
        self.good = good or {}
        self.replies = {k: list(v) for k, v in (replies or {}).items()}
        self.n = 0
        self.seen = []

    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.n += 1
        prompt = messages[0]["content"]
        self.seen.append(messages)
        step = "entities" if prompt.startswith("任务：列出本页全部实体提及。") else "statements"
        page = "c7-02" if "Rome with Antonio Ruffo" in prompt else "c7-01"
        key = (step, page)
        reply = self.replies[key].pop(0) if self.replies.get(key) else self.good.get(key, GOOD[key])
        return json.dumps(reply, ensure_ascii=False), {"prompt_tokens": 1, "completion_tokens": 1}

    def cost_row(self, usage, **kw):
        return {"usd": 0.0, "tokens_in": 1, "tokens_out": 1, "calls": 1, **kw}


class TruncatingClient:
    """每次都返回同一段被截断的 JSON 文本的假客户端（模拟输出被 max_tokens 截断）。"""

    sampling_channel = "http"

    def __init__(self, text):
        self.text = text
        self.n = 0

    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.n += 1
        return self.text, {"prompt_tokens": 1, "completion_tokens": 1}

    def cost_row(self, usage, **kw):
        return {"usd": 0.0, "tokens_in": 1, "tokens_out": 1, "calls": 1, **kw}
