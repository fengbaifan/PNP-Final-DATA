"""赛后单盲池化（experiments/expkit/goldbuild/blind_pool.py）：盲审表的预填与匿名、采纳后的写回、配对的传播与逐章口径。

夹具是一页短文、两个金标实体（Guercino、Rome）、一条金标关系，两个系统各一轮运行；
系统的名称、内部编号都不该出现在盲审表上，证据由程序从页块原文里预填。
页块全是人造的英文短文，不含书稿。
"""
from __future__ import annotations

import copy
import csv
import json

import pytest
from gold_fixture import add_mention, make_entity, make_page, make_statement, write_custom_gold, write_pages

from experiments.expkit.gold import load_gold
from experiments.expkit.goldbuild import blind_pool
from experiments.expkit.match.match_table import load_matches
from experiments.runners import common


def _pair(gold_id, sys_id, system, *, run_id="r1", chapter=7, track="glm", confirmed=True):
    return {"track": track, "system": system, "run_id": run_id, "chapter": chapter, "gold_id": gold_id,
            "sys_id": sys_id, "match_type": "exact", "tier": "tier1_exact", "confirmed": confirmed, "reason": "init"}


def _run(run_dir, entities, relations, *, meta=(), relation_meta=()):
    common.write_run_dir(
        run_dir,
        entities=[{"entity_id": eid, "name": name, "type": type_} for eid, name, type_ in entities],
        relations=[{"relation_id": rid, "subject_id": s, "object_id": o, "predicate": p, "direction": "->", "origin": "book"}
                   for rid, s, o, p in relations],
        qualifiers=[], evidence=[], cost_rows=[], entity_meta=list(meta), relation_meta=list(relation_meta),
    )


def _sheet(pool_dir) -> list[dict]:
    with open(pool_dir / "blind_pool_sheet.csv", encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _write_sheet(pool_dir, rows) -> None:
    with open(pool_dir / "blind_pool_sheet.csv", "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=blind_pool.SHEET_HEADER)
        writer.writeheader()
        writer.writerows(rows)


def _with_verdicts(pool_dir, verdict_of) -> list[dict]:
    """把裁决填进审定表并写回；返回填过的行。"""
    rows = _sheet(pool_dir)
    for r in rows:
        r["human_verdict"] = verdict_of(r)
    _write_sheet(pool_dir, rows)
    return rows


def _secret(pool_dir) -> dict:
    return json.loads((pool_dir / "pool_key_secret.json").read_text(encoding="utf-8"))["items"]


def _mention_at(page, number, text, occurrence, type_):
    """`page` 正文里 `text` 第 `occurrence` 次出现的一处提及。"""
    start = -1
    for _ in range(occurrence):
        start = page["text"].index(text, start + 1)
    return {"id": f"{page['page']}:m{number}", "segment_id": page["segment_id"], "start": start,
            "end": start + len(text), "text": text, "type": type_}


def _by_object(rows: list[dict]) -> dict[str, dict]:
    return {row["obj_name"]: row for row in rows}


ACCEPT_CENTO = lambda r: "accept" if r["obj_name"] == "Cento" else "reject"  # noqa: E731

PAGE = make_page("c7-01", "Guercino worked in Rome. Guercino was born in Cento. A fake ghost haunted Bologna.")
GUERCINO = make_entity(PAGE, 1, "Guercino", "person", ["Guercino"])
ROME = make_entity(PAGE, 2, "Rome", "place", ["Rome"])
WORKED = make_statement(PAGE, 1, GUERCINO["id"], "active_at", ROME["id"], "Guercino worked in Rome")


def _world(tmp_path):
    """两个系统、各一轮：GraphRAG 与 Ours-Full 都给出 Guercino→Cento，Ours-Full 另给一条金标里没有的假边。"""
    windows = write_pages(tmp_path / "windows", [PAGE])
    gold = write_custom_gold(tmp_path / "gold_v1", [GUERCINO, ROME], [WORKED], matches=[
        _pair(GUERCINO["id"], "b2_e1", "GraphRAG"), _pair(ROME["id"], "b2_e2", "GraphRAG"),
        _pair(GUERCINO["id"], "s_e1", "Ours-Full")])
    run_b2 = tmp_path / "glm" / "GraphRAG" / "r1"
    _run(run_b2, [("b2_e1", "Guercino", ""), ("b2_e2", "Rome", ""), ("b2_e3", "Cento", "")],
         [("r_cov", "b2_e1", "b2_e2", "active_at"), ("r_miss", "b2_e1", "b2_e3", "born_in")],
         relation_meta=[{"relation_id": "r_miss", "undirected": "false", "source_units": "", "origin": "framework",
                         "description": "GraphRAG says Guercino was born in Cento."}])
    run_s = tmp_path / "glm" / "Ours-Full" / "r1"
    _run(run_s, [("s_e1", "Guercino", "person"), ("s_e3", "Cento", "place"), ("s_e4", "Fake Ghost", "person")],
         [("sr_miss", "s_e1", "s_e3", "born_in"), ("sr_bad", "s_e1", "s_e4", "friend_of")])
    return {"windows": windows, "gold": gold, "GraphRAG": run_b2, "Ours-Full": run_s}


def _build(world, pool_dir, **kw):
    return blind_pool.build_blind_pool({"GraphRAG": world["GraphRAG"], "Ours-Full": world["Ours-Full"]},
                                      world["gold"], world["windows"], pool_dir, **kw)


def _apply(pool_dir, gold_dir, out_dir, windows_dir, **kw):
    return blind_pool.apply_blind_pool(pool_dir / "blind_pool_sheet.csv", pool_dir / "pool_key_secret.json",
                                      gold_dir, out_dir, windows_dir=windows_dir, **kw)


def test_blind_sheet_strips_system_labels_and_prefills_evidence(tmp_path):
    world = _world(tmp_path)
    meta = _build(world, tmp_path / "pool")
    assert meta["pool_size"] == 2                # 两个系统共同抽出的 (Guercino, born_in, Cento) 并成同一项
    rows = _sheet(tmp_path / "pool")
    cento, ghost = _by_object(rows)["Cento"], _by_object(rows)["Fake Ghost"]
    assert (cento["subj_name"], cento["predicate"], cento["obj_name"]) == ("Guercino", "born_in", "Cento")
    assert cento["subj_type"] == "person" and cento["obj_type"] == "place"     # 类型取头一个给了类型的贡献方
    # 证据由程序从页块原文里预填：主宾名称同句出现的第一句
    assert (cento["evidence_page"], cento["evidence_quote"]) == ("c7-01", "Guercino was born in Cento.")
    assert (ghost["evidence_page"], ghost["evidence_quote"]) == ("", "")      # 两者从不同句出现：不预填，也不编造
    assert cento["human_verdict"] == "" and cento["canonical_pred"] == "born_in" and cento["notes"] == ""
    text = json.dumps(rows, ensure_ascii=False)
    for leak in ("GraphRAG", "Ours-Full", "b2_e1", "s_e3", "sr_miss", "GraphRAG says", "context_note", "r1"):
        assert leak not in text, leak
    assert list(rows[0]) == blind_pool.SHEET_HEADER == [
        "pool_id", "subj_name", "subj_type", "predicate", "obj_name", "obj_type", "evidence_page", "evidence_quote",
        "human_verdict", "canonical_pred", "notes"]
    contributors = _secret(tmp_path / "pool")[cento["pool_id"]]["contributors"]
    assert sorted((c["system"], c["track"], c["run_id"], c["subject_id"], c["object_id"]) for c in contributors) == [
        ("GraphRAG", "glm", "r1", "b2_e1", "b2_e3"), ("Ours-Full", "glm", "r1", "s_e1", "s_e3")]


def test_accepted_items_become_pooled_statements_with_evidence(tmp_path):
    world = _world(tmp_path)
    pool_dir = tmp_path / "pool"
    _build(world, pool_dir)
    _with_verdicts(pool_dir, ACCEPT_CENTO)

    audit = _apply(pool_dir, world["gold"], tmp_path / "gold_v1_1", world["windows"])

    assert audit == {"pool_total": 2, "accepted": 1, "rejected": 1, "already_in_gold": [],
                     "rescued_by_system": {"GraphRAG": 1, "Ours-Full": 1}, "propagated_rescues_by_system": {}}
    pooled = load_gold(tmp_path / "gold_v1_1")
    added = next(s for s in pooled.statements if s["id"] == "c7-01:p1")
    cento = pooled.entity(added["object"])
    assert (cento["id"], cento["name"], cento["type"], cento["pages"]) == ("c7-01:pe1", "Cento", "place", ["c7-01"])
    assert (added["subject"], added["object"]) == (GUERCINO["id"], "c7-01:pe1")
    assert (added["predicate"], added["kind"], added["qualifiers"], added["origin"]) == ("born_in", "relation", {}, ["pooled"])
    quote = "Guercino was born in Cento."
    start = PAGE["text"].index(quote)
    assert added["evidence"] == {"start": start, "end": start + len(quote), "quote": quote}
    assert added["segment_id"] == PAGE["segment_id"]
    mention = cento["mentions"][0]
    assert PAGE["text"][mention["start"]:mention["end"]] == "Cento"
    assert (mention["id"], mention["type"]) == ("c7-01:m3", "place")     # 这一页已有的提及编到 m2
    assert json.loads((tmp_path / "gold_v1_1" / "blind_pool_audit.json").read_text(encoding="utf-8")) == audit


def test_pooled_gold_is_a_superset_of_adjudicated(tmp_path):
    world = _world(tmp_path)
    pool_dir = tmp_path / "pool"
    _build(world, pool_dir)
    _with_verdicts(pool_dir, ACCEPT_CENTO)
    _apply(pool_dir, world["gold"], tmp_path / "gold_v1_1", world["windows"])

    before, after = load_gold(world["gold"]), load_gold(tmp_path / "gold_v1_1")
    assert [e["id"] for e in after.entities] == [GUERCINO["id"], ROME["id"], "c7-01:pe1"]
    assert [s["id"] for s in after.statements] == [WORKED["id"], "c7-01:p1"]
    def keys(rows):
        return {(m["track"], m["system"], m["run_id"], m["chapter"], m["gold_id"], m["sys_id"], m["confirmed"]) for m in rows}

    assert keys(load_matches(world["gold"])) <= keys(load_matches(tmp_path / "gold_v1_1"))   # 原来的配对一条不少
    assert sum(1 for m in load_matches(tmp_path / "gold_v1_1") if m["reason"].startswith("blind_pool:")) == 2


def test_new_match_rows_carry_track_and_chapter(tmp_path):
    world = _world(tmp_path)
    pool_dir = tmp_path / "pool"
    _build(world, pool_dir)
    _with_verdicts(pool_dir, ACCEPT_CENTO)
    _apply(pool_dir, world["gold"], tmp_path / "gold_v1_1", world["windows"])
    added = sorted((m["track"], m["system"], m["run_id"], m["chapter"], m["gold_id"], m["sys_id"], m["confirmed"], m["tier"],
                    m["reason"].split(":")[0])
                   for m in load_matches(tmp_path / "gold_v1_1") if m["tier"] == "blind_pool")
    assert added == [
        ("glm", "GraphRAG", "r1", 7, "c7-01:pe1", "b2_e3", True, "blind_pool", "blind_pool"),
        ("glm", "Ours-Full", "r1", 7, "c7-01:pe1", "s_e3", True, "blind_pool", "blind_pool"),
    ]


def test_scoped_matches_prevent_cross_system_suppression(tmp_path):
    """Onestep 的 e1/e2 已覆盖 (Guercino, Rome)；Twostage 虽然也用同样的系统编号 e1/e2，指向的却是金标里没有的一对。"""
    windows = write_pages(tmp_path / "windows", [PAGE])
    gold = write_custom_gold(tmp_path / "gold_v1", [GUERCINO, ROME], [WORKED], matches=[
        _pair(GUERCINO["id"], "e1", "Onestep"), _pair(ROME["id"], "e2", "Onestep"), _pair(GUERCINO["id"], "e1", "Twostage")])
    run_os = tmp_path / "glm" / "Onestep" / "r1"
    _run(run_os, [("e1", "Guercino", "person"), ("e2", "Rome", "place")], [("r1", "e1", "e2", "active_at")])
    run_ts = tmp_path / "glm" / "Twostage" / "r1"
    _run(run_ts, [("e1", "Guercino", "person"), ("e2", "Cento", "place")], [("r1", "e1", "e2", "born_in")])
    pool_dir = tmp_path / "pool"
    meta = blind_pool.build_blind_pool({"Onestep": run_os, "Twostage": run_ts}, gold, windows, pool_dir)
    assert meta["pool_size"] == 1                # Twostage 的 (e1, e2) 没有被 Onestep 的同号实体误判为已覆盖
    _with_verdicts(pool_dir, lambda r: "accept")
    audit = _apply(pool_dir, gold, tmp_path / "gold_pooled", windows)
    assert audit["rescued_by_system"] == {"Twostage": 1}
    assert any(m["system"] == "Twostage" and m["run_id"] == "r1" and m["sys_id"] == "e2" and m["confirmed"]
               for m in load_matches(tmp_path / "gold_pooled"))


def test_main_build_reads_each_system_round_and_prefills_from_the_pages(tmp_path):
    """命令入口：读各系统首轮的运行目录，未命中金标的关系进盲审表，证据从窗口表里预填。"""
    windows = write_pages(tmp_path / "windows", [PAGE])
    gold = write_custom_gold(tmp_path / "gold", [GUERCINO, ROME], [WORKED], matches=[
        _pair(GUERCINO["id"], "e1", "Twostage"), _pair(ROME["id"], "e2", "Twostage")])
    _run(tmp_path / "glm" / "Twostage" / "r1", [("e1", "Guercino", "person"), ("e2", "Rome", "place"), ("e3", "Cento", "place")],
         [("r1", "e1", "e2", "active_at"), ("r2", "e1", "e3", "born_in")],
         relation_meta=[{"relation_id": "r2", "undirected": "false", "source_units": "chunk001",
                         "description": "Guercino was born in Cento."}])
    out = tmp_path / "pool"
    blind_pool.main(["build", "--runs", str(tmp_path / "glm"), "--gold", str(gold), "--windows", str(windows),
                     "--out", str(out)])

    rows = _sheet(out)
    assert [(r["subj_name"], r["predicate"], r["obj_name"], r["evidence_quote"]) for r in rows] == [
        ("Guercino", "born_in", "Cento", "Guercino was born in Cento.")]
    contributors = _secret(out)[rows[0]["pool_id"]]["contributors"]
    assert [(c["system"], c["track"], c["run_id"], c["relation_id"], c["subject_id"], c["object_id"]) for c in contributors] == [
        ("Twostage", "glm", "r1", "r2", "e1", "e3")]


def test_blind_pool_without_a_window_leaves_out_external_objects(tmp_path):
    """不带窗口目录时，命令说明里的“自动排除 external”同样成立：外部扩展的关系不进盲审池，证据也就无从预填。"""
    page = make_page("c7-01", "Guercino was born in Cento. Guercino worked in Bologna.")
    guercino = make_entity(page, 1, "Guercino", "person", ["Guercino"])
    gold = write_custom_gold(tmp_path / "gold", [guercino], [], matches=[_pair(guercino["id"], "e1", "Ours-Full")])
    common.write_run_dir(
        tmp_path / "glm" / "Ours-Full" / "r1",
        entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"},
                  {"entity_id": "e2", "name": "Cento", "type": "place"},
                  {"entity_id": "e3", "name": "Bologna", "type": "place"}],
        relations=[{"relation_id": "r-book", "subject_id": "e1", "object_id": "e2", "predicate": "born_in",
                    "direction": "->", "origin": "book"},
                   {"relation_id": "r-ext", "subject_id": "e1", "object_id": "e3", "predicate": "worked_in",
                    "direction": "->", "origin": "external"}],
        qualifiers=[], evidence=[], cost_rows=[])

    meta = blind_pool.build_blind_pool({"Ours-Full": tmp_path / "glm" / "Ours-Full" / "r1"}, gold, None, tmp_path / "pool")
    rows = _sheet(tmp_path / "pool")
    assert meta["pool_size"] == 1
    assert (rows[0]["predicate"], rows[0]["evidence_page"], rows[0]["evidence_quote"]) == ("born_in", "", "")


def test_build_stops_when_no_confirmed_pair_reaches_a_round(tmp_path):
    """匹配命令带 --systems 只重写了 Onestep 的匹配表，Twostage 的配对一条都到不了：此时停下并点名轮次，
    而不是把它其实覆盖了的金标关系当成漏抽塞进盲审池。"""
    windows = write_pages(tmp_path / "windows", [PAGE])
    gold = write_custom_gold(tmp_path / "gold", [GUERCINO, ROME], [WORKED], matches=[
        _pair(GUERCINO["id"], "e1", "Onestep"), _pair(ROME["id"], "e2", "Onestep")])
    runs = {}
    for system in ("Onestep", "Twostage"):
        runs[system] = tmp_path / "glm" / system / "r1"
        _run(runs[system], [("e1", "Guercino", "person"), ("e2", "Rome", "place")], [("r1", "e1", "e2", "active_at")])

    with pytest.raises(ValueError, match="Twostage/r1"):
        blind_pool.build_blind_pool(runs, gold, windows, tmp_path / "pool")


def test_build_uses_gold_graph_edges_and_per_chapter_pairs(tmp_path):
    """覆盖判定按断言所在的章取这一章的配对，只认成立的图谱边：跨章的簇 Rome 只在第 7 章配到了系统实体，
    第 15 章那条金标断言在这一章没有配对，不算已覆盖；原文否定的断言不是成立的图谱边，也不算覆盖。"""
    rome_page = make_page("c7-01", "Guercino worked in Rome. Guercino never lived in Naples.")
    farsetti_page = make_page("c15-01", "Filippo Farsetti stayed in Roma.")
    windows = write_pages(tmp_path / "windows", [rome_page, farsetti_page])
    guercino = make_entity(rome_page, 1, "Guercino", "person", ["Guercino"])
    rome = make_entity(rome_page, 2, "Rome", "place", ["Rome"])
    add_mention(rome, farsetti_page, "Roma")
    naples = make_entity(rome_page, 3, "Naples", "place", ["Naples"])
    farsetti = make_entity(farsetti_page, 1, "Filippo Farsetti", "person", ["Farsetti"])
    gold = write_custom_gold(tmp_path / "gold", [guercino, rome, naples, farsetti], [
        make_statement(rome_page, 1, guercino["id"], "active_at", rome["id"], "Guercino worked in Rome"),
        make_statement(farsetti_page, 1, farsetti["id"], "active_at", rome["id"], "Farsetti stayed in Roma"),
        make_statement(rome_page, 2, guercino["id"], "lived_in", naples["id"], "Guercino never lived in Naples",
                       qualifiers={"polarity": "negated"}),
    ], matches=[_pair(guercino["id"], "guercino", "Ours-Full"), _pair(rome["id"], "rome", "Ours-Full"),
                _pair(farsetti["id"], "farsetti", "Ours-Full", chapter=15), _pair(naples["id"], "naples", "Ours-Full")])
    _run(tmp_path / "glm" / "Ours-Full" / "r1",
         [("guercino", "Guercino", "person"), ("rome", "Rome", "place"), ("naples", "Naples", "place"),
          ("farsetti", "Filippo Farsetti", "person")],
         [("r1", "guercino", "rome", "active_at"), ("r2", "farsetti", "rome", "lived_in"),
          ("r3", "guercino", "naples", "lived_in")],
         meta=[{"entity_id": "rome", "aliases": "Roma"}])       # 系统的 Rome 在第 15 章的页块上写作 Roma

    meta = blind_pool.build_blind_pool({"Ours-Full": tmp_path / "glm" / "Ours-Full" / "r1"}, gold, windows, tmp_path / "pool")
    rows = _by_object(_sheet(tmp_path / "pool"))
    assert meta["pool_size"] == 2
    assert sorted(rows) == ["Naples", "Rome"]
    assert (rows["Rome"]["subj_name"], rows["Rome"]["predicate"], rows["Rome"]["obj_name"]) == (
        "Filippo Farsetti", "lived_in", "Rome")
    assert (rows["Rome"]["evidence_page"], rows["Rome"]["evidence_quote"]) == ("c15-01", "Filippo Farsetti stayed in Roma.")
    assert [c["relation_id"] for c in _secret(tmp_path / "pool")[rows["Rome"]["pool_id"]]["contributors"]] == ["r2"]


def test_apply_requires_a_verdict_and_a_locatable_quote(tmp_path):
    world = _world(tmp_path)
    pool_dir = tmp_path / "pool"
    _build(world, pool_dir)
    sheet, secret = pool_dir / "blind_pool_sheet.csv", pool_dir / "pool_key_secret.json"

    with pytest.raises(ValueError, match="P000[12].*human_verdict"):        # 一条都没填：点名头一条
        _apply(pool_dir, world["gold"], tmp_path / "out", world["windows"])
    with pytest.raises(FileNotFoundError, match="--windows"):               # 没有窗口表就定位不了证据
        blind_pool.apply_blind_pool(sheet, secret, world["gold"], tmp_path / "out")

    pristine = _with_verdicts(pool_dir, ACCEPT_CENTO)
    pid = next(r for r in pristine if r["obj_name"] == "Cento")["pool_id"]

    def refused(**changes):
        """改 Cento 那一行的某一栏再采纳：须报错并点名这一项。"""
        rows = copy.deepcopy(pristine)
        next(r for r in rows if r["obj_name"] == "Cento").update(changes)
        _write_sheet(pool_dir, rows)
        with pytest.raises(ValueError, match=pid):
            _apply(pool_dir, world["gold"], tmp_path / "out", world["windows"])

    refused(evidence_quote="Guercino was born in Ferrara.")                  # 引文在这一页里找不到
    refused(evidence_quote="Guercino worked in Rome.")                      # 引文对得上，却没写到 Cento
    refused(evidence_page="c9-99")                                           # 页块不在窗口表里
    refused(canonical_pred="")                                               # 采纳了却没写关系
    refused(human_verdict="maybe")                                           # 裁决不是 accept 或 reject

    _write_sheet(pool_dir, pristine)                                         # 原样采纳：程序预填的证据用得上
    _apply(pool_dir, world["gold"], tmp_path / "out", world["windows"])
    assert load_gold(tmp_path / "out").has_entity("c7-01:pe1")


def test_a_quote_that_occurs_twice_on_the_page_must_be_made_longer(tmp_path):
    page = make_page("c7-01", "Guercino was born in Cento. His brother was born in Cento too.")
    guercino = make_entity(page, 1, "Guercino", "person", ["Guercino"])
    windows = write_pages(tmp_path / "windows", [page])
    gold = write_custom_gold(tmp_path / "gold", [guercino], [], matches=[_pair(guercino["id"], "g", "Ours-Full")])
    _run(tmp_path / "glm" / "Ours-Full" / "r1", [("g", "Guercino", "person"), ("c", "Cento", "place")], [("r1", "g", "c", "born_in")])
    pool_dir = tmp_path / "pool"
    blind_pool.build_blind_pool({"Ours-Full": tmp_path / "glm" / "Ours-Full" / "r1"}, gold, windows, pool_dir)
    rows = _with_verdicts(pool_dir, lambda r: "accept")
    assert rows[0]["evidence_quote"] == "Guercino was born in Cento."       # 预填的是整句，页内只有一处

    rows[0]["evidence_quote"] = "was born in Cento"                         # 页内有两处，分不清是哪一处
    _write_sheet(pool_dir, rows)
    with pytest.raises(ValueError, match="P0001.*evidence_quote.*2 处"):
        _apply(pool_dir, gold, tmp_path / "gold_pooled", windows)

    rows[0]["evidence_quote"] = "Guercino was born in Cento"
    _write_sheet(pool_dir, rows)
    _apply(pool_dir, gold, tmp_path / "gold_pooled", windows)
    quote = "Guercino was born in Cento"
    start = page["text"].index(quote)
    assert load_gold(tmp_path / "gold_pooled").statements[0]["evidence"] == {
        "start": start, "end": start + len(quote), "quote": quote}


def test_endpoints_follow_the_contributor_s_own_pairing(tmp_path):
    """系统的实体名与金标的名称不同、但匹配表里已经配上了：端点沿用配对到的金标实体，不另建一个重复的。"""
    page = make_page("c7-01", "Guercino was born in Cento. Giovanni Francesco Barbieri stayed in Rome.")
    guercino = make_entity(page, 1, "Guercino", "person", ["Guercino"])
    rome = make_entity(page, 2, "Rome", "place", ["Rome"])
    windows = write_pages(tmp_path / "windows", [page])
    gold = write_custom_gold(tmp_path / "gold", [guercino, rome], [], matches=[
        _pair(guercino["id"], "b1", "GraphRAG"), _pair(rome["id"], "r1", "GraphRAG")])
    _run(tmp_path / "glm" / "GraphRAG" / "r1", [("b1", "Giovanni Francesco Barbieri", "person"), ("r1", "Rome", "place")],
         [("rel", "b1", "r1", "stayed in")])
    pool_dir = tmp_path / "pool"
    blind_pool.build_blind_pool({"GraphRAG": tmp_path / "glm" / "GraphRAG" / "r1"}, gold, windows, pool_dir)
    rows = _sheet(pool_dir)
    assert (rows[0]["subj_name"], rows[0]["obj_name"], rows[0]["evidence_quote"]) == (
        "Giovanni Francesco Barbieri", "Rome", "Giovanni Francesco Barbieri stayed in Rome.")
    _with_verdicts(pool_dir, lambda r: "accept")

    _apply(pool_dir, gold, tmp_path / "gold_pooled", windows)

    pooled = load_gold(tmp_path / "gold_pooled")
    assert [e["id"] for e in pooled.entities] == [guercino["id"], rome["id"]]
    added = pooled.statements[0]
    assert (added["id"], added["subject"], added["predicate"], added["object"]) == (
        "c7-01:p1", guercino["id"], "stayed in", rome["id"])


PETRONILLA_PAGE = "Guercino painted Saint Petronilla for Costanzo Patrizi. Saint Petronilla was a virgin martyr."
PETRONILLA_QUOTE = "Guercino painted Saint Petronilla for Costanzo Patrizi"


def _petronilla_gold(tmp_path, matches):
    """一页里同名的两个金标实体：e2 是画（第一处提及），e3 是圣徒（第二处提及）。"""
    page = make_page("c7-01", PETRONILLA_PAGE)
    guercino = make_entity(page, 1, "Guercino", "person", ["Guercino"])
    painting = make_entity(page, 2, "Saint Petronilla", "work", ["Saint Petronilla"])
    saint = {"id": "c7-01:e3", "name": "Saint Petronilla", "type": "person", "pages": ["c7-01"],
             "mentions": [_mention_at(page, 3, "Saint Petronilla", 2, "person")]}
    return (page, write_pages(tmp_path / "windows", [page]),
            write_custom_gold(tmp_path / "gold", [guercino, painting, saint], [], matches=matches), guercino, painting, saint)


def test_a_same_named_gold_entity_is_picked_by_its_mention_in_the_quote(tmp_path):
    """同一章里有两个同名的金标实体（画与圣徒）：证据引文里出现的是哪一个的提及，端点就是哪一个；
    引文里两个都没出现就分不清，报错点名，不替人挑。"""
    page, windows, gold, guercino, painting, saint = _petronilla_gold(
        tmp_path, [_pair("c7-01:e1", "g", "Ours-Full")])                   # 系统并成一个的 Saint Petronilla 留在歧义队列里
    _run(tmp_path / "glm" / "Ours-Full" / "r1", [("g", "Guercino", "person"), ("sp", "Saint Petronilla", "")],
         [("rel", "g", "sp", "painted")])
    pool_dir = tmp_path / "pool"
    blind_pool.build_blind_pool({"Ours-Full": tmp_path / "glm" / "Ours-Full" / "r1"}, gold, windows, pool_dir)
    rows = _with_verdicts(pool_dir, lambda r: "accept")
    pid = rows[0]["pool_id"]
    assert rows[0]["evidence_quote"] == PETRONILLA_QUOTE + "."

    rows[0]["evidence_quote"] = "for Costanzo Patrizi"                     # 引文里没有它的提及
    _write_sheet(pool_dir, rows)
    with pytest.raises(ValueError, match=f"{pid}.*Saint Petronilla.*c7-01:e2.*c7-01:e3"):
        _apply(pool_dir, gold, tmp_path / "gold_pooled", windows)

    rows[0]["evidence_quote"] = PETRONILLA_QUOTE
    _write_sheet(pool_dir, rows)
    _apply(pool_dir, gold, tmp_path / "gold_pooled", windows)
    added = load_gold(tmp_path / "gold_pooled").statements[0]
    assert (added["subject"], added["object"]) == (guercino["id"], painting["id"])
    assert any(m["gold_id"] == painting["id"] and m["sys_id"] == "sp" and (m["chapter"], m["track"], m["confirmed"]) == (7, "glm", True)
               for m in load_matches(tmp_path / "gold_pooled"))


def test_contributors_pairing_the_name_to_different_gold_entities_are_refused(tmp_path):
    """两个系统都抽出 (Guercino, painted, Saint Petronilla)，各自的实体却配到了同名的两个金标实体上：
    这条池化项的端点没法定，报错点名，不挑其中一个。"""
    page, windows, gold, guercino, painting, saint = _petronilla_gold(tmp_path, [
        _pair("c7-01:e1", "a1", "GraphRAG"), _pair("c7-01:e2", "a2", "GraphRAG"),
        _pair("c7-01:e1", "b1", "Ours-Full"), _pair("c7-01:e3", "b2", "Ours-Full")])
    run_a, run_b = tmp_path / "glm" / "GraphRAG" / "r1", tmp_path / "glm" / "Ours-Full" / "r1"
    _run(run_a, [("a1", "Guercino", "person"), ("a2", "Saint Petronilla", "work")], [("ra", "a1", "a2", "painted")])
    _run(run_b, [("b1", "Guercino", "person"), ("b2", "Saint Petronilla", "person")], [("rb", "b1", "b2", "painted")])
    pool_dir = tmp_path / "pool"
    assert blind_pool.build_blind_pool({"GraphRAG": run_a, "Ours-Full": run_b}, gold, windows, pool_dir)["pool_size"] == 1
    rows = _with_verdicts(pool_dir, lambda r: "accept")

    with pytest.raises(ValueError, match=f"{rows[0]['pool_id']}.*Saint Petronilla.*c7-01:e2.*c7-01:e3"):
        _apply(pool_dir, gold, tmp_path / "gold_pooled", windows)


def test_a_pooling_item_whose_endpoints_are_already_in_the_gold_reuses_them(tmp_path):
    """采纳项的两个端点金标里都有（名称相同、这一轮没配上）：按名称沿用已有的实体，不另建。"""
    page = make_page("c7-01", "Guercino worked in Rome. Guercino also stayed in Rome.")
    guercino = make_entity(page, 1, "Guercino", "person", ["Guercino"])
    rome = make_entity(page, 2, "Rome", "place", ["Rome"])
    windows = write_pages(tmp_path / "windows", [page])
    gold = write_custom_gold(tmp_path / "gold", [guercino, rome], [], matches=[
        _pair(guercino["id"], "g", "Ours-Full")])                         # 系统的 Rome 实体留在歧义队列里
    _run(tmp_path / "glm" / "Ours-Full" / "r1", [("g", "Guercino", "person"), ("r", "Rome", "place")],
         [("r1", "g", "r", "stayed in")])
    pool_dir = tmp_path / "pool"
    blind_pool.build_blind_pool({"Ours-Full": tmp_path / "glm" / "Ours-Full" / "r1"}, gold, windows, pool_dir)
    rows = _sheet(pool_dir)
    assert rows[0]["evidence_quote"] == "Guercino worked in Rome."          # 同句共现的第一句
    _with_verdicts(pool_dir, lambda r: "accept")
    _apply(pool_dir, gold, tmp_path / "gold_pooled", windows)
    pooled = load_gold(tmp_path / "gold_pooled")
    assert [e["id"] for e in pooled.entities] == [guercino["id"], rome["id"]]
    added = pooled.statements[0]
    assert (added["subject"], added["predicate"], added["object"], added["origin"]) == (
        guercino["id"], "stayed in", rome["id"], ["pooled"])
    added_pairs = [(m["gold_id"], m["sys_id"], m["reason"].split(":")[0])
                   for m in load_matches(tmp_path / "gold_pooled") if m["tier"] == "blind_pool"]
    assert added_pairs == [(rome["id"], "r", "blind_pool")]     # 沿用已有的实体：只补它这一轮的配对


def test_an_accepted_item_the_gold_already_states_only_adds_the_pairs(tmp_path):
    """审定金标里有这条断言，只是系统的 Rome 实体留在歧义队列里、没配上，所以被判成没覆盖：
    采纳并把关系写成词表代码之后，不重复加断言，只补上缺的配对。"""
    page = make_page("c7-01", "Filippo Farsetti stayed in Rome.")
    farsetti = make_entity(page, 1, "Filippo Farsetti", "person", ["Farsetti"])
    rome = make_entity(page, 2, "Rome", "place", ["Rome"])
    stated = make_statement(page, 1, farsetti["id"], "active_at", rome["id"], "Filippo Farsetti stayed in Rome")
    windows = write_pages(tmp_path / "windows", [page])
    gold = write_custom_gold(tmp_path / "gold", [farsetti, rome], [stated], matches=[_pair(farsetti["id"], "f", "Ours-Full")])
    _run(tmp_path / "glm" / "Ours-Full" / "r1", [("f", "Filippo Farsetti", "person"), ("r", "Rome", "place")],
         [("r1", "f", "r", "stayed in")])
    pool_dir = tmp_path / "pool"
    blind_pool.build_blind_pool({"Ours-Full": tmp_path / "glm" / "Ours-Full" / "r1"}, gold, windows, pool_dir)
    rows = _with_verdicts(pool_dir, lambda r: "accept")
    rows[0]["canonical_pred"] = "active_at"
    _write_sheet(pool_dir, rows)

    audit = _apply(pool_dir, gold, tmp_path / "gold_pooled", windows)

    pooled = load_gold(tmp_path / "gold_pooled")
    assert [s["id"] for s in pooled.statements] == [stated["id"]]
    assert audit["already_in_gold"] == [rows[0]["pool_id"]]
    assert [(m["gold_id"], m["sys_id"], m["reason"]) for m in load_matches(tmp_path / "gold_pooled")
            if m["tier"] == "blind_pool"] == [(rome["id"], "r", f"blind_pool:{rows[0]['pool_id']}")]


def test_pooling_on_top_of_a_pooled_gold_continues_the_numbering(tmp_path):
    """拿一份已经池化过的金标再池化：断言、实体、提及的编号接着往下编，不撞号。"""
    page = make_page("c7-01", "Guercino was born in Cento. Guercino later saw Bologna.")
    guercino = make_entity(page, 1, "Guercino", "person", ["Guercino"])
    windows = write_pages(tmp_path / "windows", [page])
    gold = write_custom_gold(tmp_path / "gold", [guercino], [], matches=[_pair(guercino["id"], "g", "Ours-Full")])
    run = tmp_path / "glm" / "Ours-Full" / "r1"
    _run(run, [("g", "Guercino", "person"), ("c", "Cento", "place")], [("r1", "g", "c", "born_in")])
    pool_dir = tmp_path / "pool"
    blind_pool.build_blind_pool({"Ours-Full": run}, gold, windows, pool_dir)
    _with_verdicts(pool_dir, lambda r: "accept")
    _apply(pool_dir, gold, tmp_path / "gold_pooled", windows)
    assert [e["id"] for e in load_gold(tmp_path / "gold_pooled").entities] == [guercino["id"], "c7-01:pe1"]

    _run(run, [("g", "Guercino", "person"), ("c", "Cento", "place"), ("b", "Bologna", "place")],
         [("r1", "g", "c", "born_in"), ("r2", "g", "b", "saw")])
    pool_dir = tmp_path / "pool2"
    blind_pool.build_blind_pool({"Ours-Full": run}, tmp_path / "gold_pooled", windows, pool_dir)
    _with_verdicts(pool_dir, lambda r: "accept")
    _apply(pool_dir, tmp_path / "gold_pooled", tmp_path / "gold_pooled2", windows)

    pooled = load_gold(tmp_path / "gold_pooled2")
    assert sorted(e["id"] for e in pooled.entities) == [guercino["id"], "c7-01:pe1", "c7-01:pe2"]
    assert sorted(s["id"] for s in pooled.statements) == ["c7-01:p1", "c7-01:p2"]
    assert [m["id"] for e in pooled.entities for m in e["mentions"]] == ["c7-01:m1", "c7-01:m2", "c7-01:m3"]


def test_apply_propagates_new_entity_match_to_unsampled_systems(tmp_path):
    """某条池化真值只从 Onestep 抽中并被采纳：同样抽出了这个实体与这条边的 GraphRAG 也要同步拿到新实体的配对，
    不因为没被抽中反而白吃一个漏报。"""
    page = make_page("c7-01", "Guercino was born in Cento.")
    guercino = make_entity(page, 1, "Guercino", "person", ["Guercino"])
    windows = write_pages(tmp_path / "windows", [page])
    gold = write_custom_gold(tmp_path / "gold_v1", [guercino], [], matches=[
        _pair(guercino["id"], "os_e1", "Onestep"), _pair(guercino["id"], "gr_e1", "GraphRAG")])
    run_os = tmp_path / "glm" / "Onestep" / "r1"
    _run(run_os, [("os_e1", "Guercino", "person"), ("os_e2", "Cento", "place")], [("r1", "os_e1", "os_e2", "born_in")])
    # GraphRAG 也有 Cento 与同一条边，但另有大量噪声边，max_per_system=1 时它没被抽进盲审表
    gr_entities = [("gr_e1", "Guercino", "person"), ("gr_e2", "Cento", "place")]
    gr_relations = [("gr_true", "gr_e1", "gr_e2", "born in")]
    gr_meta = [{"relation_id": "gr_true", "undirected": "false", "source_units": "", "origin": "framework",
                "description": ""}]
    for i in range(20):
        gr_entities.append((f"gr_n{i}", f"Noise {i}", "person"))
        gr_relations.append((f"gr_r{i}", "gr_e1", f"gr_n{i}", "mentioned with"))
        gr_meta.append({"relation_id": f"gr_r{i}", "undirected": "false", "source_units": "", "origin": "framework",
                        "description": ""})
    run_gr = tmp_path / "glm" / "GraphRAG" / "r1"
    _run(run_gr, gr_entities, gr_relations, relation_meta=gr_meta)
    pool_dir = tmp_path / "pool"
    blind_pool.build_blind_pool({"Onestep": run_os, "GraphRAG": run_gr}, gold, windows, pool_dir,
                                max_per_system=1, seed=1)
    rows = _with_verdicts(pool_dir, lambda r: "accept" if r["obj_name"] == "Cento" else "reject")
    pid = next(r for r in rows if r["obj_name"] == "Cento")["pool_id"]

    audit = _apply(pool_dir, gold, tmp_path / "gold_pooled", windows, runs_root=tmp_path / "glm")

    propagated = [m for m in load_matches(tmp_path / "gold_pooled") if m["system"] == "GraphRAG" and m["sys_id"] == "gr_e2"]
    assert [(m["confirmed"], m["track"], m["chapter"], m["gold_id"], m["reason"]) for m in propagated] == [
        (True, "glm", 7, "c7-01:pe1", f"blind_pool_propagated:{pid}")]
    assert audit["propagated_rescues_by_system"].get("GraphRAG") == 1


def _rome_in_another_chapter(tmp_path, *, later_text="Filippo Farsetti described Rome.", two_romes=False):
    """金标的 Rome 只在第 7 章有提及。系统在第 15 章的页块上给出 Farsetti described Rome：Farsetti 在第 15 章配上了，
    Rome 在第 15 章没有配对（系统实体 Rome 的名字在两章的页块上都出现，所以这条关系也只在第 15 章的投影里）。"""
    rome_page = make_page("c7-01", "Guercino worked in Rome. He praised Rome." if two_romes else "Guercino worked in Rome.")
    later_page = make_page("c15-01", later_text)
    windows = write_pages(tmp_path / "windows", [rome_page, later_page])
    guercino = make_entity(rome_page, 1, "Guercino", "person", ["Guercino"])
    rome = make_entity(rome_page, 2, "Rome", "place", ["Rome"])
    farsetti = make_entity(later_page, 1, "Filippo Farsetti", "person", ["Filippo Farsetti"])
    extra = [{"id": "c7-01:e3", "name": "Rome", "type": "institution", "pages": ["c7-01"],
              "mentions": [_mention_at(rome_page, 3, "Rome", 2, "institution")]}] if two_romes else []
    gold = write_custom_gold(tmp_path / "gold_v1", [guercino, rome, farsetti, *extra], [], matches=[
        _pair(guercino["id"], "guercino", "Ours-Full"), _pair(rome["id"], "rome", "Ours-Full"),
        _pair(farsetti["id"], "farsetti", "Ours-Full", chapter=15)])
    _run(tmp_path / "glm" / "Ours-Full" / "r1",
         [("guercino", "Guercino", "person"), ("rome", "Rome", "place"), ("farsetti", "Filippo Farsetti", "person")],
         [("r1", "farsetti", "rome", "described")])
    pool_dir = tmp_path / "pool"
    blind_pool.build_blind_pool({"Ours-Full": tmp_path / "glm" / "Ours-Full" / "r1"}, gold, windows, pool_dir)
    return {"gold": gold, "windows": windows, "pool": pool_dir, "rome": rome}


def test_an_endpoint_named_after_an_entity_of_another_chapter_gains_a_mention_here(tmp_path):
    """贡献方在这一章没配上、金标里同名的实体只在别的章有提及：沿用它的前提是名称出现在证据引文里，
    并把名称在引文里的出现加成它在证据页块上的一处提及——否则这条池化断言在这一章永远配不上。"""
    world = _rome_in_another_chapter(tmp_path)
    _with_verdicts(world["pool"], lambda r: "accept")
    _apply(world["pool"], world["gold"], tmp_path / "gold_pooled", world["windows"])
    pooled = load_gold(tmp_path / "gold_pooled")
    rome = pooled.entity(world["rome"]["id"])
    assert rome["pages"] == ["c7-01", "c15-01"]
    assert [(m["id"], m["text"]) for m in rome["mentions"]] == [("c7-01:m2", "Rome"), ("c15-01:m2", "Rome")]
    assert world["rome"]["id"] in {e["id"] for e in pooled.entities_in(15)}         # 第 15 章的评分范围里现在有它
    assert [(m["chapter"], m["gold_id"], m["sys_id"]) for m in load_matches(tmp_path / "gold_pooled")
            if m["tier"] == "blind_pool"] == [(15, world["rome"]["id"], "rome")]


def test_an_entity_of_another_chapter_is_not_used_when_the_quote_does_not_name_it(tmp_path):
    world = _rome_in_another_chapter(
        tmp_path, later_text="Filippo Farsetti described the city. Filippo Farsetti described Rome.")
    rows = _with_verdicts(world["pool"], lambda r: "accept")
    assert rows[0]["evidence_quote"] == "Filippo Farsetti described Rome."          # 预填的是两名同句的那一句
    rows[0]["evidence_quote"] = "Filippo Farsetti described the city"               # 改成不含 Rome 的一句
    _write_sheet(world["pool"], rows)
    with pytest.raises(ValueError, match=f"P0001.*Rome.*{world['rome']['id']}"):
        _apply(world["pool"], world["gold"], tmp_path / "gold_pooled", world["windows"])
    assert not (tmp_path / "gold_pooled").exists()                                  # 报错时不留半份金标


def test_two_same_named_entities_in_other_chapters_stop_the_pooling(tmp_path):
    world = _rome_in_another_chapter(tmp_path, two_romes=True)
    rows = _with_verdicts(world["pool"], lambda r: "accept")
    with pytest.raises(ValueError, match=f"{rows[0]['pool_id']}.*Rome.*c7-01:e2.*c7-01:e3"):
        _apply(world["pool"], world["gold"], tmp_path / "gold_pooled", world["windows"])


def test_an_accepted_item_whose_two_ends_resolve_to_one_gold_entity_is_refused(tmp_path):
    """审定表上一行的宾语名称被改成了与主语同名：两个端点解析到同一个金标实体，这条关系不成立。
    报错点名这一项与那个实体，不写盘。"""
    world = _world(tmp_path)
    pool_dir = tmp_path / "pool"
    _build(world, pool_dir)
    rows = _with_verdicts(pool_dir, ACCEPT_CENTO)
    row = next(r for r in rows if r["obj_name"] == "Cento")
    row["obj_name"] = "Guercino"
    _write_sheet(pool_dir, rows)
    with pytest.raises(ValueError, match=f"{row['pool_id']}.*主语和宾语.*{GUERCINO['id']}"):
        _apply(pool_dir, world["gold"], tmp_path / "gold_v1_1", world["windows"])
    assert not (tmp_path / "gold_v1_1").exists()
