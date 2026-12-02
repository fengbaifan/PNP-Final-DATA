"""批量调用模型的小件：带错误反馈重试的单次调用、任务级断点日志、有界线程池、成本行追加。

窗口草稿抽取（expkit/synth/preannotate）与 E2 审计行预裁决（expkit/audit/preannotate）共用这一套。
"""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from experiments.expkit.runtime import jsonio

_COST_LOCK = threading.Lock()


def append_cost_row(client, usage, cost_path: Path, stage: str, seconds: float,
          run_id: str = "synth") -> None:
    """把一次模型调用的成本行追加到 cost_path（system 记 "synth"）；多线程下逐行写入不交错。"""
    row = client.cost_row(usage, system="synth", run_id=run_id,
                          stage=stage, seconds=round(seconds, 3))
    row.setdefault("system", "synth")
    with _COST_LOCK:
        with open(cost_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def _call_client_chat(client, messages: list[dict], json_schema: dict | None = None):
    if json_schema is not None:
        try:
            return client.chat(messages, json_schema=json_schema)
        except TypeError:
            return client.chat(messages)
    return client.chat(messages)


def chat_until_ok(client, prompt: str, check, retries: int,
                   json_schema: dict | None = None):
    """调一次模型并让 check 校验解析出的 JSON 对象；有问题就带着问题清单重试，最多 retries 次。

    返回 (校验通过的对象或最后一次的对象, 问题清单或 None, 累计用量, 累计秒数)。"""
    messages: list[dict] = [{"role": "user", "content": prompt}]
    problems: list[str] | None = None
    accepted = None
    usage_sum: dict = {}
    elapsed = 0.0
    for attempt in range(retries + 1):
        t0 = time.monotonic()
        reply, usage = _call_client_chat(client, messages, json_schema=json_schema)
        elapsed += time.monotonic() - t0
        for k, v in usage.items():
            usage_sum[k] = usage_sum.get(k, 0) + v
        try:
            obj = jsonio.extract_json_object(reply)
        except (ValueError, json.JSONDecodeError) as exc:
            problems, accepted = [f"输出无法解析为 JSON 对象（{exc}）"], None
        else:
            problems, accepted = check(obj)
        if not problems:
            return accepted, None, dict(usage_sum), elapsed
        if attempt < retries:
            messages = messages + [
                {"role": "assistant", "content": reply},
                {"role": "user", "content":
                    "以下问题需修正：" + "；".join(problems)
                    + "。只输出要求的 JSON，不要任何其他文字。"},
            ]
    return accepted, problems, dict(usage_sum), elapsed


class ProgressLog:
    """任务级断点日志：每完成一个任务追加一行 JSON；重开时读回已完成的任务键，尾部写坏的半行丢弃。"""

    def __init__(self, path):
        self.path = Path(path)
        self.done: dict[str, dict] = {}
        if self.path.exists():
            with open(self.path, encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(rec, dict) and "key" in rec:
                        self.done[str(rec["key"])] = rec
        self._lock = threading.Lock()

    def record(self, key, accepted, problems, usage, seconds) -> None:
        rec = {"key": str(key), "accepted": accepted, "problems": problems,
               "usage": usage, "seconds": round(seconds, 3)}
        with self._lock:
            if self.path.exists() and self.path.stat().st_size:
                with open(self.path, "rb") as fh:
                    fh.seek(-1, 2)
                    tail_is_newline = fh.read(1) == b"\n"
                if not tail_is_newline:
                    with open(self.path, "a", encoding="utf-8") as fh:
                        fh.write("\n")
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self.done[str(key)] = rec


def run_pool(items: list, work, concurrency: int) -> None:
    """有界线程池逐个处理 items；出错的收集起来，全部跑完后抛出第一个错误。"""
    if not items:
        return
    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futures = [pool.submit(work, it) for it in items]
        first_exc: Exception | None = None
        try:
            for fut in futures:
                try:
                    fut.result()
                except Exception as exc:
                    if first_exc is None:
                        first_exc = exc
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        if first_exc is not None:
            raise first_exc
