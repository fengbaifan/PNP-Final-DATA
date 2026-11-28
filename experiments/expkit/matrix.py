"""声明式实验矩阵（experiments/configs/matrix.yaml）读取与一致性校验。

将散落在 models.json、stage1-manifest.json、rule_layer.py 与 prepare_ours.py 中的
参评系统、模型轨、轮次期待、受控词表契约与行级证据契约收敛至单一真源。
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
STAGE1_MANIFEST_PATH = CONFIGS_DIR / "stage1-manifest.json"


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
    stage1_rounds: int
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
            stage1_rounds=int(sdict.get("stage1_rounds", 0)),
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
    # 支持带 track 前缀的键（如 "glm/Onestep"）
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


def expected_stage2_rounds(track: str, path: Path | str = MATRIX_PATH) -> dict[str, int]:
    """返回指定模型轨（deepseek 或 glm）在 Stage2 正式评测中期待的 (系统 -> 轮次数)。"""
    out: dict[str, int] = {}
    for name, spec in load_systems(path).items():
        ts = spec.tracks.get(track)
        if ts is not None and ts.rounds > 0 and not ts.optional:
            out[name] = ts.rounds
    return out


def validate_matrix_consistency(
    matrix_path: Path | str = MATRIX_PATH,
    models_path: Path | str = MODELS_PATH,
    stage1_path: Path | str = STAGE1_MANIFEST_PATH,
) -> list[str]:
    """校验 matrix.yaml 与 models.json、stage1-manifest.json 的交叉一致性，返回错误列表。"""
    errors: list[str] = []
    raw = load_raw_matrix(Path(matrix_path).resolve())
    systems = load_systems(matrix_path)
    models = json.loads(Path(models_path).read_text(encoding="utf-8"))
    roles = models.get("roles") or {}
    d1 = models.get("d1_matrix") or {}
    stage1 = json.loads(Path(stage1_path).read_text(encoding="utf-8"))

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

    # 与 models.json d1_matrix 对账
    d1_tracks = ((d1.get("formal_main_table") or {}).get("model_tracks") or {})
    for tname, tblock in d1_tracks.items():
        for sys_name, role_name in (tblock.get("system_roles") or {}).items():
            if sys_name not in systems:
                errors.append(f"models.json d1_matrix: 系统 {sys_name!r} 未在 matrix.yaml 声明")
                continue
            ts = systems[sys_name].tracks.get(tname)
            if ts is None or ts.role != role_name:
                errors.append(
                    f"matrix.yaml 与 models.json d1_matrix 角色不一致: {tname}/{sys_name} "
                    f"({getattr(ts, 'role', None)!r} vs {role_name!r})"
                )

    # 与 stage1-manifest.json Stage1-Run.system_rounds 对账
    s1_rounds = ((stage1.get("Stage1-Run") or {}).get("system_rounds") or {})
    matrix_s1 = {k: v.stage1_rounds for k, v in systems.items() if v.stage1_rounds > 0}
    if s1_rounds != matrix_s1:
        errors.append(
            f"matrix.yaml stage1_rounds 与 stage1-manifest.json 不一致: {matrix_s1} vs {s1_rounds}"
        )

    return errors
