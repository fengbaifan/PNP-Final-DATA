from collections import Counter

from experiments.expkit.freeze import inputs
from experiments.expkit.stability import perturb

BASE = ("The Cardinal Barberini commissioned three paintings.\n"
        "Guercino arrived in Rome in 1621.\n\n"
        "His patron died soon after [1]. The workshop continued.\n")

# 冻结第 7 章的真实写法：没有 [n] 式标记，脚注引用是贴在句末标点、逗号、引号或词尾的裸数字
BOOK_STYLE = (
    "The King of England managed to get both his painter and his sculptor.3 However, after some perseverance,\n"
    "the Flemish artist Carel van Mander wrote in Amsterdam1; ‘among them’,2 he said, money was lent2\n"
    "and then the Cardinal died.5 After that nothing much happened.6 The end.\n"
)


def test_transform_registry_and_variants():
    for name in ("reflow", "headers", "footnotes"):
        for v in ("p1", "p2"):
            out = perturb.transform(name, v, BASE)
            assert isinstance(out, str) and out
    assert perturb.transform("reflow", "p1", BASE) == perturb.transform("reflow", "p1", BASE)
    assert perturb.transform("reflow", "p1", BASE) != perturb.transform("reflow", "p2", BASE)
    try:
        perturb.transform("nope", "p1", BASE)
        assert False
    except ValueError:
        pass


def test_semantics_preserved():
    assert perturb.transform("reflow", "p2", BASE).split() == BASE.split()
    out = perturb.transform("headers", "p1", BASE)
    injected = [ln for ln in out.splitlines() if perturb.is_header_line(ln)]
    assert injected and ln_check(out, injected)
    out2 = perturb.transform("footnotes", "p1", BASE)
    assert perturb.marker_set(out2) == perturb.marker_set(BASE)


def ln_check(out, injected):
    kept = [ln for ln in out.splitlines() if ln not in injected]
    return " ".join(kept).split() == BASE.split()


def test_marker_rule_recognises_the_book_style_bare_digit_markers():
    text = ("--- [Page 12] ---\ni78 PATRONS AND PAINTERS\n"
            "offering 30,000 scudi. Gennari—MS. B.344 in Archiginnasio.\n"
            "but see p. 289.4 and Amsterdam1;")
    # 行首的 i78 是 OCR 页码、30,000 是千分位、MS. B.344 是缩写加编号：都不是脚注标记
    assert perturb.MARKER_RE.findall(text) == ["4", "1"]


def test_footnote_shift_moves_book_style_markers_and_nothing_else():
    for v in ("p1", "p2"):
        out = perturb.transform("footnotes", v, BOOK_STYLE)
        assert out != BOOK_STYLE
        # 只挪标记：去掉标记后与原文逐字相同，标记清单也相同
        assert perturb.MARKER_RE.sub("", out) == perturb.MARKER_RE.sub("", BOOK_STYLE)
        assert Counter(perturb.MARKER_RE.findall(out)) == Counter(perturb.MARKER_RE.findall(BOOK_STYLE))


def test_footnote_shift_is_not_a_no_op_on_the_frozen_chapter_seven():
    text = inputs.chapter_markdown(7).read_text(encoding="utf-8")
    before = Counter(perturb.MARKER_RE.findall(text))
    assert sum(before.values()) > 100
    for v in ("p1", "p2"):
        out = perturb.transform("footnotes", v, text)
        assert out != text
        assert perturb.MARKER_RE.sub("", out) == perturb.MARKER_RE.sub("", text)
        assert Counter(perturb.MARKER_RE.findall(out)) == before
