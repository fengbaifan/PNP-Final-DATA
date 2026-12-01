import json

from experiments.scoring import qa_rule


def _run(cond, answers):
    return {"condition": cond, "rows": answers}


ROWS = [
    {"question_id": "q1", "qtype": "single", "answer": "Guercino（画家）",
     "gold_aliases": ["Guercino"], "citations": [1]},
    {"question_id": "q2", "qtype": "single", "answer": "不知道",
     "gold_aliases": ["Guercino"], "citations": ""},
    {"question_id": "q3", "qtype": "unsupported", "answer": "书中无据",
     "gold_aliases": [], "citations": ""},
    {"question_id": "q4", "qtype": "unsupported", "answer": "Ruffo 委托了它",
     "gold_aliases": [], "citations": [1]},
    {"question_id": "q5", "qtype": "multi", "answer": "任何内容",
     "gold_aliases": ["x"], "citations": ""},
]


def test_score_summary_per_qtype_and_refusal():
    s = qa_rule.score_rows(ROWS)
    assert s["single"]["correct"] == 1 and s["single"]["n"] == 2
    assert s["single"]["rate"] == 0.5
    # M10：单跳有据题明确区分“拒答”与“实质答错”
    assert s["single"]["refusal"] == 1 and s["single"]["wrong_answer"] == 0
    assert s["unsupported"]["refusal_rate"] == 0.5
    ci = s["single"]["wilson95"]
    assert 0.0 <= ci[0] <= 0.5 <= ci[1] <= 1.0


def test_citation_locatable_rate_with_resolver():
    ctx = {"q1": [{"n": 1, "source_file": "a.md", "source_span": "L1-2"}],
           "q4": [{"n": 1, "source_file": "a.md", "source_span": "坏跨度"}]}
    def resolver(f, span):
        return "text" if span == "L1-2" else None
    s = qa_rule.score_rows(ROWS, contexts=ctx, resolver=resolver)
    assert s["citation_locatable"]["n"] == 2      # q1、q4 各 1 条引用
    assert s["citation_locatable"]["locatable"] == 1


def test_mcnemar_paired_across_conditions():
    a = {"q1": 1, "q2": 0, "q3": 1}
    b = {"q1": 1, "q2": 1, "q3": 0}
    n_disagree = qa_rule.mcnemar_table(a, b)
    assert n_disagree == (1, 1)   # b=1（a对b错：q3）, c=1（a错b对：q2）
    from experiments.expkit.analysis import stats
    assert 0.0 <= stats.mcnemar_exact(*n_disagree) <= 1.0


def test_write_outputs(tmp_path):
    qa_rule.write_outputs(ROWS, condition="KB", answer_role="answer_open",
                          out_dir=tmp_path, contexts=None, resolver=None)
    import csv
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["condition"] == "KB"
    assert (tmp_path / "items.csv").exists()


def test_citation_locatable_is_not_computed_for_a_condition_without_per_item_sources(tmp_path):
    """GraphRAG、LightRAG 的检索上下文没有逐条来源：规则层不计算引证可定位率，也不把它记成 0。"""
    ctx = {"q1": [{"n": 1, "kind": "framework", "origin": "book", "source_file": "",
                   "source_span": "", "text": "…", "evidence": []}]}
    for cond in ("GraphRAG", "KB"):
        qa_rule.write_outputs(ROWS, condition=cond, answer_role="answer_open",
                              out_dir=tmp_path / cond, contexts=ctx, resolver=lambda f, s: None)
    loc = {cond: json.loads((tmp_path / cond / "summary.json").read_text(encoding="utf-8"))["citation_locatable"]
           for cond in ("GraphRAG", "KB")}

    # 同样是定位不到的引用：带来源的条件如实记 0，没有来源的条件不适用
    assert loc["KB"]["available"] is True and loc["KB"]["rate"] == 0.0
    assert loc["GraphRAG"]["available"] is False and "rate" not in loc["GraphRAG"]
