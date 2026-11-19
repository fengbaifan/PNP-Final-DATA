from experiments.expkit.match import goldadapt
TABLE = {"created_by": (["work"], ["person"]),
         "advised": (["person"], ["person"])}


def test_adapt_relations_schema_and_direction():
    sheet_rows = [
        {"relation_id": "rel-1", "subject_ku_id": "units/works/altarpiece",
         "object_ku_id": "units/persons/guercino", "predicate": "created_by",
         "endpoints_ok": "true", "predicate_ok": "true", "direction_ok": "",
         "verdict": "formal", "audit_note": ""},
        {"relation_id": "rel-2", "subject_ku_id": "units/persons/a",
         "object_ku_id": "units/persons/b", "predicate": "advised",
         "endpoints_ok": "true", "predicate_ok": "true", "direction_ok": "",
         "verdict": "formal", "audit_note": ""},
    ]
    out = goldadapt.adapt_relations(sheet_rows, TABLE)
    assert out[0] == {"id": "rel-1", "subj": "units/works/altarpiece",
                      "obj": "units/persons/guercino", "pred": "created_by",
                      "dir": "->", "direction_source": "derived"}
    assert out[1]["dir"] == "ambiguous"          # 对称谓词 → 待裁决，不静默定向


def test_adapt_relations_unknown_direction_flags():
    rows = [{"relation_id": "r", "subject_ku_id": "units/persons/x",
             "object_ku_id": "units/places/y", "predicate": "created_by",
             "endpoints_ok": "t", "predicate_ok": "t", "direction_ok": "",
             "verdict": "formal", "audit_note": ""}]
    out = goldadapt.adapt_relations(rows, TABLE)
    assert out[0]["dir"] == "unknown"            # 类型组合不合法 → 裁决队列


def test_adapt_entities_schema():
    rows = [{"candidate_id": "c1", "suggested_type": "person", "merge_target": "",
             "type_ok": "true", "boundary_verdict": "keep", "audit_note": ""}]
    out = goldadapt.adapt_entities(rows)
    assert out == [{"gold_id": "c1", "type": "person"}]


def test_adapt_entities_corrected_type_overrides():
    rows = [{"candidate_id": "c1", "suggested_type": "person",
             "corrected_type": "institution", "type_ok": "false",
             "boundary_verdict": "keep", "audit_note": ""},
            {"candidate_id": "c2", "suggested_type": "person",
             "corrected_type": "", "type_ok": "true",
             "boundary_verdict": "keep", "audit_note": ""}]
    out = goldadapt.adapt_entities(rows)
    assert out[0]["type"] == "institution"   # 非空修正列以审定者为准
    assert out[1]["type"] == "person"        # 空修正列回落 suggested_type


def test_adapt_relations_corrected_direction_overrides():
    base = {"endpoints_ok": "true", "predicate_ok": "true", "direction_ok": "",
            "verdict": "formal", "audit_note": ""}
    rows = [
        {"relation_id": "rel-a", "subject_ku_id": "units/persons/a",
         "object_ku_id": "units/persons/b", "predicate": "advised",
         "corrected_direction": "<-", **base},                       # 派生 ambiguous
        {"relation_id": "rel-b", "subject_ku_id": "units/works/altarpiece",
         "object_ku_id": "units/persons/guercino", "predicate": "created_by",
         "corrected_direction": "<-", **base},                       # 覆盖派生 ->
        {"relation_id": "rel-c", "subject_ku_id": "units/works/altarpiece",
         "object_ku_id": "units/persons/guercino", "predicate": "created_by",
         "corrected_direction": "", **base},                         # 空列回落派生
    ]
    out = goldadapt.adapt_relations(rows, TABLE)
    assert out[0]["dir"] == "<-" and out[0]["direction_source"] == "human"
    assert out[1]["dir"] == "<-" and out[1]["direction_source"] == "human"
    assert out[2]["dir"] == "->" and out[2]["direction_source"] == "derived"
    # 非法方向值必须 raise，不许静默吞成待裁决
    bad = [{"relation_id": "rel-x", "subject_ku_id": "units/persons/a",
            "object_ku_id": "units/persons/b", "predicate": "advised",
            "corrected_direction": "sideways", **base}]
    try:
        goldadapt.adapt_relations(bad, TABLE)
        raised = False
    except ValueError:
        raised = True
    assert raised


def test_adapt_decisions_gfld_gstmt_passthrough():
    assert goldadapt.adapt_decisions([
        {"alignment_id": "aln-1", "decision": "same", "identity_ok": "true",
         "verdict": "confirmed", "audit_note": ""}]) == [
        {"gold_id": "aln-1", "decision": "same"}]
    assert goldadapt.adapt_fields([
        {"occurrence_id": "occ-1", "origin": "book", "value_supported": "true",
         "origin_correct": "true", "audit_note": ""}]) == [
        {"item_id": "occ-1", "origin": "book"}]
    assert goldadapt.adapt_statements([
        {"statement_id": "st-1", "claim_faithful": "true", "qualifiers_ok": "",
         "span_ok": "true", "audit_note": ""}]) == [
        {"gold_id": "st-1"}]


def test_filter_adjudicated():
    rows = [{"id": "1", "verdict": "formal"}, {"id": "2", "verdict": ""},
            {"id": "3", "verdict": "pending"}]
    assert goldadapt.filter_adjudicated(rows, "verdict", keep=("formal",)) == [
        {"id": "1", "verdict": "formal"}]


def test_filter_adjudicated_missing_column_raises():
    rows = [{"id": "1", "gold_verdict": "formal"},   # 列名拼错/喂错层
            {"id": "2", "gold_verdict": ""}]
    try:
        goldadapt.filter_adjudicated(rows, "verdict", keep=("formal",))
        raised = False
    except ValueError as e:
        raised = True
        assert "verdict" in str(e)
    assert raised


def test_filter_adjudicated_explicit_keep():
    rows = [{"id": "1", "verdict": "formal"}, {"id": "2", "verdict": "confirmed"},
            {"id": "3", "verdict": ""}]
    assert goldadapt.filter_adjudicated(rows, "verdict",
                                        keep=("formal", "confirmed")) == [
        rows[0], rows[1]]
    assert goldadapt.filter_adjudicated(rows, "verdict", keep=("confirmed",)) == [
        rows[1]]
    # keep 无默认值：省略即 TypeError，强制调用方显式声明语义
    try:
        goldadapt.filter_adjudicated(rows, "verdict")
        raised = False
    except TypeError:
        raised = True
    assert raised
