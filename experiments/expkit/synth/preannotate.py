"""草稿审定链预标注（spec §4.2 合成阶段）：双模型独立跑 = 同一函数以
draft_a / draft_b 两角色各调一次，输出分目录（drafting/drafts/<role>/）。
- fill_audit：审计抽样表逐行填 LLM 裁决草稿（LLM as a judge 成分，人工后审定）；
  输出经 preannotate.json 枚举校验，
  非法值带错误反馈重试一次，仍非法该字段留空并计 invalid（不中断整轮）；
- extract_windows：原文窗口逐段穷尽抽取，两层 CSV 列名钉死（diff.diff_windows
  消费同一 schema）——2026-11-20 schema v2（用户裁决，见 README 草稿审定链注记）：
  mentions=[segment_id,mention_text,mention_type,entity_group,span]；
  statements=[segment_id,text,subj,obj,pred,pred_free,qualifiers,span]。
  提取目标=实体/关系/属性/限定（提示词定稿语义准则：subj 必须特定实体；
  关系 obj=组引用、属性 obj=明确属性值；评价/描绘/无实体主语不提取）；
  独立 relations 标注层取消，关系金标改由 synth/deriver 从 statements 派生。
  输出校验（词表外重试一次，仍非法置空/保留并计数入 _meta.json）：
  type 枚举（九类+other）、subj 须组引用且存在、obj 须组引用或非空属性值、
  pred 枚举（98 表+unmapped）、pred_free 仅 unmapped 时非空、mention 代词拦截。
  段内 span 越界（超段行数）按空串处理并计数。
成本行写 out 同目录 cost.jsonl（system="synth"）。
JSON 解析：expkit/runtime/jsonio.py 的 extract_json_object（围栏容忍 + 首对象
brace 匹配，与 scoring/judges.extract_json 同算法；不 import runners）。
"""
from __future__ import annotations

import csv
import json
import re
import time
from pathlib import Path

from experiments.expkit.entity_types import ENTITY_TYPE_LABELS, MENTION_TYPE_ALLOWED
from experiments.expkit.match.predicates import load as load_predicate_table
from experiments.expkit.runtime import jsonio

CONFIGS = Path(__file__).resolve().parents[2] / "configs"
PROMPTS = CONFIGS / "prompts" / "preannotate"

#: mention text 代词拦截表（校验用；提示词同口径）
PRONOUNS = frozenset({
    "he", "she", "it", "they", "we", "you", "i", "who", "whom", "him",
    "her", "them", "his", "hers", "its", "their", "theirs", "this",
    "that", "these", "those", "one",
})

EXTRACT_COLUMNS = {
    "mentions": ["segment_id", "mention_text", "mention_type", "entity_group", "span"],
    "statements": ["segment_id", "text", "subj", "obj", "pred", "pred_free",
                   "qualifiers", "span"],
}

_GROUP_RE = re.compile(r"^E\d+$")


def _predicates_line() -> str:
    table = load_predicate_table(CONFIGS / "predicates.json")
    return ", ".join(sorted(table))


def _enums() -> dict[str, dict[str, list[str]]]:
    return json.loads((CONFIGS / "preannotate.json").read_text(encoding="utf-8"))


def diff_fields(layer: str) -> list[str]:
    """该层参与双模型比对的裁决字段 = 枚举字段（自由文本字段不比对，
    否则备注差异会虚增分歧数）。"""
    return [f for f, v in _enums()[layer].items() if v != [""]]


def _cost(client, usage, cost_path: Path, stage: str, seconds: float,
          run_id: str = "synth") -> None:
    # 真实 ChatClient.cost_row 契约：(usage, system, run_id, stage, seconds)；
    # 测试 FakeClient 为 (usage, **kw)——关键字调用两侧兼容。
    row = client.cost_row(usage, system="synth", run_id=run_id,
                          stage=stage, seconds=round(seconds, 3))
    row.setdefault("system", "synth")
    with open(cost_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _chat_until_ok(client, prompt: str, check, retries: int):
    """统一「带错误反馈重试」的调用：chat → 解析 JSON → check(obj)。

    check(obj) 返回 (problems, accepted)：problems 为空列表表示通过，
    accepted 为接受值；problems 每项一句话（用于反馈给模型）。
    解析失败视作 problem。返回 (accepted, final_problems, usage, 秒)：
    final_problems 为 None 表示通过（未耗尽重试）；非 None 表示重试
    用尽后仍有问题，是否容忍由调用方决定。
    """
    messages: list[dict] = [{"role": "user", "content": prompt}]
    problems: list[str] | None = None
    accepted = None
    usage = None
    elapsed = 0.0
    for attempt in range(retries + 1):
        t0 = time.monotonic()
        reply, usage = client.chat(messages)
        elapsed += time.monotonic() - t0
        try:
            obj = jsonio.extract_json_object(reply)
        except (ValueError, json.JSONDecodeError) as exc:
            problems, accepted = [f"输出无法解析为 JSON 对象（{exc}）"], None
        else:
            problems, accepted = check(obj)
        if not problems:
            return accepted, None, usage, elapsed
        if attempt < retries:
            messages = messages + [
                {"role": "assistant", "content": reply},
                {"role": "user", "content":
                    "以下问题需修正：" + "；".join(problems)
                    + "。只输出要求的 JSON，不要任何其他文字。"},
            ]
    return accepted, problems, usage, elapsed


def fill_audit(sheet_csv, layer: str, client, out_csv, retries: int = 1) -> Path:
    """审计抽样表逐行填充：枚举校验 + 非法重试一次（仍非法留空计数）。"""
    sheet_csv = Path(sheet_csv)
    out_csv = Path(out_csv)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    enums = _enums()[layer]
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

    invalid_total = 0
    out_rows: list[dict] = []
    for row in rows:
        prompt = (template.replace("{LAYER}", layer)
                  .replace("{FIELDS}", fields_desc)
                  .replace("{ROW_JSON}", json.dumps(row, ensure_ascii=False)))
        valid, problems, usage, elapsed = _chat_until_ok(
            client, prompt, check, retries)
        if problems:
            invalid_total += len(problems)
        _cost(client, usage, out_csv.parent / "cost.jsonl", stage="fill_audit",
              seconds=elapsed)
        out = dict(row)
        out.update(valid or {})               # 缺席/非法字段保持原值（新列即空）
        out_rows.append(out)

    with open(out_csv, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=sheet_cols + new_cols)
        w.writeheader()
        w.writerows(out_rows)
    print(f"fill_audit[{layer}]: {len(out_rows)} 行，"
          f"重试用尽后仍非法字段 {invalid_total} 个")
    return out_csv


_SPAN_RE = re.compile(r"L(\d+)-L(\d+)")


def _span_ok(span: str, n_lines: int) -> bool:
    m = _SPAN_RE.fullmatch(str(span).strip())
    return bool(m) and 1 <= int(m.group(1)) <= int(m.group(2)) <= n_lines


def make_extract_check(pred_table):
    """extract_windows 的结构校验闭包（供 _chat_until_ok 与真实 API 回归测试
    复用）：问题列表非空即带反馈重试；重试用尽后由调用侧置空/丢行并计数。"""

    def check(obj: dict) -> tuple[list[str], dict]:
        problems = []
        groups = {str(m.get("entity_group")) for m in obj.get("mentions") or []}
        for it in obj.get("mentions") or []:
            t = str(it.get("type", ""))
            if t and t not in MENTION_TYPE_ALLOWED:
                problems.append(f"mention「{it.get('text', '')}」的 type"
                                f"「{t}」不在词表内（须为九类之一或 other）")
            if str(it.get("text", "")).strip().casefold() in PRONOUNS:
                problems.append(f"mention「{it.get('text', '')}」是代词——"
                                "代词回指不列 mention，实体以组内明确表述为准")
            if not _GROUP_RE.fullmatch(str(it.get("entity_group", ""))):
                problems.append(f"mention「{it.get('text', '')}」entity_group"
                                " 须为 E 编号")
        for st in obj.get("statements") or []:
            n = (str(st.get("text", "")) or "…")[:30]
            s, o = str(st.get("subj", "")), str(st.get("obj", ""))
            if not _GROUP_RE.fullmatch(s) or s not in groups:
                problems.append(f"断言「{n}」subj「{s}」须为段内 mention 的"
                                " entity_group 编号")
            if not o.strip():
                problems.append(f"断言「{n}」obj 为空——关系填对方实体编号，"
                                "属性填明确属性值")
            elif _GROUP_RE.fullmatch(o) and o not in groups:
                problems.append(f"断言「{n}」obj「{o}」不是段内已知编号")
            p, pf = str(st.get("pred", "")), str(st.get("pred_free", ""))
            if p != "unmapped" and p not in pred_table:
                problems.append(f"断言「{n}」pred「{p}」不在谓词表"
                                "（属性或无相容项关系用 unmapped + pred_free）")
            if (p == "unmapped") != bool(pf.strip()):
                problems.append(f"断言「{n}」pred_free 应仅在与 unmapped "
                                "配对时非空")
        return problems, obj

    return check


def extract_windows(windows_csv, client, out_dir, retries: int = 1) -> Path:
    """原文窗口逐段穷尽抽取 → 两份钉死列名的 CSV（diff.diff_windows 消费）。"""
    windows_csv = Path(windows_csv)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    template = (PROMPTS / "extract.md").read_text(encoding="utf-8")
    types_line = "/".join(ENTITY_TYPE_LABELS)
    preds_line = _predicates_line()
    pred_table = load_predicate_table(CONFIGS / "predicates.json")
    check = make_extract_check(pred_table)

    with open(windows_csv, encoding="utf-8-sig", newline="") as fh:
        windows = list(csv.DictReader(fh))

    bufs: dict[str, list[dict]] = {k: [] for k in EXTRACT_COLUMNS}
    span_out_of_range = 0
    invalid_counts = {"type": 0, "pronoun": 0, "subj": 0, "obj": 0,
                      "pred": 0, "pred_free": 0}
    for row in windows:
        obj, problems, usage, elapsed = _chat_until_ok(
            client, template.replace("{TEXT}", row["text"])
            .replace("{TYPES}", types_line)
            .replace("{PREDS}", preds_line), check, retries)
        if problems is not None and obj is None:   # 解析失败重试用尽：该段中止
            raise ValueError(f"段 {row['segment_id']} JSON 解析重试用尽：{problems}")
        _cost(client, usage, out_dir / "cost.jsonl", stage="extract_windows",
              seconds=elapsed)
        n_lines = len(row["text"].splitlines())
        groups = {str(m.get("entity_group")) for m in obj.get("mentions") or []}
        for m in obj.get("mentions") or []:
            text, span = str(m.get("text", "")), str(m.get("span", ""))
            if text.strip().casefold() in PRONOUNS:      # 重试后仍代词：丢行计数
                invalid_counts["pronoun"] += 1
                continue
            mtype = str(m.get("type", ""))
            if mtype and mtype not in MENTION_TYPE_ALLOWED:
                invalid_counts["type"] += 1
                mtype = ""
            if not _span_ok(span, n_lines):
                span = ""
                span_out_of_range += 1
            bufs["mentions"].append({
                "segment_id": row["segment_id"], "mention_text": text,
                "mention_type": mtype,
                "entity_group": str(m.get("entity_group", "")), "span": span})
        for st in obj.get("statements") or []:
            span = str(st.get("span", ""))
            if not _span_ok(span, n_lines):
                span = ""
                span_out_of_range += 1
            s, o = str(st.get("subj", "")), str(st.get("obj", ""))
            p, pf = str(st.get("pred", "")), str(st.get("pred_free", ""))
            if not (_GROUP_RE.fullmatch(s) and s in groups):
                invalid_counts["subj"] += 1               # 重试后仍非法：置空计数
                s = ""
            if not o.strip() or (_GROUP_RE.fullmatch(o) and o not in groups):
                invalid_counts["obj"] += 1
                o = ""
            if p != "unmapped" and p not in pred_table:
                invalid_counts["pred"] += 1
                p = ""
            if (p == "unmapped") != bool(pf.strip()):
                invalid_counts["pred_free"] += 1
            bufs["statements"].append({
                "segment_id": row["segment_id"], "text": str(st.get("text", "")),
                "subj": s, "obj": o, "pred": p, "pred_free": pf,
                "qualifiers": json.dumps(st.get("qualifiers") or {},
                                         ensure_ascii=False), "span": span})

    for layer, cols in EXTRACT_COLUMNS.items():
        with open(out_dir / f"{layer}.csv", "w",
                  encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            w.writerows(bufs[layer])
    (out_dir / "_meta.json").write_text(json.dumps(
        {"segments": len(windows), "span_out_of_range": span_out_of_range,
         "invalid": invalid_counts},
        ensure_ascii=False), encoding="utf-8")
    print(f"extract_windows: {len(windows)} 段，span 越界 {span_out_of_range} 处，"
          f"重试后仍非法 {sum(invalid_counts.values())} 处 {invalid_counts}")
    return out_dir
