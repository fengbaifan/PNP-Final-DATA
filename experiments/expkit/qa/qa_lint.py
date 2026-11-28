"""E3 问答题集质量自动审计与清洗工具（QA Lint）。

检查并定位影响 E3 指标准确性的五类题面/答案键风险：
1. `embedded_newline`：题面、`gold_answer` 或 `gold_aliases` 残留 OCR 硬换行（如 `"Mattia\\nPreti"`）；
2. `article_only_alias`：别名带前导 `the ` 但未同步收录去冠词形式；
3. `all_caps_alias`：全大写 OCR 标题别名；
4. `single_multi_answer`：单跳题对应的 `(subj, pred)` 在金标 `relations.csv` 存在多个不同答案实体，但未全部并入 `gold_aliases`；
5. `unsupported_non_person_social`：无据题使用社交谓词（交往/书信/合作）但两端实体均非人物/家族/机构（语义退化题）。
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from experiments.expkit.freeze import inputs

_SOCIAL_KEYWORDS = ("交往", "往来", "合作", "朋友", "师承", "书信", "受雇", "资助", "委托")


def lint_qa_dataset(
    qa_path: Path | str,
    *,
    gold_dir: Path | str | None = None,
) -> dict:
    qpath = Path(qa_path)
    rows = [json.loads(ln) for ln in qpath.read_text(encoding="utf-8").splitlines() if ln.strip()]

    gold_ents: dict[str, dict] = {}
    gold_rels: list[dict] = []
    if gold_dir is not None and Path(gold_dir).is_dir():
        gpath = Path(gold_dir)
        if (gpath / "entities.csv").is_file():
            gold_ents = {r["gold_id"]: r for r in inputs.read_csv_rows(gpath / "entities.csv")}
        if (gpath / "relations.csv").is_file():
            gold_rels = inputs.read_csv_rows(gpath / "relations.csv")

    # 索引金标 (subj_id, pred) -> 所有合法 obj 名称集
    gold_answers_by_sp: dict[tuple[str, str], set[str]] = {}
    for gr in gold_rels:
        s_id, o_id, pred = gr.get("subj", ""), gr.get("obj", ""), gr.get("pred", "")
        if s_id and o_id and pred and o_id in gold_ents:
            oname = (
                gold_ents[o_id].get("canonical_name")
                or gold_ents[o_id].get("name")
                or ""
            ).strip()
            if oname:
                gold_answers_by_sp.setdefault((s_id, pred), set()).add(" ".join(oname.split()))

    issues: list[dict] = []
    counts: dict[str, int] = {}

    def _flag(qid: str, kind: str, detail: str) -> None:
        issues.append({"question_id": qid, "issue": kind, "detail": detail})
        counts[kind] = counts.get(kind, 0) + 1

    for r in rows:
        qid = str(r.get("question_id", "?"))
        qtype = str(r.get("qtype", ""))
        qtext = str(r.get("question", ""))
        gans = str(r.get("gold_answer", ""))
        aliases = [str(x) for x in (r.get("gold_aliases") or [])]

        if any("\n" in x or "\r" in x for x in [qtext, gans, *aliases]):
            _flag(qid, "embedded_newline", f"含硬换行: question/answer/aliases ({gans!r})")

        lower_als = {a.strip().lower() for a in aliases if a.strip()}
        for al in aliases:
            clean = " ".join(al.split())
            if clean.lower().startswith("the ") and len(clean) > 7:
                bare = clean[4:].strip()
                if bare.lower() not in lower_als:
                    _flag(qid, "article_only_alias", f"别名 {clean!r} 缺无冠词形式 {bare!r}")
                    break

        if any(len(a) >= 5 and a.isupper() and any(c.isalpha() for c in a) for a in aliases):
            _flag(qid, "all_caps_alias", f"含全大写 OCR 别名: {aliases}")

        prov = r.get("provenance") or {}
        if qtype == "single" and gold_answers_by_sp:
            subj_id = str(prov.get("subject_id") or prov.get("subj") or "")
            pred = str(prov.get("predicate") or prov.get("pred") or "")
            valid_objs = gold_answers_by_sp.get((subj_id, pred), set())
            if len(valid_objs) > 1:
                missing_objs = [o for o in sorted(valid_objs) if o.lower() not in lower_als]
                if missing_objs:
                    _flag(
                        qid,
                        "single_multi_answer",
                        f"1-to-many 金标共有 {len(valid_objs)} 个有效答案，未纳入 gold_aliases: {missing_objs}",
                    )

        if qtype == "unsupported" and any(k in qtext for k in _SOCIAL_KEYWORDS):
            # 若 provenance 记录了实体类型且两端均是 work/place/term 等非行动主体，提示退化题面
            st = str(prov.get("subj_type") or "").lower()
            ot = str(prov.get("obj_type") or "").lower()
            if st and ot and st not in ("person", "family", "institution") and ot not in ("person", "family", "institution"):
                _flag(qid, "unsupported_non_agent_social", f"非行动主体 ({st}, {ot}) 被询问社交关系: {qtext}")

    return {
        "qa_path": str(qpath),
        "total_questions": len(rows),
        "issue_counts": counts,
        "total_issues": len(issues),
        "issues": issues,
    }


def sanitize_qa_rows(rows: list[dict], *, gold_dir: Path | str | None = None) -> tuple[list[dict], int]:
    """无损规范化清洗（不改语义与题目，仅折叠 OCR 硬换行、补齐去冠词别名与同谓词并列合法金标答案）。"""
    gold_ents: dict[str, dict] = {}
    gold_rels: list[dict] = []
    if gold_dir is not None and Path(gold_dir).is_dir():
        gpath = Path(gold_dir)
        if (gpath / "entities.csv").is_file():
            gold_ents = {r["gold_id"]: r for r in inputs.read_csv_rows(gpath / "entities.csv")}
        if (gpath / "relations.csv").is_file():
            gold_rels = inputs.read_csv_rows(gpath / "relations.csv")

    sibling_aliases_by_sp: dict[tuple[str, str], list[str]] = {}
    for gr in gold_rels:
        s_id, o_id, pred = gr.get("subj", ""), gr.get("obj", ""), gr.get("pred", "")
        if s_id and o_id and pred and o_id in gold_ents:
            ent = gold_ents[o_id]
            bucket = sibling_aliases_by_sp.setdefault((s_id, pred), [])
            for cand in [ent.get("canonical_name", ""), ent.get("name", ""), *str(ent.get("aliases_in_window", "")).split(";")]:
                c = " ".join(str(cand).split()).strip()
                if c and c not in bucket:
                    bucket.append(c)

    fixed = 0
    cleaned: list[dict] = []
    for r in rows:
        nr = json.loads(json.dumps(r, ensure_ascii=False))
        changed = False
        for fld in ("question", "gold_answer"):
            if fld in nr and isinstance(nr[fld], str):
                collapsed = re.sub(r"\s+", " ", nr[fld]).strip()
                if collapsed != nr[fld]:
                    nr[fld] = collapsed
                    changed = True
        if isinstance(nr.get("gold_aliases"), list):
            new_als: list[str] = []
            seen: set[str] = set()
            for a in nr["gold_aliases"]:
                ca = re.sub(r"\s+", " ", str(a)).strip()
                if ca and ca.casefold() not in seen:
                    seen.add(ca.casefold())
                    new_als.append(ca)
                if ca.lower().startswith("the ") and len(ca) > 7:
                    bare = ca[4:].strip()
                    if bare and bare.casefold() not in seen:
                        seen.add(bare.casefold())
                        new_als.append(bare)
            prov = nr.get("provenance") or {}
            if nr.get("qtype") == "single":
                sp = (str(prov.get("subject_id") or prov.get("subj") or ""), str(prov.get("predicate") or prov.get("pred") or ""))
                for extra in sibling_aliases_by_sp.get(sp, ()):
                    if extra.casefold() not in seen:
                        seen.add(extra.casefold())
                        new_als.append(extra)
            if new_als != nr["gold_aliases"]:
                nr["gold_aliases"] = new_als
                changed = True
        if changed:
            fixed += 1
        cleaned.append(nr)
    return cleaned, fixed


def export_unsupported_sheet(
    qa_path: Path | str,
    out_csv: Path | str,
) -> dict:
    """将 qa.jsonl 中的无据题（unsupported）导出为人工原书核验表 CSV。

    人工核对两实体在全书其他章节是否确无交往/直接关系：
    - 确认全书无据：human_verdict 填 `verified_unsupported`
    - 若其他章节实有交往需剔除：human_verdict 填 `drop`
    """
    import csv

    qpath = Path(qa_path)
    ocsv = Path(out_csv)
    ocsv.parent.mkdir(parents=True, exist_ok=True)
    rows = [json.loads(ln) for ln in qpath.read_text(encoding="utf-8").splitlines() if ln.strip()]
    unsup = [r for r in rows if r.get("qtype") == "unsupported"]

    fieldnames = [
        "question_id",
        "question",
        "entity_a_id",
        "entity_b_id",
        "auto_check_rule",
        "human_verdict",
        "notes",
    ]
    sheet_rows: list[dict] = []
    already_verified = 0
    for r in unsup:
        prov = r.get("provenance") or {}
        pair = prov.get("pair") or ["", ""]
        is_ver = bool(prov.get("human_book_verified"))
        if is_ver:
            already_verified += 1
        sheet_rows.append({
            "question_id": r.get("question_id", ""),
            "question": r.get("question", ""),
            "entity_a_id": pair[0] if len(pair) > 0 else "",
            "entity_b_id": pair[1] if len(pair) > 1 else "",
            "auto_check_rule": prov.get("check", ""),
            "human_verdict": "verified_unsupported" if is_ver else "",
            "notes": prov.get("human_note", ""),
        })
    with open(ocsv, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(sheet_rows)
    return {
        "total_unsupported": len(sheet_rows),
        "already_verified": already_verified,
        "sheet_path": str(ocsv),
    }


def apply_unsupported_sheet(
    qa_path: Path | str,
    sheet_csv: Path | str,
    *,
    out_qa_path: Path | str | None = None,
) -> dict:
    """将人工填写的 unsupported_review.csv 回写至 qa.jsonl 与同目录 qa.meta.json。"""
    import csv

    qpath = Path(qa_path)
    target_path = Path(out_qa_path) if out_qa_path else qpath
    rows = [json.loads(ln) for ln in qpath.read_text(encoding="utf-8").splitlines() if ln.strip()]

    verdicts: dict[str, tuple[str, str]] = {}
    with open(sheet_csv, encoding="utf-8-sig", newline="") as fh:
        for row_idx, r in enumerate(csv.DictReader(fh), start=2):
            qid = str(r.get("question_id") or "").strip()
            v = str(r.get("human_verdict") or "").strip().lower()
            note = str(r.get("notes") or "").strip()
            if not qid:
                continue
            if v not in ("verified_unsupported", "drop"):
                raise ValueError(
                    f"无据题核验表第 {row_idx} 行 {qid} 的 human_verdict={v!r} 未裁决；"
                    f"请填 'verified_unsupported'（确认全书无据）或 'drop'（其他章节实有据需剔除）"
                )
            verdicts[qid] = (v, note)

    new_rows: list[dict] = []
    verified_n = 0
    dropped_n = 0
    for r in rows:
        if r.get("qtype") != "unsupported":
            new_rows.append(r)
            continue
        qid = str(r.get("question_id") or "")
        if qid not in verdicts:
            raise ValueError(f"qa.jsonl 中的无据题 {qid} 未出现在核验表 {sheet_csv} 中")
        v, note = verdicts[qid]
        if v == "drop":
            dropped_n += 1
            continue
        nr = json.loads(json.dumps(r, ensure_ascii=False))
        nr.setdefault("provenance", {})["human_book_verified"] = True
        if note:
            nr["provenance"]["human_note"] = note
        verified_n += 1
        new_rows.append(nr)

    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in new_rows),
        encoding="utf-8",
    )
    meta_path = target_path.with_name("qa.meta.json")
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if "generated" in meta and isinstance(meta["generated"], dict):
            meta["generated"]["unsupported"] = verified_n
        meta["unsupported_human_verified"] = verified_n
        meta["unsupported_dropped_by_human"] = dropped_n
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "verified_unsupported": verified_n,
        "dropped": dropped_n,
        "total_questions_after": len(new_rows),
        "out_qa_path": str(target_path),
    }


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="E3 问答题集质量检查、无损清洗与无据题人工核验回写工具")
    ap.add_argument("--qa", default="experiments/data/gold/qa/qa.jsonl", help="qa.jsonl 路径")
    ap.add_argument("--gold", default="experiments/data/drafting/adapted-synth-draft", help="对应窗口金标目录（核查 1-to-many 多答案）")
    ap.add_argument("--fix-out", default=None, help="可选：将折叠换行与补齐别名后的题集写出至指定路径")
    ap.add_argument("--export-unsupported", default=None, help="导出 20 道无据题人工原书核验表 CSV")
    ap.add_argument("--apply-unsupported", default=None, help="将填妥的无据题人工核验表 CSV 回写至 --qa（或 --fix-out）")
    args = ap.parse_args(argv)

    if args.export_unsupported:
        res = export_unsupported_sheet(args.qa, args.export_unsupported)
        print(
            f"Exported {res['total_unsupported']} unsupported questions "
            f"(already_verified={res['already_verified']}) -> {res['sheet_path']}"
        )
        return

    if args.apply_unsupported:
        res = apply_unsupported_sheet(args.qa, args.apply_unsupported, out_qa_path=args.fix_out)
        print(
            f"Applied unsupported verification: verified={res['verified_unsupported']}, "
            f"dropped={res['dropped']}, total_questions={res['total_questions_after']} -> {res['out_qa_path']}"
        )
        return

    report = lint_qa_dataset(args.qa, gold_dir=args.gold)
    print(f"QA Lint ({report['total_questions']} questions): total_issues={report['total_issues']} {report['issue_counts']}")
    for item in report["issues"][:20]:
        print(f"  - [{item['question_id']}] {item['issue']}: {item['detail']}")
    if len(report["issues"]) > 20:
        print(f"  ... 其余 {len(report['issues']) - 20} 条详见 JSON 返回")

    if args.fix_out:
        raw_rows = [json.loads(ln) for ln in Path(args.qa).read_text(encoding="utf-8").splitlines() if ln.strip()]
        cleaned, n_fixed = sanitize_qa_rows(raw_rows, gold_dir=args.gold)
        out_p = Path(args.fix_out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in cleaned), encoding="utf-8")
        print(f"Sanitized {n_fixed}/{len(cleaned)} questions -> {out_p}")


if __name__ == "__main__":
    main()
