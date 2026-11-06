import pytest

pytest.importorskip("deepeval")

from pydantic import BaseModel

from experiments.scoring import judges


class FakeChat:
    def __init__(self, replies):
        self.replies = list(replies); self.n = 0
        self.model = "test-judge"
        self.prices = {"in_per_1m": 2.0, "out_per_1m": 8.0}
    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.n += 1
        return self.replies.pop(0), {"prompt_tokens": 10, "completion_tokens": 5}


class Verdict(BaseModel):
    supported: bool
    reason: str


def test_generate_plain_text_passthrough():
    fc = FakeChat(["raw reply"])
    j = judges.JudgeLLM(fc, cost_sink := [])
    assert j.generate("prompt") == "raw reply"
    assert j.get_model_name() == "test-judge"
    assert j.load_model() is fc


def test_generate_schema_parses_and_validates():
    fc = FakeChat(['```json\n{"supported": true, "reason": "跨度直接支持"}\n```'])
    j = judges.JudgeLLM(fc)
    v = j.generate("prompt", schema=Verdict)
    assert isinstance(v, Verdict) and v.supported and "支持" in v.reason


def test_generate_schema_retries_once_with_feedback():
    fc = FakeChat(["不是 JSON", '{"supported": false, "reason": "无关"}'])
    j = judges.JudgeLLM(fc)
    v = j.generate("prompt", schema=Verdict)
    assert v.supported is False and fc.n == 2
    assert "未通过校验" in j._last_prompt   # 第二次提示带错误反馈


def test_generate_schema_two_failures_raise():
    fc = FakeChat(["坏", "还是坏"])
    j = judges.JudgeLLM(fc)
    with pytest.raises(ValueError, match="两次未通过校验"):
        j.generate("prompt", schema=Verdict)


def test_cost_sink_rows():
    import os
    assert os.environ.get("DEEPEVAL_TELEMETRY_OPT_OUT") == "YES"
    fc = FakeChat(["ok", "ok"])
    sink = []
    j = judges.JudgeLLM(fc, cost_sink=sink)
    j.generate("p1"); j.generate("p2")
    assert len(sink) == 2
    row = sink[0]
    assert row["judge"] == "test-judge" and row["tokens_in"] == 10
    assert row["usd"] == round(10 / 1e6 * 2.0 + 5 / 1e6 * 8.0, 8)
