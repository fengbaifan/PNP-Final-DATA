"""E3 问答题集质量自动审计与无据题人工核验表工具（QA Lint）。

检查并定位影响 E3 指标准确性的七类题面/答案键风险：
1. `embedded_newline`：题面、`gold_answer` 或 `gold_aliases` 残留 OCR 硬换行（如 `"Mattia\\nPreti"`）；
2. `article_only_alias`：别名带前导 `the ` 但未同步收录去冠词形式；
3. `all_caps_alias`：全大写 OCR 标题别名；
4. `single_multi_answer`：单跳题在金标里还有同样正确的答案没收进 `gold_aliases`，答了会被判错；
5. `single_source_relation_not_in_gold`：单跳题出题所依据的关系不在金标里（题集与金标不同源），无从核对答案；
6. `single_answer_is_denied`：单跳题出在一条被否定的关系上，标准答案是原书否认的事；
7. `unsupported_non_agent_social`：无据题使用社交谓词（交往/书信/合作）但两端实体均非人物/家族/机构（语义退化题）。

第 4–6 类只在给了金标目录时检查；第 4 类判断“还有哪些同样正确的答案”用的是出题器同一条规则（`qa.single_hop_valid_answers`）。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments.expkit import inputs
from experiments.expkit.qa import qa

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

    # 金标关系换成出题器用的行格式，「这道题还有哪些同样正确的答案」才能用出题器那条规则来判
    gold_rels_of_questions = [
        {"relation_id": gr.get("id", ""), "subject_ku_id": gr.get("subj", ""),
         "object_ku_id": gr.get("obj", ""), "predicate": gr.get("pred", ""),
         "polarity": gr.get("polarity", "affirmed"),
         "symmetric": str(gr.get("symmetric") or "").strip().lower() == "true"}
        for gr in gold_rels
    ]
    gold_rel_by_id = {gr["relation_id"]: gr for gr in gold_rels_of_questions}

    def _name_forms(gid: str) -> list[str]:
        """金标实体的规范名与窗口内别名——出题器给一个实体起别名时用的就是这些写法（外加派生变体）。"""
        ent = gold_ents.get(gid, {})
        canonical = " ".join((ent.get("canonical_name") or ent.get("name") or gid).split())
        return [canonical, *(a.strip() for a in str(ent.get("aliases_in_window") or "").split(";"))]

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
        if qtype == "single" and gold_rel_by_id:
            # 出题器把出题所依据的关系记在 provenance.kb_refs；对不上就点名，不悄悄跳过
            source_ids = [str(x) for x in (prov.get("kb_refs") or [])]
            rel = gold_rel_by_id.get(source_ids[0]) if source_ids else None
            if rel is None:
                _flag(qid, "single_source_relation_not_in_gold",
                      f"出题所依据的关系 {source_ids[:1]} 不在金标 relations.csv 里，无从核对答案：题集与金标可能不同源")
            elif str(rel.get("polarity") or "affirmed").strip().lower() == "negated":
                _flag(qid, "single_answer_is_denied",
                      f"这道题出在被否定的关系 {rel['relation_id']} 上，标准答案「{gans}」是原书否认的事")
            else:
                missing = [_name_forms(gid)[0]
                           for gid in qa.single_hop_valid_answers(rel, gold_rels_of_questions)
                           if not any(form.lower() in lower_als for form in _name_forms(gid) if form)]
                if missing:
                    _flag(qid, "single_multi_answer",
                          f"金标里这道题还有同样正确的答案没收进 gold_aliases，答了会被判错：{missing}")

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


def apply_unsupported_sheet(qa_path: Path | str, sheet_csv: Path | str) -> dict:
    """将人工填写的 unsupported_review.csv 回写至 qa.jsonl 与同目录 qa.meta.json。"""
    import csv

    qpath = Path(qa_path)
    target_path = qpath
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
    ap = argparse.ArgumentParser(description="E3 问答题集质量检查与无据题人工核验表工具")
    ap.add_argument("--qa", default="experiments/data/gold/qa/qa.jsonl", help="qa.jsonl 路径")
    ap.add_argument("--gold", default="experiments/data/drafting/adapted-synth-draft", help="对应窗口金标目录（核查 1-to-many 多答案）")
    ap.add_argument("--export-unsupported", default=None, help="导出 20 道无据题人工原书核验表 CSV")
    ap.add_argument("--apply-unsupported", default=None, help="将填妥的无据题人工核验表 CSV 回写至 --qa")
    args = ap.parse_args(argv)

    if args.export_unsupported:
        res = export_unsupported_sheet(args.qa, args.export_unsupported)
        print(
            f"Exported {res['total_unsupported']} unsupported questions "
            f"(already_verified={res['already_verified']}) -> {res['sheet_path']}"
        )
        return

    if args.apply_unsupported:
        res = apply_unsupported_sheet(args.qa, args.apply_unsupported)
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


if __name__ == "__main__":
    main()
