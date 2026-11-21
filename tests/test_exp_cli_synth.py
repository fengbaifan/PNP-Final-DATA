"""cli_synth 四个子命令的编排接线测试（不调真实 API：client 注入 Fake）。"""
import csv
import json
import re

import pytest

from experiments.expkit.synth import cli_synth


class FakeClient:
    """按 audit.md 提示词中的「层级：X」回对应合法 JSON；原文段回抽取 JSON。"""

    AUDIT = {
        "entities": {"type_ok": "ok", "boundary_verdict": "ok", "merge_target": "",
                  "corrected_type": "", "audit_note": ""},
        "statements": {"claim_faithful": "yes", "qualifiers_ok": "na",
                   "span_ok": "ok", "audit_note": ""},
        "relations": {"endpoints_ok": "ok", "predicate_ok": "ok", "direction_ok": "ok",
                  "corrected_direction": "", "qualifiers_ok": "na",
                  "evidence_ok": "ok", "verdict": "accept", "audit_note": ""},
        "decisions": {"identity_ok": "ok", "verdict": "agree", "audit_note": ""},
        "fields": {"value_supported": "yes", "origin_correct": "yes",
                  "audit_note": ""},
    }
    EXTRACT = {"mentions": [{"text": "X", "type": "person", "entity_group": "E1",
                             "span": "L1-L1"}],
               "statements": [{"text": "X did.", "subj": "E1", "obj": "good",
                               "pred": "unmapped", "pred_free": "did good"}]}

    def __init__(self):
        self.n = 0

    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.n += 1
        prompt = messages[0]["content"]
        m = re.search(r"层级：(\S+)", prompt)
        obj = ({"values": self.AUDIT[m.group(1)]} if m else self.EXTRACT)
        return json.dumps(obj, ensure_ascii=False), {"prompt_tokens": 1,
                                                     "completion_tokens": 1}

    def cost_row(self, usage, **kw):
        return {"usd": 0.0, "tokens_in": 1, "tokens_out": 1, "calls": 1, **kw}


def _windows_fixture(tmp_path):
    tables = tmp_path / "tables"; tables.mkdir()
    md = tmp_path / "ch.md"
    md.write_text("l1\nl2\n", encoding="utf-8")
    (tables / "segments.jsonl").write_text(json.dumps(
        {"segment_id": "chp-7:a:l1-2", "source_file": str(md),
         "line_start": 1, "line_end": 2}) + "\n", encoding="utf-8")
    cov = tmp_path / "cov.csv"
    cov.write_text("segment_id,disposition\nchp-7:a:l1-2,reviewed\n", encoding="utf-8")
    return tables, cov


def test_cmd_windows(tmp_path):
    tables, cov = _windows_fixture(tmp_path)
    out = tmp_path / "gold" / "windows"
    cli_synth.main(["windows", "--tables", str(tables), "--coverage", str(cov),
                    "--chapters", "7", "--out", str(out), "--n-segments", "1"])
    assert (out / "windows-ch7.csv").exists()
    assert json.loads((out / "_meta.json").read_text(encoding="utf-8"))["windows"]["7"]


def test_cmd_preannotate(tmp_path, monkeypatch):
    tables, cov = _windows_fixture(tmp_path)
    windows = tmp_path / "windows"
    cli_synth.main(["windows", "--tables", str(tables), "--coverage", str(cov),
                    "--chapters", "7", "--out", str(windows), "--n-segments", "1"])
    audit = tmp_path / "audit"; audit.mkdir()
    for layer in cli_synth.AUDIT_LAYERS:            # 每层 1 行、仅键列
        (audit / f"{layer}.csv").write_text(
            f"id,subject_ku_id\n{layer}-1,units/x\n", encoding="utf-8")
    models = tmp_path / "models.json"
    models.write_text(json.dumps({"roles": {}}), encoding="utf-8")
    fake = FakeClient()
    monkeypatch.setattr("experiments.expkit.runtime.llm.client_for_role",
                        lambda models, role: fake)
    drafts = tmp_path / "drafts"
    cli_synth.main(["preannotate", "--models", str(models),
                    "--audit", str(audit), "--windows", str(windows),
                    "--chapters", "7", "--out", str(drafts)])
    for role in ("draft_a", "draft_b"):
        for layer in cli_synth.AUDIT_LAYERS:
            assert (drafts / role / f"{layer}.csv").exists()
        assert (drafts / role / "windows-ch7" / "mentions.csv").exists()
        assert (drafts / role / "windows-ch7" / "statements.csv").exists()
        assert not (drafts / role / "windows-ch7" / "relations.csv").exists()
        cost = (drafts / role / "cost.jsonl").read_text(encoding="utf-8")
        assert '"system": "synth"' in cost            # 成本行口径
    assert fake.n == 2 * (5 + 1)                      # 2 角色 ×（5 层 1 行 + 1 段）


def test_cmd_derive(tmp_path):
    src = tmp_path / "windows-ch7"; src.mkdir(parents=True)
    (src / "mentions.csv").write_text(
        "segment_id,mention_text,mention_type,entity_group,span\n"
        "s1,X,person,E1,L1-L1\ns1,Y,person,E2,L1-L1\n", encoding="utf-8")
    (src / "statements.csv").write_text(
        "segment_id,text,subj,obj,pred,pred_free,qualifiers,span\n"
        "s1,X knew Y,E1,E2,friend_of,,{},L1-L1\n"
        "s1,X was old,E1,old,unmapped,was old,{},L1-L1\n", encoding="utf-8")
    out = tmp_path / "derived.csv"
    cli_synth.main(["derive", "--dir", str(src), "--out", str(out)])
    rows = list(csv.DictReader(open(out, encoding="utf-8-sig")))
    assert len(rows) == 1 and rows[0]["pred"] == "friend_of"   # 只派生关系主张
    assert (tmp_path / "derive-meta.json").exists()


def test_cmd_diff(tmp_path):
    layers_cfg = tmp_path / "layers.json"
    layers_cfg.write_text(json.dumps({"layers": {
        layer: {"id": "id"} for layer in cli_synth.AUDIT_LAYERS}}), encoding="utf-8")
    drafts = tmp_path / "drafts"
    for role, verdict in (("a", "accept"), ("b", "accept")):
        d = drafts / role; d.mkdir(parents=True)
        for layer in cli_synth.AUDIT_LAYERS:
            (d / f"{layer}.csv").write_text(
                f"id,verdict\n{layer}-1,{verdict}\n", encoding="utf-8")
        w = d / "windows-ch7"; w.mkdir()
        (w / "mentions.csv").write_text(
            "segment_id,mention_text,mention_type,entity_group,span\n"
            "s1,X,person,E1,L1-L1\n", encoding="utf-8")
        (w / "statements.csv").write_text(
            "segment_id,text,subj,obj,pred,pred_free,qualifiers,span\n"
            "s1,X was old,E1,old,unmapped,was old,{},L1-L1\n", encoding="utf-8")
    out = tmp_path / "synth"
    cli_synth.main(["diff", "--drafts", str(drafts), "--roles", "a,b",
                    "--chapters", "7", "--out", str(out),
                    "--layers-config", str(layers_cfg)])
    assert (out / "merged-entities.csv").exists()
    assert (out / "windows-ch7" / "disputes-windows-mentions.csv").exists()


def test_cmd_calibration(tmp_path):
    merged = tmp_path / "merged"
    merged.mkdir()
    (merged / "merged-relations.csv").write_text(
        "relation_id,subject_ku_id,predicate,object_ku_id,verdict,disagree_fields\n"
        "r1,units/a,cites,units/b,accept,\n", encoding="utf-8")
    qa = tmp_path / "qa.jsonl"
    qa.write_text(json.dumps({"question_id": "q1", "qtype": "multi",
                              "question": "Q", "gold_answer": "G"}) + "\n",
                  encoding="utf-8")
    out = tmp_path / "calibration-set.jsonl"
    cli_synth.main(["calibration", "--merged", str(merged), "--qa", str(qa),
                    "--out", str(out)])
    rows = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2                             # evidence 1 + multi-hop 1
    meta = json.loads((tmp_path / "calibration-meta.json").read_text(encoding="utf-8"))
    assert meta["actual"]["evidence_support"] == 1


def test_diff_requires_two_roles(tmp_path):
    with pytest.raises(SystemExit):
        cli_synth.main(["diff", "--drafts", str(tmp_path), "--roles", "a",
                        "--chapters", "7", "--out", str(tmp_path)])


def test_preannotate_concurrency_plumbing(tmp_path, monkeypatch):
    """--concurrency 传到 fill_audit/extract_windows；缺省 5（spec §2.1，
    2026-11-21 用户由 1 改定）。"""
    import experiments.expkit.synth.preannotate as pa
    from experiments.expkit.runtime import llm
    from experiments.expkit.synth import cli_synth
    seen = {}
    monkeypatch.setattr(llm, "load_models", lambda p: {})
    monkeypatch.setattr(llm, "client_for_role", lambda models, role: object())
    monkeypatch.setattr(pa, "fill_audit",
                        lambda src, layer, client, out, retries, concurrency:
                        seen.setdefault("fill", (retries, concurrency)))
    monkeypatch.setattr(pa, "extract_windows",
                        lambda src, client, out, retries, concurrency:
                        seen.setdefault("extract", (retries, concurrency)))
    base = ["preannotate", "--audit", str(tmp_path), "--windows", str(tmp_path),
            "--chapters", "7", "--roles", "draft_b", "--out", str(tmp_path / "o")]
    cli_synth.main(base + ["--concurrency", "4"])
    assert seen == {"fill": (1, 4), "extract": (1, 4)}
    seen.clear()
    cli_synth.main(base)                        # 缺省
    assert seen == {"fill": (1, 5), "extract": (1, 5)}
