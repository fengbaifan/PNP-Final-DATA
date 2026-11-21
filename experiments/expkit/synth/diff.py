"""双模型预标注对齐（spec §4.2）：分歧项标记，优先人工裁决。
- diff_audit：审计抽样表按行键逐字段比对；merged-<层>.csv（一致项填值，
  分歧项裁决列留空 + disagree_fields；v0 评分只吃一致项，分歧计数披露）+
  disputes-<层>.csv（分歧优先队列：key/differing_fields/a/b 原值）。
- diff_windows：原文窗口抽取按规范化键比对——mentions=NFKC casefold
  mention_text；statements=(规范化 subj, pred 或 free:pred_free, 规范化 obj)
  ——subj/obj 组号先经该侧 mentions.csv 规范化（组号→组内首个 mention 文本）
  再比对，因两模型各自独立编组号；pred=unmapped 的主张用 free:pred_free
  入键，避免单目属性主张 (subj, unmapped, "") 互相碰撞
  （2026-11-20 schema v2：独立 relations 标注层取消，比对层缩为两层）。
  交集=agreed，单侧独有=only_a/only_b（进 disputes-windows-<层>.csv）。
返回计数 dict；disagreement_rate = disputed / (agreed + disputed)。
"""
from __future__ import annotations

import csv
import unicodedata
from pathlib import Path

WINDOW_LAYERS = ("mentions", "statements")


def _norm(s) -> str:
    return unicodedata.normalize("NFKC", str(s)).casefold().strip()


def _read(path: Path) -> list[dict]:
    with open(path, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _write(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def diff_audit(a_csv, b_csv, key, fields, layer, out_dir) -> dict:
    """审计抽样表双模型对齐：merged 一致项草稿 + 分歧优先队列。"""
    a_csv, b_csv, out_dir = Path(a_csv), Path(b_csv), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    a_rows = _read(a_csv)
    b_by_key = {r[key]: r for r in _read(b_csv)}
    a_cols = list(a_rows[0].keys()) if a_rows else [key]

    merged_rows, dispute_rows = [], []
    agreed = disputed = 0
    seen_b = set()
    for row in a_rows:
        k = row[key]
        seen_b.add(k)
        other = b_by_key.get(k)
        if other is None:
            differing = ["missing_side_b"]
        else:
            differing = [f for f in fields if (row.get(f) or "") != (other.get(f) or "")]
        out = dict(row)
        if not differing:
            out["disagree_fields"] = ""
            agreed += 1
        else:
            for f in differing:
                if f in out:
                    out[f] = ""               # 分歧裁决列留空待人工
            out["disagree_fields"] = ",".join(differing)
            disputed += 1
            dispute_rows.append({
                key: k, "differing_fields": ",".join(differing),
                **{f"a_{f}": row.get(f, "") for f in fields},
                **{f"b_{f}": (other or {}).get(f, "") for f in fields}})
        merged_rows.append(out)
    for k, other in b_by_key.items():          # 仅 b 侧有：同样进分歧队列
        if k not in seen_b:
            disputed += 1
            dispute_rows.append({
                key: k, "differing_fields": "missing_side_a",
                **{f"a_{f}": "" for f in fields},
                **{f"b_{f}": other.get(f, "") for f in fields}})

    _write(out_dir / f"merged-{layer}.csv", a_cols + ["disagree_fields"], merged_rows)
    _write(out_dir / f"disputes-{layer}.csv",
           [key, "differing_fields"] + [f"a_{f}" for f in fields]
           + [f"b_{f}" for f in fields], dispute_rows)
    total = agreed + disputed
    return {"agreed": agreed, "disputed": disputed,
            "disagreement_rate": round(disputed / total, 6) if total else None}


_WINDOW_KEY = {
    "mentions": lambda r: _norm(r["mention_text"]),
}


def _group_canon(mentions_rows: list[dict]) -> dict[str, str]:
    """组号 → 组内首个 mention 文本的规范化形式（跨模型组号对齐用；
    两模型各自独立编 E 编号，直接比组号必然失配）。"""
    canon: dict[str, str] = {}
    for r in mentions_rows:
        g = str(r.get("entity_group", ""))
        if g and g not in canon:
            canon[g] = _norm(r.get("mention_text", ""))
    return canon


def _statement_key(canonical: dict[str, str]):
    """statements 比对键：(规范 subj, pred|free:pred_free, 规范 obj)。
    subj/obj 是组号时经 canonical 映射；是属性值字面时直接规范化。
    unmapped 用 free: 前缀防单目属性主张互撞。"""
    def keyfn(r: dict) -> tuple:
        def side(v: str) -> str:
            v = str(v or "")
            return canonical.get(v, _norm(v))
        p = str(r.get("pred", "") or "")
        pred_part = p if (p and p != "unmapped") else \
            "free:" + _norm(r.get("pred_free", ""))
        return (side(r.get("subj")), pred_part, side(r.get("obj")))
    return keyfn


def diff_windows(a_dir, b_dir, out_dir) -> dict[str, dict]:
    """原文窗口抽取双模型对齐：规范化键交集/单侧独有，独有项进分歧队列。"""
    a_dir, b_dir, out_dir = Path(a_dir), Path(b_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    res: dict[str, dict] = {}
    for layer in WINDOW_LAYERS:
        fname = f"{layer}.csv"
        a_rows = _read(a_dir / fname) if (a_dir / fname).exists() else []
        b_rows = _read(b_dir / fname) if (b_dir / fname).exists() else []
        if not a_rows and not b_rows:
            res[layer] = {"agreed": 0, "only_a": 0, "only_b": 0,
                          "disagreement_rate": None}
            continue
        if layer == "statements":                       # 组号先经各侧 mentions 对齐
            a_m = _read(a_dir / "mentions.csv") if (a_dir / "mentions.csv").exists() else []
            b_m = _read(b_dir / "mentions.csv") if (b_dir / "mentions.csv").exists() else []
            keyfn_a = _statement_key(_group_canon(a_m))
            keyfn_b = _statement_key(_group_canon(b_m))
        else:
            keyfn_a = keyfn_b = _WINDOW_KEY[layer]
        a_keys = {keyfn_a(r): r for r in a_rows}
        b_keys = {keyfn_b(r): r for r in b_rows}
        agreed = len(set(a_keys) & set(b_keys))
        only_a = [a_keys[k] for k in set(a_keys) - set(b_keys)]
        only_b = [b_keys[k] for k in set(b_keys) - set(a_keys)]
        cols = list(a_rows[0].keys()) if a_rows else list(b_rows[0].keys())
        side_rows = ([{**r, "side": "a"} for r in only_a]
                     + [{**r, "side": "b"} for r in only_b])
        _write(out_dir / f"disputes-windows-{layer}.csv", cols + ["side"], side_rows)
        total = agreed + len(only_a) + len(only_b)
        res[layer] = {"agreed": agreed, "only_a": len(only_a), "only_b": len(only_b),
                      "disagreement_rate": round(
                          (len(only_a) + len(only_b)) / total, 6) if total else None}
    return res
