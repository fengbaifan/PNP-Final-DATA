from __future__ import annotations

from experiments.expkit.synth.grounding import (
    char_span_to_line_span,
    resolve_substring_offset,
)


def test_exact_and_repeated_mention_disambiguation():
    seg = (
        "Don Antonio Ruffo wrote to Guercino in 1660.\n"
        "Later, Ruffo commissioned another picture, and Ruffo paid promptly."
    )
    # 首次出现（注意不误命中第一行 "Don Antonio Ruffo" 里的子串？"Ruffo" 在行1也是词边界，occurrence=2 命中第二处）
    h1 = resolve_substring_offset(seg, "Don Antonio Ruffo")
    assert h1 is not None
    assert seg[h1[0]:h1[1]] == "Don Antonio Ruffo"
    assert char_span_to_line_span(seg, h1[0], h1[1]) == "L1-L1"

    # 利用 left_context 精准命中第三次出现的 "Ruffo"
    h3 = resolve_substring_offset(seg, "Ruffo", left_context="picture, and")
    assert h3 is not None
    assert seg[h3[0]:h3[1]] == "Ruffo"
    assert seg[h3[1]:].startswith(" paid promptly.")
    assert char_span_to_line_span(seg, h3[0], h3[1]) == "L2-L2"

    # 利用 occurrence=2 命中第二次出现的 "Ruffo"
    h2 = resolve_substring_offset(seg, "Ruffo", occurrence=2)
    assert h2 is not None
    assert seg[h2[1]:].startswith(" commissioned")


def test_typography_and_ocr_hyphen_linebreak_grounding():
    seg = "At Lotti\u2019s death, the altar-\npieces in St Peter\u2019s remained unfinished."
    # 模型输入直撇号 ' 与合并后的 altarpieces
    hit_quote = resolve_substring_offset(seg, "Lotti's")
    assert hit_quote is not None
    assert hit_quote[2] == "Lotti\u2019s"

    hit_hyphen = resolve_substring_offset(seg, "altarpieces")
    assert hit_hyphen is not None
    assert hit_hyphen[2] == "altar-\npieces"
    assert char_span_to_line_span(seg, hit_hyphen[0], hit_hyphen[1]) == "L1-L2"


def test_rewritten_or_hallucinated_text_returns_none():
    seg = "The merchant Benedetto Lotti commissioned an altarpiece from Marco Ferri."
    # 改写表述不得静默通过
    assert resolve_substring_offset(seg, "altarpiece by Marco Ferri") is None
    assert resolve_substring_offset(seg, "Pietro da Cortona") is None
