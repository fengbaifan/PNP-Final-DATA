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


def test_run_meta_records_the_sampling_of_the_channel_that_was_used(tmp_path):
    """采样设置按实际使用的通道记录，不按服务方名字推断：同一条角色配置，直连与经框架调用都会下发；
    换到无头命令行通道，配置里写着 disabled 也没下发，只能记空值。"""
    role_cfg = {"provider": "deepseek", "model": "deepseek-flash", "thinking": "disabled"}

    def meta(name: str, sampling: dict) -> dict:
        return json.loads(common.write_run_meta(
            tmp_path / name, system="X", run_id="r1", role_cfg=role_cfg, sampling=sampling,
        ).read_text(encoding="utf-8"))

    http = meta("http", common.sampling_record(role_cfg, "http"))
    assert http["temperature"] == 0.0 and http["thinking"] == "disabled"
    assert "实下发" in http["temperature_note"]

    framework = meta("fw", common.sampling_record(role_cfg, "framework"))
    assert framework["temperature"] == 0.0 and framework["thinking"] == "disabled"
    assert "框架" in framework["temperature_note"]

    cli = meta("cli", common.sampling_record(role_cfg, "claude-cli"))
    assert cli["temperature"] is None and cli["thinking"] is None
    assert "未下发" in cli["temperature_note"]


def test_sampling_without_a_thinking_switch_is_recorded_as_not_sent():
    """角色没配思考开关时哪个通道都不下发它，记录写 None，而不是把缺省当成 disabled。"""
    for channel in ("http", "framework", "agy-cli"):
        assert common.sampling_record({}, channel)["thinking"] is None


def test_framework_call_params_match_the_direct_channel():
    """交给框架的采样参数与直连通道下发的是同一组；角色没配思考开关就不带这一项。"""
    assert common.framework_call_params({"thinking": "disabled"}) == {
        "temperature": 0.0, "extra_body": {"thinking": {"type": "disabled"}}}
    assert common.framework_call_params({}) == {"temperature": 0.0}


def test_run_meta_requires_the_caller_to_say_what_was_sent(tmp_path):
    """不说明采样设置就写不了运行记录，免得退回按服务方名字推断。"""
    with pytest.raises(TypeError, match="sampling"):
        common.write_run_meta(tmp_path / "x", system="X", run_id="r1",
                              role_cfg={"provider": "deepseek"})
