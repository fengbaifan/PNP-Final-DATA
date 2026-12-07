from candidate_fixture import fixture_page_entities, ground
from experiments.expkit.synth.candidates.entities import GroundedMention, build_page_entities, pair_by_overlap
from experiments.expkit.synth.candidates.sentences import split_sentences


def test_pair_by_overlap_is_one_to_one_regardless_of_type():
    a = [GroundedMention("Pietro Tacca", "person", "g1", 0, 12), GroundedMention("Rome", "place", "g2", 20, 24)]
    b = [GroundedMention("Pietro Tacca", "place", "g1", 0, 12), GroundedMention("Rome", "place", "g2", 20, 24),
         GroundedMention("Tacca", "person", "g3", 7, 12)]
    assert pair_by_overlap(a, b) == [(0, 0), (1, 1)]     # Tacca 与 Pietro Tacca 重叠度 5/12，不够


def test_cautious_merge_on_the_fixture_page():
    pe = fixture_page_entities()
    got = [(e["id"], e["name"], e["type"],
            [(m["id"].split(":")[1], m["start"], m["end"], tuple(m["proposed_by"])) for m in e["mentions"]])
           for e in pe.entities]
    both, only_a, only_b = ("annot_a", "annot_b"), ("annot_a",), ("annot_b",)
    assert got == [
        ("c7-01:e1", "Don Antonio Ruffo", "person", [("m1", 0, 17, both), ("m3", 52, 57, both)]),      # 两个模型都归为一组
        ("c7-01:e2", "Guercino", "person", [("m2", 27, 35, both)]),
        ("c7-01:e3", "a picture", "work", [("m4", 71, 80, only_b)]),
        ("c7-01:e4", "the King", "person", [("m5", 86, 94, both)]),
        ("c7-01:e5", "Pietro Tacca", "person", [("m6", 107, 119, both)]),
        ("c7-01:e6", "London", "place", [("m7", 138, 144, both), ("m12", 273, 279, both)]),            # 名称相同且是专名
        ("c7-01:e7", "Florence", "place", [("m8", 163, 171, both)]),
        ("c7-01:e8", "Tacca", "person", [("m9", 173, 178, both)]),                                    # 只有一个模型归并：拆开
        ("c7-01:e9", "Richelieu", "person", [("m10", 220, 229, both)]),                              # 同名不同类型：不并
        ("c7-01:e10", "Richelieu", "place", [("m11", 246, 255, both)]),
        ("c7-01:e11", "the King", "person", [("m13", 293, 301, only_a)]),                             # 称谓不是专名：不并
    ]
    assert pe.suggestions == [("c7-01:e4", "c7-01:e11"), ("c7-01:e5", "c7-01:e8")]
    assert pe.proper["c7-01:e4"] is False and pe.proper["c7-01:e5"] is True


def test_type_conflict_leaves_type_empty():
    page = "Rubens was a painter. Rubens was Flemish."
    rows = [("Rubens", "person", "g1", ctx) for ctx in ("Rubens was a painter", "Rubens was Flemish")]
    a = ground(rows, page)
    b = ground([(t, "family", g, c) for t, _, g, c in rows], page)
    pe = build_page_entities("c7-03", 7, page, {b_ for b_, _ in split_sentences(page)}, a, b)
    assert len(pe.entities) == 1
    assert pe.entities[0]["type"] is None and len(pe.entities[0]["mentions"]) == 4


def test_same_position_with_different_types_keeps_two_mentions_in_one_entity():
    page = "Florence was rich."
    a = ground([("Florence", "place", "g1", "Florence was rich")], page)
    b = ground([("Florence", "term", "g1", "Florence was rich")], page)
    pe = build_page_entities("c7-01", 7, page, {0}, a, b)
    assert len(pe.entities) == 1
    entity = pe.entities[0]
    assert entity["type"] is None
    assert [(m["type"], tuple(m["proposed_by"])) for m in entity["mentions"]] == [
        ("place", ("annot_a",)), ("term", ("annot_b",))]


def test_same_wording_describing_different_people_is_not_merged_by_name():
    page = "The Florentine sculptor worked in Florence. The Florentine sculptor worked in Rome."
    a = ground([("The Florentine sculptor", "person", "g1", "The Florentine sculptor worked in Florence"),
                ("The Florentine sculptor", "person", "g1", "The Florentine sculptor worked in Rome")], page)
    b = ground([("The Florentine sculptor", "person", "g1", "The Florentine sculptor worked in Florence")], page)
    pe = build_page_entities("c7-01", 7, page, {b_ for b_, _ in split_sentences(page)}, a, b)
    assert len(pe.entities) == 2                                   # 只有一个模型做的归并：拆开
    assert pe.suggestions == [("c7-01:e1", "c7-01:e2")]


def test_pairing_prefers_the_same_type_when_one_model_lists_a_span_with_two_types():
    a = ground([("Florence", "place", "g1", "Florence was rich")], "Florence was rich.")
    b = ground([("Florence", "term", "g1", "Florence was rich"), ("Florence", "place", "g1", "Florence was rich")],
               "Florence was rich.")
    assert pair_by_overlap(a, b) == [(0, 1)]                         # 类型相同的那一条优先配对
    pe = build_page_entities("c7-01", 7, "Florence was rich.", {0}, a, b)
    assert [(m["type"], tuple(m["proposed_by"])) for m in pe.entities[0]["mentions"]] == [
        ("place", ("annot_a", "annot_b")), ("term", ("annot_b",))]
