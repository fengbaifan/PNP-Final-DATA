import csv
import json

import pytest

from experiments.runners.baselines import onestep


class FakeClient:
    sampling_channel = "http"        # 直连客户端：会下发采样参数
    def __init__(self, content):
        self.content = content
        self.prompts = []
    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.prompts.append(messages[0]["content"])
        return self.content, {"prompt_tokens": 100, "completion_tokens": 50}
    def cost_row(self, usage, system, run_id, stage, seconds):
        return {"system": system, "run_id": run_id, "stage": stage,
                "tokens_in": usage["prompt_tokens"], "tokens_out": usage["completion_tokens"],
                "calls": 1, "usd": 0.001, "seconds": seconds}


def _out(entities, relations):
    return json.dumps({"entities": entities, "relations": relations}, ensure_ascii=False)


def test_onestep_run_writes_layout(tmp_path):
    fc = FakeClient(_out(
        [{"name": "Guercino", "type": "person"}, {"name": "Altarpiece", "type": "work"}],
        [{"subject": "Guercino", "object": "Altarpiece", "predicate": "created_by",
          "qualifiers": {"time": "1665"}}]))
    run_dir = onestep.run(chapter_text="CH7 TEXT", client=fc,
                          out_root=tmp_path, run_id="r1")
    assert run_dir == tmp_path / "Onestep" / "r1"
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert len(ents) == 2 and ents[0]["type"] == "person"
    rels = list(csv.DictReader(open(run_dir / "relations.csv", encoding="utf-8-sig")))
    assert rels[0]["subject_id"] == ents[0]["entity_id"]
    assert rels[0]["origin"] == "book"
    quals = list(csv.DictReader(open(run_dir / "qualifiers.csv", encoding="utf-8-sig")))
    assert quals[0]["qual_value"] == "1665"
    assert not (run_dir / "evidence.csv").exists()
    cost = [json.loads(x) for x in (run_dir / "cost.jsonl").read_text(encoding="utf-8").splitlines()]
    assert cost[0]["system"] == "Onestep" and cost[0]["stage"] == "onestep"
    assert "{CHAPTER_TEXT}" not in fc.prompts[0] and "CH7 TEXT" in fc.prompts[0]


def test_run_meta_records_only_what_the_client_channel_sends(tmp_path):
    """同一个角色配置经无头命令行客户端运行时采样设置并不会下发：运行记录写空值，不照抄配置；
    经直连客户端运行时才写下发了什么。"""
    class HeadlessClient(FakeClient):
        sampling_channel = "claude-cli"

    headless = onestep.run(
        chapter_text="t", client=HeadlessClient(_out([{"name": "X", "type": "term"}], [])),
        out_root=tmp_path, run_id="r1",
        role_cfg={"provider": "claude-cli", "model": "glm-5.3", "thinking": "disabled"})
    meta = json.loads((headless / "_meta.json").read_text(encoding="utf-8"))
    assert meta["temperature"] is None and meta["thinking"] is None

    direct = onestep.run(
        chapter_text="t", client=FakeClient(_out([{"name": "X", "type": "term"}], [])),
        out_root=tmp_path, run_id="r2",
        role_cfg={"provider": "deepseek", "model": "deepseek-flash", "thinking": "disabled"})
    meta = json.loads((direct / "_meta.json").read_text(encoding="utf-8"))
    assert meta["temperature"] == 0.0 and meta["thinking"] == "disabled"


def test_onestep_fenced_object_output(tmp_path):
    fc = FakeClient("```json\n" + _out([{"name": "X", "type": "term"}], []) + "\n```")
    run_dir = onestep.run(chapter_text="t", client=fc, out_root=tmp_path, run_id="r1")
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert len(ents) == 1


def test_onestep_duplicate_names_get_unique_ids(tmp_path):
    fc = FakeClient(_out(
        [{"name": "Venice", "type": "place"}, {"name": "Venice", "type": "institution"}],
        []))
    run_dir = onestep.run(chapter_text="t", client=fc, out_root=tmp_path, run_id="r1")
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert {e["entity_id"] for e in ents} == {"venice", "venice-2"}


def test_onestep_empty_result_raises_after_retry(tmp_path):
    fc = FakeClient(_out([], []))
    with pytest.raises(ValueError, match="空结果"):
        onestep.run(chapter_text="t", client=fc, out_root=tmp_path, run_id="r1")
    assert len(fc.prompts) == 2


def test_onestep_invalid_output_raises(tmp_path):
    fc = FakeClient("这不是 JSON")
    with pytest.raises(ValueError):
        onestep.run(chapter_text="t", client=fc, out_root=tmp_path, run_id="r1")


def test_onestep_ghost_endpoint_declared_in_entities(tmp_path):
    fc = FakeClient(_out(
        [{"name": "Guercino", "type": "person"}],
        [{"subject": "Guercino", "object": "Santa Lucia", "predicate": "depicts",
          "qualifiers": {}}]))
    run_dir = onestep.run(chapter_text="t", client=fc, out_root=tmp_path, run_id="r1")
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    rels = list(csv.DictReader(open(run_dir / "relations.csv", encoding="utf-8-sig")))
    assert len(ents) == 2
    ghost = ents[1]
    assert ghost["entity_id"] == "santa-lucia" and ghost["type"] == ""
    assert rels[0]["object_id"] == ghost["entity_id"]


def test_truncated_or_fieldless_output_is_rejected(tmp_path):
    """输出被截断、或实体缺名称时不能当成一次成功的运行。"""
    truncated = '{"entities": [{"name": "Guercino", "type": "person"}, {"name": "Altarpiece", "type": "wor'
    with pytest.raises(ValueError, match="截断"):
        onestep.run(chapter_text="CH7 TEXT", client=FakeClient(truncated), out_root=tmp_path, run_id="r1")
    fieldless = _out([{"name": "Guercino", "type": "person"}, {"type": "work"}], [])
    with pytest.raises(ValueError, match="entities 第 1 项缺 name"):
        onestep.run(chapter_text="CH7 TEXT", client=FakeClient(fieldless), out_root=tmp_path, run_id="r2")
