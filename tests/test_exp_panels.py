from experiments.expkit.synth import panels
def test_select_panel_prefers_contiguous_reviewed(tmp_path):
    import csv
    f = tmp_path / "cov.csv"
    rows = [{"segment_id": f"chp-7:s{i}", "disposition": "reviewed" if i != 3 else "excluded"}
            for i in range(10)]
    rows += [{"segment_id": f"chp-15:s{i}", "disposition": "reviewed"} for i in range(10)]
    with open(f, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["segment_id", "disposition"])
        w.writeheader(); w.writerows(rows)
    picked = panels.select_panel(f, n_segments=4)
    ids = [p["segment_id"] for p in picked]
    assert ids == ["chp-7:s0", "chp-7:s1", "chp-7:s2", "chp-7:s4"]  # 排除 excluded、保序
    ch = panels.select_panel(f, n_segments=3, chapter="15")
    assert all(p["segment_id"].startswith("chp-15:") for p in ch)
    try:
        panels.select_panel(f, n_segments=100)
        raised = False
    except ValueError as e:
        raised = "100" in str(e)
    assert raised                       # reviewed 不足时 raise 且消息含 n
    assert panels.panel_is_contiguous([0, 1, 2, 4]) is False
    assert panels.panel_is_contiguous([5, 6, 7, 8]) is True
    assert panels.panel_is_contiguous([]) is True    # 空序列视为连续
    assert panels.panel_is_contiguous([5]) is True   # 单元素视为连续
