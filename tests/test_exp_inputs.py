from experiments.expkit import inputs


def test_read_csv_strips_bom(tmp_path):
    f = tmp_path / "t.csv"
    f.write_bytes("﻿id,name\n1,a\n".encode("utf-8"))
    rows = inputs.read_csv_rows(f)
    assert rows == [{"id": "1", "name": "a"}]


def test_read_jsonl_skips_blank_lines(tmp_path):
    f = tmp_path / "t.jsonl"
    f.write_text('{"a": 1}\n\n{"a": 2}\n', encoding="utf-8")
    assert [r["a"] for r in inputs.read_jsonl(f)] == [1, 2]


def test_sha256_file_stable(tmp_path):
    f = tmp_path / "t.txt"
    f.write_text("hello", encoding="utf-8")
    h1 = inputs.sha256_file(f)
    assert h1 == inputs.sha256_file(f)
    assert len(h1) == 64


def test_chapter_markdown_exact_file(tmp_path, monkeypatch):
    md = tmp_path / "md"; md.mkdir()
    for name in ("07_CHP-7.md", "07_CHP-7_intro.md", "07_CHP-7_sec_i.md",
                 "15_CHP-15.md"):
        (md / name).write_text("x", encoding="utf-8")
    monkeypatch.setattr(inputs, "MARKDOWN_DIR", md)
    assert inputs.chapter_markdown(7) == md / "07_CHP-7.md"
    assert inputs.chapter_markdown(15) == md / "15_CHP-15.md"
    try:
        inputs.chapter_markdown(3)
        raised = False
    except FileNotFoundError:
        raised = True
    assert raised
