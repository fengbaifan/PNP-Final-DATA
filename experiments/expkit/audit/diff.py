"""E2 审计草稿的双通道比对与人工裁决合表。

- diff_audit：按行键逐字段比对两份审计预裁决草稿，产出一致项 merged-<layer>.csv 与带上下文的分歧表
  disputes-<layer>.csv（双侧已一致的字段预填进 human_<字段>，人工只补分歧字段）；
- apply_audit_adjudication：把一致项与人工填妥的分歧裁决合并回写为标准审计表目录，供 scoring.audit_score 读取。

窗口草稿的对齐在 expkit/synth/diff.py。
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from experiments.expkit import inputs
from experiments.expkit.audit import preannotate

CONFIGS = Path(__file__).resolve().parents[2] / "configs"


def diff_audit(a_csv, b_csv, key, fields, layer, out_dir) -> dict:
    """审计抽样表双模型对齐：merged 一致项草稿 + 带原文上下文与人工裁决列的分歧优先队列。"""
    a_csv, b_csv, out_dir = Path(a_csv), Path(b_csv), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    a_rows = inputs.read_csv_rows(a_csv)
    b_rows = inputs.read_csv_rows(b_csv)
    b_by_key = {r[key]: r for r in b_rows}
    base_cols = list((a_rows or b_rows)[0].keys()) if (a_rows or b_rows) else [key]
    ctx_cols = [c for c in base_cols if c != key and c not in fields]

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
                    out[f] = ""
            out["disagree_fields"] = ",".join(differing)
            disputed += 1
            diff_set = set(differing)
            dispute_rows.append({
                key: k,
                "differing_fields": ",".join(differing),
                **{c: row.get(c, "") for c in ctx_cols},
                **{f"a_{f}": row.get(f, "") for f in fields},
                **{f"b_{f}": (other or {}).get(f, "") for f in fields},
                # 双侧已一致的字段自动预填进 human_<f>，人工只需补填分歧字段
                **{
                    f"human_{f}": ("" if (f in diff_set or "missing_side_b" in diff_set) else row.get(f, ""))
                    for f in fields
                },
            })
        merged_rows.append(out)
    for k, other in b_by_key.items():
        if k not in seen_b:
            disputed += 1
            dispute_rows.append({
                key: k,
                "differing_fields": "missing_side_a",
                **{c: other.get(c, "") for c in ctx_cols},
                **{f"a_{f}": "" for f in fields},
                **{f"b_{f}": other.get(f, "") for f in fields},
                **{f"human_{f}": "" for f in fields},
            })

    inputs.write_csv_rows(out_dir / f"merged-{layer}.csv", base_cols + ["disagree_fields"], merged_rows)
    inputs.write_csv_rows(
        out_dir / f"disputes-{layer}.csv",
        [key, "differing_fields"]
        + ctx_cols
        + [f"a_{f}" for f in fields]
        + [f"b_{f}" for f in fields]
        + [f"human_{f}" for f in fields],
        dispute_rows,
    )
    total = agreed + disputed
    return {"agreed": agreed, "disputed": disputed,
            "disagreement_rate": round(disputed / total, 6) if total else None}


def apply_audit_adjudication(
    audit_dir: Path | str,
    synth_dir: Path | str,
    out_dir: Path | str,
    *,
    layers_cfg_path: Path | str | None = None,
    strict: bool = True,
) -> dict[str, dict]:
    """将 E2 五层审计的双模型一致项（merged-<layer>.csv）与人工分歧裁决（disputes-<layer>.csv）
    合并回写为可供 `scoring.audit_score` 直接读取的标准审计表目录。
    """

    adir, sdir, odir = Path(audit_dir), Path(synth_dir), Path(out_dir)
    odir.mkdir(parents=True, exist_ok=True)
    lcfg_file = Path(layers_cfg_path) if layers_cfg_path else (CONFIGS / "layers.json")
    layers_cfg = json.loads(lcfg_file.read_text(encoding="utf-8"))["layers"]
    enums_all = preannotate.adjudication_enums()

    # 若输出到独立目录，同步拷贝 _meta.json 保证 audit_score 母体同源校验通过
    meta_src = adir / "_meta.json"
    meta_dst = odir / "_meta.json"
    if meta_src.is_file() and meta_src.resolve() != meta_dst.resolve():
        shutil.copy2(meta_src, meta_dst)

    summary: dict[str, dict] = {}
    for layer in layers_cfg:
        src_csv = adir / f"{layer}.csv"
        merged_csv = sdir / f"merged-{layer}.csv"
        disputes_csv = sdir / f"disputes-{layer}.csv"
        if not src_csv.is_file() or not merged_csv.is_file():
            continue
        key = layers_cfg[layer]["id"]
        layer_enums = enums_all[layer]
        controlled_fields = preannotate.controlled_fields(layer)

        orig_rows = inputs.read_csv_rows(src_csv)
        orig_cols = list(orig_rows[0].keys()) if orig_rows else [key]
        out_cols = orig_cols + [f for f in layer_enums if f not in orig_cols]

        merged_by_k = {r[key]: r for r in inputs.read_csv_rows(merged_csv)}
        disputes_by_k = {r[key]: r for r in inputs.read_csv_rows(disputes_csv)} if disputes_csv.is_file() else {}

        out_rows: list[dict] = []
        n_agreed = 0
        n_adjudicated = 0
        n_pending = 0
        for row_idx, r in enumerate(orig_rows, start=2):
            k = r[key]
            mrow = merged_by_k.get(k)
            if mrow is None:
                raise ValueError(f"{merged_csv}: 缺少原审计表主键 {key}={k!r}")
            out_r = dict(r)
            disagree_raw = str(mrow.get("disagree_fields") or "").strip()
            if not disagree_raw and k not in disputes_by_k:
                for f in layer_enums:
                    if f in mrow:
                        out_r[f] = mrow[f]
                n_agreed += 1
            else:
                drow = disputes_by_k.get(k, {})
                row_complete = True
                for f, allowed in layer_enums.items():
                    h_val = str(
                        drow.get(f"human_{f}")
                        if f"human_{f}" in drow
                        else drow.get(f, "")
                    ).strip()
                    val = h_val if h_val != "" else str(mrow.get(f, "") or "").strip()
                    if f in controlled_fields:
                        if val not in allowed:
                            row_complete = False
                            if strict:
                                raise ValueError(
                                    f"E2 审计分歧表存在未裁决或取值非法行：{disputes_csv} "
                                    f"主键 {key}={k!r} 字段 human_{f}={val!r}（合法值：{allowed}）"
                                )
                    out_r[f] = val
                if row_complete:
                    n_adjudicated += 1
                else:
                    n_pending += 1
            out_rows.append(out_r)

        inputs.write_csv_rows(odir / f"{layer}.csv", out_cols, out_rows)
        summary[layer] = {
            "total": len(out_rows),
            "agreed_auto": n_agreed,
            "disputes_adjudicated": n_adjudicated,
            "disputes_pending": n_pending,
        }
    return summary
