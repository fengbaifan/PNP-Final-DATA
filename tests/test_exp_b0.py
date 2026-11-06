import csv
import json

import pytest

from experiments.runners import b0_naive


class FakeClient:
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


def test_b0_run_writes_layout(tmp_path):
    fc = FakeClient(_out(
        [{"name": "Guercino", "type": "person"}, {"name": "Altarpiece", "type": "work"}],
        [{"subject": "Guercino", "object": "Altarpiece", "predicate": "created_by",
          "qualifiers": {"time": "1665"}}]))
    run_dir = b0_naive.run(chapter_text="CH7 TEXT", client=fc,
                           out_root=tmp_path, run_id="r1")
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert len(ents) == 2 and ents[0]["type"] == "person"
    rels = list(csv.DictReader(open(run_dir / "relations.csv", encoding="utf-8-sig")))
    assert rels[0]["subject_id"] == ents[0]["entity_id"]      # 名称→id 映射
    assert rels[0]["origin"] == "book"
    quals = list(csv.DictReader(open(run_dir / "qualifiers.csv", encoding="utf-8-sig")))
    assert quals[0]["qual_value"] == "1665"
    assert not (run_dir / "evidence.csv").exists()             # B0 无证据绑定
    cost = [json.loads(x) for x in (run_dir / "cost.jsonl").read_text(encoding="utf-8").splitlines()]
    assert cost[0]["system"] == "B0" and cost[0]["stage"] == "oneshot"
    assert "{CHAPTER_TEXT}" not in fc.prompts[0] and "CH7 TEXT" in fc.prompts[0]


def test_b0_fenced_object_output(tmp_path):
    fc = FakeClient("```json\n" + _out([{"name": "X", "type": "term"}], []) + "\n```")
    run_dir = b0_naive.run(chapter_text="t", client=fc, out_root=tmp_path, run_id="r1")
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert len(ents) == 1


def test_b0_duplicate_names_get_unique_ids(tmp_path):
    fc = FakeClient(_out(
        [{"name": "Venice", "type": "place"}, {"name": "Venice", "type": "institution"}],
        []))
    run_dir = b0_naive.run(chapter_text="t", client=fc, out_root=tmp_path, run_id="r1")
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert {e["entity_id"] for e in ents} == {"venice", "venice-2"}


def test_b0_empty_result_raises_after_retry(tmp_path):
    fc = FakeClient(_out([], []))          # 退化输出（空首围栏同类风险）
    with pytest.raises(ValueError, match="空结果"):
        b0_naive.run(chapter_text="t", client=fc, out_root=tmp_path, run_id="r1")
    assert len(fc.prompts) == 2            # 重试一次后仍空才 raise


def test_b0_invalid_output_raises(tmp_path):
    fc = FakeClient("这不是 JSON")
    with pytest.raises(ValueError):
        b0_naive.run(chapter_text="t", client=fc, out_root=tmp_path, run_id="r1")


def test_b0_ghost_endpoint_declared_in_entities(tmp_path):
    fc = FakeClient(_out(
        [{"name": "Guercino", "type": "person"}],
        [{"subject": "Guercino", "object": "Santa Lucia", "predicate": "depicts",
          "qualifiers": {}}]))                               # object 名不在实体表
    run_dir = b0_naive.run(chapter_text="t", client=fc, out_root=tmp_path, run_id="r1")
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    rels = list(csv.DictReader(open(run_dir / "relations.csv", encoding="utf-8-sig")))
    assert len(ents) == 2                                    # 声明 1 + 幽灵 1（N+1）
    ghost = ents[1]
    assert ghost["entity_id"] == "santa-lucia" and ghost["type"] == ""
    assert rels[0]["object_id"] == ghost["entity_id"]        # 端点解析到幽灵 id
