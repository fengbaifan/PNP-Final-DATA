import pytest
from pydantic import ValidationError

from experiments.expkit.synth.candidates.schemas import MentionsOutput, StatementOut, pydantic_problems


def test_mention_output_normalizes():
    out = MentionsOutput.model_validate({"mentions": [
        {"text": "Pietro Tacca", "type": "person", "group": "G4", "context": "sculptor Pietro Tacca whom"}]})
    assert out.mentions[0].group == "g4"


def test_mention_output_rejects_bad_fields():
    with pytest.raises(ValidationError):    # 多出的字段
        MentionsOutput.model_validate({"mentions": [
            {"text": "Tacca", "type": "person", "group": "g1", "context": "Tacca was", "note": "x"}]})


def test_pydantic_problems_is_one_line_per_error_in_field_order():
    with pytest.raises(ValidationError) as caught:
        MentionsOutput.model_validate({"mentions": [
            {"text": "Tacca", "type": "artist", "group": "E1", "context": "Pietro"}]})
    assert pydantic_problems(caught.value) == [
        "mentions.0.type: 类型须为九类之一或 other",
        "mentions.0.group: 组号须形如 g1、g2……",
        "mentions.0.context: 上下文须包含提及文字",
    ]


def test_statement_output_normalizes_ids_and_qualifiers():
    st = StatementOut(subject="E9", predicate="worked for", object="Florentine sculptor", kind="attribute",
                      qualifiers={"modality": "", "time": "1635"}, evidence="x")
    assert st.subject == "e9" and st.qualifiers.given() == {"time": "1635"}
    rel = StatementOut(subject="e5", predicate="travelled_to", object="E6", kind="relation",
                       qualifiers={"polarity": "affirmed", "modality": "hypothetical"}, evidence="x")
    assert rel.object == "e6" and rel.qualifiers.given() == {"modality": "hypothetical"}
    bare = StatementOut(subject="e1", predicate="p", object="v", kind="attribute", evidence="x")
    assert bare.qualifiers.given() == {}
    with pytest.raises(ValidationError):    # kind 只有两种
        StatementOut(subject="e5", predicate="x", object="e6", kind="event", evidence="x")
