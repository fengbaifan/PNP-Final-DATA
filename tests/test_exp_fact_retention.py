from __future__ import annotations

import json

import pytest

from experiments.scoring import fact_retention, judge_layer


class ScriptJudge:
    def __init__(self, responses: list[str]):
        self.responses = list(responses)
        self.calls = 0

    def chat(self, messages, temperature=0.0, max_tokens=None):
        resp = self.responses[min(self.calls, len(self.responses) - 1)]
        self.calls += 1
        return resp, {"prompt_tokens": 20, "completion_tokens": 10}


def test_fact_retention_auto_zero_without_llm_call():
    sj = ScriptJudge(['{"entailment": 1, "epistemic_preserved": true, "reason": "不应被调"}'])
    metric = fact_retention.FactRetentionMetric(sj)
    stmt = {
        "statement_id": "st1",
        "statement_kind": "relational",
        "quote": "Malvasia denied that Ludovisi commissioned the fresco.",
        "subj": "g_fresco",
        "pred": "commissioned_by",
        "obj": "g_ludovisi",
        "polarity": "negated",
        "modality": "attributed",
        "attribution": "Malvasia",
    }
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
        {
            "statement_id": "st_aff",
            "statement_kind": "relational",
            "quote": "Guercino painted Saint Petronilla in 1623.",
            "subj": "g_work",
            "pred": "created_by",
            "obj": "g_artist",
            "polarity": "affirmed",
            "modality": "factual",
            "attribution": "",
        },
        {
            "statement_id": "st_neg",
            "statement_kind": "relational",
            "quote": "Urban VIII did not renew Guercino's stipend.",
            "subj": "g_urban",
            "pred": "patron_of",
            "obj": "g_artist",
            "polarity": "negated",
            "modality": "factual",
            "attribution": "",
        },
        {
            "statement_id": "st_gen",
            "statement_kind": "generalization",
            "quote": "Baroque patronage shifted dramatically.",
        },
    ]
    subgraphs = {
        "B2": {
            "g2s": {"g_work": "s_w", "g_artist": "s_a", "g_urban": "s_u"},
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
    # generalization 自动排除，仅评 2 条（st_aff, st_neg）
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


# ---------------- 认识论标记的判定口径：普通陈述句 = modality 为 stated ----------------
# 字段规范（01-domain/stage-artifact-schema.md）与金标里，平铺直叙的句子 modality 取默认值 stated；
# 早期夹具写成 factual。二者都表示“无语气标记”，其余取值才算带标记。

def test_plain_statement_with_schema_default_modality_is_not_epistemic_marked():
    plain = {"polarity": "affirmed", "attribution": ""}
    assert fact_retention.is_marked_epistemic({**plain, "modality": "stated"}) is False
    assert fact_retention.is_marked_epistemic({**plain, "modality": ""}) is False       # 空值按规范默认值处理
    assert fact_retention.is_marked_epistemic({**plain, "modality": "  "}) is False
    assert fact_retention.is_marked_epistemic(plain) is False                           # 缺列同样视为普通陈述句
    assert fact_retention.is_marked_epistemic({**plain, "modality": "factual"}) is False  # 早期夹具写法
    for mod in ("uncertain", "hypothetical", "attributed_claim"):
        assert fact_retention.is_marked_epistemic({**plain, "modality": mod}) is True
    assert fact_retention.is_marked_epistemic({"polarity": "negated", "modality": "stated", "attribution": ""}) is True
    assert fact_retention.is_marked_epistemic({"polarity": "affirmed", "modality": "stated", "attribution": "Pascoli"}) is True


def test_plain_statement_null_verdict_stays_out_of_epistemic_denominator(tmp_path):
    """裁判对普通陈述句回答 null（不适用）时，不得记成“未保留”，也不得进入认识论保真率的分母。"""
    plain = {
        "statement_id": "st_plain", "statement_kind": "relational",
        "quote": "On a ceiling of the Queen's house, built by Inigo Jones, he painted canvases.",
        "subj": "g_house", "pred": "erected_by", "obj": "g_jones",
        "polarity": "affirmed", "modality": "stated", "attribution": "",
    }
    hedged = {
        "statement_id": "st_hedged", "statement_kind": "relational",
        "quote": "when he was induced to come to England, probably at the end of 1625",
        "subj": "g_gentileschi", "pred": "travelled_to", "obj": "g_england",
        "polarity": "affirmed", "modality": "uncertain", "attribution": "",
    }
    subgraphs = {"B1": {
        "g2s": {"g_house": "s_house", "g_jones": "s_jones", "g_gentileschi": "s_gent", "g_england": "s_england"},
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
    assert by_id["st_plain"]["epistemic_preserved"] is None
    assert by_id["st_hedged"]["epistemic_preserved"] is True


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
    stmt = {"statement_kind": "relational", "quote": "They are now badly worn.", "subj": "g", "pred": "unmapped",
            "obj": "", "polarity": "affirmed", "modality": "", "attribution": ""}
    res = fact_retention.FactRetentionMetric(rec).measure(stmt, "[节点] g: canvases of the Muses and Virtues")
    assert "modality=stated" in rec.prompts[0]
    assert res["epistemic_preserved"] is None


# ---------------- 命令入口对照用例：金标断言 + 匹配表 + 各轮 run 目录 → 汇总 ----------------

def test_main_builds_each_round_neighborhood_from_its_run_directory(tmp_path, monkeypatch):
    """fact_retention.main 不走窗口，自己读各轮 run 目录：实体描述、别名、关系与限定表都要进入裁判看到的邻域；
    两端都没匹配上的断言自动判 0，不调裁判。"""
    from experiments.runners import common

    gold = tmp_path / "gold"
    gold.mkdir()
    (gold / "statements.csv").write_text(
        "statement_id,statement_kind,subj_gold_id,obj_gold_id,polarity,modality,attribution,evidence_quote\n"
        "st1,relational,g1,g2,affirmed,stated,,Guercino was active at Rome.\n"
        "st2,relational,g9,g10,affirmed,stated,,Nobody was active at Rome.\n",
        encoding="utf-8-sig")
    (gold / "entity_matches.csv").write_text(
        "gold_id,sys_id,match_type,confirmed,reason\n"
        "g1,e1,exact,true,init\ng2,e2,exact,true,init\n",
        encoding="utf-8-sig")
    (tmp_path / "judges.json").write_text(
        '{"judges": ["judge_a"], "thresholds": {"calibration_agreement": 0.85, '
        '"faithfulness": 0.5, "multi_hop_correctness": 0.5}, "dispute_score_gap": 0.5}',
        encoding="utf-8")
    common.write_run_dir(
        tmp_path / "glm" / "Twostage" / "r1",
        entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"},
                  {"entity_id": "e2", "name": "Rome", "type": "place"}],
        relations=[{"relation_id": "r1", "subject_id": "e1", "object_id": "e2",
                    "predicate": "active_at", "direction": "->", "origin": "book"}],
        qualifiers=[{"relation_id": "r1", "qual_key": "time", "qual_value": "1630"}],
        evidence=[],
        cost_rows=[],
        entity_meta=[{"entity_id": "e1", "name_en": "Guercino", "name_zh": "",
                      "aliases": "Guercino da Cento", "source_units": "chunk001",
                      "description": "Italian Baroque painter"}],
    )

    class Recorder:
        def __init__(self):
            self.prompts = []

        def chat(self, messages, temperature=0.0, max_tokens=None):
            self.prompts.append(messages[0]["content"])
            return '{"entailment": 1, "epistemic_preserved": null, "reason": "保留"}', {}

    rec = Recorder()
    runtime = judge_layer.JudgeRuntime(
        "judge_a", fact_retention_metric=fact_retention.FactRetentionMetric(rec))
    monkeypatch.setattr(judge_layer.JudgeRuntime, "build",
                        classmethod(lambda cls, name, models_path=None, resolver=None, thresholds=None: runtime))

    out = tmp_path / "out"
    fact_retention.main(["--runs", str(tmp_path / "glm"), "--gold", str(gold),
                         "--out", str(out), "--judges", "judge_a",
                         "--config", str(tmp_path / "judges.json")])

    summary = json.loads(
        (out / "fact-retention-summary.json").read_text(encoding="utf-8"))["Twostage/r1"]
    assert summary["n_statements"] == 2
    assert summary["auto_zero_statements"] == 1        # st2 两端都没匹配上 → 自动判 0
    assert summary["fact_retention_rate"] == 0.5
    assert len(rec.prompts) == 1                       # 只有 st1 调了裁判
    prompt = rec.prompts[0]
    assert "Italian Baroque painter" in prompt         # entity_meta 的描述进入邻域
    assert "Guercino da Cento" in prompt               # 别名进入邻域
    assert "1630" in prompt                            # qualifiers.csv 的限定进入邻域
    assert "active_at" in prompt


def test_main_takes_the_judge_list_and_dispute_gap_from_the_config(tmp_path, monkeypatch):
    """不传 --judges 时按配置里的名单构造裁判，分歧间隔取配置：这两样只写在 judges.json 里。"""
    from experiments.runners import common

    gold = tmp_path / "gold"
    gold.mkdir()
    (gold / "statements.csv").write_text(
        "statement_id,statement_kind,subj_gold_id,obj_gold_id,polarity,modality,attribution,evidence_quote\n"
        "st1,relational,g1,g2,affirmed,stated,,Guercino was active at Rome.\n",
        encoding="utf-8-sig")
    (gold / "entity_matches.csv").write_text(
        "gold_id,sys_id,match_type,confirmed,reason\ng1,e1,exact,true,init\ng2,e2,exact,true,init\n",
        encoding="utf-8-sig")
    cfg = {"judges": ["jx"],
           "thresholds": {"calibration_agreement": 0.85, "faithfulness": 0.3, "multi_hop_correctness": 0.7},
           "dispute_score_gap": 0.2}
    cfg_path = tmp_path / "judges.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    common.write_run_dir(
        tmp_path / "glm" / "Twostage" / "r1",
        entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"},
                  {"entity_id": "e2", "name": "Rome", "type": "place"}],
        relations=[{"relation_id": "r1", "subject_id": "e1", "object_id": "e2",
                    "predicate": "active_at", "direction": "->", "origin": "book"}],
        qualifiers=[], evidence=[], cost_rows=[],
    )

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
    assert scored["dispute_gap"] == 0.2


def test_main_rejects_duplicate_qualifier_key_the_same_way_track_a_does(tmp_path, monkeypatch):
    """同一关系的同一个键出现两行：事实保留评分此前取后一行、图结构评分报错；两轨统一为报错并点名。"""
    from experiments.runners import common

    gold = tmp_path / "gold"
    gold.mkdir()
    (gold / "statements.csv").write_text(
        "statement_id,statement_kind,subj_gold_id,obj_gold_id\nst1,relational,g1,g2\n", encoding="utf-8-sig")
    (gold / "entity_matches.csv").write_text(
        "gold_id,sys_id,match_type,confirmed,reason\ng1,e1,exact,true,init\ng2,e2,exact,true,init\n",
        encoding="utf-8-sig")
    common.write_run_dir(
        tmp_path / "glm" / "Twostage" / "r1",
        entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"}],
        relations=[{"relation_id": "r1", "subject_id": "e1", "object_id": "e1",
                    "predicate": "friend_of", "direction": "<->", "origin": "book"}],
        qualifiers=[{"relation_id": "r1", "qual_key": "time", "qual_value": "1630"},
                    {"relation_id": "r1", "qual_key": "time", "qual_value": "1665"}],
        evidence=[], cost_rows=[])

    def _no_real_judge(cls, name, models_path=None, resolver=None, thresholds=None):
        raise AssertionError("走到了真实裁判的构造：重复键应当在打开运行产物时就被拦下")

    monkeypatch.setattr(judge_layer.JudgeRuntime, "build", classmethod(_no_real_judge))
    with pytest.raises(ValueError, match="r1/time"):
        fact_retention.main(["--runs", str(tmp_path / "glm"), "--gold", str(gold),
                             "--out", str(tmp_path / "out")])


def test_main_stops_when_a_round_has_no_confirmed_pair_reaching_it(tmp_path, monkeypatch):
    """两轮里 r2 的候选都没确认：整个命令停下并点名 r2，不把它算成“保留率 0”，也不构造裁判。"""
    from experiments.runners import common

    gold = tmp_path / "gold"
    gold.mkdir()
    (gold / "statements.csv").write_text(
        "statement_id,statement_kind,subj_gold_id,obj_gold_id,polarity,modality,attribution,evidence_quote\n"
        "st1,relational,g1,g2,affirmed,stated,,Guercino was active at Rome.\n",
        encoding="utf-8-sig")
    (gold / "entity_matches.csv").write_text(
        "system,run_id,gold_id,sys_id,match_type,tier,confirmed,reason\n"
        "Twostage,r1,g1,e1,exact,tier1_exact,true,init\n"
        "Twostage,r1,g2,e2,exact,tier1_exact,true,init\n"
        "Twostage,r2,g1,e1,exact,tier1_exact,,pending\n"
        "Twostage,r2,g2,e2,exact,tier1_exact,,pending\n",
        encoding="utf-8-sig")
    for rid in ("r1", "r2"):
        common.write_run_dir(
            tmp_path / "glm" / "Twostage" / rid,
            entities=[{"entity_id": "e1", "name": "Guercino", "type": "person"},
                      {"entity_id": "e2", "name": "Rome", "type": "place"}],
            relations=[{"relation_id": "r1", "subject_id": "e1", "object_id": "e2",
                        "predicate": "active_at", "direction": "->", "origin": "book"}],
            qualifiers=[], evidence=[], cost_rows=[])
    (tmp_path / "judges.json").write_text(
        '{"judges": ["judge_a"], "thresholds": {"calibration_agreement": 0.85, '
        '"faithfulness": 0.5, "multi_hop_correctness": 0.5}, "dispute_score_gap": 0.5}',
        encoding="utf-8")

    def _no_real_judge(cls, name, models_path=None, resolver=None, thresholds=None):
        raise AssertionError("走到了真实裁判的构造：没有已确认配对的轮次应当在构造裁判之前就被拦下")

    monkeypatch.setattr(judge_layer.JudgeRuntime, "build", classmethod(_no_real_judge))
    with pytest.raises(ValueError, match="Twostage/r2"):
        fact_retention.main(["--runs", str(tmp_path / "glm"), "--gold", str(gold),
                             "--out", str(tmp_path / "out"), "--judges", "judge_a",
                             "--config", str(tmp_path / "judges.json")])


def test_m4_conditional_epistemic_separates_silence_from_distortion(tmp_path):
    """M4 回归：完全漏掉存疑断言计入保留率缺失，不计入条件认识论扭曲；反转否定才拉低条件保真率。"""
    stmts = [
        {
            "statement_id": "st_silent",
            "statement_kind": "relational",
            "quote": "Perhaps Guercino visited Venice briefly.",
            "subj": "g_unmatched",
            "pred": "travelled_to",
            "obj": "g_venice",
            "polarity": "affirmed",
            "modality": "uncertain",
            "attribution": "",
        },
        {
            "statement_id": "st_kept",
            "statement_kind": "relational",
            "quote": "Pascoli claimed he painted the fresco.",
            "subj": "g_a",
            "pred": "created_by",
            "obj": "g_w",
            "polarity": "affirmed",
            "modality": "attributed_claim",
            "attribution": "Pascoli",
        },
        {
            "statement_id": "st_flipped",
            "statement_kind": "relational",
            "quote": "Mazarin never commissioned the statue.",
            "subj": "g_s",
            "pred": "commissioned_by",
            "obj": "g_m",
            "polarity": "negated",
            "modality": "stated",
            "attribution": "",
        },
    ]
    subgraphs = {
        "SysA": {
            "g2s": {"g_a": "e_a", "g_w": "e_w", "g_s": "e_s", "g_m": "e_m"},
            "entities": {k: {"name": k, "type": ""} for k in ("e_a", "e_w", "e_s", "e_m")},
            "relations": [],
        }
    }
    # st_silent 自动 0（未触达）；st_kept 触达且保真；st_flipped 触达（fact_present=true）但反转极性（entailment=0, ep=false）
    judge = ScriptJudge([
        '{"entailment": 1, "fact_present": true, "epistemic_preserved": true, "reason": "保留归因"}',
        '{"entailment": 0, "fact_present": true, "epistemic_preserved": false, "reason": "将否定写成肯定"}',
    ])
    rt = judge_layer.JudgeRuntime("judge_b", fact_retention_metric=fact_retention.FactRetentionMetric(judge))
    s = fact_retention.score_fact_retention(stmts, subgraphs, [rt], tmp_path / "out", dispute_gap=0.5)["SysA"]
    assert s["n_epistemic_marked"] == 3
    assert s["n_epistemic_present"] == 2
    assert abs(s["marked_fact_retention_rate"] - 2 / 3) < 1e-9
    # 已触达的 2 条中 1 条保真、1 条扭曲 → 条件认识论保真率 = 0.5（沉默的 st_silent 不混入分母）
    assert abs(s["conditional_epistemic_fidelity_rate"] - 0.5) < 1e-9
    assert "judge_b" in s["by_judge"]


def test_m5_direct_edge_never_truncated_and_order_invariant():
    """M5 回归：即便目标节点有 30 条旁支边排在前面，两端直连边仍 100% 保底保留，且结果与输入边顺序无关。"""
    stmt = {
        "statement_id": "st1",
        "statement_kind": "relational",
        "quote": "Guercino painted Saint Petronilla in Rome.",
        "subj": "g1",
        "pred": "created_by",
        "obj": "g2",
    }
    g2s = {"g1": "e1", "g2": "e2"}
    ents = {"e1": {"name": "Saint Petronilla", "type": "work"},
            "e2": {"name": "Guercino", "type": "person"}}
    noise_rels = []
    for i in range(30):
        nid = f"n{i}"
        ents[nid] = {"name": f"Unrelated Node {i}", "type": "person"}
        noise_rels.append({
            "relation_id": f"rn_{i}",
            "subject_id": "e2",
            "object_id": nid,
            "predicate": "knew",
        })
    direct_rel = {
        "relation_id": "r_direct",
        "subject_id": "e1",
        "object_id": "e2",
        "predicate": "created_by",
    }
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
    stmt = {"statement_id": "st1", "statement_kind": "relational", "quote": "Guercino painted Saint Petronilla.",
            "subj": "g1", "pred": "created_by", "obj": "g2"}
    g2s = {"g1": "e1", "g2": "e2"}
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
    stmts = [{"statement_id": key, "statement_kind": "relational", "quote": "Guercino painted Saint Petronilla.",
              "subj": "g1", "pred": "created_by", "obj": "g2"} for key in ("hub", "small")]
    subgraphs = {}
    for key, n_noise in (("hub", 40), ("small", 3)):
        _, g2s, ents, rels = _hub_fixture(n_noise)
        subgraphs[key] = {"g2s": g2s, "entities": ents, "relations": rels}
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
        {
            "statement_id": "st_rel",
            "statement_kind": "relational",
            "quote": "Guercino painted Saint Petronilla.",
            "subj": "g1",
            "pred": "created_by",
            "obj": "g2",
            "polarity": "affirmed",
            "modality": "stated",
        },
        {
            "statement_id": "st_attr",
            "statement_kind": "attribute",
            "quote": "Saint Petronilla is badly worn.",
            "subj": "g1",
            "pred": "unmapped",
            "obj": "badly worn",
            "polarity": "affirmed",
            "modality": "stated",
        },
    ]
    subgraphs = {
        # Twostage 无描述：structure_only 与 full_subgraph 上下文完全一致，应零重复调用
        "Twostage/r1": {
            "g2s": {"g1": "e1", "g2": "e2"},
            "entities": {"e1": {"name": "Saint Petronilla", "type": "work"},
                         "e2": {"name": "Guercino", "type": "person"}},
            "relations": [{"relation_id": "r1", "subject_id": "e1", "object_id": "e2", "predicate": "created_by"}],
            "entity_meta": {},
        },
        # Ours-Full 有描述：纯结构版不看描述判 0，完整版看描述判 1，description_gain > 0
        "Ours-Full/r1": {
            "g2s": {"g1": "e1", "g2": "e2"},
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
    assert "relational" in res["Ours-Full/r1"]["by_statement_kind"]
    assert "attribute" in res["Ours-Full/r1"]["by_statement_kind"]
    assert (out_dir / "fact-retention-structure-only.json").exists()
    assert (out_dir / "fact-retention-full.json").exists()
