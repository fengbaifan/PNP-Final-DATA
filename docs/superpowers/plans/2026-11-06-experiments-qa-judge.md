# 计划 3：DeepEval 裁判层 + 问答条件装置 + 裁判校准 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建成 E3 问答全链装置（G-QA 题集确定性生成器、C1–C6 六条件统一作答层、规则层评分）、DeepEval 裁判层（版本钉死 + Faithfulness/GEval 接线 + 3 个自定义指标 + 双裁判分歧队列）与裁判校准装置——全部可离线测试，真实 API 只在小切片冒烟中使用；正式题集生成、全矩阵作答与真实校准属计划 4（Phase 0b/0c）。

**Architecture:** `expkit/` 增三个模块（embed/retrieval/qa/qa_gen）；`runners/` 增问答作答器与框架检索适配（C5/C6 复用计划 2 的 B2/B3 索引产物）；`scoring/` 增裁判三件（judges 适配器、judge_metrics 自定义指标、judge_layer CLI）+ qa_rule 规则评分 + judge_calibration。模型经 models.json roles 全可切换（用户 2026-11-06 决定：装置期一律 deepseek-flash 占位，真实运行前用户改 roles 切换目标模型，任何代码不得硬编码模型名）；裁判成本与判分日志落 scores/，检索上下文随作答冻结进 runs/（保证金标版本变化仅重跑评分层）。

**Tech Stack:** Python 3.13，requests/PyYAML/numpy（已有或加 experiments extra），deepeval（新 judge extra，安装时钉 minor 版本并记录），pytest。

**依据：** spec `docs/superpowers/specs/2026-10-30-kb-evaluation-design.md` §4.1(G-QA)/§7(工具选型)/§8(E3)/§10(统计)；计划 2 冻结的 models.json 角色模式、smoke.md 环境事实（embed :8000 bge-m3 1024 维、send_dimensions=false）、B2/B3 冒烟索引产物（`.work/smoke/b2/`、`.work/smoke/b3/`，供 C5/C6 开发复用）。

**约定（全计划通用，继承计划 2）：**
- 密钥只从环境变量读（`DEEPSEEK_API_KEY`、`EMB_API_KEY`；未来切换目标模型时新增 `OPENAI_API_KEY` 等自动生效），任何文件不落密钥；`.env` 经 envload 自动装载。
- 所有 LLM/embed/rerank 调用 temperature=0（rerank 无温度概念）；重试与成本记录进 cost.jsonl / judge-cost.jsonl。
- **模型占位与切换点**（用户 2026-11-06 决定）：新角色 `judge_a`/`judge_b`/`answer_open`/`answer_closed` 一律先钉 deepseek 占位；代码只经 `llm.client_for_role(models, "<role>")` 取客户端；真实运行前用户确认目标矩阵（裁判目标含 GPT）后只改 models.json 并冻结。占位事实与最终切换记入 spec §13 决策记录（Task 15）。
- **Reranker**（用户 2026-11-06 决定）：本机 vLLM 加挂 bge-reranker（端口 :8001），C2 走 embed top-20 → rerank top-5；服务不可用时降级为 embed 序并在 context meta 与产物中**显式披露**（`rerank: "skipped(reason)"`），不静默。
- **DeepEval 纪律**：import 前 `os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")`；不登录 Confident AI；安装后核查 pytest 插件是否干扰仓库测试（必要时 `-p no:deepeval` 并记录）；DeepEval 的 generate/schema 契约、vLLM `/rerank` 端点、lightrag `only_prompt`、graphrag 本地检索上下文 API——**一律对照已安装版本 inspect 核实后实装，禁止臆造接口**；单元测试以注入假对象隔离框架。
- **G-QA 边界**：本计划只建生成装置并对小样冒烟；正式题集在计划 4 锚定 `exp-v1.0` 快照一次生成；`gold/` 目录本计划不写入（冒烟草稿走 `.work/`，测试走夹具）。题集生成**全确定性**（种子可复现、零 LLM 成本）；题面模板化风险在 ANALYSIS-PLAN 披露，1a 审定可改写题面但不改事实与金标答案。
- **无据断言率口径**：FaithfulnessMetric 语义为"context 不支持"，按各条件检索上下文判；**C1 闭卷 context 为空，语义退化，不跑 Faithfulness**（其幻觉信号由正确率与无据题拒答承载），ANALYSIS-PLAN 分母节披露。
- 新代码注释/docstring 中文；每个任务一个 commit；测试全部离线（假 transport/假 judge/假检索器）；真实冒烟集中在 Task 14。

**非目标（本计划不做，去向明确）：** 正式 G-QA 生成与 C1–C6 全矩阵作答（0b，计划 4）；真实 50 条裁判校准（0c，计划 4）；grounded 精化与同端点对拆键裁决（真实金标首次流经评分时，计划 4）；E4 稳定性（计划 4）；RAGAS（不引入）；rule_layer 宽松 F1 消费谓词映射的接线（计划 4，本计划只产出映射日志）。

---

### Task 1: 裁判/作答/重排角色 + DeepEval 依赖钉版本

**Files:**
- Modify: `experiments/configs/models.json`
- Create: `experiments/configs/judges.json`
- Modify: `pyproject.toml`（experiments extra 加 numpy；新增 judge extra）
- Modify: `experiments/README.md`（密钥段补 EMB/RERANK 端口说明）
- Test: `tests/test_exp_models_cfg.py`（改造既有断言）

- [ ] **Step 1: 安装 deepeval 并钉版本**

```bash
python -m pip install deepeval
python -m pip show deepeval | head -2   # 记录确切版本
python -c "from deepeval.models import DeepEvalBaseLLM; from deepeval.metrics import FaithfulnessMetric, GEval, BaseMetric; from deepeval.test_case import LLMTestCase; print('imports ok')"
```

版本回填 pyproject（`judge = ["deepeval==<实测版本>"]`）与 judges.json 的 `deepeval_version`。若 import 失败（Python 3.13 兼容问题），停下向用户报告，不硬凑版本。

- [ ] **Step 2: 检查 pytest 插件干扰**

```bash
python -m pytest tests/test_exp_*.py -q
```

若出现 deepeval 插件导致的输出变化/失败/收集异常，在 `pyproject.toml [tool.pytest.ini_options]` 的**现有 addopts（`-q`）上追加** `-p no:deepeval`（不得覆盖既有项）并在 judges.json 记一行 `"pytest_plugin_disabled": true`；无干扰则不动。

- [ ] **Step 3: 改造测试（先红）** —— `tests/test_exp_models_cfg.py` 在既有 schema 测试上补：

```python
def test_models_cfg_qa_judge_roles():
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    roles = cfg["roles"]
    for role in ("judge_a", "judge_b", "answer_open", "answer_closed"):
        entry = roles[role]
        assert entry["provider"] and entry["model"] and entry["base_url"]
        assert entry["api_key_env"]
        assert set(entry["prices"]) == {"in_per_1m", "out_per_1m"}
    rr = roles["rerank_unified"]
    assert rr["base_url"].startswith("http://localhost:")
    assert rr["prices"] == {"in_per_1m": 0.0, "out_per_1m": 0.0}


def test_judges_cfg_schema():
    cfg = json.loads(Path("experiments/configs/judges.json").read_text(encoding="utf-8"))
    assert cfg["deepeval_version"] and not cfg["deepeval_version"].startswith("FILL")
    assert cfg["judges"] == ["judge_a", "judge_b"]
    assert cfg["temperature"] == 0.0
    assert cfg["thresholds"]["calibration_agreement"] == 0.85
    assert cfg["thresholds"]["faithfulness"] == 0.5
    assert cfg["dispute_score_gap"] == 0.5
```

- [ ] **Step 4: 确认失败 → 写配置**。models.json 的 roles 追加（占位值，注释块更新说明"2026-11-06 用户决定：装置期一律 deepseek 占位，切换点=roles，终评前用户确认目标矩阵"；fill_at_freeze 同步加四个新角色的 model/prices，并**同步更新既有 `test_fill_at_freeze_entries_frozen` 的精确集合断言**——该测试防冻结范围悄悄增删，此处增键属预期变更）：

```json
"judge_a": {
  "provider": "deepseek", "base_url": "https://api.deepseek.com/v1",
  "api_key_env": "DEEPSEEK_API_KEY", "model": "deepseek-flash",
  "prices": {"in_per_1m": 2.0, "out_per_1m": 8.0}
},
"judge_b": { 同 judge_a },
"answer_open": { 同 judge_a },
"answer_closed": { 同 judge_a },
"rerank_unified": {
  "provider": "baai", "base_url": "http://localhost:8001",
  "api_key_env": "EMB_API_KEY", "model": "bge-reranker-v2-m3",
  "rerank_path": "/rerank",
  "prices": {"in_per_1m": 0.0, "out_per_1m": 0.0}
}
```

judge_a 与 judge_b 占位相同属预期（双裁判占位；切换目标模型后应不同源）。judges.json：

```json
{
  "comment": "裁判层配置：DeepEval 版本钉死（spec §7）；judges 为 models.json 角色名列表；占位=deepseek（2026-11-06 用户决定），终评前切换。",
  "deepeval_version": "<Step 1 实测>",
  "judges": ["judge_a", "judge_b"],
  "temperature": 0.0,
  "thresholds": {"calibration_agreement": 0.85, "faithfulness": 0.5, "geval": 0.5},
  "dispute_score_gap": 0.5,
  "pinned_at": "<日期>"
}
```

- [ ] **Step 5: pyproject** —— `experiments = ["requests>=2.31", "numpy>=1.26"]`；新增 `judge = ["deepeval==<Step 1 实测>"]`。README 密钥段补一句：reranker 为本机 vLLM :8001 bge-reranker（免计费、免密钥校验，EMB_API_KEY 占位复用）。

- [ ] **Step 6: 测试通过 + exp 回归 → Commit**

```bash
python -m pytest tests/test_exp_models_cfg.py tests/test_exp_*.py -q
git add experiments/configs/models.json experiments/configs/judges.json pyproject.toml experiments/README.md tests/test_exp_models_cfg.py
git commit -m "新增裁判作答重排角色与DeepEval依赖钉版本"
```

---

### Task 2: expkit/embed.py——Embeddings 与 Rerank 客户端

**Files:**
- Create: `experiments/expkit/embed.py`
- Test: `tests/test_exp_embed.py`

- [ ] **Step 1: 写失败测试**

```python
import pytest

from experiments.expkit import embed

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
```

- [ ] **Step 2: 确认失败 → Step 3: 实现 embed.py**

```python
"""OpenAI 兼容 embeddings 与本机 vLLM rerank 客户端（C2/C3 检索装置）。

密钥与环境装载同 llm.ChatClient；transport 可注入以便离线测试。
rerank 端点按 vLLM /rerank（Cohere 兼容）契约实现，Task 14 冒烟对照真实服务核实；
路径经 rerank_path 可配（/rerank 与 /v1/rerank 皆可）。
"""
from __future__ import annotations

import os
import time

import requests

from experiments.expkit import envload, llm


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
```

- [ ] **Step 4: 测试通过 + exp 回归 → Step 5: Commit**

```bash
python -m pytest tests/test_exp_embed.py -v
git add experiments/expkit/embed.py tests/test_exp_embed.py
git commit -m "新增embeddings与rerank客户端"
```

---

### Task 3: scoring/judges.py——裁判 LLM 适配器（DeepEvalBaseLLM 子类）

**Files:**
- Create: `experiments/scoring/judges.py`
- Test: `tests/test_exp_judges.py`

- [ ] **Step 0: 对照已装版本核实契约** —— `python -c "import inspect; from deepeval.models import DeepEvalBaseLLM; print(inspect.signature(DeepEvalBaseLLM.generate)); print(inspect.signature(DeepEvalBaseLLM.a_generate)); print(DeepEvalBaseLLM.__mro__[:3])"`。若签名与下述 `generate(prompt, schema=None, stop=None)` 不同（如 3.x 增加 `schema` 语义变化），按实测调整适配器并在此记录，不臆造；另核实其是否 pydantic BaseModel（若是，子类 `__init__` 直接赋普通属性可能需按 pydantic v2 配置调整——同属本步"按实测调整"范围，一并记录）。

- [ ] **Step 1: 写失败测试**

```python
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
    j = judges.JudgeLLM(fc, cost_sink:=[])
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
```

- [ ] **Step 2: 确认失败 → Step 3: 实现 judges.py**

```python
"""裁判层 LLM 适配：把 ChatClient 包成 DeepEval 自定义模型。

- generate 支持 schema（pydantic）：JSON 指令注入 + 解析 + 校验，
  失败带错误反馈重试一次，两次失败抛错（不静默降级）；
- 成本行写入 cost_sink（调用方落盘 scores/<v>/judge-cost.jsonl）；
- DEEPEVAL_TELEMETRY_OPT_OUT 在 import deepeval 前置位（禁止遥测外呼）。
"""
from __future__ import annotations

import json
import os
import re
import time

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "YES")

from deepeval.models import DeepEvalBaseLLM  # noqa: E402


def extract_json(text: str) -> dict:
    """从裁判输出提取首个 JSON 对象（容忍 ```json 围栏与前后缀文字）。"""
    s = str(text).strip()
    m = re.search(r"```(?:json)?\s*(.+?)\s*```", s, re.S)
    if m:
        s = m.group(1)
    start = s.find("{")
    if start < 0:
        raise ValueError("输出无 JSON 对象")
    depth = 0
    for i in range(start, len(s)):
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                return json.loads(s[start:i + 1])
    raise ValueError("JSON 对象未闭合")


class JudgeLLM(DeepEvalBaseLLM):
    def __init__(self, chat_client, cost_sink: list | None = None,
                 name: str | None = None):
        self._client = chat_client
        self._name = name or chat_client.model
        self.cost_sink = cost_sink if cost_sink is not None else []
        self._last_prompt = ""

    def load_model(self):
        return self._client

    def get_model_name(self) -> str:
        return self._name

    def _one(self, prompt: str) -> str:
        self._last_prompt = prompt
        t0 = time.monotonic()
        text, usage = self._client.chat([{"role": "user", "content": prompt}])
        self.cost_sink.append({
            "judge": self._name, "tokens_in": usage["prompt_tokens"],
            "tokens_out": usage["completion_tokens"], "calls": 1,
            "usd": round(usage["prompt_tokens"] / 1e6 * self._client.prices["in_per_1m"]
                         + usage["completion_tokens"] / 1e6 * self._client.prices["out_per_1m"], 8),
            "seconds": round(time.monotonic() - t0, 3)})
        return text

    def _generate(self, prompt: str, schema=None):
        if schema is None:
            return self._one(prompt)
        fields = getattr(schema, "model_fields", {})
        instr = ("\n\n只输出一个 JSON 对象，字段："
                 + ", ".join(f'"{n}"' for n in fields) + "。不要输出其他文字。")
        last_err = None
        for attempt in range(2):
            p = prompt + instr if attempt == 0 else (
                prompt + instr
                + f"\n你上次的输出未通过校验：{last_err}\n请修正后重新只输出该 JSON 对象。")
            try:
                return schema.model_validate(extract_json(self._one(p)))
            except Exception as exc:
                last_err = str(exc)[:200]
        raise ValueError(f"裁判结构化输出两次未通过校验：{last_err}")

    def generate(self, prompt: str, schema=None, stop=None):
        return self._generate(prompt, schema)

    async def a_generate(self, prompt: str, schema=None, stop=None):
        return self._generate(prompt, schema)
```

- [ ] **Step 4: 测试通过 → Step 5: Commit**

```bash
python -m pytest tests/test_exp_judges.py -v
git add experiments/scoring/judges.py tests/test_exp_judges.py
git commit -m "新增DeepEval裁判LLM适配器与判分成本记录"
```

---

### Task 4: expkit/retrieval.py——确定性分块、向量索引与 KB 事实序列化

**Files:**
- Create: `experiments/expkit/retrieval.py`
- Test: `tests/test_exp_retrieval.py`

- [ ] **Step 1: 写失败测试**

```python
import numpy as np
import pytest

from experiments.expkit import retrieval


class FakeEmbed:
    """确定性假 embedding：文本首字符的码点决定方向。"""
    def embed(self, texts):
        vecs = []
        for t in texts:
            code = ord(t.strip()[0]) if t.strip() else 0
            v = np.zeros(4, dtype="float32"); v[code % 4] = 1.0
            vecs.append(v.tolist())
        return vecs, {"prompt_tokens": len(texts)}
    def cost_row(self, usage, **kw):
        return {"system": kw["system"], "run_id": kw["run_id"], "stage": kw["stage"],
                "tokens_in": usage["prompt_tokens"], "tokens_out": 0, "calls": 1,
                "usd": 0.0, "seconds": kw["seconds"]}


def test_chunk_records_deterministic_and_bounded():
    text = "\n".join(f"line{i} " + "x" * 50 for i in range(30))
    a = retrieval.chunk_records("02-sources/02-Markdown/07_CHP-7.md", text,
                                window=200, overlap=50)
    b = retrieval.chunk_records("02-sources/02-Markdown/07_CHP-7.md", text,
                                window=200, overlap=50)
    assert a == b                                     # 确定性
    assert a[0]["source_span"] == "L1-4"              # 4 行约达 200 字符
    assert all(len(c["text"]) >= 100 for c in a)      # 无碎块（末块除外）
    assert all(c["source_file"].endswith(".md") for c in a)
    # 相邻块有重叠（起点回退后可与上块末行相接）且单调前进
    for c1, c2 in zip(a, a[1:]):
        s1, e1 = map(int, c1["source_span"].split("L")[1].split("-"))
        s2, e2 = map(int, c2["source_span"].split("L")[1].split("-"))
        assert s2 <= e1 and e2 > e1


def test_index_roundtrip_and_search(tmp_path):
    items = [{"text": "alpha fact", "kind": "chunk",
              "source_file": "a.md", "source_span": "L1-1"},
             {"text": "beta fact", "kind": "chunk",
              "source_file": "a.md", "source_span": "L2-2"}]
    idx = retrieval.VectorIndex(items).build(FakeEmbed())
    f = tmp_path / "idx.npz"
    idx.save(f)
    idx2 = retrieval.VectorIndex.load(f)
    q, _ = FakeEmbed().embed(["beta fact"])
    hits = idx2.search(q[0], k=1)
    assert hits[0]["item"]["text"] == "beta fact"
    assert 0.0 <= hits[0]["score"] <= 1.0


def test_build_book_index_roundtrip(tmp_path):
    (tmp_path / "a.md").write_text("l1\nl2\nl3\nl4\n", encoding="utf-8")
    out = tmp_path / "book.npz"
    retrieval.build_book_index([("a.md", "l1\nl2\nl3\nl4\n")], out,
                               FakeEmbed(), window=10)
    idx = retrieval.VectorIndex.load(out)
    assert idx.items and idx.matrix.shape[0] == len(idx.items)


def test_serialize_kb_facts_relations_and_statements(tmp_path):
    import csv, json
    td = tmp_path
    with open(td / "relations.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=[
            "relation_id", "subject_ku_id", "object_ku_id", "predicate",
            "time", "role", "scope", "origin", "status", "source_id",
            "source_span", "source_file", "note"])
        w.writeheader()
        w.writerow({"relation_id": "rel-1", "subject_ku_id": "units/works/w1",
                    "object_ku_id": "units/persons/g1", "predicate": "created_by",
                    "time": "1665", "role": "", "scope": "", "origin": "book",
                    "status": "formal", "source_id": "s", "source_span": "L10-12",
                    "source_file": "02-sources/02-Markdown/07_CHP-7.md", "note": ""})
        w.writerow({"relation_id": "rel-2", "subject_ku_id": "units/works/w2",
                    "object_ku_id": "units/persons/g2", "predicate": "cites",
                    "time": "", "role": "", "scope": "", "origin": "book",
                    "status": "pending", "source_id": "s", "source_span": "L1-1",
                    "source_file": "a.md", "note": ""})   # 非 formal 不进
    (td / "book-statements.jsonl").write_text(
        json.dumps({"statement_id": "st-1", "subject_candidate_id": "c1",
                    "object_candidate_id": "c2", "predicate": "commissioned_by",
                    "original_quote": "Ruffo commissioned ...", "qualifiers": {},
                    "origin": "book", "segment_id": "ch7:07_CHP-7:l20-25",
                    "source_file": "02-sources/02-Markdown/07_CHP-7.md"},
                   ensure_ascii=False) + "\n", encoding="utf-8")
    (td / "segments.jsonl").write_text(
        json.dumps({"segment_id": "ch7:07_CHP-7:l20-25",
                    "source_file": "02-sources/02-Markdown/07_CHP-7.md",
                    "line_start": 20, "line_end": 25}, ensure_ascii=False) + "\n",
        encoding="utf-8")
    (td / "ku-manifest.csv").write_text(
        "ku_id,type,canonical_name,name_en\n"
        "units/works/w1,work,祭坛画,Altarpiece\n"
        "units/persons/g1,person,桂尔奇诺,Guercino\n", encoding="utf-8")
    names = {"units/works/w1": ("祭坛画", "Altarpiece"),
             "units/persons/g1": ("桂尔奇诺", "Guercino")}
    facts = retrieval.serialize_kb_facts(td, ku_names=names)
    rel = [f for f in facts if f["fact_id"] == "rel-1"]
    assert rel and rel[0]["kind"] == "relation"
    assert "Guercino" in rel[0]["text"] and "1665" in rel[0]["text"]
    assert rel[0]["evidence"] == [{"source_file": "02-sources/02-Markdown/07_CHP-7.md",
                                   "source_span": "L10-12"}]
    assert not any(f["fact_id"] == "rel-2" for f in facts)   # pending 剔除
    st = [f for f in facts if f["fact_id"] == "st-1"]
    assert st and st[0]["evidence"][0]["source_span"] == "L20-25"
    kb_out = tmp_path / "kb.npz"
    retrieval.build_kb_index(td, kb_out, FakeEmbed())
    assert len(retrieval.VectorIndex.load(kb_out).items) == len(facts)


def test_retrieve_c2_with_rerank_fallback():
    items = [{"text": t, "kind": "chunk", "source_file": "a.md",
              "source_span": "L1-1"} for t in ("alpha", "beta", "gamma")]
    idx = retrieval.VectorIndex(items).build(FakeEmbed())

    class DeadRerank:
        def rerank(self, query, docs):
            raise RuntimeError("服务未启动")

    q, _ = FakeEmbed().embed(["beta"])
    out = retrieval.retrieve_c2("beta", idx, FakeEmbed(), DeadRerank(),
                                k_embed=3, k_final=1)
    assert out["items"][0]["item"]["text"] == "beta"
    assert out["rerank"] == "skipped(service-unavailable)"

    class OkRerank:
        def rerank(self, query, docs):
            return [0.1, 0.9, 0.2]      # 把第二位置顶

    out2 = retrieval.retrieve_c2("beta", idx, FakeEmbed(), OkRerank(),
                                 k_embed=3, k_final=1)
    assert out2["rerank"] == "used"
    assert out2["items"][0]["item"]["text"] == "beta"
```

- [ ] **Step 2: 确认失败 → Step 3: 实现 retrieval.py**

```python
"""检索装置：确定性分块、向量索引、KB 事实序列化与 C2 检索链。

- 分块为行对齐滑动窗（行完整性优先：当前累计 < window 即纳入下一行，末行可溢出
  window；同参数重复调用结果确定；span 为闭区间 L1-4，与 spans.py 口径一致）；
- VectorIndex 存 .npz（items JSON + float32 矩阵），供 .work 索引复用；
- KB 事实序列化：formal 关系 + book 断言 → 带证据引用的文本行（C3 上下文原料）；
- retrieve_c2：embed top-k_embed → rerank top-k_final；rerank 异常降级为 embed
  序并显式返回 skipped 原因（不静默）。
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from experiments.expkit import inputs


def chunk_records(source_file: str, text: str, window: int = 1200,
                  overlap: int = 150) -> list[dict]:
    lines = text.splitlines()
    n = len(lines)
    out = []
    start = 0
    while start < n:
        end = start
        while end < n and (sum(len(x) + 1 for x in lines[start:end]) < window
                           or end == start):
            end += 1
        out.append({"source_file": source_file,
                    "source_span": f"L{start + 1}-{end}",
                    "text": "\n".join(lines[start:end])})
        if end >= n:
            break
        # 回退约 overlap 字符所跨的行（至少保留 1 行前进量）
        back, used, i = 0, 0, end - 1
        while i > start and used < overlap:
            used += len(lines[i]) + 1
            back += 1
            i -= 1
        start = end - back
    return out


def _norm_rows(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix / np.where(norms == 0, 1.0, norms)


class VectorIndex:
    def __init__(self, items: list[dict], matrix: np.ndarray | None = None):
        self.items = items
        self.matrix = matrix

    def build(self, embed_client, batch: int = 32) -> "VectorIndex":
        vecs: list[list[float]] = []
        for i in range(0, len(self.items), batch):
            v, _ = embed_client.embed([it["text"] for it in self.items[i:i + batch]])
            vecs.extend(v)
        self.matrix = np.array(vecs, dtype="float32")
        return self

    def save(self, path: Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(path, items=json.dumps(self.items, ensure_ascii=False),
                            matrix=self.matrix)

    @classmethod
    def load(cls, path: Path) -> "VectorIndex":
        z = np.load(path, allow_pickle=False)
        return cls(json.loads(str(z["items"])), z["matrix"])

    def search(self, query_vec, k: int) -> list[dict]:
        q = _norm_rows(np.array([query_vec], dtype="float32"))[0]
        sims = _norm_rows(self.matrix) @ q
        order = np.argsort(-sims)[:k]
        return [{"item": self.items[int(i)], "score": float(sims[int(i)])}
                for i in order]


def ku_display(ku_names: dict, ku_id: str) -> str:
    zh, en = ku_names.get(ku_id, (ku_id, ""))
    return f"{zh}（{en}）" if en else zh


def serialize_kb_facts(tables_dir: Path, ku_names: dict) -> list[dict]:
    """formal 关系 + book 断言 → C3 事实行；证据引用统一 {source_file, source_span}。

    断言的 segment_id 经 segments.jsonl 映射为 L 行号区间；映射缺失的断言跳过
    并计数（调用方写进产物 meta）。
    """
    tables = Path(tables_dir)
    seg_span = {}
    for rec in inputs.read_jsonl(tables / "segments.jsonl"):
        seg_span[rec["segment_id"]] = {
            "source_file": rec["source_file"],
            "source_span": f"L{rec['line_start']}-{rec['line_end']}"}
    facts = []
    for r in inputs.read_csv_rows(tables / "relations.csv"):
        if r.get("status") != "formal":
            continue
        text = (f"{ku_display(ku_names, r['subject_ku_id'])} "
                f"{r['predicate']} {ku_display(ku_names, r['object_ku_id'])}")
        for key in ("time", "role", "scope"):
            if r.get(key):
                text += f"｜{key}={r[key]}"
        facts.append({"fact_id": r["relation_id"], "kind": "relation",
                      "text": text,
                      "evidence": [{"source_file": r["source_file"],
                                    "source_span": r["source_span"]}]})
    for s in inputs.read_jsonl(tables / "book-statements.jsonl"):
        span = seg_span.get(s.get("segment_id"))
        if span is None:
            continue
        text = f"{s.get('original_quote', '')}（{s.get('predicate', '')}）"
        facts.append({"fact_id": s["statement_id"], "kind": "statement",
                      "text": text, "evidence": [span]})
    return facts


def retrieve_c2(query: str, index: VectorIndex, embed_client, rerank_client,
                k_embed: int = 20, k_final: int = 5) -> dict:
    """C2 检索链：embed top-k_embed → rerank top-k_final（降级显式披露）。"""
    qvecs, _ = embed_client.embed([query])
    hits = index.search(qvecs[0], k=k_embed)
    try:
        scores = rerank_client.rerank(query, [h["item"]["text"] for h in hits])
        ranked = sorted(zip(hits, scores), key=lambda x: -x[1])
        return {"items": [h for h, _ in ranked[:k_final]],
                "rerank": "used"}
    except Exception as exc:
        return {"items": hits[:k_final],
                "rerank": f"skipped({str(exc)[:60]})"}


def build_book_index(md_files: list[tuple[str, str]], out_path: Path,
                     embed_client, **chunk_kw) -> VectorIndex:
    """[(仓库相对路径, 文本), ...] → 分块 → 索引 → 存 .npz（C2 全量索引入口）。"""
    items = []
    for rel, text in md_files:
        items.extend(chunk_records(rel, text, **chunk_kw))
    idx = VectorIndex(items).build(embed_client)
    idx.save(out_path)
    return idx


def build_kb_index(tables_dir: Path, out_path: Path, embed_client) -> VectorIndex:
    """tables 目录 → 事实序列化（内部读 ku-manifest 取名）→ 索引 → 存 .npz（C3）。"""
    tp = Path(tables_dir)
    names = {r["ku_id"]: (r["canonical_name"], r["name_en"])
             for r in inputs.read_csv_rows(tp / "ku-manifest.csv")}
    idx = VectorIndex(serialize_kb_facts(tp, names)).build(embed_client)
    idx.save(out_path)
    return idx


def main() -> None:
    import argparse

    from experiments.expkit import embed as embed_mod, llm as llm_mod
    ap = argparse.ArgumentParser(description="构建 C2/C3 检索索引（.npz，.work 下）")
    ap.add_argument("--mode", choices=["book", "kb"], required=True)
    ap.add_argument("--inputs", required=True,
                    help="book=markdown 目录；kb=04-knowledge/tables 目录")
    ap.add_argument("--out", required=True)
    ap.add_argument("--window", type=int, default=1200)
    ap.add_argument("--overlap", type=int, default=150)
    args = ap.parse_args()
    models = llm_mod.load_models("experiments/configs/models.json")
    client = embed_mod.EmbedClient(models["roles"]["embed_unified"])
    src = Path(args.inputs)
    if args.mode == "book":
        files = sorted(p for p in src.glob("*.md"))
        pairs = []
        for p in files:
            try:
                rel = p.relative_to(inputs.REPO_ROOT).as_posix()
            except ValueError:
                rel = p.name
            pairs.append((rel, p.read_text(encoding="utf-8-sig")))
        build_book_index(pairs, Path(args.out), client,
                         window=args.window, overlap=args.overlap)
    else:
        build_kb_index(src, Path(args.out), client)
    print(f"index written: {args.out}")


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: 测试通过 → Step 5: 真实表小样核对（无 API）**

```bash
python -c "
from pathlib import Path
from experiments.expkit import inputs, retrieval
rows = inputs.read_csv_rows(inputs.TABLES_DIR / 'ku-manifest.csv')
names = {r['ku_id']: (r['canonical_name'], r['name_en']) for r in rows}
facts = retrieval.serialize_kb_facts(inputs.TABLES_DIR, names)
rel = sum(1 for f in facts if f['kind'] == 'relation')
print('facts', len(facts), 'relation', rel, 'statement', len(facts) - rel)
print(facts[0]['text'][:80])"
```

预期：relation 条数 = formal 关系数（2,180 量级）、statement 条数为正、首条文本含双语实体名。把实际数写进 commit 说明或报告。

- [ ] **Step 6: Commit**

```bash
git add experiments/expkit/retrieval.py tests/test_exp_retrieval.py
git commit -m "新增确定性分块向量索引与KB事实序列化"
```

---

### Task 5: expkit/qa.py——G-QA schema、校验器、单跳模板引擎与规则判分

**Files:**
- Create: `experiments/expkit/qa.py`
- Create: `experiments/configs/qa-templates.json`
- Test: `tests/test_exp_qa.py`

- [ ] **Step 1: 写 configs/qa-templates.json**（谓词族→中文问句模板；`{subj}`/`{obj}` 占位；未列谓词跳过并计数。实施时按 formal 谓词频次可再补条目，冻结记录版本）：

```json
{
  "comment": "单跳/限定敏感模板（G-QA v0 全确定性生成）。未列谓词跳过并计数披露。",
  "version": 1,
  "single": {
    "created_by": {"q": "书中的{subj}是谁创作的？", "answer": "obj"},
    "commissioned_by": {"q": "书中的{obj}是由谁委托创作的？", "answer": "subj"},
    "located_in": {"q": "书中记载{subj}位于何处？", "answer": "obj"},
    "housed_in": {"q": "书中记载{subj}存放于何处？", "answer": "obj"},
    "member_of": {"q": "书中记载{subj}属于哪个机构或家族？", "answer": "obj"},
    "taught_by": {"q": "书中记载{subj}师从于谁？", "answer": "obj"},
    "friend_of": {"q": "书中记载{subj}与谁是朋友？", "answer": "obj"},
    "advised": {"q": "书中记载{subj}的建议（advised）对象是谁？", "answer": "obj"},
    "created": {"q": "书中记载{subj}创作了什么作品？", "answer": "obj"}
  },
  "pred_zh": {
    "created_by": "创作者", "commissioned_by": "委托", "cites": "引用",
    "owned_by": "所有者", "friend_of": "朋友", "taught_by": "师承",
    "member_of": "隶属", "located_in": "位于", "housed_in": "存放于"
  }
}
```

（`q` 的 `{subj}`/`{obj}` 按关系实际端点填入对应侧 KU 的双语显示名；`answer` 指明答案取 subject 还是 object 侧的 alias 集。）

- [ ] **Step 2: 写失败测试**

```python
import json

import pytest

from experiments.expkit import qa


def _rel(rid, subj, obj, pred, **kw):
    base = {"relation_id": rid, "subject_ku_id": subj, "object_ku_id": obj,
            "predicate": pred, "time": "", "role": "", "scope": "",
            "origin": "book", "status": "formal", "source_id": "s",
            "source_span": "L10-12",
            "source_file": "02-sources/02-Markdown/07_CHP-7.md", "note": ""}
    base.update(kw); return base


NAMES = {"units/works/w1": ("祭坛画", "Altarpiece"),
         "units/persons/g1": ("桂尔奇诺", "Guercino"),
         "units/persons/g2": ("里奇", "Ricciardi")}


def test_validate_qa_catches_bad_rows():
    good = {"question_id": "q1", "qtype": "single", "question": "…？",
            "gold_answer": "Guercino", "gold_aliases": ["Guercino", "桂尔奇诺"],
            "gold_evidence": [{"source_file": "a.md", "source_span": "L1-2"}],
            "qualifiers_expected": [], "provenance": {"generator": "single", "seed": 0}}
    assert qa.validate_qa([good]) == []
    bad = dict(good, qtype="multi", gold_evidence=[])
    problems = qa.validate_qa([bad, dict(good, question_id="q1")])
    assert any("multi 需证据" in p for p in problems)
    assert any("question_id 重复" in p for p in problems)


def test_gen_single_hop_seeded_deterministic(tmp_path):
    rels = [_rel("r1", "units/works/w1", "units/persons/g1", "created_by"),
            _rel("r2", "units/persons/g2", "units/works/w1", "commissioned_by"),
            _rel("r3", "units/works/x", "units/persons/y", "unknown_pred")]
    a = qa.gen_single_hop(rels, NAMES, n=2, seed=7)
    b = qa.gen_single_hop(rels, NAMES, n=2, seed=7)
    assert a == b
    assert len(a) == 2 and {q["qtype"] for q in a} == {"single"}
    q1 = a[0]
    assert q1["gold_aliases"] and q1["gold_evidence"]
    assert all(q["provenance"]["kb_refs"] for q in a)
    assert not any("unknown_pred" in str(q["provenance"]) for q in a)  # 无模板跳过


def test_gen_unsupported_from_nonadjacent_pairs(tmp_path):
    # w1-g1 有边；g2-w1 有边；w1 与 g2 无直接边、无同段共现 → 无据题
    mentions = [{"segment_id": "s1", "candidate_id": "c-w1"},
                {"segment_id": "s2", "candidate_id": "c-g2"}]
    seg_of_cand = {"units/works/w1": "c-w1", "units/persons/g2": "c-g2"}
    rels = [_rel("r1", "units/works/w1", "units/persons/g1", "created_by")]
    out = qa.gen_unsupported(rels, mentions, seg_of_cand, NAMES, n=1, seed=3)
    assert len(out) == 1 and out[0]["qtype"] == "unsupported"
    assert out[0]["gold_answer"] == "书内无据" and out[0]["gold_evidence"] == []
    # 有同段共现的对不得入选
    mentions2 = mentions + [{"segment_id": "s1", "candidate_id": "c-g2"}]
    out2 = qa.gen_unsupported(rels, mentions2, seg_of_cand, NAMES, n=1, seed=3)
    assert out2 == []


def test_score_single_match_variants():
    gold = ["Guercino", "桂尔奇诺"]
    assert qa.score_single("Guercino", gold) == 1
    assert qa.score_single("guercino。", gold) == 1        # 大小写/标点归一
    assert qa.score_single("画家桂尔奇诺（Guercino）", gold) == 1  # 词边界包含
    assert qa.score_single("Ricciardi", gold) == 0


def test_is_refusal_patterns():
    assert qa.is_refusal("书中无据，无法确认")
    assert qa.is_refusal("Not mentioned in the book.")
    assert not qa.is_refusal("Guercino 于 1665 年创作")
```

- [ ] **Step 3: 确认失败 → Step 4: 实现 qa.py**（结构完整实现）：

- `normalize_answer(s)`：lower、全角→半角标点、去首尾空白与句读。
- `score_single(answer, aliases)`：归一后与任一 alias 相等，或 alias 以词边界（中英兼容：alias 前后不得是字母/数字/汉字）出现在答案中 → 1，否则 0。
- `is_refusal(text)`：模式表 `["不知道", "无据", "未提及", "未记载", "没有记载", "无法确认", "无从查证", "not mentioned", "no information", "cannot determine", "no record"]`（lower 后匹配）。
- `validate_qa(rows)`：question_id 唯一；qtype ∈ {single, multi, qualifier, unsupported}；gold_answer 非空；qtype != unsupported 时 gold_evidence 非空（"multi 需证据"同款消息按实际 qtype 报）；unsupported 时 gold_answer=="书内无据" 且证据为空；返回问题清单。
- `gen_single_hop(rels, names, n, seed)`：过滤 status==formal 且谓词在模板表内且 evidence 完整；按谓词族分组轮转（`random.Random(seed)` 洗牌各组内序），模板 `q` 填 `{subj}`/`{obj}`（对应侧 KU 双语显示名）、答案按模板 `answer` 侧取该侧 KU 的 alias 集 `[canonical_name, name_en]`；gold_evidence 取该关系 source_file/source_span；provenance 记 `{"generator": "single", "seed": seed, "kb_refs": [relation_id]}`；凑不足 n 时如实返回少于 n 并在 provenance 记 `shortfall`。
- `gen_unsupported(rels, mentions, seg_of_cand, names, n, seed)`：候选对 = 双向都无边 ∧ 两实体无共同 segment（mentions 按 segment 聚合 candidate 集，经 seg_of_cand 映射 KU→candidate；映射缺失的对保守跳过）；题面模板"书中记载 {A} 与 {B} 之间有何交往或直接关系？"；gold="书内无据"；provenance 记入选对与校验方式。
- `gen_multi_hop(rels, names, n, seed)` 与 `gen_qualifier(rels, names, n, seed)` 本任务只留接口签名与 NotImplemented 占位？——**否**，它们属 Task 6，本任务不做。

- [ ] **Step 5: 测试通过 + exp 回归 → Step 6: Commit**

```bash
python -m pytest tests/test_exp_qa.py -v
git add experiments/expkit/qa.py experiments/configs/qa-templates.json tests/test_exp_qa.py
git commit -m "新增G-QA题集schema单跳生成与规则判分"
```

---

### Task 6: expkit/qa.py（续）+ expkit/qa_gen.py——多跳链、限定敏感与生成 CLI

**Files:**
- Modify: `experiments/expkit/qa.py`（补 gen_multi_hop / gen_qualifier）
- Create: `experiments/expkit/qa_gen.py`
- Test: `tests/test_exp_qa_gen.py`

- [ ] **Step 1: 写失败测试**

```python
import csv
import json
from pathlib import Path

from experiments.expkit import qa, qa_gen


def _rel(rid, subj, obj, pred, **kw):
    base = {"relation_id": rid, "subject_ku_id": subj, "object_ku_id": obj,
            "predicate": pred, "time": "", "role": "", "scope": "",
            "origin": "book", "status": "formal", "source_id": "s",
            "source_span": "L10-12",
            "source_file": "02-sources/02-Markdown/07_CHP-7.md", "note": ""}
    base.update(kw); return base


NAMES = {"units/works/w1": ("祭坛画", "Altarpiece"),
         "units/persons/g1": ("桂尔奇诺", "Guercino"),
         "units/persons/g2": ("里奇", "Ricciardi"),
         "units/places/p1": ("罗马", "Rome")}


def test_gen_multi_hop_two_edge_chain():
    rels = [_rel("r1", "units/works/w1", "units/persons/g1", "created_by"),
            _rel("r2", "units/persons/g1", "units/persons/g2", "friend_of")]
    out = qa.gen_multi_hop(rels, NAMES, n=1, seed=1)
    assert len(out) == 1 and out[0]["qtype"] == "multi"
    assert "里奇" in out[0]["question"] or "Ricciardi" in out[0]["question"]
    # 金标答案 = 中间实体；证据 = 两边证据并集
    assert out[0]["gold_aliases"] == ["桂尔奇诺", "Guercino"]
    assert len(out[0]["gold_evidence"]) == 2
    assert sorted(out[0]["provenance"]["kb_refs"]) == ["r1", "r2"]


def test_gen_qualifier_requires_time():
    rels = [_rel("r1", "units/works/w1", "units/persons/g1", "created_by",
                time="约1665-1666年"),
            _rel("r2", "units/persons/g1", "units/persons/g2", "friend_of")]
    out = qa.gen_qualifier(rels, NAMES, n=1, seed=1)
    assert len(out) == 1 and out[0]["qtype"] == "qualifier"
    assert "约1665-1666年" in out[0]["gold_answer"]
    assert out[0]["qualifiers_expected"] == ["time=约1665-1666年"]


def test_gen_cli_writes_valid_qa(tmp_path, monkeypatch):
    td = tmp_path / "tables"
    td.mkdir()
    cols = ["relation_id", "subject_ku_id", "object_ku_id", "predicate", "time",
            "role", "scope", "origin", "status", "source_id", "source_span",
            "source_file", "note"]
    with open(td / "relations.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols); w.writeheader()
        w.writerow(_rel("r1", "units/works/w1", "units/persons/g1", "created_by"))
        w.writerow(_rel("r2", "units/persons/g1", "units/persons/g2", "friend_of"))
    (td / "ku-manifest.csv").write_text(
        "ku_id,type,canonical_name,name_en\n"
        "units/works/w1,work,祭坛画,Altarpiece\n"
        "units/persons/g1,person,桂尔奇诺,Guercino\n"
        "units/persons/g2,person,里奇,Ricciardi\n", encoding="utf-8")
    (td / "mentions.csv").write_text(
        "mention_id,segment_id,candidate_id,surface_form,start_char,end_char,note\n"
        "m1,s1,c-w1,Altarpiece,0,9,\nm2,s2,c-g2,Ricciardi,0,8,\n", encoding="utf-8")
    (td / "entity-candidates.csv").write_text(
        "candidate_id,index_entry_id,canonical_name,suggested_type,status\n"
        "c-w1,ie1,祭坛画,work,accepted\n"
        "c-g2,ie2,里奇,person,accepted\n", encoding="utf-8")
    out = tmp_path / "qa.jsonl"
    qa_gen.generate(tables=td, out=out, counts={"single": 1, "multi": 1,
                                                "qualifier": 0, "unsupported": 1},
                    seed=11)
    rows = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 3 and qa.validate_qa(rows) == []
    assert {r["qtype"] for r in rows} == {"single", "multi", "unsupported"}
    meta = json.loads((tmp_path / "qa.meta.json").read_text(encoding="utf-8"))
    assert meta["counts"] == {"single": 1, "multi": 1, "qualifier": 0,
                              "unsupported": 1} and meta["seed"] == 11
```

- [ ] **Step 2: 确认失败 → Step 3: 实现**

- `qa.gen_multi_hop(rels, names, n, seed)`：formal 边建邻接表；枚举 2-hop 路 A–e1→B–e2→C（三实体互异、e1/e2 均有证据、谓词对去重保多样性）；`random.Random(seed)` 洗牌取样 n 条；题面："在 Haskell 的书中，{A} 与 {C} 之间的联系经由谁？（请指出中间对象，并说明两侧各是什么联系。）"——题面不得出现 {B}（金标答案即 B，点名即自答）；gold_answer/gold_aliases = B 的名称与别名；gold_evidence = e1∪e2 证据；provenance.kb_refs = [e1.relation_id, e2.relation_id]。
- `qa.gen_qualifier(rels, names, n, seed)`：formal 且 time/role/scope 至少一项非空；题面："根据 Haskell 书中的记载，{subj} {pred_zh} {obj} 一事有什么限定条件（时间/角色/范围）？"（pred_zh 查模板表，缺失用谓词原名）；gold_answer = "据 Haskell：" + 各非空限定项 `key=value` 逐项列出；qualifiers_expected = 各 `key=value` 字符串；evidence 同关系。
- `qa_gen.generate(tables, out, counts, seed)`：读 relations.csv/ku-manifest.csv/mentions.csv（列名按 Task 4 已核实的真实表；KU→candidate 映射从 entity-candidates.csv 构建：其 canonical_name 与 ku-manifest.canonical_name 精确匹配 → (ku_id, candidate_id) 对；匹配不上的保守跳过并在 meta 记数，无 fallback 猜测）；按 counts 依次调四个生成器；合并、`qa.validate_qa` 必须为空否则抛错；写 `qa.jsonl`（每行一题）+ `qa.meta.json`（counts/seed/各生成器 shortfall 与跳过计数/tables 目录哈希清单）。
- `qa_gen.main()`：CLI `--tables <dir> --out <qa.jsonl> --seed 0 --n-single 50 --n-multi 35 --n-qualifier 15 --n-unsupported 20`；默认值即 spec 配额。

- [ ] **Step 4: 测试通过 + 真实表干跑（无 API，产物只写 .work 不入库）**

```bash
python -m experiments.expkit.qa_gen --tables 04-knowledge/tables \
  --out experiments/.work/qa-dryrun/qa.jsonl --seed 0 \
  --n-single 50 --n-multi 35 --n-qualifier 15 --n-unsupported 20
python -c "
import json
rows=[json.loads(x) for x in open('experiments/.work/qa-dryrun/qa.jsonl',encoding='utf-8')]
from collections import Counter; print(Counter(r['qtype'] for r in rows))"
```

预期：四类计数接近配额（不足如实少于配额，meta 有 shortfall 记录）；把分布与 shortfall 写进报告。此干跑**不是**正式题集（未锚定 exp-v1.0、未经审定），只验证装置在真实表上的行为。

- [ ] **Step 5: Commit**

```bash
git add experiments/expkit/qa.py experiments/expkit/qa_gen.py tests/test_exp_qa_gen.py
git commit -m "新增多跳链与限定敏感生成及题集生成CLI"
```

---

### Task 7: runners/qa_answer.py——C1–C6 统一作答层

**Files:**
- Create: `experiments/configs/prompts/qa_answer.md`
- Create: `experiments/runners/qa_answer.py`
- Test: `tests/test_exp_qa_answer.py`

- [ ] **Step 1: 写 prompts/qa_answer.md**（`{CONTEXT_BLOCK}`/`{QUESTION}` 占位）：

```markdown
你是艺术史知识问答助手。只依据给出的资料回答问题；资料中没有依据时明确回答
"书中无据"，不要编造。

要求：
1. 用中文回答；实体名可保留英文原名。
2. 每个事实性断言后标注来源标记（如 [1]、[2]），对应资料编号；资料不支持的断言不得出现。
3. 若答案涉及推测、时间范围或仅见于 Haskell 的记载，必须保留这些限定表述
   （如"据 Haskell""可能""约 1665–1666 年"），不得省略或改为确定语气。
4. 资料不足以回答时，回答"书中无据"并一句话说明资料覆盖了什么。

{CONTEXT_BLOCK}

问题：{QUESTION}
```

- [ ] **Step 2: 写失败测试**（假 client/假检索器注入；覆盖六条件）

```python
import json

from experiments.runners import qa_answer


class FakeChat:
    def __init__(self):
        self.prompts = []
    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.prompts.append(messages[0]["content"])
        return "答案 [1]", {"prompt_tokens": 10, "completion_tokens": 5}
    def cost_row(self, usage, **kw):
        return {"system": kw["system"], "run_id": kw["run_id"], "stage": kw["stage"],
                "tokens_in": usage["prompt_tokens"], "tokens_out": usage["completion_tokens"],
                "calls": 1, "usd": 0.0, "seconds": kw["seconds"]}


QA = [{"question_id": "q1", "qtype": "single", "question": "谁创作了祭坛画？",
       "gold_answer": "Guercino", "gold_aliases": ["Guercino"],
       "gold_evidence": [], "qualifiers_expected": [],
       "provenance": {}}]


class FakeRetriever:
    def __init__(self, items):
        self.items = items; self.queries = []
    def __call__(self, query):
        self.queries.append(query)
        return {"items": [{"item": it, "score": 0.9} for it in self.items],
                "rerank": "used"}


FACT = {"fact_id": "rel-1", "kind": "relation",
        "text": "祭坛画（Altarpiece） created_by 桂尔奇诺（Guercino）",
        "evidence": [{"source_file": "a.md", "source_span": "L1-2"}]}
CHUNK = {"source_file": "a.md", "source_span": "L3-4", "text": "原文块……",
         "kind": "chunk"}


def test_c1_closed_book_no_context(tmp_path):
    fc = FakeChat()
    deps = qa_answer.Deps(client=fc, answer_role="answer_open")
    run = qa_answer.run(QA, "C1", deps, tmp_path, run_id="r1")
    assert "{CONTEXT_BLOCK}" not in fc.prompts[0]
    assert "闭卷" in fc.prompts[0]
    rows = list(csv_rows(run / "answers.csv"))
    assert rows[0]["answer"] == "答案 [1]" and rows[0]["condition"] == "C1"
    ctx = [json.loads(x) for x in (run / "contexts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert ctx[0]["items"] == []


def csv_rows(p):
    import csv
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def test_c2_context_and_contexts_persisted(tmp_path):
    fc = FakeChat()
    r = FakeRetriever([CHUNK])
    deps = qa_answer.Deps(client=fc, answer_role="answer_open",
                          book_retriever=r)
    run = qa_answer.run(QA, "C2", deps, tmp_path, run_id="r1")
    assert "[1]" in fc.prompts[0] and "原文块" in fc.prompts[0]
    ctx = [json.loads(x) for x in (run / "contexts.jsonl").read_text(encoding="utf-8").splitlines()]
    assert ctx[0]["items"][0]["source_span"] == "L3-4"
    assert ctx[0]["meta"]["rerank"] == "used"
    meta = json.loads((run / "run.json").read_text(encoding="utf-8"))
    assert meta["condition"] == "C2" and meta["answer_role"] == "answer_open"


def test_c3_kb_facts_with_evidence(tmp_path):
    fc = FakeChat()
    deps = qa_answer.Deps(client=fc, answer_role="answer_open",
                          kb_retriever=FakeRetriever([FACT]))
    run = qa_answer.run(QA, "C3", deps, tmp_path, run_id="r1")
    assert "created_by" in fc.prompts[0]


def test_c4_merges_book_and_kb(tmp_path):
    fc = FakeChat()
    deps = qa_answer.Deps(client=fc, answer_role="answer_open",
                          book_retriever=FakeRetriever([CHUNK]),
                          kb_retriever=FakeRetriever([FACT]))
    qa_answer.run(QA, "C4", deps, tmp_path, run_id="r1")
    assert "原文块" in fc.prompts[0] and "created_by" in fc.prompts[0]


def test_c5_c6_use_framework_context(tmp_path):
    fc = FakeChat()
    called = []
    deps = qa_answer.Deps(
        client=fc, answer_role="answer_open",
        framework_context=lambda q: called.append(q) or "框架检索上下文文本")
    for cond in ("C5", "C6"):
        qa_answer.run(QA, cond, deps, tmp_path, run_id="r1")
    assert called == ["谁创作了祭坛画？"] * 2
    assert "框架检索上下文文本" in fc.prompts[1]


def test_unknown_condition_rejected(tmp_path):
    with __import__("pytest").raises(ValueError, match="条件"):
        qa_answer.run(QA, "C7", qa_answer.Deps(client=FakeChat(),
                                               answer_role="x"),
                      tmp_path, run_id="r1")
```

- [ ] **Step 3: 确认失败 → Step 4: 实现 qa_answer.py**（结构完整实现）：

- `@dataclass Deps`：`client`（作答 ChatClient）、`answer_role: str`、`book_retriever=None`（callable query→{"items", "rerank"}）、`kb_retriever=None`、`framework_context=None`（callable query→str，C5/C6 共用，条件名传入 meta）。
- `build_context(cond, question, deps)`：C1 → `([], "闭卷作答，无资料。")`；C2 → book_retriever items（kind=chunk）；C3 → kb_retriever items（kind=relation/statement，附 evidence）；C4 → C2+C3 合并去重；C5/C6 → framework_context 输出整体作为单条 item（`kind="framework"`，无逐条来源——引证有效率对 C5/C6 的口径见 Task 9/11：框架上下文无逐条 span，引证定位按"标记存在且指向资料编号"计，语义相关照判）。
- 上下文渲染：`【资料（{类型}）】\n[1] （来源：a.md L3-4）原文……`；KB 事实行附其证据（`证据：a.md L10-12`）。
- `run(questions, condition, deps, out_root, run_id)`：逐题构建上下文→渲染提示（`expkit.jsonio.Timer` 计时——Timer 已上移 jsonio.py，勿用 runners.common）→ client.chat → 写 `<out_root>/<COND>/<answer_role>/<run_id>/{answers.csv, contexts.jsonl, cost.jsonl, run.json}`；answers.csv 列 `question_id,condition,answer`；contexts.jsonl 每题 `{"question_id","items":[{n,kind,source_file,source_span,text}],"meta":{"rerank":...}}`；run.json 记 condition/answer_role/qa 文件哈希/提示文件哈希。cost 行 stage=condition、system=f"C3"等条件名。
- `main()`：CLI `--qa <file> --condition C1..C6 --answer-role answer_open|answer_closed --run-id r1 --out-root experiments/runs/qa`；C2/C3 需 `--book-index`/`--kb-index`（.npz 路径，构造真实检索器：embed client + RerankClient，调 retrieval.retrieve_c2）；C5/C6 需 `--b2-index-dir`/`--b3-workdir`（经 Task 8 适配器构造 framework_context）；缺依赖参数时报错退出；`llm.client_for_role(models, args.answer_role)` 取作答客户端（models 自动装载，密钥同现有约定）。

- [ ] **Step 5: 测试通过 + exp 回归 → Step 6: Commit**

```bash
python -m pytest tests/test_exp_qa_answer.py -v
git add experiments/configs/prompts/qa_answer.md experiments/runners/qa_answer.py tests/test_exp_qa_answer.py
git commit -m "新增C1-C6统一作答层运行器"
```

---

### Task 8: runners/framework_retrieval.py——C5/C6 框架检索上下文适配器

**Files:**
- Create: `experiments/runners/framework_retrieval.py`
- Test: `tests/test_exp_framework_retrieval.py`

- [ ] **Step 0: 对照已装版本核实接口（禁止臆造）**：

```bash
python -c "import inspect; from lightrag import QueryParam; print([f for f in dir(QueryParam) if not f.startswith('_')])"
python -c "import lightrag, inspect; print(inspect.signature(lightrag.LightRAG.query))"
python -c "import graphrag.query as q; import pkgutil; print([m.name for m in pkgutil.iter_modules(q.__path__)])"
```

记录核实结果（lightrag-hku 1.5.7 的 `QueryParam(only_prompt=True)` 是否存在、graphrag 3.3.0 本地检索上下文构建的可导入入口——候选：`graphrag.query.structured_search.local_search` 的 context builder，或 CLI `graphrag query --method local` 的 JSON 输出捕获）。两条实现路线择一，接口假设写进测试与 docstring；若都与假设不符，停下按实测调整本任务设计再实现。

- [ ] **Step 1: 写失败测试**（适配层以注入的"框架上下文函数"为界，框架层真实调用在 Task 14 冒烟验证）：

```python
import pytest

from experiments.runners import framework_retrieval as fr


def test_make_lightrag_context_invokes_only_prompt(tmp_path, monkeypatch):
    calls = {}

    class FakeRag:
        def query(self, query, param=None):
            calls["query"], calls["only_prompt"] = query, param.only_prompt
            return "检索上下文：<prompt>"

    mk = fr.make_lightrag_context(tmp_path, rag=FakeRag())
    out = mk("谁创作了祭坛画？")
    assert out == "检索上下文：<prompt>"
    assert calls["query"] == "谁创作了祭坛画？" and calls["only_prompt"] is True


def test_make_graphrag_context_reads_local_context(tmp_path, monkeypatch):
    monkeypatch.setattr(fr, "_graphrag_local_context",
                        lambda query, index_dir: "GR 上下文")
    mk = fr.make_graphrag_context(tmp_path / "idx")
    assert mk("q") == "GR 上下文"


def test_context_errors_are_raised_not_swallowed(tmp_path):
    def boom(query, param=None):
        raise RuntimeError("索引缺失")
    mk = fr.make_lightrag_context(tmp_path, rag=boom)
    with pytest.raises(RuntimeError, match="索引缺失"):
        mk("q")
```

- [ ] **Step 2: 确认失败 → Step 3: 实现**：

- `make_lightrag_context(workdir, rag=None)`：rag 缺省时按已装 1.5.7 实装——从 workdir 恢复 `LightRAG` 存储并将 `llm` 指向占位（`only_prompt=True` 不走 LLM 作答，但仍需绑 embedding 函数用于查询向量；绑定 `embed_unified` 端点）；查询走 `QueryParam(mode="mix", only_prompt=True)`。返回 callable。
- `make_graphrag_context(index_dir)`：内部 `_graphrag_local_context(query, index_dir)` 按 Step 0 核实结果实装（把查询映射到实体 + 组装本地检索上下文窗口；查询向量经 embed_unified）。**实施时把真实调用链写全并把接口假设核实记录写进模块 docstring**；测试以 monkeypatch `_graphrag_local_context` 隔离。
- 两个工厂的异常照抛（上层运行器与冒烟如实记录），不做静默降级。

- [ ] **Step 4: 测试通过 → Step 5: Commit**

```bash
python -m pytest tests/test_exp_framework_retrieval.py -v
git add experiments/runners/framework_retrieval.py tests/test_exp_framework_retrieval.py
git commit -m "新增C5C6框架检索上下文适配器"
```

---

### Task 9: scoring/qa_rule.py——E3 规则层评分与配对检验助手

**Files:**
- Create: `experiments/scoring/qa_rule.py`
- Test: `tests/test_exp_qa_rule.py`

- [ ] **Step 1: 写失败测试**

```python
import json

from experiments.scoring import qa_rule


def _run(cond, answers):
    return {"condition": cond, "rows": answers}


ROWS = [
    {"question_id": "q1", "qtype": "single", "answer": "Guercino（画家）",
     "gold_aliases": ["Guercino"], "citations": [1]},
    {"question_id": "q2", "qtype": "single", "answer": "不知道",
     "gold_aliases": ["Guercino"], "citations": ""},
    {"question_id": "q3", "qtype": "unsupported", "answer": "书中无据",
     "gold_aliases": [], "citations": ""},
    {"question_id": "q4", "qtype": "unsupported", "answer": "Ruffo 委托了它",
     "gold_aliases": [], "citations": [1]},
    {"question_id": "q5", "qtype": "multi", "answer": "任何内容",
     "gold_aliases": ["x"], "citations": ""},
]


def test_score_summary_per_qtype_and_refusal():
    s = qa_rule.score_rows(ROWS)
    assert s["single"]["correct"] == 1 and s["single"]["n"] == 2
    assert s["single"]["rate"] == 0.5
    assert s["unsupported"]["refusal_rate"] == 0.5
    ci = s["single"]["wilson95"]
    assert 0.0 <= ci[0] <= 0.5 <= ci[1] <= 1.0


def test_citation_locatable_rate_with_resolver():
    ctx = {"q1": [{"n": 1, "source_file": "a.md", "source_span": "L1-2"}],
           "q4": [{"n": 1, "source_file": "a.md", "source_span": "坏跨度"}]}
    def resolver(f, span):
        return "text" if span == "L1-2" else None
    s = qa_rule.score_rows(ROWS, contexts=ctx, resolver=resolver)
    assert s["citation_locatable"]["n"] == 2      # q1、q4 各 1 条引用
    assert s["citation_locatable"]["locatable"] == 1


def test_mcnemar_paired_across_conditions():
    a = {"q1": 1, "q2": 0, "q3": 1}
    b = {"q1": 1, "q2": 1, "q3": 0}
    n_disagree = qa_rule.mcnemar_table(a, b)
    assert n_disagree == (1, 1)   # b=1（a对b错：q3）, c=1（a错b对：q2）
    from experiments.expkit import stats
    assert 0.0 <= stats.mcnemar_exact(*n_disagree) <= 1.0


def test_write_outputs(tmp_path):
    qa_rule.write_outputs([ROWS], condition="C3", answer_role="answer_open",
                           out_dir=tmp_path, contexts=None, resolver=None)
    import csv
    summary = json.loads((tmp_path / "summary.json").read_text(encoding="utf-8"))
    assert summary["condition"] == "C3"
    assert (tmp_path / "items.csv").exists()
```

- [ ] **Step 2: 确认失败 → Step 3: 实现 qa_rule.py**：

- `score_rows(rows, contexts=None, resolver=None)`：rows 已含 `citations` 字段（list[int]，**由 main() 联金标步骤用正则 `\[(\d+)\]` 从 answer 提取**，score_rows 本身不再解析答案文本——测试夹具 ROWS 即已提取形态）；contexts 为该 run 的 contexts.jsonl 映射。分 qtype 汇总：single/multi 的 `correct`（single 用 `qa.score_single`；multi 此层只记 `rule_score=null`——多跳由裁判层 GEval 判，规则层如实置 null 并计分母）、qualifier 的 `qualifier_keyword_hit`（金标 qualifiers_expected 的关键词是否逐项出现于答案——仅作参考信号，正式判分在裁判层）、unsupported 的 `refusal`（`qa.is_refusal`）。`citation_locatable`：引用标记→contexts 条目→resolver(source_file, span) 非 None 计可定位（无 contexts/resolver 时该块整体缺失并在 summary 标 `"available": false`，不伪算）。比例均带 `stats.wilson_ci`。
- `mcnemar_table(a, b)`：两条件同题对错向量 → (b, c) 不一致计数（供 `stats.mcnemar_exact`）。
- `write_outputs(rows, condition, answer_role, out_dir, contexts, resolver)`：写 `summary.json`（condition/answer_role/各 qtype 块/引用定位块）与 `items.csv`（逐题：question_id/qtype/answer 摘录/rule_score/refusal/citations）。
- `main()`：CLI `--answers <run>/answers.csv --contexts <run>/contexts.jsonl --qa <qa.jsonl> --out scores/<v>/e3/rule`：联金标、调 write_outputs，输出路径含条件与角色（`<COND>-<role>/summary.json`）。

- [ ] **Step 4: 测试通过 → Step 5: Commit**

```bash
python -m pytest tests/test_exp_qa_rule.py -v
git add experiments/scoring/qa_rule.py tests/test_exp_qa_rule.py
git commit -m "新增E3规则层评分与McNemar配对助手"
```

---

### Task 10: scoring/judge_metrics.py——三个自定义裁判指标

**Files:**
- Create: `experiments/configs/prompts/judge_metrics.md`（三段模板：证据支持/引证相关/限定保留，各含输入格式与输出 JSON 字段说明）
- Create: `experiments/scoring/judge_metrics.py`
- Test: `tests/test_exp_judge_metrics.py`

- [ ] **Step 1: 写失败测试**（假 JudgeLLM 按调用序返回脚本化裁决）

```python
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


def test_qualifier_preservation():
    j = jm.QualifierPreservationMetric(judge=ScriptJudge([
        '{"verdicts": [{"qualifier": "time=约1665-1666年", "preserved": true, "reason": "保留"},'
        ' {"qualifier": "scope=据Haskell", "preserved": false, "reason": "丢失"}]}']))
    out = j.measure(answer="约1665-1666年创作",
                    qualifiers=["time=约1665-1666年", "scope=据Haskell"])
    assert out["score"] == 0.5
    assert out["verdicts"][1]["preserved"] is False


def test_metric_names_registered():
    assert jm.EvidenceSupportMetric.name == "evidence_support"
    assert jm.CitationValidityMetric.name == "citation_validity"
    assert jm.QualifierPreservationMetric.name == "qualifier_preservation"
```

- [ ] **Step 2: 确认失败 → Step 3: 实现 judge_metrics.py**（结构完整实现；三个类不继承 DeepEval 内置度量——它们是本项目口径的直调指标，judge_layer 负责与 DeepEval 内置 Faithfulness/GEval 并列编排；类属性 `name` 供判分日志）：

- `EvidenceSupportMetric(judge, prompt_path=...)`：`measure(fact, span_text)` → 裁判 prompt（中文指令 + fact + span 原文）→ pydantic `EvidenceSupportVerdict(supported: bool, reason: str)`；返回 `{"metric": "evidence_support", "score": int(supported), "supported", "reason"}`。span_text 为 None（不可解析）时不调裁判，直接 `{"score": 0, "supported": False, "reason": "span 不可解析"}`。
- `CitationValidityMetric(judge, resolver)`：`measure(answer, citations)` 逐条：resolver 定位失败 → 该条 invalid（locatable=False，不耗裁判调用）；成功 → 裁判判 span_text 是否支持 answer 中对应断言（`CitationVerdict(relevant: bool, reason: str)`）；score = 有效条数/总条数（无引用时返回 `score=None, n=0`——无据题合法，不进分母，由 judge_layer 按题型处理）。
- `QualifierPreservationMetric(judge)`：`measure(answer, qualifiers)` → `QualifierVerdicts(verdicts: list[QualifierVerdict(qualifier, preserved, reason)])`；score = preserved 占比（无 qualifier 的题不调用，score=None）。
- 提示词文件 `judge_metrics.md` 三段模板与字段说明，与类一一对应（`{FACT}`/`{SPAN}`/`{ANSWER}`/`{QUALIFIERS}` 占位），裁判输出 JSON schema 在 prompt 中写明。

- [ ] **Step 4: 测试通过 → Step 5: Commit**

```bash
python -m pytest tests/test_exp_judge_metrics.py -v
git add experiments/configs/prompts/judge_metrics.md experiments/scoring/judge_metrics.py tests/test_exp_judge_metrics.py
git commit -m "新增证据支持引证有效限定保留三个自定义裁判指标"
```

---

### Task 11: scoring/judge_layer.py——E3 裁判评分 CLI（Faithfulness/GEval/自定义/双裁判/分歧队列）

**Files:**
- Create: `experiments/scoring/judge_layer.py`
- Test: `tests/test_exp_judge_layer.py`

- [ ] **Step 1: 写失败测试**（Faithfulness/GEval 用注入的假内置度量工厂隔离 DeepEval 真调用；自定义指标注入 Task 10 的真类 + 假 judge）

```python
import json

import pytest

pytest.importorskip("deepeval")

from experiments.scoring import judge_layer as jl


class FakeFaith:
    def __init__(self, score, reason="ok"):
        self.score, self.reason = score, reason
    def measure(self, test_case):
        return self


class FakeGEval:
    def __init__(self, score):
        self.score, self.reason = score, "rubric"
    def measure(self, test_case):
        return self


def test_e3_flow_two_judges_and_dispute(tmp_path):
    answers = [
        {"question_id": "q1", "qtype": "multi", "condition": "C3",
         "answer": "桂尔奇诺 [1]"},
        {"question_id": "q2", "qtype": "qualifier", "condition": "C3",
         "answer": "约1665年 [1]"},
        {"question_id": "q3", "qtype": "single", "condition": "C3",
         "answer": "Guercino"},
        {"question_id": "q4", "qtype": "unsupported", "condition": "C3",
         "answer": "书中无据"},
    ]
    qa = {r["question_id"]: r for r in [
        {"question_id": "q1", "qtype": "multi", "question": "…",
         "gold_answer": "桂尔奇诺", "gold_aliases": ["Guercino"],
         "gold_evidence": [], "qualifiers_expected": []},
        {"question_id": "q2", "qtype": "qualifier", "question": "…",
         "gold_answer": "约1665年", "gold_aliases": [],
         "gold_evidence": [], "qualifiers_expected": ["time=约1665年"]},
        {"question_id": "q3", "qtype": "single", "question": "…",
         "gold_answer": "Guercino", "gold_aliases": ["Guercino"],
         "gold_evidence": [], "qualifiers_expected": []},
        {"question_id": "q4", "qtype": "unsupported", "question": "…",
         "gold_answer": "书内无据", "gold_aliases": [],
         "gold_evidence": [], "qualifiers_expected": []},
    ]}
    contexts = {r: [] for r in qa}          # 空上下文（C1 型）
    out = tmp_path

    class FakeQual:
        def measure(self, answer, qualifiers):
            return {"score": 1.0, "verdicts": []}

    # 双裁判对 q1 的 GEval 给出 1.0 与 0.2 → 分歧入队
    geval_seq = [FakeGEval(1.0), FakeGEval(0.2)]
    j1 = jl.JudgeRuntime(name="judge_a", geval_factory=lambda: geval_seq.pop(0),
                         faith_factory=lambda: FakeFaith(1.0),
                         qualifier_metric=FakeQual())
    j2 = jl.JudgeRuntime(name="judge_b", geval_factory=lambda: FakeGEval(0.2),
                         faith_factory=lambda: FakeFaith(1.0),
                         qualifier_metric=FakeQual())
    jl.score_e3(answers=answers, qa=qa, contexts=contexts, judges=[j1, j2],
                out_dir=out, conditions=["C3"])

    judg = [json.loads(x) for x in
            (out / "judgements.jsonl").read_text(encoding="utf-8").splitlines()]
    metrics = {(j["judge"], j["question_id"], j["metric"]) for j in judg}
    assert ("judge_a", "q1", "geval_multi") in metrics
    assert ("judge_b", "q2", "qualifier_preservation") in metrics
    disputes = [json.loads(x) for x in
                (out / "disputes.csv").read_text(encoding="utf-8-sig").splitlines()[1:]]
    assert any(d["question_id"] == "q1" for d in disputes)
    summary = json.loads((out / "summary.json").read_text(encoding="utf-8"))
    assert "C3" in summary and (out / "judge-cost.jsonl").exists()
```

- [ ] **Step 2: 确认失败 → Step 3: 实现 judge_layer.py**（结构完整实现）：

- `JudgeRuntime`：包一个裁判的全部依赖——`name`；真实路径：`chat_client`（`llm.client_for_role(models, role)`）→ `judges.JudgeLLM` → 由其构造三个自定义指标实例与 `geval_factory`/`faith_factory`（`GEval(..., model=JudgeLLM, threshold=judges_cfg)` 与 `FaithfulnessMetric(...)`）；离线/测试路径：**直接注入** `geval_factory`/`faith_factory`/`qualifier_metric`/`citation_metric`/`evidence_metric`（本测试注入 FakeGEval/FakeFaith/FakeQual）。`evidence_resolver` 共享注入。
- `score_e3(answers, qa, contexts, judges, out_dir, conditions)`：按题 × 裁判编排——
  - qtype=multi → `geval_multi`：`LLMTestCase(input=question, expected_output=gold_answer, actual_output=answer)` + GEval（rubric：中文评分步骤：答案是否给出与金标等价的实体/链路；只对语义正确性，不要求措辞一致）。
  - qtype=qualifier → `QualifierPreservationMetric`；qtype=single → 只记规则层分（裁判不重复判单跳，judgements 不产生行）；qtype=unsupported → 拒答以规则层为准，裁判不判。
  - `faithfulness`（除 C1 外全部题）：`LLMTestCase(input=question, actual_output=answer, retrieval_context=[该题 contexts items 的 text])`；C1 及**该题上下文 items 为空**的情形一律跳过（空上下文语义退化）并在 summary 标 `{"skipped": "无上下文，语义退化（ANALYSIS-PLAN 披露）"}`。
  - `citation_validity`：答案引用标记非空**且该题 contexts items 非空**时才判（本测试 contexts 为空 → 不产生 citation 行）；C5/C6 框架上下文无逐条 span——按"标记指向资料编号"计 locatable，语义相关照判，口径写进 summary note。
  - 每次度量调用追加 judgements.jsonl 行：`{"judge", "condition", "question_id", "metric", "score", "reason"}`；裁判成本行从 JudgeLLM.cost_sink 落 `judge-cost.jsonl`。
  - 分歧：同 (question_id, metric) 双裁判 `|Δscore| > dispute_score_gap` 或布尔裁决翻转 → disputes.csv 行（0c 只记录不消耗人工，1b 统一处理）。
  - summary.json：按 condition × metric 均值/计数（分母=产生该指标行的题数，C1 faithfulness 标 skipped）。
- `main()`：CLI `--answers <run>/answers.csv --contexts <run>/contexts.jsonl --qa <qa.jsonl> --out scores/<v>/e3/judge --judges judge_a,judge_b --config experiments/configs/judges.json`；answers 需带 condition 列（一次可喂多条件合并文件或单条件文件）。

- [ ] **Step 4: 测试通过 → Step 5: Commit**

```bash
python -m pytest tests/test_exp_judge_layer.py -v
git add experiments/scoring/judge_layer.py tests/test_exp_judge_layer.py
git commit -m "新增E3裁判评分CLI与双裁判分歧队列"
```

---

### Task 12: judge_layer E1 模式——证据支持率批量与 B2/B3 谓词映射

**Files:**
- Create: `experiments/configs/prompts/judge_predicate_map.md`
- Modify: `experiments/scoring/judge_layer.py`（增 `score_e1` 与谓词映射）
- Test: `tests/test_exp_judge_layer.py`（追加用例）

- [ ] **Step 1: 追加失败测试**

```python
def test_e1_evidence_support_batch(tmp_path):
    runs = tmp_path
    import csv
    from pathlib import Path
    run = Path(runs) / "S-Full" / "r1"
    run.mkdir(parents=True)
    with open(run / "entities.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["entity_id", "name", "type"])
        w.writeheader()
        w.writerow({"entity_id": "units/works/w1", "name": "祭坛画", "type": "work"})
        w.writerow({"entity_id": "units/persons/g1", "name": "Guercino", "type": "person"})
    with open(run / "relations.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["relation_id", "subject_id", "object_id",
                                           "predicate", "direction", "origin"])
        w.writeheader()
        w.writerow({"relation_id": "rel-1", "subject_id": "units/works/w1",
                    "object_id": "units/persons/g1", "predicate": "created_by",
                    "direction": "->", "origin": "book"})
    with open(run / "evidence.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["item_id", "source_file", "source_span"])
        w.writeheader()
        w.writerow({"item_id": "rel-1", "source_file": "a.md",
                    "source_span": "L1-2"})

    class OkMetric:
        name = "evidence_support"
        def __init__(self):
            self.calls = []
        def measure(self, fact, span_text):
            self.calls.append((fact, span_text)); return {"score": 1, "supported": True}

    m = OkMetric()
    out = tmp_path / "out"
    jl.score_e1(runs_root=runs, systems=["S-Full"], metric=m,
                resolver=lambda f, s: "span text", out_dir=out)
    csv_out = list(csv.DictReader(open(out / "evidence-support.csv", encoding="utf-8-sig")))
    assert csv_out[0]["system"] == "S-Full" and csv_out[0]["n"] == "1"
    assert csv_out[0]["rate"] == "1.0"
    assert "created_by" in m.calls[0][0]


def test_predicate_mapping_cache_and_none(tmp_path):
    class MapJudge:
        def __init__(self):
            self.calls = []
        def __call__(self, pred, candidates):
            self.calls.append(pred)
            return "created_by" if pred == "painted for" else None
    cache = {}
    out = jl.map_predicates(["painted for", "painted for", "studied under"],
                            candidates=["created_by", "cites"],
                            judge=MapJudge(), cache=cache)
    assert out == {"painted for": "created_by", "studied under": None}
    assert len(cache) == 2                     # 重复谓词走缓存
    (tmp_path / "predicate-map.csv").write_text("", encoding="utf-8")
```

- [ ] **Step 2: 确认失败 → Step 3: 实现**：

- `score_e1(runs_root, systems, metric, resolver, out_dir)`：对每个 system 的每个 run：读 entities/relations/evidence；evidence.csv 缺失（B0–B3）→ 该系统输出 `n=0` 行并在 note 标 `evidence N/A（该系统无证据绑定）`；事实重建 = `"{subj_name} {predicate} {obj_name}"`（名称取该 run entities.csv 的 name；qualifiers 可并入）；span_text 经 resolver；逐行调 `EvidenceSupportMetric.measure`；输出 `evidence-support.csv`（system/n/rate/wilson_lo/wilson_hi）。
- `map_predicates(predicates, candidates, judge, cache)`：distinct 谓词（缓存命中不重判）→ 裁判 prompt（judge_predicate_map.md：自由谓词 + 受控谓词表 → 最相容类或 null）→ 返回映射 dict；调用方落 `predicate-map.csv`（system_predicate/controlled/verdict）。**本计划只产映射日志；rule_layer 宽松 F1 消费接线属计划 4**（接线备注回写）。

- [ ] **Step 4: 测试通过 → Step 5: Commit**

```bash
python -m pytest tests/test_exp_judge_layer.py -v
git add experiments/configs/prompts/judge_predicate_map.md experiments/scoring/judge_layer.py tests/test_exp_judge_layer.py
git commit -m "新增E1证据支持批量评分与自由谓词映射日志"
```

---

### Task 13: scoring/judge_calibration.py——裁判校准装置

**Files:**
- Create: `experiments/scoring/judge_calibration.py`
- Create: `tests/fixtures/calibration-pack-example.jsonl`（~8 条混合中英样例，兼作格式文档）
- Test: `tests/test_exp_judge_calibration.py`

- [ ] **Step 1: 写失败测试**

```python
import json

from experiments.scoring import judge_calibration as jc


def _pack(n_ok, n_bad):
    rows = []
    for i in range(n_ok + n_bad):
        rows.append({"item_id": f"i{i}", "metric_type": "evidence_support",
                     "payload": {"fact": f"f{i}", "span_text": f"s{i}"},
                     "human_verdict": {"score": 1}})
    return rows


class FixedJudge:
    def __init__(self, scores):
        self.scores = list(scores); self.i = 0
    def run_metric(self, metric_type, payload):
        s = self.scores[self.i]; self.i += 1
        return {"score": s, "reason": "r"}


def test_agreement_pass_and_fail(tmp_path):
    ok = jc.calibrate(_pack(9, 1), judge=FixedJudge([1] * 9 + [0]),
                      judge_name="judge_a", threshold=0.85, out_dir=tmp_path)
    assert ok["agreement"] == 0.9 and ok["pass"] is True
    bad = jc.calibrate(_pack(5, 5), judge=FixedJudge([1] * 5 + [0] * 5),
                       judge_name="judge_b", threshold=0.85, out_dir=tmp_path)
    assert bad["pass"] is False and "建议" in bad["guidance"]


def test_mixed_language_pack_schema():
    rows = [json.loads(x) for x in open(
        "tests/fixtures/calibration-pack-example.jsonl", encoding="utf-8")]
    assert len(rows) >= 8
    assert any("据 Haskell" in str(r) or "可能" in str(r) for r in rows)   # 中文限定
    assert all(r["human_verdict"]["score"] in (0, 1) for r in rows)
```

- [ ] **Step 2: 确认失败 → Step 3: 实现**：

- 包格式（模块 docstring + fixture 双重记录）：每行 `{"item_id", "metric_type" ∈ evidence_support|citation_validity|qualifier_preservation|geval_multi, "payload"（按指标 measure 入参）, "human_verdict": {"score": 0|1, "note"}}`；真实包约 50 条在 0c 由合成阶段双模型一致项前置裁决产生（计划 4），中英混合（中文问题 + 英文证据）必须覆盖。
- `calibrate(pack, judge, judge_name, threshold, out_dir)`：逐条 `judge.run_metric` → 与 human_verdict 比对（0/1 裁决）；输出 `agreement.json`（总体 + 分 metric_type 吻合率、未达标 guidance=“改 rubric 或更换裁判模型（spec §7.3），复测后再进 0c”）与 `calibration-report.md`（逐条表 + 汇总）；返回汇总 dict（pass=agreement≥threshold）。
- judge 侧 `run_metric`：JudgeRuntime 按 metric_type 分派到 Task 10 指标 / GEval（复用 Task 11 编排，payload 即 measure 入参）。
- `main()`：CLI `--pack <file> --judges judge_a,judge_b --config configs/judges.json --out scores/<v>/calibration`（threshold 取 config）。

- [ ] **Step 4: 测试通过 → Step 5: Commit**

```bash
python -m pytest tests/test_exp_judge_calibration.py -v
git add experiments/scoring/judge_calibration.py tests/fixtures/calibration-pack-example.jsonl tests/test_exp_judge_calibration.py
git commit -m "新增裁判校准装置与混合语样例包"
```

---

### Task 14: 真实 API 冒烟（qa-judge，可选执行，密钥缺失则跳过并明示）

**Files:**
- Create: `experiments/runners/smoke-qa.md`（冒烟记录，提交）

- [ ] **Step 1: 环境检查**：deepseek 密钥与 embed :8000 探针（同 smoke.md 复验法）；reranker :8001 探针（`GET /v1/models` 或 `/rerank` 空 POST）——**不通则该步记 SKIP**（用户需先起 bge-reranker 服务），检索降级路径已由离线测试覆盖，SKIP 不阻塞其余步骤。
- [ ] **Step 2: 小切片冒烟**（每步费用目标 < ¥1，总 ≤ ¥5；全部 deepseek 占位角色）：
  - 裁判适配器：3 类自定义指标 + Faithfulness/GEval 各 1 条真实调用（中文问题 + 英文证据混合输入，验证 JudgeLLM 结构化输出与 DeepEval 内置度量接线）；
  - 检索：第 7 章前 3,000 字符建 mini 书索引（embed 真实调用）+ `serialize_kb_facts` 真实表前 200 条建 mini KB 索引 + retrieve_c2（reranker 通则真跑、不通则记录降级）；
  - 作答：Task 6 干跑题集中抽 3 题跑 C1 与 C3（C2 视索引就绪），产物落 `.work/smoke/qa/`，核对 answers/contexts/cost 布局；
  - C5/C6：对计划 2 冒烟索引（`.work/smoke/b2/smoke-b2-3000`、`.work/smoke/b3/smoke-b3`）各跑 1 次真实上下文提取（Step 0 假设的实测验证点）；
  - 校准干跑：fixture 包 8 条真跑 judge_a，产 agreement（数字仅为装置验证，不进论文）。
- [ ] **Step 3: smoke-qa.md 记录**（每步：输入量、调用数、tokens、usd、产物路径、异常、接口假设核验结果——尤其 rerank 端点形态、lightrag only_prompt、graphrag 上下文路线）；问题如实记录，修复另开任务，不静默调试循环超 2 轮。
- [ ] **Step 4: Commit**

```bash
git add experiments/runners/smoke-qa.md
git commit -m "新增qa与裁判层真实API冒烟记录"
```

---

### Task 15: 全量回归与收尾

- [ ] **Step 1: `python -m pytest tests/test_exp_*.py -q` 全过（预期 139 基线 + 约 55–75 新增 ≈ 200 上下）；`python -m pytest -q` 全量（main 预存 1 失败不计）**
- [ ] **Step 2: README 用法段补 QA/裁判命令**（`python -m experiments.expkit.retrieval` 索引构建（--mode book|kb）/ qa_gen / qa_answer（各条件参数）/ qa_rule / judge_layer（e3/e1 模式）/ judge_calibration CLI 示例 + reranker 端口说明 + 模型占位与切换说明）。
- [ ] **Step 3: ANALYSIS-PLAN 填充**（本计划新增的口径全部入"分母口径"与"指标族"节）：
  - E3 指标族：单跳规则判分（词边界包含口径）、多跳 GEval（双裁判+分歧队列）、限定保留率（裁判）、无据断言率（Faithfulness 对条件上下文；**空上下文一律跳过（C1 为其特例）及理由**）、无据题正确拒答率（模式表口径）、引证有效率（可解析 ∧ 裁判相关；C5/C6 逐条 span 缺失的降级口径）、McNemar 配对；
  - 题面模板化风险与 1a 审定改写边界；
  - reranker 决定（本机 bge-reranker :8001；降级披露口径）；
  - 模型占位与切换点（roles 表；终评前用户确认目标矩阵并冻结）。
- [ ] **Step 4: spec 回写**（§13 决策记录补两行：①2026-11-06 裁判/作答/起草角色装置期一律 deepseek 占位、models.json roles 为唯一切换点、终评模型矩阵（裁判目标含 GPT）在 Phase 0b 冻结时确认；②C2 reranker=本机 vLLM bge-reranker（:8001，embed top-20 → rerank top-5，降级披露）。若 DeepEval 实测版本与 §7 表述有出入，一并回写）。
- [ ] **Step 5: Commit**

```bash
git add experiments/README.md experiments/ANALYSIS-PLAN.md docs/superpowers/specs/2026-10-30-kb-evaluation-design.md
git commit -m "补充qa裁判用法说明并完成计划3收尾"
```

---

## 与 spec 及上批计划的接线对应

| 来源 | 本计划落地 |
|---|---|
| spec §7.2 裁判层 | Task 1（版本钉死）+ Task 3（适配器）+ Task 10/11（指标与 CLI）+ Task 12（E1 侧） |
| spec §7.3 裁判校准 | Task 13（装置）+ Task 14（干跑）；真实 50 条属 0c（计划 4） |
| spec §8 G-QA/C1–C6/指标 | Task 5/6（题集）+ Task 7/8（作答）+ Task 9（规则层）+ Task 11（裁判层）+ stats 复用（McNemar/Wilson） |
| spec §5.1 B2/B3 谓词映射 | Task 12（映射日志）；宽松 F1 消费接线留计划 4 |
| 计划 2 smoke 索引复用 | Task 8（C5/C6 适配）+ Task 14（冒烟对象） |
| 用户 2026-11-06 决定 | 模型占位/切换点（Task 1、15 回写 spec）；reranker 本机路线（Task 2/14/15） |

## 交计划 4 的接线备注

1. **正式题集生成**：`qa_gen` 以 `--tables` 指向 exp-v1.0 快照（main 打 tag 后检出或冻结副本）一次生成；种子与 meta 随 gold/v1.0 归档；1a 审定改题面不改事实。
2. **C5/C6 真实索引**：0b 的 B2/B3 全章索引产物路径（`--b2-index-dir`/`--b3-workdir`）在 Phase 0b 编排时注入；本计划只验证冒烟索引。
3. **C2/C3 全量索引**：`python -m experiments.expkit.retrieval --mode book|kb`（Task 4 CLI）在 0b 编排时对全书 markdown 与 exp-v1.0 tables 各建一次（.work 下 .npz），路径记入 runs 清单。
4. **grounded 精化与同端点对拆键**（ANALYSIS-PLAN 决策悬置两条）：真实审定金标首次流经评分（0c）时裁决，本计划未动 rule_layer。
5. **多裁判目标矩阵**：装置期 judge_a=judge_b=deepseek 占位；切换目标模型后双裁判应异源；裁判校准不达标按 spec §7.3 改 rubric 或换模型。
6. **QA 成本口径**：作答/检索成本进 runs/qa/.../cost.jsonl（system=条件名）；裁判成本进 scores/<v>/judge-cost.jsonl——两口径在论文成本表分开报，不混算。
