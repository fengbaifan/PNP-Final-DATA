from __future__ import annotations

from scripts.migrate_tables_v12 import (
    infer_statement_kind,
    migrate_relation_rows,
    migrate_statement_records,
)


def test_migrate_relations_flips_inverses_and_deduplicates():
    ku_types = {
        "units/persons/guercino": "person",
        "units/works/st-petronilla": "work",
        "units/persons/urban-viii": "person",
    }
    rows = [
        {
            "relation_id": "rel-1",
            "subject_ku_id": "units/persons/guercino",
            "object_ku_id": "units/works/st-petronilla",
            "predicate": "creator_of",
            "time": "1623",
            "role": "",
            "scope": "",
            "origin": "book",
            "status": "formal",
            "source_id": "s1",
            "source_span": "L1-L2",
            "source_file": "02-sources/02-Markdown/01_CHP-1.md",
            "note": "反向旧行",
        },
        {
            "relation_id": "rel-2",
            "subject_ku_id": "units/works/st-petronilla",
            "object_ku_id": "units/persons/guercino",
            "predicate": "created_by",
            "time": "1623",
            "role": "",
            "scope": "",
            "origin": "book",
            "status": "formal",
            "source_id": "s1",
            "source_span": "L1-L2",
            "source_file": "02-sources/02-Markdown/01_CHP-1.md",
            "note": "更完整的正向既有记录说明",
        },
        {
            "relation_id": "rel-3",
            "subject_ku_id": "units/persons/urban-viii",
            "object_ku_id": "units/persons/guercino",
            "predicate": "patron_of",
            "time": "",
            "role": "",
            "scope": "",
            "origin": "book",
            "status": "formal",
            "source_id": "s1",
            "source_span": "L3-L4",
            "source_file": "02-sources/02-Markdown/01_CHP-1.md",
            "note": "",
        },
    ]
    out, stats = migrate_relation_rows(rows, ku_types)
    assert stats["flipped_total"] == 2
    assert stats["dedup_merged_count"] == 1
    assert len(out) == 2
    assert out[0]["relation_id"] == "rel-2"
    assert out[0]["predicate"] == "created_by"
    assert out[0]["polarity"] == "affirmed"
    assert out[0]["modality"] == "stated"
    assert out[1]["predicate"] == "patronized_by"
    assert out[1]["subject_ku_id"] == "units/persons/guercino"
    assert out[1]["object_ku_id"] == "units/persons/urban-viii"

    # 幂等性验证
    out2, stats2 = migrate_relation_rows(out, ku_types)
    assert out2 == out
    assert stats2["flipped_total"] == 0


def test_migrate_located_at_deterministic_routing_no_guessing():
    ku_types = {
        "units/persons/p1": "person",
        "units/places/rome": "place",
        "units/places/palazzo": "place",
        "units/institutions/uffizi": "institution",
        "units/archives/letter1": "archive",
        "units/works/painting1": "work",
    }
    base = {
        "time": "", "role": "", "scope": "", "origin": "book",
        "status": "formal", "source_id": "s1", "source_span": "L1", "source_file": "x.md", "note": "",
    }
    rows = [
        {"relation_id": "r1", "subject_ku_id": "units/persons/p1", "object_ku_id": "units/places/rome", "predicate": "located_at", **base},
        {"relation_id": "r2", "subject_ku_id": "units/places/palazzo", "object_ku_id": "units/places/rome", "predicate": "located_at", **base},
        {"relation_id": "r3", "subject_ku_id": "units/archives/letter1", "object_ku_id": "units/institutions/uffizi", "predicate": "located_at", **base},
        {"relation_id": "r4", "subject_ku_id": "units/works/painting1", "object_ku_id": "units/institutions/uffizi", "predicate": "located_at", **base},
        {"relation_id": "r5", "subject_ku_id": "units/works/painting1", "object_ku_id": "units/places/palazzo", "predicate": "located_at", **base},
    ]
    out, _ = migrate_relation_rows(rows, ku_types)
    by_id = {r["relation_id"]: r["predicate"] for r in out}
    assert by_id == {
        "r1": "active_at",
        "r2": "located_in",
        "r3": "housed_at",
        "r4": "housed_at",
        "r5": "located_at",  # work -> place 保留空间超类，不盲猜 installed_at vs housed_at
    }


def test_migrate_statement_kind_classification():
    records = [
        {
            "statement_id": "s1",
            "segment_id": "seg1",
            "subject_candidate_id": None,
            "object_candidate_id": "cand-1",
            "predicate": "career_pattern",
            "qualifiers": {"text_layer": "authorial generalization", "relation_candidate": True, "open_endpoint_reason": "unnamed prelate"},
        },
        {
            "statement_id": "s2",
            "segment_id": "seg1",
            "subject_candidate_id": "cand-1",
            "object_candidate_id": "cand-2",
            "predicate": "commissioned_by",
            "qualifiers": {"relation_candidate": True},
        },
        {
            "statement_id": "s3",
            "segment_id": "seg1",
            "subject_candidate_id": "cand-1",
            "object_candidate_id": None,
            "predicate": "birth_year",
            "qualifiers": {"relation_candidate": False},
        },
    ]
    out, stats = migrate_statement_records(records)
    assert [r["statement_kind"] for r in out] == ["generalization", "relational", "attribute"]
    assert stats["by_kind"] == {"attribute": 1, "generalization": 1, "relational": 1}
    assert infer_statement_kind(out[1]) == "relational"
