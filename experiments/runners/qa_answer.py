"""C1–C6 统一作答层：同一作答模型与提示模板，仅检索上下文构造不同。

C1 闭卷 / C2 书 RAG（embed+rerank）/ C3 KB 事实 / C4 书+KB 合并 /
C5 GraphRAG / C6 LightRAG（C5/C6 上下文经 framework_retrieval 适配器注入）。
检索上下文随作答冻结进 runs（contexts.jsonl），保证金标版本变化仅重跑评分层。
产物布局：<out_root>/<COND>/<answer_role>/<run_id>/{answers.csv, contexts.jsonl,
cost.jsonl, run.json}；cost 行 system=条件名、stage=条件名（论文成本表按条件分列）。
"""
from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from experiments.expkit.runtime import jsonio
CONDITIONS = ("C1", "C2", "C3", "C4", "C5", "C6")
PROMPT_PATH = Path(__file__).resolve().parents[1] / "configs" / "prompts" / "qa_answer.md"


@dataclass
class Deps:
    """作答依赖（检索器可注入，离线测试用假对象）。"""
    client: object                    # 作答 ChatClient
    answer_role: str                  # models.json 角色名
    book_retriever: object | None = None   # callable query -> {"items", "rerank"}
    kb_retriever: object | None = None     # 同上（items 带 evidence）
    framework_context: object | None = None  # callable query -> str（C5/C6 共用）


def _norm_items(hits: list[dict]) -> list[dict]:
    out = []
    for h in hits:
        it = h["item"]
        out.append({"n": len(out) + 1, "kind": it.get("kind", "chunk"),
                    "source_file": it.get("source_file", ""),
                    "source_span": it.get("source_span", ""),
                    "text": it.get("text", ""),
                    "evidence": it.get("evidence", [])})
    return out


def build_context(cond: str, question: str, deps: Deps) -> tuple[list[dict], dict]:
    if cond == "C1":
        return [], {"note": "闭卷作答，无资料"}
    if cond in ("C2", "C3"):
        retriever = (deps.book_retriever if cond == "C2" else deps.kb_retriever)
        if retriever is None:
            raise ValueError(f"条件 {cond} 需要 {'--book-index' if cond == 'C2' else '--kb-index'}")
        res = retriever(question)
        return _norm_items(res["items"]), {"rerank": res.get("rerank")}
    if cond == "C4":
        if deps.book_retriever is None or deps.kb_retriever is None:
            raise ValueError("条件 C4 需要 --book-index 与 --kb-index")
        b = deps.book_retriever(question)
        k = deps.kb_retriever(question)
        items, seen = [], set()
        for src in (b, k):
            for it in _norm_items(src["items"]):
                key = (it["source_file"], it["source_span"], it["text"])
                if key in seen:
                    continue
                seen.add(key)
                it["n"] = len(items) + 1
                items.append(it)
        return items, {"rerank": {"book": b.get("rerank"), "kb": k.get("rerank")}}
    if cond in ("C5", "C6"):
        if deps.framework_context is None:
            raise ValueError(f"条件 {cond} 需要 {'--b2-index-dir' if cond == 'C5' else '--b3-workdir'}")
        text = deps.framework_context(question)
        return [{"n": 1, "kind": "framework", "source_file": "",
                 "source_span": "", "text": text, "evidence": []}], {
            "note": "框架原生检索上下文，无逐条来源 span（引证口径见 judge_layer）"}
    raise ValueError(f"条件 {cond} 非法（C1–C6）")


def _render_context_block(items: list[dict]) -> str:
    if not items:
        return "闭卷作答，无资料。"
    lines = []
    for it in items:
        src = (f"（来源：{it['source_file']} {it['source_span']}）"
               if it.get("source_file") else "")
        ev = ""
        if it.get("evidence"):
            e = it["evidence"][0]
            ev = f"　证据：{e['source_file']} {e['source_span']}"
        lines.append(f"[{it['n']}] {src}{it['text']}{ev}")
    return "【资料】\n" + "\n".join(lines)


def render_prompt(question: str, items: list[dict]) -> str:
    template = PROMPT_PATH.read_text(encoding="utf-8")
    return (template
            .replace("{CONTEXT_BLOCK}", _render_context_block(items))
            .replace("{QUESTION}", question))


def run(questions: list[dict], condition: str, deps: Deps, out_root,
        run_id: str = "r1") -> Path:
    if condition not in CONDITIONS:
        raise ValueError(f"条件 {condition} 非法（C1–C6）")
    out_dir = Path(out_root) / condition / deps.answer_role / run_id
    out_dir.mkdir(parents=True, exist_ok=True)

    answer_rows, ctx_lines, cost_rows = [], [], []
    for q in questions:
        items, meta = build_context(condition, q["question"], deps)
        prompt = render_prompt(q["question"], items)
        with jsonio.Timer() as t:
            answer, usage = deps.client.chat(
                [{"role": "user", "content": prompt}], temperature=0.0)
        answer_rows.append({"question_id": q["question_id"],
                            "condition": condition, "answer": answer})
        ctx_lines.append(json.dumps(
            {"question_id": q["question_id"], "items": items, "meta": meta},
            ensure_ascii=False))
        cost_rows.append(deps.client.cost_row(
            usage, system=condition, run_id=run_id, stage=condition,
            seconds=t.seconds))

    with open(out_dir / "answers.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=["question_id", "condition", "answer"])
        w.writeheader(); w.writerows(answer_rows)
    (out_dir / "contexts.jsonl").write_text(
        "".join(x + "\n" for x in ctx_lines), encoding="utf-8")
    (out_dir / "cost.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in cost_rows),
        encoding="utf-8")
    (out_dir / "run.json").write_text(json.dumps({
        "condition": condition, "answer_role": deps.answer_role,
        "run_id": run_id,
        "qa_sha256": hashlib.sha256(
            json.dumps(questions, ensure_ascii=False, sort_keys=True)
            .encode("utf-8")).hexdigest(),
        "prompt_sha256": hashlib.sha256(
            PROMPT_PATH.read_bytes()).hexdigest(),
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_dir


def _npz_retriever(index_path, embed_client, rerank_client,
                   k_embed: int = 20, k_final: int = 5):
    from experiments.expkit.qa import retrieval
    idx = retrieval.VectorIndex.load(index_path)

    def retriever(query):
        return retrieval.retrieve_c2(query, idx, embed_client, rerank_client,
                                     k_embed, k_final)
    return retriever


def main() -> None:
    import argparse

    from experiments.expkit.runtime import embed as embed_mod, llm  # noqa: F401
    from experiments.expkit.freeze import inputs  # noqa: F401
    from experiments.expkit.qa import qa_gen  # noqa: F401
    ap = argparse.ArgumentParser(description="C1–C6 统一作答层运行器")
    ap.add_argument("--qa", required=True, help="qa.jsonl 路径")
    ap.add_argument("--condition", required=True, choices=CONDITIONS)
    ap.add_argument("--answer-role", required=True,
                    help="models.json 角色名（answer_open|answer_closed）")
    ap.add_argument("--run-id", default="r1")
    ap.add_argument("--out-root", default="experiments/data/runs/qa")
    ap.add_argument("--book-index", help="C2/C4 书索引 .npz")
    ap.add_argument("--kb-index", help="C3/C4 KB 索引 .npz")
    ap.add_argument("--b2-index-dir", help="C5 GraphRAG 索引目录")
    ap.add_argument("--b3-workdir", help="C6 LightRAG 工作目录")
    args = ap.parse_args()

    models = llm.load_models("experiments/configs/models.json")
    client = llm.client_for_role(models, args.answer_role)
    deps = Deps(client=client, answer_role=args.answer_role)
    if args.condition in ("C2", "C4"):
        if not args.book_index:
            raise SystemExit("条件 C2/C4 需要 --book-index")
        emb = embed_mod.EmbedClient(models["roles"]["embed_unified"])
        rr = embed_mod.RerankClient(models["roles"]["rerank_unified"])
        deps.book_retriever = _npz_retriever(args.book_index, emb, rr)
    if args.condition in ("C3", "C4"):
        if not args.kb_index:
            raise SystemExit("条件 C3/C4 需要 --kb-index")
        emb = embed_mod.EmbedClient(models["roles"]["embed_unified"])
        rr = embed_mod.RerankClient(models["roles"]["rerank_unified"])
        deps.kb_retriever = _npz_retriever(args.kb_index, emb, rr)
    if args.condition in ("C5", "C6"):
        from experiments.runners import framework_retrieval as fr
        if args.condition == "C5":
            if not args.b2_index_dir:
                raise SystemExit("条件 C5 需要 --b2-index-dir")
            deps.framework_context = fr.make_graphrag_context(args.b2_index_dir)
        else:
            if not args.b3_workdir:
                raise SystemExit("条件 C6 需要 --b3-workdir")
            deps.framework_context = fr.make_lightrag_context(args.b3_workdir)

    questions = [json.loads(x) for x in
                 Path(args.qa).read_text(encoding="utf-8").splitlines() if x]
    out = run(questions, args.condition, deps, args.out_root, args.run_id)
    print(f"answers written: {out}")


if __name__ == "__main__":
    main()
