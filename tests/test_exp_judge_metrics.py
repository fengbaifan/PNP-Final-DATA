import pytest

pytest.importorskip("deepeval")

from experiments.scoring import judge_metrics as jm


class ScriptJudge:
    """按序返回预设 JSON 文本的假裁判（走 judges.extract_json 路径）。"""
    def __init__(self, replies):
        self.replies = list(replies); self.prompts = []
        self.model = "fake-judge"
        self.prices = {"in_per_1m": 0.0, "out_per_1m": 0.0}
    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.prompts.append(messages[0]["content"])
        return self.replies.pop(0), {"prompt_tokens": 1, "completion_tokens": 1}


def test_evidence_support_metric():
    j = jm.EvidenceSupportMetric(judge=ScriptJudge(
        ['{"supported": true, "reason": "跨度直接陈述该事实"}']))
    out = j.measure(fact="祭坛画（Altarpiece） created_by 桂尔奇诺（Guercino）",
                    span_text="Guercino painted the altarpiece in 1665.")
    assert out["score"] == 1 and out["supported"] is True
    assert out["metric"] == "evidence_support"


def test_evidence_support_unsupportive_span():
    j = jm.EvidenceSupportMetric(judge=ScriptJudge(
        ['{"supported": false, "reason": "跨度讲的是另一幅画"}']))
    out = j.measure(fact="A created_by B", span_text="unrelated text")
    assert out["score"] == 0


def test_evidence_support_unparseable_span_short_circuits():
    j = jm.EvidenceSupportMetric(judge=ScriptJudge([]))   # 不应被调用
    out = j.measure(fact="A created_by B", span_text=None)
    assert out["score"] == 0 and out["supported"] is False
    assert "不可解析" in out["reason"]


def test_citation_validity_unlocatable_short_circuits():
    calls = []
    j = jm.CitationValidityMetric(judge=ScriptJudge([]),   # 不应被调用
                                  resolver=lambda f, s: None)
    out = j.measure(answer="断言 [1]",
                    citations=[{"n": 1, "source_file": "a.md",
                                "source_span": "L9-9", "text": None}])
    assert out["score"] == 0 and out["locatable"] is False
    assert calls == []


def test_citation_validity_locatable_and_relevant():
    j = jm.CitationValidityMetric(
        judge=ScriptJudge(['{"relevant": true, "reason": "支持该断言"}']),
        resolver=lambda f, s: "支持性原文")
    out = j.measure(answer="断言 [1]",
                    citations=[{"n": 1, "source_file": "a.md",
                                "source_span": "L1-2", "text": None}])
    assert out["score"] == 1 and out["locatable"] is True


def test_citation_validity_no_citations_score_none():
    j = jm.CitationValidityMetric(judge=ScriptJudge([]),
                                  resolver=lambda f, s: "x")
    out = j.measure(answer="无引用断言", citations=[])
    assert out["score"] is None and out["n"] == 0


def test_qualifier_preservation():
    j = jm.QualifierPreservationMetric(judge=ScriptJudge([
        '{"verdicts": [{"qualifier": "time=约1665-1666年", "preserved": true, "reason": "保留"},'
        ' {"qualifier": "scope=据Haskell", "preserved": false, "reason": "丢失"}]}']))
    out = j.measure(answer="约1665-1666年创作",
                    qualifiers=["time=约1665-1666年", "scope=据Haskell"])
    assert out["score"] == 0.5
    assert out["verdicts"][1]["preserved"] is False


def test_qualifier_preservation_no_qualifiers():
    j = jm.QualifierPreservationMetric(judge=ScriptJudge([]))  # 不应被调用
    out = j.measure(answer="任何", qualifiers=[])
    assert out["score"] is None


def test_metric_names_registered():
    assert jm.EvidenceSupportMetric.name == "evidence_support"
    assert jm.CitationValidityMetric.name == "citation_validity"
    assert jm.QualifierPreservationMetric.name == "qualifier_preservation"
