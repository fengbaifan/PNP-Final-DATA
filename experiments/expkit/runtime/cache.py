"""LLM 与 CLI 裁判请求级本地断点缓存（SQLite WAL，零外部依赖）。

设计目标：
1. 解决 `twostage`（数十块串行）、`qa_answer`（120 题）、`fact_retention`（多系统×317 断言×双裁判）
   与 `judge_layer` 中途超时/断网崩溃后整轮白跑的痛点——单次 `.chat()` 返回即刻落盘提交，中断重跑秒级跳过已完成项；
2. 轮次隔离安全：通过 `namespace`（如 `Twostage:deepseek:r1` vs `Twostage:deepseek:r2`）严格隔离不同重复轮次，
   绝不把 `r1` 的缓存冒充为 `r2` 的独立重跑；同一实例内对完全相同 prompt 维护递增 `call_seq`，保证同轮空响应重试
   （attempt 2）不会命中 attempt 1 的退化输出；
3. 纯透明代理：`CachedClient` 完整透传底层客户端属性与 `cost_row`，未开启缓存时单测零副作用。
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections import Counter
from pathlib import Path

from experiments.expkit.freeze import inputs

DEFAULT_CACHE_PATH = inputs.REPO_ROOT / "experiments" / ".work" / "cache" / "llm_calls.sqlite3"


def _canonical_hash(payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class SqliteCallCache:
    """进程/线程安全的轻量 SQLite 键值缓存。"""

    def __init__(self, db_path: Path | str = DEFAULT_CACHE_PATH):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS llm_cache (
                    cache_key TEXT PRIMARY KEY,
                    namespace TEXT NOT NULL,
                    model TEXT NOT NULL,
                    response_text TEXT NOT NULL,
                    usage_json TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_llm_cache_ns ON llm_cache(namespace)"
            )

    def get(self, cache_key: str) -> tuple[str, dict] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT response_text, usage_json FROM llm_cache WHERE cache_key = ?",
                (cache_key,),
            ).fetchone()
        if row is None:
            return None
        return row[0], json.loads(row[1])

    def put(self, cache_key: str, *, namespace: str, model: str, text: str, usage: dict) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO llm_cache
                (cache_key, namespace, model, response_text, usage_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    cache_key,
                    namespace,
                    model,
                    text,
                    json.dumps(usage, ensure_ascii=False, sort_keys=True),
                    time.time(),
                ),
            )


class CachedClient:
    """透明包装 ChatClient / ClaudeCliClient / AgyCliClient。"""

    def __init__(
        self,
        inner,
        *,
        namespace: str,
        cache: SqliteCallCache | None = None,
        cache_path: Path | str = DEFAULT_CACHE_PATH,
    ):
        self._inner = inner
        self.namespace = namespace
        self._cache = cache or SqliteCallCache(cache_path)
        self._seq_by_base: Counter[str] = Counter()
        self.cache_hits = 0
        self.cache_misses = 0

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    def chat(
        self,
        messages: list[dict],
        temperature: float = 0.0,
        max_tokens: int | None = None,
        json_schema: dict | None = None,
    ) -> tuple[str, dict]:
        cfg = getattr(self._inner, "cfg", None) or {}
        base_payload = {
            "ns": self.namespace,
            "provider": cfg.get("provider", type(self._inner).__name__),
            "model": getattr(self._inner, "model", cfg.get("model", "")),
            "snapshot_id": cfg.get("snapshot_id", ""),
            "thinking": cfg.get("thinking"),
            "temperature": temperature if cfg.get("provider") not in ("claude-cli", "agy-cli") else None,
            "max_tokens": max_tokens,
            "json_schema": json_schema,
            "messages": messages,
        }
        base_hash = _canonical_hash(base_payload)
        seq = self._seq_by_base[base_hash]
        self._seq_by_base[base_hash] += 1
        full_key = hashlib.sha256(f"{base_hash}:{seq}".encode("utf-8")).hexdigest()

        hit = self._cache.get(full_key)
        if hit is not None:
            self.cache_hits += 1
            return hit

        self.cache_misses += 1
        text, usage = self._inner.chat(
            messages,
            temperature=temperature,
            max_tokens=max_tokens,
            json_schema=json_schema,
        )
        # 仅缓存非空文本响应，避免把瞬时空串固化在缓存中
        if str(text or "").strip():
            self._cache.put(
                full_key,
                namespace=self.namespace,
                model=str(getattr(self._inner, "model", "")),
                text=text,
                usage=usage,
            )
        return text, usage

    def cost_row(self, usage: dict, system: str, run_id: str, stage: str, seconds: float) -> dict:
        return self._inner.cost_row(usage, system=system, run_id=run_id, stage=stage, seconds=seconds)


def wrap_client(
    client,
    *,
    namespace: str,
    enabled: bool = True,
    cache_path: Path | str = DEFAULT_CACHE_PATH,
):
    if not enabled or client is None or isinstance(client, CachedClient):
        return client
    return CachedClient(client, namespace=namespace, cache_path=cache_path)
