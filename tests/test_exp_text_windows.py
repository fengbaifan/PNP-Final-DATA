import csv
import json
from pathlib import Path

import pytest

from experiments.expkit.synth import text_windows as tw


def test_parse_chapter_prose_blocks_skips_part_dividers_and_plates_and_preserves_order(tmp_path: Path):
    src = tmp_path / "02-sources" / "02-Markdown"
    src.mkdir(parents=True)
    p1_prose = "First real prose page of chapter seven. " * 12
    p2_prose = "Second real prose page immediately following page one. " * 12
    p3_prose = "Third real prose page right after plate insert. " * 12
    md = src / "07_CHP-7.md"
    md.write_text(
        "# CHP-7\n\n"
        "--- [Page 1] ---\n\nPart II\nDISPERSAL\n\n"
        f"--- [Page 3] ---\n\nChapter 7\n{p1_prose}\n\n"
        f"--- [Page 4] ---\n\n170 PATRONS\n{p2_prose}\n\n"
        "--- [Page 5] ---\n\nPlate 25\nSROTPLUCS NAILATI\n\n"
        f"--- [Page 6] ---\n\n171 PATRONS\n{p3_prose}\n",
        encoding="utf-8",
    )
    blocks = tw.parse_chapter_prose_blocks(md, 7, repo_root=tmp_path)
    assert len(blocks) == 3
    # 严格按源文件物理行号递增，彻底杜绝旧版字典序跳页，且自动跳过 Part 隔页与 Plate 乱码页
    starts = [b["line_start"] for b in blocks]
    assert starts == sorted(starts)
    raw_lines = md.read_text(encoding="utf-8").splitlines()
    for b in blocks:
        assert "\n".join(raw_lines[b["line_start"] - 1 : b["line_end"]]) == b["text"]
        assert "SROTPLUCS" not in b["text"]
        assert b["source_file"] == "02-sources/02-Markdown/07_CHP-7.md"


def test_build_text_windows_per_chapter_and_all_spec(tmp_path: Path):
    src = tmp_path / "md"
    src.mkdir()
    for ch, n_pages in ((7, 4), (15, 3)):
        chunks = [f"--- [Page {i}] ---\n\n" + (f"Chapter {ch} page {i} historical text. " * 12) for i in range(1, n_pages + 1)]
        (src / f"{ch:02d}_CHP-{ch}.md").write_text("\n\n".join(chunks) + "\n", encoding="utf-8")

    out = tw.build_text_windows(src, ["7", "15"], tmp_path / "windows", n_segments="2,all", repo_root=tmp_path)
    r7 = list(csv.DictReader(open(out / "windows-ch7.csv", encoding="utf-8-sig")))
    r15 = list(csv.DictReader(open(out / "windows-ch15.csv", encoding="utf-8-sig")))
    assert len(r7) == 2 and len(r15) == 3
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert meta["source_mode"] == "canonical_markdown_pages_only"
    assert meta["windows"]["7"]["segments"] == 2
    assert meta["windows"]["15"]["segments"] == 3

    with pytest.raises(ValueError, match="一致"):
        tw.build_text_windows(src, ["7", "15"], tmp_path / "w2", n_segments=[2])

    with pytest.raises(ValueError, match="不足 99"):
        tw.build_text_windows(src, ["7"], tmp_path / "w3", n_segments=99)


def test_window_is_contiguous():
    assert tw.window_is_contiguous([0, 1, 2, 4]) is False
    assert tw.window_is_contiguous([5, 6, 7, 8]) is True
    assert tw.window_is_contiguous([]) is True
    assert tw.window_is_contiguous([5]) is True
