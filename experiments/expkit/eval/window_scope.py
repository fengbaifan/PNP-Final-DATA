"""整章自然页块窗口子图的确定性投影器，兼做路线 2 双视图分源裁剪。

解决两类评测失真：
1. 全章产出对窗口金标算精确率被窗口外正确产出压低；
2. 完整管线（Ours-*）在 S5/S6 产出的外部补充知识（origin='external'）混入纯书内金标分母导致
   Precision / F1 / 证据定位率失真，或泄漏至事实保留评分的邻域。

窗口归属规则（对全部系统同一条，仪器不读被测系统自报的溯源字段）：
- 实体：名称 / 英文名 / 中文名 / 别名任一，以词边界方式出现在窗口拼接原文里，即在窗口内；
- 关系：两端实体都在窗口内，即在窗口内；
- 不看 source_units / 块 ID / 段 ID，因此 Onestep、Twostage、GraphRAG、LightRAG、Ours-* 的
  “是否入窗”判据完全相同，精确率分母不随系统输出的溯源细粒度而变。
- 已知局限：判定只看名称，窗口外的同名实体会被计入，它参与的关系也会跟着计入。

双视图分源规则（默认 include_external=False）：
- 主评测视图 G_win^book = (entities_in_window, relations_in_window)：
  自动排除 origin == 'external' 的纯外部扩展实体与外部扩展关系（四基线 origin 为空或
  'framework'/'onestep'/'twostage'/'book' 均属非外部书内派生）；
- 有界扩展增量视图 external_expansion（随 membership 与评分器同报）：
  定量统计纯外部新增实体数、外部正式关系数、触达窗口书内实体的外部扩展边数、
  external_provenance.jsonl 快照绑定率与外部端点未声明率。

run 目录里的文件、什么算外部、快照背书这些事实都取自 expkit/run_bundle，
本模块纯只读，绝不向冻结的 `data/runs/` 写任何文件。
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path

from experiments.expkit import run_bundle
from experiments.expkit.freeze import inputs

_SOFT_HYPHEN_RE = re.compile(r"\u00ad\s*")
_PAGE_MARKER_RE = re.compile(r"\[Page\s+[^\]]+\]", flags=re.IGNORECASE)


def norm_text(s: str) -> str:
    """比对用的归一化：兼容分解、去软连字符、去页标、折叠空白并转小写。"""
    txt = unicodedata.normalize("NFKC", str(s or ""))
    txt = _SOFT_HYPHEN_RE.sub("", txt)
    txt = _PAGE_MARKER_RE.sub(" ", txt)
    return " ".join(txt.casefold().split())


def appears_in_text(names: list[str], text_norm: str) -> bool:
    """这些名称里有没有任何一个以词边界形式出现在这段归一化文本中。

    名称两侧不能紧贴字母或数字（“Gregory”能匹配“Pope Gregory XV”，“Rom”不能匹配“Rome”）；
    短于两个字符的名称不作数，免得单字母命中满篇。
    """
    for nm in names:
        q = norm_text(nm)
        if not q or len(q) < 2:
            continue
        pos = 0
        while True:
            idx = text_norm.find(q, pos)
            if idx < 0:
                break
            left_ok = idx == 0 or not (q[0].isalnum() and text_norm[idx - 1].isalnum())
            end_i = idx + len(q)
            right_ok = end_i == len(text_norm) or not (q[-1].isalnum() and text_norm[end_i].isalnum())
            if left_ok and right_ok:
                return True
            pos = idx + 1
    return False


def entity_name_forms(eid: str, entities: dict, ent_meta: dict) -> list[str]:
    """一个实体的全部名称形式：名称、英文名、中文名与别名（别名按分号拆分），空值剔除。"""
    base_row = entities.get(eid, {})
    meta_row = ent_meta.get(eid, {})
    names = [base_row.get("name", ""), meta_row.get("name_en", ""), meta_row.get("name_zh", "")]
    names.extend(run_bundle.split_ids(meta_row.get("aliases", "")))
    return [x for x in names if x]


# 窗口上下文按 (目录, 章) 缓存：同一份窗口文件在一次评分里会被每个系统、每一轮、每一章反复读取
_CTX_CACHE: dict[tuple, dict] = {}


def load_window_context(windows_dir: Path | str, chapters: tuple[int, ...] = (7, 15)) -> dict:
    """加载窗口 segment_id 集合与窗口拼接归一化文本（同一窗口文件的内容变化会使缓存失效）。"""
    wdir = Path(windows_dir)
    stamp = []
    for ch in chapters:
        w_csv = wdir / f"windows-ch{ch}.csv"
        stamp.append((str(w_csv), w_csv.stat().st_mtime_ns, w_csv.stat().st_size) if w_csv.exists() else (str(w_csv), 0, 0))
    key = (tuple(chapters), tuple(stamp))
    if key in _CTX_CACHE:
        return _CTX_CACHE[key]

    win_seg_ids: set[str] = set()
    win_texts: list[str] = []
    chapter_stats: dict[str, dict] = {}

    for ch in chapters:
        w_csv = wdir / f"windows-ch{ch}.csv"
        if not w_csv.exists():
            continue
        w_rows = inputs.read_csv_rows(w_csv)
        for r in w_rows:
            win_seg_ids.add(r["segment_id"])
        # 按源文件与起始行号升序拼接，恢复原文自然阅读顺序
        ordered_rows = sorted(
            w_rows,
            key=lambda r: (
                str(r.get("source_file") or ""),
                int(r["line_start"]) if str(r.get("line_start") or "").isdigit() else 0,
            ),
        )
        ch_win_norm = " ".join(
            x for x in (norm_text(r.get("text", "")) for r in ordered_rows if r.get("text", "")) if x
        )
        win_texts.append(ch_win_norm)
        chapter_stats[str(ch)] = {"segments": len(w_rows), "win_norm_chars": len(ch_win_norm)}

    ctx = {
        "segment_ids": win_seg_ids,
        "win_norm_text": " ".join(x for x in win_texts if x),
        "chapter_stats": chapter_stats,
    }
    _CTX_CACHE[key] = ctx
    return ctx


def verify_window_quotes_reachable(
    quotes: list[str],
    chapters: tuple[int, ...] = (7, 15),
) -> dict:
    """核验金标引文在系统实际读取的整章文件里是否都能找到（归一化软连字符、页标与空白后比对，M13）。"""
    corpus = " ".join(
        norm_text(inputs.chapter_markdown(ch).read_text(encoding="utf-8-sig"))
        for ch in chapters
    )
    unreachable: list[str] = []
    checked = 0
    for q in quotes:
        qn = norm_text(q)
        if not qn:
            continue
        checked += 1
        if qn not in corpus:
            unreachable.append(q)
    return {
        "checked": checked,
        "reachable": checked - len(unreachable),
        "unreachable_count": len(unreachable),
        "unreachable_quotes": unreachable,
    }


def _open_run(run_dir: Path) -> run_bundle.RunBundle:
    """打开一轮的运行产物。连 entities.csv 都没有的目录不是一轮：报错并点名，不静默当成空产物。"""
    b = run_bundle.load_run_bundle(run_dir)
    if b is None:
        raise run_bundle.RunBundleError(f"{run_dir}：不是一轮 run 目录（没有 {run_bundle.ROUND_MARKER}）")
    return b


def summarize_external_expansion(b: run_bundle.RunBundle, scope_book_eids: set[str]) -> dict:
    """汇总有界外部扩展增量与可复现快照闭合度（支撑论文贡献三，不混入书内金标 FP）。"""
    ext_rels = [r for r in b.relations if r["relation_id"] in b.external_relation_ids]

    touching = 0
    backed = 0
    ungrounded = 0
    all_declared = set(b.entities)
    for r in ext_rels:
        rid = r["relation_id"]
        s_id, o_id = r["subject_id"], r["object_id"]
        if s_id in scope_book_eids or o_id in scope_book_eids:
            touching += 1
        if s_id not in all_declared or o_id not in all_declared:
            ungrounded += 1
        pids = run_bundle.split_ids(b.relation_meta.get(rid, {}).get("prov_ids"))
        if b.is_provenance_backed(rid, pids):
            backed += 1

    ext_rel_n = len(ext_rels)
    return {
        "external_entities_total": len(b.external_entity_ids),
        "external_relations_total": ext_rel_n,
        "external_relations_touching_window": touching,
        "external_provenance_records": len(b.provenance),
        "external_backed_relations": backed,
        "external_provenance_rate": (backed / ext_rel_n) if ext_rel_n else None,
        "external_ungrounded_endpoints": ungrounded,
        "external_ungrounded_endpoint_rate": (ungrounded / ext_rel_n) if ext_rel_n else None,
    }


def filter_book_run(run_dir: Path | str, *, include_external: bool = False) -> dict:
    """全章（未启用窗口裁剪）模式下的双视图分源过滤器。"""
    b = _open_run(Path(run_dir))
    if include_external:
        kept_eids = set(b.entities)
        kept_rels = list(b.relations)
    else:
        kept_eids = set(b.entities) - b.external_entity_ids
        kept_rels = [r for r in b.relations if r["relation_id"] not in b.external_relation_ids]
    ext_summary = summarize_external_expansion(b, scope_book_eids=kept_eids)
    return {
        "entities": {eid: b.entities[eid] for eid in sorted(kept_eids)},
        "relations": kept_rels,
        "entity_meta": {eid: b.entity_meta[eid] for eid in kept_eids if eid in b.entity_meta},
        "relation_meta": {r["relation_id"]: b.relation_meta[r["relation_id"]]
                          for r in kept_rels if r["relation_id"] in b.relation_meta},
        "mentions": [m for m in b.mentions if m.get("entity_id") in kept_eids],
        "external_expansion": ext_summary,
    }


def project_run_to_window(
    run_dir: Path | str,
    windows_dir: Path | str,
    chapters: tuple[int, ...] = (7, 15),
    *,
    include_external: bool = False,
) -> dict:
    """将单个 run_dir 只读投影到窗口子图，默认剔除 origin=='external' 并单列扩展统计。

    归属规则对全部系统相同：实体名称/别名以词边界出现在窗口原文即入窗；关系两端实体都入窗即入窗。
    不读取系统自报的 source_units / 块 / 段溯源。
    """
    run_dir = Path(run_dir)
    ctx = load_window_context(windows_dir, chapters=chapters)
    win_segs = ctx["segment_ids"]
    win_norm = ctx["win_norm_text"]

    b = _open_run(run_dir)
    entities, relations = b.entities, b.relations
    ent_meta, rel_meta = b.entity_meta, b.relation_meta
    ext_eids, ext_rids = b.external_entity_ids, b.external_relation_ids
    cand_eids = set(entities) if include_external else (set(entities) - ext_eids)

    kept_eids = {
        eid for eid in cand_eids
        if appears_in_text(entity_name_forms(eid, entities, ent_meta), win_norm)
    }

    kept_relations: list[dict] = []
    dropped_endpoint_outside = 0
    for r in relations:
        if not include_external and r["relation_id"] in ext_rids:
            continue
        if r["subject_id"] in kept_eids and r["object_id"] in kept_eids:
            kept_relations.append(r)
        else:
            dropped_endpoint_outside += 1

    ext_summary = summarize_external_expansion(b, scope_book_eids=kept_eids)

    membership = {
        "mode": "text_grounded",
        "book_only": not include_external,
        "entities_total": len(entities),
        "entities_book_total": len(entities) - len(ext_eids),
        "entities_in_window": len(kept_eids),
        "relations_total": len(relations),
        "relations_book_total": len(relations) - len(ext_rids),
        "relations_in_window": len(kept_relations),
        "relations_dropped_endpoint_outside": dropped_endpoint_outside,
        "chapter_context": ctx.get("chapter_stats", {}),
        "external_expansion": ext_summary,
        "entity_ids": sorted(kept_eids),
        "relation_ids": [r["relation_id"] for r in kept_relations],
    }
    return {
        "entities": {eid: entities[eid] for eid in sorted(kept_eids)},
        "relations": kept_relations,
        "entity_meta": {eid: ent_meta[eid] for eid in kept_eids if eid in ent_meta},
        "relation_meta": {r["relation_id"]: rel_meta[r["relation_id"]]
                          for r in kept_relations if r["relation_id"] in rel_meta},
        "mentions": [m for m in b.mentions if m.get("segment_id") in win_segs and m.get("entity_id") in kept_eids],
        "membership": membership,
        "external_expansion": ext_summary,
    }
