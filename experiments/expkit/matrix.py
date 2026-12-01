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
    group: str
    display_name: str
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
            group=str(sdict.get("group", "")),
            display_name=str(sdict.get("display_name", name)),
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
    raw = load_raw_matrix(Path(path).resolve())
    return tuple((raw.get("tracks") or {}).keys())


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


def expected_rounds(track: str, path: Path | str = MATRIX_PATH) -> dict[str, int]:
    """返回指定模型轨（deepseek 或 glm）在正式评测中期待的 (系统 -> 轮次数)。"""
    out: dict[str, int] = {}
    for name, spec in load_systems(path).items():
        ts = spec.tracks.get(track)
        if ts is not None and ts.rounds > 0 and not ts.optional:
            out[name] = ts.rounds
    return out


def validate_matrix_consistency(
    matrix_path: Path | str = MATRIX_PATH,
    models_path: Path | str = MODELS_PATH,
) -> list[str]:
    """校验 matrix.yaml 与 models.json 角色定义的交叉一致性，返回错误列表。"""
    errors: list[str] = []
    raw = load_raw_matrix(Path(matrix_path).resolve())
    systems = load_systems(matrix_path)
    models = json.loads(Path(models_path).read_text(encoding="utf-8"))
    roles = models.get("roles") or {}

    tracks = raw.get("tracks") or {}
    if not tracks:
        errors.append("matrix.yaml: tracks 不能为空")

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
