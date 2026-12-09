"""cli_goldbuild 各子命令的编排接线测试（不调真实 API：client 注入 Fake）。"""
import json
from pathlib import Path

import pytest

from experiments.expkit import text_windows
from experiments.expkit.goldbuild import cli_goldbuild


def _windows_fixture(tmp_path):
    src = tmp_path / "sources"
    src.mkdir()
    (src / "07_CHP-7.md").write_text("X did.\nl2\n", encoding="utf-8")
    return src


def test_cmd_windows(tmp_path):
    src = _windows_fixture(tmp_path)
    out = tmp_path / "gold" / "windows"
    cli_goldbuild.main(["windows", "--markdown-dir", str(src),
                        "--chapters", "7", "--out", str(out), "--n-segments", "1", "--min-prose-chars", "0"])
    assert (out / "windows-ch7.csv").exists()
    assert json.loads((out / "_meta.json").read_text(encoding="utf-8"))["windows"]["7"]


def test_text_windows_standalone_main(tmp_path):
    src = _windows_fixture(tmp_path)
    out = tmp_path / "standalone_windows"
    text_windows.main(["--markdown-dir", str(src),
                       "--chapters", "7", "--out", str(out), "--n-segments", "1", "--min-prose-chars", "0"])
    assert (out / "windows-ch7.csv").exists()


def test_cmd_build_gold_synth_draft_writes_two_tables(tmp_path):
    from gold_fixture import write_candidates
    windows, cands = write_candidates(tmp_path)
    out = tmp_path / "drafting" / "synth-draft"
    cli_goldbuild.main(["build-gold", "--candidates", str(cands), "--windows", str(windows),
                        "--mode", "synth-draft", "--out", str(out)])
    for name in ("entities.jsonl", "statements.jsonl", "summary.json", "build-meta.json"):
        assert (out / name).exists()
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["mode"] == "synth-draft" and summary["pages"] == 3 and summary["statements"]["kept_both"] == 4
    # 护栏：空跑草稿不是金标，严禁写入含 gold 的目录
    with pytest.raises(SystemExit, match="gold"):
        cli_goldbuild.main(["build-gold", "--candidates", str(cands), "--windows", str(windows),
                            "--mode", "synth-draft", "--out", str(tmp_path / "data" / "gold" / "adjudicated")])


def test_cmd_build_gold_adjudicated_names_pending_pages(tmp_path):
    from gold_fixture import keep_all_records, without, write_candidates, write_records
    windows, cands = write_candidates(tmp_path)
    records = without(keep_all_records(cands), "c7-01:002", "c7-01:e11")
    write_records(tmp_path / "gold", main=records)
    with pytest.raises(SystemExit) as stopped:
        cli_goldbuild.main(["build-gold", "--candidates", str(cands), "--windows", str(windows), "--records", str(tmp_path / "gold"),
                            "--mode", "adjudicated", "--out", str(tmp_path / "gold" / "adjudicated")])
    message = str(stopped.value.code)
    assert "待裁" in message and "c7-01 1 条" in message and "c7-01 1 对" in message
    assert not (tmp_path / "gold" / "adjudicated").exists()


def test_cmd_build_gold_names_a_missing_record_dir(tmp_path):
    """--records 指向不存在的目录：报的是目录不存在，不是「若干条待裁」。"""
    from gold_fixture import write_candidates
    windows, cands = write_candidates(tmp_path)
    with pytest.raises(SystemExit, match="审定记录目录不存在.*no-such-dir"):
        cli_goldbuild.main(["build-gold", "--candidates", str(cands), "--windows", str(windows),
                            "--records", str(tmp_path / "no-such-dir"), "--mode", "adjudicated", "--out", str(tmp_path / "out")])
    assert not (tmp_path / "out").exists()


def test_cmd_build_gold_adjudicated_writes_gold_and_summary(tmp_path):
    from gold_fixture import keep_all_records, write_candidates, write_records
    windows, cands = write_candidates(tmp_path)
    write_records(tmp_path / "gold", main=keep_all_records(cands))
    out = tmp_path / "gold" / "adjudicated"
    cli_goldbuild.main(["build-gold", "--candidates", str(cands), "--windows", str(windows), "--records", str(tmp_path / "gold"),
                        "--mode", "adjudicated", "--out", str(out)])
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert summary["mode"] == "adjudicated" and summary["pages"] == 3 and summary["statements"]["kept_both"] == 4
    assert (out / "entities.jsonl").exists() and (out / "statements.jsonl").exists()
    cli_goldbuild.main(["build-gold", "--candidates", str(cands), "--windows", str(windows), "--records", str(tmp_path / "gold"),
                        "--mode", "adjudicated", "--out", str(out), "--pages", "c7-02"])
    assert json.loads((out / "summary.json").read_text(encoding="utf-8"))["pages"] == 1


def test_cmd_candidates_end_to_end_with_fake_clients(tmp_path, monkeypatch):
    """三个子命令用假客户端走一遍：抽实体 → 抽断言 → 生成候选；缺原始输出的页块被点名。"""
    from candidate_fixture import MENTIONS_B, FakeCandidateClient, _mentions, write_windows
    from experiments.expkit.runtime import llm
    windows = write_windows(tmp_path)
    raw, cands = tmp_path / "raw", tmp_path / "candidates"
    models = tmp_path / "models.json"
    models.write_text(json.dumps({"roles": {}}), encoding="utf-8")
    seen = []

    def client_for_role(models, role):
        seen.append(role)
        good = {("entities", "c7-01"): _mentions(MENTIONS_B)} if role == "annot_b" else None
        return FakeCandidateClient(good=good)

    monkeypatch.setattr(llm, "load_models", lambda p: {})
    monkeypatch.setattr(llm, "client_for_role", client_for_role)
    shared = ["--models", str(models), "--windows", str(windows), "--pages", "c7-01"]
    cli_goldbuild.main(["extract-entities", *shared, "--chapters", "7,15", "--out", str(raw)])
    assert seen == ["annot_a", "annot_b"]
    cli_goldbuild.main(["extract-statements", *shared, "--chapters", "7", "--out", str(raw)])
    for role in ("annot_a", "annot_b"):
        assert (raw / role / "entities/ch7/01.json").exists() and (raw / role / "statements/ch7/01.json").exists()
    with pytest.raises(SystemExit, match="c7-02、c15-01"):
        cli_goldbuild.main(["candidates", "--windows", str(windows), "--raw", str(raw), "--out", str(cands), "--chapters", "7,15"])
    manifest = json.loads((cands / "manifest.json").read_text(encoding="utf-8"))
    assert [p["page"] for p in manifest["pages"]] == ["c7-01"] and (cands / "review-ch7.md").exists()


def test_cmd_export_cas(tmp_path):
    from cassis import load_cas_from_json
    from candidate_fixture import candidates_dir_with_page_one
    out = tmp_path / "cas"
    cli_goldbuild.main(["export-cas", "--candidates", str(candidates_dir_with_page_one(tmp_path)),
                        "--page", "c7-01", "--out", str(out)])
    assert (out / "candidate-typesystem.xml").exists() and (out / "c7-01.cas.json").exists()
    with open(out / "c7-01.cas.json", "rb") as fh:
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
        cli_goldbuild.main(["export-cas", "--candidates", str(cands), "--page", "c7-01", "--out", str(tmp_path / "cas")])
    assert not (tmp_path / "cas" / "c7-01.cas.json").exists()


def test_cli_goldbuild_imports_without_the_cassis_library(monkeypatch):
    """CAS 导出才用得到 dkpro-cassis；没装它时其余子命令照常可用。"""
    import importlib
    import sys
    from experiments.expkit.goldbuild import adjudication
    monkeypatch.setitem(sys.modules, "cassis", None)
    monkeypatch.setitem(sys.modules, "experiments.expkit.goldbuild.adjudication.to_cas", None)
    monkeypatch.delattr(adjudication, "to_cas", raising=False)
    try:
        module = importlib.reload(cli_goldbuild)
        assert callable(module.main) and callable(module.cmd_extract_entities)
        with pytest.raises(ImportError):
            module.cmd_export_cas(type("Args", (), {"candidates": "x", "page": "c7-01", "out": "y"})())
    finally:
        monkeypatch.undo()
        importlib.reload(cli_goldbuild)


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
    cli_goldbuild.main(["extract-entities", *shared])
    cli_goldbuild.main(["extract-statements", *shared])
    seen.clear()
    (raw / "annot_a/statements/ch7/01.json").unlink()
    cli_goldbuild.main(["extract-statements", *shared, "--only", "annot_a"])
    assert seen == ["annot_a"]
    assert (raw / "annot_a/statements/ch7/01.json").exists()
    with pytest.raises(SystemExit):
        cli_goldbuild.main(["extract-statements", *shared, "--only", "annot_b", "annot_a", "annot_b"])


def test_cmd_extract_statements_names_the_pages_it_cannot_do_yet(tmp_path, monkeypatch, capsys):
    """第 1 步还没做时跑抽断言：不调模型，点名哪几页因为哪个角色的实体输出不全或没通过而没有做。"""
    from candidate_fixture import FakeCandidateClient, write_windows
    from experiments.expkit.runtime import llm
    windows, raw = write_windows(tmp_path), tmp_path / "raw"
    models = tmp_path / "models.json"
    models.write_text(json.dumps({"roles": {}}), encoding="utf-8")
    monkeypatch.setattr(llm, "load_models", lambda p: {})
    monkeypatch.setattr(llm, "client_for_role", lambda models, role: FakeCandidateClient())
    cli_goldbuild.main(["extract-statements", "--models", str(models), "--windows", str(windows), "--pages", "c7-01",
                        "--chapters", "7", "--out", str(raw), "--only", "annot_a"])
    out = capsys.readouterr().out
    assert "通过 0、未通过 1" in out and "第 1 步的实体输出不全或未通过，没有做：c7-01（annot_a、annot_b）" in out
    assert not raw.exists()
