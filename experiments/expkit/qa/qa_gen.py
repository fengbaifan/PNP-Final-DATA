"""QA 题集生成 CLI（全确定性：种子可复现、零 LLM 成本）。

唯一权威管道（独立于被测 `04-knowledge/tables`）：
从一个金标目录（`--gold-dir`，两张 JSONL）与它覆盖的页块（`--windows-dir`，`--chapters 7,15`）生成 120 道题：
- 题面使用原书自然实体名：金标实体的 `name` 与各处提及的写法，不泄漏 KB 特有的 `中文名（English name）` 拼接格式；
- 有据题的证据行号由断言证据在页块内的偏移经窗口表换算成原书行号（`experiments.expkit.text_windows.line_numbers`）；
- 多跳题优先选取双边来自不同段落的跨段整合题（`provenance.cross_segment=true`）；
- 无据题在排除全部金标关系/断言及同段共现后，进一步扫描第 7、15 章全文确认零同段/相邻段共现，并标记待人工原书终审。
"""
from __future__ import annotations

import hashlib
import json
import random
import re
from pathlib import Path

from experiments.expkit import inputs
from experiments.expkit.gold import PREDICATES_CONFIG, Gold, load_gold
from experiments.expkit.match import predicates
from experiments.expkit.match.predicates import load_vocabulary
from experiments.expkit.qa import qa, retrieval
from experiments.expkit.text_windows import DEFAULT_WINDOWS_DIR, line_numbers, load_pages

#: 出题读的金标文件；`qa.meta.json` 记它们的哈希
GOLD_CONSUMED = ("entities.jsonl", "statements.jsonl")
#: 实体的别名取自各处提及的写法；短于这个长度的提法不作别名，免得一个词尾在答案里乱命中
MIN_ALIAS_CHARS = 3

_DEICTIC_PREFIX_RE = re.compile(
    r"^(?:his|her|their|its|my|our|this|these|those|some|many|several|other|another|"
    r"two|three|four|five|an|a)\b",
    flags=re.IGNORECASE,
)
_GENERIC_SINGLE_NOUNS = frozenset({
    "letter", "letters", "academy", "church", "palace", "king", "queen", "pope",
    "duke", "cardinal", "prince", "emperor", "gallery", "collection", "museum",
    "casts", "cast", "statues", "statue", "paintings", "painting", "pictures",
    "picture", "portraits", "portrait", "frescoes", "fresco", "canvases", "canvas",
    "sculptures", "sculpture", "drawings", "drawing", "engravings", "altarpiece",
    "tomb", "ceiling", "chapel", "monastery", "convent", "villa", "house",
    "contemporaries", "patrons", "painters", "artists", "venetians", "englishmen",
})


def _sha256(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def is_specific_named_entity(name: str, etype: str = "") -> bool:
    """过滤依赖局部指代（如 his family palace / Letter / casts）的泛称，确保脱离段落上下文仍指代唯一。"""
    nm = str(name or "").strip()
    if len(nm) < 3:
        return False
    if _DEICTIC_PREFIX_RE.match(nm):
        return False
    low = nm.casefold()
    if low in _GENERIC_SINGLE_NOUNS:
        return False
    if low.startswith("the ") and low[4:].strip() in _GENERIC_SINGLE_NOUNS:
        return False
    # 至少含一个大写专名首字母或中文字符（排除全小写泛称如 bronze horses / easel pictures）
    has_cap_or_cjk = any(ch.isupper() or ("\u4e00" <= ch <= "\u9fff") for ch in nm)
    return has_cap_or_cjk


def relation_rows_from_gold(gold: Gold, pages: dict | None = None) -> list[dict]:
    """金标里谓词在词表中的关系断言，改写成出题器用的关系行；题集检查核对单跳题的答案时也用它。

    一条断言一行，编号就是断言编号（题的 `provenance.kb_refs` 记它）。限定取自 `qualifiers`，是否对称查谓词表。
    给了 `pages`（窗口表里的页块）时，证据的原书文件与行号跨度由断言证据在页块内的偏移换算。
    谓词在词表外的关系断言没有题面模板，不出题，这里也就没有它的行。
    """
    vocabulary = load_vocabulary()
    symmetric = predicates.symmetric_predicates(PREDICATES_CONFIG)
    rows: list[dict] = []
    for statement in gold.statements:
        if statement["kind"] != "relation" or statement["predicate"] not in vocabulary:
            continue
        source_file = source_span = ""
        if pages is not None:
            page = pages.get(statement["id"].split(":")[0])
            if page is None:
                raise ValueError(f"金标断言 {statement['id']} 所在的页块不在窗口表里")
            first, last = line_numbers(page, statement["evidence"]["start"], statement["evidence"]["end"])
            source_file, source_span = page["source_file"], f"L{first}-{last}"
        qualifiers = statement["qualifiers"]
        rows.append({
            "relation_id": statement["id"],
            "subject_ku_id": statement["subject"],
            "object_ku_id": statement["object"],
            "predicate": statement["predicate"],
            "time": str(qualifiers.get("time") or ""),
            "role": str(qualifiers.get("role") or ""),
            "scope": str(qualifiers.get("scope") or ""),
            "polarity": str(qualifiers.get("polarity") or "affirmed").strip().lower(),
            "modality": str(qualifiers.get("modality") or "stated"),
            "attribution": str(qualifiers.get("attribution") or ""),
            "symmetric": statement["predicate"] in symmetric,
            "origin": "book",
            "status": "formal",
            "source_id": statement["segment_id"],
            "segment_ids": statement["segment_id"],
            "source_file": source_file,
            "source_span": source_span,
            "source_origin_tag": "window_gold_ch7_15",
        })
    return rows


def generate_from_gold(
    gold_dir: Path | str,
    windows_dir: Path | str,
    out: Path | str,
    counts: dict,
    seed: int,
    *,
    sources_root: Path | str | None = None,
    chapters: tuple[int, ...] = (7, 15),
) -> list[dict]:
    """M8/M9/M11 方案 A：从一个独立于被测知识库的金标目录与第 7、15 章原文生成 120 题。

    `sources_root`（原书 Markdown 的根目录）只用来给无据题查两章全文里的邻近共现；有据题的证据行号取自窗口表。
    """
    from experiments.expkit.eval import window_scope

    gp, wp = Path(gold_dir), Path(windows_dir)
    sroot = Path(sources_root) if sources_root is not None else inputs.REPO_ROOT
    gold = load_gold(gp)
    pages = load_pages(wp)
    missing = sorted(set(gold.pages()) - set(pages))
    if missing:
        raise ValueError(f"金标覆盖的页块不在窗口表里：{', '.join(missing[:5])}（共 {len(missing)} 页）")
    rel_rows = relation_rows_from_gold(gold, pages)

    # 指定章节的全文（逐行归一化）：给无据题查两章全文里有没有同段或相邻段共现
    ch_norm_paras: dict[int, list[str]] = {}
    for ch in chapters:
        ch_md = sroot / "02-sources" / "02-Markdown" / f"{ch:02d}_CHP-{ch}.md"
        if ch_md.exists():
            lines = ch_md.read_text(encoding="utf-8-sig").splitlines()
            ch_norm_paras[ch] = [norm for norm in map(window_scope.norm_text, lines) if norm]

    # 构造自然显示名（禁用中文+英文括号拼接，消除对 KB 的词汇偏袒）与别名表
    names: dict[str, tuple[str, str]] = {}
    ent_types: dict[str, str] = {}
    extra_aliases: dict[str, list[str]] = {}
    specific_ids: set[str] = set()
    ent_segs: dict[str, set[str]] = {}

    def _is_all_caps_heading(s: str) -> bool:
        return len(s) >= 5 and s.isupper() and any(c.isalpha() for c in s)

    for e in gold.entities:
        gid = e["id"]
        cname = " ".join(str(e["name"] or gid).split()).strip()
        raw_als = [
            alias for alias in dict.fromkeys(" ".join(m["text"].split()).strip() for m in e["mentions"])
            if len(alias) >= MIN_ALIAS_CHARS
        ]
        # 若默认规范名是全大写章节小标题（如 ANGELO QUERINI），优先提升窗口内正常大小写形式为主名
        if _is_all_caps_heading(cname):
            mixed = [a for a in raw_als if not _is_all_caps_heading(a)]
            if mixed:
                cname = max(mixed, key=lambda x: (len(x.split()), len(x)))
        names[gid] = (cname, "")
        ent_types[gid] = str(e["type"] or "").strip().lower()
        als: list[str] = []
        if cname.lower().startswith("the ") and len(cname) > 7:
            bare_c = cname[4:].strip()
            if bare_c and bare_c not in als and bare_c != cname:
                als.append(bare_c)
        for a in raw_als:
            if _is_all_caps_heading(a) and a.casefold() == cname.casefold():
                continue
            if _is_all_caps_heading(a) and any(
                not _is_all_caps_heading(other) and other.casefold() in a.casefold()
                for other in [cname, *raw_als]
            ):
                continue
            # 过滤纯所有格词尾变体作主答案别名干扰，但保留真实异名
            if a and a not in als and a != cname:
                als.append(a)
                if a.endswith(("’s", "'s")) and len(a) > 4:
                    stem = a[:-2].strip()
                    if stem and stem not in als and stem != cname and not _is_all_caps_heading(stem):
                        als.append(stem)
                if a.lower().startswith("the ") and len(a) > 7:
                    bare_a = a[4:].strip()
                    if bare_a and bare_a not in als and bare_a != cname:
                        als.append(bare_a)
        extra_aliases[gid] = als
        if is_specific_named_entity(cname, e["type"]):
            specific_ids.add(gid)
        ent_segs[gid] = ({pages[p]["segment_id"] for p in e["pages"]}
                         | {m["segment_id"] for m in e["mentions"]})

    # 只留两端都是特指专名的关系（题面自足）；金标里有断言连着的实体对不拿去出无据题
    adapted_rels = [r for r in rel_rows if r["subject_ku_id"] in specific_ids and r["object_ku_id"] in specific_ids]
    linked = {(s["subject"], s["object"]) for s in gold.statements if s["kind"] == "relation"}
    all_linked_pairs: set[tuple[str, str]] = linked | {(o, s) for s, o in linked}

    rows: list[dict] = []
    rows += qa.gen_single_hop(
        adapted_rels, names, counts.get("single", 0), seed, extra_aliases=extra_aliases,
    )
    rows += qa.gen_multi_hop(
        adapted_rels, names, counts.get("multi", 0), seed, extra_aliases=extra_aliases,
    )
    rows += qa.gen_qualifier(
        adapted_rels, names, counts.get("qualifier", 0), seed,
    )

    # M9 无据题生成：特指专名实体对 ∧ 无金标关系/断言 ∧ 无同段共现 ∧ 在第7、15章全文无同段或相邻段共现
    n_unsup = counts.get("unsupported", 0)
    if n_unsup > 0:
        cand_ids = sorted(gid for gid in specific_ids if ent_segs.get(gid))
        # 预计算每个实体在第 7、15 章全文出现的段落序号集合（词边界归一化匹配全部别名）
        para_hits: dict[str, set[tuple[int, int]]] = {}
        for gid in cand_ids:
            all_nms = [window_scope.norm_text(x) for x in [names[gid][0]] + extra_aliases.get(gid, [])]
            all_nms = [x for x in all_nms if len(x) >= 3]
            hits: set[tuple[int, int]] = set()
            for ch, paras in ch_norm_paras.items():
                for p_idx, p_txt in enumerate(paras):
                    if window_scope.appears_in_text(all_nms, p_txt):
                        hits.add((ch, p_idx))
            para_hits[gid] = hits

        def _cooccurs_in_chapters(ga: str, gb: str) -> bool:
            ha, hb = para_hits.get(ga, set()), para_hits.get(gb, set())
            for ch_a, pa in ha:
                for ch_b, pb in hb:
                    if ch_a == ch_b and abs(pa - pb) <= 2:
                        return True
            return False

        agent_types = {"person", "family", "institution", ""}
        cross_ch_pairs: list[tuple[str, str]] = []
        same_ch_distant_pairs: list[tuple[str, str]] = []
        for i in range(len(cand_ids)):
            for j in range(i + 1, len(cand_ids)):
                a, b = cand_ids[i], cand_ids[j]
                ta, tb = ent_types.get(a, ""), ent_types.get(b, "")
                if ta not in agent_types and tb not in agent_types:
                    continue
                if (a, b) in all_linked_pairs:
                    continue
                if ent_segs.get(a, set()) & ent_segs.get(b, set()):
                    continue
                if _cooccurs_in_chapters(a, b):
                    continue
                chs_a = {ch for ch, _ in para_hits.get(a, set())}
                chs_b = {ch for ch, _ in para_hits.get(b, set())}
                if chs_a and chs_b and chs_a.isdisjoint(chs_b):
                    cross_ch_pairs.append((a, b))
                else:
                    same_ch_distant_pairs.append((a, b))

        rng = random.Random(seed)
        rng.shuffle(cross_ch_pairs)
        rng.shuffle(same_ch_distant_pairs)
        chosen_unsup = (cross_ch_pairs + same_ch_distant_pairs)[:n_unsup]
        for idx, (a, b) in enumerate(chosen_unsup):
            ta, tb = ent_types.get(a, ""), ent_types.get(b, "")
            both_agents = (ta in ("person", "family", "institution")) and (tb in ("person", "family", "institution"))
            rel_phrase = "有何交往或直接关系" if both_agents else "有何直接关联或史实联系"
            q_txt = f"书中记载 {names[a][0]} 与 {names[b][0]} 之间{rel_phrase}？"
            prov = {
                "generator": "unsupported",
                "seed": seed,
                "source_pipeline": "window_gold_ch7_15",
                "kb_refs": [],
                "pair": [a, b],
                "subj_type": ent_types.get(a, ""),
                "obj_type": ent_types.get(b, ""),
                "check": "no_gold_edge_or_stmt+no_shared_or_nearby_paragraph_in_ch7_15",
                "human_book_verified": False,
            }
            if len(chosen_unsup) < n_unsup:
                prov["shortfall"] = n_unsup - len(chosen_unsup)
            rows.append({
                "question_id": f"q-unsupported-{idx + 1:03d}",
                "qtype": "unsupported",
                "question": q_txt,
                "gold_answer": "书内无据",
                "gold_aliases": [],
                "gold_evidence": [],
                "qualifiers_expected": [],
                "provenance": prov,
            })

    problems = qa.validate_qa(rows)
    if problems:
        raise ValueError(f"生成的题集未过校验：{problems}")

    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")

    gen_counts = {t: sum(1 for r in rows if r["qtype"] == t)
                  for t in ("single", "multi", "qualifier", "unsupported")}
    cross_seg_multi = sum(
        1 for r in rows if r["qtype"] == "multi" and r.get("provenance", {}).get("cross_segment")
    )
    relation_statements = sum(1 for s in gold.statements if s["kind"] == "relation")
    meta = {
        "pipeline": "independent_window_gold_ch7_15",
        "chapters": list(chapters),
        "gold_dir": gp.as_posix(),
        "windows_dir": wp.as_posix(),
        "counts": counts,
        "seed": seed,
        "generated": gen_counts,
        "multi_cross_segment_count": cross_seg_multi,
        "origin_policy": "independent_window_gold_ch7_15__natural_names__raw_chapter_verified_unsupported",
        "shortfall": {t: counts.get(t, 0) - gen_counts[t] for t in gen_counts},
        "skips": {
            # 没出题的关系断言：谓词在词表外的、有一端是泛称的、原文否定的
            "relation_statements_without_a_question": relation_statements - sum(
                1 for r in adapted_rels if r["polarity"] != "negated"),
            "generic_entities_filtered": len(gold.entities) - len(specific_ids),
        },
        "gold_sha256": {name: _sha256(gp / name) for name in GOLD_CONSUMED},
    }
    out_path.with_name("qa.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return rows


def main(argv: list[str] | None = None) -> None:
    import argparse

    ap = argparse.ArgumentParser(
        description="QA 题集生成（基于独立于被测知识库的金标目录与第 7、15 章原文，零依赖 04-knowledge/tables）"
    )
    ap.add_argument("--gold-dir", required=True,
                    help="金标目录（如 experiments/data/gold/adjudicated；空跑用 experiments/data/drafting/synth-draft）")
    ap.add_argument("--windows-dir", default=DEFAULT_WINDOWS_DIR,
                    help="金标覆盖的页块所在的窗口目录")
    ap.add_argument("--chapters", default="7,15", help="章节范围（默认 7,15）")
    ap.add_argument("--out", required=True, help="输出 qa.jsonl 路径")
    ap.add_argument("--sources-root", default=str(inputs.REPO_ROOT),
                    help="原书 Markdown 解析根目录（无据题查两章全文的邻近共现）")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--n-single", type=int, default=50)
    ap.add_argument("--n-multi", type=int, default=35)
    ap.add_argument("--n-qualifier", type=int, default=15)
    ap.add_argument("--n-unsupported", type=int, default=20)
    args = ap.parse_args(argv)
    counts = {"single": args.n_single, "multi": args.n_multi,
              "qualifier": args.n_qualifier, "unsupported": args.n_unsupported}
    chs = tuple(sorted(retrieval.parse_chapters_arg(args.chapters) or (7, 15)))
    rows = generate_from_gold(
        gold_dir=args.gold_dir,
        windows_dir=args.windows_dir,
        out=args.out,
        counts=counts,
        seed=args.seed,
        sources_root=args.sources_root,
        chapters=chs,
    )
    print(f"questions written: {len(rows)} -> {args.out}")


if __name__ == "__main__":
    main()
