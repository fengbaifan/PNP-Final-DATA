from __future__ import annotations

import csv
import json

import pytest

from experiments.expkit.synth import blind_pool
from experiments.runners import common


def test_blind_pool_strips_system_labels_and_merges_v1_1(tmp_path):
    gold_v1 = tmp_path / "gold_v1"
    gold_v1.mkdir()
    (gold_v1 / "entities.csv").write_text("gold_id,name,type\ng1,Guercino,person\ng2,Rome,place\n", encoding="utf-8-sig")
    (gold_v1 / "relations.csv").write_text("id,subj,obj,pred,dir\ngr1,g1,g2,active_at,->\n", encoding="utf-8-sig")
    (gold_v1 / "entity_matches.csv").write_text(
        "gold_id,sys_id,match_type,confirmed,reason\n"
        "g1,b2_e1,exact,true,init\n"
        "g2,b2_e2,exact,true,init\n"
        "g1,s_e1,exact,true,init\n"
        "g2,s_e2,exact,true,init\n",
        encoding="utf-8-sig",
    )

    run_b2 = tmp_path / "runs" / "GraphRAG" / "r1"
    common.write_run_dir(
        run_b2,
        entities=[
            {"entity_id": "b2_e1", "name": "Guercino", "type": ""},
            {"entity_id": "b2_e2", "name": "Rome", "type": ""},
            {"entity_id": "b2_e3", "name": "Cento", "type": ""},
        ],
        relations=[
            {"relation_id": "r_cov", "subject_id": "b2_e1", "object_id": "b2_e2", "predicate": "active_at", "direction": "->", "origin": "framework"},
            {"relation_id": "r_miss", "subject_id": "b2_e1", "object_id": "b2_e3", "predicate": "born_in", "direction": "->", "origin": "framework"},
        ],
        qualifiers=[], evidence=[], cost_rows=[],
    )

    run_s = tmp_path / "runs" / "Ours-Full" / "r1"
    common.write_run_dir(
        run_s,
        entities=[
            {"entity_id": "s_e1", "name": "Guercino", "type": "person"},
            {"entity_id": "s_e3", "name": "Cento", "type": "place"},
            {"entity_id": "s_e4", "name": "Fake Ghost", "type": "person"},
        ],
        relations=[
            {"relation_id": "sr_miss", "subject_id": "s_e1", "object_id": "s_e3", "predicate": "born_in", "direction": "->", "origin": "book"},
            {"relation_id": "sr_bad", "subject_id": "s_e1", "object_id": "s_e4", "predicate": "friend_of", "direction": "->", "origin": "book"},
        ],
        qualifiers=[], evidence=[], cost_rows=[],
    )

    pool_dir = tmp_path / "pool"
    meta = blind_pool.build_blind_pool(
        {"GraphRAG": run_b2, "Ours-Full": run_s},
        gold_dir=gold_v1,
        windows_dir=None,
        out_dir=pool_dir,
    )
    # B2 与 Ours-Full 共同抽出的 (Guercino, born_in, Cento) 自动去重为同一匿名池化项，共 2 条待审
    assert meta["pool_size"] == 2

    sheet_txt = (pool_dir / "blind_pool_sheet.csv").read_text(encoding="utf-8-sig")
    assert "GraphRAG" not in sheet_txt
    assert "Ours-Full" not in sheet_txt
    assert "b2_e1" not in sheet_txt
    assert "sr_miss" not in sheet_txt

    # 模拟人工单盲审定：接受 born_in Cento，拒绝 Fake Ghost
    rows = list(csv.DictReader(open(pool_dir / "blind_pool_sheet.csv", encoding="utf-8-sig")))
    for r in rows:
        r["human_verdict"] = "accept" if r["obj_name"] == "Cento" else "reject"
    with open(pool_dir / "blind_pool_sheet.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=blind_pool.SHEET_HEADER)
        w.writeheader()
        w.writerows(rows)

    gold_v1_1 = tmp_path / "gold_v1_1"
    audit = blind_pool.apply_blind_pool(
        pool_dir / "blind_pool_sheet.csv",
        pool_dir / "pool_key_secret.json",
        gold_v1,
        gold_v1_1,
    )
    assert audit["accepted"] == 1 and audit["rejected"] == 1
    assert audit["rescued_by_system"] == {"GraphRAG": 1, "Ours-Full": 1}
    new_rels = list(csv.DictReader(open(gold_v1_1 / "relations.csv", encoding="utf-8-sig")))
    assert len(new_rels) == 2
    assert json.loads((gold_v1_1 / "blind_pool_audit.json").read_text(encoding="utf-8"))["accepted"] == 1


def test_blind_pool_scoped_matches_prevent_cross_system_suppression(tmp_path):
    gold_v1 = tmp_path / "gold_v1"
    gold_v1.mkdir()
    (gold_v1 / "entities.csv").write_text(
        "gold_id,canonical_name,type,aliases_in_window,segment_ids\n"
        "g1,Guercino,person,Guercino,s1\n"
        "g2,Rome,place,Rome,s1\n",
        encoding="utf-8-sig",
    )
    (gold_v1 / "relations.csv").write_text("id,subj,obj,pred,dir\ngr1,g1,g2,active_at,->\n", encoding="utf-8-sig")
    # Onestep 的 e1/e2 已覆盖 (Guercino, Rome)，Twostage 虽然也用同 ID e1/e2 但指向未覆盖对 (Guercino, Cento)
    (gold_v1 / "entity_matches.csv").write_text(
        "system,run_id,gold_id,sys_id,match_type,tier,confirmed,reason\n"
        "Onestep,r1,g1,e1,exact,tier1_exact,true,init\n"
        "Onestep,r1,g2,e2,exact,tier1_exact,true,init\n"
        "Twostage,r1,g1,e1,exact,tier1_exact,true,init\n",
        encoding="utf-8-sig",
    )
    run_os = tmp_path / "runs" / "Onestep" / "r1"
    common.write_run_dir(
        run_os,
        entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"},
                  {"entity_id": "e2", "name": "Rome", "type": "place"}],
        relations=[{"relation_id": "r1", "subject_id": "e1", "object_id": "e2", "predicate": "active_at", "direction": "->", "origin": "book"}],
        qualifiers=[], evidence=[], cost_rows=[],
    )
    run_ts = tmp_path / "runs" / "Twostage" / "r1"
    common.write_run_dir(
        run_ts,
        entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"},
                  {"entity_id": "e2", "name": "Cento", "type": "place"}],
        relations=[{"relation_id": "r1", "subject_id": "e1", "object_id": "e2", "predicate": "born_in", "direction": "->", "origin": "book"}],
        qualifiers=[], evidence=[], cost_rows=[],
    )
    pool_dir = tmp_path / "pool"
    meta = blind_pool.build_blind_pool(
        {"Onestep": run_os, "Twostage": run_ts},
        gold_dir=gold_v1, windows_dir=None, out_dir=pool_dir,
    )
    # Twostage 的 (e1, e2) 不会被 Onestep 的同名 ID 误判为已覆盖
    assert meta["pool_size"] == 1
    rows = list(csv.DictReader(open(pool_dir / "blind_pool_sheet.csv", encoding="utf-8-sig")))
    rows[0]["human_verdict"] = "accept"
    with open(pool_dir / "blind_pool_sheet.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=blind_pool.SHEET_HEADER)
        w.writeheader()
        w.writerows(rows)
    gold_pooled = tmp_path / "gold_pooled"
    audit = blind_pool.apply_blind_pool(
        pool_dir / "blind_pool_sheet.csv",
        pool_dir / "pool_key_secret.json",
        gold_v1, gold_pooled,
    )
    assert audit["rescued_by_system"] == {"Twostage": 1}
    pooled_matches = list(csv.DictReader(open(gold_pooled / "entity_matches.csv", encoding="utf-8-sig")))
    assert any(m["system"] == "Twostage" and m["run_id"] == "r1" and m["sys_id"] == "e2" for m in pooled_matches)


def test_main_build_reads_each_system_round_without_a_window(tmp_path):
    """命令入口对照用例：不带 --windows 时 blind_pool 自己读各系统首轮的 run 目录，未命中金标的关系进盲审池。"""
    gold = tmp_path / "gold"
    gold.mkdir()
    (gold / "entities.csv").write_text("gold_id,name,type\ng1,Guercino,person\ng2,Rome,place\n", encoding="utf-8-sig")
    (gold / "relations.csv").write_text("id,subj,obj,pred,dir\ngr1,g1,g2,active_at,->\n", encoding="utf-8-sig")
    (gold / "entity_matches.csv").write_text(
        "gold_id,sys_id,match_type,confirmed,reason\ng1,e1,exact,true,init\ng2,e2,exact,true,init\n",
        encoding="utf-8-sig")
    common.write_run_dir(
        tmp_path / "runs" / "Twostage" / "r1",
        entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"},
                  {"entity_id": "e2", "name": "Rome", "type": "place"},
                  {"entity_id": "e3", "name": "Cento", "type": "place"}],
        relations=[{"relation_id": "r1", "subject_id": "e1", "object_id": "e2",
                    "predicate": "active_at", "direction": "->", "origin": "book"},
                   {"relation_id": "r2", "subject_id": "e1", "object_id": "e3",
                    "predicate": "born_in", "direction": "->", "origin": "book"}],
        qualifiers=[], evidence=[], cost_rows=[],
        relation_meta=[{"relation_id": "r2", "undirected": "false", "source_units": "chunk001",
                        "description": "Guercino was born in Cento."}],
    )

    out = tmp_path / "pool"
    blind_pool.main(["build", "--runs", str(tmp_path / "runs"), "--gold", str(gold), "--out", str(out)])

    with open(out / "blind_pool_sheet.csv", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert [(r["subj_name"], r["predicate"], r["obj_name"], r["context_note"]) for r in rows] == [
        ("Guercino", "born_in", "Cento", "Guercino was born in Cento.")]
    secret = json.loads((out / "pool_key_secret.json").read_text(encoding="utf-8"))
    assert secret["items"][rows[0]["pool_id"]]["contributors"] == [
        {"system": "Twostage", "run_dir": str(tmp_path / "runs" / "Twostage" / "r1"),
         "relation_id": "r2", "subject_id": "e1", "object_id": "e3"}]


def test_blind_pool_without_a_window_leaves_out_external_objects(tmp_path):
    """不带窗口目录时，命令说明里的“自动排除 external”同样成立：外部扩展的关系不进盲审池。"""
    gold = tmp_path / "gold"
    gold.mkdir()
    (gold / "entities.csv").write_text("gold_id,name,type\ng1,Guercino,person\n", encoding="utf-8-sig")
    (gold / "relations.csv").write_text("id,subj,obj,pred,dir\n", encoding="utf-8-sig")
    (gold / "entity_matches.csv").write_text(
        "gold_id,sys_id,match_type,confirmed,reason\ng1,e1,exact,true,init\n", encoding="utf-8-sig")
    common.write_run_dir(
        tmp_path / "runs" / "Ours-Full" / "r1",
        entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"},
                  {"entity_id": "e2", "name": "Cento", "type": "place"},
                  {"entity_id": "e3", "name": "Bologna", "type": "place"}],
        relations=[{"relation_id": "r-book", "subject_id": "e1", "object_id": "e2",
                    "predicate": "born_in", "direction": "->", "origin": "book"},
                   {"relation_id": "r-ext", "subject_id": "e1", "object_id": "e3",
                    "predicate": "worked_in", "direction": "->", "origin": "external"}],
        qualifiers=[], evidence=[], cost_rows=[])

    meta = blind_pool.build_blind_pool(
        {"Ours-Full": tmp_path / "runs" / "Ours-Full" / "r1"},
        gold_dir=gold, windows_dir=None, out_dir=tmp_path / "pool")

    assert meta["pool_size"] == 1
    with open(tmp_path / "pool" / "blind_pool_sheet.csv", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert rows[0]["predicate"] == "born_in"


def test_build_stops_when_no_confirmed_pair_reaches_a_system_s_round(tmp_path):
    """匹配命令带 --systems 只重写了 Onestep 的匹配表，Twostage 的配对一条都到不了：此时停下并点名轮次，
    而不是把它已经覆盖的金标关系当成漏抽塞进盲审池。"""
    gold = tmp_path / "gold"
    gold.mkdir()
    (gold / "entities.csv").write_text("gold_id,name,type\ng1,Guercino,person\ng2,Rome,place\n", encoding="utf-8-sig")
    (gold / "relations.csv").write_text("id,subj,obj,pred,dir\ngr1,g1,g2,active_at,->\n", encoding="utf-8-sig")
    (gold / "entity_matches.csv").write_text(
        "system,run_id,gold_id,sys_id,match_type,tier,confirmed,reason\n"
        "Onestep,r1,g1,e1,exact,tier1_exact,true,init\n"
        "Onestep,r1,g2,e2,exact,tier1_exact,true,init\n",
        encoding="utf-8-sig")
    runs = {}
    for system in ("Onestep", "Twostage"):
        runs[system] = tmp_path / "runs" / system / "r1"
        common.write_run_dir(
            runs[system],
            entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"},
                      {"entity_id": "e2", "name": "Rome", "type": "place"}],
            relations=[{"relation_id": "r1", "subject_id": "e1", "object_id": "e2",
                        "predicate": "active_at", "direction": "->", "origin": "book"}],
            qualifiers=[], evidence=[], cost_rows=[])

    with pytest.raises(ValueError, match="Twostage/r1"):
        blind_pool.build_blind_pool(runs, gold, None, tmp_path / "pool")


def test_apply_blind_pool_propagates_new_entity_match_to_unsampled_systems(tmp_path):
    """M16 回归：当某条池化真值仅从 Onestep 抽中并被人工 accept 时，同样抽出了该实体与边的 GraphRAG
    也必须同步获得 G_POOL 新实体配对，避免因未抽中反而白吃 FN。"""
    gold = tmp_path / "gold_v1"
    gold.mkdir()
    (gold / "entities.csv").write_text("gold_id,canonical_name,type\ng1,Guercino,person\n", encoding="utf-8-sig")
    (gold / "relations.csv").write_text("id,subj,obj,pred,dir\n", encoding="utf-8-sig")
    (gold / "entity_matches.csv").write_text(
        "system,run_id,gold_id,sys_id,match_type,tier,confirmed,reason\n"
        "Onestep,r1,g1,os_e1,exact,tier1_exact,true,init\n"
        "GraphRAG,r1,g1,gr_e1,exact,tier1_exact,true,init\n",
        encoding="utf-8-sig",
    )
    run_os = tmp_path / "runs" / "Onestep" / "r1"
    common.write_run_dir(
        run_os,
        entities=[{"entity_id": "os_e1", "name": "Guercino", "type": "person"},
                  {"entity_id": "os_e2", "name": "Cento", "type": "place"}],
        relations=[{"relation_id": "r1", "subject_id": "os_e1", "object_id": "os_e2",
                    "predicate": "born_in", "direction": "->", "origin": "book"}],
        qualifiers=[], evidence=[], cost_rows=[],
    )
    # GraphRAG 也有 Cento 与同一关系，但另有大量噪声边使其在 max_per_system=1 下未被抽进盲审表
    gr_ents = [{"entity_id": "gr_e1", "name": "Guercino", "type": "person"},
               {"entity_id": "gr_e2", "name": "Cento", "type": "place"}]
    gr_rels = [{"relation_id": "gr_true", "subject_id": "gr_e1", "object_id": "gr_e2",
                "predicate": "born in", "direction": "->", "origin": "framework"}]
    for i in range(20):
        nid = f"gr_n{i}"
        gr_ents.append({"entity_id": nid, "name": f"Noise {i}", "type": "person"})
        gr_rels.append({"relation_id": f"gr_r{i}", "subject_id": "gr_e1", "object_id": nid,
                        "predicate": "mentioned with", "direction": "->", "origin": "framework"})
    run_gr = tmp_path / "runs" / "GraphRAG" / "r1"
    common.write_run_dir(run_gr, entities=gr_ents, relations=gr_rels, qualifiers=[], evidence=[], cost_rows=[])

    pool_dir = tmp_path / "pool"
    blind_pool.build_blind_pool(
        {"Onestep": run_os, "GraphRAG": run_gr},
        gold_dir=gold, windows_dir=None, out_dir=pool_dir, max_per_system=1, seed=1,
    )
    rows = list(csv.DictReader(open(pool_dir / "blind_pool_sheet.csv", encoding="utf-8-sig")))
    for r in rows:
        r["human_verdict"] = "accept" if r["obj_name"] == "Cento" else "reject"
    with open(pool_dir / "blind_pool_sheet.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=blind_pool.SHEET_HEADER)
        w.writeheader()
        w.writerows(rows)

    pooled = tmp_path / "gold_pooled"
    audit = blind_pool.apply_blind_pool(
        pool_dir / "blind_pool_sheet.csv",
        pool_dir / "pool_key_secret.json",
        gold, pooled,
    )
    matches = list(csv.DictReader(open(pooled / "entity_matches.csv", encoding="utf-8-sig")))
    assert any(m["system"] == "GraphRAG" and m["sys_id"] == "gr_e2" and m["confirmed"] == "true" for m in matches)
    assert audit["propagated_rescues_by_system"].get("GraphRAG") == 1
