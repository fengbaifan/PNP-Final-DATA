import json

import pytest

from experiments.expkit.qa import qa
def _rel(rid, subj, obj, pred, **kw):
    base = {"relation_id": rid, "subject_ku_id": subj, "object_ku_id": obj,
            "predicate": pred, "time": "", "role": "", "scope": "",
            "origin": "book", "status": "formal", "source_id": "s",
            "source_span": "L10-12",
            "source_file": "02-sources/02-Markdown/07_CHP-7.md", "note": ""}
    base.update(kw); return base


NAMES = {"units/works/w1": ("祭坛画", "Altarpiece"),
         "units/persons/g1": ("桂尔奇诺", "Guercino"),
         "units/persons/g2": ("里奇", "Ricciardi")}


def test_validate_qa_catches_bad_rows():
    good = {"question_id": "q1", "qtype": "single", "question": "…？",
            "gold_answer": "Guercino", "gold_aliases": ["Guercino", "桂尔奇诺"],
            "gold_evidence": [{"source_file": "a.md", "source_span": "L1-2"}],
            "qualifiers_expected": [], "provenance": {"generator": "single", "seed": 0}}
    assert qa.validate_qa([good]) == []
    bad = dict(good, qtype="multi", gold_evidence=[])
    problems = qa.validate_qa([bad, dict(good, question_id="q1")])
    assert any("multi 需证据" in p for p in problems)
    assert any("question_id 重复" in p for p in problems)


def test_gen_single_hop_seeded_deterministic(tmp_path):
    rels = [_rel("r1", "units/works/w1", "units/persons/g1", "created_by"),
            _rel("r2", "units/persons/g2", "units/works/w1", "commissioned_by"),
            _rel("r3", "units/works/x", "units/persons/y", "unknown_pred")]
    a = qa.gen_single_hop(rels, NAMES, n=2, seed=7)
    b = qa.gen_single_hop(rels, NAMES, n=2, seed=7)
    assert a == b
    assert len(a) == 2 and {q["qtype"] for q in a} == {"single"}
    q1 = a[0]
    assert q1["gold_aliases"] and q1["gold_evidence"]
    assert all(q["provenance"]["kb_refs"] for q in a)
    assert not any("unknown_pred" in str(q["provenance"]) for q in a)  # 无模板跳过


# ---------- 单跳题：一道题的正确答案是金标给出的全部，不只是出题那一条关系的答案 ----------

TWO_AUTHORS = [_rel("r1", "units/works/w1", "units/persons/g1", "created_by"),
               _rel("r2", "units/works/w1", "units/persons/g2", "created_by")]


def test_single_hop_question_accepts_every_answer_the_gold_gives_for_it():
    """金标说这幅画有两位作者：答其中任何一位都算对。别名要收全，不能只收出题那一条关系的答案。"""
    out = qa.gen_single_hop(TWO_AUTHORS, NAMES, n=1, seed=7)
    assert len(out) == 1
    assert set(out[0]["gold_aliases"]) == {"桂尔奇诺", "Guercino", "里奇", "Ricciardi"}
    assert qa.score_single("由 Ricciardi 创作", out[0]["gold_aliases"]) == 1


def test_single_hop_asks_a_question_once_however_many_relations_back_it():
    """出题的单位是题，不是关系：两条关系撑起的是同一道题，不重复问。"""
    out = qa.gen_single_hop(TWO_AUTHORS, NAMES, n=5, seed=7)
    assert len(out) == 1


def test_single_hop_friends_are_counted_from_both_sides():
    """朋友是对称关系：这对朋友在金标里记在哪一端，另一端都是正确答案。"""
    names = {**NAMES, "units/persons/g3": ("贝尼尼", "Bernini")}
    rels = [_rel("r1", "units/persons/g2", "units/persons/g1", "friend_of", symmetric=True),
            _rel("r2", "units/persons/g1", "units/persons/g3", "friend_of", symmetric=True)]
    out = qa.gen_single_hop(rels, names, n=5, seed=7)
    (about_guercino,) = [q for q in out if "Bernini" in q["gold_aliases"]]
    assert set(about_guercino["gold_aliases"]) == {"里奇", "Ricciardi", "贝尼尼", "Bernini"}


def test_denied_relation_is_neither_a_question_nor_an_answer():
    """polarity=negated 是原书否认这件事：不拿它出有据题，它的答案端也不算正确答案。"""
    rels = [_rel("r1", "units/works/w1", "units/persons/g1", "created_by"),
            _rel("r2", "units/works/w1", "units/persons/g2", "created_by", polarity="negated"),
            _rel("r3", "units/persons/g1", "units/persons/g2", "friend_of", polarity="negated")]
    out = qa.gen_single_hop(rels, NAMES, n=5, seed=7)
    assert len(out) == 1
    assert set(out[0]["gold_aliases"]) == {"桂尔奇诺", "Guercino"}


def test_multi_hop_chain_does_not_pass_through_a_denied_relation():
    rels = [_rel("r1", "units/works/w1", "units/persons/g1", "created_by"),
            _rel("r2", "units/persons/g1", "units/persons/g2", "friend_of", polarity="negated")]
    assert qa.gen_multi_hop(rels, NAMES, n=3, seed=7) == []


def test_qualifier_question_is_not_asked_about_a_denied_relation():
    rels = [_rel("r1", "units/works/w1", "units/persons/g1", "created_by",
                 time="约1665年", polarity="negated")]
    assert qa.gen_qualifier(rels, NAMES, n=1, seed=7) == []


def test_score_single_match_variants():
    gold = ["Guercino", "桂尔奇诺"]
    assert qa.score_single("Guercino", gold) == 1
    assert qa.score_single("guercino。", gold) == 1        # 大小写/标点归一
    assert qa.score_single("画家桂尔奇诺（Guercino）", gold) == 1  # 词边界包含
    assert qa.score_single("Ricciardi", gold) == 0


def test_is_refusal_patterns():
    assert qa.is_refusal("书中无据，无法确认")
    assert qa.is_refusal("Not mentioned in the book.")
    assert not qa.is_refusal("Guercino 于 1665 年创作")
