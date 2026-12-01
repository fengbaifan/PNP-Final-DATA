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


def test_render_e1_relations_shows_pair_denominator_and_edges_per_pair():
    """主表印的精确率分母是系统端点对数；每对平均边数只在结构属性栏披露，不进计分。"""
    from experiments.expkit.analysis import metrics, reportgen as rg

    g2s = {"g1": "s1", "g2": "s2"}
    gold = [{"id": "gr1", "subj": "g1", "obj": "g2", "pred": "created_by", "dir": "->"}]
    rel = metrics.score_relations(
        gold,
        [{"id": f"sr{i}", "subj": "s1", "obj": "s2", "pred": "created_by", "dir": "->"} for i in range(3)],
        g2s, controlled_preds={"created_by"}, schema_constrained=True,
    )
    md = rg.render_e1_relations({"Ours-Full": {"r1": {"relation": rel}}})
    lines = md.splitlines()

    main_header = next(ln for ln in lines if ln.startswith("| 系统 | 轮次 | 金标端点对匹配率"))
    assert "系统端点对数" in main_header and "系统边数" not in main_header
    # 3 条边落在同一对上：主表印的 P 的分母是 1 对，不是 3 条
    assert "| Ours-Full | r1 | 1.0000 (1/1) | 1 | 1 | 1.0000 | 1.0000 | 1.0000 | 1.0000 |" in lines

    struct_header = next(ln for ln in lines if ln.startswith("| 系统 | 轮次 | 词表契约状态"))
    assert "端点对数" in struct_header and "每对平均边数" in struct_header
    assert "| controlled_schema | 3 | 1 | 3.00x |" in md
