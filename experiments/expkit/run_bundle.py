"""运行产物（run bundle）：一轮 run 目录里的全部契约文件，读入后的整体。

run 目录一轮一个（``data/runs/<系统>/<run_id>/``，E4 扰动轮为 ``data/runs/E4/perturb/<变体>/``）。
验收（gate/runpack）校验它，评分各入口读取它，指的都是这个整体。文件名、列清单，以及“什么算外部”
“快照是否背书”“书内对象有没有段级溯源”这几条事实只在这里定义一次，读方不再各写一份。

本模块只认 run 目录本身：不读金标，不懂窗口（某段落不落在评测窗口里由 eval/window_scope 判定）。
契约外文件（raw/、window_membership.json、_meta.json 等）一概不管。

打开一个 run 目录有两种结果要分清：

- 目录里没有 ``entities.csv``：不算一轮（``is_run_dir`` 为假，严格模式下返回 None）。跳过还是报错由
  调用入口自己决定：枚举目录的入口跳过，认定每个子目录都是一轮的入口报错。
- 算一轮但产物残缺（缺 ``relations.csv``、文件读不动、限定表有重复键）：严格模式抛 RunBundleError
  并点名文件；宽松模式（``strict=False``，只给校验面用）不抛，把问题记在 ``read_errors`` 上。

同名但缺契约必备列的文件不算契约文件：忽略并记在 ``foreign_files``（E4 基线轮里有一张 E4 自己的
``mentions.csv``，键是 name，与契约里的 mentions.csv 同名不同列）。
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from experiments.expkit.freeze import inputs

# 十个契约文件的名字：七张 CSV 表，三个逐行 JSONL。
ENTITIES_FILE = "entities.csv"
RELATIONS_FILE = "relations.csv"
QUALIFIERS_FILE = "qualifiers.csv"
EVIDENCE_FILE = "evidence.csv"
ENTITY_META_FILE = "entity_meta.csv"
RELATION_META_FILE = "relation_meta.csv"
MENTIONS_FILE = "mentions.csv"
SOURCE_UNITS_FILE = "source_units.jsonl"
PROVENANCE_FILE = "external_provenance.jsonl"
COST_FILE = "cost.jsonl"

#: 有它才算一轮
ROUND_MARKER = ENTITIES_FILE
#: 是一轮就必须有；缺了按产物残缺报错
ROUND_REQUIRED = (RELATIONS_FILE,)
#: 校验面按“缺失（runs 布局必备）”报的三个文件
CORE_FILES = (ENTITIES_FILE, RELATIONS_FILE, COST_FILE)

#: 写方落盘的列（runners/common.write_run_dir 与两个框架运行器的旁路表写入都引用它）
COLUMNS: dict[str, tuple[str, ...]] = {
    ENTITIES_FILE: ("entity_id", "name", "type"),
    RELATIONS_FILE: ("relation_id", "subject_id", "object_id", "predicate", "direction", "origin"),
    QUALIFIERS_FILE: ("relation_id", "qual_key", "qual_value"),
    EVIDENCE_FILE: ("item_id", "source_file", "source_span"),
    ENTITY_META_FILE: ("entity_id", "name_en", "name_zh", "aliases", "source_units", "description"),
    RELATION_META_FILE: ("relation_id", "undirected", "source_units", "description"),
    MENTIONS_FILE: ("mention_id", "entity_id", "segment_id", "surface_form", "start_char", "end_char"),
}
#: 两张 meta 表按需追加的双源列（书内/外部标记与外部快照编号）
EXT_COLUMNS = ("origin", "prov_ids")
#: 每个文件最少要有的列：读方据此认契约文件，校验面据此逐行检查
KEY_COLUMNS: dict[str, tuple[str, ...]] = {
    ENTITIES_FILE: ("entity_id",),
    RELATIONS_FILE: ("relation_id", "subject_id", "object_id"),
    QUALIFIERS_FILE: ("relation_id", "qual_key"),
    EVIDENCE_FILE: ("item_id",),
    ENTITY_META_FILE: ("entity_id",),
    RELATION_META_FILE: ("relation_id",),
    MENTIONS_FILE: ("mention_id", "entity_id", "segment_id", "surface_form"),
}
JSONL_FILES = (SOURCE_UNITS_FILE, PROVENANCE_FILE, COST_FILE)
CONTRACT_FILES = (*COLUMNS, *JSONL_FILES)

#: 本项目流水线五个条件的目录名前缀（Ours-Full / Ours-2Stage / Ours-NoAlign / Ours-NoEvidence / Ours-NoContext）
OURS_PREFIX = "Ours-"

#: runs 根目录下非 E1 参评系统的保留子目录名
NON_E1_DIRS = frozenset({"E4", "qa"})

#: 默认已知的模型轨子目录名（同时可由 matrix.yaml 动态扩展）
DEFAULT_TRACKS = ("deepseek", "glm")


@dataclass(frozen=True)
class RunRef:
    """统一运行目录定位引用：兼容平铺 runs/<System>/<run_id> 与双轨分层 runs/<track>/<System>/<run_id>。"""

    track: str
    system: str
    run_id: str
    run_dir: Path

    def system_key(self, multi_track: bool = False) -> str:
        return f"{self.track}/{self.system}" if (multi_track and self.track) else self.system

    def round_key(self, multi_track: bool = False) -> str:
        return f"{self.system_key(multi_track)}/{self.run_id}"

#: 契约文件 → 运行产物上存放其原始行的字段（rows_of 用）
_ROWS_FIELD = {
    ENTITIES_FILE: "entity_rows",
    RELATIONS_FILE: "relations",
    QUALIFIERS_FILE: "qualifier_rows",
    EVIDENCE_FILE: "evidence",
    ENTITY_META_FILE: "entity_meta_rows",
    RELATION_META_FILE: "relation_meta_rows",
    MENTIONS_FILE: "mentions",
    SOURCE_UNITS_FILE: "source_units",
    PROVENANCE_FILE: "provenance",
    COST_FILE: "cost_rows",
}


class RunBundleError(ValueError):
    """算一轮但运行产物残缺：缺核心文件、文件读不动、限定表有重复键。消息点名文件。"""


@dataclass(frozen=True)
class RunBundle:
    """一轮的运行产物。各表是文件里的原始行；``entities`` 与两张 meta 表另给按编号查的字典。"""

    run_dir: Path
    #: 存在且表头带契约必备列的契约文件（读不动也算存在，问题记在 read_errors）
    present_files: frozenset[str]
    #: 产物残缺处：文件 → 问题（严格模式下早已抛错，这里只给宽松模式用）
    read_errors: dict[str, str]
    #: 同名但缺契约必备列、被当作非契约文件忽略的：文件 → 缺的列
    foreign_files: dict[str, str]
    entity_rows: list[dict]
    entities: dict[str, dict]
    relations: list[dict]
    qualifier_rows: list[dict]
    qualifiers: dict[str, dict[str, str]]
    evidence: list[dict]
    cost_rows: list[dict]
    entity_meta_rows: list[dict]
    entity_meta: dict[str, dict]
    relation_meta_rows: list[dict]
    relation_meta: dict[str, dict]
    mentions: list[dict]
    source_units: list[dict]
    provenance: list[dict]
    #: 本表或 meta 表标了 origin=external 的实体 / 关系（“什么算外部”只在这里定义）
    external_entity_ids: frozenset[str]
    external_relation_ids: frozenset[str]

    def is_provenance_backed(self, target_id: str, prov_ids: list[str]) -> bool:
        """有快照背书 = external_provenance.jsonl 里有记录登记在该对象名下，
        或它引用的 prov_id 全部存在。"""
        provs = {str(p.get("prov_id", "")).strip() for p in self.provenance}
        targets = {str(p.get("target_id", "")).strip() for p in self.provenance}
        return target_id in targets or bool(prov_ids and all(p in provs for p in prov_ids))

    def missing_segment_provenance(self) -> list[tuple[str, str, str]]:
        """书内对象里缺段级溯源的清单，按表内顺序列出：(对象类别, 编号, 原因)。

        对象类别是 entity 或 relation；原因 no_meta_row = 在 meta 表里没有行，
        empty_source_units = 有行但 source_units 为空。外部对象不计（它们不靠原书的段落定位）。
        """
        problems: list[tuple[str, str, str]] = []
        for eid in self.entities:
            if eid in self.external_entity_ids:
                continue
            meta = self.entity_meta.get(eid)
            if meta is None:
                problems.append(("entity", eid, "no_meta_row"))
            elif not split_ids(meta.get("source_units")):
                problems.append(("entity", eid, "empty_source_units"))
        for r in self.relations:
            rid = r["relation_id"]
            if rid in self.external_relation_ids:
                continue
            meta = self.relation_meta.get(rid)
            if meta is None:
                problems.append(("relation", rid, "no_meta_row"))
            elif not split_ids(meta.get("source_units")):
                problems.append(("relation", rid, "empty_source_units"))
        return problems

    def rows_of(self, name: str) -> list[dict] | None:
        """某个契约文件的原始行（表头占第 1 行，行号从 2 起）；文件不存在或不算契约文件时为 None。"""
        if name not in self.present_files:
            return None
        return getattr(self, _ROWS_FIELD[name])


def is_run_dir(path) -> bool:
    """目录里有 entities.csv 才算一轮。"""
    return (Path(path) / ROUND_MARKER).is_file()


def is_ours_run(run_dir) -> bool:
    """按上一级目录名（参评系统名）判断这一轮是不是本项目流水线条件（Ours-*）。"""
    return Path(run_dir).parent.name.startswith(OURS_PREFIX)


def iter_e1_runs(
    runs_root: Path | str,
    *,
    systems: set[str] | None = None,
    tracks: set[str] | None = None,
    strict_rounds: bool = False,
    known_tracks: tuple[str, ...] | None = None,
) -> tuple[list[RunRef], bool]:
    """统一扫描 E1 运行轮次，返回 (RunRef 列表, 是否含模型轨子目录层级)。

    支持三种目录传入形态：
    1. 双轨总根 `--runs experiments/data/runs`（下含 `deepseek/<Sys>/<rid>`、`glm/<Sys>/<rid>`）：
       返回 `has_track_subdirs=True`，自动带 `track` 隔离，不再将 `deepseek` 误判为系统名报错或静默跳过；
    2. 单轨子根 `--runs experiments/data/runs/glm`（目录名本身即已知 track）：
       返回 `has_track_subdirs=False`，每条 `RunRef.track='glm'`；
    3. 平铺目录 `--runs tmp/runs`（下含 `<Sys>/<rid>`，兼容 Stage1 与全部既有单测）：
       返回 `has_track_subdirs=False`，每条 `RunRef.track=''`。

    `strict_rounds=True`（供 `rule_layer` 使用）：系统目录下的任何非 `_` 子目录均视为一轮返回，
    缺 `entities.csv` 时交由下游抛 `RunBundleError`；`False` 时仅收集 `is_run_dir` 为真的目录。
    """
    root = Path(runs_root)
    if not root.is_dir():
        raise FileNotFoundError(f"--runs 目录不存在：{root}")

    if known_tracks is None:
        try:
            from experiments.expkit import matrix
            known_tracks = matrix.known_tracks() or DEFAULT_TRACKS
        except Exception:
            known_tracks = DEFAULT_TRACKS
    track_set = set(known_tracks)

    def _sys_matches(sys_name: str, trk: str) -> bool:
        if systems is None:
            return True
        return sys_name in systems or (bool(trk) and f"{trk}/{sys_name}" in systems)

    def _collect_under_system(sdir: Path, trk: str, out: list[RunRef]) -> None:
        if not _sys_matches(sdir.name, trk):
            return
        for rdir in sorted(sdir.iterdir()):
            if not rdir.is_dir() or rdir.name.startswith("_"):
                continue
            if strict_rounds or is_run_dir(rdir):
                out.append(RunRef(track=trk, system=sdir.name, run_id=rdir.name, run_dir=rdir))

    top_dirs = [
        d for d in sorted(root.iterdir())
        if d.is_dir() and not d.name.startswith("_") and d.name not in NON_E1_DIRS
    ]
    has_child_tracks = any(d.name in track_set and not is_run_dir(d) for d in top_dirs)

    refs: list[RunRef] = []
    if root.name in track_set and not has_child_tracks:
        inferred_trk = root.name
        if tracks is None or inferred_trk in tracks:
            for sdir in top_dirs:
                _collect_under_system(sdir, inferred_trk, refs)
        return refs, False

    for d in top_dirs:
        if d.name in track_set and not is_run_dir(d):
            if tracks is not None and d.name not in tracks:
                continue
            for sdir in sorted(d.iterdir()):
                if not sdir.is_dir() or sdir.name.startswith("_") or sdir.name in NON_E1_DIRS:
                    continue
                _collect_under_system(sdir, d.name, refs)
        else:
            if tracks is not None and "" not in tracks:
                continue
            _collect_under_system(d, "", refs)

    return refs, has_child_tracks


def is_external(val) -> bool:
    """本表或 meta 表的 origin 写了 external（大小写与首尾空白不敏感）。"""
    return str(val or "").strip().lower() == "external"


def split_ids(val) -> list[str]:
    """分号分隔的编号列表（source_units、prov_ids 都是这种写法）。"""
    return [x.strip() for x in str(val or "").split(";") if x.strip()]


def _read_csv(path: Path) -> tuple[list[str], list[dict]]:
    """与 freeze.inputs.read_csv_rows 同一读法（utf-8-sig、DictReader），另返回表头。"""
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        return list(reader.fieldnames or []), rows


def load_run_bundle(run_dir, *, strict: bool = True) -> RunBundle | None:
    """打开一个 run 目录。

    严格模式（评分读取用）：不算一轮返回 None；残缺抛 RunBundleError。
    宽松模式（校验面用）：一律返回运行产物，不算一轮与残缺都记在 read_errors 上。
    """
    run_dir = Path(run_dir)
    errors: dict[str, str] = {}
    foreign: dict[str, str] = {}
    present: set[str] = set()
    rows: dict[str, list[dict]] = {}

    if not is_run_dir(run_dir):
        if strict:
            return None
        errors[ROUND_MARKER] = "缺失"

    for name in COLUMNS:
        path = run_dir / name
        if not path.is_file():
            if name in ROUND_REQUIRED:
                errors[name] = "缺失"
            continue
        try:
            header, table = _read_csv(path)
        except Exception as exc:  # 编码/句法坏文件：记下文件名，不让异常穿透
            present.add(name)
            errors[name] = f"无法解析（{exc}）"
            continue
        missing = [c for c in KEY_COLUMNS[name] if c not in header]
        if missing:
            what = "缺契约必备列 " + ",".join(missing)
            if name in (ROUND_MARKER, *ROUND_REQUIRED):   # 核心表缺必备列 = 产物残缺；旁路表缺必备列 = 不是契约文件
                present.add(name)
                errors[name] = what
            else:
                foreign[name] = what
            continue
        present.add(name)
        rows[name] = table

    for name in JSONL_FILES:
        path = run_dir / name
        if not path.is_file():
            continue
        present.add(name)
        try:
            rows[name] = inputs.read_jsonl(path)
        except Exception as exc:
            errors[name] = f"无法解析（{exc}）"

    qualifiers: dict[str, dict[str, str]] = {}
    for r in rows.get(QUALIFIERS_FILE, []):
        bucket = qualifiers.setdefault(r["relation_id"], {})
        if r["qual_key"] in bucket:
            errors[QUALIFIERS_FILE] = f"重复 (relation_id, qual_key)：{r['relation_id']}/{r['qual_key']}"
            break
        bucket[r["qual_key"]] = r["qual_value"]

    if strict and errors:
        raise RunBundleError(f"{run_dir}：" + "；".join(f"{n} {m}" for n, m in errors.items()))

    entity_rows = rows.get(ENTITIES_FILE, [])
    entity_meta_rows = rows.get(ENTITY_META_FILE, [])
    relation_meta_rows = rows.get(RELATION_META_FILE, [])
    entities = {r["entity_id"]: r for r in entity_rows}
    relations = rows.get(RELATIONS_FILE, [])
    entity_meta = {r["entity_id"]: r for r in entity_meta_rows}
    relation_meta = {r["relation_id"]: r for r in relation_meta_rows}
    return RunBundle(
        run_dir=run_dir,
        present_files=frozenset(present),
        read_errors=errors,
        foreign_files=foreign,
        entity_rows=entity_rows,
        entities=entities,
        relations=relations,
        qualifier_rows=rows.get(QUALIFIERS_FILE, []),
        qualifiers=qualifiers,
        evidence=rows.get(EVIDENCE_FILE, []),
        cost_rows=rows.get(COST_FILE, []),
        entity_meta_rows=entity_meta_rows,
        entity_meta=entity_meta,
        relation_meta_rows=relation_meta_rows,
        relation_meta=relation_meta,
        mentions=rows.get(MENTIONS_FILE, []),
        source_units=rows.get(SOURCE_UNITS_FILE, []),
        provenance=rows.get(PROVENANCE_FILE, []),
        external_entity_ids=frozenset(
            eid for eid, row in entities.items()
            if is_external(row.get("origin")) or is_external(entity_meta.get(eid, {}).get("origin"))),
        external_relation_ids=frozenset(
            r["relation_id"] for r in relations
            if is_external(r.get("origin"))
            or is_external(relation_meta.get(r["relation_id"], {}).get("origin"))),
    )
