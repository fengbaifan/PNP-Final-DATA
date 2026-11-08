import json
from pathlib import Path

from experiments.expkit.synth import panel_packets as pp
def test_build_panel_packets(tmp_path):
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
    out = pp.build_panel_packets(tables_dir=tables, coverage_csv=cov,
                                 chapters=["7"], n_segments=2, out_dir=tmp_path / "gold")
    rows = list(__import__("csv").DictReader(
        open(out / "panels-ch7.csv", encoding="utf-8-sig")))
    assert [r["segment_id"] for r in rows] == ["chp-7:a:l1-3", "chp-7:a:l4-6"]
    assert rows[0]["text"] == "l1\nl2\nl3"
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert meta["panels"]["7"]["segments"] == 2 and meta["guide"]
