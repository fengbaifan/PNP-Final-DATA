import json
import subprocess

import pytest

from experiments.runners.qa import qa_answer


class FakeChat:
    sampling_channel = "http"          # 直连客户端：会下发采样参数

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

DIRECT_ROLE = {"provider": "deepseek", "model": "deepseek-flash",
               "snapshot_id": "DeepSeek-V4.1-Flash-1017", "thinking": "disabled"}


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
    with pytest.raises(ValueError, match="条件"):
        qa_answer.run(QA, "InvalidCond", qa_answer.Deps(client=FakeChat(),
                                                        answer_role="x"),
                      tmp_path, run_id="r1")


def test_run_writes_run_meta_naming_the_model_actually_used(tmp_path):
    """作答目录此前只有 run.json，没有模型标识、版本、代码提交与采样设置。现在与其他运行器一样写
    _meta.json，并记下这个条件在检索侧用到的模型角色与索引。"""
    deps = qa_answer.Deps(
        client=FakeChat(), answer_role="answer_open", role_cfg=DIRECT_ROLE,
        book_retriever=FakeRetriever([CHUNK]),
        retrieval_roles=("embed_unified", "rerank_unified"),
        retrieval_sources={"book_index": "book.npz"})
    out = qa_answer.run(QA, "BookRAG", deps, tmp_path, run_id="r1")
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert meta["system"] == "BookRAG" and meta["role"] == "answer_open"
    assert meta["model"] == "deepseek-flash"
    assert meta["snapshot_id"] == "DeepSeek-V4.1-Flash-1017"
    assert meta["temperature"] == 0.0 and meta["thinking"] == "disabled"
    # 代码提交是 tag 之外定位这一轮所用代码的依据；不在 git 仓库里时如实记空串
    git = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True)
    assert meta["git_commit"] == (git.stdout.strip() if git.returncode == 0 else "")
    assert meta["retrieval_roles"] == ["embed_unified", "rerank_unified"]
    assert meta["retrieval_sources"] == {"book_index": "book.npz"}


def test_run_meta_records_unsent_sampling_as_null(tmp_path):
    """作答角色走无头命令行通道时采样设置不会下发；配置里即使写着 disabled，记录也只能写空值。"""
    class HeadlessChat(FakeChat):
        sampling_channel = "claude-cli"

    deps = qa_answer.Deps(client=HeadlessChat(), answer_role="answer_closed",
                          role_cfg={"provider": "claude-cli", "model": "glm-5.3", "thinking": "disabled"})
    out = qa_answer.run(QA, "ClosedBook", deps, tmp_path, run_id="r1")
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert meta["temperature"] is None and meta["thinking"] is None
    assert meta["retrieval_roles"] == []


def _wire_main(tmp_path, monkeypatch):
    """把 main 里会触网的部分换成替身（客户端工厂、向量与重排客户端、索引读取、框架检索装配），
    作答换成只记下依赖的空操作。返回题集路径与记录依赖的字典。"""
    import experiments.expkit.runtime.embed as embed_mod
    import experiments.expkit.runtime.llm as llm_mod
    from experiments.runners.frameworks import framework_retrieval as fr

    qa_path = tmp_path / "qa.jsonl"
    qa_path.write_text(json.dumps(QA[0], ensure_ascii=False) + "\n", encoding="utf-8")
    seen: dict = {}

    def fake_run(questions, condition, deps, out_root, run_id="r1"):
        seen[condition] = deps
        return tmp_path / "out"

    monkeypatch.setattr(qa_answer, "run", fake_run)
    monkeypatch.setattr(llm_mod, "client_for_role", lambda models, role, **kw: FakeChat())
    monkeypatch.setattr(embed_mod, "EmbedClient", lambda cfg: object())
    monkeypatch.setattr(embed_mod, "RerankClient", lambda cfg: object())
    monkeypatch.setattr(qa_answer, "_npz_retriever",
                        lambda index_path, emb, rr, k_embed, k_final: (lambda query: {"items": []}))
    monkeypatch.setattr(fr, "make_lightrag_context", lambda workdir: (lambda query: "上下文"))
    monkeypatch.setattr(fr, "make_graphrag_context", lambda index_dir: (lambda query: "上下文"))
    for key in ("EMB_API_KEY", "LIGHTRAG_DEEPSEEK_API_KEY"):
        monkeypatch.setenv(key, "sk-test")
    return str(qa_path), seen


def test_main_names_the_retrieval_models_each_condition_uses(tmp_path, monkeypatch):
    """检索侧用到哪些模型角色由接线处自己声明，随作答模型一起记进运行目录。"""
    qa_path, seen = _wire_main(tmp_path, monkeypatch)
    base = ["--qa", qa_path, "--answer-role", "answer_open",
            "--out-root", str(tmp_path / "runs"), "--no-cache"]

    qa_answer.main([*base, "--condition", "BookRAG", "--book-index", str(tmp_path / "book.npz")])
    qa_answer.main([*base, "--condition", "GraphRAG", "--graphrag-index-dir", str(tmp_path)])
    qa_answer.main([*base, "--condition", "LightRAG", "--lightrag-workdir", str(tmp_path)])

    assert seen["BookRAG"].retrieval_roles == ("embed_unified", "rerank_unified")
    assert seen["BookRAG"].retrieval_sources == {"book_index": str(tmp_path / "book.npz")}
    assert seen["GraphRAG"].retrieval_roles == ("embed_unified",)
    assert seen["LightRAG"].retrieval_roles == ("lightrag_index", "embed_unified")


def test_main_refuses_to_answer_on_an_undeclared_model_version(tmp_path, monkeypatch):
    """E3 此前不经过其他运行器都有的模型配置检查。正式运行要求作答角色写明版本代号。"""
    import experiments.expkit.runtime.llm as llm_mod
    qa_path, _ = _wire_main(tmp_path, monkeypatch)
    real_load = llm_mod.load_models

    def without_version(path):
        cfg = real_load(path)
        cfg["roles"]["answer_open"] = dict(cfg["roles"]["answer_open"], snapshot_id="")
        return cfg

    monkeypatch.setattr(llm_mod, "load_models", without_version)
    with pytest.raises(ValueError, match="snapshot_id"):
        qa_answer.main(["--qa", qa_path, "--condition", "ClosedBook", "--answer-role", "answer_open",
                        "--out-root", str(tmp_path / "runs"), "--no-cache", "--require-pinned-snapshot"])
