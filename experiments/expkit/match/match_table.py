"""实体匹配表 `entity_matches.csv` 的读写契约与轮次配对筛选（设计说明 4.7）。

写方是 `cli_match`（及赛后池化 `goldbuild.blind_pool`）：按轨道、系统、轮次、章逐条隔离落盘。
读方有规则层、事实保留评分、统计制表、单盲池化，都经这里读写与筛选，不再各写一份列契约或“哪些行算这一轮的”。

金标实体是跨页的簇，一个簇可以跨章。按章分组时，它在哪些章有页块就进哪些章的组，每章各有一对一的配对；
所以同一个簇在第 7 章和第 15 章可以配到两个不同的系统实体。凡是要把金标断言的端点映射到系统实体，
一律按断言所在的章取该章的配对。

「评测范围」指评分入口交给这里的系统实体：启用窗口时是这一章窗口子图里的实体，否则是全章的书内实体。
这一轮在这一章有系统实体，却没有一条已确认配对落进评测范围时拒评并点名。此时照常评分，依赖配对的指标会整轮算成 0，
看上去像系统的表现，其实多半是匹配表没生成、没确认，或与评分不是同一轮目录、同一窗口口径。
评测范围里没有系统实体的章无从配对，不在此列。
"""
from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from experiments.expkit import inputs
from experiments.expkit.gold import Gold, GoldError

MATCHES_FILE = "entity_matches.csv"
#: 实体匹配表的列。`chapter` 记这一条配对属于哪一章：跨章的簇在每章各有一条一对一的配对。
MATCH_COLUMNS = (
    "track", "system", "run_id", "chapter", "gold_id", "sys_id",
    "match_type", "tier", "confirmed", "reason",
)


def parse_match_rows(rows: Sequence[dict]) -> list[dict]:
    """匹配表的行读成程序用的样子：`chapter` 是整数、`confirmed` 是布尔；表头与 `MATCH_COLUMNS` 不同即报错。"""
    if rows and list(rows[0]) != list(MATCH_COLUMNS):
        raise GoldError(f"实体匹配表的表头须是 {list(MATCH_COLUMNS)}，现在是 {list(rows[0])}")
    return [
        {
            **row,
            "chapter": int(row["chapter"]),
            "confirmed": str(row["confirmed"]).strip().lower() in ("true", "1"),
        }
        for row in rows
    ]


def match_rows_for_csv(rows: Sequence[dict]) -> list[dict]:
    """匹配表的行写成 CSV 里用的样子：`chapter` 是数字、`confirmed` 是 true 或 false。"""
    return [
        {**row, "chapter": int(row["chapter"]), "confirmed": "true" if row["confirmed"] else "false"}
        for row in rows
    ]


def load_matches(gold_dir: Path | str) -> list[dict]:
    """读 `entity_matches.csv`；没有这个文件返回空表。"""
    path = Path(gold_dir) / MATCHES_FILE
    return parse_match_rows(inputs.read_csv_rows(path)) if path.is_file() else []


def write_matches(gold_dir: Path | str, rows: Sequence[dict]) -> Path:
    """按固定的列顺序写 `entity_matches.csv`。"""
    path = Path(gold_dir) / MATCHES_FILE
    inputs.write_csv_rows(path, list(MATCH_COLUMNS), match_rows_for_csv(rows))
    return path


def chapter_groups(gold: Gold) -> list[tuple[int, dict[str, dict]]]:
    """金标实体按章分组：每组是（章号，这一章的实体 {编号: 行}），章号升序。"""
    return [(chapter, {entity["id"]: entity for entity in gold.entities_in(chapter)}) for chapter in gold.chapters]


def _text(value) -> str:
    return str(value or "").strip()


def _refusal(rows: list[dict], confirmed: list[dict], system: str, run_id: str, sys_entities,
             track: str, chapter: int | None) -> str:
    scope = f"{track}/{system}/{run_id}" if track else f"{system}/{run_id}"
    where = f"{scope} 在第 {chapter} 章" if chapter is not None else scope
    if not rows:
        return (f"entity_matches.csv 缺少运行轮次 {where} 的匹配记录；"
                "请先运行 python -m experiments.expkit.match.cli_match 生成匹配表")
    if not confirmed:
        return (f"entity_matches.csv 里运行轮次 {where} 的 {len(rows)} 条候选没有一条已确认；"
                "请先完成人工确认，或在 Stage1-Dryrun 空跑时使用 --auto-confirm")
    return (f"entity_matches.csv 里没有已确认配对落进运行轮次 {where} 的评测范围"
            f"（本轮系统实体 {len(sys_entities)} 个，已确认 {len(confirmed)} 条）；"
            "请核对匹配表、金标与评分是否针对同一轮目录、同一窗口口径")


def confirmed_pairs_for_run(
    matches,
    system,
    run_id,
    sys_entities,
    *,
    track: str = "",
    gold_entities=None,
    chapter: int | None = None,
    allow_empty_landed: bool = False,
) -> list[dict]:
    """某一轮、某一章已确认、且落进这一轮评测范围的配对，保持表内顺序；取不到即抛 ValueError。

    matches             entity_matches.csv 的行（`match_table.load_matches` 读入的：chapter 是整数、confirmed 是布尔）
    system, run_id      轮次
    sys_entities        这一轮评测范围内的系统实体，{entity_id: row}
    track               模型轨；给了就只取这一轨的行
    gold_entities       金标实体 {编号: 行}；给了就只留金标里有的配对
    chapter             章号；给了就只取这一章的配对（不给就取这一轮全部章的）
    allow_empty_landed  逐章分组取配对时置 True（单章没有落点不抛错，由外层汇总核验总落点非空）
    """
    wanted_track = _text(track)
    of_round = [
        m for m in matches
        if _text(m.get("track")) == wanted_track and _text(m.get("system")) == system and _text(m.get("run_id")) == run_id
    ]
    rows = [m for m in of_round if chapter is None or m.get("chapter") == chapter]
    confirmed = [m for m in rows if m.get("confirmed")]
    landed = [
        m for m in confirmed
        if (gold_entities is None or m.get("gold_id") in gold_entities)
        and m.get("sys_id") in sys_entities
    ]
    if landed or not sys_entities:
        return landed
    if allow_empty_landed and any(m.get("confirmed") for m in of_round):
        return []          # 这一轮在别的章有已确认配对，只是这一章没有：留给外层汇总核验
    raise ValueError(_refusal(rows, confirmed, system, run_id, sys_entities, wanted_track, chapter))
