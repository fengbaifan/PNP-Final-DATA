"""Load and validate the single controlled relation vocabulary (v12)."""
from __future__ import annotations

from pathlib import Path

import yaml


BASE = Path(__file__).resolve().parents[1]
SCHEMA_PATH = (
    BASE
    / ".agents"
    / "skills"
    / "ingest"
    / "references"
    / "relation-types.yml"
)


def load_relation_schema(
    path: Path = SCHEMA_PATH,
) -> tuple[set[str], set[str], set[str], dict[str, str], dict[str, str]]:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    raw_types = data.get("types") or []
    raw_inverse_display = data.get("inverse_display_only") or []
    raw_legacy = data.get("legacy_generic_types") or []
    inverse = data.get("inverse") or {}
    flip_migration = data.get("inverse_flip_migration") or {}

    if not isinstance(raw_types, list) or not all(isinstance(item, str) for item in raw_types):
        raise ValueError("relation schema types must be a string list")
    if len(raw_types) != len(set(raw_types)):
        raise ValueError("relation schema contains duplicate controlled types")
    if not isinstance(raw_inverse_display, list) or not all(
        isinstance(item, str) for item in raw_inverse_display
    ):
        raise ValueError("relation schema inverse_display_only must be a string list")
    if len(raw_inverse_display) != len(set(raw_inverse_display)):
        raise ValueError("relation schema contains duplicate inverse_display_only labels")
    if not isinstance(raw_legacy, list) or not all(isinstance(item, str) for item in raw_legacy):
        raise ValueError("relation schema legacy_generic_types must be a string list")
    if not isinstance(inverse, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in inverse.items()
    ):
        raise ValueError("relation schema inverse must map strings to strings")
    if not isinstance(flip_migration, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in flip_migration.items()
    ):
        raise ValueError("relation schema inverse_flip_migration must map strings to strings")

    controlled = set(raw_types)
    inverse_display = set(raw_inverse_display)
    legacy = set(raw_legacy)

    if controlled & inverse_display:
        raise ValueError(
            f"controlled types and inverse_display_only must not overlap: {sorted(controlled & inverse_display)}"
        )
    if controlled & legacy:
        raise ValueError("controlled and legacy generic relation types must not overlap")
    if inverse_display & legacy:
        raise ValueError("inverse_display_only and legacy generic relation types must not overlap")

    unknown_inv_keys = set(inverse) - controlled
    if unknown_inv_keys:
        raise ValueError(f"relation schema inverse keys must be canonical types: {sorted(unknown_inv_keys)}")
    unknown_inv_vals = set(inverse.values()) - (controlled | inverse_display)
    if unknown_inv_vals:
        raise ValueError(f"relation schema inverse references unknown types: {sorted(unknown_inv_vals)}")

    bad_flip_keys = set(flip_migration) - inverse_display
    if bad_flip_keys:
        raise ValueError(
            f"inverse_flip_migration keys must be in inverse_display_only: {sorted(bad_flip_keys)}"
        )
    bad_flip_vals = set(flip_migration.values()) - controlled
    if bad_flip_vals:
        raise ValueError(
            f"inverse_flip_migration targets must be canonical types: {sorted(bad_flip_vals)}"
        )

    return controlled, inverse_display, legacy, dict(inverse), dict(flip_migration)


(
    RELATION_TYPES,
    INVERSE_DISPLAY_ONLY,
    LEGACY_GENERIC_RELATION_TYPES,
    INVERSE_MAP,
    MIGRATION_FLIP_MAP,
) = load_relation_schema()
VALID_RELATION_TYPES = RELATION_TYPES | LEGACY_GENERIC_RELATION_TYPES
