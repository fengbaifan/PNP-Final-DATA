# 计划 2：基线与框架运行器 + 匹配协议 + 接线收尾 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 建成 E1 的四个脚本化/框架运行器（B0/B1/B2/B3）、S-* 代理运行打包协议、LLM 辅助匹配协议（含重复端点对裁决预备）、真实 span 解析器与金标适配器——全部可离线测试，真实 API 只在小切片冒烟中使用。

**Architecture:** `expkit/` 增四个模块（llm/spans/goldadapt/matching/runpack），新增 `runners/` 包（common + b0/b1/b2/b3 CLI）；LLM 统一经 OpenAI 兼容接口（DeepSeek/GLM，密钥只走环境变量）；框架运行器（GraphRAG/LightRAG）分两层——适配层（完整实现+mock 测试）与框架调用层（实施时对照已安装钉版本的真实 API 填写，禁止臆造接口）。真实运行（Phase 0b 全矩阵）不在本计划。

**Tech Stack:** Python 3.10+，requests（研究 extra 已有），PyYAML（已有），graphrag/lightrag-hku（新 frameworks extra，安装时钉版本并记录）；pytest。

**依据：** spec `docs/superpowers/specs/2026-10-30-kb-evaluation-design.md` §5.1/§7；基础层计划"接线备注"节（重复端点对 121 组、金标适配器缺口、grounded 集合、resolver 单源化）。

**约定（全计划通用）：**
- 密钥只从环境变量读（`GLM_API_KEY`/`DEEPSEEK_API_KEY`/`OPENAI_API_KEY` 等），任何文件不落密钥。
- 所有 LLM 调用 temperature=0（默认），重试与成本记录进 cost.jsonl。
- runs 布局与基础层计划一致；`evidence.csv` 可选（B0/B1/B2/B3 无证据绑定，省略）。
- 跨度解析口径：只解析"仓库内 02-sources/02-Markdown 相对路径 + 含行号区间"的引用；URL、纯文字描述、越界一律 `None`（定位率=可解析书内引证占比，写入 ANALYSIS-PLAN）。
- 新代码注释/docstring 中文；每个任务一个 commit。
- 测试全部离线（注入假 transport/假框架产物）；真实 API 冒烟集中在 Task 14，密钥缺失时跳过并明示。

---

### Task 1: 模型配置与依赖声明

**Files:**
- Create: `experiments/configs/models.json`
- Modify: `pyproject.toml`（research extra 已含 requests；新增 `experiments` 与 `frameworks` extras）
- Modify: `experiments/README.md`（密钥环境变量说明）
- Test: `tests/test_exp_models_cfg.py`

- [ ] **Step 1: 写失败测试** — `tests/test_exp_models_cfg.py`：

```python
import json
from pathlib import Path

import pytest

from experiments.expkit import llm

CFG = Path("experiments/configs/models.json")


def test_models_cfg_schema():
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    roles = cfg["roles"]
    for role in ("b01_main", "index_cheap", "match_assist"):
        entry = roles[role]
        assert entry["provider"] and entry["model"] and entry["base_url"]
        assert entry["api_key_env"]
        assert set(entry["prices"]) == {"in_per_1m", "out_per_1m"}
        assert entry["prices"]["in_per_1m"] >= 0 and entry["prices"]["out_per_1m"] >= 0
    assert cfg["fill_at_freeze"]  # 待用户钉死的字段清单


def test_client_for_role_missing_env_raises(monkeypatch):
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    monkeypatch.delenv(cfg["roles"]["b01_main"]["api_key_env"], raising=False)
    with pytest.raises(llm.LLMError, match="缺环境变量"):
        llm.client_for_role(cfg, "b01_main")
```

- [ ] **Step 2: 运行确认失败**（ModuleNotFoundError: llm 不存在——本任务先建配置与占位测试依赖，llm 在 Task 2；因此本测试先只跑 `test_models_cfg_schema`，client 测试随 Task 2 转绿。调整：本任务只提交 schema 测试，client 断言放 Task 2 一起写。）

**调整后 Step 1 仅保留 `test_models_cfg_schema`；`test_client_for_role_missing_env_raises` 移入 Task 2。**

- [ ] **Step 3: 写 configs/models.json**

```json
{
  "comment": "模型钉死配置。FILL_FREEZE 值在 Phase 0b 真实运行前由用户确认替换后冻结；密钥只在环境变量。",
  "fill_at_freeze": ["roles.b01_main.model"],
  "roles": {
    "b01_main": {
      "provider": "glm",
      "base_url": "https://open.bigmodel.cn/api/paas/v4",
      "api_key_env": "GLM_API_KEY",
      "model": "FILL_FREEZE",
      "prices": {"in_per_1m": 0.0, "out_per_1m": 0.0}
    },
    "index_cheap": {
      "provider": "deepseek",
      "base_url": "https://api.deepseek.com/v1",
      "api_key_env": "DEEPSEEK_API_KEY",
      "model": "deepseek-chat",
      "prices": {"in_per_1m": 2.0, "out_per_1m": 8.0}
    },
    "match_assist": {
      "provider": "deepseek",
      "base_url": "https://api.deepseek.com/v1",
      "api_key_env": "DEEPSEEK_API_KEY",
      "model": "deepseek-chat",
      "prices": {"in_per_1m": 2.0, "out_per_1m": 8.0}
    }
  }
}
```

实施时按用户当时配置核对 base_url/model/价格（DeepSeek 现价以官方页面为准，价格只为成本估算）；`b01_main` 的 provider/base_url 若用户指定 DeepSeek 同样可用。

- [ ] **Step 4: pyproject 增 extras**

```toml
experiments = ["requests>=2.31"]
frameworks = ["graphrag==FILL_PIN", "lightrag-hku==FILL_PIN"]
```

（FILL_PIN 由 Task 9/10 安装时确定后回填具体版本号并提交。）

- [ ] **Step 5: README 补密钥段**（在用法段后）：

```markdown
## 密钥与模型

LLM 经 OpenAI 兼容接口调用（DeepSeek/GLM），密钥只走环境变量：
`DEEPSEEK_API_KEY`、`GLM_API_KEY`（见 configs/models.json 的 api_key_env）。
框架索引（GraphRAG/LightRAG）复用相同环境变量。任何文件不得写入密钥。
```

- [ ] **Step 6: 跑 schema 测试通过后 Commit**

```bash
python -m pytest tests/test_exp_models_cfg.py -v
git add experiments/configs/models.json pyproject.toml experiments/README.md tests/test_exp_models_cfg.py
git commit -m "新增模型钉死配置与密钥环境变量约定"
```

---

### Task 2: expkit/llm.py——OpenAI 兼容客户端

**Files:**
- Create: `experiments/expkit/llm.py`
- Test: `tests/test_exp_llm.py`

- [ ] **Step 1: 写失败测试**

```python
import json

import pytest

from experiments.expkit import llm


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
    row = c.cost_row(usage, system="B0", run_id="r1", stage="oneshot", seconds=1.5)
    assert row == {"system": "B0", "run_id": "r1", "stage": "oneshot",
                   "tokens_in": 10, "tokens_out": 5, "calls": 1,
                   "usd": round(10 / 1e6 * 1.0 + 5 / 1e6 * 2.0, 8), "seconds": 1.5}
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


def test_client_for_role(monkeypatch, tmp_path):
    models = {"roles": {"b01_main": dict(CFG)}}
    monkeypatch.setenv("T_KEY", "k")
    c = llm.client_for_role(models, "b01_main")
    assert c.model == "m"
    with pytest.raises(KeyError):
        llm.client_for_role(models, "nope")
```

- [ ] **Step 2: 确认失败** → **Step 3: 实现 llm.py**

```python
"""OpenAI 兼容 LLM 客户端（DeepSeek/GLM 等）：/chat/completions、重试、成本行。

密钥只从环境变量读取；transport 可注入以便离线测试。
"""
from __future__ import annotations

import json
import os
import time

import requests


class LLMError(RuntimeError):
    pass


RETRYABLE = {429, 500, 502, 503, 504}


def _requests_post(url, headers, payload, timeout):
    return requests.post(url, headers=headers, json=payload, timeout=timeout)


class ChatClient:
    def __init__(self, model_cfg: dict, transport=None, max_retries: int = 3,
                 timeout: int = 180, retry_delay: float = 2.0):
        self.cfg = model_cfg
        self.base_url = str(model_cfg["base_url"]).rstrip("/")
        self.model = model_cfg["model"]
        self.api_key_env = model_cfg.get("api_key_env", "OPENAI_API_KEY")
        self.prices = model_cfg.get("prices", {"in_per_1m": 0.0, "out_per_1m": 0.0})
        self._transport = transport or _requests_post
        self.max_retries = max_retries
        self.timeout = timeout
        self.retry_delay = retry_delay
        self.api_key = os.environ.get(self.api_key_env)
        if not self.api_key:
            raise LLMError(f"缺环境变量 {self.api_key_env}")

    def chat(self, messages: list[dict], temperature: float = 0.0,
             max_tokens: int | None = None) -> tuple[str, dict]:
        payload = {"model": self.model, "messages": messages,
                   "temperature": temperature}
        if max_tokens:
            payload["max_tokens"] = max_tokens
        headers = {"Authorization": f"Bearer {self.api_key}",
                   "Content-Type": "application/json"}
        url = f"{self.base_url}/chat/completions"
        last = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = self._transport(url, headers, payload, self.timeout)
            except (requests.ConnectionError, requests.Timeout) as exc:
                last = f"network: {exc}"
            else:
                if resp["status_code"] == 200:
                    data = resp["json"]()
                    usage = {"prompt_tokens": data["usage"]["prompt_tokens"],
                             "completion_tokens": data["usage"]["completion_tokens"]}
                    return data["choices"][0]["message"]["content"], usage
                if resp["status_code"] not in RETRYABLE:
                    raise LLMError(f"HTTP {resp['status_code']}: {resp['json']()}")
                last = f"HTTP {resp['status_code']}"
            if attempt < self.max_retries:
                time.sleep(self.retry_delay * (2 ** attempt))
        raise LLMError(f"重试耗尽（{self.max_retries} 次）：{last}")

    def cost_row(self, usage: dict, system: str, run_id: str, stage: str,
                 seconds: float) -> dict:
        usd = (usage["prompt_tokens"] / 1e6 * self.prices["in_per_1m"]
               + usage["completion_tokens"] / 1e6 * self.prices["out_per_1m"])
        return {"system": system, "run_id": run_id, "stage": stage,
                "tokens_in": usage["prompt_tokens"],
                "tokens_out": usage["completion_tokens"], "calls": 1,
                "usd": round(usd, 8), "seconds": round(seconds, 3)}


def load_models(path) -> dict:
    return json.loads(open(path, encoding="utf-8").read())


def client_for_role(models: dict, role: str, **kw) -> ChatClient:
    if role not in models["roles"]:
        raise KeyError(f"models.json 无角色 {role}")
    return ChatClient(models["roles"][role], **kw)
```

- [ ] **Step 4: 全部测试通过（含 Task 1 移入的 env 测试）** → **Step 5: Commit**

```bash
python -m pytest tests/test_exp_llm.py tests/test_exp_models_cfg.py -v
git add experiments/expkit/llm.py tests/test_exp_llm.py
git commit -m "新增OpenAI兼容LLM客户端与重试成本记录"
```

---

### Task 3: expkit/spans.py——真实行号跨度解析器

**Files:**
- Create: `experiments/expkit/spans.py`
- Test: `tests/test_exp_spans.py`

- [ ] **Step 1: 写失败测试**

```python
from experiments.expkit import spans


def test_normalize_span_variants():
    assert spans.normalize_span("L1-2") == (1, 2)
    assert spans.normalize_span("L295–306") == (295, 306)      # en-dash
    assert spans.normalize_span("lines 110–110") == (110, 110)
    assert spans.normalize_span("章前：图版目录；印刷页xiv；OCR L110–110") == (110, 110)
    assert spans.normalize_span("L7") == (7, 7)                  # 单行
    assert spans.normalize_span("L2-1") is None                  # 倒序非法
    assert spans.normalize_span("人物简介段") is None
    assert spans.normalize_span("") is None


def test_resolve_span_reads_lines(tmp_path):
    f = tmp_path / "07_CHP-7.md"
    f.write_text("l1\nl2\nl3\n", encoding="utf-8")
    assert spans.resolve_span(f, "L1-2") == "l1\nl2"
    assert spans.resolve_span(f, "L3") == "l3"
    assert spans.resolve_span(f, "L1-99") is None                # 越界
    assert spans.resolve_span(tmp_path / "nope.md", "L1") is None


def test_make_resolver_rejects_urls_and_nonmd(tmp_path):
    (tmp_path / "a.md").write_text("x\ny\n", encoding="utf-8")
    r = spans.make_resolver(tmp_path)
    assert r("a.md", "L1-2") == "x\ny"
    assert r("https://example.com/x", "L1") is None              # URL 不解析
    assert r("../outside.md", "L1") is None                      # 越出 base
    assert r("a.md", "无行号") is None
```

- [ ] **Step 2: 确认失败** → **Step 3: 实现 spans.py**

```python
"""行号跨度解析器：仓库内 Markdown + 行号区间 → 原文文本。

口径：仅解析相对 base_dir 的 .md 文件中的行号区间（1-based 闭区间）；
URL、纯文字描述、越界一律 None（定位率=可解析书内引证占比）。
"""
from __future__ import annotations

import re
from pathlib import Path

SPAN_RE = re.compile(r"(?:lines?\s*)?L?(\d+)\s*(?:[–—-])\s*L?(\d+)")
SINGLE_RE = re.compile(r"(?:^|[^0-9])L(\d+)(?![0-9])")


def normalize_span(span: str) -> tuple[int, int] | None:
    """取字符串中首个行号区间（复合跨度取首个 L 区间）；单行 L<n> 视为 (n,n)。"""
    s = str(span or "")
    m = SPAN_RE.search(s)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        return (a, b) if a <= b else None
    m = SINGLE_RE.search(s)
    if m:
        n = int(m.group(1))
        return (n, n)
    return None


def resolve_span(source_path: Path, span: str) -> str | None:
    rng = normalize_span(span)
    if rng is None or not source_path.exists() or source_path.suffix != ".md":
        return None
    lines = source_path.read_text(encoding="utf-8-sig").splitlines()
    a, b = rng
    if b > len(lines):
        return None
    return "\n".join(lines[a - 1:b])


def make_resolver(base_dir: Path):
    """resolver(source_file, span) -> str|None：供 rule_layer evidence_localization 注入。

    source_file 为 URL、绝对路径、越出 base_dir 的相对路径或非 .md 时返回 None。
    """
    base = Path(base_dir).resolve()

    def resolver(source_file: str, span: str):
        s = str(source_file or "")
        if not s or s.startswith(("http://", "https://")) or ":" in s:
            return None
        p = (base / s).resolve()
        try:
            p.relative_to(base)
        except ValueError:
            return None
        return resolve_span(p, span)

    return resolver
```

- [ ] **Step 4: 测试通过 + 真实冒烟（不提交产物）**

```bash
python -c "
from experiments.expkit import inputs, spans
r = spans.make_resolver(inputs.REPO_ROOT)
import csv
rows = list(csv.DictReader(open('04-knowledge/tables/relations.csv', encoding='utf-8-sig')))
ev = [{'item_id': x['relation_id'], 'source_file': x['source_file'], 'source_span': x['source_span']} for x in rows]
from experiments.expkit import metrics
print(metrics.evidence_localization_rate(ev, r))"
```
预期：`localized` 为正且 ≤1,136（与"含行号区间"计数同量级；差异来自 URL/越界/非 .md——把实际数写进报告并注明这是定位率口径的首次真实读数）。

- [ ] **Step 5: Commit**

```bash
git add experiments/expkit/spans.py tests/test_exp_spans.py
git commit -m "新增真实行号跨度解析器"
```

---

### Task 4: rule_layer 接线真实解析器（单源桩标记）

**Files:**
- Modify: `experiments/scoring/rule_layer.py`
- Test: `tests/test_exp_rule_layer_cli.py`（改造既有断言）

- [ ] **Step 1: 改造测试（先红）**

- e2e 测试 gold fixture 不变（仍无源文），但 CLI 增参 `--sources <dir>`（**缺省 None=桩**；真实运行时传 `02-sources/02-Markdown`）：提供时用 `spans.make_resolver(dir)`，否则 resolver=None（桩）。
- 断言改为：默认调用（不传 --sources）时 `evidence_localization not in block`（桩，不输出）；传入含 a.md 的临时 sources 目录、evidence.csv 指向 `a.md L1` 时 `block["evidence_localization"]["localized"] == 1`。
- 新增用例：resolver 为真实但跨度不可解析（`nope span`）时输出 `rate == 0.0`（真实解析器下的合法 0）。

- [ ] **Step 2: 确认失败** → **Step 3: 实现**

- `main()` 增 `--sources` 参数；`gold["span_resolver"] = spans.make_resolver(Path(args.sources)) if args.sources else None`；删除 `resolver_is_stub` 双状态：`score_run` 中 `if gold.get("span_resolver") is not None: result["evidence_localization"] = ...`（接线备注①落地：None 即桩，单一事实源）。
- 模块 docstring 同步：`--sources` 缺省时定位率不输出。

- [ ] **Step 4: 全部 rule_layer 测试通过 + exp 回归** → **Step 5: Commit**

```bash
python -m pytest tests/test_exp_rule_layer_cli.py tests/test_exp_*.py -v
git add experiments/scoring/rule_layer.py tests/test_exp_rule_layer_cli.py
git commit -m "rule_layer接线真实span解析器并单源化桩标记"
```

---

### Task 5: configs/predicates.json——受控谓词与方向表派生

**Files:**
- Create: `experiments/expkit/predicates.py`
- Create: `experiments/configs/predicates.json`（生成后提交）
- Test: `tests/test_exp_predicates.py`

- [ ] **Step 1: 写失败测试**（用夹具 yml，不依赖真实文件）

```python
import yaml

from experiments.expkit import predicates

YML = """
version: 1
domain_range:
  created_by: {domain: [work], range: [person]}
  advised: {domain: [person], range: [person]}
"""


def test_parse_direction(monkeypatch, tmp_path):
    f = tmp_path / "rr.yml"
    f.write_text(YML, encoding="utf-8")
    table = predicates.parse_domain_range(f)
    assert table["created_by"] == (["work"], ["person"])
    assert table["advised"] == (["person"], ["person"])


def test_decide_direction_by_ku_types():
    fwd = {"created_by": (["work"], ["person"])}
    sym = {"advised": (["person"], ["person"])}
    assert predicates.decide_direction("persons/g", "works/w", "created_by", fwd) == "->"
    assert predicates.decide_direction("works/w", "persons/g", "created_by", fwd) == "<-"
    assert predicates.decide_direction("persons/a", "persons/b", "advised", sym) == "ambiguous"
    assert predicates.decide_direction("works/w", "persons/g", "cites", fwd) == "unconstrained"


def test_generate_writes_json(tmp_path, monkeypatch):
    import json
    src = tmp_path / "rr.yml"; src.write_text(YML, encoding="utf-8")
    out = tmp_path / "predicates.json"
    predicates.generate(src, out)
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["source"] == "01-domain/relation-domain-range.yml"
    assert "created_by" in data["domain_range"]
    assert sorted(data["predicates"])[0] == "advised"
```

- [ ] **Step 2: 确认失败** → **Step 3: 实现 predicates.py**

```python
"""从 01-domain/relation-domain-range.yml 派生受控谓词表与 (domain,range) 方向表。"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

PLURAL = {"persons": "person", "families": "family", "institutions": "institution",
          "places": "place", "works": "work", "archives": "archive", "terms": "term",
          "procedures": "procedure", "events": "event"}


def ku_type(ku_id: str) -> str | None:
    parts = str(ku_id).strip("/").split("/")
    if len(parts) >= 2 and parts[-2] in PLURAL:
        return PLURAL[parts[-2]]
    if len(parts) >= 2 and parts[0] == "units":
        return parts[1] if parts[1] not in PLURAL else PLURAL[parts[1]]
    return None


def parse_domain_range(yml_path: Path) -> dict[str, tuple[list[str], list[str]]]:
    data = yaml.safe_load(Path(yml_path).read_text(encoding="utf-8-sig"))
    return {pred: (spec["domain"], spec["range"])
            for pred, spec in data["domain_range"].items()}


def decide_direction(subj_ku: str, obj_ku: str, predicate: str,
                     table: dict) -> str:
    """'->' 正向（subj∈domain ∧ obj∈range 且不满足反向）；'<' 反向；
    'ambiguous' 双向皆可（对称谓词）；'unconstrained' 谓词不在表内（默认放行正向）。
    类型不可判定时返回 'unknown'——交匹配协议裁决，不静默定向。"""
    if predicate not in table:
        return "unconstrained"
    s, o = ku_type(subj_ku), ku_type(obj_ku)
    if s is None or o is None:
        return "unknown"
    domain, rng = table[predicate]
    fwd = s in domain and o in rng
    rev = s in rng and o in domain
    if fwd and not rev:
        return "->"
    if rev and not fwd:
        return "<-"
    if fwd and rev:
        return "ambiguous"
    return "unknown"


def generate(yml_path: Path, out_path: Path) -> None:
    table = parse_domain_range(yml_path)
    data = {"source": "01-domain/relation-domain-range.yml",
            "domain_range": {p: {"domain": d, "range": r}
                             for p, (d, r) in sorted(table.items())},
            "predicates": sorted(table)}
    Path(out_path).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
```

注意：`decide_direction` 测试里 "<-" 用的记号与 runs 布局的 `direction` 列一致（"<-"）；`ku_type` 先按 `units/<type>/` 三段再兼容裸 `<type>/` 两段路径——实施时对真实 ku-manifest 抽 20 条核对解析率并写进报告。

- [ ] **Step 4: 测试通过 + 生成真实 predicates.json + 抽查**

```bash
python -c "
from pathlib import Path
from experiments.expkit import predicates, inputs
predicates.generate(inputs.REPO_ROOT/'01-domain/relation-domain-range.yml',
                    Path('experiments/configs/predicates.json'))
import json; d=json.load(open('experiments/configs/predicates.json',encoding='utf-8')); print(len(d['predicates']), '个谓词')"
```
预期：谓词数 ≥ 30（v11 实际以生成结果为准，写进报告）。

- [ ] **Step 5: Commit**

```bash
git add experiments/expkit/predicates.py experiments/configs/predicates.json tests/test_exp_predicates.py
git commit -m "新增受控谓词方向表派生与方向判定"
```

---

### Task 6: runners/common.py——运行输出写盘与章文本加载

**Files:**
- Create: `experiments/runners/__init__.py`（空）
- Create: `experiments/runners/common.py`
- Test: `tests/test_exp_runners_common.py`

- [ ] **Step 1: 写失败测试**

```python
import json

from experiments.runners import common


def test_load_chapter_text_real():
    text = common.load_chapter_text(7)
    assert len(text) > 5000                            # 非空长文本


def test_extract_json_array_fenced_and_raw():
    assert common.extract_json_array('```json\n[{"a": 1}]\n```') == [{"a": 1}]
    assert common.extract_json_array('前言 [{"a": 1}] 后缀') == [{"a": 1}]
    import pytest
    with pytest.raises(ValueError, match="JSON"):
        common.extract_json_array("没有数组")


def test_write_run_dir_roundtrip(tmp_path):
    run = tmp_path / "B0" / "r1"
    common.write_run_dir(run,
                         entities=[{"entity_id": "e1", "name": "X", "type": "person"}],
                         relations=[{"relation_id": "r1", "subject_id": "e1",
                                     "object_id": "e2", "predicate": "p",
                                     "direction": "->", "origin": "book"}],
                         qualifiers=[{"relation_id": "r1", "qual_key": "time",
                                      "qual_value": "1665"}],
                         evidence=[],
                         cost_rows=[{"system": "B0", "run_id": "r1", "stage": "s",
                                     "tokens_in": 1, "tokens_out": 1, "calls": 1,
                                     "usd": 0.001, "seconds": 2}])
    assert (run / "entities.csv").exists() and (run / "relations.csv").exists()
    assert (run / "qualifiers.csv").exists()
    assert not (run / "evidence.csv").exists()          # 空证据不写（可选文件）
    rows = [json.loads(x) for x in (run / "cost.jsonl").read_text(encoding="utf-8").splitlines()]
    assert rows[0]["usd"] == 0.001
```

- [ ] **Step 2: 确认失败** → **Step 3: 实现 common.py**

```python
"""运行器共享：章文本加载、LLM 输出 JSON 提取、runs 布局写盘。"""
from __future__ import annotations

import csv
import json
import re
import time
from pathlib import Path

from experiments.expkit import inputs


def load_chapter_text(chapter: int) -> str:
    return inputs.chapter_markdown(chapter).read_text(encoding="utf-8-sig")


def extract_json_array(text: str) -> list:
    """从模型输出提取 JSON 数组：优先 ```json 围栏，其次首个 [ ... ] 平衡段。"""
    m = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", text, re.S)
    if m:
        return json.loads(m.group(1))
    start = text.find("[")
    if start >= 0:
        depth = 0
        for i in range(start, len(text)):
            if text[i] == "[":
                depth += 1
            elif text[i] == "]":
                depth -= 1
                if depth == 0:
                    return json.loads(text[start:i + 1])
    raise ValueError(f"输出中无 JSON 数组：{text[:200]!r}")


def write_run_dir(run_dir: Path, entities: list[dict], relations: list[dict],
                  qualifiers: list[dict], evidence: list[dict],
                  cost_rows: list[dict]) -> Path:
    run_dir.mkdir(parents=True, exist_ok=True)

    def _w(name, header, rows):
        with open(run_dir / name, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=header)
            w.writeheader(); w.writerows(rows)

    _w("entities.csv", ["entity_id", "name", "type"], entities)
    _w("relations.csv",
       ["relation_id", "subject_id", "object_id", "predicate", "direction", "origin"],
       relations)
    if qualifiers:
        _w("qualifiers.csv", ["relation_id", "qual_key", "qual_value"], qualifiers)
    if evidence:
        _w("evidence.csv", ["item_id", "source_file", "source_span"], evidence)
    with open(run_dir / "cost.jsonl", "w", encoding="utf-8") as fh:
        for row in cost_rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return run_dir


def slugify(name: str) -> str:
    s = re.sub(r"[^0-9A-Za-z一-鿿]+", "-", str(name).strip()).strip("-").lower()
    return s or "entity"


class Timer:
    def __enter__(self):
        self.t0 = time.monotonic(); return self
    def __exit__(self, *a):
        self.seconds = time.monotonic() - self.t0
```

- [ ] **Step 4: 测试通过（真实章文本读取 + exp 回归）** → **Step 5: Commit**

```bash
python -m pytest tests/test_exp_runners_common.py -v
git add experiments/runners/__init__.py experiments/runners/common.py tests/test_exp_runners_common.py
git commit -m "新增运行器共享输出写盘与章文本加载"
```

---

### Task 7: B0 朴素基线运行器

**Files:**
- Create: `experiments/runners/b0_naive.py`
- Create: `experiments/configs/prompts/b0.md`
- Test: `tests/test_exp_b0.py`

- [ ] **Step 1: 写 prompts/b0.md**（`{CHAPTER_TEXT}` 占位）

```markdown
你是知识库构建助手。阅读以下艺术史书籍章节全文，一次性抽取所有实体与关系。

要求：
1. entities：数组，每项 {"name": 实体名原文, "type": 类型}；type 从 person/family/institution/place/work/archive/term/procedure/event 中选。
2. relations：数组，每项 {"subject": 实体名, "object": 实体名, "predicate": 关系谓词(英文snake_case), "qualifiers": {"time"/"role"/"scope"/"negation": 字符串(仅原文明确给出时)}}。

只输出一个 JSON 对象：{"entities": [...], "relations": [...]}，不要其他文字。

章节全文：
{CHAPTER_TEXT}
```

- [ ] **Step 2: 写失败测试**（注入假 ChatClient）

```python
import json

from experiments.runners import b0_naive


class FakeClient:
    def __init__(self, content):
        self.content = content
        self.costs = []
    def chat(self, messages, temperature=0.0, max_tokens=None):
        assert "{CHAPTER_TEXT}" not in messages[0]["content"]
        return self.content, {"prompt_tokens": 100, "completion_tokens": 50}
    def cost_row(self, usage, **kw):
        self.costs.append(kw); return {"system": kw["system"], "run_id": kw["run_id"],
                                       "stage": kw["stage"], "tokens_in": usage["prompt_tokens"],
                                       "tokens_out": usage["completion_tokens"], "calls": 1,
                                       "usd": 0.001, "seconds": kw["seconds"]}


def test_b0_run_writes_layout(tmp_path):
    out = json.dumps({"entities": [{"name": "Guercino", "type": "person"},
                                   {"name": "Altarpiece", "type": "work"}],
                      "relations": [{"subject": "Guercino", "object": "Altarpiece",
                                     "predicate": "created_by",
                                     "qualifiers": {"time": "1665"}}]}, ensure_ascii=False)
    fc = FakeClient(out)
    run_dir = b0_naive.run(chapter_text="CH7 TEXT" * 100, client=fc,
                           out_root=tmp_path, run_id="r1")
    import csv
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert len(ents) == 2 and ents[0]["type"] == "person"
    rels = list(csv.DictReader(open(run_dir / "relations.csv", encoding="utf-8-sig")))
    assert rels[0]["subject_id"] == ents[0]["entity_id"]      # 名称→id 映射
    quals = list(csv.DictReader(open(run_dir / "qualifiers.csv", encoding="utf-8-sig")))
    assert quals[0]["qual_value"] == "1665"
    assert (run_dir / "cost.jsonl").exists()


def test_b0_invalid_output_raises(tmp_path):
    fc = FakeClient("这不是 JSON")
    import pytest
    with pytest.raises(ValueError, match="JSON"):
        b0_naive.run(chapter_text="x", client=fc, out_root=tmp_path, run_id="r1")
```

- [ ] **Step 3: 确认失败** → **Step 4: 实现 b0_naive.py**

```python
"""B0 朴素基线：单提示全章抽取（spec §5.1 下界参照）。"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments import runners common as _  # 占位防抄错——实际为：
from experiments.runners import common
from experiments.expkit import llm

PROMPT = Path(__file__).resolve().parents[1] / "configs" / "prompts" / "b0.md"


def run(chapter_text: str, client, out_root: Path, run_id: str,
        prompt_path: Path = PROMPT) -> Path:
    tmpl = prompt_path.read_text(encoding="utf-8")
    messages = [{"role": "user", "content": tmpl.replace("{CHAPTER_TEXT}", chapter_text)}]
    with common.Timer() as t:
        text, usage = client.chat(messages)
    try:
        data = common.extract_json_array("[" + text.strip().lstrip("{").rstrip("}") + "]")
    except Exception:
        # 输出是对象 {"entities":...}——直接 json.loads
        data = [json.loads(text)]
    data = data[0]
    name_to_id = {}
    entities = []
    for e in data.get("entities", []):
        eid = common.slugify(e["name"])
        base, k = eid, 2
        while eid in name_to_id:
            eid = f"{base}-{k}"; k += 1
        name_to_id[e["name"]] = eid
        entities.append({"entity_id": eid, "name": e["name"], "type": e.get("type", "")})
    relations, qualifiers = [], []
    for i, r in enumerate(data.get("relations", []), 1):
        rid = f"rel-{i:04d}"
        relations.append({"relation_id": rid,
                          "subject_id": name_to_id.get(r["subject"], common.slugify(r["subject"])),
                          "object_id": name_to_id.get(r["object"], common.slugify(r["object"])),
                          "predicate": r["predicate"], "direction": "->", "origin": "book"})
        for k, v in (r.get("qualifiers") or {}).items():
            qualifiers.append({"relation_id": rid, "qual_key": k, "qual_value": str(v)})
    cost = [client.cost_row(usage, system="B0", run_id=run_id, stage="oneshot",
                            seconds=t.seconds)]
    return common.write_run_dir(out_root / "B0" / run_id, entities, relations,
                                qualifiers, [], cost)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chapter", type=int, required=True)
    ap.add_argument("--run-id", default="r1")
    ap.add_argument("--out-root", default="experiments/runs")
    args = ap.parse_args()
    models = llm.load_models("experiments/configs/models.json")
    client = llm.client_for_role(models, "b01_main")
    run(common.load_chapter_text(args.chapter), client,
        Path(args.out_root), args.run_id)
    print(f"B0 done: chapter {args.chapter} run {args.run_id}")


if __name__ == "__main__":
    main()
```

**实现注意（照此修正，勿留占位）**：删除文件头那行错误 import 示例（`from experiments import runners common as _`），只保留 `from experiments.runners import common`；`extract_json_array` 分支简化为：先 `json.loads(text.strip())`（对象），失败再走围栏/数组提取（对象输出为主路径）。

- [ ] **Step 5: 测试通过 + exp 回归** → **Step 6: Commit**

```bash
python -m pytest tests/test_exp_b0.py -v
git add experiments/runners/b0_naive.py experiments/configs/prompts/b0.md tests/test_exp_b0.py
git commit -m "新增B0朴素基线运行器"
```

---

### Task 8: B1 两阶段基线运行器

**Files:**
- Create: `experiments/runners/b1_twostage.py`
- Create: `experiments/configs/prompts/b1_entities.md`、`experiments/configs/prompts/b1_relations.md`
- Test: `tests/test_exp_b1.py`

- [ ] **Step 1: 提示词**——`b1_entities.md`（`{CHUNK}` 占位）：按 9 类词表抽实体（给 taxonomy 类型清单与一行定义）；`b1_relations.md`（`{CHUNK}` 与 `{ENTITIES}` 占位）：只对给定实体表抽关系，谓词**必须**从 `{PREDICATES}` 列表选（运行时注入 configs/predicates.json 的谓词表），原文时间/角色放 qualifiers。

- [ ] **Step 2: 写失败测试**（假 client 按调用序返回：块1实体、块1关系、块2实体、块2关系；断言跨块名称去重、谓词表注入出现在 relations 提示、runs 布局正确、cost 含 4 次调用合计）

```python
import json

from experiments.runners import b1_twostage


class SeqClient:
    def __init__(self, replies):
        self.replies = list(replies); self.prompts = []; self.usages = []
    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.prompts.append(messages[0]["content"])
        return self.replies.pop(0), {"prompt_tokens": 10, "completion_tokens": 5}
    def cost_row(self, usage, system, run_id, stage, seconds):
        self.usages.append(usage)
        return {"system": system, "run_id": run_id, "stage": stage,
                "tokens_in": usage["prompt_tokens"], "tokens_out": usage["completion_tokens"],
                "calls": 1, "usd": 0.0001, "seconds": seconds}


def _ent(names):
    return json.dumps({"entities": [{"name": n, "type": "person" if n == "A" else "work"}
                                    for n in names]}, ensure_ascii=False)


def _rel(pairs):
    return json.dumps({"relations": [{"subject": s, "object": o, "predicate": "created_by",
                                      "qualifiers": {}} for s, o in pairs]}, ensure_ascii=False)


def test_b1_two_stage_dedup_and_vocab(tmp_path):
    fc = SeqClient([_ent(["A", "B"]), _rel([("A", "B")]),
                    _ent(["B", "C"]), _rel([("C", "B")])])
    run_dir = b1_twostage.run(chapter_text="x" * 10, chunk_chars=5, client=fc,
                              out_root=tmp_path, run_id="r1",
                              predicates=["created_by", "cites"])
    import csv
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert {e["name"] for e in ents} == {"A", "B", "C"}     # B 跨块去重
    rels = list(csv.DictReader(open(run_dir / "relations.csv", encoding="utf-8-sig")))
    assert len(rels) == 2
    rel_prompts = [p for p in fc.prompts if "{ENTITIES}" not in p and "created_by" in p]
    assert any("cites" in p for p in rel_prompts)           # 谓词表注入
    assert len(fc.usages) == 4                              # 两块×两阶段
```

- [ ] **Step 3: 确认失败** → **Step 4: 实现 b1_twostage.py**

结构（完整实现按测试语义）：`chunk_text(text, chunk_chars)` 按字符窗切块；块循环：实体调用 → 解析并入 `name→(id,type)`（大小写不敏感去重，类型保留首见）→ 关系调用（提示注入本块实体表 + 谓词表）→ 解析关系（端点经名称表映射，未知名即建幽灵实体计入 entities，predicate 不在表内照录——评分时由宽松/严格口径处理）→ 汇总 cost 行（每调用一行，stage 为 `entities`/`relations`）→ `common.write_run_dir(out_root/"B1"/run_id, ...)`。CLI 同 B0。

- [ ] **Step 5: 测试通过 + exp 回归** → **Step 6: Commit**

```bash
python -m pytest tests/test_exp_b1.py -v
git add experiments/runners/b1_twostage.py experiments/configs/prompts/ tests/test_exp_b1.py
git commit -m "新增B1两阶段基线运行器"
```

---

### Task 9: B2 GraphRAG 索引运行器（适配层完整 + 框架层对照实装）

**Files:**
- Create: `experiments/runners/b2_graphrag.py`
- Create: `experiments/configs/frameworks.json`
- Test: `tests/test_exp_b2.py`

- [ ] **Step 1: 安装并钉版本**

```bash
python -m pip install graphrag
python -m pip show graphrag | head -2   # 记录确切版本
```
把钉死版本回填 `pyproject.toml` frameworks extra 与 `configs/frameworks.json`（`{"graphrag": "<version>", "lightrag": "FILL_TASK10", "pinned_at": "<日期>"}`）。

- [ ] **Step 2: 写失败测试（适配层，mock 框架产物）**

```python
from experiments.runners import b2_graphrag


def test_adapt_artifacts_to_runs_layout(tmp_path):
    # 框架产物形态以已安装版本的输出为准；适配层以注入的 entities/edges 列表为界
    entities = [{"id": "e1", "name": "Guercino", "type": " Painter"},
                {"id": "e2", "name": "Altarpiece", "type": ""}]
    edges = [{"id": "r1", "source": "e1", "target": "e2",
              "predicate": "painted for", "weight": 3.0}]
    ents, rels = b2_graphrap_adapt(entities, edges) if False else b2_graphrag.adapt(entities, edges)
    assert ents[0] == {"entity_id": "e1", "name": "Guercino", "type": ""}
    assert rels[0]["predicate"] == "painted for" and rels[0]["direction"] == "->"
```

（实现时把 `b2_graphrap_adapt` 占位行删掉，直接 `b2_graphrag.adapt(...)`。）

- [ ] **Step 3: 实现 b2_graphrag.py**

两层结构：
- `adapt(entities, edges) -> (entities_rows, relations_rows)`：**完整实现**（id 透传、type 清空——B2 免类型口径、freeform 谓词原样、direction 恒 "->"、origin="framework"；weight 等附加列丢弃）。
- `_build_index(chapter_text, workdir, model_role) -> tuple[list, list]`：**对照已安装版本实装**——先读 `python -c "import graphrag, inspect; ..."` 与其 README/示例确认初始化与索引调用（settings.yaml 指向 models.json 的 index_cheap 端点、输入 txt 放 workdir/input/、跑索引、从输出实体/关系表读回 list）。**禁止臆造接口**；框架调用产生的 token 用量经其输出统计或包装端点记录，写入 cost 行（拿不到精确值时记 0 并在 cost 行加 `"note": "framework-reported"` 字段——如实呈现）。
- `run(chapter_text, out_root, run_id, workdir)`：调用上述两层 → `common.write_run_dir(out_root/"B2"/run_id, ...)`；CLI `--chapter/--run-id/--out-root/--workdir`。

- [ ] **Step 4: 适配层测试通过**（框架层用 `--help` 与小切片冒烟在 Task 14 验证） → **Step 5: Commit**

```bash
python -m pytest tests/test_exp_b2.py -v
git add experiments/runners/b2_graphrag.py experiments/configs/frameworks.json tests/test_exp_b2.py pyproject.toml
git commit -m "新增B2 GraphRAG运行器（适配层+钉版本框架层）"
```

---

### Task 10: B3 LightRAG 索引运行器

**Files:**
- Create: `experiments/runners/b3_lightrag.py`
- Modify: `experiments/configs/frameworks.json`（回填 lightrag 版本）
- Test: `tests/test_exp_b3.py`

与 Task 9 同构：`pip install lightrag-hku` → 钉版本回填 → 适配层 `adapt(entities, relations)` 完整实现+mock 测试（LightRAG 实体带 entity_type 时透传到 type 列——它与 B2 口径不同处如实保留，评分时免类型口径已覆盖）→ `_build_index` 对照已安装版本实装（OpenAI 兼容 env：base_url/key/model 由 models.json index_cheap 注入；`LightRAG(...)` + `insert(chapter_text)` + 导出实体/关系）→ `run/CLI`。Commit：`新增B3 LightRAG运行器（适配层+钉版本框架层）`。

---

### Task 11: expkit/goldadapt.py——裁决包→金标适配（改名+方向合成）

**Files:**
- Create: `experiments/expkit/goldadapt.py`
- Test: `tests/test_exp_goldadapt.py`

- [ ] **Step 1: 写失败测试**

```python
from experiments.expkit import goldadapt

TABLE = {"created_by": (["work"], ["person"]),
         "advised": (["person"], ["person"])}


def test_adapt_grel_schema_and_direction():
    packet_rows = [
        {"relation_id": "rel-1", "subject_ku_id": "units/works/altarpiece",
         "object_ku_id": "units/persons/guercino", "predicate": "created_by",
         "endpoints_ok": "true", "predicate_ok": "true", "direction_ok": "",
         "verdict": "formal", "audit_note": ""},
        {"relation_id": "rel-2", "subject_ku_id": "units/persons/a",
         "object_ku_id": "units/persons/b", "predicate": "advised",
         "endpoints_ok": "true", "predicate_ok": "true", "direction_ok": "",
         "verdict": "formal", "audit_note": ""},
    ]
    out = goldadapt.adapt_grel(packet_rows, TABLE)
    assert out[0] == {"id": "rel-1", "subj": "units/works/altarpiece",
                      "obj": "units/persons/guercino", "pred": "created_by",
                      "dir": "->", "direction_source": "derived"}
    assert out[1]["dir"] == "ambiguous"          # 对称谓词 → 待裁决，不静默定向


def test_adapt_grel_unknown_direction_flags():
    rows = [{"relation_id": "r", "subject_ku_id": "units/persons/x",
             "object_ku_id": "units/places/y", "predicate": "created_by",
             "endpoints_ok": "t", "predicate_ok": "t", "direction_ok": "",
             "verdict": "formal", "audit_note": ""}]
    out = goldadapt.adapt_grel(rows, TABLE)
    assert out[0]["dir"] == "unknown"            # 类型组合不合法 → 裁决队列


def test_adapt_gent_schema():
    rows = [{"candidate_id": "c1", "suggested_type": "person", "gold_entity": "",
             "type_ok": "true", "boundary_verdict": "keep", "audit_note": ""}]
    out = goldadapt.adapt_gent(rows)
    assert out == [{"gold_id": "c1", "type": "person"}]
```

- [ ] **Step 2: 确认失败** → **Step 3: 实现 goldadapt.py**

```python
"""裁决包 → gold/<version>/ 适配：列改名 + 方向合成（接线备注②）。

方向合成依据 configs/predicates.json 的 domain/range（decide_direction）；
ambiguous/unknown 不静默定向，原样输出交匹配协议裁决。
"""
from __future__ import annotations

from experiments.expkit.predicates import decide_direction


def adapt_grel(packet_rows: list[dict], domain_range: dict) -> list[dict]:
    out = []
    for r in packet_rows:
        d = decide_direction(r["subject_ku_id"], r["object_ku_id"],
                             r["predicate"], domain_range)
        out.append({"id": r["relation_id"], "subj": r["subject_ku_id"],
                    "obj": r["object_ku_id"], "pred": r["predicate"],
                    "dir": d,
                    "direction_source": "derived" if d in ("->", "<-") else "needs_adjudication"})
    return out


def adapt_gent(packet_rows: list[dict]) -> list[dict]:
    return [{"gold_id": r["candidate_id"], "type": r["suggested_type"]}
            for r in packet_rows]
```

补充（同提交）：`adapt_gdec/adapt_gfld/adapt_gstmt` 三个直通改名函数按同一模式（G-DEC: alignment_id→gold_id+decision 透传；G-FLD: occurrence_id→item_id；G-STMT: statement_id→gold_id）——测试各加一条 schema 断言；另提供 `filter_adjudicated(rows, verdict_col, keep=("formal",))` 过滤未裁决行。

- [ ] **Step 4: 测试通过（含用真实 predicates.json 对 20 条真实 G-REL 包行冒烟——由 Task 6 冒烟产物或临时抽行，方向分布写进报告）** → **Step 5: Commit**

```bash
python -m pytest tests/test_exp_goldadapt.py -v
git add experiments/expkit/goldadapt.py tests/test_exp_goldadapt.py
git commit -m "新增金标适配器（改名+方向合成+裁决过滤）"
```

---

### Task 12: expkit/matching.py——LLM 辅助匹配协议 + 重复端点预备

**Files:**
- Create: `experiments/expkit/matching.py`
- Create: `experiments/configs/prompts/matching.md`
- Test: `tests/test_exp_matching.py`

- [ ] **Step 1: 提示词 matching.md**（`{GOLD}`/`{SYS}` 占位）：给出金标实体（id/名称/类型）与系统实体（id/名称/类型），要求输出 JSON 数组 [{"gold_id","sys_id","match_type":"exact|partial","confidence":0-1,"reason":"..."}]，只配同一真实对象的实体，无法判断不配。

- [ ] **Step 2: 写失败测试**（假 client 返回配对 JSON）

```python
import json

from experiments.expkit import matching


class FakeClient:
    def __init__(self, content):
        self.content = content
    def chat(self, messages, temperature=0.0, max_tokens=None):
        return self.content, {"prompt_tokens": 10, "completion_tokens": 5}
    def cost_row(self, usage, **kw):
        return {"system": "match", "run_id": kw["run_id"], "stage": "match",
                "tokens_in": 10, "tokens_out": 5, "calls": 1, "usd": 0.0,
                "seconds": 0.0}


GOLD = {"g1": {"name": "Guercino", "type": "person"}, "g2": {"name": "X", "type": "work"}}
SYS = {"s1": {"name": "Guercino (Centesino)", "type": "person"}, "s2": {"name": "Y", "type": "work"}}


def test_propose_matches_parses_and_batches():
    fc = FakeClient(json.dumps([{"gold_id": "g1", "sys_id": "s1",
                                 "match_type": "exact", "confidence": 0.95,
                                 "reason": "同一画家"}]))
    pairs = matching.propose_matches(GOLD, SYS, fc, run_id="r1")
    assert pairs == [{"gold_id": "g1", "sys_id": "s1", "match_type": "exact",
                      "confidence": 0.95, "reason": "同一画家"}]


def test_write_match_draft_queues_ambiguous(tmp_path):
    pairs = [
        {"gold_id": "g1", "sys_id": "s1", "match_type": "exact", "confidence": 0.95, "reason": ""},
        {"gold_id": "g2", "sys_id": "s2", "match_type": "partial", "confidence": 0.5, "reason": ""},
        {"gold_id": "g1", "sys_id": "s2", "match_type": "exact", "confidence": 0.9, "reason": ""},
    ]
    draft, n_queue = matching.write_match_draft(pairs, tmp_path / "em.csv",
                                                tmp_path / "amb.csv", threshold=0.8)
    import csv
    rows = list(csv.DictReader(open(tmp_path / "em.csv", encoding="utf-8-sig")))
    assert all(r["confirmed"] == "" for r in rows)          # 全部留人工确认
    assert n_queue == 2                                      # 低置信 + 一对多
    amb = list(csv.DictReader(open(tmp_path / "amb.csv", encoding="utf-8-sig")))
    assert {a["reason_code"] for a in amb} == {"low_confidence", "multi_match"}


def test_scan_duplicate_endpoints():
    gold_rels = [{"id": "r1", "subj": "a", "obj": "b", "pred": "created_by"},
                 {"id": "r2", "subj": "a", "obj": "b", "pred": "cites"},
                 {"id": "r3", "subj": "a", "obj": "c", "pred": "cites"}]
    dups = matching.scan_duplicate_endpoints(gold_rels)
    assert dups == [{"endpoint": ("a", "b"), "relation_ids": ["r1", "r2"]}]
```

- [ ] **Step 3: 确认失败** → **Step 4: 实现 matching.py**

`propose_matches(gold, sys_entities, client, run_id, batch=40, prompt_path=...)`：分批（金标侧整批、系统侧按 batch 窗口滑动太贵——改为双侧都 ≤200 时单次调用，否则按金标分批、系统全量注入；超 200×200 的场景在 Phase 0b 再议，函数里 raise 提示人工分批）；解析校验（gold_id/sys_id 必须存在于输入，否则丢弃该对并记 warning 行）。`write_match_draft(pairs, out_csv, ambiguity_csv, threshold=0.8)`：全部 confirmed 留空；歧义判定=confidence<threshold，或任一侧多配对时**非该侧最优**的落败对（同侧最优且达阈值的保留在主表）——测试的 3 对中 g1↔s1(0.95) 与 g1↔s2(0.9) 竞争，g1 侧最优为 s1，故 s2 对落败入队，加 g2↔s2(0.5) 低置信共 2 条入队；歧义队列含 reason_code（low_confidence/multi_match）与全部信息；返回 (rows, n_queue)。`scan_duplicate_endpoints(gold_rels)`：按 (subj,obj) 聚合 >1 的组。真实冒烟（Task 14）：对冒烟产物跑 `scan_duplicate_endpoints`，核对真实 G-REL 抽样里的重复端点对数与终审的 121 组量级呼应。

- [ ] **Step 5: 测试通过** → **Step 6: Commit**

```bash
python -m pytest tests/test_exp_matching.py -v
git add experiments/expkit/matching.py experiments/configs/prompts/matching.md tests/test_exp_matching.py
git commit -m "新增LLM辅助匹配协议与重复端点扫描"
```

---

### Task 13: S-* 代理运行打包协议与校验器

**Files:**
- Create: `experiments/protocols/agent-runs.md`
- Create: `experiments/expkit/runpack.py`
- Test: `tests/test_exp_runpack.py`

- [ ] **Step 1: 写 protocols/agent-runs.md**（S-Full/S−S3/S−Evidence/S−ContextRules 的代理执行协议）：

```markdown
# S-* 代理运行协议（Phase 0b 执行时遵守）

1. 输入：experiments/configs/inputs-manifest.json 冻结的第 7/15 章文本与契约（哈希须复验通过）。
2. 执行：由代理（Claude Code，模型= configs/models.json 的 b01_main 同款）按 .agents/skills 冻结版本完成
   S-Full（完整 S0–S7 语义工作）或对应消融（S−S3 去 S3 用名称去重；S−Evidence S2 不绑定证据跨度；
   S−ContextRules 用 9 类词表但去掉 taxonomy-registry 的边界规则）。
3. 产出：写 experiments/runs/<S-系统名>/<run_id>/，布局与 B0–B3 一致
   （entities/relations/qualifiers/evidence/cost.jsonl；S−Evidence 无 evidence.csv 属预期）。
   实体 id 用 KU 路径（units/<type>/<slug>）；direction 按谓词受控语义（同 goldadapt 口径）。
4. 成本：每阶段一行 cost.jsonl（tokens 估算按代理上下文用量如实记录，usd 按 models.json 价格；
   估算值在 note 字段标 "estimated"——如实呈现，不精确不虚报）。
5. 冻结：runpack.validate 通过后该 run 目录不再修改；重跑用新 run_id。
6. 本协议执行记录（代理会话日志、规则快照 commit）归档 experiments/runs/<sys>/<run_id>/_meta.json。
```

- [ ] **Step 2: 写失败测试**（夹具 run 目录：合法通过；缺 entities.csv 报错；relations 端点未声明实体→仅警告不计错（幻觉指标职责）；cost 行 system 与目录不符→错误；qualifiers 引用不存在 relation_id→错误）→ **Step 3: 实现 runpack.validate(run_dir) -> {"errors": [...], "warnings": [...]}`（复用 inputs.read_csv_rows；错误即 Phase 0b 打包阻断）** → **Step 4: 测试通过** → **Step 5: Commit**

```bash
git add experiments/protocols/agent-runs.md experiments/expkit/runpack.py tests/test_exp_runpack.py
git commit -m "新增S系代理运行协议与产物校验器"
```

---

### Task 14: 真实 API 冒烟（可选执行，密钥缺失则跳过并明示）

**Files:**
- Create: `experiments/runners/smoke.md`（冒烟结果记录，提交）

- [ ] **Step 1: 环境检查**：`python -c "import os; print(os.environ.get('GLM_API_KEY') is not None, os.environ.get('DEEPSEEK_API_KEY') is not None)"`——两者皆缺则本任务记 SKIP 并终止（不视为失败）。
- [ ] **Step 2: b01_main 钉值**：与用户确认 models.json 的 FILL_FREEZE 值（GLM 或 DeepSeek 的具体 model id 与现价），填入并提交（此为该文件首次真实化，Phase 0b 前不再变更）。
- [ ] **Step 3: 小切片冒烟**（每步费用目标 < ¥0.5）：
  - B0：取第 7 章前 ~3,000 字符跑 `b0_naive.run` → runpack/布局核对 + 记录 tokens/usd
  - B1：同切片 `b1_twostage.run`
  - 匹配：对 B0 冒烟实体 vs 手写 5 个金标实体跑 `propose_matches`
  - spans 定位率：Task 3 的真实表读数（无 API 依赖）复核一次
  - B2/B3：`_build_index` 首次真实调用（同一 3,000 字符切片；GraphRAG 若最低输入量要求更高则放大到满足线并在 smoke.md 说明）——验证框架层与钉版本的接口假设
- [ ] **Step 4: smoke.md 记录**（每步：输入量、调用数、tokens、usd、产物路径、异常）；问题如实记录，修复另开任务，不在本任务静默调试循环超过 2 轮。
- [ ] **Step 5: Commit**（`新增真实API冒烟记录与b01主模型钉值`；SKIP 情形提交说明性 smoke.md）。

---

### Task 15: 全量回归与收尾

- [ ] **Step 1: `python -m pytest tests/test_exp_*.py -v` 全过（预期 50+ 项）；`python -m pytest -q` 全量（预存 1 失败不计）**
- [ ] **Step 2: README 用法段补 runners 命令（B0/B1/B2/B3 CLI 示例与 --sources 参数）与 protocols/ 链接**
- [ ] **Step 3: Commit**（`补充运行器用法并完成计划2收尾`）

---

## 与基础层接线备注的对应

| 接线备注 | 本计划落地 |
|---|---|
| ①resolver 单源化 | Task 4（span_resolver=None 即桩，删 resolver_is_stub） |
| ②金标适配器缺口 | Task 5+11（方向表派生 + 改名/方向合成/裁决过滤） |
| 重复端点对 121 组 | Task 12（scan_duplicate_endpoints 进匹配协议预备）+ Task 13 协议第 3 条方向口径 |
| grounded 集合决策 | Task 7 实现 B0 后在 rule_layer 的 grounded 口径说明中补一句：grounded=gold∪run 自声明（B0/B1 实体均为自声明；与金标 id 同名碰撞的风险由匹配协议的 id 命名空间隔离——系统 id 是 slug，金标 id 是 KU 路径，实际不相交）——写入 ANALYSIS-PLAN 待冻结节 |
| score_relations 重复键守卫 | 本计划不改守卫（裁定属 Phase 1a）；计划 3/4 在真实审定金标首次流经评分时须做"同端点对拆键"决策（如键加谓词维度或裁决合并），届时回写基础层计划接线备注 |
