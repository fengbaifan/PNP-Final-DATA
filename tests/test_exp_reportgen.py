def test_render_e3_and_e4():
    from experiments.expkit.analysis import reportgen as rg
    judge = {"KB": {"multi_hop_correctness": {"n": 35, "mean": 0.8}, "skipped": {"faithfulness": 0}}}
    # rule_summary 键与 qa_rule.score_rows 真实产出对齐（single: n/correct/rate/wilson95）
    md = rg.render_e3(judge_summary=judge, rule_summary={"KB": {"single": {"rate": 0.7}}})
    assert "| KB | multi_hop_correctness | 0.8 | 35 |" in md or ("KB" in md and "multi_hop_correctness" in md)
    assert "0.7" in md
    stab = {"mentions.csv": {"mean": 0.9, "min": 0.85}, "cost": {"mean": 1.2, "std": 0.1}}
    md2 = rg.render_e4(stab)
    assert "mentions.csv" in md2 and "0.9" in md2


def test_render_e1_relations_d2_formats_schema_free_as_na():
    from experiments.expkit.analysis import metrics, reportgen as rg

    g2s = {"g1": "s1", "g2": "s2"}
    gold = [{"id": "gr1", "subj": "g2", "obj": "g1", "pred": "created_by", "dir": "->"}]
    results = {
        "GraphRAG": {
            "r1": {
                "relation": metrics.score_relations(
                    gold,
                    [{"id": "sr1", "subj": "s1", "obj": "s2", "pred": "Guercino painted it", "undirected": True}],
                    g2s,
                    controlled_preds={"created_by"},
                    schema_constrained=False,
                )
            }
        },
        "Ours-Full": {
            "r1": {
                "relation": metrics.score_relations(
                    gold,
                    [{"id": "sr1", "subj": "s2", "obj": "s1", "pred": "created_by", "dir": "->"}],
                    g2s,
                    controlled_preds={"created_by"},
                    schema_constrained=True,
                )
            }
        },
    }
    md = rg.render_e1_relations(results)
    assert "| GraphRAG | r1 | 1.0000 (1/1) | 1 | 1 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |" in md
    assert "| GraphRAG | r1 | n/a（未使用受控词表） |" in md
    assert "| Ours-Full | r1 | 1.0000 | 1.0000 | 1.0000 |" in md
