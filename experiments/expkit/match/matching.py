"""LLM 辅助候选匹配协议（spec §5.3）的"候选生成"半边 + 重复端点扫描预备。

spec §5.3：系统输出与金标的实体对齐不用名称匹配，采用"LLM 辅助候选匹配 +
歧义项人工确认"两步协议。本模块只做第一步的机器半边：

- propose_matches：注入两侧实体清单（id/名称/类型），LLM 返回候选配对数组；
  逐项校验 id 与 match_type，不合法项静默丢弃（LLM 输出噪声是预期，不值得
  中断整轮）；确认全部留给人工——本模块不产生任何最终对齐决定。
- write_match_draft：候选配对落两份 CSV——主表（confirmed 列全空，留人工
  确认）与歧义队列（低置信 + 同侧多配对落败对）。多配对裁决（T11 质量审查
  修正确认的口径）：任一侧多配对时该侧最优保留、落败对入队；金标侧先裁、
  系统侧在后（先出局者不再参与另一侧竞争，避免已落败对继续压制存留对）；
  同侧最优 = 分组内 confidence 最高，并列取首见。
- scan_duplicate_endpoints：金标内同一 (subj, obj) 端点对挂多条关系的分组
  扫描——基础层接线备注③（121 组重复端点对）的裁决预备，交匹配协议/
  Task 13 方向口径人工裁决，本模块只聚合不裁定。

真实 LLM 调用（match_assist 角色）在 Task 14 冒烟；离线测试注入假 client。
"""
from __future__ import annotations

import csv
import math
from pathlib import Path

from experiments.expkit.runtime import jsonio
_PROMPT_PATH = (Path(__file__).resolve().parents[2] / "configs" / "prompts"
                / "matching.md")

#: 单侧全量注入上限（双侧 ≤ 此值时单次调用；分批复用同一预算约束合计注入量）
_MAX_ENTITIES = 200

_MATCH_TYPES = ("exact", "partial")


def _entity_lines(entities: dict) -> str:
    """实体清单渲染为提示行：`id | 名称 (类型)`，保持传入顺序。"""
    return "\n".join(f'{eid} | {e.get("name", "")} ({e.get("type", "")})'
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


def write_match_draft(pairs: list[dict], out_csv, ambiguity_csv,
                      threshold: float = 0.8) -> tuple[list[dict], int]:
    """候选配对落人工确认草稿：返回（主表行, 歧义队列条数）。

    主表（gold_id/sys_id/match_type/confirmed/reason）只写多配对裁决后的
    保留对，confirmed 全空——确认全部留给人工（spec §5.3 第二步）；人工
    在 confirmed 列填小写 true 后可直接作为 entity_matches.csv 使用
    （其他值会被评分层过滤）。歧义队列（gold_id/sys_id/match_type/
    confidence/reason/reason_code）收两类：multi_match = 任一侧多配对的
    落败对（该侧最优保留、并列取首见；金标侧先裁、系统侧在后，先出局者
    不再参与另一侧竞争）；low_confidence = 存留对中 confidence < threshold
    者（仍留主表，附队列供优先复核）。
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

    rows = [{"gold_id": p["gold_id"], "sys_id": p["sys_id"],
             "match_type": p["match_type"], "confirmed": "",
             "reason": p["reason"]}
            for i, p in enumerate(pool) if i not in losers]
    queue: list[dict] = []
    for i, p in enumerate(pool):
        if i in losers:
            code = "multi_match"
        elif p["confidence"] < threshold:
            code = "low_confidence"
        else:
            continue
        queue.append({"gold_id": p["gold_id"], "sys_id": p["sys_id"],
                      "match_type": p["match_type"],
                      "confidence": p["confidence"], "reason": p["reason"],
                      "reason_code": code})

    # utf-8-sig：两份 CSV 均供人工在 Excel 中审填（中文内容防乱码）
    for path, header, out_rows in ((out_csv, ["gold_id", "sys_id", "match_type",
                                              "confirmed", "reason"], rows),
                                   (ambiguity_csv,
                                    ["gold_id", "sys_id", "match_type",
                                     "confidence", "reason", "reason_code"],
                                    queue)):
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
    合并/拆键——该决定属匹配协议/Task 13 方向口径的人工裁决。
    """
    groups: dict[tuple[str, str], list[str]] = {}
    for r in gold_rels:
        groups.setdefault((r["subj"], r["obj"]), []).append(r["id"])
    return [{"endpoint": ep, "relation_ids": ids}
            for ep, ids in groups.items() if len(ids) > 1]
