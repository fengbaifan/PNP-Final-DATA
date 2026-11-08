import json

from experiments.expkit.freeze import inputs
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


def test_build_and_verify_manifest_roundtrip(tmp_path):
    src = tmp_path / "src.csv"
    src.write_text("id\n1\n", encoding="utf-8")
    manifest = inputs.build_manifest([src], frozen_at="2026-10-30T00:00:00")
    assert manifest["files"][0]["path"].endswith("src.csv")
    assert "/" in manifest["files"][0]["path"]
    assert "\\" not in manifest["files"][0]["path"]
    assert manifest["files"][0]["sha256"] == inputs.sha256_file(src)
    assert inputs.verify_manifest(manifest, base=tmp_path) == []
    src.write_text("id\n2\n", encoding="utf-8")  # 内容变化
    diffs = inputs.verify_manifest(manifest, base=tmp_path)
    assert len(diffs) == 1 and "sha256" in diffs[0]


def test_manifest_repo_relative_branch_and_missing(tmp_path, monkeypatch):
    src = tmp_path / "t.csv"
    src.write_text("id\n1\n", encoding="utf-8")
    monkeypatch.setattr(inputs, "REPO_ROOT", tmp_path)
    manifest = inputs.build_manifest([src], frozen_at="2026-10-30T00:00:00")
    assert manifest["files"][0]["path"] == "t.csv"   # 相对 posix 路径
    assert inputs.verify_manifest(manifest, base=tmp_path) == []
    src.unlink()
    diffs = inputs.verify_manifest(manifest, base=tmp_path)
    assert diffs == ["t.csv: missing"]
