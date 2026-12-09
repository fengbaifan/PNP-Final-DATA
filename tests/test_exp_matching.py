import json

from gold_fixture import (
    add_mention, make_entity, make_page, make_statement, write_custom_gold, write_pages,
)

from experiments.expkit.gold import load_gold
from experiments.expkit.match.match_table import load_matches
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


def test_adjudicate_queues_low_confidence_and_multi_match():
    pairs = [
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.95, "reason": ""},
        {"gold_id": "g2", "sys_id": "s2", "match_type": "partial", "confidence": 0.5, "reason": ""},
        {"gold_id": "g1", "sys_id": "s2", "match_type": "exact", "confidence": 0.9, "reason": ""},
    ]
    rows, queue = matching.adjudicate_match_pairs(pairs, threshold=0.8)
    # 低置信但没在竞争中落败的配对留在主表，同时进歧义队列；落败的只进队列
    assert [(r["gold_id"], r["sys_id"]) for r in rows] == [("g1", "s1"), ("g2", "s2")]
    assert all(r["confirmed"] == "" for r in rows)          # 全部留人工确认
    assert [(q["gold_id"], q["sys_id"], q["reason_code"]) for q in queue] == [
        ("g2", "s2", "low_confidence"), ("g1", "s2", "multi_match"),
    ]


def test_adjudicate_gold_side_adjudicates_first():
    # 裁决序锁：g1 侧先裁——g1↔s2 出局后，s2 侧仅剩 g3↔s2，不得再判
    # multi_match（出局者不参与另一侧竞争），0.85 ≥ 阈值故干净留主表。
    pairs = [
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.95, "reason": ""},
        {"gold_id": "g1", "sys_id": "s2", "match_type": "exact", "confidence": 0.9, "reason": ""},
        {"gold_id": "g3", "sys_id": "s2", "match_type": "partial", "confidence": 0.85, "reason": ""},
    ]
    rows, queue = matching.adjudicate_match_pairs(pairs)
    assert {(r["gold_id"], r["sys_id"]) for r in rows} == {("g1", "s1"), ("g3", "s2")}
    assert [(q["gold_id"], q["sys_id"], q["reason_code"]) for q in queue] \
        == [("g1", "s2", "multi_match")]


def test_adjudicate_tie_first_seen_wins():
    # 平局锁：同 gold 侧 confidence 并列 0.9——首见 (g1,s1) 胜出留主表，
    # 后见 (g1,s2) 落败入队（非按出现顺序外的任何排序）。
    pairs = [
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.9, "reason": "first"},
        {"gold_id": "g1", "sys_id": "s2", "match_type": "exact", "confidence": 0.9, "reason": "second"},
    ]
    rows, queue = matching.adjudicate_match_pairs(pairs)
    assert len(rows) == 1 and rows[0]["reason"] == "first"
    assert [(q["gold_id"], q["sys_id"]) for q in queue] == [("g1", "s2")]


def test_adjudicate_auto_confirm_and_scoped_columns():
    pairs = [
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.98,
         "reason": "tier1", "tier": "tier1_exact"},
        {"gold_id": "g2", "sys_id": "s2", "match_type": "partial", "confidence": 0.65,
         "reason": "tier2", "tier": "tier2_block"},
    ]
    rows, queue = matching.adjudicate_match_pairs(
        pairs, threshold=0.8, auto_confirm=True, system="Onestep", run_id="r1",
    )
    assert len(queue) == 1
    by_gid = {r["gold_id"]: r for r in rows}
    assert by_gid["g1"]["confirmed"] == "true"
    assert by_gid["g1"]["system"] == "Onestep" and by_gid["g1"]["run_id"] == "r1"
    assert by_gid["g1"]["tier"] == "tier1_exact"
    assert by_gid["g2"]["confirmed"] == ""   # 低置信歧义项不预置 true


def test_funnel_tier3_drops_noise_and_counts():
    # 丢弃口径锁：模型给出的提议里，未知编号、重复 (g,s)（首见胜出，即便后见置信更高）、
    # 置信不是数目的都丢弃并计入 dropped_out；留下的提议数 = 提议数 - 丢弃数。
    gold = {"g1": {"name": "Guercino", "type": "person"},
            "g2": {"name": "Saint Peter", "type": "work"}}
    sys_entities = {"s1": {"name": "Guercino (Centesino)", "type": "person"},
                    "s2": {"name": "Saint Paul", "type": "work"}}
    raw = [
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.9, "reason": "ok"},
        {"gold_id": "gX", "sys_id": "s1", "match_type": "exact", "confidence": 0.9, "reason": ""},
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.99, "reason": "dup"},
        {"gold_id": "g2", "sys_id": "s2", "match_type": "partial", "confidence": float("nan"), "reason": ""},
    ]
    fc = FakeClient(json.dumps(raw))
    dropped = []
    pairs = matching.match_entities_funnel(
        gold, sys_entities, client=fc, run_id="r1", dropped_out=dropped
    )
    assert [(p["gold_id"], p["sys_id"]) for p in pairs] == [("g1", "s1")]   # 重复 (g,s) 首见胜出
    assert len(fc.prompts) == 1                               # g1、g2 同批送模型
    assert dropped == [3]                                     # 模型提议 4 条、3 条丢弃


def test_match_entities_funnel_scales_above_1600_without_error():
    """三级漏斗匹配：系统实体达 1,650 条时照常完成，
    Tier 1 直接锁定精确匹配，Tier 2 把其余候选压缩到 Top-K 后送 Tier 3，送进模型的提示里没有无关实体。"""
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
    page = make_page("c7-01", "Il Bamboccio worked here.")
    gold = {"c7-01:e1": make_entity(page, 1, "Il Bamboccio", "person", ["Il Bamboccio"])}
    sys_entities = {"s1": {"name": "Pieter van Laer", "type": "person"}}
    sys_mentions = [{"entity_id": "s1", "segment_id": page["segment_id"], "start_char": 0, "end_char": 11,
                     "surface_form": "Il Bamboccio"}]
    pairs = matching.match_entities_funnel(gold, sys_entities, client=None, sys_mentions=sys_mentions)
    assert [(p["gold_id"], p["sys_id"], p["tier"]) for p in pairs] == [("c7-01:e1", "s1", "tier1_span")]


def test_matching_takes_aliases_from_mentions_and_edges_by_new_names():
    """对照侧的别名取自名称与各处提及的文字；对照侧的边按 subject、object、predicate 读，送模型时写成邻居的名称。"""
    page = make_page("c7-01", "Filippo Farsetti founded an Academy for his contemporaries.")
    gold = {
        "c7-01:e1": make_entity(page, 1, "His contemporaries", "person", ["Filippo Farsetti"]),
        "c7-01:e2": make_entity(page, 2, "Academy", "institution", ["Academy"]),
    }
    sys_entities = {
        "s1": {"name": "Filippo Farsetti", "type": "person"},
        "s2": {"name": "THE ACADEMY", "type": "institution"},
    }
    pairs = matching.match_entities_funnel(gold, sys_entities, client=None)
    by_gid = {p["gold_id"]: p for p in pairs}
    assert by_gid["c7-01:e1"]["sys_id"] == "s1" and by_gid["c7-01:e1"]["tier"] == "tier1_exact"
    assert by_gid["c7-01:e2"]["sys_id"] == "s2" and by_gid["c7-01:e2"]["tier"] == "tier1_exact"

    # 名称与提法都对不上精确匹配的，送第三级消歧：提示里带上对照侧的边
    page = make_page("c7-02", "Barbieri painted the Burial of Saint Petronilla.")
    barbieri = make_entity(page, 1, "Giovanni Francesco Barbieri", "person", ["Barbieri"])
    burial = make_entity(page, 2, "The Burial of Saint Petronilla", "work", ["Burial"])
    gold = {barbieri["id"]: barbieri, burial["id"]: burial}
    gold_edges = [{"subject": burial["id"], "predicate": "created_by", "object": barbieri["id"]}]
    sys_entities = {"s1": {"name": "Barbieri the painter", "type": "person"},
                    "s2": {"name": "Burial of St Petronilla", "type": "work"}}
    fc = FakeClient(json.dumps([
        {"gold_id": barbieri["id"], "sys_id": "s1", "match_type": "partial", "confidence": 0.9, "reason": ""},
        {"gold_id": burial["id"], "sys_id": "s2", "match_type": "partial", "confidence": 0.9, "reason": ""}]))
    pairs = matching.match_entities_funnel(gold, sys_entities, client=fc, gold_edges=gold_edges)

    assert [(p["gold_id"], p["sys_id"]) for p in pairs] == [(barbieri["id"], "s1"), (burial["id"], "s2")]
    assert len(fc.prompts) == 1 and "--created_by-->Giovanni Francesco Barbieri" in fc.prompts[0]
    assert "<--created_by--The Burial of Saint Petronilla" in fc.prompts[0]


def _people_gold(gold_dir, names):
    """一页、几个人物实体、没有断言的金标。"""
    page = make_page("c7-01", " ".join(names) + " were here.")
    write_custom_gold(gold_dir, [make_entity(page, k, name, "person", [name]) for k, name in enumerate(names, start=1)], [])
    return gold_dir


def _write_bare_run(run_dir, name):
    run_dir.mkdir(parents=True)
    (run_dir / "entities.csv").write_text(f"entity_id,name,type\nent-1,{name},person\n", encoding="utf-8-sig")
    (run_dir / "relations.csv").write_text("relation_id,subject_id,object_id,predicate,direction,origin\n", encoding="utf-8-sig")


def test_cli_match_isolates_rounds_with_identical_sys_ids(tmp_path):
    from experiments.expkit.match import cli_match

    gold = _people_gold(tmp_path / "gold", ["Guercino", "Salvator Rosa"])
    # 两轮使用完全相同的 sys_id="ent-1"，但在 r1 指向 Guercino、在 r2 指向 Salvator Rosa
    _write_bare_run(tmp_path / "deepseek" / "Onestep" / "r1", "Guercino")
    _write_bare_run(tmp_path / "deepseek" / "Onestep" / "r2", "Salvator Rosa")
    (tmp_path / "deepseek" / "E4" / "perturb" / "reflow-p1").mkdir(parents=True)
    (tmp_path / "deepseek" / "E4" / "perturb" / "reflow-p1" / "mentions.csv").write_text("name\nX\n", encoding="utf-8-sig")

    cli_match.main(["--runs", str(tmp_path / "deepseek"), "--gold", str(gold), "--no-llm", "--auto-confirm"])
    assert [(r["system"], r["run_id"], r["gold_id"], r["sys_id"], r["chapter"], r["confirmed"]) for r in load_matches(gold)] == [
        ("Onestep", "r1", "c7-01:e1", "ent-1", 7, True),
        ("Onestep", "r2", "c7-01:e2", "ent-1", 7, True),
    ]
    meta = json.loads((gold / "entity_matches_meta.json").read_text(encoding="utf-8"))
    assert set(meta["runs"]["Onestep"]) == {"r1", "r2"} and meta["window_grouping"] == "single_scope"


def test_cli_match_without_a_window_aligns_book_objects_only(tmp_path):
    """不带 --windows 是全章口径，与规则层的同类路径同一口径：origin=external 的扩展对象不进匹配表。"""
    from experiments.expkit.match import cli_match
    from experiments.runners import common

    gold = _people_gold(tmp_path / "gold", ["Guercino", "External Lord"])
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

    assert sorted((r["gold_id"], r["sys_id"]) for r in load_matches(gold)) == [("c7-01:e1", "e1")]
    meta = json.loads((gold / "entity_matches_meta.json").read_text(encoding="utf-8"))
    assert meta["runs"]["Ours-Full"]["r1"]["sys_entities_in_scope"] == 1


def test_a_rerun_keeps_manually_confirmed_pairs(tmp_path):
    """重跑匹配时不带 --replace-all：人工确认过的配对原样继承，没确认过的候选重新生成。"""
    from experiments.expkit.match.match_table import write_matches
    from experiments.expkit.match import cli_match

    gold = _people_gold(tmp_path / "gold", ["Guercino", "Salvator Rosa"])
    _write_bare_run(tmp_path / "deepseek" / "Onestep" / "r1", "Guercino")
    write_matches(gold, [{"track": "deepseek", "system": "Onestep", "run_id": "r1", "chapter": 7, "gold_id": "c7-01:e2",
                          "sys_id": "ent-other", "match_type": "exact", "tier": "tier1_exact", "confirmed": True,
                          "reason": "人工确认"}])
    cli_match.main(["--runs", str(tmp_path / "deepseek"), "--gold", str(gold), "--no-llm"])
    rows = load_matches(gold)
    assert {(r["gold_id"], r["sys_id"], r["confirmed"], r["chapter"]) for r in rows} == {
        ("c7-01:e1", "ent-1", False, 7),                 # 这一轮新配的，没有 --auto-confirm，留给人确认
        ("c7-01:e2", "ent-other", True, 7),              # 上次人工确认的，原样继承
    }


def test_match_table_carries_chapter_and_matches_a_cross_chapter_cluster_in_each(tmp_path):
    """跨章的簇（一个全书归并的系统实体 rome）在第 7 章与第 15 章各配一次，匹配表每行带章号。"""
    from experiments.expkit.match import cli_match
    from experiments.runners import common

    rome_page, farsetti_page = make_page("c7-01", "Guercino worked in Rome."), make_page("c15-01", "Filippo Farsetti studied in Rome.")
    write_pages(tmp_path / "windows", [rome_page, farsetti_page])
    guercino = make_entity(rome_page, 1, "Guercino", "person", ["Guercino"])
    rome = make_entity(rome_page, 2, "Rome", "place", ["Rome"])
    add_mention(rome, farsetti_page, "Rome")
    farsetti = make_entity(farsetti_page, 1, "Filippo Farsetti", "person", ["Filippo Farsetti"])
    write_custom_gold(tmp_path / "gold", [guercino, rome, farsetti], [
        make_statement(rome_page, 1, guercino["id"], "active_at", rome["id"], "Guercino worked in Rome"),
        make_statement(farsetti_page, 1, farsetti["id"], "active_at", rome["id"], "Farsetti studied in Rome"),
    ])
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
        qualifiers=[], evidence=[],
        cost_rows=[{"system": "Ours-Full", "stage": "S2", "tokens_in": 1, "tokens_out": 1, "calls": 1, "usd": 0.01, "seconds": 1}],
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

    gold = tmp_path / "gold"
    meta = cli_match.match_all_runs(tmp_path / "glm", gold, windows_dir=tmp_path / "windows", auto_confirm=True)
    assert meta["window_grouping"] == "per_chapter"
    assert meta["total_confirmed"] == 4 and meta["total_ambiguous"] == 0
    rows = load_matches(gold)
    assert sorted((r["chapter"], r["gold_id"], r["sys_id"]) for r in rows) == [
        (7, "c7-01:e1", "guercino"), (7, "c7-01:e2", "rome"), (15, "c15-01:e1", "farsetti"), (15, "c7-01:e2", "rome")]

    from experiments.scoring import rule_layer
    scored = rule_layer.score_run(rdir, load_gold(gold), rows, windows_dir=tmp_path / "windows", track="glm")
    assert scored["entity"]["tp"] == 4 and scored["entity"]["fp"] == 0 and scored["entity"]["fn"] == 0
    assert scored["entity"]["f1"] == 1.0
    assert scored["relation"]["endpoint_pair"]["f1"] == 1.0
    assert scored["relation"]["strict"]["f1"] == 1.0


def test_ambiguity_queue_rows_carry_track_and_chapter(tmp_path):
    """两个系统实体都想配同一个金标实体：落败的那个进歧义队列，带上轨道与章；队列里没有确认栏。"""
    from experiments.expkit import inputs
    from experiments.expkit.match import cli_match
    from experiments.runners import common

    gold = _people_gold(tmp_path / "gold", ["Guercino"])
    common.write_run_dir(
        tmp_path / "deepseek" / "Onestep" / "r1",
        entities=[{"entity_id": "x1", "name": "Guercino", "type": "person"},
                  {"entity_id": "x2", "name": "Guercino", "type": "person"}],
        relations=[], qualifiers=[], evidence=[], cost_rows=[],
    )
    fc = FakeClient(json.dumps([
        {"gold_id": "c7-01:e1", "sys_id": "x1", "match_type": "exact", "confidence": 0.9, "reason": "a"},
        {"gold_id": "c7-01:e1", "sys_id": "x2", "match_type": "exact", "confidence": 0.8, "reason": "b"},
    ]))
    cli_match.match_all_runs(tmp_path / "deepseek", gold, client=fc, auto_confirm=True)
    assert [(r["sys_id"], r["confirmed"], r["track"], r["chapter"]) for r in load_matches(gold)] == [
        ("x1", True, "deepseek", 7)]
    queue = inputs.read_csv_rows(gold / "entity_matches_ambiguity.csv")
    assert [(q["sys_id"], q["track"], q["chapter"], q["reason_code"]) for q in queue] == [("x2", "deepseek", "7", "multi_match")]
    assert "confirmed" not in queue[0]
