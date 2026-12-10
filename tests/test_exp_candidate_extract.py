import json
import re

import pytest

from candidate_fixture import (
    BAD_MENTIONS, BAD_STATEMENTS, MENTIONS_2, MENTIONS_A, MENTIONS_B, STATEMENTS_A, FakeCandidateClient, _mentions,
    write_raw_outputs, write_windows)
from experiments.expkit.goldbuild.candidates.extract import BatchOptions, extract_entities, extract_statements

PROMPTS = "experiments/configs/prompts/preannotate"


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _entities_for_both_roles(tmp_path):
    """第 1 步在夹具页上给两个角色各写一份实体原始输出（annot_a 用 MENTIONS_A，annot_b 用 MENTIONS_B）。"""
    windows, raw = write_windows(tmp_path), tmp_path / "raw"
    for role, rows in (("annot_a", MENTIONS_A), ("annot_b", MENTIONS_B)):
        client = FakeCandidateClient(good={("entities", "c7-01"): _mentions(rows)})
        extract_entities(windows / "windows-ch7.csv", client, raw / role / "entities/ch7",
                         options=BatchOptions(pages=("c7-01",)))
    return windows, raw


def _windows_with_page(tmp_path, page_text):
    """第 7 章只有一页（c7-01）的窗口表，正文由调用方给。返回窗口目录。"""
    import csv
    windows = tmp_path / "windows"
    windows.mkdir()
    with open(windows / "windows-ch7.csv", "w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["segment_id", "chapter", "source_file", "line_start", "line_end", "text"])
        writer.writeheader()
        writer.writerow({"segment_id": "chp-7:07_CHP-7:l1-2", "chapter": 7, "source_file": "07_CHP-7.md",
                         "line_start": 1, "line_end": 2, "text": page_text})
    return windows


def test_prompts_carry_placeholders_and_key_rules():
    entities = open(f"{PROMPTS}/entities.md", encoding="utf-8").read()
    statements = open(f"{PROMPTS}/statements.md", encoding="utf-8").read()
    assert entities.startswith("任务：列出本页全部实体提及。") and "{TEXT}" in entities and "{TYPES}" in entities
    assert "context" in entities and "g1" in entities and "1–3" in entities and "other" in entities
    assert statements.startswith("任务：列出本页全部断言。")
    assert "{TEXT}" in statements and "{ENTITIES}" in statements and "{PREDS}" in statements
    for token in ("relation", "attribute", "qualifiers", "evidence", "negated"):
        assert token in statements


def test_extract_entities_writes_raw_output_and_cost(tmp_path):
    windows = write_windows(tmp_path)
    fake = FakeCandidateClient()
    out = tmp_path / "raw/annot_a/entities/ch7"
    assert extract_entities(windows / "windows-ch7.csv", fake, out,
                            options=BatchOptions(pages=("c7-01",))) == {
        "done": 1, "failed": 0, "calls": 1, "rejected": 0}
    rec = _read(out / "01.json")
    assert list(rec) == ["page", "segment_id", "accepted", "problems", "usage", "seconds", "rejected"]
    assert rec["rejected"] == []
    assert rec["page"] == "c7-01" and rec["problems"] is None
    assert rec["usage"] == {"prompt_tokens": 1, "completion_tokens": 1} and rec["accepted"]["mentions"][0]["group"] == "g1"
    cost = [json.loads(x) for x in (out / "cost.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(cost) == 1 and cost[0]["system"] == "synth" and cost[0]["stage"] == "extract_entities"
    prompt = fake.seen[0][0]["content"]
    assert "{TEXT}" not in prompt and "person" in prompt and "other" in prompt


def test_extract_entities_retries_with_problems_and_resumes(tmp_path):
    windows = write_windows(tmp_path)
    fake = FakeCandidateClient(replies={("entities", "c7-01"): [BAD_MENTIONS]})
    out = tmp_path / "raw/annot_a/entities/ch7"
    assert extract_entities(windows / "windows-ch7.csv", fake, out,
                            options=BatchOptions(pages=("c7-01",))) == {
        "done": 1, "failed": 0, "calls": 2, "rejected": 0}
    feedback = fake.seen[1][-1]["content"]
    assert "以下问题需修正" in feedback and "mentions.0" in feedback and "未逐字出现" in feedback
    assert extract_entities(windows / "windows-ch7.csv", fake, out,
                            options=BatchOptions(pages=("c7-01",)))["calls"] == 0
    assert fake.n == 2


def test_extract_entities_records_failure_when_retries_are_exhausted(tmp_path):
    windows = write_windows(tmp_path)
    fake = FakeCandidateClient(replies={("entities", "c7-01"): [BAD_MENTIONS] * 3})
    out = tmp_path / "raw/annot_a/entities/ch7"
    assert extract_entities(windows / "windows-ch7.csv", fake, out,
                            options=BatchOptions(validation_retries=2, pages=("c7-01",))) == {
        "done": 0, "failed": 1, "calls": 3, "rejected": 0}
    rec = _read(out / "01.json")
    assert rec["accepted"] is None and rec["problems"]


def test_extract_statements_skips_pages_whose_entity_outputs_are_not_ready(tmp_path):
    """某页第 1 步的实体输出不全或没通过时，这一页的抽断言不做、点名报出，其余页块照常进行；补齐后续跑只做缺的那页。"""
    windows, raw = write_windows(tmp_path), tmp_path / "raw"
    for role, rows in (("annot_a", MENTIONS_A), ("annot_b", MENTIONS_B)):       # 夹具页：两个角色都通过
        extract_entities(windows / "windows-ch7.csv", FakeCandidateClient(good={("entities", "c7-01"): _mentions(rows)}),
                         raw / role / "entities/ch7", options=BatchOptions(pages=("c7-01",)))
    # 第二页：annot_b 没有输出；annot_a 重试用尽仍没通过
    bad = FakeCandidateClient(replies={("entities", "c7-02"): [BAD_MENTIONS] * 3})
    extract_entities(windows / "windows-ch7.csv", bad, raw / "annot_a/entities/ch7",
                     options=BatchOptions(pages=("c7-02",)))
    client, out = FakeCandidateClient(), raw / "annot_a/statements/ch7"
    summary = extract_statements(windows / "windows-ch7.csv", raw, client, out)
    assert summary == {"done": 1, "failed": 1, "calls": 1, "rejected": 0, "blocked": ["c7-02（annot_a、annot_b）"]}
    assert len(client.seen) == 1 and "Rome with Antonio Ruffo" not in client.seen[0][0]["content"]
    assert not (out / "02.json").exists()
    # 第 1 步补齐之后重跑：只做第二页
    for role in ("annot_a", "annot_b"):
        extract_entities(windows / "windows-ch7.csv", FakeCandidateClient(good={("entities", "c7-02"): _mentions(MENTIONS_2)}),
                         raw / role / "entities/ch7", options=BatchOptions(pages=("c7-02",)))
    again = FakeCandidateClient()
    summary = extract_statements(windows / "windows-ch7.csv", raw, again, out)
    assert summary == {"done": 2, "failed": 0, "calls": 1, "rejected": 0, "blocked": []}
    assert "Rome with Antonio Ruffo" in again.seen[0][0]["content"]


def test_an_item_with_a_structural_error_is_rejected_on_its_own(tmp_path):
    """结构校验落在某一条上的问题（这一条的上下文不含提及文字）重试用尽后只拒这一条，其余提及保留。"""
    windows = write_windows(tmp_path)
    broken = _mentions([*MENTIONS_A[:3], ("Rome", "place", "g9", "he went to Paris"), *MENTIONS_A[3:]])
    client = FakeCandidateClient(good={("entities", "c7-01"): broken})
    out = tmp_path / "raw/annot_a/entities/ch7"
    summary = extract_entities(windows / "windows-ch7.csv", client, out,
                               options=BatchOptions(validation_retries=1, pages=("c7-01",)))
    assert summary == {"done": 1, "failed": 0, "calls": 2, "rejected": 1}
    record = _read(out / "01.json")
    assert [m["text"] for m in record["accepted"]["mentions"]] == [m[0] for m in MENTIONS_A]
    assert record["problems"] is None
    assert record["rejected"] == [{"index": 3, "problem": "context: 上下文须包含提及文字",
                                   "mention": {"text": "Rome", "type": "place", "group": "g9", "context": "he went to Paris"}}]


def test_extract_statements_renders_entity_list_and_writes_raw(tmp_path):
    windows, raw = _entities_for_both_roles(tmp_path)
    client = FakeCandidateClient()
    out = raw / "annot_a/statements/ch7"
    assert extract_statements(windows / "windows-ch7.csv", raw, client, out,
                              options=BatchOptions(pages=("c7-01",))) == {
        "done": 1, "failed": 0, "calls": 1, "rejected": 0, "blocked": []}
    prompt = client.seen[0][0]["content"]
    assert "e5 | Pietro Tacca | person | Pietro Tacca" in prompt
    assert "e4 | the King | person | the King（a picture, and the King praised it.）" in prompt
    assert "corresponded_with" in prompt and re.search(r"\{(TEXT|ENTITIES|PREDS)\}", prompt) is None
    rec = _read(out / "01.json")
    assert [s["subject"] for s in rec["accepted"]["statements"]] == ["e5", "e8", "e8", "e1", "e4"]


def test_extract_statements_rejects_id_like_attribute_object_then_succeeds(tmp_path):
    windows, raw = _entities_for_both_roles(tmp_path)
    client = FakeCandidateClient(replies={("statements", "c7-01"): [BAD_STATEMENTS]})
    assert extract_statements(windows / "windows-ch7.csv", raw, client, raw / "annot_a/statements/ch7",
                              options=BatchOptions(pages=("c7-01",))) == {"done": 1, "failed": 0, "calls": 2, "rejected": 0, "blocked": []}
    assert "e18" in client.seen[1][-1]["content"]


def test_statements_are_redone_when_the_entity_list_they_were_built_on_changes(tmp_path):
    """第 1 步重做过之后，第 3 步已有通过的输出也不能复用：它依据的是另一份实体清单。"""
    windows, raw = _entities_for_both_roles(tmp_path)
    out = raw / "annot_a/statements/ch7"
    first = extract_statements(windows / "windows-ch7.csv", raw, FakeCandidateClient(), out,
                               options=BatchOptions(pages=("c7-01",)))
    assert first == {"done": 1, "failed": 0, "calls": 1, "rejected": 0, "blocked": []}
    without_picture = [m for i, m in enumerate(MENTIONS_B) if i != 3]          # 少一处提法，后面的实体编号整体前移
    redo = FakeCandidateClient(good={("entities", "c7-01"): _mentions(without_picture)})
    (raw / "annot_b/entities/ch7/01.json").unlink()                  # 重做第 1 步：先去掉旧的实体输出
    extract_entities(windows / "windows-ch7.csv", redo, raw / "annot_b/entities/ch7",
                     options=BatchOptions(pages=("c7-01",)))
    again = FakeCandidateClient(good={("statements", "c7-01"): {"statements": [
        {"subject": "e4", "predicate": "travelled_to", "object": "e5", "kind": "relation",
         "qualifiers": {}, "evidence": "wished to come to London"}]}})
    summary = extract_statements(windows / "windows-ch7.csv", raw, again, out,
                                 options=BatchOptions(pages=("c7-01",)))
    assert summary == {"done": 1, "failed": 0, "calls": 1, "rejected": 0, "blocked": []}
    assert "e4 | Pietro Tacca | person | Pietro Tacca" in again.seen[0][0]["content"]
    record = json.loads((out / "01.json").read_text(encoding="utf-8"))
    assert record["accepted"]["statements"][0]["subject"] == "e4"


def test_truncated_model_output_is_retried_then_recorded_as_failed(tmp_path):
    """输出被截断时，后半截提及不能被悄悄丢掉：修复后看似合法也不算通过。"""
    from candidate_fixture import TruncatingClient
    windows = write_windows(tmp_path)
    out = tmp_path / "raw/annot_a/entities/ch7"
    truncated = ('{"mentions": [{"text": "Guercino", "type": "person", "group": "g1", "context": "wrote to Guercino in"}, '
                 '{"text": "London", "type": "place", "group": "g2", "context": "come to London, but"}')
    client = TruncatingClient(truncated)
    summary = extract_entities(windows / "windows-ch7.csv", client, out,
                               options=BatchOptions(validation_retries=1, pages=("c7-01",)))
    assert summary == {"done": 0, "failed": 1, "calls": 2, "rejected": 0}
    record = json.loads((out / "01.json").read_text(encoding="utf-8"))
    assert record["accepted"] is None and any("截断" in p for p in record["problems"])


def test_identical_duplicate_mentions_are_collapsed_and_conflicts_are_reported():
    from experiments.expkit.goldbuild.candidates.extract import check_mentions
    from candidate_fixture import PAGE_TEXT
    row = {"text": "Guercino", "type": "person", "group": "g2", "context": "wrote to Guercino in"}
    problems, obj = check_mentions({"mentions": [row, dict(row)]}, PAGE_TEXT)
    assert problems == [] and len(obj["mentions"]) == 1                  # 原样重复：并成一条
    problems, _ = check_mentions({"mentions": [row, dict(row, group="g5")]}, PAGE_TEXT)
    assert problems == ["mentions.1: 提及「Guercino」的同一处出现被列了多次且组号不同（g2、g5）；同一处提及只能归一个实体"]
    problems, obj = check_mentions({"mentions": [row, dict(row, type="term")]}, PAGE_TEXT)
    assert problems == [] and len(obj["mentions"]) == 2                  # 同一处、类型不同：各留一条


def test_statements_that_fail_grounding_are_recorded_not_discarded_with_the_page(tmp_path):
    """重试用尽后，逐条通过的断言保留；没通过的逐条记下原因，不连坐整页，也不悄悄丢掉。"""
    from experiments.expkit.goldbuild.candidates.build import build_candidates
    windows, raw = _entities_for_both_roles(tmp_path)
    good = {"statements": STATEMENTS_A[:2] + [
        {"subject": "e1", "predicate": "saw", "object": "e2", "kind": "relation", "qualifiers": {}, "evidence": "they met in Rome"}]}
    client = FakeCandidateClient(good={("statements", "c7-01"): good})
    summary = extract_statements(windows / "windows-ch7.csv", raw, client, raw / "annot_a/statements/ch7",
                                options=BatchOptions(pages=("c7-01",)))
    assert summary == {"done": 1, "failed": 0, "calls": 3, "rejected": 1, "blocked": []}
    record = json.loads((raw / "annot_a/statements/ch7/01.json").read_text(encoding="utf-8"))
    assert [s["predicate"] for s in record["accepted"]["statements"]] == ["travelled_to", "was a"]
    assert record["rejected"][0]["problem"].endswith("证据引文未逐字出现在页块正文中")
    assert record["rejected"][0]["statement"]["evidence"] == "they met in Rome"
    assert record["problems"] is None
    # 再跑一次不再调用模型；生成候选时这一页照常生成，汇总里记着被拒的条目
    assert extract_statements(windows / "windows-ch7.csv", raw, FakeCandidateClient(), raw / "annot_a/statements/ch7",
                             options=BatchOptions(pages=("c7-01",)))["calls"] == 0
    write_raw_outputs(raw, {("statements", "annot_a"): "keep"})
    build_candidates(windows, raw, tmp_path / "out", (7,), pages=["c7-01"])
    manifest = json.loads((tmp_path / "out/manifest.json").read_text(encoding="utf-8"))
    assert [(x["page"], x["step"], x["role"], x["statement"]["evidence"]) for x in manifest["rejected_items"]] == [
        ("c7-01", "statements", "annot_a", "they met in Rome")]


def test_extract_statements_needs_both_roles_for_the_entity_list(tmp_path):
    windows, raw = _entities_for_both_roles(tmp_path)
    with pytest.raises(ValueError, match="恰好两个角色"):
        extract_statements(windows / "windows-ch7.csv", raw, FakeCandidateClient(),
                           raw / "annot_a/statements/ch7", roles=("annot_a",),
                           options=BatchOptions(pages=("c7-01",)))


def test_citation_authors_in_source_notes_are_not_entities(tmp_path):
    """出处注里交待文献出处的作者不是实体：先让模型删，删不掉就逐条拒掉并记下原因；正文里的同名提法不受影响。"""
    from experiments.expkit.goldbuild.candidates.extract import check_mentions
    problems, kept = check_mentions({"mentions": [
        {"text": "Malvasia", "type": "person", "group": "g1", "context": "Malvasia praised the work"},
        {"text": "Malvasia", "type": "person", "group": "g2", "context": "1 Malvasia, II, p. 261"}]},
        "Malvasia praised the work.\n1 Malvasia, II, p. 261.\n")
    assert problems == ["mentions.1: 「Malvasia」是出处注里交待文献出处的作者或书名，不是实体，删掉这一条"]
    assert len(kept["mentions"]) == 2                      # 校验只报问题，删不删由重试与逐条处置决定

    windows = _windows_with_page(tmp_path, "Pietro Tacca wished to come to London.1\n1 Passeri, p. 28.\n")
    client = FakeCandidateClient(good={("entities", "c7-01"): {"mentions": [
        {"text": "Pietro Tacca", "type": "person", "group": "g1", "context": "Pietro Tacca wished to"},
        {"text": "Passeri", "type": "person", "group": "g2", "context": "1 Passeri, p. 28"}]}})
    out = tmp_path / "raw/annot_a/entities/ch7"
    assert extract_entities(windows / "windows-ch7.csv", client, out,
                            options=BatchOptions(validation_retries=1, pages=("c7-01",))) == {"done": 1, "failed": 0, "calls": 2, "rejected": 1}
    assert "mentions.1: 「Passeri」是出处注" in client.seen[1][-1]["content"]          # 重试时已经告诉模型
    record = _read(out / "01.json")
    assert [m["text"] for m in record["accepted"]["mentions"]] == ["Pietro Tacca"]
    assert record["rejected"][0]["mention"]["text"] == "Passeri" and "出处注" in record["rejected"][0]["problem"]


def test_items_hidden_behind_a_structural_error_are_checked_once_it_is_dropped(tmp_path):
    """结构错误只报出错的那几条，后面的校验这一轮没轮到；去掉它们之后，剩下的条目照样要校验。"""
    windows = _windows_with_page(tmp_path, "Pietro Tacca wished to come to London.1\n1 Passeri, p. 28.\n")
    client = FakeCandidateClient(good={("entities", "c7-01"): {"mentions": [
        {"text": "Pietro Tacca", "type": "person", "group": "g1", "context": "Pietro Tacca wished to"},
        {"text": "London", "type": "place", "group": "g2", "context": "come to London.1"},
        {"text": "Paris", "type": "place", "group": "g3", "context": "he went to France"},
        {"text": "Passeri", "type": "person", "group": "g4", "context": "1 Passeri, p. 28"}]}})
    out = tmp_path / "raw/annot_a/entities/ch7"
    assert extract_entities(windows / "windows-ch7.csv", client, out,
                            options=BatchOptions(validation_retries=1, pages=("c7-01",))) == {"done": 1, "failed": 0, "calls": 2, "rejected": 2}
    record = _read(out / "01.json")
    assert [m["text"] for m in record["accepted"]["mentions"]] == ["Pietro Tacca", "London"]
    assert sorted(x["mention"]["text"] for x in record["rejected"]) == ["Paris", "Passeri"]


def test_negative_retries_is_rejected(tmp_path):
    windows = write_windows(tmp_path)
    with pytest.raises(ValueError, match="retries"):
        extract_entities(windows / "windows-ch7.csv", FakeCandidateClient(), tmp_path / "raw",
                         options=BatchOptions(validation_retries=-1, pages=("c7-01",)))
    assert not (tmp_path / "raw/01.json").exists()
