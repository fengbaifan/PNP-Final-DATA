"""合成金标预标注（spec §4.2 合成阶段）：双模型独立跑 = 同一函数以
gold_synth_a / gold_synth_b 两角色各调一次，输出分目录（gold/preanno/<role>/）。
- fill_audit：审计层裁决包逐行填充；输出经 preannotate.json 枚举校验，
  非法值带错误反馈重试一次，仍非法该行裁决列留空并计 invalid（不中断整轮）；
- extract_panels：panels 包逐段抽取，三份 CSV 列名钉死（Task 7 diff_panels
  消费同一 schema）：G-ENT=[segment_id,mention_text,mention_type,entity_group,
  span]；G-STMT=[segment_id,text,qualifiers,span]；
  G-REL=[segment_id,subj,predicate,obj,span]。
  段内 span 越界（超段行数）按空串处理并计数。
成本行写 out 同目录 cost.jsonl（system="preanno"）。
JSON 解析：expkit/jsonio.py 的 extract_json_object（围栏容忍 + 首对象
brace 匹配，与 scoring/judges.extract_json 同算法；不 import runners）。
"""
from __future__ import annotations

import csv
import json
import re
import time
from pathlib import Path

from experiments.expkit.runtime import jsonio
CONFIGS = Path(__file__).resolve().parents[2] / "configs"
PROMPTS = CONFIGS / "prompts" / "preannotate"

EXTRACT_COLUMNS = {
    "G-ENT": ["segment_id", "mention_text", "mention_type", "entity_group", "span"],
    "G-STMT": ["segment_id", "text", "qualifiers", "span"],
    "G-REL": ["segment_id", "subj", "predicate", "obj", "span"],
}


def _enums() -> dict[str, dict[str, list[str]]]:
    return json.loads((CONFIGS / "preannotate.json").read_text(encoding="utf-8"))


def _cost(client, usage, cost_path: Path, stage: str, seconds: float,
          run_id: str = "preanno") -> None:
    # 真实 ChatClient.cost_row 契约：(usage, system, run_id, stage, seconds)；
    # 测试 FakeClient 为 (usage, **kw)——关键字调用两侧兼容。
    row = client.cost_row(usage, system="preanno", run_id=run_id,
                          stage=stage, seconds=round(seconds, 3))
    row.setdefault("system", "preanno")
    with open(cost_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _ask_json(client, prompt: str, retries: int) -> tuple[dict, object, float]:
    """chat → extract_json_object；解析失败带错误反馈重试。返回 (对象, usage, 秒)。"""
    messages: list[dict] = [{"role": "user", "content": prompt}]
    last_err: Exception | None = None
    usage = None
    elapsed = 0.0
    for _ in range(retries + 1):
        t0 = time.monotonic()
        reply, usage = client.chat(messages)
        elapsed += time.monotonic() - t0
        try:
            return jsonio.extract_json_object(reply), usage, elapsed
        except (ValueError, json.JSONDecodeError) as exc:
            last_err = exc
            messages = messages + [
                {"role": "assistant", "content": reply},
                {"role": "user", "content":
                    f"上一次输出无法解析为 JSON 对象（{exc}）。只输出要求的 JSON，"
                    "不要任何其他文字。"},
            ]
    raise ValueError(f"JSON 解析重试用尽：{last_err}")


def fill_audit(packet_csv, layer: str, client, out_csv, retries: int = 1) -> Path:
    """审计层逐行填充：preannotate.json 枚举校验 + 非法重试一次（仍非法留空计数）。"""
    packet_csv = Path(packet_csv)
    out_csv = Path(out_csv)
    enums = _enums()[layer]
    template = (PROMPTS / "audit.md").read_text(encoding="utf-8")
    fields_desc = "\n".join(
        f"- {f}: {' | '.join(v) if v != [''] else '（自由文本）'}"
        for f, v in enums.items())

    with open(packet_csv, encoding="utf-8-sig", newline="") as fh:
        dr = csv.DictReader(fh)
        packet_cols = list(dr.fieldnames or [])
        rows = list(dr)
    new_cols = [f for f in enums if f not in packet_cols]

    invalid_total = 0
    out_rows: list[dict] = []
    for row in rows:
        prompt = (template.replace("{LAYER}", layer)
                  .replace("{FIELDS}", fields_desc)
                  .replace("{ROW_JSON}", json.dumps(row, ensure_ascii=False)))
        valid: dict[str, str] = {}
        usage = None
        elapsed = 0.0
        for attempt in range(retries + 1):
            t0 = time.monotonic()
            reply, usage = client.chat([{"role": "user", "content": prompt}]
                                       if attempt == 0 else followup)
            elapsed += time.monotonic() - t0
            obj = jsonio.extract_json_object(reply)
            got = obj.get("values") if isinstance(obj.get("values"), dict) else obj
            bad = [f for f, v in got.items()
                   if f in enums and str(v) not in enums[f]]
            if not bad:
                valid = {f: str(v) for f, v in got.items() if f in enums}
                break
            if attempt < retries:               # 带非法值反馈重试一次
                followup = [
                    {"role": "user", "content": prompt},
                    {"role": "assistant", "content": reply},
                    {"role": "user", "content":
                     f"以下字段值非法：{', '.join(bad)}。请只输出合法值。"},
                ]
            else:                               # 重试用尽：非法字段留空并计数
                invalid_total += len(bad)
                valid = {f: str(v) for f, v in got.items()
                         if f in enums and f not in bad}
        _cost(client, usage, out_csv.parent / "cost.jsonl", stage="fill_audit",
              seconds=elapsed)
        out = dict(row)
        out.update(valid)                       # 缺席/非法字段保持原值（新列即空）
        out_rows.append(out)

    with open(out_csv, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=packet_cols + new_cols)
        w.writeheader()
        w.writerows(out_rows)
    print(f"fill_audit[{layer}]: {len(out_rows)} 行，"
          f"重试用尽后仍非法字段 {invalid_total} 个")
    return out_csv


_SPAN_RE = re.compile(r"L(\d+)-L(\d+)")


def _span_ok(span: str, n_lines: int) -> bool:
    m = _SPAN_RE.fullmatch(str(span).strip())
    return bool(m) and 1 <= int(m.group(1)) <= int(m.group(2)) <= n_lines


def extract_panels(panel_csv, client, out_dir, retries: int = 1) -> Path:
    """panels 包逐段抽取 → 三份钉死列名的 CSV（Task 7 diff_panels 消费）。"""
    panel_csv = Path(panel_csv)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    template = (PROMPTS / "extract.md").read_text(encoding="utf-8")
    with open(panel_csv, encoding="utf-8-sig", newline="") as fh:
        panels = list(csv.DictReader(fh))

    bufs: dict[str, list[dict]] = {k: [] for k in EXTRACT_COLUMNS}
    span_out_of_range = 0
    for row in panels:
        obj, usage, elapsed = _ask_json(
            client, template.replace("{TEXT}", row["text"]), retries)
        _cost(client, usage, out_dir / "cost.jsonl", stage="extract_panels",
              seconds=elapsed)
        n_lines = len(row["text"].splitlines())
        for key, layer, mk in (
                ("mentions", "G-ENT",
                 lambda it: {"segment_id": row["segment_id"],
                             "mention_text": it.get("text", ""),
                             "mention_type": it.get("type", ""),
                             "entity_group": it.get("entity_group", "")}),
                ("statements", "G-STMT",
                 lambda it: {"segment_id": row["segment_id"],
                             "text": it.get("text", ""),
                             "qualifiers": it.get("qualifiers", "")}),
                ("relations", "G-REL",
                 lambda it: {"segment_id": row["segment_id"],
                             "subj": it.get("subj", ""),
                             "predicate": it.get("predicate", ""),
                             "obj": it.get("obj", "")})):
            for item in obj.get(key) or []:
                span = str(item.get("span", ""))
                if not _span_ok(span, n_lines):
                    span = ""
                    span_out_of_range += 1
                bufs[layer].append({**mk(item), "span": span})

    for layer, cols in EXTRACT_COLUMNS.items():
        with open(out_dir / f"{layer}-panels-extracted.csv", "w",
                  encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            w.writerows(bufs[layer])
    (out_dir / "_meta.json").write_text(json.dumps(
        {"segments": len(panels), "span_out_of_range": span_out_of_range},
        ensure_ascii=False), encoding="utf-8")
    print(f"extract_panels: {len(panels)} 段，span 越界 {span_out_of_range} 处")
    return out_dir
