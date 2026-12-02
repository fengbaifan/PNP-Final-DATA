import json

import pytest
import requests

from experiments.expkit.runtime import llm
class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def __call__(self, url, headers, payload, timeout):
        self.calls.append({"url": url, "payload": payload})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _ok(content="x", pin=10, pout=5):
    return {"status_code": 200, "json": lambda: {
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": pin, "completion_tokens": pout}}}


CFG = {"provider": "t", "base_url": "https://api.test/v1", "api_key_env": "T_KEY",
       "model": "m", "prices": {"in_per_1m": 1.0, "out_per_1m": 2.0}}


def test_chat_ok_and_cost_row(monkeypatch):
    monkeypatch.setenv("T_KEY", "k")
    t = FakeTransport([_ok("hello")])
    c = llm.ChatClient(CFG, transport=t)
    text, usage = c.chat([{"role": "user", "content": "hi"}])
    assert text == "hello" and usage == {"prompt_tokens": 10, "completion_tokens": 5}
    row = c.cost_row(usage, system="Onestep", run_id="r1", stage="onestep", seconds=1.5)
    amt = round(10 / 1e6 * 1.0 + 5 / 1e6 * 2.0, 8)
    assert row == {"system": "Onestep", "run_id": "r1", "stage": "onestep",
                   "tokens_in": 10, "tokens_out": 5, "calls": 1,
                   "usd": amt, "cny": amt, "currency": "CNY", "seconds": 1.5}
    sent = t.calls[0]["payload"]
    assert sent["model"] == "m" and sent["temperature"] == 0.0
    assert t.calls[0]["url"].endswith("/chat/completions")


def test_chat_retries_on_429_then_succeeds(monkeypatch):
    monkeypatch.setenv("T_KEY", "k")
    t = FakeTransport([{"status_code": 429, "json": lambda: {"error": "rate"}},
                       _ok("ok")])
    c = llm.ChatClient(CFG, transport=t, retry_delay=0)
    assert c.chat([{"role": "user", "content": "hi"}])[0] == "ok"
    assert len(t.calls) == 2


def test_chat_nonretryable_raises(monkeypatch):
    monkeypatch.setenv("T_KEY", "k")
    t = FakeTransport([{"status_code": 401, "json": lambda: {"error": "bad key"}}])
    c = llm.ChatClient(CFG, transport=t)
    with pytest.raises(llm.LLMError, match="401"):
        c.chat([{"role": "user", "content": "hi"}])


def test_missing_env_raises(monkeypatch):
    monkeypatch.delenv("T_KEY", raising=False)
    with pytest.raises(llm.LLMError, match="缺环境变量"):
        llm.ChatClient(CFG)


def test_client_for_role(monkeypatch):
    models = {"roles": {"onestep_main": dict(CFG)}}
    monkeypatch.setenv("T_KEY", "k")
    c = llm.client_for_role(models, "onestep_main")
    assert c.model == "m"
    with pytest.raises(KeyError):
        llm.client_for_role(models, "nope")


def test_chat_retries_exhausted(monkeypatch):
    monkeypatch.setenv("T_KEY", "k")
    t = FakeTransport([{"status_code": 503, "json": lambda: {"error": "down"}},
                       {"status_code": 503, "json": lambda: {"error": "down"}}])
    c = llm.ChatClient(CFG, transport=t, max_retries=1, retry_delay=0)
    with pytest.raises(llm.LLMError, match="重试耗尽"):
        c.chat([{"role": "user", "content": "hi"}])
    assert len(t.calls) == 2


def test_chat_injects_thinking_when_role_configured(monkeypatch):
    # 2026-11-21 诊断坐实：deepseek-flash 默认思考计费——completion_tokens 含
    # reasoning_content（B1 实测 ~95% 输出账单是思考，现行客户端只读 content
    # 故不可见）。角色配 thinking 字段则注入 {"thinking": {"type": <值>}}；
    # 缺省不注入，未配置角色行为不变。
    monkeypatch.setenv("T_KEY", "k")
    t = FakeTransport([_ok("hi")])
    c = llm.ChatClient({**CFG, "thinking": "disabled"}, transport=t)
    c.chat([{"role": "user", "content": "hi"}])
    assert t.calls[0]["payload"]["thinking"] == {"type": "disabled"}
    t2 = FakeTransport([_ok("hi")])
    llm.ChatClient(CFG, transport=t2).chat([{"role": "user", "content": "hi"}])
    assert "thinking" not in t2.calls[0]["payload"]


def test_chat_network_error_then_success(monkeypatch):
    monkeypatch.setenv("T_KEY", "k")
    t = FakeTransport([requests.ConnectionError("x"), _ok("ok")])
    c = llm.ChatClient(CFG, transport=t, retry_delay=0)
    assert c.chat([{"role": "user", "content": "hi"}])[0] == "ok"
    assert len(t.calls) == 2


def test_load_models_rejects_a_top_level_key_nothing_reads(tmp_path):
    """models.json 顶层出现代码不读的键就报错点名：没人读的键会让人以为改了它有用。"""
    path = tmp_path / "models.json"
    path.write_text(json.dumps({"comment": "x", "roles": {"r": dict(CFG)}, "stale_setting": []}),
                    encoding="utf-8")
    with pytest.raises(ValueError, match="stale_setting"):
        llm.load_models(path)
