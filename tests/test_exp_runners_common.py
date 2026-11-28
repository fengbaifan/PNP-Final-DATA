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


def test_run_meta_temperature_only_records_what_was_sent(tmp_path):
    """S6：CLI 通道不下发采样参数，_meta 必须记 null 而不是 0.0。"""
    cli_meta = common.write_run_meta(
        tmp_path / "glm", system="Onestep", run_id="r1", role="onestep_glm",
        role_cfg={"provider": "claude-cli", "model": "glm-5.3"})
    meta = json.loads(cli_meta.read_text(encoding="utf-8"))
    assert meta["temperature"] is None                    # 未下发 ≠ 0.0
    assert "未下发" in meta["temperature_note"]

    api_meta = common.write_run_meta(
        tmp_path / "ds", system="Onestep", run_id="r1", role="onestep_main",
        role_cfg={"provider": "deepseek", "model": "deepseek-flash"})
    api = json.loads(api_meta.read_text(encoding="utf-8"))
    assert api["temperature"] == 0.0                      # OpenAI 兼容通道实下发
    assert "实下发" in api["temperature_note"]

    unknown = json.loads((common.write_run_meta(
        tmp_path / "x", system="Onestep", run_id="r1")).read_text(encoding="utf-8"))
    assert unknown["temperature"] is None                 # 通道不可核对时不记值


def test_sampling_record_cli_providers_are_all_covered():
    for provider in ("claude-cli", "agy-cli"):
        rec = common.sampling_record({"provider": provider})
        assert rec["temperature"] is None and rec["temperature_note"]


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
