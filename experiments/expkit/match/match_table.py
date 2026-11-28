"""匹配表的读方：entity_matches.csv 里某一轮的已确认配对。

写方是 cli_match（按 system、run_id 两列逐轮隔离落盘）；读方有规则层、事实保留评分、单盲池化三处，
都经这里取，不再各写一份“哪些行算这一轮的”。

“评测范围”指评分入口交给这里的系统实体：启用窗口时是窗口子图里的实体，否则是全章的书内实体。

这一轮有系统实体，却没有一条已确认配对落进评测范围时拒评并点名轮次。此时照常评分，依赖配对的
指标会整轮算成 0，看上去像系统的表现，其实多半是匹配表没生成、没确认，或与评分不是同一轮目录、
同一窗口口径。评测范围里没有系统实体的轮次无从配对，不在此列。
"""
from __future__ import annotations

import re
from pathlib import Path

_GOLD_WIN_PREFIX_RE = re.compile(r"^windows-ch(\d+):", flags=re.IGNORECASE)
_SEG_CHP_RE = re.compile(r"\bchp-(\d+):", flags=re.IGNORECASE)
_WIN_TAG_RE = re.compile(r"^(?:ch)?(\d+)$", flags=re.IGNORECASE)
_WIN_FILE_RE = re.compile(r"^windows-ch(\d+)\.csv$", flags=re.IGNORECASE)


def _text(value) -> str:
    return str(value or "").strip()


def infer_gold_chapter(gold_id: str, row: dict | None = None) -> int | None:
    """推断金标实体所属章节窗口编号（如 windows-ch7:G0040 -> 7，单窗测试夹具返回 None）。"""
    gid = _text(gold_id)
    m = _GOLD_WIN_PREFIX_RE.match(gid)
    if m:
        return int(m.group(1))
    if row:
        w = _text(row.get("window"))
        mw = _WIN_TAG_RE.match(w)
        if mw:
            return int(mw.group(1))
        segs = _text(row.get("segment_ids"))
        chs = {int(x) for x in _SEG_CHP_RE.findall(segs)}
        if len(chs) == 1:
            return next(iter(chs))
    return None


def partition_gold_by_window(
    gold_entities: dict[str, dict],
    windows_dir: Path | str | None,
    gold_relations: list[dict] | None = None,
) -> list[tuple[int, dict[str, dict]]] | None:
    """6.D5 / M2 方案 B：当窗口目录含 ≥2 章且金标实体跨越 ≥2 章时，按章窗口切分金标实体。

    单章夹具或未启用窗口目录时返回 None，自动回退单组全局配对，保持全部既有测试兼容。
    """
    if windows_dir is None:
        return None
    wpath = Path(windows_dir)
    if not wpath.is_dir():
        return None
    avail: list[int] = []
    for p in wpath.iterdir():
        if p.is_file():
            m = _WIN_FILE_RE.match(p.name)
            if m:
                avail.append(int(m.group(1)))
    avail.sort()
    if len(avail) < 2 or not gold_entities:
        return None

    avail_set = set(avail)
    ch_of: dict[str, int] = {}
    unchaptered: list[str] = []
    for gid, row in gold_entities.items():
        ch = infer_gold_chapter(gid, row)
        if ch in avail_set:
            ch_of[gid] = ch
        else:
            unchaptered.append(gid)

    if unchaptered and gold_relations:
        for gr in gold_relations:
            s, o = _text(gr.get("subj")), _text(gr.get("obj"))
            if s in unchaptered and o in ch_of:
                ch_of[s] = ch_of[o]
            elif o in unchaptered and s in ch_of:
                ch_of[o] = ch_of[s]
        unchaptered = [g for g in unchaptered if g not in ch_of]

    active_chs = [ch for ch in avail if any(c == ch for c in ch_of.values())]
    if len(active_chs) < 2:
        return None

    fallback_ch = active_chs[0]
    for gid in unchaptered:
        ch_of[gid] = fallback_ch

    return [
        (ch, {gid: row for gid, row in gold_entities.items() if ch_of.get(gid) == ch})
        for ch in active_chs
    ]


def _refusal(
    rows: list[dict],
    confirmed: list[dict],
    system: str,
    run_id: str,
    sys_entities,
    track: str = "",
) -> str:
    round_name = f"{track}/{system}/{run_id}" if track else f"{system}/{run_id}"
    if not rows:
        return (f"entity_matches.csv 缺少运行轮次 {round_name} 的匹配记录；"
                "请先运行 python -m experiments.expkit.match.cli_match 生成匹配表")
    if not confirmed:
        return (f"entity_matches.csv 里运行轮次 {round_name} 的 {len(rows)} 条候选没有一条已确认；"
                "请先完成人工确认，或在 Stage1-Dryrun 空跑时使用 --auto-confirm")
    return (f"entity_matches.csv 里没有已确认配对落进运行轮次 {round_name} 的评测范围"
            f"（本轮系统实体 {len(sys_entities)} 个，该轮已确认 {len(confirmed)} 条）；"
            "请核对匹配表、金标与评分是否针对同一轮目录、同一窗口口径")


def confirmed_pairs_for_run(
    matches,
    system,
    run_id,
    sys_entities,
    *,
    track: str = "",
    gold_entities=None,
    allow_empty_landed: bool = False,
) -> list[dict]:
    """某一轮已确认、且落进这一轮评测范围的配对，保持表内顺序；取不到即抛 ValueError。

    matches             entity_matches.csv 的行
    system, run_id      轮次（支持可选 track 隔离双模型轨）
    sys_entities        这一轮评测范围内的系统实体，{entity_id: row}
    gold_entities       金标实体 {gold_id: row}；给了就只留金标里有的配对
    allow_empty_landed  多窗口分组逐窗取配对时置 True（单窗无落点不抛错，由外层汇总核验总落点非空）
    """
    trk = _text(track)
    scoped = any(_text(m.get("system")) or _text(m.get("run_id")) for m in matches)
    has_track_col = any(_text(m.get("track")) for m in matches)
    if scoped:
        if trk and has_track_col:
            rows = [
                m for m in matches
                if _text(m.get("track")) == trk
                and _text(m.get("system")) == system
                and _text(m.get("run_id")) == run_id
            ]
        elif not trk and has_track_col:
            # 未指定 track 但表内存在多轨记录时，仅匹配无轨（平铺）行，若无则退化按 (system, run_id)
            untracked = [
                m for m in matches
                if not _text(m.get("track"))
                and _text(m.get("system")) == system
                and _text(m.get("run_id")) == run_id
            ]
            rows = untracked if untracked else [
                m for m in matches
                if _text(m.get("system")) == system and _text(m.get("run_id")) == run_id
            ]
        else:
            rows = [
                m for m in matches
                if _text(m.get("system")) == system and _text(m.get("run_id")) == run_id
            ]
    else:
        rows = list(matches)
    confirmed = [m for m in rows if _text(m.get("confirmed")).lower() == "true"]
    landed = [
        m for m in confirmed
        if (gold_entities is None or m.get("gold_id") in gold_entities)
        and m.get("sys_id") in sys_entities
    ]
    if landed or not sys_entities:
        return landed
    if allow_empty_landed and confirmed:
        return []
    raise ValueError(_refusal(rows, confirmed, system, run_id, sys_entities, track=trk))
