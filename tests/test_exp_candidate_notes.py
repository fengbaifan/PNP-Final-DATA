"""出处注的识别：注释里哪些位置是交待文献出处的作者或书名（这些不是实体）。"""
from experiments.expkit.goldbuild.candidates.citations import citation_authors

PAGE = (
    "Body text about Malvasia.\n"
    "1 Malvasia, II, p. 261, and Mahon, 1949, p. 222, who suggests that there was no link between them.\n"
    "2 Walpole, 1762, II, p. 51.\n"
    "3 De Tipaldo, 1833, and Mazzotti, 1954, p. 133. 4 Malamani: Canova, p. 6.\n"
    "6 Orazio’s daughter, the painter Artemisia Gentileschi, also came to England for a year or two in about 1638.\n"
    "7 See Chapter 12.\n"
    "8 It is unlikely that Mazarin could have commissioned anything before 1632, the date that Mahon (i960, "
    "pp. 352-4) has suggested.\n"
    "9 Letter from Romanelli to Francesco Barberini of 6 July 1646—Pollak, 1913, p. 52.\n"
)


def _names(text, spans):
    return [text[b:e] for b, e in spans]


def test_citation_authors_in_source_notes_are_found():
    """注号后面、分号或 and 之后，姓名紧跟卷次、年份或页码的，是交待文献出处的作者或书名。"""
    assert _names(PAGE, citation_authors(PAGE)) == [
        "Malvasia", "Mahon", "Walpole", "De Tipaldo", "Mazzotti", "Canova", "Pollak"]


def test_names_in_discursive_notes_and_in_the_body_are_not_citations():
    """注释自己陈述的史实、括号里的卷次页码、正文里的同一个名字，都不算交待文献出处。"""
    found = {text.lower() for text in _names(PAGE, citation_authors(PAGE))}
    assert "artemisia gentileschi" not in found and "mazarin" not in found and "romanelli" not in found
    body = PAGE.index("Body text about Malvasia") + len("Body text about ")
    assert all(not (b <= body < e) for b, e in citation_authors(PAGE))


def test_pages_without_source_notes_have_no_citations():
    assert citation_authors("Pietro Tacca wished to come to London.\n1648 The Cardinal arrived.\n") == []


def test_a_mention_ending_inside_a_citation_name_counts():
    """提及比认出的姓名长出开头一段（带缩写），或只是其中的一部分（两个人名拆成两处），都算。"""
    from experiments.expkit.goldbuild.candidates.citations import names_citation
    line = "8 Pope-Hennessy, 1953, pp. 157-62; Whinney and Millar, pp. 121-2.\n"
    spans = citation_authors(line)
    for mention in ("Pope-Hennessy", "Whinney", "Millar"):
        start = line.index(mention)
        assert names_citation(start, start + len(mention), spans), mention
    year = line.index("1953")
    assert not names_citation(year, year + 4, spans)
