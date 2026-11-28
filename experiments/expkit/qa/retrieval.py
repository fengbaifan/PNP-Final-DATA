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
import re
from pathlib import Path

import numpy as np

from experiments.expkit.freeze import inputs

_SPLIT_CHAPTER_RE = re.compile(r"^(\d+_CHP-\d+)_(.+)\.md$", flags=re.IGNORECASE)
_CHP_NUM_RE = re.compile(r"(?:^|/)0*(\d+)_CHP-(\d+)(?:_|\.)", flags=re.IGNORECASE)


def parse_chapters_arg(raw: str | list[int] | tuple[int, ...] | set[int] | None) -> set[int] | None:
    if raw is None:
        return None
    if isinstance(raw, (list, tuple, set, frozenset)):
        out = {int(x) for x in raw}
        return out or None
    txt = str(raw).strip()
    if not txt:
        return None
    return {int(x.strip()) for x in txt.split(",") if x.strip()}


def file_in_chapters(source_file: str, chapters: set[int] | None) -> bool:
    """判定原书 Markdown 路径是否属于指定章节集合（如 {7, 15}，落实 M11 语料对齐）。"""
    if not chapters:
        return True
    sf = str(source_file or "").replace("\\", "/")
    m = _CHP_NUM_RE.search(sf)
    if not m:
        return False
    return int(m.group(2)) in chapters


def select_canonical_markdown_files(
    src_dir: Path | str,
    chapters: list[int] | tuple[int, ...] | set[int] | None = None,
) -> list[Path]:
    """选取无重复的原书 Markdown 文件列表（消除整章主文件与 `_intro`/`_sec_*` 分节文件双重索引）。

    - 若同目录下已存在整章主文件 `<NN>_CHP-<N>.md`，自动跳过该章全部 `<NN>_CHP-<N>_*.md` 分节/转写副本；
    - 若某章仅有分节文件而无整章主文件，则保留分节文件，但当对应基础分节存在时跳过 `*_visual-transcription.md`；
    - 可选 `chapters`（如 `(7, 15)`）：将 BookRAG 索引严格收敛至指定章节（与 GraphRAG / LightRAG 对齐，M11）。
    """
    ch_set = parse_chapters_arg(chapters)
    src = Path(src_dir)
    all_mds = sorted(p for p in src.glob("*.md") if p.is_file())
    names = {p.name.lower() for p in all_mds}
    kept: list[Path] = []
    for p in all_mds:
        if ch_set is not None and not file_in_chapters(p.name, ch_set):
            continue
        m = _SPLIT_CHAPTER_RE.match(p.name)
        if m:
            full_name = f"{m.group(1)}.md".lower()
            if full_name in names:
                continue
        if p.name.lower().endswith("_visual-transcription.md"):
            base_name = p.name[: -len("_visual-transcription.md")] + ".md"
            if base_name.lower() in names:
                continue
        kept.append(p)
    return kept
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


def serialize_kb_facts(
    tables_dir: Path,
    ku_names: dict,
    *,
    kb_scope: str = "book",
    chapters: list[int] | tuple[int, ...] | set[int] | None = None,
) -> list[dict]:
    """formal 关系 + book 断言 → KB 事实行；证据引用统一 {source_file, source_span}。

    kb_scope ∈ {'book', 'all'}：
    - 'book'（默认，主条件 KB / BookPlusKB 同源公平口径）：仅序列化 origin=='book' 的正式关系与书内断言，
      与 BookRAG / GraphRAG / LightRAG 严格共享同一原书信息源，且保证全部引证均可定位原书行号；
    - 'all'（扩展对照 KB-Enriched）：同时纳入 origin=='external' 正式关系，用于实证外部补足不损伤书内问答与拒答纪律。
    chapters：可选章节过滤（如 `(7, 15)`，落实 M11 范围对齐）；书内事实按 `source_file` 过滤，
      `kb_scope='all'` 时外部关系保留触达该章节书内实体的扩展边。
    """
    if kb_scope not in ("book", "all"):
        raise ValueError(f"kb_scope 须为 'book' 或 'all'，收到 {kb_scope!r}")
    ch_set = parse_chapters_arg(chapters)
    tables = Path(tables_dir)
    seg_span = {}
    for rec in inputs.read_jsonl(tables / "segments.jsonl"):
        if ch_set is not None and not file_in_chapters(rec.get("source_file", ""), ch_set):
            continue
        seg_span[rec["segment_id"]] = {
            "source_file": rec["source_file"],
            "source_span": f"L{rec['line_start']}-{rec['line_end']}"}
    rel_rows = list(inputs.read_csv_rows(tables / "relations.csv"))
    in_scope_kus: set[str] = set()
    if ch_set is not None:
        for r in rel_rows:
            if r.get("status") == "formal" and str(r.get("origin") or "book").strip().lower() == "book":
                if file_in_chapters(r.get("source_file", ""), ch_set):
                    in_scope_kus.add(r["subject_ku_id"])
                    in_scope_kus.add(r["object_ku_id"])

    facts = []
    for r in rel_rows:
        if r.get("status") != "formal":
            continue
        orig = str(r.get("origin") or "book").strip().lower()
        if kb_scope == "book" and orig != "book":
            continue
        sf = r.get("source_file", "")
        if ch_set is not None:
            if orig == "book":
                if not file_in_chapters(sf, ch_set):
                    continue
            else:
                if r["subject_ku_id"] not in in_scope_kus and r["object_ku_id"] not in in_scope_kus:
                    continue
        text = (f"{ku_display(ku_names, r['subject_ku_id'])} "
                f"{r['predicate']} {ku_display(ku_names, r['object_ku_id'])}")
        for key in ("polarity", "modality", "attribution", "time", "role", "scope"):
            val = str(r.get(key) or "").strip()
            if val and not (key == "polarity" and val == "affirmed") and not (key == "modality" and val == "stated"):
                text += f"｜{key}={val}"
        ss = r.get("source_span", "")
        facts.append({"fact_id": r["relation_id"], "kind": "relation",
                      "origin": orig,
                      "source_file": sf,
                      "source_span": ss,
                      "text": text,
                      "evidence": [{"source_file": sf, "source_span": ss}]})
    for s in inputs.read_jsonl(tables / "book-statements.jsonl"):
        span = seg_span.get(s.get("segment_id"))
        if span is None:
            continue
        text = f"{s.get('original_quote', '')}（{s.get('predicate', '')}）"
        facts.append({"fact_id": s["statement_id"], "kind": "statement",
                      "origin": "book",
                      "source_file": span["source_file"],
                      "source_span": span["source_span"],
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


def build_kb_index(tables_dir: Path, out_path: Path, embed_client,
                   *, kb_scope: str = "book",
                   chapters: list[int] | tuple[int, ...] | set[int] | None = None) -> VectorIndex:
    """tables 目录 → 事实序列化（默认仅 origin=='book'，可选 'all'，支持章节过滤）→ 索引 → 存 .npz。"""
    tp = Path(tables_dir)
    names = {r["ku_id"]: (r["canonical_name"], r["name_en"])
             for r in inputs.read_csv_rows(tp / "ku-manifest.csv")}
    idx = VectorIndex(serialize_kb_facts(tp, names, kb_scope=kb_scope, chapters=chapters)).build(embed_client)
    idx.save(out_path)
    return idx


def main(argv: list[str] | None = None) -> None:
    import argparse

    from experiments.expkit.runtime import embed as embed_mod, llm as llm_mod
    ap = argparse.ArgumentParser(description="构建 BookRAG/KB 检索索引（.npz，.work 下）")
    ap.add_argument("--mode", choices=["book", "kb"], required=True)
    ap.add_argument("--inputs", required=True,
                    help="book=markdown 目录；kb=04-knowledge/tables 目录")
    ap.add_argument("--out", required=True)
    ap.add_argument("--kb-scope", choices=["book", "all"], default="book",
                    help="mode=kb 时的事实范围：book（默认，纯书内同源公平口径）或 all（含外部补足 KB-Enriched）")
    ap.add_argument("--chapters", default=None,
                    help="可选：逗号分隔章节范围（如 7,15），使 BookRAG/KB 与 GraphRAG/LightRAG 语料严格对齐（M11）")
    ap.add_argument("--window", type=int, default=1200)
    ap.add_argument("--overlap", type=int, default=150)
    args = ap.parse_args(argv)
    ch_set = parse_chapters_arg(args.chapters)
    models = llm_mod.load_models("experiments/configs/models.json")
    client = embed_mod.EmbedClient(models["roles"]["embed_unified"])
    src = Path(args.inputs)
    if args.mode == "book":
        files = select_canonical_markdown_files(src, chapters=ch_set)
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
        build_kb_index(src, Path(args.out), client, kb_scope=args.kb_scope, chapters=ch_set)
    print(f"index written: {args.out}")


if __name__ == "__main__":
    main()
