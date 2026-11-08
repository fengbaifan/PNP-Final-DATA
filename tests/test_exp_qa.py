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


def test_gen_unsupported_from_nonadjacent_pairs(tmp_path):
    # w1-g1 有边；g2-w1 有边；w1 与 g2 无直接边、无同段共现 → 无据题
    mentions = [{"segment_id": "s1", "candidate_id": "c-w1"},
                {"segment_id": "s2", "candidate_id": "c-g2"}]
    seg_of_cand = {"units/works/w1": "c-w1", "units/persons/g2": "c-g2"}
    rels = [_rel("r1", "units/works/w1", "units/persons/g1", "created_by")]
    out = qa.gen_unsupported(rels, mentions, seg_of_cand, NAMES, n=1, seed=3)
    assert len(out) == 1 and out[0]["qtype"] == "unsupported"
    assert out[0]["gold_answer"] == "书内无据" and out[0]["gold_evidence"] == []
    # 有同段共现的对不得入选
    mentions2 = mentions + [{"segment_id": "s1", "candidate_id": "c-g2"}]
    out2 = qa.gen_unsupported(rels, mentions2, seg_of_cand, NAMES, n=1, seed=3)
    assert out2 == []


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
