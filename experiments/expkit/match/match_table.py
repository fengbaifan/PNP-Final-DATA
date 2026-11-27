"""匹配表的读方：entity_matches.csv 里某一轮的已确认配对。

写方是 cli_match（按 system、run_id 两列逐轮隔离落盘）；读方有规则层、Track B、单盲池化三处，
都经这里取，不再各写一份“哪些行算这一轮的”。

“评测范围”指评分入口交给这里的系统实体：启用窗口时是窗口子图里的实体，否则是全章的书内实体。

这一轮有系统实体，却没有一条已确认配对落进评测范围时拒评并点名轮次。此时照常评分，依赖配对的
指标会整轮算成 0，看上去像系统的表现，其实多半是匹配表没生成、没确认，或与评分不是同一轮目录、
同一窗口口径。评测范围里没有系统实体的轮次无从配对，不在此列。
"""
from __future__ import annotations


def _text(value) -> str:
    return str(value or "").strip()


def _refusal(rows: list[dict], confirmed: list[dict], system: str, run_id: str, sys_entities) -> str:
    round_name = f"{system}/{run_id}"
    if not rows:
        return (f"entity_matches.csv 缺少运行轮次 {round_name} 的对齐记录；"
                "请先运行 python -m experiments.expkit.match.cli_match 生成匹配表")
    if not confirmed:
        return (f"entity_matches.csv 里运行轮次 {round_name} 的 {len(rows)} 条候选没有一条已确认；"
                "请先完成人工确认，或在 Stage1-Dryrun 空跑时使用 --auto-confirm")
    return (f"entity_matches.csv 里没有已确认配对落进运行轮次 {round_name} 的评测范围"
            f"（本轮系统实体 {len(sys_entities)} 个，该轮已确认 {len(confirmed)} 条）；"
            "请核对匹配表、金标与评分是否针对同一轮目录、同一窗口口径")


def confirmed_pairs_for_run(matches, system, run_id, sys_entities, *, gold_entities=None) -> list[dict]:
    """某一轮已确认、且落进这一轮评测范围的配对，保持表内顺序；取不到即抛 ValueError。

    matches         entity_matches.csv 的行
    system, run_id  轮次
    sys_entities    这一轮评测范围内的系统实体，{entity_id: row}
    gold_entities   金标实体 {gold_id: row}；给了就只留金标里有的配对
    """
    scoped = any(_text(m.get("system")) or _text(m.get("run_id")) for m in matches)
    rows = (
        [m for m in matches if _text(m.get("system")) == system and _text(m.get("run_id")) == run_id]
        if scoped else list(matches)
    )
    confirmed = [m for m in rows if _text(m.get("confirmed")).lower() == "true"]
    landed = [
        m for m in confirmed
        if (gold_entities is None or m.get("gold_id") in gold_entities)
        and m.get("sys_id") in sys_entities
    ]
    if landed or not sys_entities:
        return landed
    raise ValueError(_refusal(rows, confirmed, system, run_id, sys_entities))
