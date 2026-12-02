"""OpenAI 兼容 LLM 客户端（DeepSeek/GLM 等）：/chat/completions、重试、成本行。

密钥只从环境变量读取；ChatClient 构造时自动装载 experiments/configs/.env（其次
仓库根 .env），已设环境变量优先；transport 可注入以便离线测试。
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import requests

from experiments.expkit.runtime import envload
class LLMError(RuntimeError):
    pass


RETRYABLE = {429, 500, 502, 503, 504}


def _requests_post(url, headers, payload, timeout):
    """真实传输：把 requests.Response 适配成 transport 协议字典。"""
    resp = requests.post(url, headers=headers, json=payload, timeout=timeout)
    return {"status_code": resp.status_code, "json": resp.json}


def _body_text(resp) -> str:
    """诊断用：尽量给出响应体文本；非 JSON（如 401/403 的 HTML 错误页）用占位，
    保证状态码始终出现在错误信息里而不被解析失败掩盖。"""
    try:
        return str(resp["json"]())
    except Exception:
        return "<non-json body>"


class ChatClient:
    #: 本客户端走的采样通道，运行记录据此写（见 runners.common.sampling_record）
    SAMPLING_CHANNEL = "http"

    def __init__(self, model_cfg: dict, transport=None, max_retries: int = 3,
                 timeout: int = 180, retry_delay: float = 2.0):
        self.cfg = model_cfg
        self.base_url = str(model_cfg["base_url"]).rstrip("/")
        self.model = model_cfg["model"]
        self.api_key_env = model_cfg.get("api_key_env", "OPENAI_API_KEY")
        self.prices = model_cfg.get("prices", {"in_per_1m": 0.0, "out_per_1m": 0.0})
        # 思考模式开关（2026-11-21 增设）：deepseek-flash 默认思考计费——
        # completion_tokens 含 reasoning_content（Twostage 实测 ~95% 输出账单是
        # 思考、现行代码只读 content 故不可见）。角色配 "thinking": "disabled"
        # 等值时注入 {"thinking": {"type": <值>}}（端点原生 ThinkingOption，
        # 实测 ent 调用 out 9,066→504、47s→3s）；缺省 None 不注入。
        self.thinking = model_cfg.get("thinking")
        self._transport = transport or _requests_post
        self.max_retries = max_retries
        self.timeout = timeout
        self.retry_delay = retry_delay
        envload.load_local_env()   # 物化本地 .env（setdefault，真实环境优先）
        self.api_key = os.environ.get(self.api_key_env)
        if not self.api_key:
            raise LLMError(f"缺环境变量 {self.api_key_env}")

    def chat(self, messages: list[dict], temperature: float = 0.0,
             max_tokens: int | None = None,
             json_schema: dict | None = None) -> tuple[str, dict]:
        payload: dict = {"model": self.model, "messages": messages,
                         "temperature": temperature}   # 本通道真下发；run 元数据的
                         # temperature 记号以 runners.common.sampling_record 为准
        if max_tokens:
            payload["max_tokens"] = max_tokens
        if self.thinking:
            payload["thinking"] = {"type": self.thinking}
        json_mode = self.cfg.get("json_mode")
        if json_schema is not None and json_mode == "json_schema":
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "extraction_output", "strict": True, "schema": json_schema},
            }
        elif json_schema is not None and json_mode == "json_object":
            payload["response_format"] = {"type": "json_object"}
        headers = {"Authorization": f"Bearer {self.api_key}",
                   "Content-Type": "application/json"}
        url = f"{self.base_url}/chat/completions"
        last = None
        for attempt in range(self.max_retries + 1):
            try:
                resp = self._transport(url, headers, payload, self.timeout)
            except requests.RequestException as exc:
                last = f"network: {exc}"
            else:
                if resp["status_code"] == 200:
                    try:
                        data = resp["json"]()
                        usage = {"prompt_tokens": data["usage"]["prompt_tokens"],
                                 "completion_tokens": data["usage"]["completion_tokens"]}
                        return data["choices"][0]["message"]["content"], usage
                    except (json.JSONDecodeError, requests.JSONDecodeError,
                            KeyError, IndexError, TypeError) as exc:
                        raise LLMError(
                            f"响应解析失败 status=200 model={self.model}: {exc}")
                if resp["status_code"] not in RETRYABLE:
                    raise LLMError(
                        f"HTTP {resp['status_code']}: {_body_text(resp)}")
                last = f"HTTP {resp['status_code']}"
            if attempt < self.max_retries:
                time.sleep(self.retry_delay * (2 ** attempt))
        raise LLMError(f"重试耗尽（{self.max_retries} 次）：{last}")

    def cost_row(self, usage: dict, system: str, run_id: str, stage: str,
                 seconds: float) -> dict:
        usd = (usage["prompt_tokens"] / 1e6 * self.prices["in_per_1m"]
               + usage["completion_tokens"] / 1e6 * self.prices["out_per_1m"])
        amt = round(usd, 8)
        return {"system": system, "run_id": run_id, "stage": stage,
                "tokens_in": usage["prompt_tokens"],
                "tokens_out": usage["completion_tokens"], "calls": 1,
                "usd": amt, "cny": amt, "currency": "CNY",
                "seconds": round(seconds, 3)}


#: models.json 顶层代码会读的键。出现别的键，读取器就报错：免得配置里堆着改了也没有用的东西。
#: 角色内部的键因通道而异（接口角色、命令行角色各读各的），不在这里列白名单。
MODELS_TOP_LEVEL_KEYS = ("comment", "roles")


def load_models(path) -> dict:
    models = json.loads(Path(path).read_text(encoding="utf-8"))
    unknown = sorted(set(models) - set(MODELS_TOP_LEVEL_KEYS))
    if unknown:
        raise ValueError(f"models.json 有代码不读的顶层键：{', '.join(unknown)}（{path}）")
    return models


def client_for_role(models: dict, role: str, *, cache_namespace: str | None = None,
                    cache_path: Path | str | None = None, **kw):
    """按角色构造客户端：
    - provider=="claude-cli" 换装 runtime.claude_cli.ClaudeCliClient（claude -p 无头通道）
    - provider=="agy-cli"    换装 runtime.agy_cli.AgyCliClient（agy -p 无头通道）
    - 其余走 OpenAI 兼容 ChatClient。
    可选传入 `cache_namespace` 启用 SQLite 请求级断点续跑缓存。"""
    if role not in models["roles"]:
        raise KeyError(f"models.json 无角色 {role}")
    cfg = models["roles"][role]
    provider = cfg.get("provider")
    if provider == "claude-cli":
        from experiments.expkit.runtime.claude_cli import ClaudeCliClient
        cli = ClaudeCliClient(cfg, **kw)
    elif provider == "agy-cli":
        from experiments.expkit.runtime.agy_cli import AgyCliClient
        cli = AgyCliClient(cfg, **kw)
    else:
        cli = ChatClient(cfg, **kw)
    if cache_namespace:
        from experiments.expkit.runtime import cache as cache_mod
        return cache_mod.wrap_client(
            cli,
            namespace=cache_namespace,
            cache_path=cache_path or cache_mod.DEFAULT_CACHE_PATH,
        )
    return cli
