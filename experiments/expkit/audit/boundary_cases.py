"""E1 实体边界案例研究台账辅助工具（对应 `experiments/protocols/e1-boundary-case-study.md`）。

严格遵守协议边界：只负责 §2 第 1 步的机械抽取建草表（`extract`）与 §4/§7 的硬性门禁校验（`validate`），
不做自动填卡、不产出系统间边界错误率比较。

用法：
  python -m experiments.expkit.audit.boundary_cases extract \\
      --process-dir 03-processing/patrons-and-painters-full-book-s2/process \\
      --out experiments/data/output/reports/boundary-cases-draft.csv

  python -m experiments.expkit.audit.boundary_cases validate \\
      --ledger experiments/data/output/reports/boundary-cases.csv \\
      [--prose 07-paper/README.md]
"""
from __future__ import annotations

import argparse
import csv
import re
import sys
from collections import Counter
from pathlib import Path

from experiments.expkit.freeze import inputs

CASE_COLUMNS = (
    "case_id",
    "type",
    "candidates",
    "decision",
    "rival_reading",
    "evidence",
    "rationale",
    "artifact",
    "falsifier",
    "source",
)

VALID_TYPES = ("T1", "T2", "T3", "T4", "T5", "T6", "T7")
REQUIRED_MIN_TOTAL = 40
REQUIRED_TYPES_MIN_3 = ("T1", "T2", "T3", "T4", "T5", "T6")
VALID_DECISIONS = frozenset({
    "keep_separate",
    "merge",
    "reuse_existing",
    "register_new",
    "exclude",
})

_ASSIGN_RE = re.compile(
    r'^(KU_ID|CARD_REL|GROUP|PROCESS_REF|CARD_PROCESS_REF)\s*=\s*[f]?["\']([^"\']+)["\']',
    re.MULTILINE,
)
_SEG_EVIDENCE_RE = re.compile(
    r"(chp-\d+|0[1-9]_|1\d_|[Ll]\d+|line|p\.\s*\d+|段|行)",
    re.IGNORECASE,
)
_OVERCLAIM_RE = re.compile(
    r"(边界.{0,12}(优于|低于|超越|显著少于)基线|(优于|低于)基线.{0,12}边界)"
)


def _guess_rough_type(script_name: str) -> str:
    """按协议 §3 文件名关键词粗分类型（仅作人工归类初稿提示，空串表示待人工归类）。"""
    low = script_name.lower()
    if any(k in low for k in ("split", "separate", "brothers", "generation", "del_rosso", "cesi")):
        return "T1"
    if any(k in low for k in ("subentry", "subentries", "index")):
        return "T3"
    if any(k in low for k in ("cross_chapter", "chp", "colonna", "blunt")):
        return "T4"
    if any(k in low for k in ("painting", "version", "replica", "crespi", "canaletto", "poussin", "work")):
        return "T5"
    if any(k in low for k in ("palazzo", "chiesa", "church", "chapel", "palace", "capuchin")):
        return "T6"
    if any(k in low for k in ("term", "dealer")):
        return "T7"
    if any(k in low for k in ("existing", "reuse", "merge", "alias")):
        return "T2"
    return ""


def _extract_script_vars(py_path: Path) -> dict[str, str]:
    text = py_path.read_text(encoding="utf-8-sig", errors="replace")
    found = {m.group(1): m.group(2) for m in _ASSIGN_RE.finditer(text)}
    # 展开 f"03-processing/{TASK}/..." 常见模板变量
    task_m = re.search(r'^TASK\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
    task_val = task_m.group(1) if task_m else "patrons-and-painters-full-book-s2"
    return {k: v.replace("{TASK}", task_val) for k, v in found.items()}


def extract_draft_rows(process_dir: Path | str) -> list[dict[str, str]]:
    """扫描 `reconcile_s3_*.py` 生成待人工精填的 10 列边界案例草表。"""
    pdir = Path(process_dir)
    if not pdir.is_dir():
        raise FileNotFoundError(f"process 目录不存在：{pdir}")

    rows: list[dict[str, str]] = []
    type_counters: Counter[str] = Counter()
    for py_file in sorted(pdir.glob("reconcile_s3_*.py")):
        vars_map = _extract_script_vars(py_file)
        rtype = _guess_rough_type(py_file.name)
        tag = rtype or "UNCLASSIFIED"
        type_counters[tag] += 1
        seq = type_counters[tag]
        case_id = f"BC-{rtype}-{seq:02d}" if rtype else f"BC-TBD-{seq:02d}"

        cands = [x for x in (vars_map.get("GROUP"), vars_map.get("KU_ID")) if x]
        artifact = (
            vars_map.get("CARD_REL")
            or vars_map.get("CARD_PROCESS_REF")
            or "04-knowledge/tables/alignment.csv"
        )
        pref = vars_map.get("CARD_PROCESS_REF") or vars_map.get("PROCESS_REF") or ""
        source = f"{py_file.name}" + (f" ({pref})" if pref else "")

        rows.append({
            "case_id": case_id,
            "type": rtype,
            "candidates": "; ".join(cands),
            "decision": "",
            "rival_reading": "",
            "evidence": "",
            "rationale": "",
            "artifact": artifact,
            "falsifier": "",
            "source": source,
        })
    return rows


def write_ledger_csv(rows: list[dict[str, str]], out_path: Path | str) -> Path:
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=list(CASE_COLUMNS), restval="", extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    return out


def validate_ledger(
    ledger_csv: Path | str,
    repo_root: Path | str = inputs.REPO_ROOT,
    *,
    prose_paths: list[Path | str] | None = None,
) -> dict:
    """对照 `e1-boundary-case-study.md` §4 与 §7 执行硬性验收门禁。"""
    lpath = Path(ledger_csv)
    root = Path(repo_root)
    errors: list[str] = []
    if not lpath.is_file():
        return {"ok": False, "errors": [f"台账文件不存在：{lpath}"], "count": 0, "by_type": {}}

    with open(lpath, encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        header = list(reader.fieldnames or [])
        rows = list(reader)

    missing_cols = [c for c in CASE_COLUMNS if c not in header]
    if missing_cols:
        errors.append(f"台账缺少必填列：{', '.join(missing_cols)}")
        return {"ok": False, "errors": errors, "count": len(rows), "by_type": {}}

    if len(rows) < REQUIRED_MIN_TOTAL:
        errors.append(f"台账总条目数 {len(rows)} < 最低要求 {REQUIRED_MIN_TOTAL}")

    seen_ids: set[str] = set()
    by_type: Counter[str] = Counter()
    for idx, r in enumerate(rows, start=2):
        cid = str(r.get("case_id") or "").strip()
        if not cid:
            errors.append(f"第 {idx} 行：case_id 为空")
        elif cid in seen_ids:
            errors.append(f"第 {idx} 行：case_id 重复 {cid!r}")
        seen_ids.add(cid)

        t = str(r.get("type") or "").strip()
        if t not in VALID_TYPES:
            errors.append(f"第 {idx} 行 ({cid})：type={t!r} 非法（须属 {VALID_TYPES}）")
        else:
            by_type[t] += 1

        dec = str(r.get("decision") or "").strip()
        if dec not in VALID_DECISIONS:
            errors.append(f"第 {idx} 行 ({cid})：decision={dec!r} 非法（须属 {sorted(VALID_DECISIONS)}）")

        if not str(r.get("candidates") or "").strip():
            errors.append(f"第 {idx} 行 ({cid})：candidates 为空")

        for req_col in ("rival_reading", "falsifier", "source"):
            if not str(r.get(req_col) or "").strip():
                errors.append(f"第 {idx} 行 ({cid})：{req_col} 为空（协议 §4 硬性必填）")

        rat = str(r.get("rationale") or "").strip()
        if not rat:
            errors.append(f"第 {idx} 行 ({cid})：rationale 为空")
        elif rat in ("依上下文", "根据上下文", "同上"):
            errors.append(f"第 {idx} 行 ({cid})：rationale 不得仅写模糊套话 {rat!r}")

        ev = str(r.get("evidence") or "").strip()
        if not ev:
            errors.append(f"第 {idx} 行 ({cid})：evidence 为空（须含段级出处）")
        elif not _SEG_EVIDENCE_RE.search(ev):
            errors.append(f"第 {idx} 行 ({cid})：evidence 缺少章/段/行号定位锚点：{ev[:60]!r}")

        art = str(r.get("artifact") or "").strip()
        if not art:
            errors.append(f"第 {idx} 行 ({cid})：artifact 为空")
        else:
            rel_file = art.split("#", 1)[0].strip()
            if not rel_file or not (root / rel_file).exists():
                errors.append(f"第 {idx} 行 ({cid})：artifact 路径不存在：{rel_file!r}")

    for req_t in REQUIRED_TYPES_MIN_3:
        if by_type[req_t] < 3:
            errors.append(f"类型 {req_t} 条目数 {by_type[req_t]} < 最低覆盖要求 3 例")

    for p in prose_paths or ():
        pp = Path(p)
        if not pp.is_file():
            errors.append(f"待检文本文件不存在：{pp}")
            continue
        txt = pp.read_text(encoding="utf-8", errors="replace")
        m = _OVERCLAIM_RE.search(txt)
        if m:
            errors.append(f"{pp} 含越界比较措辞 {m.group(0)!r}（B3/6.D3 规定不得写边界处理优于基线）")

    return {
        "ok": not errors,
        "errors": errors,
        "count": len(rows),
        "by_type": dict(sorted(by_type.items())),
    }


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="E1 边界案例研究台账抽取与门禁校验工具")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ext = sub.add_parser("extract", help="从 S3 reconcile 脚本机械抽取待填草表")
    p_ext.add_argument(
        "--process-dir",
        default="03-processing/patrons-and-painters-full-book-s2/process",
    )
    p_ext.add_argument(
        "--out",
        default="experiments/data/output/reports/boundary-cases-draft.csv",
    )

    p_val = sub.add_parser("validate", help="按协议 §4/§7 校验正式边界案例台账")
    p_val.add_argument("--ledger", required=True, help="正式台账 CSV 路径")
    p_val.add_argument("--repo-root", default=str(inputs.REPO_ROOT))
    p_val.add_argument("--prose", nargs="*", default=[], help="可选：检查无'边界优于基线'越界措辞的文档列表")

    args = ap.parse_args(argv)
    if args.cmd == "extract":
        rows = extract_draft_rows(args.process_dir)
        out = write_ledger_csv(rows, args.out)
        print(f"extracted {len(rows)} candidate boundary cases -> {out}")
        return

    res = validate_ledger(args.ledger, repo_root=args.repo_root, prose_paths=args.prose)
    for err in res["errors"]:
        print(f"ERROR: {err}", file=sys.stderr)
    print(f"boundary ledger validation: ok={res['ok']} count={res['count']} by_type={res['by_type']}")
    raise SystemExit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
