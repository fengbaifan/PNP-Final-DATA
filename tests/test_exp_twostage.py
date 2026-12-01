import csv
import json

import pytest

from experiments.runners.baselines import twostage


class SeqClient:
    """按调用序弹出预设回复的假 client；记录每次 prompt 与 cost_row 的 usage。"""
    sampling_channel = "http"        # 直连客户端：会下发采样参数

    def __init__(self, replies):
        self.replies = list(replies)
        self.prompts = []
        self.usages = []

    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.prompts.append(messages[0]["content"])
        return self.replies.pop(0), {"prompt_tokens": 10, "completion_tokens": 5}

    def cost_row(self, usage, system, run_id, stage, seconds):
        self.usages.append(usage)
        return {"system": system, "run_id": run_id, "stage": stage,
                "tokens_in": usage["prompt_tokens"],
                "tokens_out": usage["completion_tokens"],
                "calls": 1, "usd": 0.0001, "seconds": seconds}


def _ent(names):
    return json.dumps({"entities": [{"name": n, "type": "person" if n == "A" else "work"}
                                    for n in names]}, ensure_ascii=False)


def _rel(pairs):
    return json.dumps({"relations": [{"subject": s, "object": o, "predicate": "created_by",
                                      "qualifiers": {}} for s, o in pairs]}, ensure_ascii=False)


def test_b1_two_stage_dedup_and_vocab(tmp_path):
    fc = SeqClient([_ent(["A", "B"]), _rel([("A", "B")]),
                    _ent(["B", "C"]), _rel([("C", "B")])])
    run_dir = twostage.run(chapter_text="x" * 10, chunk_chars=5, client=fc,
                              out_root=tmp_path, run_id="r1",
                              predicates=["created_by", "cites"])
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert {e["name"] for e in ents} == {"A", "B", "C"}     # B 跨块去重
    rels = list(csv.DictReader(open(run_dir / "relations.csv", encoding="utf-8-sig")))
    assert len(rels) == 2
    rel_prompts = [p for p in fc.prompts if "{ENTITIES}" not in p and "created_by" in p]
    assert any("cites" in p for p in rel_prompts)           # 谓词表注入
    assert len(fc.usages) == 4                              # 两块×两阶段
    cost = [json.loads(x) for x in (run_dir / "cost.jsonl").read_text(encoding="utf-8").splitlines()]
    assert {c["stage"] for c in cost} == {"entities", "relations"}


def test_b1_reproduction_chunk_still_calls_relations(tmp_path):
    # 块2实体回复只复现已知 A/B（书章主角贯穿全章是常态）——第二阶段见
    # 累计实体表是两阶段流水线常规做法，复现块的关系调用不得被跳过。
    fc = SeqClient([_ent(["A", "B"]), _rel([("A", "B")]),
                    _ent(["A", "B"]), _rel([("B", "A")])])
    run_dir = twostage.run(chapter_text="x" * 10, chunk_chars=5, client=fc,
                              out_root=tmp_path, run_id="r1",
                              predicates=["created_by"])
    assert len(fc.prompts) == 4                          # 复现块后仍有关系调用
    rel2 = fc.prompts[3]                                 # 第2块的关系提示
    assert "A (person)" in rel2 and "B (work)" in rel2   # 注入累计实体表
    rels = list(csv.DictReader(open(run_dir / "relations.csv", encoding="utf-8-sig")))
    assert len(rels) == 2                                # 块2关系照常入库


def test_b1_unknown_endpoint_creates_ghost(tmp_path):
    fc = SeqClient([_ent(["A"]), _rel([("A", "GHOSTNAME")])])
    run_dir = twostage.run(chapter_text="t", chunk_chars=10, client=fc,
                              out_root=tmp_path, run_id="r1", predicates=["created_by"])
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert {e["entity_id"] for e in ents} == {"a", "ghostname"}


def test_b1_duplicate_relation_rows_deduped(tmp_path):
    # 两块抽到同一条关系（跨块重复是常态）——按 (subject_id, object_id,
    # predicate, direction) 完全一致去重，保留首见。
    fc = SeqClient([_ent(["A", "B"]), _rel([("A", "B")]),
                    _ent(["A", "B"]), _rel([("A", "B")])])
    run_dir = twostage.run(chapter_text="x" * 10, chunk_chars=5, client=fc,
                              out_root=tmp_path, run_id="r1",
                              predicates=["created_by"])
    assert len(fc.prompts) == 4                          # 两块关系调用都发生
    rels = list(csv.DictReader(open(run_dir / "relations.csv", encoding="utf-8-sig")))
    assert len(rels) == 1                                # 重复关系行只留首见


def test_b1_ghost_excluded_from_entity_table(tmp_path):
    # 幽灵是运行器补的参照完整性产物、非模型声明实体——不进后续块的
    # {ENTITIES} 累计表（防止提示让模型照抄笔误名），但仍写入 entities.csv。
    fc = SeqClient([_ent(["A"]), _rel([("A", "GHOSTNAME")]),
                    _ent(["B"]), _rel([("A", "B")])])
    run_dir = twostage.run(chapter_text="x" * 10, chunk_chars=5, client=fc,
                              out_root=tmp_path, run_id="r1",
                              predicates=["created_by"])
    rel2 = fc.prompts[3]                                 # 第2块的关系提示
    assert "GHOSTNAME" not in rel2                       # 幽灵不进累计实体表
    assert "A (person)" in rel2 and "B (work)" in rel2   # 声明实体照常注入
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert "ghostname" in {e["entity_id"] for e in ents}  # 幽灵仍入盘（仅不进提示）


def test_b1_qualifiers_not_object_raises(tmp_path):
    bad = json.dumps({"relations": [{"subject": "A", "object": "B",
                                     "predicate": "created_by", "qualifiers": []}]})
    fc = SeqClient([_ent(["A"]), bad])
    with pytest.raises(ValueError, match="qualifiers"):
        twostage.run(chapter_text="t", chunk_chars=10, client=fc,
                        out_root=tmp_path, run_id="r1", predicates=["created_by"])


def test_b1_cost_and_raw_flushed_incrementally_before_crash(tmp_path):
    # 2026-11-21 r2 教训编码：第 43 块空响应击穿整轮时，收尾才写盘的
    # cost.jsonl 让约 2.5 小时已扣费成本随进程丢失——现要求每次调用后
    # 成本行立即落盘、原始响应存 raw/，中途抛错（此处 qualifiers 非对象）
    # 时已完成调用的痕迹必须仍在。
    bad = json.dumps({"relations": [{"subject": "A", "object": "B",
                                     "predicate": "created_by", "qualifiers": []}]})
    fc = SeqClient([_ent(["A"]), bad])
    with pytest.raises(ValueError, match="qualifiers"):
        twostage.run(chapter_text="t", chunk_chars=10, client=fc,
                        out_root=tmp_path, run_id="r1", predicates=["created_by"])
    cost = [json.loads(x) for x in
            (tmp_path / "Twostage" / "r1" / "cost.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [c["stage"] for c in cost] == ["entities", "relations"]  # 崩溃前的调用都在
    raw = sorted(p.name for p in (tmp_path / "Twostage" / "r1" / "raw").glob("*.txt"))
    assert raw == ["chunk001-entities.txt", "chunk001-relations.txt"]


def test_b1_offlist_predicate_kept(tmp_path):
    # 模型回了 painted_for（表外）——照录不删（宽松/严格评分口径处理）
    fc = SeqClient([_ent(["A", "B"]),
                    json.dumps({"relations": [{"subject": "A", "object": "B",
                                               "predicate": "painted_for", "qualifiers": {}}]})])
    run_dir = twostage.run(chapter_text="t", chunk_chars=10, client=fc,
                              out_root=tmp_path, run_id="r2", predicates=["cites"])
    rels = list(csv.DictReader(open(run_dir / "relations.csv", encoding="utf-8-sig")))
    assert rels[0]["predicate"] == "painted_for"            # 表外谓词照录
