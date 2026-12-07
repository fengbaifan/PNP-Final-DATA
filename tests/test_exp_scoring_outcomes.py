"""计分与段级分解共用同一份匹配结果：谁配上、谁配错类型、谁没配上，各自只有一份定义。

`score_entities` / `score_relations` 里的计数就是这些结果清单的长度；报表的段级分解拿同一份清单往窗口段上摊。
"""
from __future__ import annotations

from experiments.expkit.analysis import metrics

VOCAB = {"created_by", "designed_by", "commissioned_by", "friend_of", "p"}

GOLD = {
    "g1": {"type": "person"}, "g2": {"type": "work"},
    "g3": {"type": "place"}, "g4": {"type": "person"},
}
SYS = {
    "s1": {"type": "person"}, "s2": {"type": "place"},
    "s3": {"type": "person"}, "s4": {"type": "term"},
}
MATCHES = [{"gold_id": "g1", "sys_id": "s1"}, {"gold_id": "g2", "sys_id": "s2"}]     # g2–s2 类型不符

GOLD_REL = [
    {"id": "a", "subject": "g-w", "object": "g-a", "predicate": "created_by"},
    {"id": "b", "subject": "g-w", "object": "g-a", "predicate": "designed_by"},       # 同一端点对的第二条谓词
    {"id": "c", "subject": "g-w", "object": "g-p", "predicate": "commissioned_by"},   # g-p 没配上
    {"id": "d", "subject": "g-a", "object": "g-c", "predicate": "friend_of"},
]
G2S = {"g-w": "s-w", "g-a": "s-a", "g-c": "s-c"}
SYS_REL = [
    {"id": "x1", "subj": "s-a", "obj": "s-w", "pred": "painted"},          # 配上 (g-w, g-a)，方向相反
    {"id": "x2", "subj": "s-w", "obj": "s-a", "pred": "made"},             # 同一对系统实体的又一条边
    {"id": "x3", "subj": "s-w", "obj": "s-z", "pred": "about"},            # 金标里没有的一对
    {"id": "x4", "subj": "s-a", "obj": "s-c", "pred": "friend"},           # 配上 (g-a, g-c)
]
PAIRED = [(("g-a", "g-w"), ("s-a", "s-w")), (("g-a", "g-c"), ("s-a", "s-c"))]


def test_entity_outcomes_put_every_entity_in_exactly_one_bucket():
    got = metrics.entity_outcomes(GOLD, SYS, MATCHES)

    assert [(m["gold_id"], m["sys_id"]) for m in got["strict"]] == [("g1", "s1")]
    assert [(m["gold_id"], m["sys_id"]) for m in got["type_error"]] == [("g2", "s2")]
    assert got["missed"] == ["g3", "g4"]
    assert got["spurious"] == ["s3", "s4"]


def test_entity_score_counts_are_the_sizes_of_the_outcome_buckets():
    got = metrics.entity_outcomes(GOLD, SYS, MATCHES)
    scored = metrics.score_entities(GOLD, SYS, MATCHES)

    assert (scored["tp"], scored["type_errors"], scored["fp"], scored["fn"]) == (1, 1, 2, 2)
    assert (len(got["strict"]), len(got["type_error"]), len(got["spurious"]), len(got["missed"])) == (1, 1, 2, 2)


def test_entity_matched_by_two_gold_rows_is_not_also_counted_as_spurious():
    """两个金标行都配到同一个系统实体时，这个实体是配上了，不能再算成没配上的。"""
    two_to_one = [{"gold_id": "g1", "sys_id": "s1"}, {"gold_id": "g3", "sys_id": "s1"}]

    got = metrics.entity_outcomes(GOLD, SYS, two_to_one)
    scored = metrics.score_entities(GOLD, SYS, two_to_one)

    assert got["spurious"] == ["s2", "s3", "s4"] and got["missed"] == ["g2", "g4"]
    assert scored["tp"] == 1 and scored["type_errors"] == 1      # g3（place）与 s1（person）类型不符
    assert scored["fp"] == 3 and scored["fn"] == 2


def test_endpoint_pair_matching_lists_what_paired_and_what_did_not():
    got = metrics.match_endpoint_pairs(GOLD_REL, SYS_REL, G2S)

    assert got["gold_pairs"] == [("g-a", "g-w"), ("g-p", "g-w"), ("g-a", "g-c")]
    assert got["aligned"] == PAIRED
    assert got["sys_pairs"] == [("s-a", "s-w"), ("s-w", "s-z"), ("s-a", "s-c")]
    assert got["matched"] == PAIRED
    assert got["unmatched_sys"] == [("s-w", "s-z")]
    assert got["unmatched_gold"] == [("g-p", "g-w")]
    assert got["gold_relations_aligned"] == 3                    # a、b、d 三条的端点都配上了


def test_endpoint_pair_score_counts_are_the_sizes_of_the_matching_lists():
    got = metrics.match_endpoint_pairs(GOLD_REL, SYS_REL, G2S)
    ep = metrics.score_relations(GOLD_REL, SYS_REL, G2S, vocabulary=VOCAB)["endpoint_pair"]

    assert (ep["tp"], ep["fp"], ep["fn"]) == (2, 1, 1)
    assert (len(got["matched"]), len(got["unmatched_sys"]), len(got["unmatched_gold"])) == (2, 1, 1)
    assert ep["sys_pairs_total"] == len(got["sys_pairs"]) == 3
    assert ep["gold_pairs_total"] == len(got["gold_pairs"]) == 3
    assert ep["aligned_pairs_total"] == len(got["aligned"]) == 2


def test_one_system_entity_pair_counts_once_however_many_gold_pairs_map_onto_it():
    """两个金标端点对都落到同一对系统实体上、系统又写了两条边：这一对只能算配上一次，假阳性不能是负数。"""
    gold = [{"id": "a", "subject": "g1", "object": "g2", "predicate": "p"},
            {"id": "b", "subject": "g1", "object": "g3", "predicate": "p"}]
    g2s = {"g1": "s1", "g2": "s2", "g3": "s2"}
    sys_rels = [{"id": "x", "subj": "s1", "obj": "s2", "pred": "p"},
                {"id": "y", "subj": "s1", "obj": "s2", "pred": "q"}]

    ep = metrics.score_relations(gold, sys_rels, g2s, vocabulary=VOCAB)["endpoint_pair"]

    assert (ep["tp"], ep["fp"], ep["fn"]) == (1, 0, 1)
