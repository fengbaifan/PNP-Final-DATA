"""E2 建成知识库五层审计抽样表行 → 结构化评估表格式转换辅助（专用于 E2 审计五层
`experiments/data/audit/{entities,statements,relations,decisions,fields}.csv`；
注意：自 2026-11-24 C8 裁决起，E1 窗口答案键与空跑草稿 `adapted-synth-draft/`
统一由 `expkit.synth.cli_synth build-gold` 调 `deriver.derive_gold_v3` 生成，不走本模块）。

方向合成依据 configs/predicates.json 的 domain/range（predicates.decide_direction）；
ambiguous/unknown/unconstrained 不静默定向，原样输出交匹配协议裁决。

裁决修正通道（I1）：corrected_type（entities）/ corrected_direction（relations，合法值
'->'/'<-'）是 Stage2-Gold 审定者对 823 条 ambiguous 方向与实体类型纠错的输入通道——
非空即覆盖派生值（direction_source 记 'human'），非法方向值 raise；两列在
configs/layers.json 的 adjudication_fields 中空列起步、审定时填。

join key：裁决队列行的上下文经 relation_id 回连 04-knowledge/tables/relations.csv
（823 条 ambiguous 多数不在 relations 层 300 抽样内，须回全表取数）。

评分注意：评分前须裁决或剔除 direction_source ≠ derived 的行，否则对称谓词行
永不计 TP，会压低召回。
"""
from __future__ import annotations

from experiments.expkit.match.predicates import Table, decide_direction

#: 合法的人工修正方向值
_LEGAL_DIRECTIONS = ("->", "<-")

_VERDICT_COLUMN_HINT = ("各层裁决列词表——relations/decisions: verdict；entities: boundary_verdict；"
                        "statements: claim_faithful；fields: value_supported")


def adapt_relations(sheet_rows: list[dict], domain_range: Table,
                    symmetric: set[str] | None = None) -> list[dict]:
    out = []
    for r in sheet_rows:
        d = decide_direction(r["subject_ku_id"], r["object_ku_id"],
                             r["predicate"], domain_range, symmetric=symmetric)
        if d == "symmetric":
            source = "symmetric"
        else:
            source = "derived" if d in _LEGAL_DIRECTIONS else "needs_adjudication"
        corrected = str(r.get("corrected_direction") or "").strip()
        if corrected:
            if corrected not in _LEGAL_DIRECTIONS:
                raise ValueError(f"{r['relation_id']}: corrected_direction "
                                 f"非法值 {corrected!r}，合法为 '->' / '<-'")
            d, source = corrected, "human"
        row_out = {"id": r["relation_id"], "subj": r["subject_ku_id"],
                   "obj": r["object_ku_id"], "pred": r["predicate"],
                   "dir": d, "direction_source": source}
        for qk in ("polarity", "modality", "attribution", "time", "role", "scope"):
            if qk in r and str(r.get(qk) or "").strip():
                row_out.setdefault("qualifiers", {})[qk] = str(r[qk]).strip()
        out.append(row_out)
    return out


def adapt_entities(sheet_rows: list[dict]) -> list[dict]:
    out = []
    for r in sheet_rows:
        corrected = str(r.get("corrected_type") or "").strip()
        out.append({"gold_id": r["candidate_id"],
                    "type": corrected or r["suggested_type"]})
    return out


def adapt_decisions(sheet_rows: list[dict]) -> list[dict]:
    return [{"gold_id": r["alignment_id"], "decision": r["decision"]}
            for r in sheet_rows]


def adapt_fields(sheet_rows: list[dict]) -> list[dict]:
    return [{"item_id": r["occurrence_id"], "origin": r["origin"]}
            for r in sheet_rows]


def adapt_statements(sheet_rows: list[dict]) -> list[dict]:
    return [{"gold_id": r["statement_id"]} for r in sheet_rows]


def filter_adjudicated(rows: list[dict], verdict_col: str,
                       keep: tuple[str, ...]) -> list[dict]:
    """只保留裁决列值 ∈ keep 的行；空值/其他值视为未裁决或未通过。

    防静默空（I2）：列在所有行均缺失（get 全 None）说明列名拼错或喂错了层，
    raise 而非静默返回空列表。keep 无默认值，强制调用方显式声明语义。"""
    if all(r.get(verdict_col) is None for r in rows):
        raise ValueError(f"裁决列 {verdict_col!r} 在所有行均缺失——列名有误或喂错层。"
                         f"{_VERDICT_COLUMN_HINT}")
    return [r for r in rows if r.get(verdict_col) in keep]
