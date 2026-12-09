from experiments.expkit.goldbuild.candidates.names import core_name, has_proper_noun, name_tokens


def test_core_name_strips_titles_articles_and_possessives():
    assert core_name("Don Antonio Ruffo") == "antonio ruffo"
    assert core_name("King Charles I") == "charles i"
    assert core_name("Charles’s") == "charles"
    assert core_name("Cardinal Mazarin’s") == "mazarin"
    assert core_name("the King") == "king"
    assert name_tokens("Don Antonio Ruffo") == ("antonio", "ruffo")


def test_has_proper_noun_ignores_titles_and_sentence_initial_capitals():
    assert has_proper_noun("Pietro Tacca", starts_sentence=False)
    assert has_proper_noun("Paris", starts_sentence=True)
    assert has_proper_noun("Pope Urban VIII", starts_sentence=False)
    assert not has_proper_noun("Italian art", starts_sentence=False)      # 民族形容词只是修饰语
    assert not has_proper_noun("the King", starts_sentence=False)
    assert not has_proper_noun("The Grand Duke", starts_sentence=True)
    assert not has_proper_noun("The monument", starts_sentence=True)


def test_honorifics_possessives_and_demonyms_are_not_proper_names():
    assert not has_proper_noun("the Florentine sculptor", starts_sentence=False)
    assert not has_proper_noun("the Venetian painter", starts_sentence=False)
    assert not has_proper_noun("His Holiness", starts_sentence=False)
    assert not has_proper_noun("Her Majesty", starts_sentence=True)
    assert core_name("His Holiness") == "holiness"
    assert core_name("her new palace") == "new palace"
    assert has_proper_noun("Florentine sculptor Pietro Tacca", starts_sentence=False)
    assert has_proper_noun("the Venetian Republic", starts_sentence=False)
