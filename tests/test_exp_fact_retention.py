"""事实保留评分（experiments/scoring/fact_retention.py）。

金标断言是金标 `statements.jsonl` 里的一行（`id`、`kind`、`subject`、`predicate`、`object`、`qualifiers`、`evidence`）。
金标实体是跨页的簇，可以跨章：每条断言用它所在章的配对把端点映射到系统实体。
"""
from __future__ import annotations

import json

import pytest
from gold_fixture import make_entity, make_page, make_statement, write_custom_gold

from experiments.scoring import fact_retention, judge_layer


class ScriptJudge:
    def __init__(self, responses: list[str]):
        self.responses = list(responses)
        self.calls = 0

    def chat(self, messages, temperature=0.0, max_tokens=None):
        resp = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        return resp, {"prompt_tokens": 20, "completion_tokens": 10}


def _stmt(sid, quote, subject, predicate, object_, *, kind="relation", page="c7-01", **qualifiers):
    """一条金标断言（与金标 `statements.jsonl` 的行同一套字段）。"""
    return {"id": f"{page}:{sid}", "segment_id": f"chp-{page[1:2]}:s1", "subject": subject, "predicate": predicate,
            "object": object_, "kind": kind, "qualifiers": qualifiers,
            "evidence": {"start": 0, "end": len(quote), "quote": quote}, "origin": [f"{page}:{sid}"]}


def test_fact_retention_auto_zero_without_llm_call():
    sj = ScriptJudge(['{"entailment": 1, "epistemic_preserved": true, "reason": "不应被调"}'])
    metric = fact_retention.FactRetentionMetric(sj)
    stmt = _stmt("001", "Malvasia denied that Ludovisi commissioned the fresco.", "c7-01:e1", "commissioned_by",
                 "c7-01:e2", polarity="negated", modality="attributed_claim", attribution="Malvasia")
    others = {"s1": {"name": "Other", "type": "person"}}
    neighborhood = fact_retention.statement_neighborhood(stmt, g2s={}, sys_entities=others, sys_relations=[])
    ctx = fact_retention.render_statement_context(neighborhood, 12, sys_entities=others)
    assert ctx is None
    res = metric.measure(stmt, ctx)
    assert res["score"] == 0.0
    assert res["epistemic_preserved"] is False
    assert res["auto_zero"] is True
    assert sj.calls == 0


def test_score_fact_retention_dual_judges_and_epistemic_fidelity(tmp_path):
    stmts = [
        _stmt("001", "Guercino painted Saint Petronilla in 1623.", "c7-01:e1", "created_by", "c7-01:e2"),
        _stmt("002", "Urban VIII did not renew Guercino's stipend.", "c7-01:e3", "patron_of", "c7-01:e2",
              polarity="negated"),
    ]
    subgraphs = {
        "B2": {
            "g2s": {None: {"c7-01:e1": "s_w", "c7-01:e2": "s_a", "c7-01:e3": "s_u"}},
            "entities": {
                "s_w": {"name": "Saint Petronilla", "type": ""},
                "s_a": {"name": "Guercino", "type": ""},
                "s_u": {"name": "Urban VIII", "type": ""},
            },
            "entity_meta": {
                "s_w": {"description": "Altarpiece painted by Guercino in 1623."},
            },
            "relations": [
                {"relation_id": "r1", "subject_id": "s_u", "object_id": "s_a", "predicate": "patronized"},
            ],
        }
    }

    ja = ScriptJudge([
        '{"entailment": 1, "epistemic_preserved": null, "reason": "节点描述完整覆盖"}',
        '{"entailment": 0, "epistemic_preserved": false, "reason": "把否定错误翻转成了肯定赞助边"}',
    ])
    jb = ScriptJudge([
        '{"entailment": 1, "epistemic_preserved": null, "reason": "一致"}',
        '{"entailment": 1, "epistemic_preserved": true, "reason": "分歧测试"}',
    ])
    rt_a = judge_layer.JudgeRuntime("judge_a", fact_retention_metric=fact_retention.FactRetentionMetric(ja))
    rt_b = judge_layer.JudgeRuntime("judge_b", fact_retention_metric=fact_retention.FactRetentionMetric(jb))

    summary = fact_retention.score_fact_retention(stmts, subgraphs, [rt_a, rt_b], tmp_path / "out",
                                                  dispute_gap=0.5)
    assert summary["B2"]["n_statements"] == 2
    assert abs(summary["B2"]["fact_retention_rate"] - 0.75) < 1e-9
    assert summary["B2"]["n_epistemic_marked"] == 1
    assert abs(summary["B2"]["epistemic_fidelity_rate"] - 0.5) < 1e-9
    assert summary["B2"]["disputes"] == 1

    # 校验 JudgeRuntime.run_metric 分派接口
    rt_single = judge_layer.JudgeRuntime(
        "judge_single",
        fact_retention_metric=fact_retention.FactRetentionMetric(
            ScriptJudge(['{"entailment": 0.5, "epistemic_preserved": null, "reason": "部分保留"}'])
        ),
    )
    out = rt_single.run_metric("fact_retention", {"statement": stmts[0], "subgraph_context": "[节点] s_w: Saint Petronilla"})
    assert out["score"] == 0.5
    assert json.loads((tmp_path / "out" / "fact-retention-summary.json").read_text(encoding="utf-8"))["B2"]["disputes"] == 1


# ---------------- 认识论标记的判定口径：普通陈述句 = 限定里没有 polarity、modality、attribution ----------------

def test_plain_statement_with_schema_default_modality_is_not_epistemic_marked():
    assert fact_retention.is_marked_epistemic({"qualifiers": {}}) is False                   # 没有限定就是普通陈述句
    assert fact_retention.is_marked_epistemic({"qualifiers": {"polarity": "affirmed", "modality": "stated"}}) is False
    assert fact_retention.is_marked_epistemic({"qualifiers": {"modality": "  ", "attribution": ""}}) is False   # 空值按没写处理
    assert fact_retention.is_marked_epistemic({"qualifiers": {"time": "1623", "role": "painter"}}) is False     # 范围限定不算标记
    for mod in ("uncertain", "hypothetical", "attributed_claim"):
        assert fact_retention.is_marked_epistemic({"qualifiers": {"modality": mod}}) is True
    assert fact_retention.is_marked_epistemic({"qualifiers": {"polarity": "negated"}}) is True
    assert fact_retention.is_marked_epistemic({"qualifiers": {"attribution": "Pascoli"}}) is True


def test_plain_statement_null_verdict_stays_out_of_epistemic_denominator(tmp_path):
    """裁判对普通陈述句回答 null（不适用）时，不得记成“未保留”，也不得进入认识论保真率的分母。"""
    plain = _stmt("001", "On a ceiling of the Queen's house, built by Inigo Jones, he painted canvases.",
                  "c7-01:e1", "erected_by", "c7-01:e2")
    hedged = _stmt("002", "when he was induced to come to England, probably at the end of 1625",
                   "c7-01:e3", "travelled_to", "c7-01:e4", modality="uncertain")
    subgraphs = {"B1": {
        "g2s": {None: {"c7-01:e1": "s_house", "c7-01:e2": "s_jones", "c7-01:e3": "s_gent", "c7-01:e4": "s_england"}},
        "entities": {sid: {"name": sid, "type": ""} for sid in ("s_house", "s_jones", "s_gent", "s_england")},
        "relations": [],
    }}
    judge = ScriptJudge([
        '{"entailment": 1, "epistemic_preserved": null, "reason": "普通陈述句，不适用"}',
        '{"entailment": 1, "epistemic_preserved": true, "reason": "保留了 probably"}',
    ])
    rt = judge_layer.JudgeRuntime("judge_a", fact_retention_metric=fact_retention.FactRetentionMetric(judge))
    out_dir = tmp_path / "out"

    summary = fact_retention.score_fact_retention([plain, hedged], subgraphs, [rt], out_dir,
                                                  dispute_gap=0.5)["B1"]

    assert summary["n_statements"] == 2                 # 两条都评事实保留度
    assert summary["n_epistemic_marked"] == 1           # 只有带语气的那条进认识论分母
    assert summary["epistemic_fidelity_rate"] == 1.0
    rows = [json.loads(line) for line in (out_dir / "fact-judgements.jsonl").read_text(encoding="utf-8").splitlines()]
    by_id = {r["statement_id"]: r for r in rows}
    assert by_id["c7-01:001"]["epistemic_preserved"] is None
    assert by_id["c7-01:002"]["epistemic_preserved"] is True
    assert {r["kind"] for r in rows} == {"relation"}


def test_judge_prompt_treats_stated_as_plain_and_fills_stated_when_modality_is_missing():
    """裁判说明与代码同一口径：普通陈述句即 modality 为 stated；缺值时呈现给裁判的也是 stated。"""
    template = fact_retention.PROMPT_PATH.read_text(encoding="utf-8")
    assert 'modality="stated"' in template
    assert "factual" not in template

    class Recorder:
        def __init__(self):
            self.prompts = []

        def chat(self, messages, temperature=0.0, max_tokens=None):
            self.prompts.append(messages[0]["content"])
            return '{"entailment": 1, "epistemic_preserved": null, "reason": "普通陈述句"}', {}

    rec = Recorder()
    stmt = _stmt("001", "They are now badly worn.", "c7-01:e1", "was", "badly worn", kind="attribute")
    res = fact_retention.FactRetentionMetric(rec).measure({**stmt, "_subject_name": "canvases of the Muses and Virtues"},
                                                          "[节点] c7-01:e1: canvases of the Muses and Virtues")
    assert "modality=stated" in rec.prompts[0]
    assert "subj=canvases of the Muses and Virtues, pred=was, obj=badly worn" in rec.prompts[0]   # 主语给名称，属性值照原文
    assert res["epistemic_preserved"] is None


# ---------------- 命令入口对照用例：金标目录 + 各轮 run 目录 → 汇总 ----------------

PAGE = make_page("c7-01", "Guercino was active at Rome. Nobody was active at Venice.")
G_ARTIST = make_entity(PAGE, 1, "Guercino", "person", ["Guercino"])
ROME = make_entity(PAGE, 2, "Rome", "place", ["Rome"])
NOBODY = make_entity(PAGE, 3, "Nobody", "person", ["Nobody"])
VENICE = make_entity(PAGE, 4, "Venice", "place", ["Venice"])
ACTIVE = make_statement(PAGE, 1, G_ARTIST["id"], "active_at", ROME["id"], "Guercino was active at Rome")
NOBODY_ACTIVE = make_statement(PAGE, 2, NOBODY["id"], "active_at", VENICE["id"], "Nobody was active at Venice")


def _pair(gold_id, sys_id, *, system="Twostage", run_id="r1", confirmed=True):
    return {"track": "glm", "system": system, "run_id": run_id, "chapter": 7, "gold_id": gold_id, "sys_id": sys_id,
            "match_type": "exact", "tier": "tier1_exact", "confirmed": confirmed, "reason": "init"}


def _run_dir(path, *, qualifiers=(), entity_meta=(), relation="active_at"):
    from experiments.runners import common
    common.write_run_dir(
        path,
        entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"},
                  {"entity_id": "e2", "name": "Rome", "type": "place"}],
        relations=[{"relation_id": "r1", "subject_id": "e1", "object_id": "e2", "predicate": relation,
                    "direction": "->", "origin": "book"}],
        qualifiers=list(qualifiers), evidence=[], cost_rows=[], entity_meta=list(entity_meta),
    )


def _judges_config(tmp_path, judges=("judge_a",), gap=0.5):
    path = tmp_path / "judges.json"
    path.write_text(json.dumps({
        "judges": list(judges),
        "thresholds": {"calibration_agreement": 0.85, "faithfulness": 0.5, "multi_hop_correctness": 0.5},
        "dispute_score_gap": gap}), encoding="utf-8")
    return path


def _runtime(recorder, name="judge_a"):
    return judge_layer.JudgeRuntime(name, fact_retention_metric=fact_retention.FactRetentionMetric(recorder))


class Recorder:
    def __init__(self):
        self.prompts = []

    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.prompts.append(messages[0]["content"])
        return '{"entailment": 1, "epistemic_preserved": null, "reason": "保留"}', {}


def test_main_builds_each_round_neighborhood_from_its_run_directory(tmp_path, monkeypatch):
    """fact_retention.main 不走窗口，自己读各轮 run 目录：实体描述、别名、关系与限定表都要进入裁判看到的邻域；
    两端都没匹配上的断言自动判 0，不调裁判。"""
    gold = write_custom_gold(tmp_path / "gold", [G_ARTIST, ROME, NOBODY, VENICE], [ACTIVE, NOBODY_ACTIVE],
                             matches=[_pair(G_ARTIST["id"], "e1"), _pair(ROME["id"], "e2")])
    _run_dir(tmp_path / "glm" / "Twostage" / "r1", qualifiers=[{"relation_id": "r1", "qual_key": "time", "qual_value": "1630"}],
             entity_meta=[{"entity_id": "e1", "name_en": "Guercino", "name_zh": "", "aliases": "Guercino da Cento",
                           "source_units": "chunk001", "description": "Italian Baroque painter"}])
    rec = Recorder()
    monkeypatch.setattr(judge_layer.JudgeRuntime, "build",
                        classmethod(lambda cls, name, models_path=None, resolver=None, thresholds=None: _runtime(rec)))

    out = tmp_path / "out"
    fact_retention.main(["--runs", str(tmp_path / "glm"), "--gold", str(gold),
                         "--out", str(out), "--judges", "judge_a", "--config", str(_judges_config(tmp_path))])

    summary = json.loads((out / "fact-retention-summary.json").read_text(encoding="utf-8"))["Twostage/r1"]
    assert summary["n_statements"] == 2
    assert summary["auto_zero_statements"] == 1        # Nobody 那条两端没都匹配上 → 自动判 0
    assert summary["fact_retention_rate"] == 0.5
    assert len(rec.prompts) == 1                       # 只有 Guercino 那条调了裁判
    prompt = rec.prompts[0]
    assert "Italian Baroque painter" in prompt         # entity_meta 的描述进入邻域
    assert "Guercino da Cento" in prompt               # 别名进入邻域
    assert "1630" in prompt                            # qualifiers.csv 的限定进入邻域
    assert "active_at" in prompt
    assert "subj=Guercino, pred=active_at, obj=Rome" in prompt     # 给裁判看的是金标实体的名称，不是编号


def test_main_takes_the_judge_list_and_dispute_gap_from_the_config(tmp_path, monkeypatch):
    """不传 --judges 时按配置里的名单构造裁判，分歧间隔取配置：这两样只写在 judges.json 里。"""
    gold = write_custom_gold(tmp_path / "gold", [G_ARTIST, ROME], [ACTIVE],
                             matches=[_pair(G_ARTIST["id"], "e1"), _pair(ROME["id"], "e2")])
    cfg = {"judges": ["jx"], "thresholds": {"calibration_agreement": 0.85, "faithfulness": 0.3, "multi_hop_correctness": 0.7},
           "dispute_score_gap": 0.2}
    cfg_path = tmp_path / "judges.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    _run_dir(tmp_path / "glm" / "Twostage" / "r1")

    built, scored = [], {}

    def fake_build(cls, name, models_path=None, resolver=None, thresholds=None):
        built.append((name, thresholds))
        return judge_layer.JudgeRuntime(name)

    monkeypatch.setattr(judge_layer.JudgeRuntime, "build", classmethod(fake_build))
    monkeypatch.setattr(fact_retention, "score_fact_retention",
                        lambda *args, **kwargs: scored.update(kwargs) or {})

    fact_retention.main(["--runs", str(tmp_path / "glm"), "--gold", str(gold),
                         "--out", str(tmp_path / "out"), "--config", str(cfg_path)])

    assert built == [("jx", cfg["thresholds"])]
    assert scored["dispute_gap"] == 0.2 and scored["names"] == {G_ARTIST["id"]: "Guercino", ROME["id"]: "Rome"}


def test_main_rejects_duplicate_qualifier_key_the_same_way_track_a_does(tmp_path, monkeypatch):
    """同一关系的同一个键出现两行：事实保留评分此前取后一行、图结构评分报错；两轨统一为报错并点名。"""
    gold = write_custom_gold(tmp_path / "gold", [G_ARTIST, ROME], [make_statement(
        PAGE, 1, G_ARTIST["id"], "friend_of", ROME["id"], "Guercino")],
        matches=[_pair(G_ARTIST["id"], "e1"), _pair(ROME["id"], "e2")])
    _run_dir(tmp_path / "glm" / "Twostage" / "r1", relation="friend_of", qualifiers=[
        {"relation_id": "r1", "qual_key": "time", "qual_value": "1630"},
        {"relation_id": "r1", "qual_key": "time", "qual_value": "1665"}])

    def _no_real_judge(cls, name, models_path=None, resolver=None, thresholds=None):
        raise AssertionError("走到了真实裁判的构造：重复键应当在打开运行产物时就被拦下")

    monkeypatch.setattr(judge_layer.JudgeRuntime, "build", classmethod(_no_real_judge))
    with pytest.raises(ValueError, match="r1/time"):
        fact_retention.main(["--runs", str(tmp_path / "glm"), "--gold", str(gold), "--out", str(tmp_path / "out")])


def test_main_stops_when_a_round_has_no_confirmed_pair_reaching_it(tmp_path, monkeypatch):
    """两轮里 r2 的候选都没确认：整个命令停下并点名 r2，不把它算成“保留率 0”，也不构造裁判。"""
    gold = write_custom_gold(tmp_path / "gold", [G_ARTIST, ROME], [ACTIVE], matches=[
        _pair(G_ARTIST["id"], "e1"), _pair(ROME["id"], "e2"),
        _pair(G_ARTIST["id"], "e1", run_id="r2", confirmed=False), _pair(ROME["id"], "e2", run_id="r2", confirmed=False)])
    for rid in ("r1", "r2"):
        _run_dir(tmp_path / "glm" / "Twostage" / rid)

    def _no_real_judge(cls, name, models_path=None, resolver=None, thresholds=None):
        raise AssertionError("走到了真实裁判的构造：没有已确认配对的轮次应当在构造裁判之前就被拦下")

    monkeypatch.setattr(judge_layer.JudgeRuntime, "build", classmethod(_no_real_judge))
    with pytest.raises(ValueError, match="Twostage/r2"):
        fact_retention.main(["--runs", str(tmp_path / "glm"), "--gold", str(gold),
                             "--out", str(tmp_path / "out"), "--judges", "judge_a", "--config", str(_judges_config(tmp_path))])


def test_main_missing_match_table_is_named(tmp_path, monkeypatch):
    gold = write_custom_gold(tmp_path / "gold", [G_ARTIST, ROME], [ACTIVE])
    _run_dir(tmp_path / "glm" / "Twostage" / "r1")
    with pytest.raises(FileNotFoundError, match="entity_matches.csv"):
        fact_retention.main(["--runs", str(tmp_path / "glm"), "--gold", str(gold), "--out", str(tmp_path / "out")])


def test_fact_retention_scores_every_statement_with_its_own_chapter_pairs(tmp_path):
    """跨章的簇在第 7 章配到 rome-7、在第 15 章配到 rome-15：两章的断言各用各的配对，端点没配上的那条自动判 0。"""
    from gold_fixture import add_mention
    page7, page15 = make_page("c7-01", "Guercino worked in Rome."), make_page("c15-01", "Farsetti stayed in Roma.")
    guercino, farsetti = make_entity(page7, 1, "Guercino", "person", ["Guercino"]), make_entity(page15, 1, "Filippo Farsetti", "person", ["Farsetti"])
    rome = make_entity(page7, 2, "Rome", "place", ["Rome"])
    add_mention(rome, page15, "Roma")
    statements = [make_statement(page7, 1, guercino["id"], "active_at", rome["id"], "worked in Rome"),
                  make_statement(page15, 1, farsetti["id"], "active_at", rome["id"], "stayed in Roma"),
                  make_statement(page15, 2, farsetti["id"], "patron_of", rome["id"], "stayed in Roma", qualifiers={"time": "1750"})]
    subgraphs = {"SysA": {
        "g2s": {7: {guercino["id"]: "guercino", rome["id"]: "rome-7"},
                15: {farsetti["id"]: "farsetti"}},                     # 第 15 章的 Rome 没配上
        "entities": {"guercino": {"name": "Guercino", "type": ""}, "rome-7": {"name": "Rome", "type": ""}, "farsetti": {"name": "Farsetti", "type": ""}},
        "relations": [{"relation_id": "r1", "subject_id": "guercino", "object_id": "rome-7", "predicate": "active_at"}],
    }}
    class PromptJudge(ScriptJudge):
        def __init__(self):
            super().__init__(['{"entailment": 1, "epistemic_preserved": null, "reason": "保留"}'])
            self.prompts = []

        def chat(self, messages, temperature=0.0, max_tokens=None):
            self.prompts.append(messages[0]["content"])
            return super().chat(messages, temperature, max_tokens)

    judge = PromptJudge()
    rt = judge_layer.JudgeRuntime("judge_a", fact_retention_metric=fact_retention.FactRetentionMetric(judge))
    summary = fact_retention.score_fact_retention(
        statements, subgraphs, [rt], tmp_path / "out", dispute_gap=0.5,
        names={rome["id"]: "Rome", guercino["id"]: "Guercino", farsetti["id"]: "Filippo Farsetti"})["SysA"]
    assert summary["n_statements"] == 3 and summary["auto_zero_statements"] == 0
    assert judge.calls == 3
    assert "[节点] rome-7" in judge.prompts[0] and "subj=Guercino, pred=active_at, obj=Rome" in judge.prompts[0]   # 第 7 章的配对
    assert "[节点] rome-7" not in judge.prompts[1] and "[节点] farsetti" in judge.prompts[1]     # 第 15 章的 Rome 没配上：不借用第 7 章的
    rows = [json.loads(line) for line in (tmp_path / "out" / "fact-judgements.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [r["statement_id"] for r in rows] == ["c7-01:001", "c15-01:001", "c15-01:002"]


def test_m4_conditional_epistemic_separates_silence_from_distortion(tmp_path):
    """M4 回归：完全漏掉存疑断言计入保留率缺失，不计入条件认识论扭曲；反转否定才拉低条件保真率。"""
    stmts = [
        _stmt("001", "Perhaps Guercino visited Venice briefly.", "c7-01:e9", "travelled_to", "c7-01:e4", modality="uncertain"),
        _stmt("002", "Pascoli claimed he painted the fresco.", "c7-01:e1", "created_by", "c7-01:e2",
              modality="attributed_claim", attribution="Pascoli"),
        _stmt("003", "Mazarin never commissioned the statue.", "c7-01:e5", "commissioned_by", "c7-01:e6", polarity="negated"),
    ]
    subgraphs = {
        "SysA": {
            "g2s": {None: {"c7-01:e1": "e_a", "c7-01:e2": "e_w", "c7-01:e5": "e_s", "c7-01:e6": "e_m"}},
            "entities": {k: {"name": k, "type": ""} for k in ("e_a", "e_w", "e_s", "e_m")},
            "relations": [],
        }
    }
    # 第一条自动 0（未触达）；第二条触达且保真；第三条触达（fact_present=true）但反转极性（entailment=0, ep=false）
    judge = ScriptJudge([
        '{"entailment": 1, "fact_present": true, "epistemic_preserved": true, "reason": "保留归因"}',
        '{"entailment": 0, "fact_present": true, "epistemic_preserved": false, "reason": "将否定写成肯定"}',
    ])
    rt = judge_layer.JudgeRuntime("judge_b", fact_retention_metric=fact_retention.FactRetentionMetric(judge))
    s = fact_retention.score_fact_retention(stmts, subgraphs, [rt], tmp_path / "out", dispute_gap=0.5)["SysA"]
    assert s["n_epistemic_marked"] == 3
    assert s["n_epistemic_present"] == 2
    assert abs(s["marked_fact_retention_rate"] - 2 / 3) < 1e-9
    # 已触达的 2 条中 1 条保真、1 条扭曲 → 条件认识论保真率 = 0.5（沉默的第一条不混入分母）
    assert abs(s["conditional_epistemic_fidelity_rate"] - 0.5) < 1e-9
    assert "judge_b" in s["by_judge"]


def test_m5_direct_edge_never_truncated_and_order_invariant():
    """M5 回归：即便目标节点有 30 条旁支边排在前面，两端直连边仍 100% 保底保留，且结果与输入边顺序无关。"""
    stmt = _stmt("001", "Guercino painted Saint Petronilla in Rome.", "c7-01:e1", "created_by", "c7-01:e2")
    g2s = {"c7-01:e1": "e1", "c7-01:e2": "e2"}
    ents = {"e1": {"name": "Saint Petronilla", "type": "work"},
            "e2": {"name": "Guercino", "type": "person"}}
    noise_rels = []
    for i in range(30):
        nid = f"n{i}"
        ents[nid] = {"name": f"Unrelated Node {i}", "type": "person"}
        noise_rels.append({"relation_id": f"rn_{i}", "subject_id": "e2", "object_id": nid, "predicate": "knew"})
    direct_rel = {"relation_id": "r_direct", "subject_id": "e1", "object_id": "e2", "predicate": "created_by"}
    rels_tail = noise_rels + [direct_rel]
    rels_rev = list(reversed(rels_tail))

    meta1: dict = {}
    ctx1 = fact_retention.render_statement_context(
        fact_retention.statement_neighborhood(stmt, g2s, ents, rels_tail), 5, sys_entities=ents, stats_out=meta1
    )
    ctx2 = fact_retention.render_statement_context(
        fact_retention.statement_neighborhood(stmt, g2s, ents, rels_rev), 5, sys_entities=ents
    )
    assert "Saint Petronilla --[created_by]--> Guercino" in ctx1
    assert meta1["direct_edges"] == 1
    assert meta1["truncated_edges"] == 25
    assert ctx1 == ctx2


def _hub_fixture(n_noise: int) -> tuple[dict, dict, dict, list[dict]]:
    """一条断言 + 一个子图：e1–e2 一条直连边，e2 上另有 n_noise 条旁支边。"""
    stmt = _stmt("001", "Guercino painted Saint Petronilla.", "c7-01:e1", "created_by", "c7-01:e2")
    g2s = {"c7-01:e1": "e1", "c7-01:e2": "e2"}
    ents = {"e1": {"name": "Saint Petronilla", "type": "work"}, "e2": {"name": "Guercino", "type": "person"}}
    rels = [{"relation_id": "r_direct", "subject_id": "e1", "object_id": "e2", "predicate": "created_by"}]
    for i in range(n_noise):
        ents[f"n{i}"] = {"name": f"Unrelated Node {i}", "type": "person"}
        rels.append({"relation_id": f"rn_{i}", "subject_id": "e2", "object_id": f"n{i}", "predicate": "knew"})
    return stmt, g2s, ents, rels


def test_edge_cap_takes_a_prefix_of_the_ranked_side_edges_from_one_neighborhood_scan():
    """邻域只扫一遍；换一个单端边上限只是多取几条排好序的旁支边，取的是前缀，直连边不受上限影响。"""
    stmt, g2s, ents, rels = _hub_fixture(5)
    meta: dict = {}

    neighborhood = fact_retention.statement_neighborhood(stmt, g2s, ents, rels)
    two = fact_retention.render_statement_context(neighborhood, 2, sys_entities=ents).splitlines()
    four = fact_retention.render_statement_context(neighborhood, 4, sys_entities=ents, stats_out=meta).splitlines()

    def side(lines: list[str]) -> list[str]:
        return [ln for ln in lines if ln.startswith("[边]") and "--[knew]-->" in ln]

    assert two[:2] == four[:2] == ["[节点] e1: Saint Petronilla (type=work)", "[节点] e2: Guercino (type=person)"]
    assert "[边] Saint Petronilla --[created_by]--> Guercino" in two and "[边] Saint Petronilla --[created_by]--> Guercino" in four
    assert len(side(two)) == 2 and len(side(four)) == 4
    assert side(two) == side(four)[:2]
    assert meta == {"direct_edges": 1, "selected_edges": 5, "total_incident_edges": 6, "truncated_edges": 1}


def test_edge_cap_sensitivity_rate_is_zero_when_the_cap_changes_the_context_and_one_when_it_does_not(tmp_path):
    """8/12/24 上限不变率：旁支边多于上限时，三种上限给出三种上下文（记 0）；旁支边很少时上下文不随上限变（记 1）。"""
    stmts = [_stmt(f"00{i + 1}", "Guercino painted Saint Petronilla.", "c7-01:e1", "created_by", "c7-01:e2", page=page)
             for i, page in enumerate(("c7-01", "c7-02"))]
    subgraphs = {}
    for key, n_noise in (("hub", 40), ("small", 3)):
        _, g2s, ents, rels = _hub_fixture(n_noise)
        subgraphs[key] = {"g2s": {None: g2s}, "entities": ents, "relations": rels}
    judge = ScriptJudge(['{"entailment": 1, "epistemic_preserved": null, "reason": "覆盖"}'])
    rt = judge_layer.JudgeRuntime("judge_a", fact_retention_metric=fact_retention.FactRetentionMetric(judge))

    summary = fact_retention.score_fact_retention(stmts, subgraphs, [rt], tmp_path / "out", dispute_gap=0.5)

    rate = {k: summary[k]["neighborhood_truncation"]["cap_8_12_24_identical_context_rate"] for k in ("hub", "small")}
    assert rate == {"hub": 0.0, "small": 1.0}
    assert summary["hub"]["neighborhood_truncation"]["truncated_statements"] == 2      # 两条断言在枢纽子图里都超出 12 条上限
    assert summary["small"]["neighborhood_truncation"]["truncated_statements"] == 0


def test_score_fact_retention_dual_splits_structure_only_and_reuses_no_desc_calls(tmp_path):
    """M3 双版评分：拆分纯结构版主表与含描述完整版上限，且无描述系统 100% 复用判分不重复调裁判。"""
    stmts = [
        _stmt("001", "Guercino painted Saint Petronilla.", "c7-01:e1", "created_by", "c7-01:e2"),
        _stmt("002", "Saint Petronilla is badly worn.", "c7-01:e1", "unmapped", "badly worn", kind="attribute"),
    ]
    subgraphs = {
        # Twostage 无描述：structure_only 与 full_subgraph 上下文完全一致，应零重复调用
        "Twostage/r1": {
            "g2s": {None: {"c7-01:e1": "e1", "c7-01:e2": "e2"}},
            "entities": {"e1": {"name": "Saint Petronilla", "type": "work"},
                         "e2": {"name": "Guercino", "type": "person"}},
            "relations": [{"relation_id": "r1", "subject_id": "e1", "object_id": "e2", "predicate": "created_by"}],
            "entity_meta": {},
        },
        # Ours-Full 有描述：纯结构版不看描述判 0，完整版看描述判 1，description_gain > 0
        "Ours-Full/r1": {
            "g2s": {None: {"c7-01:e1": "e1", "c7-01:e2": "e2"}},
            "entities": {"e1": {"name": "Saint Petronilla", "type": "work"},
                         "e2": {"name": "Guercino", "type": "person"}},
            "relations": [{"relation_id": "r1", "subject_id": "e1", "object_id": "e2", "predicate": "created_by"}],
            "entity_meta": {"e1": {"description": "Saint Petronilla is badly worn."}},
        },
    }

    class ContextAwareJudge:
        def __init__(self):
            self.calls = 0

        def chat(self, messages, temperature=0.0, max_tokens=None):
            self.calls += 1
            prompt = messages[0]["content"]
            if "badly worn" in prompt.split("【目标原书原子事实】")[-1] and "desc=Saint Petronilla is badly worn." not in prompt:
                # 属性事实在无描述时无从推出
                if "unmapped" in prompt:
                    return '{"entailment": 0, "epistemic_preserved": null, "reason": "无描述无法推出属性"}', {}
            return '{"entailment": 1, "epistemic_preserved": null, "reason": "覆盖"}', {}

    cj = ContextAwareJudge()
    rt = judge_layer.JudgeRuntime("judge_a", fact_retention_metric=fact_retention.FactRetentionMetric(cj))
    out_dir = tmp_path / "dual_out"
    res = fact_retention.score_fact_retention_dual(stmts, subgraphs, [rt], out_dir, dispute_gap=0.5)

    # Twostage 的 2 条断言在双版中上下文完全相同，因此：
    # structure_only 跑 4 次（2系统×2断言，其实同上下文跨系统也复用，共 2 次唯一上下文）+ full 仅 Ours-Full 有描述的 2 条变化 = 总调用 <= 4（远小于未复用的 8 次）
    assert cj.calls < 8
    assert res["Twostage/r1"]["description_gain"] == 0.0
    assert res["Ours-Full/r1"]["structure_only"]["fact_retention_rate"] == 0.5
    assert res["Ours-Full/r1"]["full_subgraph"]["fact_retention_rate"] == 1.0
    assert res["Ours-Full/r1"]["description_gain"] == 0.5
    assert set(res["Ours-Full/r1"]["by_kind"]) == {"relation", "attribute"}
    assert (out_dir / "fact-retention-structure-only.json").exists()
    assert (out_dir / "fact-retention-full.json").exists()
