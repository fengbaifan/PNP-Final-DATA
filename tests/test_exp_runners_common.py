import json

import pytest

from experiments.runners import common


def test_load_chapter_text_real():
    text = common.load_chapter_text(7)
    assert len(text) > 5000                            # 非空长文本


def test_write_run_dir_roundtrip(tmp_path):
    run = tmp_path / "B0" / "r1"
    common.write_run_dir(run,
                         entities=[{"entity_id": "e1", "name": "X", "type": "person"}],
                         relations=[{"relation_id": "r1", "subject_id": "e1",
                                     "object_id": "e2", "predicate": "p",
                                     "direction": "->", "origin": "book"}],
                         qualifiers=[{"relation_id": "r1", "qual_key": "time",
                                      "qual_value": "1665"}],
                         evidence=[],
                         cost_rows=[{"system": "B0", "run_id": "r1", "stage": "s",
                                     "tokens_in": 1, "tokens_out": 1, "calls": 1,
                                     "usd": 0.001, "seconds": 2}])
    assert (run / "entities.csv").exists() and (run / "relations.csv").exists()
    assert (run / "qualifiers.csv").exists()
    assert not (run / "evidence.csv").exists()          # 空证据不写（可选文件）
    rows = [json.loads(x) for x in (run / "cost.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[0]["usd"] == 0.001


def test_write_run_dir_empty_qualifiers_omitted(tmp_path):
    run = tmp_path / "B1" / "r1"
    common.write_run_dir(run, entities=[], relations=[], qualifiers=[], evidence=[],
                         cost_rows=[])
    assert (run / "entities.csv").exists() and not (run / "qualifiers.csv").exists()


def test_slugify():
    assert common.slugify("Guercino") == "guercino"
    assert common.slugify("A. D. Gabbiani") == "a-d-gabbiani"
    assert common.slugify("《赞助人与画家》") == "赞助人与画家"
    assert common.slugify("  ") == "entity"             # 兜底非空


def test_verify_inputs_manifest_clean_passes(monkeypatch):
    from experiments.expkit.freeze import inputs
    monkeypatch.setattr(inputs, "verify_manifest", lambda manifest, base=None: [])
    common.verify_inputs_manifest()                     # 干净：不抛


def test_verify_inputs_manifest_drift_raises(monkeypatch):
    from experiments.expkit.freeze import inputs
    monkeypatch.setattr(inputs, "verify_manifest",
                        lambda manifest, base=None: ["07_CHP-7.md: sha256 mismatch"])
    with pytest.raises(SystemExit, match="sha256 mismatch"):
        common.verify_inputs_manifest()
