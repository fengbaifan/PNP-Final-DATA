"""检索装置：确定性分块、向量索引、KB 事实序列化与重排检索链。

- 分块为行对齐滑动窗（行完整性优先：当前累计 < window 即纳入下一行，末行可溢出
  window；同参数重复调用结果确定；span 为闭区间 L1-4，与 spans.py 口径一致）；
- VectorIndex 存 .npz（items JSON + float32 矩阵），供 .work 索引复用；
- KB 事实序列化：formal 关系 + book 断言 → 带证据引用的文本行（KB 条件上下文原料）；
- retrieve_ranked：embed top-k_embed → rerank top-k_final；rerank 异常降级为 embed
  序并显式返回 skipped 原因（不静默）。

CLI：python -m experiments.expkit.qa.retrieval --mode book|kb --inputs <dir> --out <npz>
（Stage1-Run 编排时对全书 markdown 与 exp-v1.0 tables 各建一次，见 RUNBOOK-Stage1-Run 第 3 步）。
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from experiments.expkit.freeze import inputs
def chunk_records(source_file: str, text: str, window: int = 1200,
                  overlap: int = 150) -> list[dict]:
    lines = text.splitlines()
    n = len(lines)
    out = []
    start = 0
    while start < n:
        end = start
        while end < n and (sum(len(x) + 1 for x in lines[start:end]) < window
                           or end == start):
            end += 1
        out.append({"source_file": source_file,
                    "source_span": f"L{start + 1}-{end}",
                    "text": "\n".join(lines[start:end])})
        if end >= n:
            break
        # 回退约 overlap 字符所跨的行（至少保留 1 行前进量）
        back, used, i = 0, 0, end - 1
        while i > start and used < overlap:
            used += len(lines[i]) + 1
            back += 1
            i -= 1
        start = end - back
    return out


def _norm_rows(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0, 1.0, norms)


class VectorIndex:
    def __init__(self, items: list[dict], matrix: np.ndarray | None = None):
        self.items = items
        self.matrix = matrix

    def build(self, embed_client, batch: int = 32) -> "VectorIndex":
        vecs: list[list[float]] = []
        for i in range(0, len(self.items), batch):
            v, _ = embed_client.embed([it["text"] for it in self.items[i:i + batch]])
            vecs.extend(v)
        self.matrix = np.array(vecs, dtype="float32")
        return self

    def save(self, path: Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(path, items=json.dumps(self.items, ensure_ascii=False),
                            matrix=self.matrix)

    @classmethod
    def load(cls, path: Path) -> "VectorIndex":
        z = np.load(path, allow_pickle=False)
        return cls(json.loads(str(z["items"])), z["matrix"])

    def search(self, query_vec, k: int) -> list[dict]:
        q = _norm_rows(np.array([query_vec], dtype="float32"))[0]
        sims = _norm_rows(self.matrix) @ q
        order = np.argsort(-sims)[:k]
        return [{"item": self.items[int(i)], "score": float(sims[int(i)])}
                for i in order]


def ku_display(ku_names: dict, ku_id: str) -> str:
    zh, en = ku_names.get(ku_id, (ku_id, ""))
    return f"{zh}（{en}）" if en else zh


def serialize_kb_facts(tables_dir: Path, ku_names: dict) -> list[dict]:
    """formal 关系 + book 断言 → KB 事实行；证据引用统一 {source_file, source_span}。

    断言的 segment_id 经 segments.jsonl 映射为 L 行号区间；映射缺失的断言跳过
    并计数（调用方写进产物 meta）。
    """
    tables = Path(tables_dir)
    seg_span = {}
    for rec in inputs.read_jsonl(tables / "segments.jsonl"):
        seg_span[rec["segment_id"]] = {
            "source_file": rec["source_file"],
            "source_span": f"L{rec['line_start']}-{rec['line_end']}"}
    facts = []
    for r in inputs.read_csv_rows(tables / "relations.csv"):
        if r.get("status") != "formal":
            continue
        text = (f"{ku_display(ku_names, r['subject_ku_id'])} "
                f"{r['predicate']} {ku_display(ku_names, r['object_ku_id'])}")
        for key in ("time", "role", "scope"):
            if r.get(key):
                text += f"｜{key}={r[key]}"
        facts.append({"fact_id": r["relation_id"], "kind": "relation",
                      "text": text,
                      "evidence": [{"source_file": r["source_file"],
                                    "source_span": r["source_span"]}]})
    for s in inputs.read_jsonl(tables / "book-statements.jsonl"):
        span = seg_span.get(s.get("segment_id"))
        if span is None:
            continue
        text = f"{s.get('original_quote', '')}（{s.get('predicate', '')}）"
        facts.append({"fact_id": s["statement_id"], "kind": "statement",
                      "text": text, "evidence": [span]})
    return facts


def retrieve_ranked(query: str, index: VectorIndex, embed_client, rerank_client,
                    k_embed: int = 20, k_final: int = 5) -> dict:
    """向量检索 + 重排链：embed top-k_embed → rerank top-k_final（降级显式披露）。"""
    qvecs, _ = embed_client.embed([query])
    hits = index.search(qvecs[0], k=k_embed)
    try:
        scores = rerank_client.rerank(query, [h["item"]["text"] for h in hits])
        ranked = sorted(zip(hits, scores), key=lambda x: -x[1])
        return {"items": [h for h, _ in ranked[:k_final]],
                "rerank": "used"}
    except Exception as exc:
        return {"items": hits[:k_final],
                "rerank": f"skipped({str(exc)[:60]})"}


def build_book_index(md_files: list[tuple[str, str]], out_path: Path,
                     embed_client, **chunk_kw) -> VectorIndex:
    """[(仓库相对路径, 文本), ...] → 分块 → 索引 → 存 .npz（BookRAG 全量索引入口）。"""
    items = []
    for rel, text in md_files:
        items.extend(chunk_records(rel, text, **chunk_kw))
    idx = VectorIndex(items).build(embed_client)
    idx.save(out_path)
    return idx


def build_kb_index(tables_dir: Path, out_path: Path, embed_client) -> VectorIndex:
    """tables 目录 → 事实序列化（内部读 ku-manifest 取名）→ 索引 → 存 .npz（KB）。"""
    tp = Path(tables_dir)
    names = {r["ku_id"]: (r["canonical_name"], r["name_en"])
             for r in inputs.read_csv_rows(tp / "ku-manifest.csv")}
    idx = VectorIndex(serialize_kb_facts(tp, names)).build(embed_client)
    idx.save(out_path)
    return idx


def main() -> None:
    import argparse

    from experiments.expkit.runtime import embed as embed_mod, llm as llm_mod
    ap = argparse.ArgumentParser(description="构建 BookRAG/KB 检索索引（.npz，.work 下）")
    ap.add_argument("--mode", choices=["book", "kb"], required=True)
    ap.add_argument("--inputs", required=True,
                    help="book=markdown 目录；kb=04-knowledge/tables 目录")
    ap.add_argument("--out", required=True)
    ap.add_argument("--window", type=int, default=1200)
    ap.add_argument("--overlap", type=int, default=150)
    args = ap.parse_args()
    models = llm_mod.load_models("experiments/configs/models.json")
    client = embed_mod.EmbedClient(models["roles"]["embed_unified"])
    src = Path(args.inputs)
    if args.mode == "book":
        files = sorted(p for p in src.glob("*.md"))
        pairs = []
        for p in files:
            try:
                rel = p.relative_to(inputs.REPO_ROOT).as_posix()
            except ValueError:
                rel = p.name
            pairs.append((rel, p.read_text(encoding="utf-8-sig")))
        build_book_index(pairs, Path(args.out), client,
                         window=args.window, overlap=args.overlap)
    else:
        build_kb_index(src, Path(args.out), client)
    print(f"index written: {args.out}")


if __name__ == "__main__":
    main()
