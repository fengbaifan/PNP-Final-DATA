from experiments.expkit.match import predicates
YML = """
version: 1
domain_range:
  created_by: {domain: [work], range: [person]}
  advised: {domain: [person], range: [person]}
"""

BAD_TYPE_YML = """
version: 1
domain_range:
  created_by: {domain: [work], range: [personn]}
"""


def test_generate_writes_json(tmp_path):
    import json
    src = tmp_path / "rr.yml"; src.write_text(YML, encoding="utf-8")
    out = tmp_path / "predicates.json"
    predicates.generate(src, out)
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["source"] == "01-domain/relation-domain-range.yml"
    assert data["version"] == 1
    assert data["domain_range"]["created_by"] == {"domain": ["work"], "range": ["person"]}
    assert sorted(data["predicates"]) == ["advised", "created_by"]


def test_generate_source_version_overrides(tmp_path):
    import json
    src = tmp_path / "rr.yml"; src.write_text(YML, encoding="utf-8")
    out = tmp_path / "p.json"
    predicates.generate(src, out, source="x/other.yml", version=99)
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["source"] == "x/other.yml"
    assert data["version"] == 99


def test_generate_deterministic_bytes(tmp_path):
    src = tmp_path / "rr.yml"; src.write_text(YML, encoding="utf-8")
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    predicates.generate(src, a)
    predicates.generate(src, b)
    assert a.read_bytes() == b.read_bytes()


def test_generate_rejects_unknown_types(tmp_path):
    src = tmp_path / "bad.yml"; src.write_text(BAD_TYPE_YML, encoding="utf-8")
    try:
        predicates.generate(src, tmp_path / "bad.json")
        raised = False
    except ValueError:
        raised = True
    assert raised


def test_load_roundtrip(tmp_path):
    src = tmp_path / "rr.yml"; src.write_text(YML, encoding="utf-8")
    out = tmp_path / "predicates.json"
    predicates.generate(src, out)
    table = predicates.load(out)
    assert table["created_by"] == (["work"], ["person"])
    assert table["advised"] == (["person"], ["person"])


def test_compat_and_symmetric_accept_path_and_dict(tmp_path):
    import json
    yml = """
version: 12
domain_range:
  created_by: {domain: [work], range: [person], symmetric: false, gloss_zh: "创作"}
  friend_of: {domain: [person], range: [person], symmetric: true, gloss_zh: "朋友"}
  located_at: {domain: [work], range: [place], symmetric: false}
  installed_at: {domain: [work], range: [place], symmetric: false}
compat_groups:
  spatial: [located_at, installed_at]
"""
    src = tmp_path / "rr12.yml"
    src.write_text(yml, encoding="utf-8")
    out = tmp_path / "predicates.json"
    predicates.generate(src, out)

    raw = predicates.load_raw(out)
    assert isinstance(raw, dict) and json.loads(out.read_text(encoding="utf-8"))["version"] == 12
    assert predicates.symmetric_predicates(out) == {"friend_of"}
    assert predicates.symmetric_predicates(raw) == {"friend_of"}
    assert predicates.compat_classes(out) == {frozenset({"located_at", "installed_at"})}
    assert predicates.compat_classes(raw) == {frozenset({"located_at", "installed_at"})}
    assert "created_by" in predicates.prompt_glossary_lines(raw)
