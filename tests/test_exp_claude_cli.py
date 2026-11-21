"""claude_cli 客户端：argv/stdin 契约、usage 映射、错误与重试、角色分发。
不调真实 claude CLI：subprocess.run 与 shutil.which 全部 monkeypatch（对位
test_exp_llm.py 的 FakeTransport 注入式离线测法）。"""
import json
import subprocess

import pytest

from experiments.expkit.runtime import claude_cli, llm

CFG = {"provider": "claude-cli", "cli": "claude", "model": "glm-5.3",
       "prices": {"in_per_1m": 0.0, "out_per_1m": 0.0}}


def _result_json(**override):
    """--output-format json 的 result 对象样本（字段名照官方 ResultMessage）。"""
    obj = {"type": "result", "subtype": "success", "is_error": False,
           "result": "回复",
           "usage": {"input_tokens": 10, "output_tokens": 5,
                     "cache_read_input_tokens": 2,
                     "cache_creation_input_tokens": 1}}
    obj.update(override)
    return json.dumps(obj, ensure_ascii=False)


class FakeRun:
    """subprocess.run 替身：按序吐 stdout 字符串 / CompletedProcess / 异常。"""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def __call__(self, cmd, **kw):
        self.calls.append({"cmd": list(cmd), **kw})
        o = self.outcomes.pop(0)
        if isinstance(o, Exception):
            raise o
        if isinstance(o, str):
            return subprocess.CompletedProcess(cmd, 0, stdout=o, stderr="")
        return o


def _patch_cli(monkeypatch, fake, which="C:/fake/claude.exe"):
    monkeypatch.setattr(claude_cli.subprocess, "run", fake)
    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: which)


def _flag(cmd, name):
    return cmd[cmd.index(name) + 1]


def test_single_turn_stdin_verbatim_and_argv(monkeypatch):
    """单轮：提示词原样走 stdin（不调整提示词）；argv 含零工具与模型钉死。"""
    fake = FakeRun([_result_json()])
    _patch_cli(monkeypatch, fake)
    c = claude_cli.ClaudeCliClient(CFG)
    reply, usage = c.chat([{"role": "user", "content": "PROMPT原文"}])
    assert reply == "回复"
    assert usage == {"prompt_tokens": 13, "completion_tokens": 5}  # 10+2+1 归并
    kw = fake.calls[0]
    assert kw["input"] == "PROMPT原文"
    cmd = kw["cmd"]
    assert cmd[0] == "C:/fake/claude.exe" and "-p" in cmd
    for flag in ("--bare", "--strict-mcp-config", "--no-session-persistence"):
        assert flag in cmd
    assert _flag(cmd, "--tools") == ""                       # 零工具
    assert _flag(cmd, "--output-format") == "json"
    assert _flag(cmd, "--max-turns") == "1"
    assert _flag(cmd, "--model") == "glm-5.3"
    assert kw["encoding"] == "utf-8" and kw["errors"] == "replace"
    assert kw["timeout"] == 600 and kw["capture_output"] and kw["text"]
    assert kw["cwd"] and kw["cwd"] != str(__import__("pathlib").Path.cwd())


def test_multi_turn_flattens_transcript(monkeypatch):
    """多轮（重试反馈）：摊平为 [用户]/[助手] 转录，内容逐字不改。"""
    fake = FakeRun([_result_json()])
    _patch_cli(monkeypatch, fake)
    c = claude_cli.ClaudeCliClient(CFG)
    c.chat([{"role": "user", "content": "第一问"},
            {"role": "assistant", "content": "旧答"},
            {"role": "user", "content": "修正反馈"}])
    sent = fake.calls[0]["input"]
    assert "[用户]\n第一问" in sent and "[助手]\n旧答" in sent and "[用户]\n修正反馈" in sent


def test_cmd_shim_launches_via_comspec(monkeypatch):
    """npm 安装的 .cmd 垫片：CreateProcess 不能直接执行，须经 cmd.exe 转发。"""
    fake = FakeRun([_result_json()])
    _patch_cli(monkeypatch, fake, which="C:/fake/claude.CMD")
    monkeypatch.setenv("ComSpec", "C:/Windows/fake_cmd.exe")
    c = claude_cli.ClaudeCliClient(CFG)
    assert c.chat([{"role": "user", "content": "q"}])[0] == "回复"
    cmd = fake.calls[0]["cmd"]
    assert cmd[:5] == ["C:/Windows/fake_cmd.exe", "/d", "/s", "/c",
                       "C:/fake/claude.CMD"]
    assert _flag(cmd, "--model") == "glm-5.3"     # flags 照常在垫片之后


def test_cost_row_keys_match_chatclient(monkeypatch):
    """成本行键位与 ChatClient.cost_row 完全同式（价格自角色 prices）。"""
    _patch_cli(monkeypatch, FakeRun([]))          # 不真调，只为过 which 解析
    c = claude_cli.ClaudeCliClient(CFG)
    row = c.cost_row({"prompt_tokens": 13, "completion_tokens": 5},
                     system="synth", run_id="synth",
                     stage="extract_windows", seconds=1.2345)
    assert row == {"system": "synth", "run_id": "synth",
                   "stage": "extract_windows", "tokens_in": 13, "tokens_out": 5,
                   "calls": 1, "usd": 0.0, "seconds": 1.234}
    priced = claude_cli.ClaudeCliClient(
        {**CFG, "prices": {"in_per_1m": 2.0, "out_per_1m": 8.0}})
    usd = priced.cost_row({"prompt_tokens": 13, "completion_tokens": 5},
                          system="s", run_id="r", stage="t", seconds=0)["usd"]
    assert usd == round(13 / 1e6 * 2.0 + 5 / 1e6 * 8.0, 8)


def test_missing_cli_raises(monkeypatch):
    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: None)
    with pytest.raises(llm.LLMError, match="PATH"):
        claude_cli.ClaudeCliClient(CFG)


def test_is_error_raises_without_retry(monkeypatch):
    """result 对象自报 is_error（如认证失败）：确定性错误，不重试。"""
    fake = FakeRun([_result_json(is_error=True, result="API Error: 401 unauthorized")])
    _patch_cli(monkeypatch, fake)
    c = claude_cli.ClaudeCliClient(CFG)
    with pytest.raises(llm.LLMError, match="401"):
        c.chat([{"role": "user", "content": "q"}])
    assert len(fake.calls) == 1


def test_nonzero_exit_retries_then_succeeds(monkeypatch):
    fake = FakeRun([
        subprocess.CompletedProcess(["claude"], 1, stdout="", stderr="crash"),
        _result_json()])
    _patch_cli(monkeypatch, fake)
    c = claude_cli.ClaudeCliClient(CFG, retry_delay=0)
    assert c.chat([{"role": "user", "content": "q"}])[0] == "回复"
    assert len(fake.calls) == 2


def test_timeout_retries_exhausted(monkeypatch):
    fake = FakeRun([subprocess.TimeoutExpired("claude", 600)] * 2)
    _patch_cli(monkeypatch, fake)
    c = claude_cli.ClaudeCliClient(CFG, max_retries=1, retry_delay=0)
    with pytest.raises(llm.LLMError, match="重试耗尽"):
        c.chat([{"role": "user", "content": "q"}])
    assert len(fake.calls) == 2


def test_client_for_role_dispatches_claude_cli(monkeypatch):
    """provider=claude-cli 的角色换装 ClaudeCliClient，其余仍 ChatClient。"""
    _patch_cli(monkeypatch, FakeRun([]))
    monkeypatch.setenv("T_KEY", "k")
    models = {"roles": {
        "draft_b": dict(CFG),
        "b0_main": {"provider": "deepseek", "base_url": "https://api.test/v1",
                    "api_key_env": "T_KEY", "model": "m",
                    "prices": {"in_per_1m": 1.0, "out_per_1m": 2.0}}}}
    b = llm.client_for_role(models, "draft_b")
    assert isinstance(b, claude_cli.ClaudeCliClient) and b.model == "glm-5.3"
    assert isinstance(llm.client_for_role(models, "b0_main"), llm.ChatClient)
    with pytest.raises(KeyError):
        llm.client_for_role(models, "nope")
