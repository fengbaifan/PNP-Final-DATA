import csv
import json
import subprocess
from pathlib import Path

import pytest

from experiments.runners.frameworks import graphrag_runner


def test_adapt_artifacts_to_runs_layout():
    entities = [{"id": "e1", "name": "Guercino", "type": " Painter"},
                {"id": "e2", "name": "Altarpiece", "type": ""},
                {"id": "e3", "name": "Rome", "type": "PLACE"}]
    edges = [{"id": "r1", "source": "e1", "target": "e2",
              "predicate": "painted for", "weight": 3.0}]
    ents, rels = graphrag_runner.adapt(entities, edges)
    assert ents[0] == {"entity_id": "e1", "name": "Guercino", "type": "painter"}
    assert ents[1] == {"entity_id": "e2", "name": "Altarpiece", "type": ""}
    assert ents[2] == {"entity_id": "e3", "name": "Rome", "type": "place"}
    assert rels[0]["relation_id"] == "r1" and rels[0]["subject_id"] == "e1"
    assert rels[0]["predicate"] == "painted for" and rels[0]["direction"] == "->"
    assert rels[0]["origin"] == "framework"


def test_adapt_duplicate_entity_id_raises():
    # 框架产物 id 重复（数据损坏信号）——如实报错而非静默丢行/覆盖。
    with pytest.raises(ValueError, match="e1"):
        graphrag_runner.adapt([{"id": "e1", "name": "A"}, {"id": "e1", "name": "B"}], [])


def test_run_with_mocked_index_writes_b2_layout(tmp_path, monkeypatch):
    # 框架层真实调用留待 Task 14 冒烟：这里 mock _build_index 返回框架形
    # 产物，验证 run() 的 adapt → runs 布局写盘与如实用量口径。
    entities = [{"id": "g1", "name": "Guercino", "type": "PERSON"},
                {"id": "g2", "name": "Cento", "type": "place"}]
    edges = [{"id": "r1", "source": "g1", "target": "g2",
              "predicate": "born in", "weight": 2.0}]
    monkeypatch.setattr(
        graphrag_runner, "_build_index",
        lambda text, workdir, models_cfg: (entities, edges, None))
    run_dir = graphrag_runner.run(chapter_text="CH7 TEXT", out_root=tmp_path,
                              run_id="r1", workdir=tmp_path / "work")
    assert run_dir == tmp_path / "GraphRAG" / "r1"
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert [e["entity_id"] for e in ents] == ["g1", "g2"]
    assert [e["type"] for e in ents] == ["person", "place"]
    rels = list(csv.DictReader(open(run_dir / "relations.csv", encoding="utf-8-sig")))
    assert rels[0] == {"relation_id": "r1", "subject_id": "g1", "object_id": "g2",
                       "predicate": "born in", "direction": "->",
                       "origin": "framework"}
    assert not (run_dir / "qualifiers.csv").exists()       # B2 无 qualifiers
    assert not (run_dir / "evidence.csv").exists()         # 证据指标 N/A（spec §5.1）
    cost = [json.loads(x) for x in
            (run_dir / "cost.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(cost) == 1 and cost[0]["system"] == "GraphRAG"
    assert cost[0]["tokens_in"] == 0 and cost[0]["usd"] == 0.0
    assert cost[0]["note"] == "framework-reported-unavailable"  # 拿不到时如实记 0


_CFG = {"roles": {
    "graphrag_index": {"provider": "deepseek",
                 "base_url": "https://api.deepseek.com/v1",
                 "api_key_env": "GRAPHRAG_DEEPSEEK_API_KEY", "model": "deepseek-chat",
                 "prices": {"in_per_1m": 2.0, "out_per_1m": 8.0}},
    "embed_unified": {"provider": "glm",
                      "base_url": "https://open.bigmodel.cn/api/paas/v4",
                      "api_key_env": "GLM_API_KEY", "model": "embedding-3",
                      "prices": {"in_per_1m": 0.5, "out_per_1m": 0.0}}}}


def test_write_settings_wires_models_cfg(tmp_path, monkeypatch):
    # 生成的 settings.yaml 须含 graphrag 3.3.0 的接线关键字段：两模型节用
    # 默认 id（自动接线各工作流）、${ENV} 密钥占位、api_base 指向各自端点、
    # metrics.writer=file（自报用量 jsonl）。
    monkeypatch.setenv("GRAPHRAG_DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("GLM_API_KEY", "sk-test")
    graphrag_runner._write_settings(tmp_path, _CFG)
    text = (tmp_path / "settings.yaml").read_text(encoding="utf-8")
    assert "default_completion_model:" in text          # 默认 id（接线 extract_graph 等）
    assert "default_embedding_model:" in text           # 默认 id（接线 embed_text）
    assert "model: deepseek-chat" in text               # graphrag_index 角色
    assert "model: embedding-3" in text                 # embed_unified 角色
    assert "api_key: ${GRAPHRAG_DEEPSEEK_API_KEY}" in text   # 密钥只经环境变量
    assert "api_key: ${GLM_API_KEY}" in text
    assert "api_base: https://api.deepseek.com/v1" in text
    assert "api_base: https://open.bigmodel.cn/api/paas/v4" in text
    assert "writer: file" in text                       # 自报用量落 metrics/*.jsonl
    # 九类目标词表（2026-11-20 对齐，spec §5.2）：显式写出即替换 graphrag
    # 默认 ["organization","person","geo","event"]；逐标签断言防清单漂移。
    assert "extract_graph:" in text
    assert "entity_types:" in text
    for label in ("person", "family", "institution", "place",
                  "work", "archive", "term", "procedure", "event"):
        assert f"- {label}\n" in text
    assert "organization" not in text and "geo" not in text   # 默认词表已替换


def test_write_settings_passes_sampling_to_the_framework(tmp_path, monkeypatch):
    """运行器此前只在运行记录里写“温度 0、关思考”，从没交给框架。GraphRAG 只认配置里的 call_args——
    它会被原样并进每一次模型调用——所以采样参数必须写在这里。"""
    monkeypatch.setenv("GRAPHRAG_DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("GLM_API_KEY", "sk-test")
    cfg = {"roles": dict(_CFG["roles"])}
    cfg["roles"]["graphrag_index"] = dict(_CFG["roles"]["graphrag_index"], thinking="disabled")
    graphrag_runner._write_settings(tmp_path, cfg)
    import yaml
    settings = yaml.safe_load((tmp_path / "settings.yaml").read_text(encoding="utf-8"))
    assert settings["completion_models"]["default_completion_model"]["call_args"] == {
        "temperature": 0.0, "extra_body": {"thinking": {"type": "disabled"}}}


def test_run_meta_says_the_sampling_went_through_the_framework(tmp_path, monkeypatch):
    """经框架下发的采样设置，运行记录要照实说是经框架下发的。"""
    monkeypatch.setattr(graphrag_runner, "_build_index",
                        lambda text, workdir, models_cfg: ([], [], None))
    run_dir = graphrag_runner.run(chapter_text="CH7 TEXT", out_root=tmp_path,
                                  run_id="r1", workdir=tmp_path / "work")
    meta = json.loads((run_dir / "_meta.json").read_text(encoding="utf-8"))
    assert meta["temperature"] == 0.0 and meta["thinking"] == "disabled"
    assert "框架" in meta["temperature_note"]


def test_write_settings_guards_fill_freeze_and_missing_env(tmp_path, monkeypatch):
    monkeypatch.setenv("GRAPHRAG_DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("GLM_API_KEY", "sk-test")
    bad = {"roles": {"graphrag_index": _CFG["roles"]["graphrag_index"],
                     "embed_unified": dict(_CFG["roles"]["embed_unified"],
                                           model="FILL_FREEZE")}}
    with pytest.raises(ValueError, match="FILL_FREEZE"):   # 占位模型不得进真实索引
        graphrag_runner._write_settings(tmp_path, bad)
    monkeypatch.delenv("GLM_API_KEY", raising=False)
    with pytest.raises(ValueError, match="GLM_API_KEY"):   # 缺密钥环境变量预检
        graphrag_runner._write_settings(tmp_path, _CFG)


# —— 社区报告链失败的受控容忍（产物边界=finalize_graph，smoke.md 修复记录）——

_ENT_ROWS = [{"id": "g1", "title": "Guercino", "type": "PERSON"},
             {"id": "g2", "title": "Cento", "type": "PLACE"}]
_REL_ROWS = [{"id": "r1", "source": "Guercino", "target": "Cento",
              "description": "worked in"}]


def _req_exc(rid: str) -> str:
    return (f"litellm.exceptions.BadRequestError: litellm.BadRequestError: "
            f"OpenAIException - This response_format type is unavailable now "
            f"(request_id: {rid})")


def _community_failure_log() -> str:
    """真实失败形态（smoke-b2-3000 结构复刻，缩为 2 个社区）的引擎日志：
    每个失败请求 = with_logging（请求级，traceback 无 graphrag 索引帧）→
    community_reports_extractor → summarize_communities（后两者直接归因），
    收尾 run_pipeline KeyError('community') 与 api.index 汇总行，共 8 条 ERROR。"""
    parts: list[str] = []
    for i, rid in enumerate(("r-1", "r-2")):
        parts.append(
            f"2026-11-06 00:16:0{i}.0000 - ERROR - graphrag_llm.middleware.with_logging"
            f" - Async request failed with exception=litellm.BadRequestError:"
            f" OpenAIException - unavailable now (request_id: {rid})\n"
            "Traceback (most recent call last):\n"
            '  File "C:\\site-packages\\graphrag_llm\\middleware\\with_logging.py",'
            " line 64, in _request_count_middleware_async\n"
            '  File "C:\\site-packages\\litellm\\main.py", line 700, in acompletion\n'
            f"{_req_exc(rid)}")
        parts.append(
            f"2026-11-06 00:16:0{i}.0100 - ERROR - "
            f"graphrag.index.operations.summarize_communities.community_reports_extractor"
            f" - error generating community report\n"
            "Traceback (most recent call last):\n"
            '  File "C:\\site-packages\\graphrag\\index\\operations'
            '\\summarize_communities\\community_reports_extractor.py", line 82,'
            " in __call__\n"
            f"{_req_exc(rid)}")
        parts.append(
            f"2026-11-06 00:16:0{i}.0200 - ERROR - "
            f"graphrag.index.operations.summarize_communities.summarize_communities"
            f" - Community Report Extraction Error\n"
            "Traceback (most recent call last):\n"
            '  File "C:\\site-packages\\graphrag\\index\\operations'
            '\\summarize_communities\\community_reports_extractor.py", line 82,'
            " in __call__\n"
            f"{_req_exc(rid)}")
    parts.append(
        "2026-11-06 00:16:08.0161 - ERROR - graphrag.index.run.run_pipeline"
        " - error running workflow create_community_reports\n"
        "Traceback (most recent call last):\n"
        '  File "C:\\site-packages\\graphrag\\index\\workflows'
        '\\create_community_reports.py", line 71, in run_workflow\n'
        "KeyError: 'community'")
    parts.append(
        "2026-11-06 00:16:08.0462 - ERROR - graphrag.api.index -"
        " Workflow create_community_reports completed with errors")
    return "\n".join(parts)


def _fake_index_run(monkeypatch, *, returncode: int, engine_log: str | None = None,
                    parquet_rows=None, metrics_jsonl: str | None = None) -> None:
    """假 graphrag 子进程：按真实运行形态在 workdir 写 logs/（引擎日志）、
    output/（parquet）、metrics/（用量 jsonl），返回指定 returncode。"""
    import pandas as pd

    def fake_run(cmd, **kwargs):
        workdir = Path(cmd[cmd.index("--root") + 1])
        if engine_log is not None:
            (workdir / "logs").mkdir(parents=True, exist_ok=True)
            (workdir / "logs" / "indexing-engine.log").write_text(
                engine_log, encoding="utf-8")
        if parquet_rows is not None:
            out = workdir / "output"
            out.mkdir(parents=True, exist_ok=True)
            ents, rels = parquet_rows
            pd.DataFrame(ents).to_parquet(out / "entities.parquet")
            pd.DataFrame(rels).to_parquet(out / "relationships.parquet")
        if metrics_jsonl is not None:
            mdir = workdir / "metrics"
            mdir.mkdir(parents=True, exist_ok=True)
            (mdir / "20261106_000000.jsonl").write_text(metrics_jsonl,
                                                        encoding="utf-8")
        return subprocess.CompletedProcess(cmd, returncode,
                                           stdout="INDEX STDOUT TAIL\n",
                                           stderr="INDEX STDERR TAIL\n")

    monkeypatch.setattr(subprocess, "run", fake_run)


def test_build_index_tolerates_community_reports_failure(tmp_path, monkeypatch):
    # exit=1 且全部 ERROR 归因社区报告链 + finalize_graph 两张 parquet 在
    # → 容忍：正常读产物，notes 带 tolerated 披露，index.log 有标记行。
    monkeypatch.setenv("GRAPHRAG_DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("GLM_API_KEY", "sk-test")
    work = tmp_path / "work"
    _fake_index_run(monkeypatch, returncode=1,
                    engine_log=_community_failure_log(),
                    parquet_rows=(_ENT_ROWS, _REL_ROWS))
    entities, edges, notes = graphrag_runner._build_index("CH7", work, _CFG)
    assert [(e["id"], e["name"], e["type"]) for e in entities] == \
        [("g1", "Guercino", "person"), ("g2", "Cento", "place")]
    assert edges[0]["source"] == "g1" and edges[0]["target"] == "g2"
    assert edges[0]["predicate"] == "worked in"
    assert notes is not None and "community-reports failure" in notes
    assert "8 errors attributed" in notes
    tolerated = [ln for ln in (work / "index.log").read_text(
        encoding="utf-8").splitlines() if ln.startswith("TOLERATED:")]
    assert len(tolerated) == 1                                  # 禁止静默双披露之一
    assert "artifact boundary=finalize_graph" in tolerated[0]
    assert "8 errors attributed" in tolerated[0]


def test_build_index_raises_on_unattributable_error(tmp_path, monkeypatch):
    # 存在无法归因社区报告链的 ERROR（extract_graph 工作流帧）→ 照旧抛错，
    # 且消息保留 stdout/stderr 错误尾部。
    monkeypatch.setenv("GRAPHRAG_DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("GLM_API_KEY", "sk-test")
    log = _community_failure_log() + (
        "\n2026-11-06 00:16:09.0000 - ERROR - graphrag.index.run.run_pipeline"
        " - error running workflow extract_graph\n"
        "Traceback (most recent call last):\n"
        '  File "C:\\site-packages\\graphrag\\index\\workflows\\extract_graph.py",'
        " line 60, in run_workflow\n"
        "ValueError: chunk blew up")
    _fake_index_run(monkeypatch, returncode=1, engine_log=log,
                    parquet_rows=(_ENT_ROWS, _REL_ROWS))
    with pytest.raises(RuntimeError, match="INDEX STDERR TAIL"):
        graphrag_runner._build_index("CH7", tmp_path / "work", _CFG)


def test_build_index_raises_when_parquet_missing(tmp_path, monkeypatch):
    # ERROR 全部可归因社区报告链，但 finalize_graph 产物缺失 → 不得容忍。
    monkeypatch.setenv("GRAPHRAG_DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("GLM_API_KEY", "sk-test")
    _fake_index_run(monkeypatch, returncode=1,
                    engine_log=_community_failure_log(), parquet_rows=None)
    with pytest.raises(RuntimeError, match="INDEX STDERR TAIL"):
        graphrag_runner._build_index("CH7", tmp_path / "work", _CFG)


def test_build_index_raises_on_untied_request_level_error(tmp_path, monkeypatch):
    # 请求级 ERROR（with_logging，无工作流帧）紧随其后的是社区报告条目，但
    # 两条目末尾异常行不同（非同一异常传播，可能是别的工作流自愈请求的
    # 失败重试）→ 归因绑定失败 → 保守抛错。
    monkeypatch.setenv("GRAPHRAG_DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("GLM_API_KEY", "sk-test")
    exc_a = ("litellm.exceptions.BadRequestError: "
             "OpenAIException - unavailable (request_id: r-A)")
    exc_b = ("litellm.exceptions.BadRequestError: "
             "OpenAIException - unavailable (request_id: r-B)")
    log = ("\n".join([
        "2026-11-06 00:16:01.0000 - ERROR - graphrag_llm.middleware.with_logging"
        " - Async request failed with exception=litellm.BadRequestError"
        " (request_id: r-A)\nTraceback (most recent call last):\n"
        '  File "C:\\site-packages\\litellm\\main.py", line 700, in acompletion\n'
        f"{exc_a}",
        "2026-11-06 00:16:01.0100 - ERROR - "
        "graphrag.index.operations.summarize_communities.community_reports_extractor"
        " - error generating community report\nTraceback (most recent call last):\n"
        '  File "C:\\site-packages\\graphrag\\index\\operations'
        '\\summarize_communities\\community_reports_extractor.py", line 82,'
        " in __call__\n"
        f"{exc_b}",
    ]))
    _fake_index_run(monkeypatch, returncode=1, engine_log=log,
                    parquet_rows=(_ENT_ROWS, _REL_ROWS))
    with pytest.raises(RuntimeError, match="INDEX STDERR TAIL"):
        graphrag_runner._build_index("CH7", tmp_path / "work", _CFG)


def test_build_index_success_path_returns_without_notes(tmp_path, monkeypatch):
    # exit=0 行为不变：无容忍标记、notes=None。
    monkeypatch.setenv("GRAPHRAG_DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("GLM_API_KEY", "sk-test")
    work = tmp_path / "work"
    _fake_index_run(monkeypatch, returncode=0,
                    engine_log="2026-11-06 00:16:01.0000 - INFO - all good\n",
                    parquet_rows=(_ENT_ROWS, _REL_ROWS))
    entities, edges, notes = graphrag_runner._build_index("CH7", work, _CFG)
    assert len(entities) == 2 and notes is None
    assert "TOLERATED:" not in (work / "index.log").read_text(encoding="utf-8")


def test_run_merges_tolerance_note_into_cost_line(tmp_path, monkeypatch):
    # 容忍信息必须进 cost 行：有 metrics 行时并入首行 note（框架自报口径后
    # 追加 tolerated 披露）。
    monkeypatch.setenv("GRAPHRAG_DEEPSEEK_API_KEY", "sk-test")
    monkeypatch.setenv("GLM_API_KEY", "sk-test")
    _fake_index_run(monkeypatch, returncode=1,
                    engine_log=_community_failure_log(),
                    parquet_rows=(_ENT_ROWS, _REL_ROWS),
                    metrics_jsonl=json.dumps({
                        "id": "openai/deepseek-chat",
                        "metrics": {"prompt_tokens": 100, "completion_tokens": 50,
                                    "successful_response_count": 8}}) + "\n")
    run_dir = graphrag_runner.run(chapter_text="CH7", out_root=tmp_path,
                              run_id="tol", workdir=tmp_path / "work")
    cost = [json.loads(x) for x in
            (run_dir / "cost.jsonl").read_text(encoding="utf-8").splitlines()]
    assert cost[0]["note"] == ("framework-metrics-jsonl; tolerated: "
                               "community-reports failure (8 errors attributed)")
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8-sig")))
    assert len(ents) == 2                       # 容忍路径照样写出 runs 布局产物
    assert [e["type"] for e in ents] == ["person", "place"]


def test_run_collects_parquet_sidecars_in_single_pass(tmp_path, monkeypatch):
    import pandas as pd

    workdir = tmp_path / "work"
    out = workdir / "output"
    out.mkdir(parents=True)
    pd.DataFrame([
        {"id": "e1", "title": "SALVATOR ROSA", "type": "PERSON",
         "description": "Neapolitan painter", "text_unit_ids": ["tu1", "tu2"]},
        {"id": "e2", "title": "ROME", "type": "PLACE",
         "description": "Papal capital", "text_unit_ids": ["tu1"]},
    ]).to_parquet(out / "entities.parquet")
    pd.DataFrame([
        {"id": "r1", "source": "SALVATOR ROSA", "target": "ROME",
         "description": "complained about patrons in", "text_unit_ids": ["tu1"]},
    ]).to_parquet(out / "relationships.parquet")
    pd.DataFrame([
        {"id": "tu1", "text": "Salvator Rosa in Rome"},
        {"id": "tu2", "text": "Later letters"},
    ]).to_parquet(out / "text_units.parquet")

    entities = [
        {"id": "e1", "name": "SALVATOR ROSA", "type": "person"},
        {"id": "e2", "name": "ROME", "type": "place"},
    ]
    edges = [
        {"id": "r1", "source": "e1", "target": "e2", "predicate": "complained about patrons in"},
    ]
    monkeypatch.setattr(
        graphrag_runner, "_build_index",
        lambda text, wdir, models_cfg, chat_role="graphrag_index": (entities, edges, None),
    )
    run_dir = graphrag_runner.run(
        chapter_text="CH7", out_root=tmp_path, run_id="r1-single", workdir=workdir
    )
    ents = list(csv.DictReader(open(run_dir / "entities.csv", encoding="utf-8")))
    assert ents == [
        {"entity_id": "e1", "name": "SALVATOR ROSA", "type": "person"},
        {"entity_id": "e2", "name": "ROME", "type": "place"},
    ]
    rmeta = list(csv.DictReader(open(run_dir / "relation_meta.csv", encoding="utf-8")))
    assert rmeta[0]["undirected"] == "true"
    assert rmeta[0]["source_units"] == "tu1"
    sunits = [json.loads(ln) for ln in (run_dir / "source_units.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(sunits) == 2 and sunits[0]["unit_id"] == "tu1"
