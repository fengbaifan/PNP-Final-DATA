import os

from experiments.expkit.runtime import envload, llm
from experiments.expkit.freeze import inputs
from experiments.runners import common


def _clear(monkeypatch, *names):
    # 测试自洁：所有可能注入 os.environ 的变量名先 delenv 注册（monkeypatch
    # teardown 恢复"原本不存在"状态），防假值或真密钥泄进后续测试进程。
    for n in names:
        monkeypatch.delenv(n, raising=False)


def test_load_local_env_loads_new_names(tmp_path, monkeypatch):
    # 基本装载：tmp .env 的 KEY=VALUE 进 os.environ，返回名单只含该名；
    # 首个 = 前后 strip。
    _clear(monkeypatch, "PNP_ENVLOAD_K1")
    f = tmp_path / ".env"
    f.write_text("PNP_ENVLOAD_K1 = fake-value-1 \n", encoding="utf-8")
    loaded = envload.load_local_env([f])
    assert loaded == ["PNP_ENVLOAD_K1"]
    assert os.environ["PNP_ENVLOAD_K1"] == "fake-value-1"


def test_load_local_env_does_not_override_existing(tmp_path, monkeypatch):
    # setdefault 语义：已存在的真实环境变量不覆盖，也不进返回名单。
    monkeypatch.setenv("PNP_ENVLOAD_K2", "from-real-env")
    f = tmp_path / ".env"
    f.write_text("PNP_ENVLOAD_K2=from-file\n", encoding="utf-8")
    assert envload.load_local_env([f]) == []
    assert os.environ["PNP_ENVLOAD_K2"] == "from-real-env"


def test_load_local_env_parsing_rules(tmp_path, monkeypatch):
    # 引号剥离、注释/空行跳过、export 前缀容忍、无 = 行静默跳过。
    _clear(monkeypatch, "PNP_ENVLOAD_Q1", "PNP_ENVLOAD_Q2", "PNP_ENVLOAD_Q3",
           "PNP_ENVLOAD_NOPAIR")
    f = tmp_path / ".env"
    f.write_text(
        "# 注释行\n"
        "\n"
        "   \n"
        "PNP_ENVLOAD_Q1='single quoted'\n"
        'PNP_ENVLOAD_Q2="double quoted"\n'
        "export PNP_ENVLOAD_Q3=bare\n"
        "PNP_ENVLOAD_NOPAIR\n",
        encoding="utf-8")
    assert envload.load_local_env([f]) == ["PNP_ENVLOAD_Q1", "PNP_ENVLOAD_Q2",
                                           "PNP_ENVLOAD_Q3"]
    assert os.environ["PNP_ENVLOAD_Q1"] == "single quoted"
    assert os.environ["PNP_ENVLOAD_Q2"] == "double quoted"
    assert os.environ["PNP_ENVLOAD_Q3"] == "bare"
    assert "PNP_ENVLOAD_NOPAIR" not in os.environ


def test_load_local_env_reads_bom_file(tmp_path, monkeypatch):
    # utf-8-sig：Windows 编辑器常带 BOM，键名不得被污染成 ﻿KEY。
    _clear(monkeypatch, "PNP_ENVLOAD_B1")
    f = tmp_path / ".env"
    f.write_bytes(b"\xef\xbb\xbfPNP_ENVLOAD_B1=fake-bom\n")
    assert envload.load_local_env([f]) == ["PNP_ENVLOAD_B1"]
    assert os.environ["PNP_ENVLOAD_B1"] == "fake-bom"


def test_load_local_env_return_and_str_never_expose_values(tmp_path, monkeypatch):
    # 值只进环境变量：返回名单与 str()/repr() 绝不包含值内容（只有名字）。
    _clear(monkeypatch, "PNP_ENVLOAD_S1")
    f = tmp_path / ".env"
    f.write_text("PNP_ENVLOAD_S1=top-secret-fake-token\n", encoding="utf-8")
    loaded = envload.load_local_env([f])
    assert loaded == ["PNP_ENVLOAD_S1"]
    assert "top-secret-fake-token" not in str(loaded)
    assert "top-secret-fake-token" not in repr(loaded)


def test_load_local_env_missing_file_skipped_and_order_kept(tmp_path, monkeypatch):
    # 文件不存在不是错误（跳过）；多路径按序读，重名键先到先得。
    _clear(monkeypatch, "PNP_ENVLOAD_O1")
    a = tmp_path / "a.env"
    b = tmp_path / "b.env"
    a.write_text("PNP_ENVLOAD_O1=from-a\n", encoding="utf-8")
    b.write_text("PNP_ENVLOAD_O1=from-b\n", encoding="utf-8")
    assert envload.load_local_env([tmp_path / "absent.env", a, b]) == ["PNP_ENVLOAD_O1"]
    assert os.environ["PNP_ENVLOAD_O1"] == "from-a"


def test_default_env_paths():
    # 纯路径断言：configs/.env 优先，其次仓库根 .env（不对默认路径真调
    # load——真机上是真密钥）。
    assert envload.default_env_paths() == (
        inputs.REPO_ROOT / "experiments" / "configs" / ".env",
        inputs.REPO_ROOT / ".env")


def test_chat_client_loads_local_env(tmp_path, monkeypatch):
    # ChatClient 接线：构造时先装载本地 .env 再读 os.environ，密钥不落配置。
    _clear(monkeypatch, "PNP_ENVLOAD_CHAT")
    f = tmp_path / ".env"
    f.write_text("PNP_ENVLOAD_CHAT=fake-key-from-env\n", encoding="utf-8")
    monkeypatch.setattr(envload, "default_env_paths", lambda: (f,))
    client = llm.ChatClient({"base_url": "https://api.test/v1", "model": "m",
                             "api_key_env": "PNP_ENVLOAD_CHAT"})
    assert client.api_key == "fake-key-from-env"


def test_check_models_loads_local_env(tmp_path, monkeypatch):
    # check_models 接线：密钥只存在于 tmp .env 时不抛 ValueError（B2 子进程
    # 经继承环境拿到 ${ENV} 替换源、B3 直读 os.environ 同覆盖）。
    _clear(monkeypatch, "PNP_ENVLOAD_COMMON")
    f = tmp_path / ".env"
    f.write_text("PNP_ENVLOAD_COMMON=fake-key\n", encoding="utf-8")
    monkeypatch.setattr(envload, "default_env_paths", lambda: (f,))
    models_cfg = {"roles": {"lightrag_index": {
        "model": "m", "api_key_env": "PNP_ENVLOAD_COMMON",
        "prices": {"in_per_1m": 0.0, "out_per_1m": 0.0}}}}
    checked = common.check_models(models_cfg, ("lightrag_index",), "LightRAG")
    assert checked["lightrag_index"]["model"] == "m"
