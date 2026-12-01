"""E3 问答统一作答层：同一作答模型与提示模板，仅检索上下文构造不同。

增强能力：
1. 默认启用按 `(condition, answer_role, run_id)` 隔离的 SQLite 断点续跑缓存（`--no-cache` 可关），
   120 题中途断网/超时后重跑秒级恢复；
2. 支持 `--limit N` 与 `--question-ids q1,q2` 单步 Debug 开关；
3. 在 `run.json` 中自动统计并披露该条件检索上下文的平均字符数与估算 token 预算（`context_budget`），
   直接支撑论文对不同检索形态上下文规模透明度的披露；
4. 作答目录写 `_meta.json`（与其他运行器同一个函数）：作答模型的标识、版本、通道、代码提交与
   实际下发的采样设置，外加这个条件在检索侧用到的模型角色与索引。
"""
from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from experiments.expkit import matrix
from experiments.expkit.runtime import jsonio
from experiments.runners import common
from experiments.runners.frameworks import framework_retrieval as fr

# 可作答的条件就是 matrix.yaml 的 qa_conditions；每个条件怎么取上下文见 build_context。
CONDITIONS = tuple(matrix.qa_conditions())
PROMPT_PATH = Path(__file__).resolve().parents[2] / "configs" / "prompts" / "qa_answer.md"
CLOSED_PROMPT_PATH = Path(__file__).resolve().parents[2] / "configs" / "prompts" / "qa_answer_closed.md"

#: 用向量索引检索的条件都会用到的两个模型角色（向量与重排）
VECTOR_ROLES = ("embed_unified", "rerank_unified")


@dataclass
class Deps:
    """作答依赖（检索器可注入，离线测试用假对象）。

    role_cfg 是作答角色在 models.json 里的配置。retrieval_roles 与 retrieval_sources 记这个条件在
    检索侧用到的模型角色与索引，由接线的地方（main）声明，随作答模型一起写进运行记录。"""

    client: object
    answer_role: str
    role_cfg: dict | None = None
    book_retriever: object | None = None
    kb_retriever: object | None = None
    framework_context: object | None = None
    retrieval_roles: tuple[str, ...] = ()
    retrieval_sources: dict | None = None


def _norm_items(hits: list[dict]) -> list[dict]:
    out = []
    for h in hits:
        it = h["item"]
        ev_list = it.get("evidence") or []
        sf = it.get("source_file") or (ev_list[0].get("source_file", "") if ev_list else "")
        ss = it.get("source_span") or (ev_list[0].get("source_span", "") if ev_list else "")
        out.append({
            "n": len(out) + 1,
            "kind": it.get("kind", "chunk"),
            "origin": it.get("origin", "book"),
            "source_file": sf,
            "source_span": ss,
            "text": it.get("text", ""),
            "evidence": ev_list,
        })
    return out


def build_context(cond: str, question: str, deps: Deps) -> tuple[list[dict], dict]:
    if cond == "ClosedBook":
        return [], {"note": "闭卷作答，无资料"}
    if cond in ("BookRAG", "KB", "KB-Enriched"):
        retriever = deps.book_retriever if cond == "BookRAG" else deps.kb_retriever
        if retriever is None:
            raise ValueError(f"条件 {cond} 需要 {'--book-index' if cond == 'BookRAG' else '--kb-index'}")
        res = retriever(question)
        return _norm_items(res["items"]), {"rerank": res.get("rerank")}
    if cond == "BookPlusKB":
        if deps.book_retriever is None or deps.kb_retriever is None:
            raise ValueError("条件 BookPlusKB 需要 --book-index 与 --kb-index")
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
    if cond in ("GraphRAG", "LightRAG"):
        if deps.framework_context is None:
            raise ValueError(
                f"条件 {cond} 需要 {'--graphrag-index-dir' if cond == 'GraphRAG' else '--lightrag-workdir'}"
            )
        text = deps.framework_context(question)
        return [{
            "n": 1,
            "kind": "framework",
            "source_file": "",
            "source_span": "",
            "text": text,
            "evidence": [],
        }], {"note": "框架原生检索上下文，无逐条来源 span（引证口径见 judge_layer）"}
    raise ValueError(f"条件 {cond} 非法（{'/'.join(CONDITIONS)}）")


def _render_context_block(items: list[dict]) -> str:
    if not items:
        return "闭卷作答，无资料。"
    lines = []
    for it in items:
        src = f"（来源：{it['source_file']} {it['source_span']}）" if it.get("source_file") else ""
        ev = ""
        if it.get("evidence"):
            e = it["evidence"][0]
            ev = f"　证据：{e['source_file']} {e['source_span']}"
        lines.append(f"[{it['n']}] {src}{it['text']}{ev}")
    return "【资料】\n" + "\n".join(lines)


def render_prompt(question: str, items: list[dict], condition: str | None = None) -> str:
    if condition == "ClosedBook":
        template = CLOSED_PROMPT_PATH.read_text(encoding="utf-8")
        return template.replace("{QUESTION}", question)
    template = PROMPT_PATH.read_text(encoding="utf-8")
    return (
        template
        .replace("{CONTEXT_BLOCK}", _render_context_block(items))
        .replace("{QUESTION}", question)
    )


def run(questions: list[dict], condition: str, deps: Deps, out_root, run_id: str = "r1") -> Path:
    if condition not in CONDITIONS:
        raise ValueError(f"条件 {condition} 非法（{'/'.join(CONDITIONS)}）")
    out_dir = Path(out_root) / condition / deps.answer_role / run_id
    out_dir.mkdir(parents=True, exist_ok=True)
    active_prompt_path = CLOSED_PROMPT_PATH if condition == "ClosedBook" else PROMPT_PATH

    answer_rows, ctx_lines, cost_rows = [], [], []
    ctx_char_lengths: list[int] = []
    ctx_item_counts: list[int] = []

    for q in questions:
        items, meta = build_context(condition, q["question"], deps)
        ctx_text_len = sum(len(str(it.get("text") or "")) for it in items)
        ctx_char_lengths.append(ctx_text_len)
        ctx_item_counts.append(len(items))

        prompt = render_prompt(q["question"], items, condition=condition)
        with jsonio.Timer() as t:
            answer, usage = deps.client.chat([{"role": "user", "content": prompt}], temperature=0.0)
        answer_rows.append({"question_id": q["question_id"], "condition": condition, "answer": answer})
        ctx_lines.append(
            json.dumps({"question_id": q["question_id"], "items": items, "meta": meta}, ensure_ascii=False)
        )
        cost_rows.append(
            deps.client.cost_row(usage, system=condition, run_id=run_id, stage=condition, seconds=t.seconds)
        )

    with open(out_dir / "answers.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=["question_id", "condition", "answer"])
        w.writeheader()
        w.writerows(answer_rows)
    (out_dir / "contexts.jsonl").write_text("".join(x + "\n" for x in ctx_lines), encoding="utf-8")
    (out_dir / "cost.jsonl").write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in cost_rows), encoding="utf-8"
    )
    n_q = len(questions)
    avg_chars = (sum(ctx_char_lengths) / n_q) if n_q else 0.0
    (out_dir / "run.json").write_text(
        json.dumps(
            {
                "condition": condition,
                "answer_role": deps.answer_role,
                "run_id": run_id,
                "n_questions": n_q,
                "prompt_template": active_prompt_path.name,
                "context_budget": {
                    "avg_items": round(sum(ctx_item_counts) / n_q, 2) if n_q else 0.0,
                    "avg_chars": round(avg_chars, 1),
                    "max_chars": max(ctx_char_lengths) if ctx_char_lengths else 0,
                    "est_avg_tokens": int(round(avg_chars / 3.8)),
                },
                "qa_sha256": hashlib.sha256(
                    json.dumps(questions, ensure_ascii=False, sort_keys=True).encode("utf-8")
                ).hexdigest(),
                "prompt_sha256": hashlib.sha256(active_prompt_path.read_bytes()).hexdigest(),
            },
            ensure_ascii=False, indent=2,
        ),
        encoding="utf-8",
    )
    # 与其他运行器同一份运行记录：这一轮用的是什么模型、哪一版代码、下发了什么采样设置
    common.write_run_meta(
        out_dir, system=condition, run_id=run_id,
        sampling=common.client_sampling(deps.client, deps.role_cfg),
        role=deps.answer_role, role_cfg=deps.role_cfg,
        prompt_paths=[active_prompt_path],
        extra={
            "condition": condition,
            "retrieval_roles": list(deps.retrieval_roles),
            "retrieval_sources": deps.retrieval_sources or {},
        },
    )
    return out_dir


def _npz_retriever(index_path, embed_client, rerank_client, k_embed: int = 20, k_final: int = 5):
    from experiments.expkit.qa import retrieval
    idx = retrieval.VectorIndex.load(index_path)

    def retriever(query):
        return retrieval.retrieve_ranked(query, idx, embed_client, rerank_client, k_embed, k_final)

    return retriever


def main(argv: list[str] | None = None) -> None:
    import argparse

    from experiments.expkit.runtime import embed as embed_mod, llm
    ap = argparse.ArgumentParser(description="E3 问答统一作答层运行器")
    ap.add_argument("--qa", required=True, help="qa.jsonl 路径")
    ap.add_argument("--condition", required=True, choices=CONDITIONS)
    ap.add_argument("--answer-role", required=True, help="models.json 角色名（answer_open|answer_closed）")
    ap.add_argument("--run-id", default="r1")
    ap.add_argument("--out-root", default="experiments/data/runs/qa")
    ap.add_argument("--book-index", help="BookRAG/BookPlusKB 书索引 .npz")
    ap.add_argument("--kb-index", help="KB/BookPlusKB 知识库索引 .npz")
    ap.add_argument("--graphrag-index-dir", help="GraphRAG 索引 output 目录")
    ap.add_argument("--lightrag-workdir", help="LightRAG 工作目录")
    ap.add_argument("--top-k", type=int, default=5, help="BookRAG/KB 重排后保留条目数（默认 5，敏感性分析可设 10/20）")
    ap.add_argument("--limit", type=int, default=None, help="Debug 开关：仅运行前 N 道题")
    ap.add_argument("--question-ids", default=None, help="Debug 开关：逗号分隔仅运行指定 question_id")
    ap.add_argument("--no-cache", action="store_true", help="禁用本地 SQLite 断点续跑缓存")
    ap.add_argument("--require-pinned-snapshot", action="store_true",
                    help="正式作答门禁：要求作答角色与检索侧模型角色的 snapshot_id 已写明版本代号")
    args = ap.parse_args(argv)

    models = llm.load_models("experiments/configs/models.json")

    # 检索侧用到哪些模型角色与索引，由接线的地方在这里登记，随作答模型一起进运行记录。
    retrieval_roles: list[str] = []
    retrieval_sources: dict = {}
    if args.condition in ("BookRAG", "BookPlusKB"):
        if not args.book_index:
            raise SystemExit("条件 BookRAG/BookPlusKB 需要 --book-index")
        retrieval_roles += VECTOR_ROLES
        retrieval_sources["book_index"] = args.book_index
    if args.condition in ("KB", "BookPlusKB", "KB-Enriched"):
        if not args.kb_index:
            raise SystemExit("条件 KB/BookPlusKB/KB-Enriched 需要 --kb-index")
        retrieval_roles += VECTOR_ROLES
        retrieval_sources["kb_index"] = args.kb_index
    if args.condition == "GraphRAG":
        # 上下文构建时给实体描述与查询现算向量，不调模型
        if not args.graphrag_index_dir:
            raise SystemExit("条件 GraphRAG 需要 --graphrag-index-dir")
        retrieval_roles.append("embed_unified")
        retrieval_sources["graphrag_index_dir"] = args.graphrag_index_dir
    if args.condition == "LightRAG":
        # mix 模式检索前有一次模型调用抽关键词，另有一次向量调用
        if not args.lightrag_workdir:
            raise SystemExit("条件 LightRAG 需要 --lightrag-workdir")
        retrieval_roles += [fr.LIGHTRAG_QUERY_ROLE, "embed_unified"]
        retrieval_sources["lightrag_workdir"] = args.lightrag_workdir

    # 与其他运行器同一道模型配置检查：密钥齐、模型不是占位；正式作答另要求写明版本代号
    chat_roles = tuple(dict.fromkeys([args.answer_role] + [r for r in retrieval_roles if r == fr.LIGHTRAG_QUERY_ROLE]))
    common.check_models(models, chat_roles, "E3 问答",
                        require_pinned_snapshot=args.require_pinned_snapshot)
    other_roles = tuple(r for r in dict.fromkeys(retrieval_roles) if r not in chat_roles)
    if other_roles:
        common.check_models(models, other_roles, "E3 问答")

    ns = None if args.no_cache else f"qa:{args.condition}:{args.answer_role}:{args.run_id}:k{args.top_k}"
    client = llm.client_for_role(models, args.answer_role, cache_namespace=ns)
    deps = Deps(
        client=client, answer_role=args.answer_role,
        role_cfg=models["roles"][args.answer_role],
        retrieval_roles=tuple(dict.fromkeys(retrieval_roles)),
        retrieval_sources=retrieval_sources,
    )
    k_embed = max(20, args.top_k * 2)
    if args.condition in ("BookRAG", "BookPlusKB"):
        emb = embed_mod.EmbedClient(models["roles"]["embed_unified"])
        rr = embed_mod.RerankClient(models["roles"]["rerank_unified"])
        deps.book_retriever = _npz_retriever(args.book_index, emb, rr, k_embed=k_embed, k_final=args.top_k)
    if args.condition in ("KB", "BookPlusKB", "KB-Enriched"):
        emb = embed_mod.EmbedClient(models["roles"]["embed_unified"])
        rr = embed_mod.RerankClient(models["roles"]["rerank_unified"])
        deps.kb_retriever = _npz_retriever(args.kb_index, emb, rr, k_embed=k_embed, k_final=args.top_k)
    if args.condition == "GraphRAG":
        deps.framework_context = fr.make_graphrag_context(args.graphrag_index_dir)
    if args.condition == "LightRAG":
        deps.framework_context = fr.make_lightrag_context(args.lightrag_workdir)

    questions = [
        json.loads(x) for x in Path(args.qa).read_text(encoding="utf-8").splitlines() if x.strip()
    ]
    if args.question_ids:
        wanted = {x.strip() for x in args.question_ids.split(",") if x.strip()}
        questions = [q for q in questions if q.get("question_id") in wanted]
    if args.limit is not None and args.limit > 0:
        questions = questions[: args.limit]
    out = run(questions, args.condition, deps, args.out_root, args.run_id)
    print(f"answers written ({len(questions)} questions): {out}")


if __name__ == "__main__":
    main()
