"""QA 题集生成 CLI（全确定性：种子可复现、零 LLM 成本）。

正式题集锚定 exp-v1.0 快照一次生成；本 CLI 的干跑产物只写 .work
（不入库、不进 data/gold/）。KU→candidate 映射按 canonical_name 精确匹配，
歧义（同名多候选）与缺失保守跳过并在 meta 记数，无 fallback 猜测。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from experiments.expkit.freeze import inputs
from experiments.expkit.qa import qa
CONSUMED = ("relations.csv", "ku-manifest.csv", "mentions.csv",
            "entity-candidates.csv")


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def build_ku_candidate_map(manifest_rows: list[dict],
                           cand_rows: list[dict]) -> tuple[dict, int, int]:
    """canonical_name 精确匹配且唯一 → {ku_id: candidate_id}。

    返回 (mapping, 歧义跳过数, 无匹配跳过数)。
    """
    by_name: dict[str, list[str]] = {}
    for c in cand_rows:
        by_name.setdefault(c["canonical_name"], []).append(c["candidate_id"])
    mapping: dict[str, str] = {}
    ambig = missing = 0
    for k in manifest_rows:
        cands = by_name.get(k["canonical_name"], [])
        if len(cands) == 1:
            mapping[k["ku_id"]] = cands[0]
        elif len(cands) > 1:
            ambig += 1
        else:
            missing += 1
    return mapping, ambig, missing


def generate(tables, out, counts: dict, seed: int,
             sources_root: Path | str | None = None) -> list[dict]:
    from experiments.expkit.analysis import spans
    tp = Path(tables)
    rels = list(inputs.read_csv_rows(tp / "relations.csv"))
    names = {r["ku_id"]: (r["canonical_name"], r["name_en"])
             for r in inputs.read_csv_rows(tp / "ku-manifest.csv")}
    mentions = (list(inputs.read_csv_rows(tp / "mentions.csv"))
                if (tp / "mentions.csv").exists() else [])
    cand_rows = (list(inputs.read_csv_rows(tp / "entity-candidates.csv"))
                 if (tp / "entity-candidates.csv").exists() else [])
    manifest_rows = list(inputs.read_csv_rows(tp / "ku-manifest.csv"))
    mapping, ambig, unmatched = build_ku_candidate_map(manifest_rows, cand_rows)
    resolver = spans.make_resolver(Path(sources_root)) if sources_root is not None else None

    rows: list[dict] = []
    rows += qa.gen_single_hop(rels, names, counts.get("single", 0), seed, resolver=resolver)
    rows += qa.gen_multi_hop(rels, names, counts.get("multi", 0), seed, resolver=resolver)
    rows += qa.gen_qualifier(rels, names, counts.get("qualifier", 0), seed, resolver=resolver)
    # unsupported 保持对全表（book ∪ external，任意 status）无边且无同段共现的最严筛选
    rows += qa.gen_unsupported(rels, mentions, mapping, names,
                               counts.get("unsupported", 0), seed)

    problems = qa.validate_qa(rows)
    if problems:
        raise ValueError(f"生成的题集未过校验：{problems}")

    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n"
                           for r in rows), encoding="utf-8")
    gen_counts = {t: sum(1 for r in rows if r["qtype"] == t)
                  for t in ("single", "multi", "qualifier", "unsupported")}
    ext_skipped = sum(
        1 for r in rels
        if r.get("status") == "formal" and str(r.get("origin") or "").strip().lower() != "book"
    )
    meta = {
        "counts": counts, "seed": seed, "generated": gen_counts,
        "origin_policy": "book_only_for_answerable__all_origins_excluded_for_unsupported",
        "shortfall": {t: counts.get(t, 0) - gen_counts[t] for t in gen_counts},
        "skips": {"ku_candidate_ambiguous": ambig,
                  "ku_candidate_unmatched": unmatched,
                  "formal_non_book_excluded": ext_skipped},
        "tables_sha256": {name: _sha256(tp / name) for name in CONSUMED
                          if (tp / name).exists()},
    }
    out.with_name("qa.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return rows


def main(argv: list[str] | None = None) -> None:
    import argparse

    ap = argparse.ArgumentParser(description="QA 题集生成（确定性、纯书内可定位口径，默认配额同 spec）")
    ap.add_argument("--tables", required=True, help="04-knowledge/tables 目录")
    ap.add_argument("--out", required=True, help="输出 qa.jsonl 路径")
    ap.add_argument("--sources-root", default=str(inputs.REPO_ROOT),
                    help="原书 Markdown 解析根目录（核验每条证据行号真实存在）")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--n-single", type=int, default=50)
    ap.add_argument("--n-multi", type=int, default=35)
    ap.add_argument("--n-qualifier", type=int, default=15)
    ap.add_argument("--n-unsupported", type=int, default=20)
    args = ap.parse_args(argv)
    rows = generate(tables=args.tables, out=args.out, seed=args.seed,
                    sources_root=args.sources_root,
                    counts={"single": args.n_single, "multi": args.n_multi,
                            "qualifier": args.n_qualifier,
                            "unsupported": args.n_unsupported})
    print(f"questions written: {len(rows)} -> {args.out}")


if __name__ == "__main__":
    main()
