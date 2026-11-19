import csv
import json
from pathlib import Path

from experiments.expkit.synth import text_windows as tw


def test_select_window_prefers_contiguous_reviewed(tmp_path):
    f = tmp_path / "cov.csv"
    rows = [{"segment_id": f"chp-7:s{i}", "disposition": "reviewed" if i != 3 else "excluded"}
            for i in range(10)]
    rows += [{"segment_id": f"chp-15:s{i}", "disposition": "reviewed"} for i in range(10)]
    with open(f, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["segment_id", "disposition"])
        w.writeheader(); w.writerows(rows)
    picked = tw.select_window(f, n_segments=4)
    ids = [p["segment_id"] for p in picked]
    assert ids == ["chp-7:s0", "chp-7:s1", "chp-7:s2", "chp-7:s4"]  # 排除 excluded、保序
    ch = tw.select_window(f, n_segments=3, chapter="15")
    assert all(p["segment_id"].startswith("chp-15:") for p in ch)
    try:
        tw.select_window(f, n_segments=100)
        raised = False
    except ValueError as e:
        raised = "100" in str(e)
    assert raised                       # reviewed 不足时 raise 且消息含 n
    assert tw.window_is_contiguous([0, 1, 2, 4]) is False
    assert tw.window_is_contiguous([5, 6, 7, 8]) is True
    assert tw.window_is_contiguous([]) is True    # 空序列视为连续
    assert tw.window_is_contiguous([5]) is True   # 单元素视为连续


def test_build_text_windows(tmp_path):
    # 夹具：segments.jsonl 2 段（同章相邻）+ 源 md + s2-coverage 全 reviewed
    tables = tmp_path / "tables"; tables.mkdir()
    md = tmp_path / "ch.md"
    md.write_text("l1\nl2\nl3\nl4\nl5\nl6\n", encoding="utf-8")
    (tables / "segments.jsonl").write_text("".join(json.dumps(r) + "\n" for r in [
        {"segment_id": "chp-7:a:l1-3", "source_file": str(md), "line_start": 1, "line_end": 3},
        {"segment_id": "chp-7:a:l4-6", "source_file": str(md), "line_start": 4, "line_end": 6},
    ]), encoding="utf-8")
    cov = tmp_path / "cov.csv"
    cov.write_text("chapter,segment_id,disposition\nchp-7,chp-7:a:l1-3,reviewed\n"
                   "chp-7,chp-7:a:l4-6,reviewed\n", encoding="utf-8")
    out = tw.build_text_windows(tables_dir=tables, coverage_csv=cov,
                                chapters=["7"], n_segments=2, out_dir=tmp_path / "gold")
    rows = list(csv.DictReader(
        open(out / "windows-ch7.csv", encoding="utf-8-sig")))
    assert [r["segment_id"] for r in rows] == ["chp-7:a:l1-3", "chp-7:a:l4-6"]
    assert rows[0]["text"] == "l1\nl2\nl3"
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert meta["windows"]["7"]["segments"] == 2 and meta["guide"]


def test_build_text_windows_per_chapter_n(tmp_path):
    tables = tmp_path / "tables"; tables.mkdir()
    md = tmp_path / "ch.md"
    md.write_text("l1\nl2\nl3\n", encoding="utf-8")
    segs = "".join(json.dumps({
        "segment_id": f"chp-{ch}:s{i}", "source_file": str(md),
        "line_start": i + 1, "line_end": i + 1}) + "\n"
        for ch in (7, 15) for i in range(3))
    (tables / "segments.jsonl").write_text(segs, encoding="utf-8")
    cov = tmp_path / "cov.csv"
    cov.write_text("".join(
        f"segment_id,disposition\nchp-{ch}:s{i},reviewed\n"
        for ch in (7, 15) for i in range(3)), encoding="utf-8")
    # 逐章指定 [3, 2]：ch7 取 3 段、ch15 取 2 段
    out = tw.build_text_windows(tables, cov, ["7", "15"], tmp_path / "gold",
                                n_segments=[3, 2])
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert meta["windows"] == {"7": {"segments": 3}, "15": {"segments": 2}}
    # 列表长度与章数不符 → 显式报错，不静默截断
    try:
        tw.build_text_windows(tables, cov, ["7", "15"], tmp_path / "g2",
                              n_segments=[3])
        raised = False
    except ValueError as e:
        raised = "一致" in str(e)
    assert raised
