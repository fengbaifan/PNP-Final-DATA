"""OpenAI 兼容 embeddings 与本机 vLLM rerank 客户端（BookRAG/KB 检索装置）。

密钥与环境装载同 llm.ChatClient；transport 可注入以便离线测试。
rerank 端点按 vLLM /rerank（Cohere 兼容）契约实现，对照真实服务冒烟核实
（runners/smoke-qa.md）；
路径经 rerank_path 可配（/rerank 与 /v1/rerank 皆可）。
"""
from __future__ import annotations

import os
import time

import requests

from experiments.expkit.runtime import envload, llm
class EmbedError(RuntimeError):
    pass


def _requests_post(url, headers, payload, timeout):
    resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
    return {"status_code": resp.status_code, "json": resp.json}


def _retry_post(client, url, headers, payload):
    """共用重试循环：429/5xx 与网络错误按指数退避重试，其余抛 EmbedError。"""
    last = None
    for attempt in range(client.max_retries + 1):
        try:
            resp = client._transport(url, headers, payload, client.timeout)
        except requests.RequestException as exc:
            last = f"network: {exc}"
        else:
            if resp["status_code"] == 200:
                return resp["json"]()
            if resp["status_code"] not in llm.RETRYABLE:
                raise EmbedError(f"HTTP {resp['status_code']}: {resp['json']()}")
            last = f"HTTP {resp['status_code']}"
        if attempt < client.max_retries:
            time.sleep(client.retry_delay * (2 ** attempt))
    raise EmbedError(f"重试耗尽（{client.max_retries} 次）：{last}")


class _BaseClient:
    def __init__(self, model_cfg: dict, transport=None, max_retries: int = 3,
                 timeout: int = 120, retry_delay: float = 2.0):
        self.cfg = model_cfg
        self.base_url = str(model_cfg["base_url"]).rstrip("/")
        self.model = model_cfg["model"]
        self.api_key_env = model_cfg.get("api_key_env", "EMB_API_KEY")
        self.prices = model_cfg.get("prices", {"in_per_1m": 0.0, "out_per_1m": 0.0})
        self._transport = transport or _requests_post
        self.max_retries = max_retries
        self.timeout = timeout
        self.retry_delay = retry_delay
        envload.load_local_env()
        self.api_key = os.environ.get(self.api_key_env)
        if not self.api_key:
            raise EmbedError(f"缺环境变量 {self.api_key_env}")
        self._headers = {"Authorization": f"Bearer {self.api_key}",
                         "Content-Type": "application/json"}


class EmbedClient(_BaseClient):
    def embed(self, texts: list[str]) -> tuple[list[list[float]], dict]:
        if not texts:
            return [], {"prompt_tokens": 0}
        payload = {"model": self.model, "input": list(texts)}
        if self.cfg.get("send_dimensions", True) and self.cfg.get("dimensions"):
            payload["dimensions"] = self.cfg["dimensions"]
        data = _retry_post(self, f"{self.base_url}/embeddings",
                           self._headers, payload)
        rows = sorted(data["data"], key=lambda d: d["index"])
        usage = {"prompt_tokens": data.get("usage", {}).get("prompt_tokens", 0)}
        return [r["embedding"] for r in rows], usage

    def cost_row(self, usage: dict, system: str, run_id: str, stage: str,
                 seconds: float) -> dict:
        usd = usage.get("prompt_tokens", 0) / 1e6 * self.prices["in_per_1m"]
        return {"system": system, "run_id": run_id, "stage": stage,
                "tokens_in": usage.get("prompt_tokens", 0), "tokens_out": 0,
                "calls": 1, "usd": round(usd, 8), "seconds": round(seconds, 3)}


class RerankClient(_BaseClient):
    def rerank(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        payload = {"model": self.model, "query": query,
                   "documents": list(documents)}
        path = self.cfg.get("rerank_path", "/rerank")
        data = _retry_post(self, f"{self.base_url}{path}", self._headers, payload)
        scores = [0.0] * len(documents)
        for r in data["results"]:
            scores[int(r["index"])] = float(r["relevance_score"])
        return scores


def embedder_for_role(models: dict, role: str = "embed_unified", **kw) -> EmbedClient:
    """按 models.json 角色名构造 EmbedClient（对齐 llm.client_for_role 工厂接口）。"""
    if role not in models.get("roles", {}):
        raise KeyError(f"models.json 无向量角色 {role}")
    return EmbedClient(models["roles"][role], **kw)


def reranker_for_role(models: dict, role: str = "rerank_unified", **kw) -> RerankClient:
    """按 models.json 角色名构造 RerankClient。"""
    if role not in models.get("roles", {}):
        raise KeyError(f"models.json 无重排角色 {role}")
    return RerankClient(models["roles"][role], **kw)
