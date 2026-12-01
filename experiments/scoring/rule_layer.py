"""规则层评分入口：data/runs/<track>/<system>/<run_id>/ × 答案键目录 →
data/output/scores/<version>/。

仅计算金标无关可确定的部分（实体/关系/幻觉率/成本）；定位率需 --sources 提供
源文目录（如 02-sources/02-Markdown）接真实解析器——缺省时 span_resolver 为
None（桩），evidence_localization 键不写，避免占位值被当真。限定正确率待
答案键限定接线后启用，gold 无 qualifiers 时同样不写。语义支持率与
限定判分中需裁判的成分由裁判层补充写入同一输出目录。评分开始前先
删除 --out 下旧的 rule_layer.json、entities_e1.md 与 relations_d2.md（防陈旧产物冒充新结果）；
中途任一 run 异常则整体失败，不写部分结果。匹配表里某一轮没有已确认配对落进
评测范围时同样拒评并点名轮次（取配对经 expkit/match/match_table）。

产出：`rule_layer.json`（逐轮全部指标的机器可读结果）、`entities_e1.md` 与 `relations_d2.md`（逐轮明细表）。

实体按窗口分组取配对（`window_entity_groups`）与匹配结果的逐条清单（`metrics.entity_outcomes`、
`metrics.match_endpoint_pairs`）只有这一份定义：这里的计分与论文表的段级分解（`report_tables`）都用它。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from experiments.expkit import matrix, run_bundle
from experiments.expkit.eval import window_scope
from experiments.expkit.match import match_table
from experiments.expkit.runtime import cost
from experiments.expkit.freeze import inputs
from experiments.expkit.analysis import metrics, reportgen, spans

def is_schema_constrained_system(system_name: str) -> bool:
    return matrix.is_schema_constrained(system_name)
def _read_csv(path: Path) -> list[dict]:
    """读答案键目录里的表（答案键不是 run 目录，不经运行产物模块）。"""
    return inputs.read_csv_rows(path) if path.exists() else []


def _read_required_csv(path: Path) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(f"核心文件缺失：{path}")
    return inputs.read_csv_rows(path)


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


def window_entity_groups(
    run_dir: Path,
    windows_dir: Path | None,
    gold: dict,
    entities: dict,
    *,
    track: str = "",
) -> list[tuple]:
    """实体按窗口分组评测（6.D5 / M2 方案 B）的分组结果，实体计分与论文表的段级分解共用这一份。

    每组是 (章号, 该组金标实体, 评测范围内的系统实体, 落进范围的已确认配对)。启用多章窗口时按章各投影一次、
    各取一次配对，章号取窗口的章；其余情况只有一组，章号为 None，范围是整个投影（`entities`）。
    分组后合起来一条配对都没有时，按单组口径再取一次，让取配对的函数照常拒评并点名轮次。
    """
    system, run_id = run_dir.parent.name, run_dir.name
    groups = match_table.partition_gold_by_window(gold["entities"], windows_dir, gold["relations"])
    if groups is None:
        landed = match_table.confirmed_pairs_for_run(
            gold["matches"], system, run_id, entities, track=track, gold_entities=gold["entities"]
        )
        return [(None, gold["entities"], entities, landed)]

    out = []
    for chapter, chapter_gold in groups:
        projected = window_scope.project_run_to_window(run_dir, windows_dir, chapters=(chapter,))["entities"]
        landed = match_table.confirmed_pairs_for_run(
            gold["matches"], system, run_id, projected,
            track=track, gold_entities=chapter_gold, allow_empty_landed=True,
        )
        out.append((chapter, chapter_gold, projected, landed))
    if any(projected for _, _, projected, _ in out) and not any(landed for _, _, _, landed in out):
        match_table.confirmed_pairs_for_run(
            gold["matches"], system, run_id, entities, track=track, gold_entities=gold["entities"]
        )
    return out


def score_run(
    run_dir: Path,
    gold: dict,
    grounded_texts: list[str] | None = None,
    windows_dir: Path | None = None,
    compat_classes: set[frozenset] | None = None,
    symmetric_preds: set[str] | None = None,
    controlled_preds: set[str] | None = None,
    *,
    track: str = "",
    out_membership_path: Path | None = None,
) -> dict:
    b = run_bundle.load_run_bundle(run_dir)
    if b is None:
        # 这里认定系统目录下的每个子目录都是一轮：连 entities.csv 都没有即报错，不静默跳过
        raise run_bundle.RunBundleError(f"{run_dir}：不是一轮 run 目录（没有 {run_bundle.ROUND_MARKER}）")
    if windows_dir is not None:
        # 严禁在评分阶段向只读冻结的 data/runs/ 目录反向写入文件；窗口成员清单仅按需落到 scores/ 下
        proj = window_scope.project_run_to_window(run_dir, windows_dir)
        membership = proj["membership"]
        if out_membership_path is not None:
            out_membership_path.parent.mkdir(parents=True, exist_ok=True)
            out_membership_path.write_text(
                json.dumps(membership, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
    else:
        proj = window_scope.filter_book_run(run_dir)
        membership = None
    entities = proj["entities"]
    relations = proj["relations"]
    rel_meta = proj["relation_meta"]
    ext_exp = proj["external_expansion"]
    groups = window_entity_groups(run_dir, windows_dir, gold, entities, track=track)
    result: dict = {}
    if track:
        result["track"] = track
    if membership is not None:
        result["window_scope"] = {
            k: membership[k]
            for k in ("mode", "book_only", "entities_total", "entities_book_total",
                      "entities_in_window", "relations_total", "relations_book_total",
                      "relations_in_window", "relations_dropped_endpoint_outside")
            if k in membership
        }
    if (
        ext_exp["external_entities_total"] > 0
        or ext_exp["external_relations_total"] > 0
        or ext_exp["external_provenance_records"] > 0
    ):
        result["external_expansion"] = ext_exp

    matches = [m for _, _, _, landed in groups for m in landed]
    if groups[0][0] is not None:
        # 6.D5 / M2 方案 B：按章窗口独立投影并一对一计实体分，再微平均聚合
        per_win_scores: list[dict] = []
        by_win_ent: dict[str, dict] = {}
        for chapter, chapter_gold, projected, landed in groups:
            sc_ch = metrics.score_entities(chapter_gold, projected, landed)
            per_win_scores.append(sc_ch)
            by_win_ent[f"ch{chapter}"] = sc_ch
        result["entity"] = metrics.aggregate_entity_scores(per_win_scores)
        if "window_scope" in result:
            result["window_scope"]["entity_matching_mode"] = "per_window_micro"
            result["window_scope"]["entity_by_window"] = by_win_ent
    else:
        # 单窗或未启用窗口：单组配对与计分
        _, chapter_gold, projected, landed = groups[0]
        result["entity"] = metrics.score_entities(chapter_gold, projected, landed)
    # 不输出边界错误分解（合并/拆分）：该统计在裁决后恒为 0，印进报表会像是“测过而且没错”。
    # 统计实现已移除（2026-11-27）。
    # 边界主张改由案例台账 e1-boundary-case-study.md 承载，
    # 重启口径见 e1-entity-boundary-decomposition.md（已归档）§1.2 与 §0。
    g2s = {m["gold_id"]: m["sys_id"] for m in matches}
    gold_rels = [{"id": r["id"], "subj": r["subj"], "obj": r["obj"],
                  "pred": r["pred"], "dir": r.get("dir", "->"),
                  "symmetric": str(r.get("symmetric", "")).strip().lower() == "true"}
                 for r in gold["relations"]]
    sys_rels = [{"id": r["relation_id"], "subj": r["subject_id"], "obj": r["object_id"],
                 "pred": r["predicate"], "dir": r.get("direction", "->"),
                 "undirected": (
                     str(r.get("undirected", "")).lower() == "true"
                     or str(rel_meta.get(r["relation_id"], {}).get("undirected", "")).lower() == "true"
                 )}
                for r in relations]
    sys_name = run_dir.parent.name
    result["relation"] = metrics.score_relations(
        gold_rels, sys_rels, g2s,
        compat_classes=compat_classes,
        symmetric_preds=symmetric_preds,
        controlled_preds=controlled_preds,
        schema_constrained=is_schema_constrained_system(sys_name),
    )
    sys_q = b.qualifiers   # 打开运行产物时已解析；重复 (relation_id, qual_key) 在那里报错，不静默 last-win
    gold_q = {r["id"]: _parse_gold_qualifiers(r) for r in gold["relations"]}
    if any(gold_q.values()):   # 答案键限定接线落地后才输出限定正确率
        result["qualification"] = metrics.qualification_accuracy(
            _qualifier_pairs(gold["relations"], gold_q, relations, g2s, sys_q))
    if gold.get("span_resolver") is not None:   # None 即桩：--sources 缺省时不输出定位率
        eval_rel_ids = {r["relation_id"] for r in relations}
        evidence = [e for e in b.evidence if e.get("item_id") in eval_rel_ids]
        result["evidence_localization"] = metrics.evidence_localization_rate(
            evidence, resolver=gold["span_resolver"])
    grounded = set(gold["entities"]) | set(entities)
    result["hallucinated_endpoints"] = metrics.hallucinated_endpoint_rate(sys_rels, grounded)
    # refined 口径（ANALYSIS-PLAN 悬置①已决，2026-11-06）：grounded =
    # 金标实体 ∪ {系统实体：confirmed 匹配金标 或 name.casefold() 见于章文本
    # corpus.casefold()}——Onestep 幽灵实体由此入分母；raw 口径保留同报（gold∪自声明）。
    if grounded_texts is not None:
        corpus = "\n".join(grounded_texts).casefold()
        matched_sys = {m["sys_id"] for m in matches}
        name_grounded = {eid for eid, row in entities.items()
                         if str(row.get("name", "")).strip()
                         and str(row["name"]).strip().casefold() in corpus}
        refined = set(gold["entities"]) | matched_sys | name_grounded
        result["hallucinated_endpoints_refined"] = metrics.hallucinated_endpoint_rate(
            sys_rels, refined)
    cost_log = b.cost_rows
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


def main(argv: list[str] | None = None) -> None:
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
                    help="可选：金标窗口目录（如 experiments/data/drafting/windows），启用窗口子图公平裁剪")
    ap.add_argument("--predicates", default=None,
                    help="可选：受控谓词配置（如 experiments/configs/predicates.json），启用相容类与对称谓词规则")
    ap.add_argument("--systems", default=None, help="可选：逗号分隔过滤指定系统名")
    ap.add_argument("--tracks", default=None, help="可选：逗号分隔过滤模型轨（如 deepseek,glm）")
    args = ap.parse_args(argv)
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
    ctrl_preds = None
    if args.predicates:
        from experiments.expkit.match import predicates as pred_mod
        raw_p = pred_mod.load_raw(args.predicates)
        compat_cls = pred_mod.compat_classes(raw_p)
        sym_preds = pred_mod.symmetric_predicates(raw_p)
        ctrl_preds = set((raw_p.get("domain_range") or {}).keys())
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
    gold = {
        "entities": gold_entities,
        "relations": gold_relations,
        "matches": gold_matches,
        # None 即桩（单一事实源）：传 --sources 时接真实解析器，定位率才输出
        "span_resolver": spans.make_resolver(Path(args.sources)) if args.sources else None,
    }
    out = Path(args.out)
    for name in ("rule_layer.json", "entities_e1.md", "relations_d2.md"):
        (out / name).unlink(missing_ok=True)
    sys_filter = {x.strip() for x in args.systems.split(",") if x.strip()} if args.systems else None
    trk_filter = {x.strip() for x in args.tracks.split(",") if x.strip()} if args.tracks else None
    run_refs, multi_track = run_bundle.iter_e1_runs(
        args.runs, systems=sys_filter, tracks=trk_filter, strict_rounds=True
    )
    results = {}
    evidence_total = evidence_localized = 0
    for ref in run_refs:
        sys_key = ref.system_key(multi_track)
        mem_out = (
            out / "window_membership" / f"{sys_key.replace('/', '__')}__{ref.run_id}.json"
            if windows_dir is not None else None
        )
        scored = score_run(
            ref.run_dir, gold, grounded_texts=grounded_texts,
            windows_dir=windows_dir,
            compat_classes=compat_cls,
            symmetric_preds=sym_preds,
            controlled_preds=ctrl_preds,
            track=ref.track,
            out_membership_path=mem_out,
        )
        loc = scored.get("evidence_localization")
        if loc:
            evidence_total += loc["total"]
            evidence_localized += loc["localized"]
        results.setdefault(sys_key, {})[ref.run_id] = scored
    out.mkdir(parents=True, exist_ok=True)
    (out / "rule_layer.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "entities_e1.md").write_text(
        reportgen.render_e1_entities(results), encoding="utf-8")
    (out / "relations_d2.md").write_text(
        reportgen.render_e1_relations(results), encoding="utf-8")
    if evidence_total and not evidence_localized:
        # 定位率本身是指标，不可解析计 0 是合法结果，故评分照常；但整批 0 行可解析
        # 更像路径基准配错，必须在 stderr 说出来，不让它静默成“证据质量差”。
        print(f"警告：共 {evidence_total} 行进入评定集的证据 0 行可解析，证据定位率为 0。"
              "若非预期，请核对 --sources 的路径基准与 evidence.csv 的 source_file 写法是否一致"
              "（Ours-* 协议规定 source_file 相对仓库根，对应 --sources .）", file=sys.stderr)
    print(f"scored {len(results)} systems -> {out}")


if __name__ == "__main__":
    main()
