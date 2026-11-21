"""关系派生器（schema v2，2026-11-20）：独立 relations 标注层取消后，
关系金标 = 从窗口 statements 派生的视图（spec §5.4 关系口径随之重述——
关系 recall 是断言 recall × 端点链接率的派生视图，论文如实声明）。

派生规则（机械、可审计）：
- 关系主张 = subj 与 obj 均为段内组引用（E 码）的 statement → 派生一条边，
  端点表面形式取组内首个 mention 文本，qualifiers 随行继承；
- 属性主张（obj 为属性值字面）与端点无效行不派生，全部计数披露——
  这是链接损耗率的出处（方法论审查的 DocRED 防御：宁披露不掩盖）；
- pred=unmapped 的关系主张照常派生（pred 空、pred_free 保留），单列计数
  供 1a 人工优先处理（谓词表覆盖边界的信号，不硬塞不静默丢）；
- 方向不在本层判定（无 KU/类型信息），由 1a 审定经 predicates.
  decide_direction 或匹配协议处理。

消费方：0c 空跑（对 v0 草稿跑派生喂评分链）与 1a（对审定后 statements 派生
出论文数字的关系金标）。输入目录 = 任何含 mentions.csv + statements.csv 的
窗口抽取目录（drafts/<role>/windows-ch<N>/ 或审定合并目录）。
"""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

RELATION_COLUMNS = ["segment_id", "subj_group", "subj_text", "pred",
                    "pred_free", "obj_group", "obj_text", "qualifiers", "span"]

_GROUP_RE = re.compile(r"^E\d+$")


def derive_relations(in_dir, out_csv) -> dict:
    """从窗口抽取目录派生关系视图 CSV；返回披露计数 dict。"""
    in_dir, out_csv = Path(in_dir), Path(out_csv)
    with open(in_dir / "mentions.csv", encoding="utf-8-sig", newline="") as fh:
        mentions = list(csv.DictReader(fh))
    with open(in_dir / "statements.csv", encoding="utf-8-sig", newline="") as fh:
        statements = list(csv.DictReader(fh))

    # 组号 → 组内首个 mention 文本（端点表面形式，人读用）
    first_text: dict[str, str] = {}
    for m in mentions:
        g = str(m.get("entity_group", ""))
        if g and g not in first_text:
            first_text[g] = str(m.get("mention_text", ""))
    groups = set(first_text)

    rows: list[dict] = []
    counts = {"statements": len(statements), "relation_edges": 0,
              "attribute_claims": 0, "invalid_endpoint": 0,
              "unmapped_relations": 0}
    for st in statements:
        s, o = str(st.get("subj", "")), str(st.get("obj", ""))
        if not (_GROUP_RE.fullmatch(s) and s in groups):
            counts["invalid_endpoint"] += 1
            continue
        if _GROUP_RE.fullmatch(o) and o in groups:
            pred, pf = str(st.get("pred", "")), str(st.get("pred_free", ""))
            if pred == "unmapped":
                pred = ""
                counts["unmapped_relations"] += 1
            rows.append({
                "segment_id": st.get("segment_id", ""),
                "subj_group": s, "subj_text": first_text[s],
                "pred": pred, "pred_free": pf,
                "obj_group": o, "obj_text": first_text[o],
                "qualifiers": st.get("qualifiers", ""), "span": st.get("span", "")})
            counts["relation_edges"] += 1
        elif o.strip():
            counts["attribute_claims"] += 1
        else:
            counts["invalid_endpoint"] += 1

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with open(out_csv, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=RELATION_COLUMNS)
        w.writeheader()
        w.writerows(rows)
    # 人工补边出口：两端实体都在段内 mentions 但未被任何关系主张覆盖的组对
    # 不在此机械枚举（会爆炸组合数）——损耗以 invalid_endpoint/属性分流披露，
    # 漏边由 1a 审定对着原文补，本文件只保证"派生了什么、没派生什么"可审计。
    (out_csv.parent / "derive-meta.json").write_text(
        json.dumps(counts, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"derive: {counts}")
    return counts
