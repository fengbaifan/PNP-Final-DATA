"""题集检查：单跳题的答案键要和金标对得上，对不上时点名，不悄悄跳过。"""
import json
from pathlib import Path

from experiments.expkit.qa import qa_lint


def _gold(tmp_path: Path, relations: list[tuple], entities: dict[str, str]) -> Path:
    """一份最小金标：entities.csv 与 relations.csv，列名同派生器写出的四表。"""
    gold = tmp_path / "gold"
    gold.mkdir()
    (gold / "entities.csv").write_text(
        "gold_id,canonical_name,type,aliases_in_window\n"
        + "".join(f"{gid},{name},person,{name}\n" for gid, name in entities.items()),
        encoding="utf-8")
    (gold / "relations.csv").write_text(
        "id,subj,obj,pred,dir,symmetric,polarity\n"
        + "".join(f"{rid},{s},{o},{p},{'<->' if sym else '->'},"
                  f"{'true' if sym else 'false'},{pol}\n"
                  for rid, s, o, p, sym, pol in relations),
        encoding="utf-8")
    return gold


def _single_question(tmp_path: Path, aliases: list[str], source_relation: str) -> Path:
    path = tmp_path / "qa.jsonl"
    path.write_text(json.dumps({
        "question_id": "q-single-001", "qtype": "single", "question": "书中的祭坛画是谁创作的？",
        "gold_answer": aliases[0], "gold_aliases": aliases, "gold_evidence": [], "qualifiers_expected": [],
        "provenance": {"generator": "single", "kb_refs": [source_relation]},
    }, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


TWO_AUTHORS = [("gr1", "w1", "g1", "created_by", False, "affirmed"),
               ("gr2", "w1", "g2", "created_by", False, "affirmed")]
PAINTERS = {"w1": "Altarpiece", "g1": "Guercino", "g2": "Ricciardi"}


def _issues(tmp_path: Path, aliases: list[str], source_relation: str) -> list[str]:
    report = qa_lint.lint_qa_dataset(
        _single_question(tmp_path, aliases, source_relation), gold_dir=_gold(tmp_path, TWO_AUTHORS, PAINTERS))
    return [f"{i['issue']}: {i['detail']}" for i in report["issues"]]


def test_flags_a_single_hop_question_that_rejects_an_answer_the_gold_also_gives(tmp_path):
    """出题器只把一条关系的答案收进别名时，检查要点名另一个同样正确的答案。"""
    issues = _issues(tmp_path, ["Guercino"], "gr1")
    assert len(issues) == 1
    assert issues[0].startswith("single_multi_answer") and "Ricciardi" in issues[0]


def test_accepts_a_single_hop_question_once_every_answer_the_gold_gives_is_in_the_aliases(tmp_path):
    assert _issues(tmp_path, ["Guercino", "Ricciardi"], "gr1") == []


def test_counts_friends_from_both_sides_and_leaves_out_a_denied_relation(tmp_path):
    """朋友是对称关系，记在主语端和宾语端的都算；被否定的一条不算答案。"""
    gold = _gold(tmp_path, [
        ("gr1", "g2", "g1", "friend_of", True, "affirmed"),
        ("gr2", "g1", "g3", "friend_of", True, "affirmed"),
        ("gr3", "g1", "g4", "friend_of", True, "negated"),
    ], {"g1": "Bernini", "g2": "Ricciardi", "g3": "Guercino", "g4": "Caravaggio"})
    report = qa_lint.lint_qa_dataset(
        _single_question(tmp_path, ["Bernini", "Ricciardi"], "gr2"), gold_dir=gold)
    issues = [f"{i['issue']}: {i['detail']}" for i in report["issues"]]

    assert len(issues) == 1
    assert issues[0].startswith("single_multi_answer") and "Guercino" in issues[0]
    assert "Caravaggio" not in issues[0]


def test_names_a_single_hop_question_whose_source_relation_is_not_in_the_gold(tmp_path):
    """题集与金标对不上时点名，不悄悄跳过：否则检查交出的是一份假的“没问题”。"""
    issues = _issues(tmp_path, ["Guercino"], "gr-missing")
    assert len(issues) == 1 and issues[0].startswith("single_source_relation_not_in_gold")


def test_names_a_single_hop_question_asked_on_a_relation_the_book_denies(tmp_path):
    gold = _gold(tmp_path, [("gr1", "w1", "g1", "created_by", False, "negated")], PAINTERS)
    report = qa_lint.lint_qa_dataset(
        _single_question(tmp_path, ["Guercino"], "gr1"), gold_dir=gold)
    assert [i["issue"] for i in report["issues"]] == ["single_answer_is_denied"]
