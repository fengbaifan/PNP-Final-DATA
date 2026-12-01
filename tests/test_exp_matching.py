import csv
import json

import pytest

from experiments.expkit.match import matching
class FakeClient:
    def __init__(self, content):
        self.content = content
        self.prompts = []
    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.prompts.append(messages[0]["content"])
        return self.content, {"prompt_tokens": 10, "completion_tokens": 5}
    def cost_row(self, usage, system, run_id, stage, seconds):
        return {"system": system, "run_id": run_id, "stage": stage,
                "tokens_in": usage["prompt_tokens"],
                "tokens_out": usage["completion_tokens"], "calls": 1,
                "usd": 0.0, "seconds": seconds}


GOLD = {"g1": {"name": "Guercino", "type": "person"}, "g2": {"name": "X", "type": "work"}}
SYS = {"s1": {"name": "Guercino (Centesino)", "type": "person"}, "s2": {"name": "Y", "type": "work"}}


def test_propose_matches_parses_and_validates():
    fc = FakeClient(json.dumps([{"gold_id": "g1", "sys_id": "s1",
                                 "match_type": "exact", "confidence": 0.95,
                                 "reason": "同一画家"}]))
    pairs = matching.propose_matches(GOLD, SYS, fc, run_id="r1")
    assert pairs == [{"gold_id": "g1", "sys_id": "s1", "match_type": "exact",
                      "confidence": 0.95, "reason": "同一画家"}]


def test_propose_matches_drops_unknown_ids():
    fc = FakeClient(json.dumps([
        {"gold_id": "gX", "sys_id": "s1", "match_type": "exact", "confidence": 0.9, "reason": ""},
        {"gold_id": "g1", "sys_id": "sY", "match_type": "exact", "confidence": 0.9, "reason": ""},
        {"gold_id": "g1", "sys_id": "s1", "match_type": "bad-type", "confidence": 0.9, "reason": ""},
    ]))
    pairs = matching.propose_matches(GOLD, SYS, fc, run_id="r1")
    assert pairs == []                       # 未知 id 与非法 match_type 均丢弃


def test_propose_matches_size_guard():
    big_gold = {f"g{i}": {"name": f"E{i}", "type": "person"} for i in range(250)}
    fc = FakeClient("[]")
    with pytest.raises(ValueError, match="分批"):
        matching.propose_matches(big_gold, SYS, fc, run_id="r1", batch=200)


def test_write_match_draft_queues_ambiguous(tmp_path):
    pairs = [
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.95, "reason": ""},
        {"gold_id": "g2", "sys_id": "s2", "match_type": "partial", "confidence": 0.5, "reason": ""},
        {"gold_id": "g1", "sys_id": "s2", "match_type": "exact", "confidence": 0.9, "reason": ""},
    ]
    draft, n_queue = matching.write_match_draft(pairs, tmp_path / "em.csv",
                                                tmp_path / "amb.csv", threshold=0.8)
    rows = list(csv.DictReader(open(tmp_path / "em.csv", encoding="utf-8-sig")))
    assert all(r["confirmed"] == "" for r in rows)          # 全部留人工确认
    assert n_queue == 2                                      # 低置信 + 多配对落败
    amb = list(csv.DictReader(open(tmp_path / "amb.csv", encoding="utf-8-sig")))
    assert {a["reason_code"] for a in amb} == {"low_confidence", "multi_match"}


def test_scan_duplicate_endpoints():
    gold_rels = [{"id": "r1", "subj": "a", "obj": "b", "pred": "created_by"},
                 {"id": "r2", "subj": "a", "obj": "b", "pred": "cites"},
                 {"id": "r3", "subj": "a", "obj": "c", "pred": "cites"}]
    dups = matching.scan_duplicate_endpoints(gold_rels)
    assert dups == [{"endpoint": ("a", "b"), "relation_ids": ["r1", "r2"]}]


def test_propose_matches_batches_gold_keeps_sys_full():
    # 批量路径锁：金标 250/batch 100 → 3 次调用；每提示全量注入 SYS 表；
    # 金标切片互斥、边界正确（250 = 100+100+50）。
    big_gold = {f"g{i}": {"name": f"E{i}", "type": "person"} for i in range(250)}
    fc = FakeClient("[]")
    pairs = matching.propose_matches(big_gold, SYS, fc, run_id="r1", batch=100)
    assert pairs == []
    assert len(fc.prompts) == 3                             # ⌈250/100⌉ 次调用
    for p in fc.prompts:                                    # SYS 全量注入每批
        assert "s1 | Guercino (Centesino) (person)" in p
        assert "s2 | Y (work)" in p
    assert "g0 | E0 (person)" in fc.prompts[0]
    assert "g99 | E99 (person)" in fc.prompts[0]
    assert "g100 | E100 (person)" not in fc.prompts[0]      # 批1 到 g99 截止
    assert "g100 | E100 (person)" in fc.prompts[1]
    assert "g199 | E199 (person)" in fc.prompts[1]
    assert "g199 | E199 (person)" not in fc.prompts[2]      # 批3 自 g200 起
    assert "g249 | E249 (person)" in fc.prompts[2]


def test_propose_matches_cost_rows_per_call():
    # cost 行锁：行数=调用数，system/stage 恒 "match"（FakeClient 回显实参）。
    big_gold = {f"g{i}": {"name": f"E{i}", "type": "person"} for i in range(250)}
    fc = FakeClient("[]")
    costs = []
    matching.propose_matches(big_gold, SYS, fc, run_id="r1", batch=150,
                             cost_rows_out=costs)
    assert len(costs) == 2                                  # ⌈250/150⌉ 次调用
    assert all(r["system"] == "match" and r["stage"] == "match" for r in costs)
    assert {r["run_id"] for r in costs} == {"r1"}


def test_write_match_draft_gold_side_adjudicates_first(tmp_path):
    # 裁决序锁：g1 侧先裁——g1↔s2 出局后，s2 侧仅剩 g3↔s2，不得再判
    # multi_match（出局者不参与另一侧竞争），0.85 ≥ 阈值故干净留主表。
    pairs = [
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.95, "reason": ""},
        {"gold_id": "g1", "sys_id": "s2", "match_type": "exact", "confidence": 0.9, "reason": ""},
        {"gold_id": "g3", "sys_id": "s2", "match_type": "partial", "confidence": 0.85, "reason": ""},
    ]
    rows, n_queue = matching.write_match_draft(pairs, tmp_path / "em.csv",
                                               tmp_path / "amb.csv")
    assert {(r["gold_id"], r["sys_id"]) for r in rows} == {("g1", "s1"), ("g3", "s2")}
    assert n_queue == 1
    amb = list(csv.DictReader(open(tmp_path / "amb.csv", encoding="utf-8-sig")))
    assert [(a["gold_id"], a["sys_id"], a["reason_code"]) for a in amb] \
        == [("g1", "s2", "multi_match")]


def test_write_match_draft_tie_first_seen_wins(tmp_path):
    # 平局锁：同 gold 侧 confidence 并列 0.9——首见 (g1,s1) 胜出留主表，
    # 后见 (g1,s2) 落败入队（非按出现顺序外的任何排序）。
    pairs = [
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.9, "reason": "first"},
        {"gold_id": "g1", "sys_id": "s2", "match_type": "exact", "confidence": 0.9, "reason": "second"},
    ]
    rows, n_queue = matching.write_match_draft(pairs, tmp_path / "em.csv",
                                               tmp_path / "amb.csv")
    assert len(rows) == 1 and rows[0]["reason"] == "first"
    assert n_queue == 1
    amb = list(csv.DictReader(open(tmp_path / "amb.csv", encoding="utf-8-sig")))
    assert (amb[0]["gold_id"], amb[0]["sys_id"]) == ("g1", "s2")


def test_propose_matches_drops_noise_and_counts():
    # 丢弃口径锁：N 条提议 = pairs + 丢弃——未知 id、重复 (g,s)（首见胜出，
    # 即便后见置信更高）、NaN confidence 均丢弃并计入 dropped_out。
    raw = [
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.9, "reason": "ok"},
        {"gold_id": "gX", "sys_id": "s1", "match_type": "exact", "confidence": 0.9, "reason": ""},
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.99, "reason": "dup"},
        {"gold_id": "g2", "sys_id": "s2", "match_type": "partial", "confidence": float("nan"), "reason": ""},
    ]
    fc = FakeClient(json.dumps(raw))
    dropped = []
    pairs = matching.propose_matches(GOLD, SYS, fc, run_id="r1", dropped_out=dropped)
    assert pairs == [{"gold_id": "g1", "sys_id": "s1", "match_type": "exact",
                      "confidence": 0.9, "reason": "ok"}]   # 重复 (g,s) 首见胜出
    assert dropped == [3]                                   # LLM 提议 4 条、3 条丢弃


def test_match_entities_funnel_scales_above_1600_without_error():
    """三级漏斗匹配：系统实体达 1,650 条时不再抛 200 上限异常，
    Tier 1 直接锁定精确匹配，Tier 2 将剩余候选压缩为 Top-K 后送 Tier 3。"""
    gold = {
        "g1": {"name": "Guercino", "type": "person"},
        "g2": {"name": "Cardinal Alessandro Ludovisi", "type": "person"},
        "g3": {"name": "Saint Petronilla", "type": "work"},
    }
    sys_entities = {f"noise_{i}": {"name": f"Unrelated Figure {i}", "type": "person"} for i in range(1650)}
    sys_entities["s_guercino"] = {"name": "Guercino", "type": "person"}
    sys_entities["s_ludovisi"] = {"name": "Pope Gregory XV (Alessandro Ludovisi)", "type": ""}
    sys_entities["s_petronilla"] = {"name": "Burial of St Petronilla", "type": "work"}

    entity_meta = {
        "s_ludovisi": {
            "name_en": "Pope Gregory XV (Alessandro Ludovisi)",
            "aliases": "Cardinal Ludovisi",
            "description": "Bolognese pope who patronized Guercino",
        },
        "s_petronilla": {
            "name_en": "Burial of St Petronilla",
            "aliases": "",
            "description": "Altarpiece painted by Guercino for St Peter's",
        },
    }
    sys_relations = [
        {"subject_id": "s_petronilla", "object_id": "s_guercino", "predicate": "created_by"},
    ]

    fc = FakeClient(json.dumps([
        {"gold_id": "g2", "sys_id": "s_ludovisi", "match_type": "exact", "confidence": 0.96, "reason": "教皇本名即 Alessandro Ludovisi"},
        {"gold_id": "g3", "sys_id": "s_petronilla", "match_type": "exact", "confidence": 0.94, "reason": "同一祭坛画"},
    ]))
    costs = []
    pairs = matching.match_entities_funnel(
        gold,
        sys_entities,
        client=fc,
        run_id="r1",
        entity_meta=entity_meta,
        sys_relations=sys_relations,
        top_k=5,
        batch_size=20,
        cost_rows_out=costs,
    )
    by_gold = {p["gold_id"]: p for p in pairs}
    assert by_gold["g1"]["sys_id"] == "s_guercino"
    assert by_gold["g1"]["tier"] == "tier1_exact"
    assert by_gold["g2"]["sys_id"] == "s_ludovisi"
    assert by_gold["g3"]["sys_id"] == "s_petronilla"
    assert len(fc.prompts) == 1
    assert "s_ludovisi" in fc.prompts[0]
    assert "描述:Bolognese pope" in fc.prompts[0]
    assert "noise_999" not in fc.prompts[0]


def test_match_entities_funnel_tier1_span_anchor():
    gold = {"g1": {"name": "Il Bamboccio", "type": "person"}}
    sys_entities = {"s1": {"name": "Pieter van Laer", "type": "person"}}
    gold_mentions = [{"gold_id": "g1", "segment_id": "chp-7:s1", "start_char": 10, "end_char": 22, "surface": "Il Bamboccio"}]
    sys_mentions = [{"entity_id": "s1", "segment_id": "chp-7:s1", "start_char": 10, "end_char": 22, "surface": "Il Bamboccio"}]
    pairs = matching.match_entities_funnel(
        gold, sys_entities, client=None, gold_mentions=gold_mentions, sys_mentions=sys_mentions
    )
    assert len(pairs) == 1
    assert pairs[0]["gold_id"] == "g1" and pairs[0]["sys_id"] == "s1"
    assert pairs[0]["tier"] == "tier1_span"


def test_write_match_draft_auto_confirm_and_scoped(tmp_path):
    pairs = [
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.98, "reason": "tier1", "tier": "tier1_exact"},
        {"gold_id": "g2", "sys_id": "s2", "match_type": "partial", "confidence": 0.65, "reason": "tier2", "tier": "tier2_block"},
    ]
    rows, n_queue = matching.write_match_draft(
        pairs, tmp_path / "em.csv", tmp_path / "amb.csv",
        threshold=0.8, auto_confirm=True, system="Onestep", run_id="r1",
    )
    assert n_queue == 1
    by_gid = {r["gold_id"]: r for r in rows}
    assert by_gid["g1"]["confirmed"] == "true"
    assert by_gid["g1"]["system"] == "Onestep" and by_gid["g1"]["run_id"] == "r1"
    assert by_gid["g2"]["confirmed"] == ""   # 低置信歧义项不预置 true


def test_funnel_reads_schema_v3_gold_columns():
    gold = {
        "g_farsetti": {
            "canonical_name": "His contemporaries",
            "type": "person",
            "aliases_in_window": "Filippo Farsetti; Farsetti",
        },
        "g_acad": {
            "canonical_name": "Academy",
            "type": "institution",
            "aliases_in_window": "Academy",
        },
    }
    sys_entities = {
        "s1": {"name": "Filippo Farsetti", "type": "person"},
        "s2": {"name": "THE ACADEMY", "type": "institution"},
    }
    pairs = matching.match_entities_funnel(gold, sys_entities, client=None)
    by_gid = {p["gold_id"]: p for p in pairs}
    assert by_gid["g_farsetti"]["sys_id"] == "s1"
    assert by_gid["g_farsetti"]["tier"] == "tier1_exact"
    assert by_gid["g_acad"]["sys_id"] == "s2"
    assert by_gid["g_acad"]["tier"] == "tier1_exact"


def test_cli_match_isolates_rounds_with_identical_sys_ids(tmp_path):
    from experiments.expkit.match import cli_match

    gold = tmp_path / "gold"
    gold.mkdir()
    (gold / "entities.csv").write_text(
        "gold_id,canonical_name,type,aliases_in_window,segment_ids\n"
        "g1,Guercino,person,Guercino,s1\n"
        "g2,Salvator Rosa,person,Salvator Rosa,s1\n",
        encoding="utf-8-sig",
    )
    (gold / "relations.csv").write_text("id,subj,obj,pred,dir\n", encoding="utf-8-sig")

    # 两轮使用完全相同的 sys_id="ent-1"，但在 r1 指向 Guercino、在 r2 指向 Salvator Rosa
    r1 = tmp_path / "deepseek" / "Onestep" / "r1"
    r2 = tmp_path / "deepseek" / "Onestep" / "r2"
    e4 = tmp_path / "deepseek" / "E4" / "perturb" / "reflow-p1"
    r1.mkdir(parents=True)
    r2.mkdir(parents=True)
    e4.mkdir(parents=True)
    (r1 / "entities.csv").write_text("entity_id,name,type\nent-1,Guercino,person\n", encoding="utf-8-sig")
    (r1 / "relations.csv").write_text("relation_id,subject_id,object_id,predicate,direction,origin\n", encoding="utf-8-sig")
    (r2 / "entities.csv").write_text("entity_id,name,type\nent-1,Salvator Rosa,person\n", encoding="utf-8-sig")
    (r2 / "relations.csv").write_text("relation_id,subject_id,object_id,predicate,direction,origin\n", encoding="utf-8-sig")
    (e4 / "mentions.csv").write_text("name\nX\n", encoding="utf-8-sig")

    cli_match.main([
        "--runs", str(tmp_path / "deepseek"),
        "--gold", str(gold),
        "--no-llm",
        "--auto-confirm",
    ])
    rows = list(csv.DictReader(open(gold / "entity_matches.csv", encoding="utf-8-sig")))
    assert len(rows) == 2
    by_run = {(r["system"], r["run_id"]): r for r in rows}
    assert by_run[("Onestep", "r1")]["gold_id"] == "g1"
    assert by_run[("Onestep", "r1")]["confirmed"] == "true"
    assert by_run[("Onestep", "r2")]["gold_id"] == "g2"
    assert by_run[("Onestep", "r2")]["confirmed"] == "true"
    meta = json.loads((gold / "entity_matches_meta.json").read_text(encoding="utf-8"))
    assert set(meta["runs"]["Onestep"].keys()) == {"r1", "r2"}


def test_cli_match_without_a_window_aligns_book_objects_only(tmp_path):
    """不带 --windows 是全章口径，与 rule_layer 的同类路径同一口径：origin=external 的扩展对象不进匹配表。"""
    from experiments.expkit.match import cli_match
    from experiments.runners import common

    gold = tmp_path / "gold"
    gold.mkdir()
    (gold / "entities.csv").write_text(
        "gold_id,canonical_name,type,aliases_in_window,segment_ids\n"
        "g1,Guercino,person,Guercino,s1\ng2,External Lord,person,External Lord,s1\n",
        encoding="utf-8-sig",
    )
    (gold / "relations.csv").write_text("id,subj,obj,pred,dir\n", encoding="utf-8-sig")
    common.write_run_dir(
        tmp_path / "glm" / "Ours-Full" / "r1",
        entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"},
                  {"entity_id": "e-ext", "name": "External Lord", "type": "person"}],
        relations=[], qualifiers=[], evidence=[], cost_rows=[],
        entity_meta=[{"entity_id": "e1", "name_en": "Guercino", "origin": "book"},
                     {"entity_id": "e-ext", "name_en": "External Lord", "origin": "external",
                      "prov_ids": "prov-1"}],
        external_provenance=[{"prov_id": "prov-1", "target_id": "e-ext"}],
    )

    cli_match.main(["--runs", str(tmp_path / "glm"), "--gold", str(gold), "--no-llm", "--auto-confirm"])

    with open(gold / "entity_matches.csv", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert sorted((r["gold_id"], r["sys_id"]) for r in rows) == [("g1", "e1")]
    meta = json.loads((gold / "entity_matches_meta.json").read_text(encoding="utf-8"))
    assert meta["runs"]["Ours-Full"]["r1"]["sys_entities_in_scope"] == 1


def test_per_window_grouped_matching_and_micro_scoring_for_cross_chapter_entity(tmp_path):
    """6.D5 / M2 方案 B：全书归并后的单条 sys_id='rome' 在 ch7 与 ch15 窗口各自一对一锁定，实体与关系 F1 均为 1.0。"""
    from experiments.expkit.match import cli_match
    from experiments.runners import common
    from experiments.scoring import rule_layer

    wdir = tmp_path / "windows"
    wdir.mkdir()
    (wdir / "windows-ch7.csv").write_text(
        "segment_id,chapter,source_file,line_start,line_end,text\n"
        'chp-7:s1,7,07.md,1,2,"Guercino worked in Rome."\n',
        encoding="utf-8",
    )
    (wdir / "windows-ch15.csv").write_text(
        "segment_id,chapter,source_file,line_start,line_end,text\n"
        'chp-15:s1,15,15.md,1,2,"Filippo Farsetti studied in Rome."\n',
        encoding="utf-8",
    )

    gold = tmp_path / "gold"
    gold.mkdir()
    (gold / "entities.csv").write_text(
        "gold_id,canonical_name,type,aliases_in_window,segment_ids\n"
        "windows-ch7:G0001,Guercino,person,Guercino,chp-7:s1\n"
        "windows-ch7:G0040,Rome,place,Rome,chp-7:s1\n"
        "windows-ch15:G0007,Filippo Farsetti,person,Filippo Farsetti,chp-15:s1\n"
        "windows-ch15:G0016,Rome,place,Rome,chp-15:s1\n",
        encoding="utf-8-sig",
    )
    (gold / "relations.csv").write_text(
        "id,subj,obj,pred,dir\n"
        "gr1,windows-ch7:G0001,windows-ch7:G0040,active_at,->\n"
        "gr2,windows-ch15:G0007,windows-ch15:G0016,active_at,->\n",
        encoding="utf-8-sig",
    )

    rdir = tmp_path / "glm" / "Ours-Full" / "r1"
    common.write_run_dir(
        rdir,
        entities=[
            {"entity_id": "guercino", "name": "Guercino", "type": "person"},
            {"entity_id": "farsetti", "name": "Filippo Farsetti", "type": "person"},
            {"entity_id": "rome", "name": "Rome", "type": "place"},
        ],
        relations=[
            {"relation_id": "r1", "subject_id": "guercino", "object_id": "rome",
             "predicate": "active_at", "direction": "->", "origin": "book"},
            {"relation_id": "r2", "subject_id": "farsetti", "object_id": "rome",
             "predicate": "active_at", "direction": "->", "origin": "book"},
        ],
        qualifiers=[],
        evidence=[],
        cost_rows=[{"system": "Ours-Full", "stage": "S2", "tokens_in": 1, "tokens_out": 1,
                    "calls": 1, "usd": 0.01, "seconds": 1}],
        entity_meta=[
            {"entity_id": "guercino", "name_en": "Guercino", "source_units": "chp-7:s1", "origin": "book"},
            {"entity_id": "farsetti", "name_en": "Filippo Farsetti", "source_units": "chp-15:s1", "origin": "book"},
            {"entity_id": "rome", "name_en": "Rome", "source_units": "chp-7:s1;chp-15:s1", "origin": "book"},
        ],
        relation_meta=[
            {"relation_id": "r1", "undirected": "false", "source_units": "chp-7:s1", "origin": "book"},
            {"relation_id": "r2", "undirected": "false", "source_units": "chp-15:s1", "origin": "book"},
        ],
        mentions=[
            {"mention_id": "m1", "entity_id": "guercino", "segment_id": "chp-7:s1", "surface_form": "Guercino", "start_char": 0, "end_char": 8},
            {"mention_id": "m2", "entity_id": "rome", "segment_id": "chp-7:s1", "surface_form": "Rome", "start_char": 19, "end_char": 23},
            {"mention_id": "m3", "entity_id": "farsetti", "segment_id": "chp-15:s1", "surface_form": "Filippo Farsetti", "start_char": 0, "end_char": 16},
            {"mention_id": "m4", "entity_id": "rome", "segment_id": "chp-15:s1", "surface_form": "Rome", "start_char": 28, "end_char": 32},
        ],
        source_units=[
            {"unit_id": "chp-7:s1", "text": "Guercino worked in Rome."},
            {"unit_id": "chp-15:s1", "text": "Filippo Farsetti studied in Rome."},
        ],
    )

    meta = cli_match.match_all_runs(
        tmp_path / "glm", gold, windows_dir=wdir, auto_confirm=True
    )
    assert meta["window_grouping"] == "per_chapter"
    assert meta["total_confirmed"] == 4
    assert meta["total_ambiguous"] == 0

    g_dict = {
        "entities": {r["gold_id"]: r for r in csv.DictReader(open(gold / "entities.csv", encoding="utf-8-sig"))},
        "relations": list(csv.DictReader(open(gold / "relations.csv", encoding="utf-8-sig"))),
        "matches": list(csv.DictReader(open(gold / "entity_matches.csv", encoding="utf-8-sig"))),
        "span_resolver": None,
    }
    scored = rule_layer.score_run(rdir, g_dict, windows_dir=wdir, track="glm")
    assert scored["entity"]["tp"] == 4 and scored["entity"]["fp"] == 0 and scored["entity"]["fn"] == 0
    assert scored["entity"]["f1"] == 1.0
    assert scored["relation"]["endpoint_pair"]["f1"] == 1.0
    assert scored["relation"]["strict"]["f1"] == 1.0
