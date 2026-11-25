from __future__ import annotations

import csv
import json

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
    # Oneshot 的 e1/e2 已覆盖 (Guercino, Rome)，Twostage 虽然也用同 ID e1/e2 但指向未覆盖对 (Guercino, Cento)
    (gold_v1 / "entity_matches.csv").write_text(
        "system,run_id,gold_id,sys_id,match_type,tier,confirmed,reason\n"
        "Oneshot,r1,g1,e1,exact,tier1_exact,true,init\n"
        "Oneshot,r1,g2,e2,exact,tier1_exact,true,init\n"
        "Twostage,r1,g1,e1,exact,tier1_exact,true,init\n",
        encoding="utf-8-sig",
    )
    run_os = tmp_path / "runs" / "Oneshot" / "r1"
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
        {"Oneshot": run_os, "Twostage": run_ts},
        gold_dir=gold_v1, windows_dir=None, out_dir=pool_dir,
    )
    # Twostage 的 (e1, e2) 不会被 Oneshot 的同名 ID 误判为已覆盖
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
