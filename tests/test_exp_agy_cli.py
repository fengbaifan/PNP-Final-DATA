"""agy_cli 客户端单测：argv/stdin 自动切换、.cmd 垫片、usage（含 thinking_tokens +
cache_read_tokens）映射、错误不盲目重试、超时树杀重试、角色分发（claude-cli 与 agy-cli 并存）。
离线 monkeypatch，零真实 CLI 调用。"""
from __future__ import annotations

import json
import subprocess

import pytest

from experiments.expkit.runtime import agy_cli, claude_cli, llm

CFG = {
    "provider": "agy-cli",
    "cli": "agy",
    "model": "gemini-4-hydrogen",
    "prices": {"in_per_1m": 10.8, "out_per_1m": 54.0},
}


def _agy_json(**override) -> str:
    obj = {
        "conversation_id": "conv-123",
        "status": "SUCCESS",
        "response": '{"supported": true, "reason": "一致"}',
        "num_turns": 1,
        "duration_seconds": 1.2,
        "usage": {
            "input_tokens": 100,
            "output_tokens": 20,
            "thinking_tokens": 30,
            "cache_read_tokens": 15,
            "total_tokens": 165,
        },
    }
    obj.update(override)
    return json.dumps(obj, ensure_ascii=False)


class FakePopen:
    def __init__(self, outcome, cmd, kw):
        self._outcome = outcome
        self._consumed = False
        self.cmd, self.kw = list(cmd), dict(kw)
        self.pid = 7788
        self.returncode = 0
        self.killed = False
        self.communicate_calls = []

    def communicate(self, input=None, timeout=None):
        self.communicate_calls.append({"input": input, "timeout": timeout})
        if self._consumed:
            return "", ""
        self._consumed = True
        o = self._outcome
        if isinstance(o, Exception):
            raise o
        stdout, rc = o[0], o[1]
        self.returncode = rc
        return stdout, o[2] if len(o) > 2 else ""

    def kill(self):
        self.killed = True


class FakeCli:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.popens = []
        self.taskkills = []

    def popen(self, cmd, **kw):
        proc = FakePopen(self.outcomes.pop(0), cmd, kw)
        self.popens.append(proc)
        return proc

    def run(self, cmd, **kw):
        self.taskkills.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")


def _patch_agy(monkeypatch, fake, which="C:/Users/test/AppData/Local/agy/bin/agy.exe"):
    monkeypatch.setattr(agy_cli.subprocess, "Popen", fake.popen)
    monkeypatch.setattr(agy_cli.subprocess, "run", fake.run)
    monkeypatch.setattr(agy_cli.shutil, "which", lambda name: which)


def _flag(cmd, name):
    return cmd[cmd.index(name) + 1]


def test_short_prompt_uses_inline_flag_and_devnull_stdin(monkeypatch):
    fake = FakeCli([(_agy_json(), 0)])
    _patch_agy(monkeypatch, fake)
    c = agy_cli.AgyCliClient(CFG)
    reply, usage = c.chat([{"role": "user", "content": "请判定该答案"}])
    assert '"supported": true' in reply
    # prompt_tokens = 100 + 15 = 115; completion_tokens = 20 + 30(thinking) = 50
    assert usage == {"prompt_tokens": 115, "completion_tokens": 50}
    proc = fake.popens[0]
    cmd = proc.cmd
    assert _flag(cmd, "--output-format") == "json"
    assert _flag(cmd, "--model") == "gemini-4-hydrogen"
    assert _flag(cmd, "-p") == "请判定该答案"
    assert proc.kw["stdin"] is subprocess.DEVNULL
    assert proc.communicate_calls[0] == {"input": None, "timeout": 600}


def test_long_prompt_falls_back_to_stdin_pipe(monkeypatch):
    fake = FakeCli([(_agy_json(response="OK"), 0)])
    _patch_agy(monkeypatch, fake)
    c = agy_cli.AgyCliClient(CFG)
    huge_prompt = "X" * 20000
    reply, _ = c.chat([{"role": "user", "content": huge_prompt}])
    assert reply == "OK"
    proc = fake.popens[0]
    assert proc.cmd[-1] == "-p"
    assert huge_prompt not in proc.cmd
    assert proc.kw["stdin"] is subprocess.PIPE
    assert proc.communicate_calls[0]["input"] == huge_prompt


def test_cmd_shim_uses_comspec_and_stdin(monkeypatch):
    fake = FakeCli([(_agy_json(response="SHIM_OK"), 0)])
    _patch_agy(monkeypatch, fake, which="C:/fake/agy.cmd")
    monkeypatch.setenv("ComSpec", "C:/Windows/fake_cmd.exe")
    c = agy_cli.AgyCliClient(CFG)
    reply, _ = c.chat([{"role": "user", "content": "a & b | c"}])
    assert reply == "SHIM_OK"
    proc = fake.popens[0]
    assert proc.cmd[:5] == ["C:/Windows/fake_cmd.exe", "/d", "/s", "/c", "C:/fake/agy.cmd"]
    assert proc.kw["stdin"] is subprocess.PIPE
    assert proc.communicate_calls[0]["input"] == "a & b | c"


def test_error_status_raises_without_retry(monkeypatch):
    fake = FakeCli([(_agy_json(status="ERROR", error="model unauthorized"), 0)])
    _patch_agy(monkeypatch, fake)
    c = agy_cli.AgyCliClient(CFG)
    with pytest.raises(llm.LLMError, match="unauthorized"):
        c.chat([{"role": "user", "content": "q"}])
    assert len(fake.popens) == 1


def test_timeout_tree_kills_and_retries(monkeypatch):
    fake = FakeCli([subprocess.TimeoutExpired("agy", 600), (_agy_json(response="RETRY_OK"), 0)])
    _patch_agy(monkeypatch, fake)
    c = agy_cli.AgyCliClient(CFG, retry_delay=0)
    assert c.chat([{"role": "user", "content": "q"}])[0] == "RETRY_OK"
    assert len(fake.popens) == 2
    assert fake.taskkills == [["taskkill", "/F", "/T", "/PID", "7788"]]


def test_client_for_role_dispatches_both_claude_and_agy(monkeypatch):
    _patch_agy(monkeypatch, FakeCli([]))
    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: "C:/fake/claude.exe")
    models = {
        "roles": {
            "judge_a": {"provider": "claude-cli", "cli": "claude", "model": "glm-5.4",
                        "prices": {"in_per_1m": 8.0, "out_per_1m": 28.0}},
            "judge_b": dict(CFG),
        }
    }
    ja = llm.client_for_role(models, "judge_a")
    jb = llm.client_for_role(models, "judge_b")
    assert isinstance(ja, claude_cli.ClaudeCliClient) and ja.model == "glm-5.4"
    assert isinstance(jb, agy_cli.AgyCliClient) and jb.model == "gemini-4-hydrogen"
