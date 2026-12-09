"""cli_synth 各子命令的编排接线测试（不调真实 API：client 注入 Fake）。"""
import csv
import json
import re
from pathlib import Path

import pytest

from experiments.expkit.synth import cli_synth


class FakeClient:
    """按 audit.md 提示词中的「层级：X」回对应合法 JSON（只用于 E2 审计表预裁决）。"""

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

    def __init__(self):
        self.n = 0

    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.n += 1
        prompt = messages[0]["content"]
        m = re.search(r"层级：(\S+)", prompt)
        obj = {"values": self.AUDIT[m.group(1)]}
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


def test_cmd_preannotate(tmp_path, monkeypatch):
    """preannotate 子命令：两个模型各出一遍审计表预裁决草稿（E2 轨道）。"""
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
    for role in ("annot_a", "annot_b"):
        for layer in _layer_names():
            assert (drafts / role / f"{layer}.csv").exists()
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
    for role in ("annot_a", "annot_b"):
        assert sorted(p.stem for p in (tmp_path / "drafts" / role).glob("*.csv")) == ["entities", "relations"]


def test_cmd_diff(tmp_path):
    """diff 子命令：逐层比对两份审计预裁决草稿，写出一致项与分歧队列。"""
    layers_cfg = tmp_path / "layers.json"
    layers_cfg.write_text(json.dumps({"layers": {
        layer: {"id": "id"} for layer in _layer_names()}}), encoding="utf-8")
    drafts = tmp_path / "drafts"
    for role, verdict in (("a", "accept"), ("b", "accept")):
        d = drafts / role; d.mkdir(parents=True)
        for layer in _layer_names():
            (d / f"{layer}.csv").write_text(
                f"id,verdict\n{layer}-1,{verdict}\n", encoding="utf-8")
    out = tmp_path / "synth"
    cli_synth.main(["diff", "--drafts", str(drafts), "--roles", "a,b",
                    "--out", str(out), "--layers-config", str(layers_cfg)])
    assert sorted(p.name for p in out.glob("merged-*.csv")) == sorted(f"merged-{layer}.csv" for layer in _layer_names())
    assert not (out / "windows-ch7").exists()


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

    cli_synth.main(["diff", "--drafts", str(drafts), "--roles", "a,b",
                    "--out", str(out), "--layers-config", str(spec)])

    assert sorted(p.name for p in out.glob("merged-*.csv")) == ["merged-fields.csv", "merged-statements.csv"]


def test_cmd_calibration(tmp_path):
    """事实保留一档读 --gold 指的空跑草稿金标，证据支持一档读 E2 的一致项，多跳一档读问答集。"""
    from collections import Counter

    from gold_fixture import make_entity, make_page, make_statement, write_custom_gold

    merged = tmp_path / "merged"
    merged.mkdir()
    (merged / "merged-relations.csv").write_text(
        "relation_id,subject_ku_id,predicate,object_ku_id,verdict,disagree_fields\n"
        "r1,units/a,cites,units/b,accept,\n", encoding="utf-8")
    qa = tmp_path / "qa.jsonl"
    qa.write_text(json.dumps({"question_id": "q1", "qtype": "multi",
                              "question": "Q", "gold_answer": "G"}) + "\n",
                  encoding="utf-8")
    page = make_page("c7-01", "Guercino worked in Rome.")
    guercino = make_entity(page, 1, "Guercino", "person", ["Guercino"])
    rome = make_entity(page, 2, "Rome", "place", ["Rome"])
    gold = write_custom_gold(tmp_path / "synth-draft", [guercino, rome], [
        make_statement(page, 1, guercino["id"], "active_at", rome["id"], "Guercino worked in Rome")])
    out = tmp_path / "calibration-set.jsonl"
    cli_synth.main(["calibration", "--merged", str(merged), "--qa", str(qa),
                    "--out", str(out), "--gold", str(gold)])
    rows = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert Counter(r["metric_type"] for r in rows) == {
        "fact_retention": 1, "evidence_support": 1, "multi_hop_correctness": 1}
    assert rows[0]["payload"]["statement"]["evidence"]["quote"] == "Guercino worked in Rome"
    meta = json.loads((tmp_path / "calibration-meta.json").read_text(encoding="utf-8"))
    assert meta["actual"]["evidence_support"] == 1 and meta["actual"]["qualifier_preservation"] == 0


def test_cmd_calibration_defaults_to_the_dry_run_gold(tmp_path, monkeypatch):
    """不带 --gold 时读缺省的空跑草稿金标目录。"""
    from experiments.expkit.gold import DEFAULT_GOLD_BY_VERSION

    seen = {}

    def fake(merged_dir, qa, out, quotas=None, resolver=None, *, qa_answers=None, gold_dir=None):
        seen["gold_dir"] = gold_dir
        return Path(out)

    monkeypatch.setattr(cli_synth.calibration_set, "build_calibration_set", fake)
    (tmp_path / "calibration-meta.json").write_text(json.dumps({"requested": {}, "actual": {}}), encoding="utf-8")
    cli_synth.main(["calibration", "--merged", str(tmp_path), "--qa", str(tmp_path / "qa.jsonl"),
                    "--out", str(tmp_path / "calibration-set.jsonl")])
    assert seen["gold_dir"] == DEFAULT_GOLD_BY_VERSION["synth-draft"]


def test_diff_requires_two_roles(tmp_path):
    with pytest.raises(SystemExit):
        cli_synth.main(["diff", "--drafts", str(tmp_path), "--roles", "a", "--out", str(tmp_path)])


def test_preannotate_concurrency_plumbing(tmp_path, monkeypatch):
    """preannotate（审计表预裁决）把 --concurrency 传到 fill_audit；缺省 5。"""
    import experiments.expkit.audit.preannotate as audit_pa
    from experiments.expkit.runtime import llm
    seen = {}
    monkeypatch.setattr(llm, "load_models", lambda p: {})
    monkeypatch.setattr(llm, "client_for_role", lambda models, role: object())
    monkeypatch.setattr(audit_pa, "fill_audit",
                        lambda src, layer, client, out, retries, concurrency:
                        seen.setdefault("fill", (retries, concurrency)))
    base = ["preannotate", "--audit", str(tmp_path),
            "--roles", "annot_b", "--out", str(tmp_path / "o")]
    cli_synth.main(base + ["--concurrency", "4"])
    assert seen == {"fill": (1, 4)}
    seen.clear()
    cli_synth.main(base)                         # 缺省
    assert seen == {"fill": (1, 5)}


def test_cmd_build_gold_synth_draft_writes_two_tables(tmp_path):
    from gold_fixture import write_candidates
    windows, cands = write_candidates(tmp_path)
    out = tmp_path / "drafting" / "synth-draft"
    cli_synth.main(["build-gold", "--candidates", str(cands), "--windows", str(windows),
                    "--mode", "synth-draft", "--out", str(out)])
    for name in ("entities.jsonl", "statements.jsonl", "summary.json", "build-meta.json"):
        assert (out / name).exists()
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["mode"] == "synth-draft" and summary["pages"] == 3 and summary["statements"]["kept_both"] == 4
    # 护栏：空跑草稿不是金标，严禁写入含 gold 的目录
    with pytest.raises(SystemExit, match="gold"):
        cli_synth.main(["build-gold", "--candidates", str(cands), "--windows", str(windows),
                        "--mode", "synth-draft", "--out", str(tmp_path / "data" / "gold" / "adjudicated")])


def test_cmd_build_gold_adjudicated_names_pending_pages(tmp_path):
    from gold_fixture import keep_all_records, without, write_candidates, write_records
    windows, cands = write_candidates(tmp_path)
    records = without(keep_all_records(cands), "c7-01:002", "c7-01:e11")
    write_records(tmp_path / "gold", main=records)
    with pytest.raises(SystemExit) as stopped:
        cli_synth.main(["build-gold", "--candidates", str(cands), "--windows", str(windows), "--records", str(tmp_path / "gold"),
                        "--mode", "adjudicated", "--out", str(tmp_path / "gold" / "adjudicated")])
    message = str(stopped.value.code)
    assert "待裁" in message and "c7-01 1 条" in message and "c7-01 1 对" in message
    assert not (tmp_path / "gold" / "adjudicated").exists()


def test_cmd_build_gold_names_a_missing_record_dir(tmp_path):
    """--records 指向不存在的目录：报的是目录不存在，不是「若干条待裁」。"""
    from gold_fixture import write_candidates
    windows, cands = write_candidates(tmp_path)
    with pytest.raises(SystemExit, match="审定记录目录不存在.*no-such-dir"):
        cli_synth.main(["build-gold", "--candidates", str(cands), "--windows", str(windows),
                        "--records", str(tmp_path / "no-such-dir"), "--mode", "adjudicated", "--out", str(tmp_path / "out")])
    assert not (tmp_path / "out").exists()


def test_cmd_build_gold_adjudicated_writes_gold_and_summary(tmp_path):
    from gold_fixture import keep_all_records, write_candidates, write_records
    windows, cands = write_candidates(tmp_path)
    write_records(tmp_path / "gold", main=keep_all_records(cands))
    out = tmp_path / "gold" / "adjudicated"
    cli_synth.main(["build-gold", "--candidates", str(cands), "--windows", str(windows), "--records", str(tmp_path / "gold"),
                    "--mode", "adjudicated", "--out", str(out)])
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["mode"] == "adjudicated" and summary["pages"] == 3 and summary["statements"]["kept_both"] == 4
    assert (out / "entities.jsonl").exists() and (out / "statements.jsonl").exists()
    cli_synth.main(["build-gold", "--candidates", str(cands), "--windows", str(windows), "--records", str(tmp_path / "gold"),
                    "--mode", "adjudicated", "--out", str(out), "--pages", "c7-02"])
    assert json.loads((out / "summary.json").read_text(encoding="utf-8"))["pages"] == 1


def test_cmd_candidates_end_to_end_with_fake_clients(tmp_path, monkeypatch):
    """新增的三个子命令用假客户端走一遍：抽实体 → 抽断言 → 生成候选；缺原始输出的页块被点名。"""
    from candidate_fixture import MENTIONS_B, FakeCandidateClient, _mentions, write_windows
    from experiments.expkit.runtime import llm
    windows = write_windows(tmp_path)
    raw, cands = tmp_path / "raw", tmp_path / "candidates"
    models = tmp_path / "models.json"
    models.write_text(json.dumps({"roles": {}}), encoding="utf-8")
    seen = []

    def client_for_role(models, role):
        seen.append(role)
        good = {("entities", "c7-01"): _mentions(MENTIONS_B)} if role == "annot_b" else None   # 两个角色的实体输出要不同
        return FakeCandidateClient(good=good)

    monkeypatch.setattr(llm, "load_models", lambda p: {})
    monkeypatch.setattr(llm, "client_for_role", client_for_role)
    shared = ["--models", str(models), "--windows", str(windows), "--pages", "c7-01"]
    cli_synth.main(["extract-entities", *shared, "--chapters", "7,15", "--out", str(raw)])
    assert seen == ["annot_a", "annot_b"]
    cli_synth.main(["extract-statements", *shared, "--chapters", "7", "--out", str(raw)])
    for role in ("annot_a", "annot_b"):
        assert (raw / role / "entities/ch7/01.json").exists() and (raw / role / "statements/ch7/01.json").exists()
    with pytest.raises(SystemExit, match="c7-02、c15-01"):
        cli_synth.main(["candidates", "--windows", str(windows), "--raw", str(raw), "--out", str(cands), "--chapters", "7,15"])
    manifest = json.loads((cands / "manifest.json").read_text(encoding="utf-8"))
    assert [p["page"] for p in manifest["pages"]] == ["c7-01"] and (cands / "review-ch7.md").exists()


def test_cmd_export_cas(tmp_path):
    from cassis import load_cas_from_json
    from candidate_fixture import candidates_dir_with_page_one
    out = tmp_path / "cas"
    cli_synth.main(["export-cas", "--candidates", str(candidates_dir_with_page_one(tmp_path)),
                    "--page", "c7-01", "--out", str(out)])
    assert (out / "candidate-typesystem.xml").exists() and (out / "c7-01.cas.json").exists()
    with open(out / "c7-01.cas.json", "rb") as fh:                      # 同章的合并建议一并导出，审定时逐条回答
        exported = load_cas_from_json(fh)
    assert sorted(s.first for s in exported.select("custom.MergeSuggestion")) == ["c7-01:e4", "c7-01:e5"]


def test_cmd_export_cas_names_a_merge_suggestion_pointing_outside_the_entity_list(tmp_path):
    """实体清单被改动过（少了一行），合并建议指向清单里没有的实体：命令报错点名，不是一处 KeyError 的调用栈。"""
    from gold_fixture import write_candidates
    _, cands = write_candidates(tmp_path)
    path = cands / "entities.jsonl"
    path.write_text("".join(line + "\n" for line in path.read_text(encoding="utf-8").splitlines()
                            if '"id": "c7-01:e11"' not in line), encoding="utf-8")
    with pytest.raises(SystemExit, match="c7-01:e4.*c7-01:e11"):
        cli_synth.main(["export-cas", "--candidates", str(cands), "--page", "c7-01", "--out", str(tmp_path / "cas")])
    assert not (tmp_path / "cas" / "c7-01.cas.json").exists()


def test_cli_synth_imports_without_the_cassis_library(monkeypatch):
    """CAS 导出才用得到 dkpro-cassis；没装它时其余子命令照常可用。"""
    import importlib
    import sys
    from experiments.expkit.synth import candidates
    monkeypatch.setitem(sys.modules, "cassis", None)
    monkeypatch.setitem(sys.modules, "experiments.expkit.synth.candidates.cas", None)
    monkeypatch.delattr(candidates, "cas", raising=False)          # 不然 from … import cas 会直接拿到旧对象
    try:
        module = importlib.reload(cli_synth)
        assert callable(module.main) and callable(module.cmd_extract_entities)
        with pytest.raises(ImportError):
            module.cmd_export_cas(type("Args", (), {"candidates": "x", "page": "c7-01", "out": "y"})())
    finally:
        monkeypatch.undo()
        importlib.reload(cli_synth)


def test_cmd_only_reruns_one_role_but_uses_both_roles_entity_outputs(tmp_path, monkeypatch):
    """--only 指定这次只跑哪些角色；实体清单仍按 --roles 的两个角色来建。"""
    from candidate_fixture import FakeCandidateClient, write_windows
    from experiments.expkit.runtime import llm
    windows, raw = write_windows(tmp_path), tmp_path / "raw"
    models = tmp_path / "models.json"
    models.write_text(json.dumps({"roles": {}}), encoding="utf-8")
    seen = []
    monkeypatch.setattr(llm, "load_models", lambda p: {})
    monkeypatch.setattr(llm, "client_for_role", lambda models, role: seen.append(role) or FakeCandidateClient())
    shared = ["--models", str(models), "--windows", str(windows), "--pages", "c7-01", "--chapters", "7", "--out", str(raw)]
    cli_synth.main(["extract-entities", *shared])
    cli_synth.main(["extract-statements", *shared])
    seen.clear()
    (raw / "annot_a/statements/ch7/01.json").unlink()
    cli_synth.main(["extract-statements", *shared, "--only", "annot_a"])
    assert seen == ["annot_a"]
    assert (raw / "annot_a/statements/ch7/01.json").exists()
    with pytest.raises(SystemExit):
        cli_synth.main(["extract-statements", *shared, "--only", "annot_b", "annot_a", "annot_b"])


def test_cmd_extract_statements_names_the_pages_it_cannot_do_yet(tmp_path, monkeypatch, capsys):
    """第 1 步还没做时跑抽断言：不调模型，点名哪几页因为哪个角色的实体输出不全或没通过而没有做。"""
    from candidate_fixture import FakeCandidateClient, write_windows
    from experiments.expkit.runtime import llm
    windows, raw = write_windows(tmp_path), tmp_path / "raw"
    models = tmp_path / "models.json"
    models.write_text(json.dumps({"roles": {}}), encoding="utf-8")
    monkeypatch.setattr(llm, "load_models", lambda p: {})
    monkeypatch.setattr(llm, "client_for_role", lambda models, role: FakeCandidateClient())
    cli_synth.main(["extract-statements", "--models", str(models), "--windows", str(windows), "--pages", "c7-01",
                    "--chapters", "7", "--out", str(raw), "--only", "annot_a"])
    out = capsys.readouterr().out
    assert "通过 0、未通过 1" in out and "第 1 步的实体输出不全或未通过，没有做：c7-01（annot_a、annot_b）" in out
    assert not raw.exists()
