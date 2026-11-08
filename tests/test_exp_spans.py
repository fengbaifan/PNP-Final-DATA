from experiments.expkit.analysis import spans
def test_normalize_span_variants():
    assert spans.normalize_span("L1-2") == (1, 2)
    assert spans.normalize_span("L295–306") == (295, 306)      # en-dash
    assert spans.normalize_span("lines 110–110") == (110, 110)
    assert spans.normalize_span("章前：图版目录；印刷页xiv；OCR L110–110") == (110, 110)
    assert spans.normalize_span("L7") == (7, 7)                  # 单行
    assert spans.normalize_span("L2-1") is None                  # 倒序非法
    assert spans.normalize_span("人物简介段") is None
    assert spans.normalize_span("") is None
    assert spans.normalize_span("L0") is None                    # 0 行非法
    assert spans.normalize_span("L 5 - 6") is None               # L 与数字间禁空格（防 \s* 放宽）


def test_resolve_span_reads_lines(tmp_path):
    f = tmp_path / "07_CHP-7.md"
    f.write_text("l1\nl2\nl3\n", encoding="utf-8")
    assert spans.resolve_span(f, "L1-2") == "l1\nl2"
    assert spans.resolve_span(f, "L3") == "l3"
    assert spans.resolve_span(f, "L1-99") is None                # 越界
    assert spans.resolve_span(tmp_path / "nope.md", "L1") is None


def test_bare_number_ranges_are_not_line_spans():
    """裸数字区间（无 L/lines 前缀）是印刷页码或年份，不当作行号定位。"""
    assert spans.normalize_span("2026–2027") is None
    assert spans.normalize_span("pp.147-148") is None


def test_lowercase_l_in_statement_id_is_not_a_line_marker():
    """承重规则：行号标记仅认大写 L 与小写 lines 关键字。

    小写 l\\d+-\\d+ 出现在 statement id 片段中，不算行号；
    勿加 IGNORECASE——会改分母并激活错标失败模式。
    """
    assert spans.normalize_span("statement st-chp21-bib-l985-1020-entry-09; Markdown L564") == (564, 564)


def test_resolve_span_rejects_zero_start(tmp_path):
    f = tmp_path / "fixture.md"
    f.write_text("".join(f"line{i}\n" for i in range(1, 11)), encoding="utf-8")
    assert spans.resolve_span(f, "L0-5") is None                 # 0 起点非法


def test_make_resolver_rejects_urls_and_nonmd(tmp_path):
    (tmp_path / "a.md").write_text("x\ny\n", encoding="utf-8")
    r = spans.make_resolver(tmp_path)
    assert r("a.md", "L1-2") == "x\ny"
    assert r("https://example.com/x", "L1") is None              # URL 不解析
    assert r("../outside.md", "L1") is None                      # 越出 base
    assert r("a.md", "无行号") is None
