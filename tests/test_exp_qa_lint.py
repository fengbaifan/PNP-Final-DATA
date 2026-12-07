"""题集检查：单跳题的答案键要和金标对得上，对不上时点名，不悄悄跳过。

金标是一页、几个实体、几条断言的小目录（页块是人造短文，不是书稿）。
"""
import json
from pathlib import Path

import pytest
from gold_fixture import make_entity, make_page, make_statement, write_custom_gold

from experiments.expkit.qa import qa_lint


def _gold(tmp_path: Path, edges: list[tuple], names: dict[str, str]) -> Path:
    """一份最小金标。`edges` 是（主, 宾, 谓词, polarity），主宾是 `names` 里的键；每条断言的证据是页块里的一句。"""
    page = make_page("c7-01", " ".join([*names.values(), *(f"Fact {i}." for i in range(1, len(edges) + 1))]))
    ids = {key: f"c7-01:e{n}" for n, key in enumerate(names, start=1)}
    entities = [make_entity(page, n, names[key], "person", [names[key]]) for n, key in enumerate(names, start=1)]
    statements = [make_statement(page, n, ids[s], pred, ids[o], f"Fact {n}.", qualifiers={"polarity": pol})
                  for n, (s, o, pred, pol) in enumerate(edges, start=1)]
    return write_custom_gold(tmp_path / "gold", entities, statements)


def _single_question(tmp_path: Path, aliases: list[str], source_statement: str) -> Path:
    path = tmp_path / "qa.jsonl"
    path.write_text(json.dumps({
        "question_id": "q-single-001", "qtype": "single", "question": "书中的祭坛画是谁创作的？",
        "gold_answer": aliases[0], "gold_aliases": aliases, "gold_evidence": [], "qualifiers_expected": [],
        "provenance": {"generator": "single", "kb_refs": [source_statement]},
    }, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


TWO_AUTHORS = [("w1", "g1", "created_by", "affirmed"), ("w1", "g2", "created_by", "affirmed")]
PAINTERS = {"w1": "Altarpiece", "g1": "Guercino", "g2": "Ricciardi"}


def _issues(tmp_path: Path, aliases: list[str], source_statement: str, *, edges=TWO_AUTHORS, names=PAINTERS) -> list[str]:
    report = qa_lint.lint_qa_dataset(
        _single_question(tmp_path, aliases, source_statement), gold_dir=_gold(tmp_path, edges, names))
    return [f"{i['issue']}: {i['detail']}" for i in report["issues"]]


def test_flags_a_single_hop_question_that_rejects_an_answer_the_gold_also_gives(tmp_path):
    """出题器只把一条关系的答案收进别名时，检查要点名另一个同样正确的答案。"""
    issues = _issues(tmp_path, ["Guercino"], "c7-01:001")
    assert len(issues) == 1
    assert issues[0].startswith("single_multi_answer") and "Ricciardi" in issues[0]


def test_accepts_a_single_hop_question_once_every_answer_the_gold_gives_is_in_the_aliases(tmp_path):
    assert _issues(tmp_path, ["Guercino", "Ricciardi"], "c7-01:001") == []


def test_counts_friends_from_both_sides_and_leaves_out_a_denied_relation(tmp_path):
    """朋友是对称关系（查谓词表），记在主语端和宾语端的都算；被否定的一条不算答案。"""
    issues = _issues(tmp_path, ["Bernini", "Ricciardi"], "c7-01:002", edges=[
        ("g2", "g1", "friend_of", "affirmed"),
        ("g1", "g3", "friend_of", "affirmed"),
        ("g1", "g4", "friend_of", "negated"),
    ], names={"g1": "Bernini", "g2": "Ricciardi", "g3": "Guercino", "g4": "Caravaggio"})

    assert len(issues) == 1
    assert issues[0].startswith("single_multi_answer") and "Guercino" in issues[0]
    assert "Caravaggio" not in issues[0]


def test_lint_checks_single_source_questions_against_statement_ids(tmp_path):
    """题记着的出题依据是金标断言的编号：对不上就点名，不悄悄跳过；否则交出的是一份假的“没问题”。"""
    issues = _issues(tmp_path, ["Guercino"], "gr-missing")
    assert len(issues) == 1 and issues[0].startswith("single_source_relation_not_in_gold")
    assert "gr-missing" in issues[0] and "statements.jsonl" in issues[0]
    # 金标里一条能出单跳题的断言都没有时同样要点名，不能因为没有可查的就略过
    issues = _issues(tmp_path, ["Guercino"], "c7-01:001", edges=[("w1", "g1", "painted by", "affirmed")])
    assert len(issues) == 1 and issues[0].startswith("single_source_relation_not_in_gold")


def test_names_a_single_hop_question_asked_on_a_relation_the_book_denies(tmp_path):
    issues = _issues(tmp_path, ["Guercino"], "c7-01:001", edges=[("w1", "g1", "created_by", "negated")])
    assert [i.split(":")[0] for i in issues] == ["single_answer_is_denied"]


def test_lint_refuses_a_missing_gold_directory(tmp_path):
    """给了金标目录就一定要查：目录或文件不在就报错，不能当成“没有可查的”交出一份没有后三类问题的报告。"""
    qa_path = _single_question(tmp_path, ["Guercino"], "c7-01:001")
    with pytest.raises(FileNotFoundError, match="金标目录不存在"):
        qa_lint.lint_qa_dataset(qa_path, gold_dir=tmp_path / "nowhere")
    half = _gold(tmp_path / "half", TWO_AUTHORS, PAINTERS)
    (half / "statements.jsonl").unlink()                   # 只有一张表
    with pytest.raises(FileNotFoundError, match="statements.jsonl"):
        qa_lint.lint_qa_dataset(qa_path, gold_dir=half)
    # 没给金标目录：只查不依赖金标的前三类
    report = qa_lint.lint_qa_dataset(qa_path)
    assert report["total_questions"] == 1 and report["issue_counts"] == {}
