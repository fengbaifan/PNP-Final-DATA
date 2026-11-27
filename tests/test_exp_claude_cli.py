"""claude_cli 客户端：argv/stdin 契约、usage 映射、错误与重试、角色分发、
超时树杀与角色级执行参数（cli_env / cli_timeout_s，2026-11-22）。
不调真实 claude CLI：subprocess.Popen/run 与 shutil.which 全部 monkeypatch
（对位 test_exp_llm.py 的 FakeTransport 注入式离线测法）。"""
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


class FakePopen:
    """subprocess.Popen 替身：首次 communicate 按配额吐 (stdout, rc[, stderr])
    或抛异常，之后（树杀后的收尸排空）恒返回空串；记录 argv、启动 kw 与
    communicate 调用；kill 记账。"""

    def __init__(self, outcome, cmd, kw):
        self._outcome = outcome
        self._consumed = False
        self.cmd, self.kw = list(cmd), dict(kw)
        self.pid = 4242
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
    """Popen 工厂 + taskkill 记录器：outcomes 跨实例按序消费——一次 chat 的
    N 次重试 = N 个 Popen 实例。"""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.popens = []
        self.taskkills = []

    def popen(self, cmd, **kw):
        proc = FakePopen(self.outcomes.pop(0), cmd, kw)
        self.popens.append(proc)
        return proc

    def run(self, cmd, **kw):          # _kill_tree 的 taskkill 走 subprocess.run
        self.taskkills.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")


def _patch_cli(monkeypatch, fake, which="C:/fake/claude.exe"):
    monkeypatch.setattr(claude_cli.subprocess, "Popen", fake.popen)
    monkeypatch.setattr(claude_cli.subprocess, "run", fake.run)
    monkeypatch.setattr(claude_cli.shutil, "which", lambda name: which)


def _flag(cmd, name):
    return cmd[cmd.index(name) + 1]


def test_single_turn_stdin_verbatim_and_argv(monkeypatch):
    """单轮：提示词原样经 stdin 送入（不调整提示词）；argv 含零工具与模型钉死。"""
    fake = FakeCli([(_result_json(), 0)])
    _patch_cli(monkeypatch, fake)
    c = claude_cli.ClaudeCliClient(CFG)
    reply, usage = c.chat([{"role": "user", "content": "PROMPT原文"}])
    assert reply == "回复"
    assert usage == {"prompt_tokens": 13, "completion_tokens": 5}  # 10+2+1 归并
    proc = fake.popens[0]
    cmd = proc.cmd
    assert cmd[0] == "C:/fake/claude.exe" and "-p" in cmd
    for flag in ("--bare", "--strict-mcp-config", "--no-session-persistence"):
        assert flag in cmd
    assert _flag(cmd, "--tools") == ""                       # 零工具
    assert _flag(cmd, "--output-format") == "json"
    assert _flag(cmd, "--max-turns") == "1"
    assert _flag(cmd, "--model") == "glm-5.3"
    kw = proc.kw
    assert kw["encoding"] == "utf-8" and kw["errors"] == "replace"
    assert kw["stdin"] is subprocess.PIPE and kw["stdout"] is subprocess.PIPE
    assert kw["cwd"] and kw["cwd"] != str(__import__("pathlib").Path.cwd())
    # 提示词单轮原样 + 超时缺省 600
    assert proc.communicate_calls[0] == {"input": "PROMPT原文", "timeout": 600}


def test_multi_turn_flattens_transcript(monkeypatch):
    """多轮（重试反馈）：摊平为 [用户]/[助手] 转录，内容逐字不改。"""
    fake = FakeCli([(_result_json(), 0)])
    _patch_cli(monkeypatch, fake)
    c = claude_cli.ClaudeCliClient(CFG)
    c.chat([{"role": "user", "content": "第一问"},
            {"role": "assistant", "content": "旧答"},
            {"role": "user", "content": "修正反馈"}])
    sent = fake.popens[0].communicate_calls[0]["input"]
    assert "[用户]\n第一问" in sent and "[助手]\n旧答" in sent and "[用户]\n修正反馈" in sent


def test_cmd_shim_launches_via_comspec(monkeypatch):
    """npm 安装的 .cmd 垫片：CreateProcess 不能直接执行，须经 cmd.exe 转发。"""
    fake = FakeCli([(_result_json(), 0)])
    _patch_cli(monkeypatch, fake, which="C:/fake/claude.CMD")
    monkeypatch.setenv("ComSpec", "C:/Windows/fake_cmd.exe")
    c = claude_cli.ClaudeCliClient(CFG)
    assert c.chat([{"role": "user", "content": "q"}])[0] == "回复"
    cmd = fake.popens[0].cmd
    assert cmd[:5] == ["C:/Windows/fake_cmd.exe", "/d", "/s", "/c",
                       "C:/fake/claude.CMD"]
    assert _flag(cmd, "--model") == "glm-5.3"     # flags 照常在垫片之后


def test_cli_env_injected_and_inherited(monkeypatch):
    """角色 cli_env 注入子进程环境（继承 os.environ 再覆盖）。"""
    fake = FakeCli([(_result_json(), 0)])
    _patch_cli(monkeypatch, fake)
    cfg = {**CFG, "cli_env": {"CLAUDE_CODE_MAX_OUTPUT_TOKENS": "128000"}}
    claude_cli.ClaudeCliClient(cfg).chat([{"role": "user", "content": "q"}])
    env = fake.popens[0].kw["env"]
    assert env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "128000"
    assert env["PATH"] == __import__("os").environ["PATH"]   # 继承不切断
    # 未配置 cli_env 时不显式传 env（缺省继承）
    fake2 = FakeCli([(_result_json(), 0)])
    _patch_cli(monkeypatch, fake2)
    claude_cli.ClaudeCliClient(CFG).chat([{"role": "user", "content": "q"}])
    assert "env" not in fake2.popens[0].kw


def test_timeout_from_role_config(monkeypatch):
    """cli_timeout_s 角色字段覆盖缺省 600；显式 timeout 形参优先于角色字段。"""
    fake = FakeCli([(_result_json(), 0)])
    _patch_cli(monkeypatch, fake)
    claude_cli.ClaudeCliClient({**CFG, "cli_timeout_s": 2400}).chat(
        [{"role": "user", "content": "q"}])
    assert fake.popens[0].communicate_calls[0]["timeout"] == 2400
    fake2 = FakeCli([(_result_json(), 0)])
    _patch_cli(monkeypatch, fake2)
    claude_cli.ClaudeCliClient({**CFG, "cli_timeout_s": 2400},
                               timeout=99).chat([{"role": "user", "content": "q"}])
    assert fake2.popens[0].communicate_calls[0]["timeout"] == 99


def test_timeout_tree_kills_then_retries(monkeypatch):
    """超时→杀整树（Windows 分支：taskkill /F /T /PID + 兜底 kill）→退避重试。
    实跑教训（2026-11-21）：.cmd 垫片下只杀直接子进程会残留 claude.exe 持
    管道，排空永久悬挂、重试永不发生——本测试钉住树杀路径。"""
    fake = FakeCli([subprocess.TimeoutExpired("claude", 600),
                    (_result_json(), 0)])
    _patch_cli(monkeypatch, fake)
    c = claude_cli.ClaudeCliClient(CFG, retry_delay=0)
    assert c.chat([{"role": "user", "content": "q"}])[0] == "回复"
    assert len(fake.popens) == 2                       # 重试真的发生了
    assert fake.taskkills == [["taskkill", "/F", "/T", "/PID", "4242"]]
    assert fake.popens[0].killed                       # 兜底直杀
    # 收尸排空：第二次 communicate 无 input、带短超时
    assert fake.popens[0].communicate_calls[1] == {"input": None, "timeout": 30}


def test_cost_row_keys_match_chatclient(monkeypatch):
    """成本行键位与 ChatClient.cost_row 完全同式（价格自角色 prices）。"""
    _patch_cli(monkeypatch, FakeCli([]))          # 不真调，只为过 which 解析
    c = claude_cli.ClaudeCliClient(CFG)
    row = c.cost_row({"prompt_tokens": 13, "completion_tokens": 5},
                     system="synth", run_id="synth",
                     stage="extract_windows", seconds=1.2345)
    assert row == {"system": "synth", "run_id": "synth",
                   "stage": "extract_windows", "tokens_in": 13, "tokens_out": 5,
                   "calls": 1, "usd": 0.0, "cny": 0.0, "currency": "CNY", "seconds": 1.234}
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
    fake = FakeCli([(_result_json(is_error=True,
                                  result="API Error: 401 unauthorized"), 0)])
    _patch_cli(monkeypatch, fake)
    c = claude_cli.ClaudeCliClient(CFG)
    with pytest.raises(llm.LLMError, match="401"):
        c.chat([{"role": "user", "content": "q"}])
    assert len(fake.popens) == 1


def test_nonzero_exit_retries_then_succeeds(monkeypatch):
    fake = FakeCli([("", 1, "crash"), (_result_json(), 0)])
    _patch_cli(monkeypatch, fake)
    c = claude_cli.ClaudeCliClient(CFG, retry_delay=0)
    assert c.chat([{"role": "user", "content": "q"}])[0] == "回复"
    assert len(fake.popens) == 2


def test_timeout_retries_exhausted(monkeypatch):
    fake = FakeCli([subprocess.TimeoutExpired("claude", 600)] * 2)
    _patch_cli(monkeypatch, fake)
    c = claude_cli.ClaudeCliClient(CFG, max_retries=1, retry_delay=0)
    with pytest.raises(llm.LLMError, match="重试耗尽"):
        c.chat([{"role": "user", "content": "q"}])
    assert len(fake.popens) == 2
    assert len(fake.taskkills) == 2


def test_client_for_role_dispatches_claude_cli(monkeypatch):
    """provider=claude-cli 的角色换装 ClaudeCliClient，其余仍 ChatClient。"""
    _patch_cli(monkeypatch, FakeCli([]))
    monkeypatch.setenv("T_KEY", "k")
    models = {"roles": {
        "draft_b": dict(CFG),
        "onestep_main": {"provider": "deepseek", "base_url": "https://api.test/v1",
                    "api_key_env": "T_KEY", "model": "m",
                    "prices": {"in_per_1m": 1.0, "out_per_1m": 2.0}}}}
    b = llm.client_for_role(models, "draft_b")
    assert isinstance(b, claude_cli.ClaudeCliClient) and b.model == "glm-5.3"
    assert isinstance(llm.client_for_role(models, "onestep_main"), llm.ChatClient)
    with pytest.raises(KeyError):
        llm.client_for_role(models, "nope")
