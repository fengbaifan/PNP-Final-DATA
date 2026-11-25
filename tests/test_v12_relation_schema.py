from __future__ import annotations

from pathlib import Path
import yaml

from scripts._relation_schema import (
    INVERSE_DISPLAY_ONLY,
    INVERSE_MAP,
    LEGACY_GENERIC_RELATION_TYPES,
    MIGRATION_FLIP_MAP,
    RELATION_TYPES,
)

BASE = Path(__file__).resolve().parents[1]
DOMAIN_RANGE_YML = BASE / "01-domain" / "relation-domain-range.yml"


def test_v12_canonical_types_have_no_storable_inverse_pairs():
    """规范存储谓词表中不得同时存在互逆的非对称谓词对。"""
    raw = yaml.safe_load(DOMAIN_RANGE_YML.read_text(encoding="utf-8"))
    dr = raw["domain_range"]
    symmetric_set = {p for p, spec in dr.items() if spec.get("symmetric") is True}

    for pred, inv in INVERSE_MAP.items():
        assert pred in RELATION_TYPES, f"inverse 键 {pred} 必须是可存储规范谓词"
        if pred == inv or pred in symmetric_set:
            continue
        assert inv not in RELATION_TYPES, (
            f"非对称谓词 {pred!r} 的反向标签 {inv!r} 仍在可存储 RELATION_TYPES 中，"
            "违反 v12 单向规范存储约束"
        )
        assert inv in INVERSE_DISPLAY_ONLY, (
            f"反向标签 {inv!r} 必须在 INVERSE_DISPLAY_ONLY 中登记"
        )


def test_v12_domain_range_completeness_and_glosses():
    raw = yaml.safe_load(DOMAIN_RANGE_YML.read_text(encoding="utf-8"))
    assert raw["version"] == 12
    dr = raw["domain_range"]

    # 新增空间/驻留/馆藏拆分谓词齐全，且 located_at 收窄为 work -> place
    for required in ("active_at", "located_in", "housed_at", "installed_at", "located_at"):
        assert required in dr
    assert dr["located_at"]["domain"] == ["work"]
    assert dr["located_at"]["range"] == ["place"]

    for pred, spec in dr.items():
        assert pred in RELATION_TYPES, f"{pred} 不在 relation-types.yml 的 types 中"
        assert isinstance(spec.get("domain"), list) and spec["domain"]
        assert isinstance(spec.get("range"), list) and spec["range"]
        assert isinstance(spec.get("gloss_zh"), str) and spec["gloss_zh"].strip(), f"{pred} 缺中文定义 gloss_zh"
        assert isinstance(spec.get("gloss_en"), str) and spec["gloss_en"].strip(), f"{pred} 缺英文定义 gloss_en"
        assert isinstance(spec.get("symmetric"), bool), f"{pred} 缺布尔字段 symmetric"
        if spec["symmetric"]:
            assert spec["domain"] == spec["range"], f"对称谓词 {pred} 的 domain 与 range 必须一致"


def test_v12_migration_flip_map_targets_canonical_types():
    assert MIGRATION_FLIP_MAP, "MIGRATION_FLIP_MAP 不能为空"
    assert not (RELATION_TYPES & INVERSE_DISPLAY_ONLY)
    assert not (RELATION_TYPES & LEGACY_GENERIC_RELATION_TYPES)
    for old_inv, canon in MIGRATION_FLIP_MAP.items():
        assert old_inv not in RELATION_TYPES
        assert old_inv in INVERSE_DISPLAY_ONLY
        assert canon in RELATION_TYPES
