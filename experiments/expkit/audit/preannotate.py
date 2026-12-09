"""E2 审计抽样表的预裁决：逐行让模型填裁决草稿（LLM as a judge）。

取值不在合法枚举里的，带着错误反馈重试一次；仍非法的留空并计数，不中断整轮。断点续跑恒开。
抽取金标的候选生成（两个模型实体先行各抽一遍）在 expkit/goldbuild/candidates/extract.py；两者共用 expkit/runtime/batch.py 的批量调用件。
"""
from __future__ import annotations

import csv
import json
from pathlib import Path

from experiments.expkit.runtime.batch import ProgressLog, append_cost_row, chat_until_ok, run_pool

CONFIGS = Path(__file__).resolve().parents[2] / "configs"
PROMPTS = CONFIGS / "prompts" / "preannotate"


def adjudication_enums() -> dict[str, dict[str, list[str]]]:
    """各层裁决字段的合法取值（configs/preannotate.json）：字段 → 合法值列表；[""] 表示自由文本。"""
    return json.loads((CONFIGS / "preannotate.json").read_text(encoding="utf-8"))


def controlled_fields(layer: str) -> list[str]:
    """这一层里取值受控的裁决字段，不含 audit_note、merge_target 这类自由文本。"""
    return [f for f, v in adjudication_enums()[layer].items() if v != [""]]


def fill_audit(sheet_csv, layer: str, client, out_csv, retries: int = 1,
               concurrency: int = 1) -> Path:
    sheet_csv = Path(sheet_csv)
    out_csv = Path(out_csv)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    enums = adjudication_enums()[layer]
    template = (PROMPTS / "audit.md").read_text(encoding="utf-8")
    fields_desc = "\n".join(
        f"- {f}: {' | '.join(v) if v != [''] else '（自由文本）'}"
        for f, v in enums.items())

    def check(obj: dict) -> tuple[list[str], dict]:
        got = obj.get("values") if isinstance(obj.get("values"), dict) else obj
        bad = [f for f, v in got.items()
               if f in enums and str(v) not in enums[f]]
        valid = {f: str(v) for f, v in got.items() if f in enums and f not in bad}
        return ([f"字段 {f} 取值非法" for f in bad], valid)

    with open(sheet_csv, encoding="utf-8-sig", newline="") as fh:
        dr = csv.DictReader(fh)
        sheet_cols = list(dr.fieldnames or [])
        rows = list(dr)
    new_cols = [f for f in enums if f not in sheet_cols]

    progress = ProgressLog(out_csv.parent / f"{out_csv.stem}.progress.jsonl")
    cost_path = out_csv.parent / "cost.jsonl"

    def work(i: int) -> None:
        prompt = (template.replace("{LAYER}", layer)
                  .replace("{FIELDS}", fields_desc)
                  .replace("{ROW_JSON}", json.dumps(rows[i], ensure_ascii=False)))
        valid, problems, usage, elapsed = chat_until_ok(
            client, prompt, check, retries)
        append_cost_row(client, usage, cost_path, stage="fill_audit", seconds=elapsed)
        progress.record(str(i), valid, problems, usage, elapsed)

    pending = [i for i in range(len(rows)) if str(i) not in progress.done]
    run_pool(pending, work, concurrency)

    invalid_total = 0
    out_rows: list[dict] = []
    for i, row in enumerate(rows):
        rec = progress.done[str(i)]
        if rec["problems"]:
            invalid_total += len(rec["problems"])
        out = dict(row)
        out.update(rec["accepted"] or {})
        out_rows.append(out)

    with open(out_csv, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=sheet_cols + new_cols)
        w.writeheader()
        w.writerows(out_rows)
    print(f"fill_audit[{layer}]: {len(out_rows)} 行（并发 {concurrency}，"
          f"断点跳过 {len(rows) - len(pending)} 行），"
          f"重试用尽后仍非法字段 {invalid_total} 个")
    return out_csv
