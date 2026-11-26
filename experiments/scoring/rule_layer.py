"""规则层评分入口：data/runs/<system>/<run_id>/ × 答案键目录 →
data/output/scores/<version>/。

仅计算金标无关可确定的部分（实体/关系/幻觉率/成本）；定位率需 --sources 提供
源文目录（如 02-sources/02-Markdown）接真实解析器——缺省时 span_resolver 为
None（桩），evidence_localization 键不写，避免占位值被当真。限定正确率待
答案键限定接线后启用，gold 无 qualifiers 时同样不写。语义支持率与
限定判分中需裁判的成分由裁判层补充写入同一输出目录。评分开始前先
删除 --out 下旧的 rule_layer.json 与 summary.md（防陈旧产物冒充新结果）；
中途任一 run 异常则整体失败，不写部分结果。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

from experiments.expkit.runtime import cost
from experiments.expkit.freeze import inputs
from experiments.expkit.analysis import metrics, reportgen, spans
def _read_csv(path: Path) -> list[dict]:
    return inputs.read_csv_rows(path) if path.exists() else []


def _read_required_csv(path: Path) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(f"核心文件缺失：{path}")
    return inputs.read_csv_rows(path)


def _sys_qualifiers(run_dir: Path) -> dict[str, dict]:
    """qualifiers.csv → {relation_id: {qual_key: qual_value}}。
    重复 (relation_id, qual_key) raise，不静默 last-win。"""
    sys_q: dict[str, dict] = defaultdict(dict)
    for r in _read_csv(run_dir / "qualifiers.csv"):
        if r["qual_key"] in sys_q[r["relation_id"]]:
            raise ValueError(f"qualifiers.csv 重复 (relation_id, qual_key)："
                             f"{r['relation_id']}/{r['qual_key']}（{run_dir / 'qualifiers.csv'}）")
        sys_q[r["relation_id"]][r["qual_key"]] = r["qual_value"]
    return sys_q


def _parse_gold_qualifiers(row: dict) -> dict[str, str]:
    """解析金标关系行中的限定字典：兼容内存 dict、CSV JSON 字符串及 Schema v3 独立限定列。"""
    raw = row.get("qualifiers")
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items() if str(v).strip()}
    if isinstance(raw, str):
        txt = raw.strip()
        if txt:
            parsed = json.loads(txt)
            if not isinstance(parsed, dict):
                raise ValueError(f"关系 {row.get('id')!r} 的 qualifiers 列须为 JSON 对象：{raw!r}")
            if parsed:
                return {str(k): str(v) for k, v in parsed.items() if str(v).strip()}
    out: dict[str, str] = {}
    pol = str(row.get("polarity") or "").strip()
    if pol and pol != "affirmed":
        out["polarity"] = pol
    mod = str(row.get("modality") or "").strip()
    if mod and mod not in ("stated", "factual"):
        out["modality"] = mod
    for k in ("attribution", "time", "role", "scope"):
        val = str(row.get(k) or "").strip()
        if val:
            out[k] = val
    return out


def _select_run_matches(
    all_matches: list[dict],
    sys_name: str,
    run_id: str,
    entities: dict,
    gold_entities: dict,
    matched_runs: set[tuple[str, str]] | None = None,
) -> list[dict]:
    """按 (system, run_id) 隔离筛选已确认实体配对；向后兼容无系统/轮次列的单轮测试夹具。"""
    has_scoped = any(
        str(m.get("system") or "").strip() or str(m.get("run_id") or "").strip()
        for m in all_matches
    ) or bool(matched_runs)
    if has_scoped:
        run_rows = [
            m for m in all_matches
            if str(m.get("system") or "").strip() == sys_name
            and str(m.get("run_id") or "").strip() == run_id
        ]
        if (
            not run_rows
            and entities
            and gold_entities
            and (matched_runs is None or (sys_name, run_id) not in matched_runs)
        ):
            raise ValueError(
                f"entity_matches.csv 缺少运行轮次 {sys_name}/{run_id} 的对齐记录；"
                f"请先运行 python -m experiments.expkit.match.cli_match 生成匹配表"
            )
        candidates = run_rows
    else:
        candidates = all_matches

    return [
        m for m in candidates
        if str(m.get("confirmed") or "").strip().lower() == "true"
        and m.get("gold_id") in gold_entities
        and m.get("sys_id") in entities
    ]


def score_run(
    run_dir: Path,
    gold: dict,
    grounded_texts: list[str] | None = None,
    windows_dir: Path | None = None,
    compat_classes: set[frozenset] | None = None,
    symmetric_preds: set[str] | None = None,
) -> dict:
    _read_required_csv(run_dir / "entities.csv")
    _read_required_csv(run_dir / "relations.csv")
    from experiments.expkit.eval import window_scope
    if windows_dir is not None:
        proj = window_scope.project_run_to_window(run_dir, windows_dir)
        membership = proj["membership"]
    else:
        proj = window_scope.filter_book_run(run_dir)
        membership = None
    entities = proj["entities"]
    relations = proj["relations"]
    rel_meta = proj["relation_meta"]
    ext_exp = proj["external_expansion"]
    matches = _select_run_matches(
        gold["matches"],
        sys_name=run_dir.parent.name,
        run_id=run_dir.name,
        entities=entities,
        gold_entities=gold["entities"],
        matched_runs=gold.get("matched_runs"),
    )
    result: dict = {}
    if membership is not None:
        result["window_scope"] = {
            k: membership[k]
            for k in ("mode", "book_only", "entities_total", "entities_book_total",
                      "entities_in_window", "relations_total", "relations_book_total",
                      "relations_in_window", "units_summary",
                      "relations_dropped_endpoint_outside", "relations_dropped_outside_window",
                      "relations_dropped_no_provenance")
        }
    if (
        ext_exp["external_entities_total"] > 0
        or ext_exp["external_relations_total"] > 0
        or ext_exp["external_provenance_records"] > 0
    ):
        result["external_expansion"] = ext_exp
    result["entity"] = metrics.score_entities(gold["entities"], entities, matches)
    result["entity_errors"] = metrics.classify_entity_errors(
        gold["entities"], entities, matches)
    g2s = {m["gold_id"]: m["sys_id"] for m in matches}
    gold_rels = [{"id": r["id"], "subj": r["subj"], "obj": r["obj"],
                  "pred": r["pred"], "dir": r.get("dir", "->")}
                 for r in gold["relations"]]
    sys_rels = [{"id": r["relation_id"], "subj": r["subject_id"], "obj": r["object_id"],
                 "pred": r["predicate"], "dir": r.get("direction", "->"),
                 "undirected": (
                     str(r.get("undirected", "")).lower() == "true"
                     or str(rel_meta.get(r["relation_id"], {}).get("undirected", "")).lower() == "true"
                 )}
                for r in relations]
    result["relation"] = metrics.score_relations(
        gold_rels, sys_rels, g2s,
        compat_classes=compat_classes,
        symmetric_preds=symmetric_preds,
    )
    sys_q = _sys_qualifiers(run_dir)   # 无论 gold 是否接限定都校验输入合法性
    gold_q = {r["id"]: _parse_gold_qualifiers(r) for r in gold["relations"]}
    if any(gold_q.values()):   # 答案键限定接线落地后才输出限定正确率
        result["qualification"] = metrics.qualification_accuracy(
            _qualifier_pairs(gold["relations"], gold_q, relations, g2s, sys_q))
    if gold.get("span_resolver") is not None:   # None 即桩：--sources 缺省时不输出定位率
        eval_rel_ids = {r["relation_id"] for r in relations}
        raw_ev = _read_csv(run_dir / "evidence.csv")
        evidence = [e for e in raw_ev if e.get("item_id") in eval_rel_ids]
        result["evidence_localization"] = metrics.evidence_localization_rate(
            evidence, resolver=gold["span_resolver"])
    grounded = set(gold["entities"]) | set(entities)
    result["hallucinated_endpoints"] = metrics.hallucinated_endpoint_rate(sys_rels, grounded)
    # refined 口径（ANALYSIS-PLAN 悬置①已决，2026-11-06）：grounded =
    # 金标实体 ∪ {系统实体：confirmed 匹配金标 或 name.casefold() 见于章文本
    # corpus.casefold()}——Oneshot 幽灵实体由此入分母；raw 口径保留同报（gold∪自声明）。
    if grounded_texts is not None:
        corpus = "\n".join(grounded_texts).casefold()
        matched_sys = {m["sys_id"] for m in matches}
        name_grounded = {eid for eid, row in entities.items()
                         if str(row.get("name", "")).strip()
                         and str(row["name"]).strip().casefold() in corpus}
        refined = set(gold["entities"]) | matched_sys | name_grounded
        result["hallucinated_endpoints_refined"] = metrics.hallucinated_endpoint_rate(
            sys_rels, refined)
    cost_log = inputs.read_jsonl(run_dir / "cost.jsonl") if (run_dir / "cost.jsonl").exists() else []
    for row in cost_log:
        if row["system"] != run_dir.parent.name:
            raise ValueError(f"cost.jsonl 的 system={row['system']!r} 与目录 "
                             f"{run_dir.parent.name!r} 不一致（{run_dir / 'cost.jsonl'}）")
    result["cost"] = cost.aggregate(cost_log).get(run_dir.parent.name, {})
    return result


def _qualifier_pairs(gold_relations: list[dict], gold_q: dict, relations: list[dict],
                     g2s: dict, sys_q: dict[str, dict]) -> list[dict]:
    """端点配对与 score_relations 同构：用 g2s 把 gold 关系一次性键成
    (subj_sys, obj_sys) 索引后线性查表（不再逐对重建映射/双重过滤）。"""
    gold_by_endpoints: dict[tuple, dict] = {}
    for gr in gold_relations:
        key = (g2s.get(gr["subj"]), g2s.get(gr["obj"]))
        if None in key:
            continue  # 端点未映射：不参与限定配对（重复端点对由 score_relations 拆键口径披露）
        gold_by_endpoints[key] = gr
    pairs = []
    for sr in relations:
        g = gold_by_endpoints.get((sr["subject_id"], sr["object_id"]))
        if g is not None:
            pairs.append({"gold_qual": gold_q.get(g["id"], {}),
                          "sys_qual": sys_q.get(sr["relation_id"], {})})
    return pairs


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True)
    ap.add_argument("--gold", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--sources", default=None,
                    help="evidence.csv 的 source_file 相对哪个目录解析（cwd 相对）。Ours-* 协议规定 "
                         "source_file 相对仓库根，对应传 .；传 02-sources/02-Markdown 会全部解析失败、"
                         "定位率静默为 0。缺省=桩（不输出定位率）")
    ap.add_argument("--grounded-refine", action="store_true",
                    help="幻觉端点精化口径（悬置①）：端点须匹配金标或名称见于"
                         "第 7/15 章文本；raw 口径保留同报。需 --sources")
    ap.add_argument("--windows", default=None,
                    help="可选：37 段金标窗口目录（如 experiments/data/drafting/windows），启用窗口子图公平裁剪")
    ap.add_argument("--predicates", default=None,
                    help="可选：受控谓词配置（如 experiments/configs/predicates.json），启用相容类与对称谓词规则")
    args = ap.parse_args()
    # 错路径会静默产出 rate 0.0（make_resolver 对一切不可解析返回 None），必须显式拒绝
    if args.sources and not Path(args.sources).is_dir():
        ap.error(f"--sources 目录不存在：{args.sources}")
    if args.windows and not Path(args.windows).is_dir():
        ap.error(f"--windows 目录不存在：{args.windows}")
    if args.predicates and not Path(args.predicates).is_file():
        ap.error(f"--predicates 文件不存在：{args.predicates}")
    if args.grounded_refine and not args.sources:
        ap.error("--grounded-refine 需要 --sources（章文本 = 冻结章 md 全文）")
    grounded_texts = None
    if args.grounded_refine:
        grounded_texts = [inputs.chapter_markdown(ch).read_text(encoding="utf-8")
                          for ch in (7, 15)]
    windows_dir = Path(args.windows) if args.windows else None
    compat_cls = None
    sym_preds = None
    if args.predicates:
        from experiments.expkit.match import predicates as pred_mod
        raw_p = pred_mod.load_raw(args.predicates)
        compat_cls = pred_mod.compat_classes(raw_p)
        sym_preds = pred_mod.symmetric_predicates(raw_p)
    gold_dir = Path(args.gold)
    if not gold_dir.is_dir():
        ap.error(f"--gold 目录不存在：{args.gold}")
    gold_entities = {r["gold_id"]: r for r in _read_required_csv(gold_dir / "entities.csv")}
    gold_relations = _read_required_csv(gold_dir / "relations.csv")
    gold_matches = _read_required_csv(gold_dir / "entity_matches.csv")
    if gold_matches and not any(
        str(m.get("confirmed") or "").strip().lower() == "true" for m in gold_matches
    ):
        raise ValueError(
            f"entity_matches.csv 含 {len(gold_matches)} 条候选但 confirmed=='true' 为 0 条："
            f"请先完成人工确认，或在 Stage1-Dryrun 空跑时使用 --auto-confirm（{gold_dir / 'entity_matches.csv'}）"
        )
    matched_runs: set[tuple[str, str]] | None = None
    meta_path = gold_dir / "entity_matches_meta.json"
    if meta_path.exists():
        meta_obj = json.loads(meta_path.read_text(encoding="utf-8"))
        if isinstance(meta_obj.get("runs"), dict):
            matched_runs = {
                (sys_n, rid)
                for sys_n, rmap in meta_obj["runs"].items()
                if isinstance(rmap, dict)
                for rid in rmap
            }
    gold = {
        "entities": gold_entities,
        "relations": gold_relations,
        "matches": gold_matches,
        "matched_runs": matched_runs,
        # None 即桩（单一事实源）：传 --sources 时接真实解析器，定位率才输出
        "span_resolver": spans.make_resolver(Path(args.sources)) if args.sources else None,
    }
    out = Path(args.out)
    for name in ("rule_layer.json", "summary.md"):
        (out / name).unlink(missing_ok=True)
    results = {}
    evidence_total = evidence_localized = 0
    for system_dir in sorted(Path(args.runs).iterdir()):
        if (
            not system_dir.is_dir()
            or system_dir.name.startswith("_")
            or system_dir.name in ("E4", "qa")
        ):
            continue
        for run_dir in sorted(system_dir.iterdir()):
            if not run_dir.is_dir() or run_dir.name.startswith("_"):
                continue
            # 按 run_id 分键：重复轮次各自保留，聚合口径由报告层决定（不做 last-run-wins）
            scored = score_run(
                run_dir, gold, grounded_texts=grounded_texts,
                windows_dir=windows_dir,
                compat_classes=compat_cls,
                symmetric_preds=sym_preds,
            )
            loc = scored.get("evidence_localization")
            if loc:
                evidence_total += loc["total"]
                evidence_localized += loc["localized"]
            results.setdefault(system_dir.name, {})[run_dir.name] = scored
    out.mkdir(parents=True, exist_ok=True)
    (out / "rule_layer.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "summary.md").write_text(
        reportgen.render_summary(results), encoding="utf-8")
    if evidence_total and not evidence_localized:
        # 定位率本身是指标，不可解析计 0 是合法结果，故评分照常；但整批 0 行可解析
        # 更像路径基准配错，必须在 stderr 说出来，不让它静默成“证据质量差”。
        print(f"警告：共 {evidence_total} 行进入评定集的证据 0 行可解析，证据定位率为 0。"
              "若非预期，请核对 --sources 的路径基准与 evidence.csv 的 source_file 写法是否一致"
              "（Ours-* 协议规定 source_file 相对仓库根，对应 --sources .）", file=sys.stderr)
    print(f"scored {len(results)} systems -> {out}")


if __name__ == "__main__":
    main()
