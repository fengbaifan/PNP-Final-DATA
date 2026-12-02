"""cli_synth 各子命令的编排接线测试（不调真实 API：client 注入 Fake）。"""
import csv
import json
import re
from pathlib import Path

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


def _layer_names() -> list[str]:
    """审计有哪些层，以 configs/layers.json 的层规格为准。"""
    return list(json.loads(Path(cli_synth.DEFAULT_LAYERS).read_text(encoding="utf-8"))["layers"])


def _windows_fixture(tmp_path):
    src = tmp_path / "sources"
    src.mkdir()
    (src / "07_CHP-7.md").write_text("X did.\nl2\n", encoding="utf-8")
    return src


def test_cmd_windows(tmp_path):
    src = _windows_fixture(tmp_path)
    out = tmp_path / "gold" / "windows"
    cli_synth.main(["windows", "--markdown-dir", str(src),
                    "--chapters", "7", "--out", str(out), "--n-segments", "1", "--min-prose-chars", "0"])
    assert (out / "windows-ch7.csv").exists()
    assert json.loads((out / "_meta.json").read_text(encoding="utf-8"))["windows"]["7"]


def test_cmd_extract(tmp_path, monkeypatch):
    """extract 子命令：只做窗口穷尽抽取（金标推进），不碰审计表。"""
    src = _windows_fixture(tmp_path)
    windows = tmp_path / "windows"
    cli_synth.main(["windows", "--markdown-dir", str(src),
                    "--chapters", "7", "--out", str(windows), "--n-segments", "1", "--min-prose-chars", "0"])
    models = tmp_path / "models.json"
    models.write_text(json.dumps({"roles": {}}), encoding="utf-8")
    fake = FakeClient()
    monkeypatch.setattr("experiments.expkit.runtime.llm.client_for_role",
                        lambda models, role: fake)
    drafts = tmp_path / "drafts"
    cli_synth.main(["extract", "--models", str(models), "--windows", str(windows),
                    "--chapters", "7", "--out", str(drafts)])
    for role in ("draft_a", "draft_b"):
        assert (drafts / role / "windows-ch7" / "mentions.csv").exists()
        assert (drafts / role / "windows-ch7" / "statements.csv").exists()
        assert not (drafts / role / "windows-ch7" / "relations.csv").exists()
        cost = (drafts / role / "windows-ch7" / "cost.jsonl").read_text(encoding="utf-8")
        assert '"system": "synth"' in cost            # 成本行口径
        for layer in _layer_names():                    # 审计层不产出
            assert not (drafts / role / f"{layer}.csv").exists()
    assert fake.n == 2 * 1                            # 2 角色 × 1 段


def test_cmd_preannotate(tmp_path, monkeypatch):
    """preannotate 子命令（收窄后）：只做审计表预裁决（E2 轨道），不碰窗口。"""
    audit = tmp_path / "audit"; audit.mkdir()
    for layer in _layer_names():                    # 每层 1 行、仅键列
        (audit / f"{layer}.csv").write_text(
            f"id,subject_ku_id\n{layer}-1,units/x\n", encoding="utf-8")
    models = tmp_path / "models.json"
    models.write_text(json.dumps({"roles": {}}), encoding="utf-8")
    fake = FakeClient()
    monkeypatch.setattr("experiments.expkit.runtime.llm.client_for_role",
                        lambda models, role: fake)
    drafts = tmp_path / "drafts"
    cli_synth.main(["preannotate", "--models", str(models),
                    "--audit", str(audit), "--out", str(drafts)])
    for role in ("draft_a", "draft_b"):
        for layer in _layer_names():
            assert (drafts / role / f"{layer}.csv").exists()
        assert not (drafts / role / "windows-ch7").exists()   # 窗口抽取不产出
        cost = (drafts / role / "cost.jsonl").read_text(encoding="utf-8")
        assert '"system": "synth"' in cost            # 成本行口径
    assert fake.n == 2 * 5                            # 2 角色 × 5 层各 1 行


def test_preannotate_walks_the_layers_of_the_layer_spec(tmp_path, monkeypatch):
    """审计有哪些层以层规格为准：规格里只有两层，就只预裁决这两层。"""
    keep = ("entities", "relations")
    audit = tmp_path / "audit"
    audit.mkdir()
    for layer in keep:
        (audit / f"{layer}.csv").write_text(f"id,subject_ku_id\n{layer}-1,units/x\n", encoding="utf-8")
    spec = tmp_path / "layers.json"
    spec.write_text(json.dumps({"layers": {layer: {"id": "id"} for layer in keep}}), encoding="utf-8")
    models = tmp_path / "models.json"
    models.write_text(json.dumps({"roles": {}}), encoding="utf-8")
    fake = FakeClient()
    monkeypatch.setattr("experiments.expkit.runtime.llm.client_for_role",
                        lambda models, role: fake)

    cli_synth.main(["preannotate", "--models", str(models), "--audit", str(audit),
                    "--out", str(tmp_path / "drafts"), "--layers-config", str(spec)])

    assert fake.n == 2 * len(keep)
    for role in ("draft_a", "draft_b"):
        assert sorted(p.stem for p in (tmp_path / "drafts" / role).glob("*.csv")) == ["entities", "relations"]


def test_cmd_diff(tmp_path):
    layers_cfg = tmp_path / "layers.json"
    layers_cfg.write_text(json.dumps({"layers": {
        layer: {"id": "id"} for layer in _layer_names()}}), encoding="utf-8")
    drafts = tmp_path / "drafts"
    for role, verdict in (("a", "accept"), ("b", "accept")):
        d = drafts / role; d.mkdir(parents=True)
        for layer in _layer_names():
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


def test_diff_walks_the_layers_of_the_layer_spec(tmp_path):
    """审计比对按层规格走：规格里没有的层不比，也不会因为草稿目录里缺它的表而报错。"""
    keep = ("statements", "fields")
    spec = tmp_path / "layers.json"
    spec.write_text(json.dumps({"layers": {layer: {"id": "id"} for layer in keep}}), encoding="utf-8")
    drafts = tmp_path / "drafts"
    for role, verdict in (("a", "accept"), ("b", "accept")):
        d = drafts / role
        d.mkdir(parents=True)
        for layer in keep:
            (d / f"{layer}.csv").write_text(f"id,verdict\n{layer}-1,{verdict}\n", encoding="utf-8")
    out = tmp_path / "synth"

    cli_synth.main(["diff", "--drafts", str(drafts), "--roles", "a,b", "--chapters", "7",
                    "--out", str(out), "--layers-config", str(spec), "--only", "audit"])

    assert sorted(p.name for p in out.glob("merged-*.csv")) == ["merged-fields.csv", "merged-statements.csv"]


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


def test_extract_concurrency_plumbing(tmp_path, monkeypatch):
    """extract 子命令把 --concurrency 传到 extract_windows；缺省 5。"""
    import experiments.expkit.audit.preannotate as audit_pa
    import experiments.expkit.synth.preannotate as pa
    from experiments.expkit.runtime import llm
    seen = {}
    monkeypatch.setattr(llm, "load_models", lambda p: {})
    monkeypatch.setattr(llm, "client_for_role", lambda models, role: object())
    monkeypatch.setattr(audit_pa, "fill_audit",
                        lambda *a, **k: seen.setdefault("fill", k))
    monkeypatch.setattr(pa, "extract_windows",
                        lambda src, client, out, retries, concurrency:
                        seen.setdefault("extract", (retries, concurrency)))
    from experiments.expkit.synth import cli_synth
    base = ["extract", "--windows", str(tmp_path), "--chapters", "7",
            "--roles", "draft_b", "--out", str(tmp_path / "o")]
    cli_synth.main(base + ["--concurrency", "4"])
    assert seen == {"extract": (1, 4)}           # fill_audit 不被调
    seen.clear()
    cli_synth.main(base)                         # 缺省
    assert seen == {"extract": (1, 5)}


def test_preannotate_concurrency_plumbing(tmp_path, monkeypatch):
    """preannotate（审计表预裁决）把 --concurrency 传到 fill_audit；缺省 5。"""
    import experiments.expkit.audit.preannotate as audit_pa
    import experiments.expkit.synth.preannotate as pa
    from experiments.expkit.runtime import llm
    seen = {}
    monkeypatch.setattr(llm, "load_models", lambda p: {})
    monkeypatch.setattr(llm, "client_for_role", lambda models, role: object())
    monkeypatch.setattr(audit_pa, "fill_audit",
                        lambda src, layer, client, out, retries, concurrency:
                        seen.setdefault("fill", (retries, concurrency)))
    monkeypatch.setattr(pa, "extract_windows",
                        lambda *a, **k: seen.setdefault("extract", k))
    from experiments.expkit.synth import cli_synth
    base = ["preannotate", "--audit", str(tmp_path),
            "--roles", "draft_b", "--out", str(tmp_path / "o")]
    cli_synth.main(base + ["--concurrency", "4"])
    assert seen == {"fill": (1, 4)}              # extract_windows 不被调
    seen.clear()
    cli_synth.main(base)                         # 缺省
    assert seen == {"fill": (1, 5)}


def test_diff_only_windows_skips_audit(tmp_path):
    """diff --only windows 只比对窗口抽取（金标推进先行，审计五层后补）。"""
    drafts = tmp_path / "drafts"
    for role in ("a", "b"):
        w = drafts / role / "windows-ch7"; w.mkdir(parents=True)
        (w / "mentions.csv").write_text(
            "segment_id,mention_text,mention_type,entity_group,span\n"
            "s1,X,person,E1,L1-L1\n", encoding="utf-8")
        (w / "statements.csv").write_text(
            "segment_id,text,subj,obj,pred,pred_free,qualifiers,span\n"
            "s1,X was old,E1,old,unmapped,was old,{},L1-L1\n", encoding="utf-8")
    out = tmp_path / "synth"
    cli_synth.main(["diff", "--drafts", str(drafts), "--roles", "a,b",
                    "--chapters", "7", "--out", str(out), "--only", "windows"])
    assert (out / "windows-ch7" / "disputes-windows-mentions.csv").exists()
    assert not (out / "merged-entities.csv").exists()   # 审计层未比


def test_cmd_build_gold_synth_draft_and_gold_dir_guard(tmp_path):
    synth = tmp_path / "synth" / "windows-ch7"
    synth.mkdir(parents=True)
    (synth / "merged-windows-mentions.csv").write_text(
        "segment_id,mention_text,mention_type,entity_group,start_char,end_char,span,disagree_fields\n"
        "s1,Guercino,person,E1,0,8,L1-L1,\n"
        "s1,Rome,place,E2,12,16,L1-L1,\n",
        encoding="utf-8",
    )
    (synth / "merged-windows-statements.csv").write_text(
        "segment_id,statement_kind,text,subj,obj,pred,pred_free,polarity,modality,attribution,time,role,scope,qualifiers,start_char,end_char,span,disagree_fields\n"
        "s1,relational,Guercino in Rome,E1,E2,active_at,,affirmed,stated,,,,,{},0,16,L1-L1,\n",
        encoding="utf-8",
    )
    # 护栏：synth-draft 严禁写入含 gold 的目录
    with pytest.raises(SystemExit, match="严禁写入 gold"):
        cli_synth.main([
            "build-gold",
            "--synth", str(tmp_path / "synth"),
            "--chapters", "7",
            "--mode", "synth-draft",
            "--out", str(tmp_path / "data" / "gold" / "adjudicated"),
        ])

    out = tmp_path / "drafting" / "adapted-synth-draft"
    cli_synth.main([
        "build-gold",
        "--synth", str(tmp_path / "synth"),
        "--chapters", "7",
        "--mode", "synth-draft",
        "--out", str(out),
    ])
    for fname in ("entities.csv", "mentions.csv", "statements.csv", "relations.csv", "derive-meta.json"):
        assert (out / fname).exists()
    meta = json.loads((out / "derive-meta.json").read_text(encoding="utf-8"))
    assert meta["mode"] == "synth-draft" and meta["entities"] == 2 and meta["relations"] == 1
