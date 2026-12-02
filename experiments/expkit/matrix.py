"""声明式实验矩阵（experiments/configs/matrix.yaml）唯一读取入口与角色对账校验。

参评系统、双模型轨（deepseek / glm）、轮次配额、受控词表契约、行级证据契约、
E3 问答条件、E4 扰动变体与 E2 审计层均以 `matrix.yaml` 为唯一真源；
`models.json` 仅负责具体模型角色的端点、单价与快照版本。
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

CONFIGS_DIR = Path(__file__).resolve().parents[1] / "configs"
MATRIX_PATH = CONFIGS_DIR / "matrix.yaml"
MODELS_PATH = CONFIGS_DIR / "models.json"
LAYERS_PATH = CONFIGS_DIR / "layers.json"


@dataclass(frozen=True)
class SystemTrackSpec:
    system: str
    track: str
    role: str
    rounds: int
    in_main_table: bool = False
    in_ablation_table: bool = False
    in_ablation_bridge: bool = False
    in_ablation_anchor: bool = False
    optional: bool = False


@dataclass(frozen=True)
class SystemSpec:
    name: str
    order: int
    runner_module: str
    execution_mode: str
    schema_constrained: bool
    line_evidence: bool
    is_ours: bool
    ablation_of: str | None
    tracks: dict[str, SystemTrackSpec]


@lru_cache(maxsize=4)
def load_raw_matrix(path: Path | str = MATRIX_PATH) -> dict:
    p = Path(path)
    return yaml.safe_load(p.read_text(encoding="utf-8")) or {}


def load_systems(path: Path | str = MATRIX_PATH) -> dict[str, SystemSpec]:
    raw = load_raw_matrix(Path(path).resolve())
    out: dict[str, SystemSpec] = {}
    for name, sdict in (raw.get("systems") or {}).items():
        tspecs: dict[str, SystemTrackSpec] = {}
        for tname, tdict in (sdict.get("tracks") or {}).items():
            tspecs[tname] = SystemTrackSpec(
                system=name,
                track=tname,
                role=str(tdict["role"]),
                rounds=int(tdict.get("rounds", 0)),
                in_main_table=bool(tdict.get("in_main_table", False)),
                in_ablation_table=bool(tdict.get("in_ablation_table", False)),
                in_ablation_bridge=bool(tdict.get("in_ablation_bridge", False)),
                in_ablation_anchor=bool(tdict.get("in_ablation_anchor", False)),
                optional=bool(tdict.get("optional", False)),
            )
        out[name] = SystemSpec(
            name=name,
            order=int(sdict.get("order", 999)),
            runner_module=str(sdict.get("runner_module", "")),
            execution_mode=str(sdict.get("execution_mode", "script")),
            schema_constrained=bool(sdict.get("schema_constrained", True)),
            line_evidence=bool(sdict.get("line_evidence", False)),
            is_ours=bool(sdict.get("is_ours", name.startswith("Ours-"))),
            ablation_of=sdict.get("ablation_of"),
            tracks=tspecs,
        )
    return dict(sorted(out.items(), key=lambda kv: (kv[1].order, kv[0])))


def known_tracks(path: Path | str = MATRIX_PATH) -> tuple[str, ...]:
    """模型轨名单（如 deepseek、glm），按 matrix.yaml 里的书写顺序。"""
    raw = load_raw_matrix(Path(path).resolve())
    return tuple(str(name) for name in raw.get("tracks") or ())


def schema_free_systems(path: Path | str = MATRIX_PATH) -> frozenset[str]:
    return frozenset(
        name for name, spec in load_systems(path).items() if not spec.schema_constrained
    )


def is_schema_constrained(system_name: str, path: Path | str = MATRIX_PATH) -> bool:
    clean = system_name.split("/", 1)[-1] if "/" in system_name else system_name
    systems = load_systems(path)
    if clean in systems:
        return systems[clean].schema_constrained
    return clean not in {"Onestep", "GraphRAG", "LightRAG"}


def has_line_evidence(system_name: str, path: Path | str = MATRIX_PATH) -> bool:
    clean = system_name.split("/", 1)[-1] if "/" in system_name else system_name
    systems = load_systems(path)
    if clean in systems:
        return systems[clean].line_evidence
    return clean.startswith("Ours-") and clean != "Ours-NoEvidence"


def ours_conditions(path: Path | str = MATRIX_PATH) -> list[str]:
    return [name for name, spec in load_systems(path).items() if spec.is_ours]


def is_formal_track(ts: SystemTrackSpec) -> bool:
    """这条轨算不算正式矩阵的一员：轮次大于 0，且不是可选的扩展对照。"""
    return ts.rounds > 0 and not ts.optional


def expected_rounds(track: str, path: Path | str = MATRIX_PATH) -> dict[str, int]:
    """返回指定模型轨（deepseek 或 glm）在正式评测中期待的 (系统 -> 轮次数)。"""
    out: dict[str, int] = {}
    for name, spec in load_systems(path).items():
        ts = spec.tracks.get(track)
        if ts is not None and is_formal_track(ts):
            out[name] = ts.rounds
    return out


def formal_tracks(system: str, path: Path | str = MATRIX_PATH) -> tuple[str, ...]:
    """某系统在正式矩阵里的模型轨，按 matrix.yaml 的声明顺序。"""
    return tuple(name for name, ts in load_systems(path)[system].tracks.items() if is_formal_track(ts))


def qa_conditions(path: Path | str = MATRIX_PATH) -> dict[str, dict]:
    """E3 问答条件及其规格，按 matrix.yaml 的声明顺序；标了 optional 的是扩展对照条件。"""
    raw = load_raw_matrix(Path(path).resolve())
    return {str(name): dict(spec or {}) for name, spec in (raw.get("qa_conditions") or {}).items()}


def main_qa_conditions(path: Path | str = MATRIX_PATH) -> tuple[str, ...]:
    """E3 主条件，即 e3-run 与 e3-eval 的缺省范围；不含标了 optional 的扩展对照条件。"""
    return tuple(name for name, spec in qa_conditions(path).items() if not spec.get("optional"))


def span_degraded_conditions(path: Path | str = MATRIX_PATH) -> frozenset[str]:
    """检索上下文没有逐条来源的问答条件（matrix.yaml 里标了 span_degraded）。

    这些条件交出来的是一整块没有文件与行号的文字，答案里的引用标记无从定位到原文，
    引证类指标对它们不适用：不计算、不记 0 分。
    """
    return frozenset(name for name, spec in qa_conditions(path).items() if spec.get("span_degraded"))


def audit_layers(path: Path | str = MATRIX_PATH) -> tuple[str, ...]:
    """E2 审计层名。它与 configs/layers.json 的层规格是同一组层，由 validate_matrix_consistency 核对。"""
    raw = load_raw_matrix(Path(path).resolve())
    return tuple(str(x) for x in raw.get("audit_layers") or ())


def e4_perturbations(path: Path | str = MATRIX_PATH) -> tuple[tuple[str, str], ...]:
    """E4 扰动变体，按 matrix.yaml 的声明顺序，每项是 (变换, 版本)。

    矩阵里写成沙箱目录名 `<变换>-<版本>`（如 reflow-p1），因为收口门禁按目录名核对。
    """
    raw = load_raw_matrix(Path(path).resolve())
    return tuple(_split_perturbation(str(slot)) for slot in raw.get("e4_perturbations") or ())


def _split_perturbation(slot: str) -> tuple[str, str]:
    name, _, version = slot.rpartition("-")
    return name, version


def e3_indexes(path: Path | str = MATRIX_PATH) -> dict[str, str]:
    """E3 检索底座的索引文件名，按用途取名：{"book": "book.npz", "kb": "kb.npz"}。"""
    raw = load_raw_matrix(Path(path).resolve())
    return {str(name): str(fn) for name, fn in (raw.get("e3_indexes") or {}).items()}


#: matrix.yaml 里代码会读的键。出现别的键，校验就点名：配置里不堆改了也没用的东西
MATRIX_KEYS = ("evaluation_scope", "tracks", "systems", "qa_conditions", "e3_indexes",
               "e4_perturbations", "audit_layers", "dryrun_score_files")
SCOPE_KEYS = ("chapters",)
SYSTEM_KEYS = ("order", "runner_module", "execution_mode", "schema_constrained", "line_evidence",
               "is_ours", "ablation_of", "tracks")
SYSTEM_TRACK_KEYS = ("role", "rounds", "in_main_table", "in_ablation_table", "in_ablation_bridge",
                     "in_ablation_anchor", "optional")
QA_CONDITION_KEYS = ("role", "span_degraded", "optional")


def unread_keys(raw: dict) -> list[str]:
    """matrix.yaml 里代码不读的键，带所在位置（如 systems.Onestep.display_name）。"""
    unknown = [str(key) for key in raw if key not in MATRIX_KEYS]
    unknown += [f"evaluation_scope.{key}" for key in (raw.get("evaluation_scope") or {}) if key not in SCOPE_KEYS]
    for name, sdict in (raw.get("systems") or {}).items():
        unknown += [f"systems.{name}.{key}" for key in sdict if key not in SYSTEM_KEYS]
        for tname, tdict in (sdict.get("tracks") or {}).items():
            unknown += [f"systems.{name}.tracks.{tname}.{key}" for key in tdict if key not in SYSTEM_TRACK_KEYS]
    for cond, cdict in (raw.get("qa_conditions") or {}).items():
        unknown += [f"qa_conditions.{cond}.{key}" for key in (cdict or {}) if key not in QA_CONDITION_KEYS]
    return unknown


def validate_matrix_consistency(
    matrix_path: Path | str = MATRIX_PATH,
    models_path: Path | str = MODELS_PATH,
    layers_path: Path | str | None = None,
) -> list[str]:
    """校验 matrix.yaml 与 models.json 角色定义的交叉一致性，返回错误列表。

    另核对三件事：矩阵里每个键都有代码读（没人读的键点了名，配置写了才不会与实际用的分叉）；
    审计层与 configs/layers.json 的层规格是同一组；每个声明的 E4 扰动变体都有对应的扰动参数。
    """
    from experiments.expkit.stability import perturb

    layers_path = layers_path or LAYERS_PATH
    errors: list[str] = []
    raw = load_raw_matrix(Path(matrix_path).resolve())
    systems = load_systems(matrix_path)
    models = json.loads(Path(models_path).read_text(encoding="utf-8"))
    roles = models.get("roles") or {}

    unread = unread_keys(raw)
    if unread:
        errors.append(f"matrix.yaml 有代码不读的键：{', '.join(unread)}")
    tracks = raw.get("tracks") or []
    if not tracks:
        errors.append("matrix.yaml: tracks 不能为空")
    elif not isinstance(tracks, list) or not all(isinstance(name, str) for name in tracks):
        errors.append("matrix.yaml: tracks 须是模型轨名的列表，如 [deepseek, glm]")

    declared_layers = {str(x) for x in raw.get("audit_layers") or ()}
    if declared_layers:
        spec_layers = set(json.loads(Path(layers_path).read_text(encoding="utf-8")).get("layers") or {})
        if declared_layers != spec_layers:
            errors.append(
                f"matrix.yaml: audit_layers 与 {Path(layers_path).name} 的层规格不是同一组"
                f"（只在一侧出现：{sorted(declared_layers ^ spec_layers)}）"
            )

    known_variants = perturb.variants()
    for slot in raw.get("e4_perturbations") or ():
        if _split_perturbation(str(slot)) not in known_variants:
            errors.append(
                f"matrix.yaml: e4_perturbations 里的 {slot!r} 不是有参数的扰动变体"
                f"（写成 <变换>-<版本>，如 reflow-p1）"
            )

    for sys_name, spec in systems.items():
        if spec.ablation_of and spec.ablation_of not in systems:
            errors.append(f"matrix.yaml: {sys_name}.ablation_of={spec.ablation_of!r} 未定义")
        for tname, ts in spec.tracks.items():
            if tname not in tracks:
                errors.append(f"matrix.yaml: {sys_name} 引用了未知 track {tname!r}")
            if ts.role not in roles:
                errors.append(f"matrix.yaml: {sys_name}/{tname} 角色 {ts.role!r} 不在 models.json roles 中")
            else:
                m_track = roles[ts.role].get("model_track")
                if m_track and m_track != tname:
                    errors.append(
                        f"matrix.yaml: {sys_name}/{tname} 角色 {ts.role!r} 的 model_track={m_track!r} 不一致"
                    )

    for cond, cdict in (raw.get("qa_conditions") or {}).items():
        qrole = cdict.get("role")
        if qrole not in roles:
            errors.append(f"matrix.yaml: qa_conditions.{cond} 角色 {qrole!r} 不在 models.json roles 中")

    return errors
