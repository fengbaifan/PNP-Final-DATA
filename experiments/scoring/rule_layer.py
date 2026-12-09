"""规则层评分入口：data/runs/<track>/<system>/<run_id>/ × 金标目录 → data/output/scores/<version>/。

仅计算金标无关可确定的部分（实体/关系/成本）；定位率需 --sources 提供源文目录（如 02-sources/02-Markdown）接真实解析器——
缺省时 span_resolver 为 None（桩），evidence_localization 键不写，避免占位值被当真。语义支持率与限定判分中需裁判的成分
由裁判层补充写入同一输出目录。评分开始前先删除 --out 下旧的 rule_layer.json、entities_e1.md 与 relations_d2.md
（防陈旧产物冒充新结果）；中途任一 run 异常则整体失败，不写部分结果。某一轮没有已确认配对落进评测范围时同样拒评并点名轮次
（取配对经 expkit/match/match_table）。

金标是一份审定过（或空跑）的目录：`entities.jsonl` 里的实体是跨页的簇，可以跨章；`statements.jsonl` 里的一条断言
是一个实体与另一个实体之间的关系、或一个实体的属性。评测范围是逐章的窗口，所以实体、关系、限定三项都逐章算：
每一章取这一章页块上的金标断言、这一章的配对、系统投影到这一章窗口的实体与关系。一个跨章的簇在第 7 章和
第 15 章可以配到两个不同的系统实体，两章的断言各用各的配对。实体的计数把各章加起来；关系的金标一侧也相加，
系统一侧按全窗口去重后再算假阳性——全书归并的系统里同一条关系会落进两章的窗口，不能在一章算命中、在另一章
又算一次假阳性（见 `metrics.aggregate_relation_scores`）。

产出：`rule_layer.json`（逐轮全部指标的机器可读结果）、`entities_e1.md` 与 `relations_d2.md`（逐轮明细表）。
实体按章分组取配对（`window_entity_groups`）与匹配结果的逐条清单（`metrics.entity_outcomes`、`metrics.match_endpoint_pairs`）
只有这一份定义：这里的计分与论文表的段级分解（`report_tables`）都用它。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from experiments.expkit import matrix, run_bundle
from experiments.expkit.eval import window_scope
from experiments.expkit.gold import (
    PREDICATES_CONFIG,
    Gold,
    is_graph_edge,
    load_gold,
)
from experiments.expkit.match import match_table
from experiments.expkit.match.match_table import MATCHES_FILE, load_matches
from experiments.expkit.match.predicates import load_vocabulary
from experiments.expkit.runtime import cost
from experiments.expkit.analysis import metrics, reportgen, spans


def is_schema_constrained_system(system_name: str) -> bool:
    return matrix.is_schema_constrained(system_name)


def _chapter_projections(run_dir: Path, windows_dir: Path | None, chapters: list[int | None]) -> dict[int | None, dict]:
    """每一章评测范围内的系统实体与关系；只有一组（不给窗口目录）时就是全章的书内对象。"""
    if windows_dir is None:
        projection = window_scope.filter_book_run(run_dir)
        return {None: projection}
    return {chapter: window_scope.project_run_to_window(run_dir, windows_dir, chapters=(chapter,))
            for chapter in chapters}


def _entity_groups(run_dir: Path, gold: Gold, matches: list[dict], projections: dict, *, track: str = "") -> list[tuple]:
    """实体按章分组评测的分组结果，实体计分与论文表的段级分解共用这一份。

    每组是 (章号, 这一章的金标实体, 评测范围内的系统实体, 落进范围的已确认配对)；不给窗口目录时只有一组，章号为 None。
    分组后合起来一条配对都没有时，按单组口径再取一次，让取配对的函数照常拒评并点名轮次。
    """
    system, run_id = run_dir.parent.name, run_dir.name
    all_entities = {entity_id for projection in projections.values() for entity_id in projection["entities"]}
    groups = []
    for chapter, projection in projections.items():
        chapter_gold = {entity["id"]: entity for entity in gold.entities_in(chapter)} if chapter is not None else {
            entity["id"]: entity for entity in gold.entities}
        landed = match_table.confirmed_pairs_for_run(
            matches, system, run_id, projection["entities"], track=track, gold_entities=chapter_gold,
            chapter=chapter, allow_empty_landed=True)
        groups.append((chapter, chapter_gold, projection["entities"], landed))
    if any(projection["entities"] for projection in projections.values()) and not any(landed for _, _, _, landed in groups):
        match_table.confirmed_pairs_for_run(
            matches, system, run_id, all_entities, track=track, gold_entities={entity["id"] for entity in gold.entities})
    if len(groups) == 1:
        matched_gold = [m["gold_id"] for m in groups[0][3]]
        if len(matched_gold) != len(set(matched_gold)):
            raise ValueError(
                f"运行轮次 {system}/{run_id}：同一个金标实体在 entity_matches.csv 里配到了不止一个系统实体"
                "（匹配表是逐章生成的，评分也要带上 --windows，按同样的窗口口径取配对）")
    return groups


def window_entity_groups(run_dir: Path, windows_dir: Path | None, gold: Gold, matches: list[dict],
                         *, track: str = "") -> list[tuple]:
    """实体按章分组评测（6.D5 / M2 方案 B）的分组结果，见 `_entity_groups`。"""
    chapters = [chapter for chapter, _ in match_table.chapter_groups(gold)] if windows_dir is not None else [None]
    return _entity_groups(run_dir, gold, matches, _chapter_projections(run_dir, windows_dir, chapters), track=track)


def _system_relations(relations: list[dict], rel_meta: dict) -> list[dict]:
    """运行目录里的关系整理成指标函数认的行。"""
    return [{"id": r["relation_id"], "subj": r["subject_id"], "obj": r["object_id"], "pred": r["predicate"],
             "undirected": (str(r.get("undirected", "")).lower() == "true"
                            or str(rel_meta.get(r["relation_id"], {}).get("undirected", "")).lower() == "true")}
            for r in relations]


def _qualifier_pairs(edges: list[dict], relations: list[dict], g2s: dict, sys_q: dict[str, dict],
                     symmetric_preds: set[str] | None = None) -> list[dict]:
    """限定准确率的配对：金标断言与系统关系按（主语系统编号、谓词、宾语系统编号）配对，只统计金标有限定的断言。

    同一对实体上不同谓词的断言因此互不覆盖；对称谓词的断言，主宾对调的系统关系也算同一对。
    同一对上有几条系统关系时一对一、先到先得。
    """
    symmetric_preds = symmetric_preds or set()
    wanted: dict[tuple, int] = {}
    quals: list[dict] = []
    for edge in edges:
        if not edge.get("qualifiers"):
            continue
        subj_sys, obj_sys = g2s.get(edge["subject"]), g2s.get(edge["object"])
        if subj_sys is None or obj_sys is None:
            continue
        index = len(quals)
        quals.append(edge["qualifiers"])
        wanted.setdefault((subj_sys, edge["predicate"], obj_sys), index)
        if edge["predicate"] in symmetric_preds:
            wanted.setdefault((obj_sys, edge["predicate"], subj_sys), index)
    pairs: list[dict] = []
    taken: set[int] = set()
    for sr in relations:
        index = wanted.get((sr["subject_id"], sr["predicate"], sr["object_id"]))
        if index is None or index in taken:
            continue
        taken.add(index)
        pairs.append({"gold_qual": quals[index], "sys_qual": sys_q.get(sr["relation_id"], {})})
    return pairs


def score_run(
    run_dir: Path,
    gold: Gold,
    matches: list[dict],
    windows_dir: Path | None = None,
    *,
    track: str = "",
    compat_classes: set[frozenset] | None = None,
    symmetric_preds: set[str] | None = None,
    vocabulary: set[str] | None = None,
    span_resolver=None,
    out_membership_path: Path | None = None,
) -> dict:
    """给一轮运行评分。`matches` 是这一轮所在金标目录的实体匹配表（`gold.load_matches` 读入的）。"""
    b = run_bundle.load_run_bundle(run_dir)
    if b is None:
        # 这里认定系统目录下的每个子目录都是一轮：连 entities.csv 都没有即报错，不静默跳过
        raise run_bundle.RunBundleError(f"{run_dir}：不是一轮 run 目录（没有 {run_bundle.ROUND_MARKER}）")
    chapters = [chapter for chapter, _ in match_table.chapter_groups(gold)] if windows_dir is not None else [None]
    projections = _chapter_projections(run_dir, windows_dir, chapters)
    window_projection = window_scope.project_run_to_window(run_dir, windows_dir) if windows_dir is not None else None
    if window_projection is not None:
        membership = window_projection["membership"]
        # 严禁在评分阶段向只读冻结的 data/runs/ 目录反向写入文件；窗口成员清单仅按需落到 scores/ 下
        if out_membership_path is not None:
            out_membership_path.parent.mkdir(parents=True, exist_ok=True)
            out_membership_path.write_text(
                json.dumps(membership, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
    else:
        membership = None
    vocabulary = load_vocabulary() if vocabulary is None else vocabulary
    symmetric_preds = symmetric_preds or set()
    sys_name = run_dir.parent.name
    schema_constrained = is_schema_constrained_system(sys_name)
    groups = _entity_groups(run_dir, gold, matches, projections, track=track)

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
    first = next(iter(projections.values()))
    expansion = (window_projection or first)["external_expansion"]      # 外部扩展那一栏按全窗口统计
    if (expansion["external_entities_total"] > 0
            or expansion["external_provenance_records"] > 0):
        result["external_expansion"] = expansion

    # 实体：每章一对一计分，再把各章的计数加起来
    entity_by_chapter: dict[str, dict] = {}
    for chapter, chapter_gold, projected, landed in groups:
        entity_by_chapter["all" if chapter is None else f"ch{chapter}"] = metrics.score_entities(chapter_gold, projected, landed)
    result["entity"] = metrics.aggregate_entity_scores(list(entity_by_chapter.values()))
    if windows_dir is not None:
        result["entity"]["by_chapter"] = entity_by_chapter

    # 关系与限定：每章取这一章页块上的金标断言、这一章的配对、系统投影到这一章窗口的关系
    relation_by_chapter: dict[str, dict] = {}
    qualifier_pairs: list[dict] = []
    chapter_relations: list[list[dict]] = []
    for chapter, _, _, landed in groups:
        g2s = {m["gold_id"]: m["sys_id"] for m in landed}
        edges = gold.graph_edges() if chapter is None else [
            s for s in gold.statements_in(chapter) if is_graph_edge(s)]
        relations = projections[chapter]["relations"]
        chapter_relations.append(relations)
        label = "all" if chapter is None else f"ch{chapter}"
        relation_by_chapter[label] = metrics.score_relations(
            edges, _system_relations(relations, projections[chapter]["relation_meta"]), g2s,
            vocabulary=vocabulary, compat_classes=compat_classes, symmetric_preds=symmetric_preds,
            schema_constrained=schema_constrained)
        qualifier_pairs += _qualifier_pairs(edges, relations, g2s, b.qualifiers, symmetric_preds)
    # 同一条系统关系可以落进两章的窗口投影：全窗口只留一条（无向标记等旁路信息取整个运行目录的）
    window_relations = list({r["relation_id"]: r for rels in chapter_relations for r in rels}.values())
    window_rels = _system_relations(window_relations, b.relation_meta)
    result["relation"] = metrics.aggregate_relation_scores(
        list(relation_by_chapter.items()), sys_rels=window_rels,
        vocabulary=vocabulary, schema_constrained=schema_constrained)
    if any(pair["gold_qual"] for pair in qualifier_pairs):   # 金标没有限定时不写限定准确率
        result["qualification"] = metrics.qualification_accuracy(qualifier_pairs)

    if span_resolver is not None:   # None 即桩：--sources 缺省时不输出定位率
        eval_rel_ids = {r["id"] for r in window_rels}
        evidence = [e for e in b.evidence if e.get("item_id") in eval_rel_ids]
        result["evidence_localization"] = metrics.evidence_localization_rate(evidence, resolver=span_resolver)
    cost_log = b.cost_rows
    for row in cost_log:
        if row["system"] != sys_name:
            raise ValueError(f"cost.jsonl 的 system={row['system']!r} 与目录 "
                             f"{sys_name!r} 不一致（{run_dir / 'cost.jsonl'}）")
    result["cost"] = cost.aggregate(cost_log).get(sys_name, {})
    return result


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", required=True)
    ap.add_argument("--gold", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--sources", default=None,
                    help="evidence.csv 的 source_file 相对哪个目录解析（cwd 相对）。Ours-* 协议规定 "
                         "source_file 相对仓库根，对应传 .；传 02-sources/02-Markdown 会全部解析失败、"
                         "定位率静默为 0。缺省=桩（不输出定位率）")
    ap.add_argument("--windows", default=None,
                    help="可选：金标窗口目录（如 experiments/data/windows），逐章投影、逐章取配对")
    ap.add_argument("--predicates", default=str(PREDICATES_CONFIG),
                    help="受控谓词配置（缺省 experiments/configs/predicates.json）：哪些谓词在词表里、哪些对称、哪些相容")
    ap.add_argument("--systems", default=None, help="可选：逗号分隔过滤指定系统名")
    ap.add_argument("--tracks", default=None, help="可选：逗号分隔过滤模型轨（如 deepseek,glm）")
    args = ap.parse_args(argv)
    # 错路径会静默产出 rate 0.0（make_resolver 对一切不可解析返回 None），必须显式拒绝
    if args.sources and not Path(args.sources).is_dir():
        ap.error(f"--sources 目录不存在：{args.sources}")
    if args.windows and not Path(args.windows).is_dir():
        ap.error(f"--windows 目录不存在：{args.windows}")
    if not Path(args.predicates).is_file():
        ap.error(f"--predicates 文件不存在：{args.predicates}")
    windows_dir = Path(args.windows) if args.windows else None
    from experiments.expkit.match import predicates as pred_mod
    raw_p = pred_mod.load_raw(args.predicates)
    compat_cls = pred_mod.compat_classes(raw_p)
    sym_preds = pred_mod.symmetric_predicates(raw_p)
    vocabulary = set((raw_p.get("domain_range") or {}).keys())
    gold_dir = Path(args.gold)
    if not gold_dir.is_dir():
        ap.error(f"--gold 目录不存在：{args.gold}")
    gold = load_gold(gold_dir)
    matches = load_matches(gold_dir)
    if not matches and not (gold_dir / MATCHES_FILE).exists():
        raise FileNotFoundError(f"核心文件缺失：{gold_dir / MATCHES_FILE}")
    if matches and not any(m["confirmed"] for m in matches):
        raise ValueError(
            f"entity_matches.csv 含 {len(matches)} 条候选但没有一条已确认（confirmed 为 true）："
            f"请先完成人工确认，或在 Stage1-Dryrun 空跑时使用 --auto-confirm（{gold_dir / MATCHES_FILE}）")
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
            ref.run_dir, gold, matches,
            windows_dir=windows_dir,
            compat_classes=compat_cls,
            symmetric_preds=sym_preds,
            vocabulary=vocabulary,
            span_resolver=spans.make_resolver(Path(args.sources)) if args.sources else None,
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
