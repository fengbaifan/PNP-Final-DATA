"""QA 题集生成 CLI（全确定性：种子可复现、零 LLM 成本）。

支持双管道（M8/M9/M11 方案 A）：
1. 独立窗口金标主管道（`--gold-dir` + `--windows-dir` + `--chapters 7,15`，彻底脱离被测 `04-knowledge/tables`）：
   - 题面使用原书自然实体名 `canonical_name`（不泄漏 `KB` 特有的 `中文名（English name）` 拼接格式）；
   - 原书证据行号统一映射并核验至第 7、15 章标准全文 `02-sources/02-Markdown/{07_CHP-7,15_CHP-15}.md`；
   - 多跳题优先选取双边来自不同段落的**跨段整合题**（`provenance.cross_segment=true`），正面评测跨段关系整合；
   - 无据题在排除全部金标边/断言及同段共现后，进一步扫描第 7、15 章全文确认零同段/相邻段共现，并标记待人工原书终审。
2. 兼容管道（`--tables`）：保留原表结构生成接口供回溯测试兼容。
"""
from __future__ import annotations

import hashlib
import json
import random
import re
from pathlib import Path

from experiments.expkit.freeze import inputs
from experiments.expkit.qa import qa, retrieval

CONSUMED = ("relations.csv", "ku-manifest.csv", "mentions.csv",
            "entity-candidates.csv")
GOLD_CONSUMED = ("entities.csv", "relations.csv", "statements.csv", "mentions.csv")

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


def _locate_span_in_chapter(
    quote_or_seg_text: str,
    ch_norm_lines: list[str],
    norm_fn,
) -> str | None:
    """在整章 Markdown 的逐行归一化文本中定位引文或窗口段对应的闭区间行号 L<start>-<end>。"""
    q = norm_fn(quote_or_seg_text)
    if not q:
        return None
    # 1) 单行完整包含
    for idx, ln in enumerate(ch_norm_lines):
        if ln and q in ln:
            return f"L{idx + 1}-{idx + 1}"
    # 2) 小滑动窗口（2..25 行）完整包含（覆盖跨行断句引文与整段文本）
    probe_head = q[: min(45, len(q))]
    cand_starts = [idx for idx, ln in enumerate(ch_norm_lines) if ln and probe_head[:20] in ln]
    if not cand_starts:
        # 句首可能跨行折断：退用 20 字符内部锚点搜寻候选行
        mid = q[: min(25, len(q))]
        cand_starts = [
            idx for idx in range(len(ch_norm_lines))
            if mid in " ".join(x for x in ch_norm_lines[idx: min(len(ch_norm_lines), idx + 3)] if x)
        ]
    for st in cand_starts:
        acc = ""
        for ed in range(st, min(len(ch_norm_lines), st + 30)):
            if ch_norm_lines[ed]:
                acc = f"{acc} {ch_norm_lines[ed]}".strip() if acc else ch_norm_lines[ed]
            if q in acc:
                return f"L{st + 1}-{ed + 1}"
    return None


def generate_from_window_gold(
    gold_dir: Path | str,
    windows_dir: Path | str,
    out: Path | str,
    counts: dict,
    seed: int,
    *,
    sources_root: Path | str | None = None,
    chapters: tuple[int, ...] = (7, 15),
) -> list[dict]:
    """M8/M9/M11 方案 A：从独立于被测 KB 的窗口金标与第 7、15 章原文生成 120 题。"""
    from experiments.expkit.analysis import spans
    from experiments.expkit.eval import window_scope

    gp = Path(gold_dir)
    wp = Path(windows_dir)
    sroot = Path(sources_root) if sources_root is not None else inputs.REPO_ROOT
    resolver = spans.make_resolver(sroot)

    ent_rows = list(inputs.read_csv_rows(gp / "entities.csv"))
    rel_rows = list(inputs.read_csv_rows(gp / "relations.csv"))
    stmt_rows = list(inputs.read_csv_rows(gp / "statements.csv")) if (gp / "statements.csv").exists() else []
    mention_rows = list(inputs.read_csv_rows(gp / "mentions.csv")) if (gp / "mentions.csv").exists() else []

    # 加载指定章节全文及逐行/逐段归一化索引（既做行号映射，也做无据题全章零共现核验）
    ch_rel_files: dict[int, str] = {}
    ch_norm_lines: dict[int, list[str]] = {}
    ch_norm_paras: dict[int, list[str]] = {}
    for ch in chapters:
        ch_md = sroot / "02-sources" / "02-Markdown" / f"{ch:02d}_CHP-{ch}.md"
        if ch_md.exists():
            raw = ch_md.read_text(encoding="utf-8-sig")
            ch_rel_files[ch] = f"02-sources/02-Markdown/{ch:02d}_CHP-{ch}.md"
            lines = raw.splitlines()
            ch_norm_lines[ch] = [window_scope._norm_space(ln) for ln in lines]
            ch_norm_paras[ch] = [window_scope._norm_space(ln) for ln in lines if window_scope._norm_space(ln)]

    # 窗口段 -> 标准整章文件行号映射（若单测夹具无整章文件则回退窗口原文件行号）
    seg_to_span: dict[str, tuple[str, str, int]] = {}
    for ch in chapters:
        w_csv = wp / f"windows-ch{ch}.csv"
        if not w_csv.exists():
            continue
        for w in inputs.read_csv_rows(w_csv):
            sid = w["segment_id"]
            mapped_span = None
            if ch in ch_norm_lines:
                mapped_span = _locate_span_in_chapter(
                    w.get("text", ""), ch_norm_lines[ch], window_scope._norm_space
                )
            if mapped_span and resolver(ch_rel_files[ch], mapped_span) is not None:
                seg_to_span[sid] = (ch_rel_files[ch], mapped_span, ch)
            else:
                seg_to_span[sid] = (w["source_file"], f"L{w['line_start']}-{w['line_end']}", ch)

    # 精确引文级行号索引：(subj, pred, obj) -> 整章精确句跨度
    stmt_quote_by_triple: dict[tuple[str, str, str], tuple[str, str]] = {}
    all_linked_pairs: set[tuple[str, str]] = set()
    for st in stmt_rows:
        sg = str(st.get("subj_gold_id") or "").strip()
        og = str(st.get("obj_gold_id") or "").strip()
        if sg and og:
            all_linked_pairs.add((sg, og))
            all_linked_pairs.add((og, sg))
        seg_id = str(st.get("segment_id") or "").strip()
        quote = str(st.get("evidence_quote") or "").strip()
        if sg and og and quote and seg_id in seg_to_span:
            _, _, ch = seg_to_span[seg_id]
            if ch in ch_norm_lines:
                q_span = _locate_span_in_chapter(quote, ch_norm_lines[ch], window_scope._norm_space)
                if q_span and resolver(ch_rel_files[ch], q_span) is not None:
                    stmt_quote_by_triple.setdefault((sg, str(st.get("pred") or ""), og), (ch_rel_files[ch], q_span))

    # 构造自然显示名（禁用中文+英文括号拼接，消除对 KB 的词汇偏袒）与别名表
    names: dict[str, tuple[str, str]] = {}
    ent_types: dict[str, str] = {}
    extra_aliases: dict[str, list[str]] = {}
    specific_ids: set[str] = set()
    ent_segs: dict[str, set[str]] = {}
    def _is_all_caps_heading(s: str) -> bool:
        return len(s) >= 5 and s.isupper() and any(c.isalpha() for c in s)

    for e in ent_rows:
        gid = e["gold_id"]
        cname = " ".join(str(e.get("canonical_name") or e.get("name") or gid).split()).strip()
        raw_als = [
            " ".join(x.split()).strip()
            for x in str(e.get("aliases_in_window") or "").split(";")
            if " ".join(x.split()).strip()
        ]
        # 若默认规范名是全大写章节小标题（如 ANGELO QUERINI），优先提升窗口内正常大小写形式为主名
        if _is_all_caps_heading(cname):
            mixed = [a for a in raw_als if not _is_all_caps_heading(a)]
            if mixed:
                cname = max(mixed, key=lambda x: (len(x.split()), len(x)))
        names[gid] = (cname, "")
        ent_types[gid] = str(e.get("type") or "").strip().lower()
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
        if is_specific_named_entity(cname, e.get("type", "")):
            specific_ids.add(gid)
        segs = {x.strip() for x in str(e.get("segment_ids") or "").split(";") if x.strip()}
        if segs:
            ent_segs[gid] = segs

    for m in mention_rows:
        gid = str(m.get("gold_id") or "").strip()
        sid = str(m.get("segment_id") or "").strip()
        if gid and sid:
            ent_segs.setdefault(gid, set()).add(sid)

    # 将窗口金标关系适配为 qa 生成器统一行格式（过滤含局部泛称端点的关系以确保题面自足）
    adapted_rels: list[dict] = []
    for r in rel_rows:
        s_id, o_id = r["subj"], r["obj"]
        all_linked_pairs.add((s_id, o_id))
        all_linked_pairs.add((o_id, s_id))
        if s_id not in specific_ids or o_id not in specific_ids:
            continue
        r_segs = [x.strip() for x in str(r.get("segment_ids") or "").split(";") if x.strip()]
        chosen_sf, chosen_ss = "", ""
        hit_q = stmt_quote_by_triple.get((s_id, r["pred"], o_id))
        if hit_q is not None:
            chosen_sf, chosen_ss = hit_q
        else:
            for seg_id in r_segs:
                if seg_id in seg_to_span:
                    chosen_sf, chosen_ss, _ = seg_to_span[seg_id]
                    break
        if not chosen_sf or not chosen_ss:
            continue
        adapted_rels.append({
            "relation_id": r["id"],
            "subject_ku_id": s_id,
            "object_ku_id": o_id,
            "predicate": r["pred"],
            "time": str(r.get("time") or "").strip(),
            "role": str(r.get("role") or "").strip(),
            "scope": str(r.get("scope") or "").strip(),
            "polarity": str(r.get("polarity") or "affirmed").strip(),
            "modality": str(r.get("modality") or "stated").strip(),
            "attribution": str(r.get("attribution") or "").strip(),
            "origin": "book",
            "status": "formal",
            "source_id": ";".join(r_segs),
            "segment_ids": ";".join(r_segs),
            "source_file": chosen_sf,
            "source_span": chosen_ss,
            "source_origin_tag": "window_gold_ch7_15",
        })

    rows: list[dict] = []
    rows += qa.gen_single_hop(
        adapted_rels, names, counts.get("single", 0), seed,
        resolver=resolver, extra_aliases=extra_aliases,
    )
    rows += qa.gen_multi_hop(
        adapted_rels, names, counts.get("multi", 0), seed,
        resolver=resolver, extra_aliases=extra_aliases, cross_segment_first=True,
    )
    rows += qa.gen_qualifier(
        adapted_rels, names, counts.get("qualifier", 0), seed, resolver=resolver,
    )

    # M9 无据题生成：特指专名实体对 ∧ 无金标关系/断言 ∧ 无同段共现 ∧ 在第7、15章全文无同段或相邻段共现
    n_unsup = counts.get("unsupported", 0)
    if n_unsup > 0:
        cand_ids = sorted(gid for gid in specific_ids if ent_segs.get(gid))
        # 预计算每个实体在第 7、15 章全文出现的段落序号集合（词边界归一化匹配全部别名）
        para_hits: dict[str, set[tuple[int, int]]] = {}
        for gid in cand_ids:
            all_nms = [window_scope._norm_space(x) for x in [names[gid][0]] + extra_aliases.get(gid, [])]
            all_nms = [x for x in all_nms if len(x) >= 3]
            hits: set[tuple[int, int]] = set()
            for ch, paras in ch_norm_paras.items():
                for p_idx, p_txt in enumerate(paras):
                    if window_scope._appears_in_window(all_nms, p_txt):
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
            "non_specific_or_unmapped_relations_skipped": len(rel_rows) - len(adapted_rels),
            "generic_entities_filtered": len(ent_rows) - len(specific_ids),
        },
        "gold_sha256": {name: _sha256(gp / name) for name in GOLD_CONSUMED if (gp / name).exists()},
    }
    out_path.with_name("qa.meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return rows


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

    ap = argparse.ArgumentParser(
        description="QA 题集生成（默认推荐 --gold-dir 独立窗口金标第 7+15 章管道；保留 --tables 兼容）"
    )
    src_grp = ap.add_mutually_exclusive_group(required=True)
    src_grp.add_argument("--gold-dir", default=None,
                         help="独立于被测 KB 的窗口金标目录（如 experiments/data/gold/adjudicated 或 adapted-synth-draft）")
    src_grp.add_argument("--tables", default=None, help="兼容模式：04-knowledge/tables 目录")
    ap.add_argument("--windows-dir", default="experiments/data/drafting/windows",
                    help="--gold-dir 模式下配对的原文窗口目录")
    ap.add_argument("--chapters", default="7,15", help="--gold-dir 模式下的章节范围（默认 7,15）")
    ap.add_argument("--out", required=True, help="输出 qa.jsonl 路径")
    ap.add_argument("--sources-root", default=str(inputs.REPO_ROOT),
                    help="原书 Markdown 解析根目录（核验每条证据行号真实存在）")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--n-single", type=int, default=50)
    ap.add_argument("--n-multi", type=int, default=35)
    ap.add_argument("--n-qualifier", type=int, default=15)
    ap.add_argument("--n-unsupported", type=int, default=20)
    args = ap.parse_args(argv)
    counts = {"single": args.n_single, "multi": args.n_multi,
              "qualifier": args.n_qualifier, "unsupported": args.n_unsupported}
    if args.gold_dir:
        chs = tuple(sorted(retrieval.parse_chapters_arg(args.chapters) or (7, 15)))
        rows = generate_from_window_gold(
            gold_dir=args.gold_dir,
            windows_dir=args.windows_dir,
            out=args.out,
            counts=counts,
            seed=args.seed,
            sources_root=args.sources_root,
            chapters=chs,
        )
    else:
        rows = generate(tables=args.tables, out=args.out, seed=args.seed,
                        sources_root=args.sources_root, counts=counts)
    print(f"questions written: {len(rows)} -> {args.out}")


if __name__ == "__main__":
    main()
