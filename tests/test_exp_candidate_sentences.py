from experiments.expkit.synth.candidates.sentences import split_sentences


def test_splits_on_terminal_punctuation_followed_by_whitespace():
    assert split_sentences("Charles came. He left.") == [(0, 13), (14, 22)]
    assert split_sentences("No terminal punctuation") == [(0, 23)]


def test_keeps_abbreviations_initials_possessives_and_spaced_ellipses():
    assert split_sentences("in St Peter’s. Next one.") == [(0, 14), (15, 24)]
    assert split_sentences("G. B. Ricciardi wrote. Then he left.") == [(0, 22), (23, 36)]
    assert split_sentences("at all. . . .\nBlackmail followed. End.") == [(0, 13), (14, 33), (34, 38)]


def test_footnote_digit_and_lowercase_continuation():
    assert split_sentences("by the sculptor.2 Next") == [(0, 17), (18, 22)]
    assert split_sentences("cf. Fig. 3. End.") == [(0, 11), (12, 16)]
    assert split_sentences("He said it. and left.") == [(0, 21)]


def test_spans_cover_every_non_space_character_without_overlap():
    text = "A.  B!\nC? D."
    spans = split_sentences(text)
    covered = [i for b, e in spans for i in range(b, e)]
    assert covered == sorted(covered)
    assert {i for i, c in enumerate(text) if not c.isspace()} <= set(covered)
