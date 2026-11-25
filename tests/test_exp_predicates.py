import yaml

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


def test_parse_direction(tmp_path):
    f = tmp_path / "rr.yml"
    f.write_text(YML, encoding="utf-8")
    table = predicates.parse_domain_range(f)
    assert table["created_by"] == (["work"], ["person"])
    assert table["advised"] == (["person"], ["person"])


def test_decide_direction_by_ku_types():
    fwd = {"created_by": (["work"], ["person"])}
    sym = {"advised": (["person"], ["person"])}
    assert predicates.decide_direction("persons/g", "works/w", "created_by", fwd) == "<-"
    assert predicates.decide_direction("works/w", "persons/g", "created_by", fwd) == "->"
    assert predicates.decide_direction("persons/a", "persons/b", "advised", sym) == "ambiguous"
    assert predicates.decide_direction("works/w", "persons/g", "cites", fwd) == "unconstrained"


def test_decide_direction_unknown_paths():
    fwd = {"created_by": (["work"], ["person"])}
    # unknown 路径一：任一端 ku_type 解析不出类型
    assert predicates.decide_direction("some/random/path", "persons/g", "created_by", fwd) == "unknown"
    # unknown 路径二：两端类型均可解析，但对谓词既非正向也非反向（标签错配），同入裁决队列
    assert predicates.decide_direction("works/w", "places/p", "created_by", fwd) == "unknown"


def test_ku_type_variants():
    assert predicates.ku_type("units/persons/guercino") == "person"
    assert predicates.ku_type("units/works/altarpiece") == "work"
    assert predicates.ku_type("persons/g") == "person"          # 无 units 前缀两段
    assert predicates.ku_type("terms/venetian-society") == "term"
    assert predicates.ku_type("some/random/path") is None
    assert predicates.ku_type("units/persons/") is None        # 尾斜杠被 strip 成两段 units/persons，units 非类型段
    assert predicates.ku_type("units/persons/a/b") is None     # 超三段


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


def test_load_roundtrip_feeds_decide_direction(tmp_path):
    src = tmp_path / "rr.yml"; src.write_text(YML, encoding="utf-8")
    out = tmp_path / "predicates.json"
    predicates.generate(src, out)
    table = predicates.load(out)
    assert table["created_by"] == (["work"], ["person"])
    assert predicates.decide_direction("works/w", "persons/g", "created_by", table) == "->"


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
