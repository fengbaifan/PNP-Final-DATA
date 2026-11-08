import pytest

from experiments.expkit.runtime import embed
EMB_CFG = {"provider": "baai", "base_url": "http://localhost:8000/v1",
           "api_key_env": "EMB_API_KEY", "model": "bge-m3",
           "send_dimensions": False,
           "prices": {"in_per_1m": 0.0, "out_per_1m": 0.0}}
RR_CFG = {"provider": "baai", "base_url": "http://localhost:8001",
          "api_key_env": "EMB_API_KEY", "model": "bge-reranker-v2-m3",
          "rerank_path": "/rerank",
          "prices": {"in_per_1m": 0.0, "out_per_1m": 0.0}}


class FakeTransport:
    def __init__(self, responses):
        self.responses = list(responses); self.calls = []
    def __call__(self, url, headers, payload, timeout):
        self.calls.append({"url": url, "payload": payload})
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


def _emb_resp(order=(1, 0)):
    return {"status_code": 200, "json": lambda: {
        "data": [{"embedding": [0.1, 0.2], "index": i} for i in order],
        "usage": {"prompt_tokens": 42}}}


def test_embed_orders_by_index_and_no_dimensions(monkeypatch):
    monkeypatch.setenv("EMB_API_KEY", "k")
    t = FakeTransport([_emb_resp(order=(1, 0))])
    c = embed.EmbedClient(EMB_CFG, transport=t)
    vecs, usage = c.embed(["a", "b"])
    assert vecs == [[0.1, 0.2], [0.1, 0.2]] and usage == {"prompt_tokens": 42}
    assert "dimensions" not in t.calls[0]["payload"]      # send_dimensions=false
    assert t.calls[0]["url"].endswith("/embeddings")


def test_embed_send_dimensions_when_configured(monkeypatch):
    monkeypatch.setenv("EMB_API_KEY", "k")
    t = FakeTransport([_emb_resp()])
    c = embed.EmbedClient({**EMB_CFG, "send_dimensions": True,
                           "dimensions": 512}, transport=t)
    c.embed(["a"])
    assert t.calls[0]["payload"].get("dimensions") == 512


def test_embed_empty_input_short_circuits(monkeypatch):
    monkeypatch.setenv("EMB_API_KEY", "k")
    c = embed.EmbedClient(EMB_CFG, transport=FakeTransport([]))
    assert c.embed([]) == ([], {"prompt_tokens": 0})


def test_embed_cost_row_free():
    c = embed.EmbedClient.__new__(embed.EmbedClient)
    c.prices = {"in_per_1m": 0.0, "out_per_1m": 0.0}
    row = c.cost_row({"prompt_tokens": 100}, system="C2", run_id="r",
                     stage="index-embed", seconds=1.2)
    assert row["usd"] == 0.0 and row["tokens_out"] == 0


def test_rerank_scores_in_input_order(monkeypatch):
    monkeypatch.setenv("EMB_API_KEY", "k")
    t = FakeTransport([{"status_code": 200, "json": lambda: {
        "results": [{"index": 0, "relevance_score": 0.1},
                    {"index": 2, "relevance_score": 0.9},
                    {"index": 1, "relevance_score": 0.5}]}}])
    c = embed.RerankClient(RR_CFG, transport=t)
    scores = c.rerank("q", ["d0", "d1", "d2"])
    assert scores == [0.1, 0.5, 0.9]
    assert t.calls[0]["url"] == "http://localhost:8001/rerank"
    assert t.calls[0]["payload"]["query"] == "q"


def test_missing_env_raises(monkeypatch):
    # 用虚构键名：真实 EMB_API_KEY 会被 envload 从 configs/.env 回填，
    # 测不到缺变量路径（同 tests/test_exp_llm.py 做法）
    monkeypatch.delenv("T_EMB_KEY", raising=False)
    with pytest.raises(embed.EmbedError, match="缺环境变量"):
        embed.EmbedClient({**EMB_CFG, "api_key_env": "T_EMB_KEY"})
