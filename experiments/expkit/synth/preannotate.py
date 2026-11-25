"""草稿审定链预标注（spec §4.2 合成阶段，2026-11-24 升级为 Schema v3）：
- fill_audit：审计抽样表逐行填 LLM 裁决草稿；枚举校验不过带错误反馈重试一次；
- extract_windows：原文窗口逐段穷尽抽取（Schema v3）：
  1. 废除 LLM 自数行号，改为逐字子串输出（text + 可选 occurrence / left_context），
     在 make_extract_check 校验环内由 grounding.resolve_substring_offset 确定性反算
     [start_char, end_char) 与物理行号 span；无法接地的改写/幻觉文本当场触发反馈重试！
  2. 注入 v12 单向规范谓词及 (domain -> range) 判别定义（GoLLIE 范式）；
  3. 显式提取 statement_kind (relational / attribute) 与双层受控限定
     （认识论层 polarity / modality / attribution + 范围层 time / role / scope）。
  4. 支持可选 JSON Schema 原生结构化输出透传，保持有界线程池并发与任务级断点恢复。
"""
from __future__ import annotations

import csv
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from experiments.expkit.entity_types import ENTITY_TYPE_LABELS, MENTION_TYPE_ALLOWED
from experiments.expkit.match.predicates import (
    load as load_predicate_table,
    prompt_glossary_lines,
)
from experiments.expkit.runtime import jsonio
from experiments.expkit.synth import grounding

CONFIGS = Path(__file__).resolve().parents[2] / "configs"
PROMPTS = CONFIGS / "prompts" / "preannotate"

PRONOUNS = frozenset({
    "he", "she", "it", "they", "we", "you", "i", "who", "whom", "him",
    "her", "them", "his", "hers", "its", "their", "theirs", "this",
    "that", "these", "those", "one",
})

EXTRACT_COLUMNS = {
    "mentions": [
        "segment_id", "mention_text", "mention_type", "entity_group",
        "start_char", "end_char", "span",
    ],
    "statements": [
        "segment_id", "statement_kind", "text", "subj", "obj", "pred", "pred_free",
        "polarity", "modality", "attribution", "time", "role", "scope",
        "qualifiers", "start_char", "end_char", "span",
    ],
}

VALID_POLARITIES = {"affirmed", "negated"}
VALID_MODALITIES = {"stated", "uncertain", "attributed_claim", "hypothetical"}

EXTRACT_JSON_SCHEMA = {
    "type": "object",
    "required": ["mentions", "statements"],
    "additionalProperties": False,
    "properties": {
        "mentions": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["text", "type", "entity_group"],
                "additionalProperties": True,
                "properties": {
                    "text": {"type": "string"},
                    "type": {"type": "string"},
                    "entity_group": {"type": "string"},
                    "occurrence": {"type": "integer"},
                    "left_context": {"type": "string"},
                },
            },
        },
        "statements": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["text", "subj", "obj", "pred", "pred_free"],
                "additionalProperties": True,
                "properties": {
                    "text": {"type": "string"},
                    "subj": {"type": "string"},
                    "obj": {"type": "string"},
                    "pred": {"type": "string"},
                    "pred_free": {"type": "string"},
                    "qualifiers": {"type": "object"},
                },
            },
        },
    },
}

_GROUP_RE = re.compile(r"^E\d+$")
_SPAN_RE = re.compile(r"L(\d+)-L(\d+)")


def _predicates_line() -> str:
    """生成带 (domain -> range) 与简明中文释义的 v12 谓词清单。"""
    return prompt_glossary_lines(CONFIGS / "predicates.json", lang="zh")


def _enums() -> dict[str, dict[str, list[str]]]:
    return json.loads((CONFIGS / "preannotate.json").read_text(encoding="utf-8"))


def diff_fields(layer: str) -> list[str]:
    return [f for f, v in _enums()[layer].items() if v != [""]]


_COST_LOCK = threading.Lock()


def _cost(client, usage, cost_path: Path, stage: str, seconds: float,
          run_id: str = "synth") -> None:
    row = client.cost_row(usage, system="synth", run_id=run_id,
                          stage=stage, seconds=round(seconds, 3))
    row.setdefault("system", "synth")
    with _COST_LOCK:
        with open(cost_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _call_client_chat(client, messages: list[dict], json_schema: dict | None = None):
    if json_schema is not None:
        try:
            return client.chat(messages, json_schema=json_schema)
        except TypeError:
            return client.chat(messages)
    return client.chat(messages)


def _chat_until_ok(client, prompt: str, check, retries: int,
                   json_schema: dict | None = None):
    """统一「带错误反馈重试」的调用：chat → 解析 JSON → check(obj)。"""
    messages: list[dict] = [{"role": "user", "content": prompt}]
    problems: list[str] | None = None
    accepted = None
    usage_sum: dict = {}
    elapsed = 0.0
    for attempt in range(retries + 1):
        t0 = time.monotonic()
        reply, usage = _call_client_chat(client, messages, json_schema=json_schema)
        elapsed += time.monotonic() - t0
        for k, v in usage.items():
            usage_sum[k] = usage_sum.get(k, 0) + v
        try:
            obj = jsonio.extract_json_object(reply)
        except (ValueError, json.JSONDecodeError) as exc:
            problems, accepted = [f"输出无法解析为 JSON 对象（{exc}）"], None
        else:
            problems, accepted = check(obj)
        if not problems:
            return accepted, None, dict(usage_sum), elapsed
        if attempt < retries:
            messages = messages + [
                {"role": "assistant", "content": reply},
                {"role": "user", "content":
                    "以下问题需修正：" + "；".join(problems)
                    + "。只输出要求的 JSON，不要任何其他文字。"},
            ]
    return accepted, problems, dict(usage_sum), elapsed


class _ProgressLog:
    """任务级断点日志（spec 2026-11-21 §2.3）。"""

    def __init__(self, path):
        self.path = Path(path)
        self.done: dict[str, dict] = {}
        if self.path.exists():
            with open(self.path, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(rec, dict) and "key" in rec:
                        self.done[str(rec["key"])] = rec
        self._lock = threading.Lock()

    def record(self, key, accepted, problems, usage, seconds) -> None:
        rec = {"key": str(key), "accepted": accepted, "problems": problems,
               "usage": usage, "seconds": round(seconds, 3)}
        with self._lock:
            if self.path.exists() and self.path.stat().st_size:
                with open(self.path, "rb") as fh:
                    fh.seek(-1, 2)
                    tail_is_newline = fh.read(1) == b"\n"
                if not tail_is_newline:
                    with open(self.path, "a", encoding="utf-8") as fh:
                        fh.write("\n")
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self.done[str(key)] = rec


def _run_pool(items: list, work, concurrency: int) -> None:
    if not items:
        return
    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futures = [pool.submit(work, it) for it in items]
        first_exc: Exception | None = None
        try:
            for fut in futures:
                try:
                    fut.result()
                except Exception as exc:
                    if first_exc is None:
                        first_exc = exc
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        if first_exc is not None:
            raise first_exc


def fill_audit(sheet_csv, layer: str, client, out_csv, retries: int = 1,
               concurrency: int = 1) -> Path:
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

    progress = _ProgressLog(out_csv.parent / f"{out_csv.stem}.progress.jsonl")
    cost_path = out_csv.parent / "cost.jsonl"

    def work(i: int) -> None:
        prompt = (template.replace("{LAYER}", layer)
                  .replace("{FIELDS}", fields_desc)
                  .replace("{ROW_JSON}", json.dumps(rows[i], ensure_ascii=False)))
        valid, problems, usage, elapsed = _chat_until_ok(
            client, prompt, check, retries)
        _cost(client, usage, cost_path, stage="fill_audit", seconds=elapsed)
        progress.record(str(i), valid, problems, usage, elapsed)

    pending = [i for i in range(len(rows)) if str(i) not in progress.done]
    _run_pool(pending, work, concurrency)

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


def _span_ok(span: str, n_lines: int) -> bool:
    m = _SPAN_RE.fullmatch(str(span).strip())
    return bool(m) and 1 <= int(m.group(1)) <= int(m.group(2)) <= n_lines


def _extract_qualifiers(raw_qual) -> tuple[dict, str, str, str, str, str, str]:
    """从 qualifiers 字典拆出双层受控限定槽位，同时返回干净原字典。"""
    q = dict(raw_qual) if isinstance(raw_qual, dict) else {}
    pol_raw = q.get("polarity")
    if pol_raw == "negated" or q.get("negation") is True or str(q.get("negation", "")).lower() == "true":
        polarity = "negated"
    else:
        polarity = "affirmed"
    mod_raw = str(q.get("modality", "") or "").strip()
    if mod_raw in VALID_MODALITIES:
        modality = mod_raw
    elif q.get("uncertainty") or q.get("speculative"):
        modality = "uncertain"
    else:
        modality = "stated"
    attribution = str(q.get("attribution") or q.get("speaker") or "").strip()
    time_val = str(q.get("time") or q.get("year") or "").strip()
    role_val = str(q.get("role") or "").strip()
    scope_val = str(q.get("scope") or "").strip()
    return q, polarity, modality, attribution, time_val, role_val, scope_val


def make_extract_check(pred_table, seg_text: str | None = None):
    """extract_windows 的结构+接地校验闭包（Schema v3）：
    当提供 seg_text 时，同步验证每条 mention 与 statement 引文必须能在源段内确定性反锚，
    不接地当场作为错误反馈给模型重试。"""

    def check(obj: dict) -> tuple[list[str], dict]:
        problems = []
        mentions = obj.get("mentions") or []
        groups = {str(m.get("entity_group") or m.get("local_group") or "") for m in mentions}
        seen_counts: dict[str, int] = {}

        for it in mentions:
            m_text = str(it.get("text") if it.get("text") is not None else it.get("surface_form", ""))
            it["text"] = m_text
            grp = str(it.get("entity_group") or it.get("local_group") or "")
            it["entity_group"] = grp
            t = str(it.get("type", ""))
            if t and t not in MENTION_TYPE_ALLOWED:
                problems.append(f"mention「{m_text}」的 type「{t}」不在词表内（须为九类之一或 other）")
            if m_text.strip().casefold() in PRONOUNS:
                problems.append(f"mention「{m_text}」是代词——代词回指不列 mention，实体以组内明确表述为准")
            if not _GROUP_RE.fullmatch(grp):
                problems.append(f"mention「{m_text}」entity_group 须为 E 编号")
            if seg_text is not None and m_text.strip() and m_text.strip().casefold() not in PRONOUNS:
                seen_counts[m_text] = seen_counts.get(m_text, 0) + 1
                occ = int(it.get("occurrence") or seen_counts[m_text])
                lctx = str(it.get("left_context") or "")
                hit = grounding.resolve_substring_offset(seg_text, m_text, occurrence=occ, left_context=lctx)
                if hit is None:
                    problems.append(
                        f"mention「{m_text}」未逐字出现在原文段中，请原样复制原文子串不得改写"
                    )

        for st in obj.get("statements") or []:
            raw_quote = str(st.get("text") if st.get("text") is not None else st.get("evidence_quote", ""))
            st["text"] = raw_quote
            n = (raw_quote or "…")[:30]
            s, o = str(st.get("subj", "")), str(st.get("obj", ""))
            if not _GROUP_RE.fullmatch(s) or s not in groups:
                problems.append(f"断言「{n}」subj「{s}」须为段内 mention 的 entity_group 编号")
            if not o.strip():
                problems.append(f"断言「{n}」obj 为空——关系填对方实体编号，属性填明确属性值")
            elif _GROUP_RE.fullmatch(o) and o not in groups:
                problems.append(f"断言「{n}」obj「{o}」不是段内已知编号")
            p, pf = str(st.get("pred", "")), str(st.get("pred_free", ""))
            if p != "unmapped" and p not in pred_table:
                problems.append(f"断言「{n}」pred「{p}」不在规范谓词表（属性或无相容项关系用 unmapped + pred_free）")
            if (p == "unmapped") != bool(pf.strip()):
                problems.append(f"断言「{n}」pred_free 应仅在与 unmapped 配对时非空")
            if seg_text is not None and raw_quote.strip():
                hit = grounding.resolve_substring_offset(seg_text, raw_quote, occurrence=1)
                if hit is None:
                    problems.append(
                        f"断言引文「{n}」未逐字出现在原文段中，text 须原样截取支持该断言的原句切片"
                    )
        return problems, obj

    return check


def extract_windows(windows_csv, client, out_dir, retries: int = 1,
                    concurrency: int = 1) -> Path:
    """原文窗口逐段穷尽抽取（Schema v3：确定性字符偏移反锚 + 双层受控限定）。"""
    windows_csv = Path(windows_csv)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    template = (PROMPTS / "extract.md").read_text(encoding="utf-8")
    types_line = "/".join(ENTITY_TYPE_LABELS)
    preds_line = _predicates_line()
    pred_table = load_predicate_table(CONFIGS / "predicates.json")
    progress = _ProgressLog(out_dir / "_progress.jsonl")

    with open(windows_csv, encoding="utf-8-sig", newline="") as fh:
        windows = list(csv.DictReader(fh))

    def work(seg: dict) -> None:
        seg_text = seg["text"]
        prompt = (template.replace("{TEXT}", seg_text)
                  .replace("{TYPES}", types_line)
                  .replace("{PREDS}", preds_line))
        check = make_extract_check(pred_table, seg_text=seg_text)
        obj, problems, usage, elapsed = _chat_until_ok(
            client, prompt, check, retries, json_schema=EXTRACT_JSON_SCHEMA)
        _cost(client, usage, out_dir / "cost.jsonl", stage="extract_windows",
              seconds=elapsed)
        if problems is not None and obj is None:
            raise ValueError(f"段 {seg['segment_id']} JSON 解析重试用尽：{problems}")
        progress.record(str(seg["segment_id"]), obj, problems, usage, elapsed)

    pending = [w for w in windows if str(w["segment_id"]) not in progress.done]
    _run_pool(pending, work, concurrency)

    bufs: dict[str, list[dict]] = {k: [] for k in EXTRACT_COLUMNS}
    ungrounded_mentions = 0
    ungrounded_statements = 0
    invalid_counts = {"type": 0, "pronoun": 0, "subj": 0, "obj": 0,
                      "pred": 0, "pred_free": 0}

    for row in windows:
        seg_text = row["text"]
        base_line = int(row.get("line_start") or 1)
        obj = progress.done[str(row["segment_id"])]["accepted"] or {}
        mentions_raw = obj.get("mentions") or []
        groups = {str(m.get("entity_group") or m.get("local_group") or "") for m in mentions_raw}
        seen_occ: dict[str, int] = {}

        for m in mentions_raw:
            text = str(m.get("text") if m.get("text") is not None else m.get("surface_form", ""))
            if text.strip().casefold() in PRONOUNS:
                invalid_counts["pronoun"] += 1
                continue
            mtype = str(m.get("type", ""))
            if mtype and mtype not in MENTION_TYPE_ALLOWED:
                invalid_counts["type"] += 1
                mtype = ""
            seen_occ[text] = seen_occ.get(text, 0) + 1
            occ = int(m.get("occurrence") or seen_occ[text])
            lctx = str(m.get("left_context") or "")
            hit = grounding.resolve_substring_offset(seg_text, text, occurrence=occ, left_context=lctx)
            if hit is not None:
                s_char, e_char, exact_slice = hit
                span = grounding.char_span_to_line_span(seg_text, s_char, e_char, base_line=base_line)
                text_out = exact_slice
                sc_str, ec_str = str(s_char), str(e_char)
            else:
                ungrounded_mentions += 1
                text_out = text
                sc_str = ec_str = span = ""
            bufs["mentions"].append({
                "segment_id": row["segment_id"],
                "mention_text": text_out,
                "mention_type": mtype,
                "entity_group": str(m.get("entity_group") or m.get("local_group") or ""),
                "start_char": sc_str,
                "end_char": ec_str,
                "span": span,
            })

        for st in obj.get("statements") or []:
            quote = str(st.get("text") if st.get("text") is not None else st.get("evidence_quote", ""))
            s, o = str(st.get("subj", "")), str(st.get("obj", ""))
            p, pf = str(st.get("pred", "")), str(st.get("pred_free", ""))
            if not (_GROUP_RE.fullmatch(s) and s in groups):
                invalid_counts["subj"] += 1
                s = ""
            if not o.strip() or (_GROUP_RE.fullmatch(o) and o not in groups):
                invalid_counts["obj"] += 1
                o = ""
            if p != "unmapped" and p not in pred_table:
                invalid_counts["pred"] += 1
                p = ""
            if (p == "unmapped") != bool(pf.strip()):
                invalid_counts["pred_free"] += 1
            st_kind = "relational" if (_GROUP_RE.fullmatch(o) and o in groups) else "attribute"
            q_dict, pol, mod, attr, t_val, r_val, sc_val = _extract_qualifiers(st.get("qualifiers"))

            hit = grounding.resolve_substring_offset(seg_text, quote, occurrence=1)
            if hit is not None:
                s_char, e_char, _ = hit
                span = grounding.char_span_to_line_span(seg_text, s_char, e_char, base_line=base_line)
                sc_str, ec_str = str(s_char), str(e_char)
            else:
                ungrounded_statements += 1
                sc_str = ec_str = span = ""

            bufs["statements"].append({
                "segment_id": row["segment_id"],
                "statement_kind": st_kind,
                "text": quote,
                "subj": s,
                "obj": o,
                "pred": p,
                "pred_free": pf,
                "polarity": pol,
                "modality": mod,
                "attribution": attr,
                "time": t_val,
                "role": r_val,
                "scope": sc_val,
                "qualifiers": json.dumps(q_dict, ensure_ascii=False),
                "start_char": sc_str,
                "end_char": ec_str,
                "span": span,
            })

    for layer, cols in EXTRACT_COLUMNS.items():
        with open(out_dir / f"{layer}.csv", "w", encoding="utf-8-sig", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=cols)
            w.writeheader()
            w.writerows(bufs[layer])
    (out_dir / "_meta.json").write_text(json.dumps(
        {
            "schema_version": "v3",
            "segments": len(windows),
            "span_out_of_range": ungrounded_mentions + ungrounded_statements,
            "ungrounded_mentions": ungrounded_mentions,
            "ungrounded_statements": ungrounded_statements,
            "invalid": invalid_counts,
        },
        ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"extract_windows[v3]: {len(windows)} 段（并发 {concurrency}，"
          f"断点跳过 {len(windows) - len(pending)} 段），"
          f"未接地 mention {ungrounded_mentions} / statement {ungrounded_statements}，"
          f"重试后仍非法 {sum(invalid_counts.values())} 处 {invalid_counts}")
    return out_dir
