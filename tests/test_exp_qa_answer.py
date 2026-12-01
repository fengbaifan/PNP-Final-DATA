import json

from experiments.runners.qa import qa_answer


class FakeChat:
    def __init__(self):
        self.prompts = []
    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.prompts.append(messages[0]["content"])
        return "答案 [1]", {"prompt_tokens": 10, "completion_tokens": 5}
    def cost_row(self, usage, **kw):
        return {"system": kw["system"], "run_id": kw["run_id"], "stage": kw["stage"],
                "tokens_in": usage["prompt_tokens"], "tokens_out": usage["completion_tokens"],
                "calls": 1, "usd": 0.0, "seconds": kw["seconds"]}


QA = [{"question_id": "q1", "qtype": "single", "question": "谁创作了祭坛画？",
       "gold_answer": "Guercino", "gold_aliases": ["Guercino"],
       "gold_evidence": [], "qualifiers_expected": [],
       "provenance": {}}]


class FakeRetriever:
    def __init__(self, items):
        self.items = items; self.queries = []
    def __call__(self, query):
        self.queries.append(query)
        return {"items": [{"item": it, "score": 0.9} for it in self.items],
                "rerank": "used"}


FACT = {"fact_id": "rel-1", "kind": "relation",
        "text": "祭坛画（Altarpiece） created_by 桂尔奇诺（Guercino）",
        "evidence": [{"source_file": "a.md", "source_span": "L1-2"}]}
CHUNK = {"source_file": "a.md", "source_span": "L3-4", "text": "原文块……",
         "kind": "chunk"}


def csv_rows(p):
    import csv
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def test_closed_book_no_context(tmp_path):
    fc = FakeChat()
    deps = qa_answer.Deps(client=fc, answer_role="answer_closed")
    run = qa_answer.run(QA, "ClosedBook", deps, tmp_path, run_id="r1")
    assert "{CONTEXT_BLOCK}" not in fc.prompts[0]
    assert "闭卷" in fc.prompts[0]
    # M10：闭卷提示词不再出现“只依据给出的资料回答/资料中没有依据时回答书中无据”的强制拒答指令
    assert "只依据给出的资料回答" not in fc.prompts[0]
    assert "不要因为本次未提供参考资料而默认拒答" in fc.prompts[0]
    rows = list(csv_rows(run / "answers.csv"))
    assert rows[0]["answer"] == "答案 [1]" and rows[0]["condition"] == "ClosedBook"
    ctx = [json.loads(x) for x in (run / "contexts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert ctx[0]["items"] == []
    meta = json.loads((run / "run.json").read_text(encoding="utf-8"))
    assert meta["prompt_template"] == "qa_answer_closed.md"


def test_book_rag_context_and_contexts_persisted(tmp_path):
    fc = FakeChat()
    r = FakeRetriever([CHUNK])
    deps = qa_answer.Deps(client=fc, answer_role="answer_open",
                          book_retriever=r)
    run = qa_answer.run(QA, "BookRAG", deps, tmp_path, run_id="r1")
    assert "[1]" in fc.prompts[0] and "原文块" in fc.prompts[0]
    ctx = [json.loads(x) for x in (run / "contexts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert ctx[0]["items"][0]["source_span"] == "L3-4"
    assert ctx[0]["meta"]["rerank"] == "used"
    meta = json.loads((run / "run.json").read_text(encoding="utf-8"))
    assert meta["condition"] == "BookRAG" and meta["answer_role"] == "answer_open"


def test_kb_facts_with_evidence(tmp_path):
    fc = FakeChat()
    deps = qa_answer.Deps(client=fc, answer_role="answer_open",
                          kb_retriever=FakeRetriever([FACT]))
    run = qa_answer.run(QA, "KB", deps, tmp_path, run_id="r1")
    assert "created_by" in fc.prompts[0]


def test_book_plus_kb_merges_book_and_kb(tmp_path):
    fc = FakeChat()
    deps = qa_answer.Deps(client=fc, answer_role="answer_open",
                          book_retriever=FakeRetriever([CHUNK]),
                          kb_retriever=FakeRetriever([FACT]))
    qa_answer.run(QA, "BookPlusKB", deps, tmp_path, run_id="r1")
    assert "原文块" in fc.prompts[0] and "created_by" in fc.prompts[0]


def test_graphrag_lightrag_use_framework_context(tmp_path):
    fc = FakeChat()
    called = []
    deps = qa_answer.Deps(
        client=fc, answer_role="answer_open",
        framework_context=lambda q: called.append(q) or "框架检索上下文文本")
    for cond in ("GraphRAG", "LightRAG"):
        qa_answer.run(QA, cond, deps, tmp_path, run_id="r1")
    assert called == ["谁创作了祭坛画？"] * 2
    assert "框架检索上下文文本" in fc.prompts[1]


def test_unknown_condition_rejected(tmp_path):
    with __import__("pytest").raises(ValueError, match="条件"):
        qa_answer.run(QA, "InvalidCond", qa_answer.Deps(client=FakeChat(),
                                                        answer_role="x"),
                      tmp_path, run_id="r1")
