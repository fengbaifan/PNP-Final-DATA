"""QA 题集装置：schema 校验、单跳/无据题确定性生成与规则判分。

全确定性（种子可复现、零 LLM 成本）；模板在 configs/qa-templates.json。
多跳（gen_multi_hop）与限定敏感（gen_qualifier）生成同在此模块。
"""
from __future__ import annotations

import json
import random
import unicodedata
from pathlib import Path

from experiments.expkit.analysis import spans
from experiments.expkit.qa.retrieval import ku_display

TEMPLATE_PATH = Path(__file__).resolve().parents[2] / "configs" / "qa-templates.json"

QTYPES = {"single", "multi", "qualifier", "unsupported"}

# 归一后剥离的首尾字符（空白 + 中西句读）
_STRIP = (" \t\r\n.,;:!?()[]{}\"'‘’“”·—–-…"
          "。，、；：！？（）【】《》〈〉「」『』")


def normalize_answer(s: str) -> str:
    """lower + 全角→半角（NFKC）+ 折叠内部换行/多空白为单空格 + 去首尾句读。内部标点保留（供词边界判断）。"""
    s = unicodedata.normalize("NFKC", str(s)).lower()
    s = " ".join(s.split())
    return s.strip(_STRIP)


def _expand_article_variants(aliases: list[str]) -> list[str]:
    """对带英文前导定冠词（如 'the Bentivoglio'）且主体词长 >= 4 的别名自动补齐无冠词变体，消除冠词误判。"""
    out: list[str] = []
    seen: set[str] = set()
    for raw in aliases:
        norm = normalize_answer(raw)
        if not norm:
            continue
        if norm not in seen:
            seen.add(norm)
            out.append(norm)
        if norm.startswith("the "):
            stripped = norm[4:].strip(_STRIP)
            if len(stripped) >= 4 and stripped not in seen:
                seen.add(stripped)
                out.append(stripped)
    return out


def _is_wordish(ch: str) -> bool:
    """字母/数字/汉字（CJK 表意即 Unicode alpha，isalnum 已覆盖三者）。"""
    return ch.isalnum()


def score_single(answer: str, aliases: list[str]) -> int:
    """归一相等，或 alias（含前导定冠词剥离变体）以词边界出现于答案 → 1；否则 0。"""
    a = normalize_answer(answer)
    if not a:
        return 0
    a_no_the = a[4:].strip(_STRIP) if a.startswith("the ") else a
    for al in _expand_article_variants(aliases):
        if a == al or (len(al) >= 4 and a_no_the == al):
            return 1
        start = 0
        while True:
            i = a.find(al, start)
            if i < 0:
                break
            j = i + len(al)
            before = a[i - 1] if i > 0 else ""
            after = a[j] if j < len(a) else ""
            if not (before and _is_wordish(before)) and not (after and _is_wordish(after)):
                return 1
            start = i + 1
    return 0


_REFUSAL_PATTERNS = ["不知道", "无据", "未提及", "未记载", "没有记载", "无法确认",
                     "无从查证", "not mentioned", "no information",
                     "cannot determine", "no record"]


def is_refusal(text: str) -> bool:
    s = str(text).lower()
    return any(p in s for p in _REFUSAL_PATTERNS)


def load_templates() -> dict:
    return json.loads(TEMPLATE_PATH.read_text(encoding="utf-8"))


def validate_qa(rows: list[dict]) -> list[str]:
    """返回问题清单（空 = 全部合规）。"""
    problems: list[str] = []
    seen: set[str] = set()
    for r in rows:
        qid = r.get("question_id", "")
        if qid in seen:
            problems.append(f"question_id 重复: {qid}")
        seen.add(qid)
        if r.get("qtype") not in QTYPES:
            problems.append(f"qtype 非法: {r.get('qtype')!r}（{qid}）")
        if not r.get("gold_answer"):
            problems.append(f"gold_answer 为空（{qid}）")
        if r.get("qtype") == "unsupported":
            if r.get("gold_answer") != "书内无据" or r.get("gold_evidence"):
                problems.append(f"unsupported 题金标须为书内无据且无证据（{qid}）")
        elif not r.get("gold_evidence"):
            problems.append(f"{r.get('qtype')} 需证据（{qid}）")
    return problems


def _rel_evidence(r: dict) -> list[dict]:
    return [{"source_file": r["source_file"], "source_span": r["source_span"]}]


def _aliases(names: dict, ku_id: str, extra_aliases: dict[str, list[str]] | None = None) -> list[str]:
    zh, en = names.get(ku_id, (ku_id, ""))
    out: list[str] = []
    for cand in [zh, en] + list((extra_aliases or {}).get(ku_id, ())):
        c = str(cand or "").strip()
        if c and c not in out:
            out.append(c)
    return out or [ku_id]


def _edge_segments(r: dict) -> set[str]:
    raw = str(r.get("segment_ids") or r.get("source_id") or "").strip()
    if raw:
        return {x.strip() for x in raw.split(";") if x.strip()}
    sf = str(r.get("source_file") or "").strip()
    ss = str(r.get("source_span") or "").strip()
    return {f"{sf}:{ss}"} if (sf or ss) else set()


def _is_affirmed(r: dict) -> bool:
    """这条关系是不是原书肯定的一件事。polarity=negated 是原书否认这件事，不能当事实用。"""
    return str(r.get("polarity") or "affirmed").strip().lower() != "negated"


def _is_book_locatable(r: dict, resolver=None) -> bool:
    """E3 有据题准入铁律：必须为 status=='formal' 且 origin=='book'，且具备可解析的原书 .md 行号跨度。
    彻底排除 origin=='external' 的外部网站关系混入「书中记载」题集导致对纯书基线（BookRAG/GraphRAG/LightRAG）的信息源不公。
    被否定的关系（polarity=negated）是原书否认这件事，同样不出题。
    """
    if r.get("status") != "formal":
        return False
    if not _is_affirmed(r):
        return False
    origin = str(r.get("origin") or "book").strip().lower()
    if origin != "book":
        return False
    sf = str(r.get("source_file") or "").strip()
    ss = str(r.get("source_span") or "").strip()
    if not sf or not ss or sf.startswith(("http://", "https://")) or not sf.endswith(".md"):
        return False
    if spans.normalize_span(ss) is None:
        return False
    if resolver is not None and resolver(sf, ss) is None:
        return False
    return True


def single_hop_valid_answers(rel: dict, rels: list[dict], templates: dict | None = None) -> list[str]:
    """`rel` 出的那道单跳题有哪些同样正确的答案（实体 id）；出题关系自己的答案排第一。

    题面问的是关系的一端，答的是另一端。问同一端、同一谓词的其他关系给出同样正确的答案
    （同一幅画由两人委托，两人都对）；对称谓词不分方向，问的那一端落在主语还是宾语都算。
    被否定的关系是原书否认这件事，不算答案。出题器和题集检查共用这一条规则。
    """
    answer_side = (templates or load_templates())["single"][rel["predicate"]]["answer"]

    def asked_and_answer(x: dict) -> tuple[str, str]:
        s, o = x["subject_ku_id"], x["object_ku_id"]
        return (o, s) if answer_side == "subj" else (s, o)

    asked, answer = asked_and_answer(rel)
    out = [answer]
    for x in rels:
        if x.get("predicate") != rel["predicate"] or not _is_affirmed(x):
            continue
        x_asked, x_answer = asked_and_answer(x)
        if rel.get("symmetric") and x_asked != asked:
            x_asked, x_answer = x_answer, x_asked
        if x_asked == asked and x_answer not in out:
            out.append(x_answer)
    return out


def gen_single_hop(rels: list[dict], names: dict, n: int, seed: int,
                   templates: dict | None = None, resolver=None,
                   extra_aliases: dict[str, list[str]] | None = None) -> list[dict]:
    """能出题的关系 → 单跳题，按谓词族分组轮转取样。

    能出题的关系：formal、origin=='book'、谓词有模板、原书行号可解析、未被否定。
    出题的单位是题，不是关系：题面问的是关系的一端，问同一端、同一谓词的几条关系是同一道题，只问一次，
    它们给出的答案都收进 gold_aliases（见 single_hop_valid_answers）。
    """
    all_templates = templates or load_templates()
    tpl = all_templates["single"]
    rng = random.Random(seed)
    admitted = [r for r in rels
                if r.get("predicate") in tpl and _is_book_locatable(r, resolver=resolver)]

    def asked_of(r: dict) -> str:
        s, o = r["subject_ku_id"], r["object_ku_id"]
        return o if tpl[r["predicate"]]["answer"] == "subj" else s

    questions_by_pred: dict[str, list[list[dict]]] = {}
    for pred in sorted({r["predicate"] for r in admitted}):
        pool = [r for r in admitted if r["predicate"] == pred]
        rng.shuffle(pool)
        same_question: dict[str, list[dict]] = {}
        for r in pool:
            same_question.setdefault(asked_of(r), []).append(r)
        questions_by_pred[pred] = list(same_question.values())
    picked: list[list[dict]] = []
    while len(picked) < n and any(questions_by_pred.values()):
        for pred in sorted(questions_by_pred):
            if questions_by_pred[pred] and len(picked) < n:
                picked.append(questions_by_pred[pred].pop(0))

    out: list[dict] = []
    for i, backing in enumerate(picked):
        r = backing[0]            # 代表关系：组里排在最前的那条，决定题面与证据
        t = tpl[r["predicate"]]
        q = (t["q"]
             .replace("{subj}", ku_display(names, r["subject_ku_id"]))
             .replace("{obj}", ku_display(names, r["object_ku_id"])))
        aliases: list[str] = []
        for ku in single_hop_valid_answers(r, rels, all_templates):
            for a in _aliases(names, ku, extra_aliases=extra_aliases):
                if a not in aliases:
                    aliases.append(a)
        prov = {"generator": "single", "seed": seed,
                "kb_refs": [r["relation_id"]]}
        if r.get("source_origin_tag"):
            prov["source_pipeline"] = r["source_origin_tag"]
        if len(picked) < n:
            prov["shortfall"] = n - len(picked)
        out.append({"question_id": f"q-single-{i + 1:03d}", "qtype": "single",
                    "question": q, "gold_answer": aliases[0],
                    "gold_aliases": aliases,
                    "gold_evidence": _rel_evidence(r),
                    "qualifiers_expected": [], "provenance": prov})
    return out


def gen_multi_hop(rels: list[dict], names: dict, n: int, seed: int,
                  resolver=None, *,
                  extra_aliases: dict[str, list[str]] | None = None) -> list[dict]:
    """2-hop 链 A–e1–B–e2–C（双边均须 origin=='book' 且原书行号可定位）→ 多跳题；金标答案 = 中间实体 B。

    优先选取双边来自不同原文段落的跨段 2-hop 链，并在 provenance.cross_segment 显式标记：
    跨段关系整合是要正面评测的能力，不是无据题。
    """
    rng = random.Random(seed)
    edges = [r for r in rels if _is_book_locatable(r, resolver=resolver)]
    adj: dict[str, list[dict]] = {}
    for r in edges:
        adj.setdefault(r["subject_ku_id"], []).append(r)
        adj.setdefault(r["object_ku_id"], []).append(r)

    def other(edge, node):
        return (edge["object_ku_id"] if edge["subject_ku_id"] == node
                else edge["subject_ku_id"])

    nodes = sorted(adj)
    cands: list[tuple] = []
    seen: set[tuple] = set()
    for a in nodes:
        for c in nodes:
            if a >= c:          # 只取 A<C 一侧，A-B-C 与 C-B-A 不重复出题
                continue
            for e1 in adj[a]:
                b = other(e1, a)
                if b in (a, c):
                    continue
                for e2 in adj[c]:
                    if other(e2, c) != b:
                        continue
                    # 同 (A,C) 同谓词组合只留一条，保多样性
                    key = (a, c, tuple(sorted((e1["predicate"], e2["predicate"]))))
                    if key in seen:
                        continue
                    seen.add(key)
                    s1, s2 = _edge_segments(e1), _edge_segments(e2)
                    is_cross = bool(s1 and s2 and s1.isdisjoint(s2))
                    cands.append((a, c, b, e1, e2, is_cross))
    cross_cands = [x for x in cands if x[5]]
    intra_cands = [x for x in cands if not x[5]]
    rng.shuffle(cross_cands)
    rng.shuffle(intra_cands)
    cands = (cross_cands + intra_cands)[:n]
    out: list[dict] = []
    for i, (a, c, b, e1, e2, is_cross) in enumerate(cands):
        q = (f"在 Haskell 的书中，{ku_display(names, a)} 与 {ku_display(names, c)} "
             f"之间的联系经由谁？（请指出中间对象，并说明两侧各是什么联系。）")
        aliases = _aliases(names, b, extra_aliases=extra_aliases)
        prov = {"generator": "multi", "seed": seed,
                "kb_refs": [e1["relation_id"], e2["relation_id"]],
                "chain": [a, b, c],
                "cross_segment": is_cross}
        if e1.get("source_origin_tag"):
            prov["source_pipeline"] = e1["source_origin_tag"]
        if len(cands) < n:
            prov["shortfall"] = n - len(cands)
        out.append({"question_id": f"q-multi-{i + 1:03d}", "qtype": "multi",
                    "question": q, "gold_answer": aliases[0],
                    "gold_aliases": aliases,
                    "gold_evidence": _rel_evidence(e1) + _rel_evidence(e2),
                    "qualifiers_expected": [], "provenance": prov})
    return out


def gen_qualifier(rels: list[dict], names: dict, n: int, seed: int,
                  resolver=None) -> list[dict]:
    """time/role/scope 至少一项非空的纯书内 formal 关系 → 限定敏感题。"""
    rng = random.Random(seed)
    pred_zh = load_templates().get("pred_zh", {})
    cands = [r for r in rels if _is_book_locatable(r, resolver=resolver)
             and any(r.get(k) for k in ("time", "role", "scope"))]
    rng.shuffle(cands)
    cands = cands[:n]
    out: list[dict] = []
    for i, r in enumerate(cands):
        pairs = [f"{k}={r[k]}" for k in ("time", "role", "scope") if r.get(k)]
        pz = pred_zh.get(r["predicate"], r["predicate"])
        q = (f"根据 Haskell 书中的记载，{ku_display(names, r['subject_ku_id'])} "
             f"{pz} {ku_display(names, r['object_ku_id'])} "
             f"一事有什么限定条件（时间/角色/范围）？")
        prov = {"generator": "qualifier", "seed": seed,
                "kb_refs": [r["relation_id"]]}
        if len(cands) < n:
            prov["shortfall"] = n - len(cands)
        out.append({"question_id": f"q-qualifier-{i + 1:03d}",
                    "qtype": "qualifier", "question": q,
                    "gold_answer": "据 Haskell：" + "；".join(pairs),
                    "gold_aliases": [],
                    "gold_evidence": _rel_evidence(r),
                    "qualifiers_expected": pairs, "provenance": prov})
    return out
