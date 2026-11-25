"""LLM 辅助候选匹配协议（spec §5.3）的"候选生成"半边 + 重复端点扫描预备。

spec §5.3：系统输出与金标的实体对齐不用名称匹配，采用"LLM 辅助候选匹配 +
歧义项人工确认"两步协议。本模块只做第一步的机器半边：

- propose_matches：注入两侧实体清单（id/名称/类型），LLM 返回候选配对数组；
  逐项校验 id 与 match_type，不合法项静默丢弃（LLM 输出噪声是预期，不值得
  中断整轮）；确认全部留给人工——本模块不产生任何最终对齐决定。
- write_match_draft：候选配对落两份 CSV——主表（confirmed 列全空，留人工
  确认）与歧义队列（低置信 + 同侧多配对落败对）。多配对裁决（质量审查
  修正确认的口径）：任一侧多配对时该侧最优保留、落败对入队；金标侧先裁、
  系统侧在后（先出局者不再参与另一侧竞争，避免已落败对继续压制存留对）；
  同侧最优 = 分组内 confidence 最高，并列取首见。
- scan_duplicate_endpoints：金标内同一 (subj, obj) 端点对挂多条关系的分组
  扫描——基础层接线备注③（121 组重复端点对）的裁决预备，交匹配协议方向口径人工裁决，本模块只聚合不裁定。

真实 LLM 调用（match_assist 角色）冒烟记录见 runners/smoke.md；离线测试注入假 client。
"""
from __future__ import annotations

import csv
import math
import re
import unicodedata
from pathlib import Path

from experiments.expkit.runtime import jsonio
_PROMPT_PATH = (Path(__file__).resolve().parents[2] / "configs" / "prompts"
                / "matching.md")

#: 单侧全量注入上限（双侧 ≤ 此值时单次调用；分批复用同一预算约束合计注入量）
_MAX_ENTITIES = 200

_MATCH_TYPES = ("exact", "partial")


def _entity_name(row: dict, fallback: str = "") -> str:
    return str(row.get("name") or row.get("canonical_name") or fallback)


def _entity_lines(entities: dict) -> str:
    """实体清单渲染为提示行：`id | 名称 (类型)`，保持传入顺序。"""
    return "\n".join(f'{eid} | {_entity_name(e)} ({e.get("type", "")})'
                     for eid, e in entities.items())


def propose_matches(gold: dict, sys_entities: dict, client, run_id: str,
                    batch: int = 40, prompt_path: Path | None = None,
                    cost_rows_out: list | None = None,
                    dropped_out: list[int] | None = None) -> list[dict]:
    """LLM 辅助候选匹配：返回通过校验的候选配对列表（确认留给人工）。

    gold/sys_entities 为 {id: {"name","type"}}；client 需满足 llm.ChatClient
    协议（chat/cost_row）。调用规模守卫：双侧均 ≤ _MAX_ENTITIES 时单次调用；
    否则按金标分批（每批 batch 个）、系统实体全量注入每批——若单批金标 +
    全量系统仍超 _MAX_ENTITIES（或系统侧自身超限，分批复用无法缓解），
    raise ValueError 提示分批人工处理。批量预算数学：调用数=⌈G/B⌉、每次
    全量注入 SYS 表，注入量≈⌈G/B⌉×(B+S)（G=金标数、S=系统数、B=batch）。

    输出解析用 jsonio.extract_json_array（提示要求输出 JSON 数组）；逐项
    校验 gold_id ∈ gold、sys_id ∈ sys_entities、match_type ∈ {exact, partial}、
    confidence 可转 float 且非 NaN，重复 (gold_id, sys_id) 提议首见胜出——
    不合法/重复项静默丢弃（LLM 噪声预期，不中断整轮）。丢弃计数口径
    （论文诚实信号）：LLM 解析出的提议 N = len(返回 pairs) + 丢弃数，
    dropped_out 每次调用 append 一个 int（本次 propose_matches 全部丢弃
    条数，含无效字段与重复提议）；None 则不记录。

    cost 行经 client.cost_row（system="match"、stage="match"）追加到
    cost_rows_out（调用方传入列表则收集，每次 LLM 调用一行；None 则只
    丢弃用量信息）。
    """
    if batch <= 0:
        raise ValueError(f"batch 须为正整数：{batch}")
    tmpl = (Path(prompt_path) if prompt_path is not None else _PROMPT_PATH
            ).read_text(encoding="utf-8")

    if len(gold) <= _MAX_ENTITIES and len(sys_entities) <= _MAX_ENTITIES:
        gold_batches = [gold]
    elif len(sys_entities) > _MAX_ENTITIES:
        # 系统侧全量注入自身超预算：金标分批无法缓解，交人工分批处理
        raise ValueError(f"match 系统实体 {len(sys_entities)} 条全量注入超 "
                         f"{_MAX_ENTITIES} 预算：请分批或人工处理")
    else:
        keys = list(gold)
        gold_batches = [{k: gold[k] for k in keys[i:i + batch]}
                        for i in range(0, len(keys), batch)]
        for gb in gold_batches:
            if len(gb) + len(sys_entities) > _MAX_ENTITIES:
                raise ValueError(
                    f"match 单次调用注入 {len(gb)} 金标 + {len(sys_entities)} "
                    f"系统实体超 {_MAX_ENTITIES} 预算：请减小 batch 或分批人工处理")

    pairs: list[dict] = []
    dropped = 0
    seen_pairs: set[tuple[str, str]] = set()     # 重复 (g,s) 去重：首见胜出
    sys_text = _entity_lines(sys_entities)
    for gb in gold_batches:
        content = (tmpl.replace("{GOLD}", _entity_lines(gb))
                   .replace("{SYS}", sys_text))
        with jsonio.Timer() as t:
            text, usage = client.chat([{"role": "user", "content": content}])
        if cost_rows_out is not None:
            cost_rows_out.append(client.cost_row(usage, system="match",
                                                 run_id=run_id, stage="match",
                                                 seconds=t.seconds))
        try:
            items = jsonio.extract_json_array(text)
        except ValueError as exc:
            raise ValueError(f"match 匹配输出无法解析为 JSON 数组：{exc}") from exc
        for e in items:
            if not isinstance(e, dict):
                dropped += 1
                continue
            gid, sid = str(e.get("gold_id", "")), str(e.get("sys_id", ""))
            mtype = str(e.get("match_type", ""))
            if gid not in gold or sid not in sys_entities \
                    or mtype not in _MATCH_TYPES:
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
            pairs.append({"gold_id": gid, "sys_id": sid, "match_type": mtype,
                          "confidence": conf,
                          "reason": str(e.get("reason") or "")})
    if dropped_out is not None:
        dropped_out.append(dropped)
    return pairs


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


def write_match_draft(
    pairs: list[dict],
    out_csv,
    ambiguity_csv,
    threshold: float = 0.8,
    *,
    auto_confirm: bool = False,
    system: str = "",
    run_id: str = "",
) -> tuple[list[dict], int]:
    """候选配对落人工确认草稿：返回（主表行, 歧义队列条数）。

    默认（auto_confirm=False, system='', run_id=''）输出五列主表且 confirmed 全空，
    供人工审填；传入 system/run_id 时输出带轮次隔离列的多轮对齐表；传入
    auto_confirm=True 时对非歧义高置信保留对（>= threshold）预置 confirmed='true'，
    歧义项不预置并写入 ambiguity_csv。
    """
    rows, queue = adjudicate_match_pairs(
        pairs, threshold=threshold, auto_confirm=auto_confirm,
        system=system, run_id=run_id,
    )
    scoped = bool(system or run_id)
    main_header = (
        ["system", "run_id", "gold_id", "sys_id", "match_type", "tier", "confirmed", "reason"]
        if scoped
        else ["gold_id", "sys_id", "match_type", "confirmed", "reason"]
    )
    amb_header = (
        ["system", "run_id", "gold_id", "sys_id", "match_type", "tier",
         "confidence", "reason", "reason_code"]
        if scoped
        else ["gold_id", "sys_id", "match_type", "confidence", "reason", "reason_code"]
    )

    # utf-8-sig：两份 CSV 均供人工在 Excel 中审填（中文内容防乱码）
    for path, header, out_rows in ((out_csv, main_header, rows),
                                   (ambiguity_csv, amb_header, queue)):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=header)
            w.writeheader()
            w.writerows(out_rows)
    return rows, len(queue)


def scan_duplicate_endpoints(gold_rels: list[dict]) -> list[dict]:
    """按 (subj, obj) 聚合金标关系中挂多条关系的端点对（保持首见顺序）。

    接线备注③（金标 121 组重复端点对）的裁决预备：只聚合分组，不裁定
    合并/拆键——该决定属匹配协议方向口径的人工裁决。
    """
    groups: dict[tuple[str, str], list[str]] = {}
    for r in gold_rels:
        groups.setdefault((r["subj"], r["obj"]), []).append(r["id"])
    return [{"endpoint": ep, "relation_ids": ids}
            for ep, ids in groups.items() if len(ids) > 1]


# ---------------------------------------------------------------------------
# 可扩展三级漏斗实体对齐（spec 2026-11-24 §3.3：支持 1,600+ 实体无截断对齐）
# ---------------------------------------------------------------------------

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
    meta_row = meta_row or {}
    raw: list[str] = [
        str(base_row.get("name", "")),
        str(base_row.get("canonical_name", "")),
        str(base_row.get("name_zh", "")),
        str(meta_row.get("name_en", "")),
        str(meta_row.get("name_zh", "")),
    ]
    for src in (
        base_row.get("aliases", ""),
        base_row.get("aliases_in_window", ""),
        meta_row.get("aliases", ""),
    ):
        raw.extend(x.strip() for x in str(src or "").replace("|", ";").split(";") if x.strip())
    for m in mentions or ():
        raw.append(str(m.get("surface") or m.get("surface_form") or m.get("mention_text") or ""))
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
    raw_aliases = (
        meta_row.get("aliases")
        or base_row.get("aliases")
        or base_row.get("aliases_in_window")
        or ""
    )
    aliases = [x.strip() for x in str(raw_aliases).split(";") if x.strip()]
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
    gold_mentions: list[dict] | None = None,
    sys_mentions: list[dict] | None = None,
    entity_meta: dict[str, dict] | None = None,
    gold_relations: list[dict] | None = None,
    sys_relations: list[dict] | None = None,
    embed_fn=None,
    top_k: int = 5,
    min_block_score: float = 0.15,
    batch_size: int = 20,
    prompt_path: Path | None = None,
    cost_rows_out: list | None = None,
    dropped_out: list[int] | None = None,
) -> list[dict]:
    """三级漏斗实体对齐（Tier 1 跨度/唯一全名锚定 -> Tier 2 字符3-gram+词项+可选向量 Top-K 召回 -> Tier 3 上下文分批 LLM 消歧）。

    相比旧 propose_matches（|sys| > 200 即抛异常），本函数可将 1,600+ 系统实体通过
    Tier 1 + Tier 2 压缩为每批仅注入 ≤ batch_size × top_k 候选上下文行，彻底消除规模瓶颈。
    """
    if batch_size <= 0 or top_k <= 0:
        raise ValueError("batch_size 与 top_k 须为正整数")
    entity_meta = entity_meta or {}

    g_mentions_by_id: dict[str, list[dict]] = {}
    for m in gold_mentions or ():
        gid = str(m.get("gold_id") or m.get("cluster_id") or m.get("entity_id") or "")
        if gid in gold:
            g_mentions_by_id.setdefault(gid, []).append(m)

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
                    a0, a1 = int(m["start_char"]), int(m["end_char"])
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
        ctx = _context_summary(gid, gold[gid], None, gold_relations, g_names, "subj", "obj", "pred")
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
            items = jsonio.extract_json_array(text)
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
