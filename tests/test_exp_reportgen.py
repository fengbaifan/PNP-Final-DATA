def test_render_e3_and_e4():
    from experiments.expkit.analysis import reportgen as rg
    judge = {"C3": {"multi_hop_correctness": {"n": 35, "mean": 0.8}, "skipped": {"faithfulness": 0}}}
    # rule_summary 键与 qa_rule.score_rows 真实产出对齐（single: n/correct/rate/wilson95）
    md = rg.render_e3(judge_summary=judge, rule_summary={"C3": {"single": {"rate": 0.7}}})
    assert "| C3 | multi_hop_correctness | 0.8 | 35 |" in md or ("C3" in md and "multi_hop_correctness" in md)
    assert "0.7" in md
    stab = {"mentions.csv": {"mean": 0.9, "min": 0.85}, "cost": {"mean": 1.2, "std": 0.1}}
    md2 = rg.render_e4(stab)
    assert "mentions.csv" in md2 and "0.9" in md2
