from candidate_fixture import PAGE_TEXT
from experiments.expkit.goldbuild.candidates.locate import locate_mentions
from experiments.expkit.goldbuild.grounding import find_all_offsets


def test_find_all_offsets_exact_then_typography():
    assert find_all_offsets(PAGE_TEXT, "London") == [(138, 144), (273, 279)]
    assert find_all_offsets("At Lotti’s death, the altar-\npieces remained.", "Lotti's") == [(3, 10)]
    assert find_all_offsets("At Lotti’s death.", "altarpieces") == []
    assert find_all_offsets("At Lotti’s death the altar-\npieces.", "altarpieces") == [(21, 34)]


def test_unique_wording_is_located_even_if_context_is_wrong():
    assert locate_mentions(PAGE_TEXT, [{"text": "Guercino", "context": "nonsense words Guercino here"}]) == [(27, 35)]


def test_repeated_wording_is_disambiguated_by_context():
    assert locate_mentions(PAGE_TEXT, [
        {"text": "Ruffo", "context": "Later, Ruffo commissioned"},
        {"text": "Tacca", "context": "Tacca was a Florentine"},
        {"text": "Richelieu", "context": "worked for Richelieu."},
        {"text": "Richelieu", "context": "chateau at Richelieu was"},
    ]) == [(52, 57), (173, 178), (220, 229), (246, 255)]


def test_unmatched_context_reports_each_occurrence_with_surrounding_words():
    [res] = locate_mentions(PAGE_TEXT, [{"text": "London", "context": "nowhere to London at all"}])
    assert isinstance(res, str) and "2 处" in res and "come to London," in res and "described in London" in res


def test_context_matching_several_places_assigns_in_listing_order():
    text = "a X b. a X b. c X d."
    assert locate_mentions(text, [{"text": "X", "context": "a X b"}, {"text": "X", "context": "a X b"}]) == [(2, 3), (9, 10)]
    third = locate_mentions(text, [{"text": "X", "context": "a X b"}] * 3)
    assert third[:2] == [(2, 3), (9, 10)] and isinstance(third[2], str)


def test_typography_differences_are_tolerated():
    page = "At Lotti’s death the altar-\npieces remained. Charles’s portrait."
    assert locate_mentions(page, [
        {"text": "Lotti's", "context": "At Lotti's death"},
        {"text": "altarpieces", "context": "the altarpieces remained"},
    ]) == [(3, 10), (21, 34)]


def test_missing_text_is_an_error():
    [res] = locate_mentions(PAGE_TEXT, [{"text": "Paris", "context": "Paris"}])
    assert isinstance(res, str) and "未逐字出现" in res


def test_repeated_listing_of_one_place_shares_its_span():
    """同一处提及被原样列了几遍：都落到同一处，不算错（是不是重复由上游合并）。"""
    assert locate_mentions("Only Paris here.", [{"text": "Paris", "context": "Only Paris here"}] * 2) == [(5, 10), (5, 10)]
    assert locate_mentions("a X b. c X d.", [{"text": "X", "context": "a X b"}] * 2) == [(2, 3), (2, 3)]


def test_evidence_span_tolerates_ellipsis_joins_and_missing_spaces():
    from experiments.expkit.goldbuild.grounding import find_evidence_span
    page = ("It was in 1621 that Rubens arrived. He was approached and asked to paint the two long galleries "
            "in her new palace with allegorical scenes, himself probably chosen because ofhis connections.")
    first = page.index("was approached")
    assert find_evidence_span(page, "It was in 1621 that Rubens ... was approached and asked to paint the two long galleries in her new palace") == (0, first + len("was approached and asked to paint the two long galleries in her new palace"))
    start, end = find_evidence_span(page, "himself probably chosen because of his connections")
    assert (start, end) == (page.index("himself"), page.index("ofhis") + len("ofhis connections"))
    assert page[start:end] == "himself probably chosen because ofhis connections"
    assert find_evidence_span(page, "These words are not in the page at all") is None
    assert find_evidence_span(page, "was approached and asked to paint") == (first, first + len("was approached and asked to paint"))
