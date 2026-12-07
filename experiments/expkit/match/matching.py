"""E1 评分前的实体匹配：三级漏斗与一对一裁决。

`match_entities_funnel` 把系统实体配到抽取金标实体上，分三级依次收窄：Tier 1 按同段字符跨度重叠或
唯一的名称、别名直接锁定；Tier 2 按字形和词项（可选再加向量相似度）为每个未锁定的金标实体召回
排名前几的候选；Tier 3 把候选连同实体描述和相邻的边交给模型消歧。
`adjudicate_match_pairs` 对候选做一对一竞争裁决并分流歧义：哪一对保留进主表、哪一对进歧义队列、
哪一对可以预先确认。确认与落盘由 `cli_match` 负责。
"""
from __future__ import annotations

import math
import re
import unicodedata
from pathlib import Path

from experiments.expkit.runtime import jsonio
_PROMPT_PATH = (Path(__file__).resolve().parents[2] / "configs" / "prompts"
                / "matching.md")

_MATCH_TYPES = ("exact", "partial")


def _entity_name(row: dict, fallback: str = "") -> str:
    return str(row.get("name") or fallback)


def _alias_list(*sources) -> list[str]:
    """别名清单：列表原样收，字符串按分号拆。"""
    out: list[str] = []
    for src in sources:
        items = src if isinstance(src, (list, tuple)) else str(src or "").replace("|", ";").split(";")
        out.extend(str(x).strip() for x in items if str(x).strip())
    return out


def adjudicate_match_pairs(
    pairs: list[dict],
    threshold: float = 0.8,
    *,
    auto_confirm: bool = False,
    system: str = "",
    run_id: str = "",
) -> tuple[list[dict], list[dict]]:
    """对单轮候选配对执行一对一竞争裁决与歧义分流，返回 (主表行, 歧义队列行)。

    - 多配对裁决：任一侧多配对时该侧 confidence 最高者保留（并列取首见），落败对
      记 multi_match 入歧义队列；金标侧先裁、系统侧在后（先出局者不再参与另一侧竞争）。
    - confirmed 口径：默认 auto_confirm=False（Stage2 正式审定：主表 confirmed 全空留人工）；
      auto_confirm=True（Stage1-Dryrun 空跑 / 确定性锚点预置）：非歧义保留对
      （confidence >= threshold）预置 confirmed='true'，低置信保留对（confidence < threshold）
      保持 confirmed='' 并同步进入歧义队列（low_confidence）。
    """
    pool: list[dict] = []
    for p in pairs:
        q = dict(p)
        try:
            q["confidence"] = float(q.get("confidence"))
        except (TypeError, ValueError):
            q["confidence"] = 0.0
        pool.append(q)

    losers: set[int] = set()
    for key in ("gold_id", "sys_id"):
        groups: dict[str, list[int]] = {}
        for i, p in enumerate(pool):
            if i not in losers:
                groups.setdefault(str(p.get(key, "")), []).append(i)
        for idxs in groups.values():
            if len(idxs) > 1:
                # max 取首见最大值：分组按下标升序，并列时首见即胜出
                best = max(idxs, key=lambda i: pool[i]["confidence"])
                losers.update(i for i in idxs if i != best)

    scoped = bool(system or run_id)
    rows: list[dict] = []
    for i, p in enumerate(pool):
        if i in losers:
            continue
        is_confirmed = "true" if (auto_confirm and p["confidence"] >= threshold) else ""
        row: dict = {}
        if scoped:
            row["system"] = system
            row["run_id"] = run_id
        row.update({
            "gold_id": p["gold_id"],
            "sys_id": p["sys_id"],
            "match_type": p["match_type"],
        })
        if scoped:
            row["tier"] = str(p.get("tier") or "")
        row["confirmed"] = is_confirmed
        row["reason"] = p["reason"]
        rows.append(row)

    queue: list[dict] = []
    for i, p in enumerate(pool):
        if i in losers:
            code = "multi_match"
        elif p["confidence"] < threshold:
            code = "low_confidence"
        else:
            continue
        qrow: dict = {}
        if scoped:
            qrow["system"] = system
            qrow["run_id"] = run_id
        qrow.update({
            "gold_id": p["gold_id"],
            "sys_id": p["sys_id"],
            "match_type": p["match_type"],
        })
        if scoped:
            qrow["tier"] = str(p.get("tier") or "")
        qrow.update({
            "confidence": p["confidence"],
            "reason": p["reason"],
            "reason_code": code,
        })
        queue.append(qrow)

    return rows, queue


_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)


def _norm_surface(s: str) -> str:
    txt = unicodedata.normalize("NFKC", str(s or "")).casefold()
    txt = _PUNCT_RE.sub(" ", txt)
    return " ".join(txt.split())


def _char_ngrams(s: str, n: int = 3) -> set[str]:
    padded = f"  {s}  "
    if len(padded) < n:
        return {padded} if padded.strip() else set()
    return {padded[i:i + n] for i in range(len(padded) - n + 1)}


def _tokens(s: str) -> set[str]:
    return {t for t in s.split() if len(t) >= 2}


def _span_iou(a0: int, a1: int, b0: int, b1: int) -> float:
    inter = max(0, min(a1, b1) - max(a0, b0))
    if inter <= 0:
        return 0.0
    union = max(a1, b1) - min(a0, b0)
    return inter / union if union > 0 else 0.0


def _collect_surfaces(
    eid: str,
    base_row: dict,
    meta_row: dict | None = None,
    mentions: list[dict] | None = None,
) -> set[str]:
    """一个实体的各种写法（规范化之后）：名称、中文名、别名、各处提及的文字。

    对照侧（抽取金标的实体，或 E4 里当作对照的基线轮实体）与系统实体的行走的是同一套键名：
    `name`、`name_zh`、`aliases`，提及的文字在 `text`（系统运行目录的提及表里叫 `surface_form`）。
    """
    meta_row = meta_row or {}
    raw: list[str] = [
        str(base_row.get("name", "")),
        str(base_row.get("name_zh", "")),
        str(meta_row.get("name_en", "")),
        str(meta_row.get("name_zh", "")),
    ]
    raw.extend(_alias_list(base_row.get("aliases", ""), meta_row.get("aliases", "")))
    for m in mentions or ():
        raw.append(str(m.get("text") or m.get("surface_form") or ""))
    out: set[str] = set()
    for x in raw:
        ns = _norm_surface(x)
        if not ns:
            continue
        out.add(ns)
        for art in ("the ", "a ", "an "):
            if ns.startswith(art) and len(ns) - len(art) >= 3:
                out.add(ns[len(art):])
    return out


def _context_summary(
    eid: str,
    base_row: dict,
    meta_row: dict | None,
    relations: list[dict] | None,
    peer_names: dict[str, str],
    subj_key: str,
    obj_key: str,
    pred_key: str,
) -> str:
    parts: list[str] = []
    meta_row = meta_row or {}
    aliases = _alias_list(meta_row.get("aliases"), base_row.get("aliases"))
    if aliases:
        parts.append("别名:" + "/".join(aliases[:4]))
    desc = str(meta_row.get("description") or base_row.get("description") or "").strip()
    if desc:
        parts.append("描述:" + desc[:80])
    if relations:
        edges: list[str] = []
        for r in relations:
            s_id, o_id = r.get(subj_key, ""), r.get(obj_key, "")
            pred = r.get(pred_key, "")
            if s_id == eid:
                edges.append(f"--{pred}-->{peer_names.get(o_id, o_id)}")
            elif o_id == eid:
                edges.append(f"<--{pred}--{peer_names.get(s_id, s_id)}")
            if len(edges) >= 3:
                break
        if edges:
            parts.append("邻接:" + "; ".join(edges))
    return " | ".join(parts)


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na > 0 and nb > 0 else 0.0


def match_entities_funnel(
    gold: dict,
    sys_entities: dict,
    *,
    client=None,
    run_id: str = "r1",
    sys_mentions: list[dict] | None = None,
    entity_meta: dict[str, dict] | None = None,
    gold_edges: list[dict] | None = None,
    sys_relations: list[dict] | None = None,
    embed_fn=None,
    top_k: int = 5,
    min_block_score: float = 0.15,
    batch_size: int = 20,
    prompt_path: Path | None = None,
    cost_rows_out: list | None = None,
    dropped_out: list[int] | None = None,
) -> list[dict]:
    """三级漏斗实体匹配（Tier 1 跨度/唯一全名锚定 -> Tier 2 字符3-gram+词项+可选向量 Top-K 召回 -> Tier 3 上下文分批 LLM 消歧）。

    系统实体的数量不设上限：Tier 1 与 Tier 2 先把每个未锁定的金标实体的候选压到 top_k 个，
    交给模型的每一批只有 batch_size 个金标实体及其候选的上下文。

    对照侧 `gold` 是 {编号: 行}，行里有 `name`、`type`、`mentions`（每处提及有 `segment_id`、`start`、`end`、`text`），
    可另带 `aliases`、`name_zh`（E4 把基线轮的实体当对照侧时用）。`gold_edges` 是对照侧的边，行里有
    `subject`、`predicate`、`object`，只用来给模型交代上下文。
    """
    if batch_size <= 0 or top_k <= 0:
        raise ValueError("batch_size 与 top_k 须为正整数")
    entity_meta = entity_meta or {}

    g_mentions_by_id: dict[str, list[dict]] = {
        gid: list(row.get("mentions") or ()) for gid, row in gold.items()
    }

    s_mentions_by_id: dict[str, list[dict]] = {}
    for m in sys_mentions or ():
        sid = str(m.get("entity_id") or "")
        if sid in sys_entities:
            s_mentions_by_id.setdefault(sid, []).append(m)

    pairs: list[dict] = []
    locked_g: set[str] = set()
    locked_s: set[str] = set()

    # ---- Tier 1A: 同段字符跨度重叠锚定 (IoU >= 0.5) ----
    if g_mentions_by_id and s_mentions_by_id:
        s_by_seg: dict[str, list[tuple[str, int, int]]] = {}
        for sid, mlist in s_mentions_by_id.items():
            for m in mlist:
                try:
                    s_by_seg.setdefault(str(m["segment_id"]), []).append(
                        (sid, int(m["start_char"]), int(m["end_char"]))
                    )
                except (KeyError, TypeError, ValueError):
                    continue
        overlap_votes: dict[tuple[str, str], int] = {}
        for gid, mlist in g_mentions_by_id.items():
            for m in mlist:
                seg = str(m.get("segment_id", ""))
                try:
                    a0, a1 = int(m["start"]), int(m["end"])
                except (KeyError, TypeError, ValueError):
                    continue
                for sid, b0, b1 in s_by_seg.get(seg, ()):
                    if _span_iou(a0, a1, b0, b1) >= 0.5:
                        overlap_votes[(gid, sid)] = overlap_votes.get((gid, sid), 0) + 1
        g_cand_map: dict[str, list[tuple[str, int]]] = {}
        s_cand_map: dict[str, list[tuple[str, int]]] = {}
        for (gid, sid), cnt in overlap_votes.items():
            g_cand_map.setdefault(gid, []).append((sid, cnt))
            s_cand_map.setdefault(sid, []).append((gid, cnt))
        for gid, slist in g_cand_map.items():
            if len(slist) == 1:
                sid, cnt = slist[0]
                if len(s_cand_map.get(sid, ())) == 1:
                    g_type = str(gold[gid].get("type", ""))
                    s_type = str(sys_entities[sid].get("type", ""))
                    if not s_type or g_type == s_type:
                        locked_g.add(gid)
                        locked_s.add(sid)
                        pairs.append({
                            "gold_id": gid,
                            "sys_id": sid,
                            "match_type": "exact",
                            "confidence": 0.99,
                            "reason": f"Tier1 同段字符跨度精确重叠（{cnt}处）",
                            "tier": "tier1_span",
                        })

    # ---- Tier 1B: 唯一规范化名称/别名精确匹配 ----
    g_surfaces = {
        gid: _collect_surfaces(gid, row, None, g_mentions_by_id.get(gid))
        for gid, row in gold.items()
    }
    s_surfaces = {
        sid: _collect_surfaces(sid, row, entity_meta.get(sid), s_mentions_by_id.get(sid))
        for sid, row in sys_entities.items()
    }
    surf_to_g: dict[str, set[str]] = {}
    for gid, surfs in g_surfaces.items():
        if gid in locked_g:
            continue
        for sf in surfs:
            if len(sf) >= 3:
                surf_to_g.setdefault(sf, set()).add(gid)
    surf_to_s: dict[str, set[str]] = {}
    for sid, surfs in s_surfaces.items():
        if sid in locked_s:
            continue
        for sf in surfs:
            if len(sf) >= 3:
                surf_to_s.setdefault(sf, set()).add(sid)

    for sf, gset in sorted(surf_to_g.items()):
        sset = surf_to_s.get(sf, set())
        if len(gset) == 1 and len(sset) == 1:
            gid = next(iter(gset))
            sid = next(iter(sset))
            if gid in locked_g or sid in locked_s:
                continue
            g_type = str(gold[gid].get("type", ""))
            s_type = str(sys_entities[sid].get("type", ""))
            if not s_type or g_type == s_type:
                locked_g.add(gid)
                locked_s.add(sid)
                pairs.append({
                    "gold_id": gid,
                    "sys_id": sid,
                    "match_type": "exact",
                    "confidence": 0.98,
                    "reason": f"Tier1 唯一规范化名称/别名精确一致（{sf}）",
                    "tier": "tier1_exact",
                })

    # ---- Tier 2: 字符 3-gram + 词集合 + 可选稠密向量 Top-K 召回 ----
    rem_g = [gid for gid in gold if gid not in locked_g]
    rem_s = [sid for sid in sys_entities if sid not in locked_s]
    if not rem_g or not rem_s:
        if dropped_out is not None:
            dropped_out.append(0)
        return pairs

    s_grams = {
        sid: set().union(*(_char_ngrams(sf) for sf in s_surfaces[sid])) if s_surfaces[sid] else set()
        for sid in rem_s
    }
    s_toks = {
        sid: set().union(*(_tokens(sf) for sf in s_surfaces[sid])) if s_surfaces[sid] else set()
        for sid in rem_s
    }

    g_vecs: dict[str, list[float]] = {}
    s_vecs: dict[str, list[float]] = {}
    if embed_fn is not None:
        g_texts = [f"{_entity_name(gold[gid])} ({gold[gid].get('type', '')})" for gid in rem_g]
        s_texts = [
            f"{_entity_name(sys_entities[sid])} {entity_meta.get(sid, {}).get('description', '')}".strip()
            for sid in rem_s
        ]
        for gid, vec in zip(rem_g, embed_fn(g_texts)):
            g_vecs[gid] = vec
        for sid, vec in zip(rem_s, embed_fn(s_texts)):
            s_vecs[sid] = vec

    blocked: dict[str, list[tuple[str, float]]] = {}
    for gid in rem_g:
        g_surf = g_surfaces[gid]
        gg = set().union(*(_char_ngrams(sf) for sf in g_surf)) if g_surf else set()
        gt = set().union(*(_tokens(sf) for sf in g_surf)) if g_surf else set()
        scored: list[tuple[str, float]] = []
        for sid in rem_s:
            sg = s_grams[sid]
            st = s_toks[sid]
            gram_sim = (len(gg & sg) / len(gg | sg)) if (gg and sg) else 0.0
            tok_sim = (len(gt & st) / len(gt | st)) if (gt and st) else 0.0
            sub_bonus = 0.25 if any(
                (a in b or b in a) and min(len(a), len(b)) >= 4
                for a in g_surf for b in s_surfaces[sid]
            ) else 0.0
            lex_score = max(gram_sim, tok_sim) + sub_bonus
            if embed_fn is not None and gid in g_vecs and sid in s_vecs:
                emb_sim = max(0.0, _cosine(g_vecs[gid], s_vecs[sid]))
                score = 0.5 * lex_score + 0.5 * emb_sim
            else:
                score = lex_score
            if score >= min_block_score:
                scored.append((sid, min(1.0, score)))
        scored.sort(key=lambda x: (-x[1], x[0]))
        if scored:
            blocked[gid] = scored[:top_k]

    if client is None:
        # 离线无 LLM 模式：输出 Tier 2 最高分候选供人工复核
        for gid, cands in blocked.items():
            sid, sc = cands[0]
            pairs.append({
                "gold_id": gid,
                "sys_id": sid,
                "match_type": "partial",
                "confidence": round(min(0.79, sc), 4),
                "reason": "Tier2 词形/向量候选（未调 LLM）",
                "tier": "tier2_block",
            })
        if dropped_out is not None:
            dropped_out.append(0)
        return pairs

    # ---- Tier 3: 注入上下文的 LLM 分批消歧 ----
    tmpl = (Path(prompt_path) if prompt_path is not None else _PROMPT_PATH).read_text(encoding="utf-8")
    g_names = {gid: _entity_name(r, gid) for gid, r in gold.items()}
    s_names = {sid: _entity_name(r, sid) for sid, r in sys_entities.items()}

    def _fmt_gold(gid: str) -> str:
        ctx = _context_summary(gid, gold[gid], None, gold_edges, g_names, "subject", "object", "predicate")
        base = f"{gid} | {_entity_name(gold[gid])} ({gold[gid].get('type', '')})"
        return f"{base} [上下文: {ctx}]" if ctx else base

    def _fmt_sys(sid: str) -> str:
        ctx = _context_summary(
            sid, sys_entities[sid], entity_meta.get(sid), sys_relations,
            s_names, "subject_id", "object_id", "predicate"
        )
        base = f"{sid} | {_entity_name(sys_entities[sid])} ({sys_entities[sid].get('type', '')})"
        return f"{base} [上下文: {ctx}]" if ctx else base

    active_g = list(blocked.keys())
    seen_pairs = {(p["gold_id"], p["sys_id"]) for p in pairs}
    dropped = 0

    for i in range(0, len(active_g), batch_size):
        batch_gids = active_g[i:i + batch_size]
        cand_sids: list[str] = []
        seen_s: set[str] = set()
        for gid in batch_gids:
            for sid, _ in blocked[gid]:
                if sid not in seen_s:
                    seen_s.add(sid)
                    cand_sids.append(sid)
        if not cand_sids:
            continue
        content = (
            tmpl.replace("{GOLD}", "\n".join(_fmt_gold(g) for g in batch_gids))
            .replace("{SYS}", "\n".join(_fmt_sys(s) for s in cand_sids))
        )
        with jsonio.Timer() as t:
            text, usage = client.chat([{"role": "user", "content": content}])
        if cost_rows_out is not None:
            cost_rows_out.append(
                client.cost_row(usage, system="match", run_id=run_id, stage="match", seconds=t.seconds)
            )
        try:
            items = jsonio.load_array(text)
        except ValueError as exc:
            raise ValueError(f"match 匹配输出无法解析为 JSON 数组：{exc}") from exc
        allowed_g = set(batch_gids)
        allowed_s = set(cand_sids)
        for e in items:
            if not isinstance(e, dict):
                dropped += 1
                continue
            gid, sid = str(e.get("gold_id", "")), str(e.get("sys_id", ""))
            mtype = str(e.get("match_type", ""))
            if gid not in allowed_g or sid not in allowed_s or mtype not in _MATCH_TYPES:
                dropped += 1
                continue
            try:
                conf = float(e.get("confidence"))
            except (TypeError, ValueError):
                dropped += 1
                continue
            if math.isnan(conf) or (gid, sid) in seen_pairs:
                dropped += 1
                continue
            seen_pairs.add((gid, sid))
            pairs.append({
                "gold_id": gid,
                "sys_id": sid,
                "match_type": mtype,
                "confidence": conf,
                "reason": str(e.get("reason") or ""),
                "tier": "tier3_llm",
            })

    if dropped_out is not None:
        dropped_out.append(dropped)
    return pairs
