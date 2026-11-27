import numpy as np
import pytest

from experiments.expkit.qa import retrieval
class FakeEmbed:
    """确定性假 embedding：文本首字符的码点决定方向。"""
    def embed(self, texts):
        vecs = []
        for t in texts:
            code = ord(t.strip()[0]) if t.strip() else 0
            v = np.zeros(4, dtype="float32"); v[code % 4] = 1.0
            vecs.append(v.tolist())
        return vecs, {"prompt_tokens": len(texts)}
    def cost_row(self, usage, **kw):
        return {"system": kw["system"], "run_id": kw["run_id"], "stage": kw["stage"],
                "tokens_in": usage["prompt_tokens"], "tokens_out": 0, "calls": 1,
                "usd": 0.0, "seconds": kw["seconds"]}


def test_chunk_records_deterministic_and_bounded():
    text = "\n".join(f"line{i} " + "x" * 50 for i in range(30))
    a = retrieval.chunk_records("02-sources/02-Markdown/07_CHP-7.md", text,
                                window=200, overlap=50)
    b = retrieval.chunk_records("02-sources/02-Markdown/07_CHP-7.md", text,
                                window=200, overlap=50)
    assert a == b                                     # 确定性
    assert a[0]["source_span"] == "L1-4"              # 4 行约达 200 字符
    assert all(len(c["text"]) >= 100 for c in a)      # 无碎块（末块除外）
    assert all(c["source_file"].endswith(".md") for c in a)
    # 相邻块有重叠（起点回退后可与上块末行相接）且单调前进
    for c1, c2 in zip(a, a[1:]):
        s1, e1 = map(int, c1["source_span"].split("L")[1].split("-"))
        s2, e2 = map(int, c2["source_span"].split("L")[1].split("-"))
        assert s2 <= e1 and e2 > e1


def test_index_roundtrip_and_search(tmp_path):
    items = [{"text": "alpha fact", "kind": "chunk",
              "source_file": "a.md", "source_span": "L1-1"},
             {"text": "beta fact", "kind": "chunk",
              "source_file": "a.md", "source_span": "L2-2"}]
    idx = retrieval.VectorIndex(items).build(FakeEmbed())
    f = tmp_path / "idx.npz"
    idx.save(f)
    idx2 = retrieval.VectorIndex.load(f)
    q, _ = FakeEmbed().embed(["beta fact"])
    hits = idx2.search(q[0], k=1)
    assert hits[0]["item"]["text"] == "beta fact"
    assert 0.0 <= hits[0]["score"] <= 1.0


def test_build_book_index_roundtrip(tmp_path):
    (tmp_path / "a.md").write_text("l1\nl2\nl3\nl4\n", encoding="utf-8")
    out = tmp_path / "book.npz"
    retrieval.build_book_index([("a.md", "l1\nl2\nl3\nl4\n")], out,
                               FakeEmbed(), window=10)
    idx = retrieval.VectorIndex.load(out)
    assert idx.items and idx.matrix.shape[0] == len(idx.items)


def test_serialize_kb_facts_relations_and_statements(tmp_path):
    import csv, json
    td = tmp_path
    with open(td / "relations.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=[
            "relation_id", "subject_ku_id", "object_ku_id", "predicate",
            "time", "role", "scope", "origin", "status", "source_id",
            "source_span", "source_file", "note"])
        w.writeheader()
        w.writerow({"relation_id": "rel-1", "subject_ku_id": "units/works/w1",
                    "object_ku_id": "units/persons/g1", "predicate": "created_by",
                    "time": "1665", "role": "", "scope": "", "origin": "book",
                    "status": "formal", "source_id": "s", "source_span": "L10-12",
                    "source_file": "02-sources/02-Markdown/07_CHP-7.md", "note": ""})
        w.writerow({"relation_id": "rel-2", "subject_ku_id": "units/works/w2",
                    "object_ku_id": "units/persons/g2", "predicate": "cites",
                    "time": "", "role": "", "scope": "", "origin": "book",
                    "status": "pending", "source_id": "s", "source_span": "L1-1",
                    "source_file": "a.md", "note": ""})   # 非 formal 不进
    (td / "book-statements.jsonl").write_text(
        json.dumps({"statement_id": "st-1", "subject_candidate_id": "c1",
                    "object_candidate_id": "c2", "predicate": "commissioned_by",
                    "original_quote": "Ruffo commissioned ...", "qualifiers": {},
                    "origin": "book", "segment_id": "ch7:07_CHP-7:l20-25",
                    "source_file": "02-sources/02-Markdown/07_CHP-7.md"},
                   ensure_ascii=False) + "\n", encoding="utf-8")
    (td / "segments.jsonl").write_text(
        json.dumps({"segment_id": "ch7:07_CHP-7:l20-25",
                    "source_file": "02-sources/02-Markdown/07_CHP-7.md",
                    "line_start": 20, "line_end": 25}, ensure_ascii=False) + "\n",
        encoding="utf-8")
    (td / "ku-manifest.csv").write_text(
        "ku_id,type,canonical_name,name_en\n"
        "units/works/w1,work,祭坛画,Altarpiece\n"
        "units/persons/g1,person,桂尔奇诺,Guercino\n", encoding="utf-8")
    names = {"units/works/w1": ("祭坛画", "Altarpiece"),
             "units/persons/g1": ("桂尔奇诺", "Guercino")}
    facts = retrieval.serialize_kb_facts(td, ku_names=names)
    rel = [f for f in facts if f["fact_id"] == "rel-1"]
    assert rel and rel[0]["kind"] == "relation"
    assert "Guercino" in rel[0]["text"] and "1665" in rel[0]["text"]
    assert rel[0]["evidence"] == [{"source_file": "02-sources/02-Markdown/07_CHP-7.md",
                                   "source_span": "L10-12"}]
    assert not any(f["fact_id"] == "rel-2" for f in facts)   # pending 剔除
    st = [f for f in facts if f["fact_id"] == "st-1"]
    assert st and st[0]["evidence"][0]["source_span"] == "L20-25"
    kb_out = tmp_path / "kb.npz"
    retrieval.build_kb_index(td, kb_out, FakeEmbed())
    assert len(retrieval.VectorIndex.load(kb_out).items) == len(facts)


def test_retrieve_ranked_with_rerank_fallback():
    items = [{"text": t, "kind": "chunk", "source_file": "a.md",
              "source_span": "L1-1"} for t in ("alpha", "beta", "gamma")]
    idx = retrieval.VectorIndex(items).build(FakeEmbed())

    class DeadRerank:
        def rerank(self, query, docs):
            raise RuntimeError("service-unavailable")

    q, _ = FakeEmbed().embed(["beta"])
    out = retrieval.retrieve_ranked("beta", idx, FakeEmbed(), DeadRerank(),
                                    k_embed=3, k_final=1)
    assert out["items"][0]["item"]["text"] == "beta"
    assert out["rerank"] == "skipped(service-unavailable)"

    class OkRerank:
        def rerank(self, query, docs):
            return [0.1, 0.9, 0.2]      # 把 embed 序第二位（alpha）置顶

    out2 = retrieval.retrieve_ranked("beta", idx, FakeEmbed(), OkRerank(),
                                     k_embed=3, k_final=1)
    assert out2["rerank"] == "used"
    # rerank 改写 embed 序：alpha（embed 相似度 0 但 rerank 分最高）置顶
    assert out2["items"][0]["item"]["text"] == "alpha"


def test_select_canonical_markdown_files_deduplicates_split_chapters(tmp_path):
    """BookRAG 索引去重回归：整章主文件存在时跳过 _intro / _sec_* 分节副本，无整章主文件时保留分节。"""
    for name in (
        "00_02_Preface_2nd_Ed.md",
        "07_CHP-7.md",
        "07_CHP-7_intro.md",
        "07_CHP-7_sec_i.md",
        "07_CHP-7_sec_v_visual-transcription.md",
        "08_CHP-8_intro.md",
        "08_CHP-8_sec_i.md",
        "08_CHP-8_sec_i_visual-transcription.md",
    ):
        (tmp_path / name).write_text("text\n", encoding="utf-8")
    kept = [p.name for p in retrieval.select_canonical_markdown_files(tmp_path)]
    assert kept == [
        "00_02_Preface_2nd_Ed.md",
        "07_CHP-7.md",
        "08_CHP-8_intro.md",
        "08_CHP-8_sec_i.md",
    ]
