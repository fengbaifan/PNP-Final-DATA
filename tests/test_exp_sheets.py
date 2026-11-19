import csv
import json

import pytest

from experiments.expkit.audit import sheets
def test_build_sheets_writes_one_csv_per_layer(tmp_path):
    tables = tmp_path / "tables"; tables.mkdir()
    (tables / "relations.csv").write_text(
        "relation_id,predicate,origin,status,source_file,source_span\n"
        "rel-1,created_by,book,formal,f.md,L1-2\n"
        "rel-2,cites,external,formal,f.md,L3\n", encoding="utf-8-sig")
    (tables / "alignment.csv").write_text(
        "alignment_id,decision,candidate_id,ku_id\n"
        "aln-1,same,c1,u1\naln-2,new,c2,u2\n", encoding="utf-8-sig")
    (tables / "enrichment.jsonl").write_text("\n".join(json.dumps({
        "occurrence_id": f"e{i}", "origin": o,
        "evidence_status": "verified" if i % 2 else "unverified"})
        for i, o in enumerate(["book"] * 6 + ["external"] * 4)) + "\n",
        encoding="utf-8")
    (tables / "book-statements.jsonl").write_text("\n".join(json.dumps(
        {"statement_id": f"st-{i}", "segment_id": f"chp-{7 if i < 4 else 15}:s{i}"})
        for i in range(6)) + "\n", encoding="utf-8")
    layers = {
        "relations": {"file": "relations.csv", "id": "relation_id", "format": "csv",
                  "filter": {"status": ["formal"]},
                  "strata": ["predicate", "origin"], "n": 2,
                  "adjudication_fields": ["endpoints_ok", "predicate_ok", "direction_ok",
                                           "qualifiers_ok", "evidence_ok", "verdict", "audit_note"]},
        "decisions": {"file": "alignment.csv", "id": "alignment_id", "format": "csv",
                  "filter": {}, "strata": ["decision"], "n": 2,
                  "adjudication_fields": ["identity_ok", "verdict", "audit_note"]},
        "fields": {"file": "enrichment.jsonl", "id": "occurrence_id", "format": "jsonl",
                  "filter": {"origin": ["book", "external"]}, "strata": ["origin"], "n": 5,
                  "fixed_quotas": {"book": 3, "external": 2},
                  "report_columns": ["evidence_status"],
                  "adjudication_fields": ["value_supported", "origin_correct", "audit_note"]},
        "statements": {"file": "book-statements.jsonl", "id": "statement_id", "format": "jsonl",
                   "filter": {}, "strata": ["chapter"], "derive_chapter_from": "segment_id",
                   "n": 4, "adjudication_fields": ["claim_faithful", "qualifiers_ok",
                                                    "span_ok", "audit_note"]},
    }
    out = sheets.build_sheets(tables, layers, seed=7, out_dir=tmp_path / "sheets")
    assert all((out / f"{n}.csv").exists()
               for n in ("relations", "decisions", "fields", "statements"))
    rel = list(csv.DictReader(open(out / "relations.csv", encoding="utf-8-sig")))
    assert len(rel) == 2
    assert rel[0]["predicate_ok"] == ""            # 裁决列留空
    fld = list(csv.DictReader(open(out / "fields.csv", encoding="utf-8-sig")))
    assert len(fld) == 5
    assert [r["origin"] for r in fld].count("book") == 3   # 固定配额生效
    stmt = list(csv.DictReader(open(out / "statements.csv", encoding="utf-8-sig")))
    assert len(stmt) == 4
    assert {r["chapter"] for r in stmt} == {"7", "15"}     # 派生列生效
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert meta["seed"] == 7
    assert meta["layers"]["fields"]["strata_sampled"] == {"book": 3, "external": 2}
    assert "evidence_status" in meta["layers"]["fields"]["report"]


def test_filter_excludes_and_front_matter_derives_question(tmp_path):
    tables = tmp_path / "tables"; tables.mkdir()
    (tables / "alignment.csv").write_text(
        "alignment_id,decision,candidate_id,ku_id\n"
        "aln-1,same,c1,u1\naln-2,new,c2,u2\naln-3,undecided,c3,\n",
        encoding="utf-8-sig")
    (tables / "book-statements.jsonl").write_text("\n".join(json.dumps(r) for r in [
        {"statement_id": "st-1", "segment_id": "chp-7:s1"},
        {"statement_id": "st-2", "segment_id": "front-matter:00_02:s2"}]) + "\n",
        encoding="utf-8")
    layers = {
        "decisions": {"file": "alignment.csv", "id": "alignment_id", "format": "csv",
                  "filter": {"decision": ["same", "new"]}, "strata": ["decision"], "n": 2,
                  "adjudication_fields": ["identity_ok", "audit_note"]},
        "statements": {"file": "book-statements.jsonl", "id": "statement_id", "format": "jsonl",
                   "filter": {}, "strata": ["chapter"], "derive_chapter_from": "segment_id",
                   "n": 2, "adjudication_fields": ["claim_faithful", "audit_note"]},
    }
    out = sheets.build_sheets(tables, layers, seed=3, out_dir=tmp_path / "sheets")
    dec = list(csv.DictReader(open(out / "decisions.csv", encoding="utf-8-sig")))
    assert {r["alignment_id"] for r in dec} == {"aln-1", "aln-2"}  # undecided 被排除
    stmt = {r["statement_id"]: r for r in
            csv.DictReader(open(out / "statements.csv", encoding="utf-8-sig"))}
    assert stmt["st-2"]["chapter"] == "?"                    # front-matter 派生 "?"
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert meta["layers"]["decisions"]["population"] == 2
    assert meta["layers"]["decisions"]["strata_population"] == {"new": 1, "same": 1}
    assert meta["layers"]["statements"]["strata_sampled"]["?"] == 1


def test_jsonl_union_column_order_and_missing_keys_blank(tmp_path):
    tables = tmp_path / "tables"; tables.mkdir()
    (tables / "enrichment.jsonl").write_text("\n".join(json.dumps(r) for r in [
        {"occurrence_id": "e1", "k": "a", "shared": "s", "only1": "x"},
        {"occurrence_id": "e2", "k": "b", "shared": "t", "only2": "y"}]) + "\n",
        encoding="utf-8")
    layers = {"fields": {"file": "enrichment.jsonl", "id": "occurrence_id", "format": "jsonl",
                        "filter": {}, "strata": ["k"], "n": 2,
                        "adjudication_fields": ["value_supported", "audit_note"]}}
    sheets.build_sheets(tables, layers, seed=1, out_dir=tmp_path / "sheets")
    got = list(csv.DictReader(open(tmp_path / "sheets" / "fields.csv",
                                   encoding="utf-8-sig")))
    by = {r["occurrence_id"]: r for r in got}
    assert list(got[0]) == ["occurrence_id", "k", "shared", "only1", "only2",
                            "value_supported", "audit_note"]  # 先 picked[0] 键序再补新键
    assert by["e1"]["only2"] == "" and by["e2"]["only1"] == ""  # 缺失键输出空串


def test_adjudication_field_clashing_with_source_column_raises(tmp_path):
    tables = tmp_path / "tables"; tables.mkdir()
    (tables / "relations.csv").write_text(
        "relation_id,predicate,note\nrel-1,created_by,原文备注\n", encoding="utf-8-sig")
    layers = {"relations": {"file": "relations.csv", "id": "relation_id", "format": "csv",
                        "filter": {}, "strata": ["predicate"], "n": 1,
                        "adjudication_fields": ["note"]}}
    with pytest.raises(ValueError, match="裁决列与源列冲突"):
        sheets.build_sheets(tables, layers, seed=1, out_dir=tmp_path / "sheets")
