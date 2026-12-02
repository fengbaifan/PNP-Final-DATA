"""论文表的统计层：段级重采样的点估计就是主表里的多轮均值，消融裁定不默认通过。"""
from __future__ import annotations

import csv
import json
import statistics
from pathlib import Path

import pytest

from experiments.expkit.analysis import stats
from experiments.expkit import inputs
from experiments.runners import common
from experiments.scoring import report_tables, rule_layer

# ---------- 夹具：两章窗口、跨两章的金标、同一系统的两轮 ----------

S169, S170, S361 = "chp-7:p169", "chp-7:p170", "chp-15:p361"
SEG_TEXT = {
    S169: "Guercino painted Saint Petronilla for Pope Gregory XV in Rome.",
    S170: "Caravaggio worked in Rome. Salvator Rosa was born in Naples.",
    S361: "Bernini designed the Baldachin for Pope Urban VIII.",
}
# (gold_id, 名称, 类型, 所在段)
GOLD_ENTITIES = [
    ("windows-ch7:G1", "Guercino", "person", S169),
    ("windows-ch7:G2", "Saint Petronilla", "work", S169),
    ("windows-ch7:G3", "Pope Gregory XV", "person", S169),
    ("windows-ch7:G4", "Salvator Rosa", "person", S170),
    ("windows-ch15:G1", "Bernini", "person", S361),
    ("windows-ch15:G2", "Baldachin", "work", S361),
]
# (id, 主, 宾, 谓词, 所在段)
GOLD_RELATIONS = [
    ("gr1", "windows-ch7:G2", "windows-ch7:G1", "created_by", S169),
    ("gr2", "windows-ch7:G4", "windows-ch7:G1", "influenced_by", S170),
    ("gr3", "windows-ch15:G2", "windows-ch15:G1", "created_by", S361),
]
SYS_ENTITIES = {  # sys_id -> (名称, 类型)；e8 的名称不在任何窗口原文里
    "e1": ("Guercino", "person"), "e2": ("Saint Petronilla", "work"),
    "e3": ("Pope Gregory XV", "person"), "e4": ("Salvator Rosa", "person"),
    "e5": ("Caravaggio", "person"), "e6": ("Bernini", "person"),
    "e7": ("Baldachin", "work"), "e8": ("Tiepolo", "person"),
}
GOLD_TO_SYS = {
    "windows-ch7:G1": "e1", "windows-ch7:G2": "e2", "windows-ch7:G3": "e3",
    "windows-ch7:G4": "e4", "windows-ch15:G1": "e6", "windows-ch15:G2": "e7",
}
# (relation_id, 主, 宾, 谓词)
RELATIONS = {
    "r1": [("x1", "e2", "e1", "created_by"), ("x2", "e4", "e1", "influenced_by"),
           ("x3", "e6", "e7", "created_by"), ("x4", "e1", "e3", "patronized_by"),
           ("x5", "e5", "e1", "friend_of")],
    "r2": [("y1", "e2", "e1", "created_by"), ("y2", "e6", "e7", "created_by"),
           ("y3", "e5", "e1", "friend_of")],
}
COST = {"stage": "extract", "tokens_in": 10, "tokens_out": 5, "calls": 1, "usd": 0.01, "seconds": 1.0}


def _write_fixture(tmp_path: Path) -> dict:
    wdir = tmp_path / "windows"
    wdir.mkdir()
    for ch, segs in ((7, [S169, S170]), (15, [S361])):
        with open(wdir / f"windows-ch{ch}.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["segment_id", "chapter", "source_file", "line_start", "line_end", "text"])
            w.writeheader()
            for i, s in enumerate(segs, 1):
                w.writerow({"segment_id": s, "chapter": ch, "source_file": f"0{ch}_CHP-{ch}.md",
                            "line_start": i, "line_end": i, "text": SEG_TEXT[s]})

    gold = tmp_path / "gold"
    gold.mkdir()
    with open(gold / "entities.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["gold_id", "canonical_name", "type", "aliases_in_window", "segment_ids"])
        w.writeheader()
        for gid, name, typ, seg in GOLD_ENTITIES:
            w.writerow({"gold_id": gid, "canonical_name": name, "type": typ, "aliases_in_window": name, "segment_ids": seg})
    with open(gold / "relations.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["id", "subj", "obj", "pred", "dir", "segment_id"])
        w.writeheader()
        for rid, subj, obj, pred, seg in GOLD_RELATIONS:
            w.writerow({"id": rid, "subj": subj, "obj": obj, "pred": pred, "dir": "->", "segment_id": seg})
    with open(gold / "entity_matches.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["system", "run_id", "track", "gold_id", "sys_id", "match_type", "confirmed"])
        w.writeheader()
        for run_id in RELATIONS:
            for gid, sid in GOLD_TO_SYS.items():
                if run_id == "r2" and gid == "windows-ch7:G3":     # 第二轮没有配到 Pope Gregory XV
                    continue
                w.writerow({"system": "Twostage", "run_id": run_id, "track": "glm", "gold_id": gid,
                            "sys_id": sid, "match_type": "exact", "confirmed": "true"})

    sys_dir = tmp_path / "runs" / "glm" / "Twostage"
    for run_id, rels in RELATIONS.items():
        ents = [{"entity_id": sid, "name": name,
                 "type": "place" if (run_id == "r2" and sid == "e4") else typ}     # 第二轮把 Salvator Rosa 标成了地点
                for sid, (name, typ) in SYS_ENTITIES.items()]
        rel_rows = [{"relation_id": a, "subject_id": s, "object_id": o, "predicate": p, "direction": "->", "origin": "book"}
                    for a, s, o, p in rels]
        extra = {}
        if run_id == "r1":
            # 自报来源：Caravaggio 出自第 169 页的文本——那一页其实没有提到他，他只在第 170 页出现
            extra = {
                "entity_meta": [{"entity_id": "e5", "name_en": "Caravaggio", "name_zh": "", "aliases": "",
                                 "source_units": "blk-9", "description": ""}],
                "source_units": [{"unit_id": "blk-9", "text": SEG_TEXT[S169]}],
            }
        common.write_run_dir(sys_dir / run_id, entities=ents, relations=rel_rows, qualifiers=[], evidence=[],
                             cost_rows=[{"system": "Twostage", **COST}], **extra)
    return {"runs": tmp_path / "runs", "gold": gold, "windows": wdir}


@pytest.fixture
def fx(tmp_path: Path) -> dict:
    return _write_fixture(tmp_path)


def _gold(fx: dict) -> dict:
    return {
        "entities": {r["gold_id"]: r for r in inputs.read_csv_rows(fx["gold"] / "entities.csv")},
        "relations": inputs.read_csv_rows(fx["gold"] / "relations.csv"),
        "matches": inputs.read_csv_rows(fx["gold"] / "entity_matches.csv"),
        "span_resolver": None,
    }


def _per_run_scores(fx: dict) -> dict[str, dict]:
    gold = _gold(fx)
    return {rid: rule_layer.score_run(fx["runs"] / "glm" / "Twostage" / rid, gold,
                                      windows_dir=fx["windows"], track="glm") for rid in RELATIONS}


# ---------- 段级分解：只看金标自带的段与窗口原文 ----------

def test_segment_counts_add_up_to_each_round_rule_layer_counts(fx: dict):
    """各窗口段上的贡献加起来，必须恰好是这一轮规则层的 (tp, fp, fn)，实体与关系端点对各自成立。"""
    ctx = report_tables.load_segment_context(fx["gold"], fx["windows"])
    expected = {"r1": ([6, 1, 0], [3, 2, 0]), "r2": ([4, 3, 2], [2, 1, 1])}
    for run_id, scored in _per_run_scores(fx).items():
        counts = report_tables.segment_counts_for_run(
            fx["runs"] / "glm" / "Twostage" / run_id, track="glm", ctx=ctx
        )
        ent = [sum(c[i] for c in counts["entity"].values()) for i in range(3)]
        rel = [sum(c[i] for c in counts["relation"].values()) for i in range(3)]
        # 实体严格口径把类型不符的配对同时计作一个假阳性与一个漏报
        scored_ent = scored["entity"]
        assert ent == [scored_ent["tp"], scored_ent["fp"] + scored_ent["type_errors"],
                       scored_ent["fn"] + scored_ent["type_errors"]] == expected[run_id][0]
        pair = scored["relation"]["endpoint_pair"]
        assert rel == [pair[k] for k in ("tp", "fp", "fn")] == expected[run_id][1]
        assert set(counts["entity"]) == set(counts["relation"]) == set(SEG_TEXT)


def test_false_positives_are_placed_where_the_name_appears_not_where_the_system_says(fx: dict):
    """系统自报的来源段不参与定位：Caravaggio 自报出自第 169 页，但他的名字只在第 170 页出现。"""
    ctx = report_tables.load_segment_context(fx["gold"], fx["windows"])
    counts = report_tables.segment_counts_for_run(
        fx["runs"] / "glm" / "Twostage" / "r1", track="glm", ctx=ctx
    )
    fp_by_segment = {seg: c[1] for seg, c in counts["entity"].items()}
    assert fp_by_segment == {S169: 0.0, S170: 1.0, S361: 0.0}
    # 关系的假阳性落在两端名称出现的段上：Guercino–Gregory 两名同在第 169 页；Caravaggio–Guercino 分列两页
    rel_fp = {seg: c[1] for seg, c in counts["relation"].items()}
    assert rel_fp == pytest.approx({S169: 1.5, S170: 0.5, S361: 0.0})


# ---------- 多轮：各轮分别算，再对轮取均值 ----------

def test_round_mean_eval_averages_each_round_metric_not_the_counts():
    """两轮的分母不同：先把计数平均再算 F1 得 0.5；各轮先算 F1 再平均得 1/3，后者才是主表里的多轮均值。"""
    r1 = {"s1": (1.0, 0.0, 1.0), "s2": (0.0, 0.0, 0.0)}
    r2 = {"s1": (0.0, 1.0, 0.0), "s2": (0.0, 0.0, 0.0)}
    evaluate = report_tables.round_mean_eval([r1, r2])
    assert abs(evaluate(["s1", "s2"]) - (2 / 3) / 2) < 1e-12
    assert abs(evaluate(["s1", "s1", "s2", "s2"]) - (2 / 3) / 2) < 1e-12     # 抽中几次就计几次


def test_bootstrap_point_estimate_is_the_multi_round_mean_of_the_table(fx: dict):
    per_run = _per_run_scores(fx)
    info = report_tables.compute_segment_bootstrap_stats(
        fx["runs"], fx["gold"], fx["windows"], n_boot=200
    )["glm/Twostage"]

    assert info["n_rounds"] == 2
    assert info["entity_f1_point"] == pytest.approx(
        statistics.fmean(s["entity"]["f1"] for s in per_run.values()))
    assert info["rel_pair_f1_point"] == pytest.approx(
        statistics.fmean(s["relation"]["endpoint_pair"]["f1"] for s in per_run.values()))
    # 不是“先把两轮的计数平均再算 F1”的那个数：两轮 (3,2,0) 与 (2,1,1) 的平均计数是 (2.5,1.5,0.5)
    pooled_f1 = stats.prf_from_counts(2.5, 1.5, 0.5)[2]
    assert pooled_f1 != pytest.approx(info["rel_pair_f1_point"], abs=1e-4)
    lo, hi = info["rel_pair_f1_ci95"]
    assert lo <= info["rel_pair_f1_point"] <= hi


def test_bootstrap_reports_no_test_result_without_an_anchor_to_compare(fx: dict):
    """这一轨只有 Twostage 一个系统，没有可比的对象：p 值留空，区间照常给出。"""
    info = report_tables.compute_segment_bootstrap_stats(
        fx["runs"], fx["gold"], fx["windows"], n_boot=50
    )["glm/Twostage"]
    assert info["p_rel_pair_holm"] is None and info["anchor_system"] is None
    assert len(info["entity_f1_ci95"]) == 2


def test_report_refuses_to_pair_the_table_with_an_interval_of_another_number(tmp_path: Path, monkeypatch, fx: dict):
    """段级分解与规则层的点估计一旦分叉，宁可不出表：主表均值与重采样点估计对不上就报错。"""
    scores = tmp_path / "scores"
    (scores / "e1").mkdir(parents=True)
    (scores / "e1" / "rule_layer.json").write_text(
        json.dumps({"glm/Twostage": _per_run_scores(fx)}, ensure_ascii=False), encoding="utf-8")
    kwargs = dict(runs_root=fx["runs"], gold_dir=fx["gold"], windows_dir=fx["windows"], n_boot=50)

    bundle = report_tables.build_all_reports(scores, tmp_path / "reports_ok", **kwargs)
    assert bundle["e1_bootstrap"]["glm/Twostage"]["n_rounds"] == 2

    real = report_tables.aggregate_e1_systems
    monkeypatch.setattr(report_tables, "aggregate_e1_systems",
                        lambda d: [dict(row, rel_pair_f1_mean=row["rel_pair_f1_mean"] + 0.01) for row in real(d)])
    with pytest.raises(ValueError, match="对不上"):
        report_tables.build_all_reports(scores, tmp_path / "reports_bad", **kwargs)


def test_report_does_not_silently_skip_a_system_whose_diagnosis_fails(tmp_path: Path, monkeypatch, fx: dict):
    """错误诊断单生成失败时整个报表失败并点名轮次，不悄悄少一个系统。"""
    scores = tmp_path / "scores"
    (scores / "e1").mkdir(parents=True)
    (scores / "e1" / "rule_layer.json").write_text(
        json.dumps({"glm/Twostage": _per_run_scores(fx)}, ensure_ascii=False), encoding="utf-8")

    def failing(*args, **kwargs):
        raise RuntimeError("模拟的失败")
    monkeypatch.setattr(report_tables, "diagnose_run_errors", failing)

    with pytest.raises(RuntimeError, match="glm/Twostage/r1"):
        report_tables.build_all_reports(scores, tmp_path / "reports", runs_root=fx["runs"],
                                        gold_dir=fx["gold"], windows_dir=fx["windows"], n_boot=50)


def test_main_table_says_what_the_interval_and_p_value_are_estimating():
    md = report_tables.render_e1_main_markdown([], {})
    assert "重采样单元是窗口段" in md and "区间的中心就是表里的多轮均值" in md
    assert "只反映窗口段抽样带来的不确定性" in md


def test_ablation_table_renders_the_reason_and_the_meaning_of_each_verdict():
    """消融表自带裁定依据与代码含义，读者不必回代码里查 UNDETERMINED 是什么。"""
    rows = report_tables.build_ablation_delta_rows(
        [_ablation_row_inputs("Ours-Full", ANCHOR_ROUNDS), _ablation_row_inputs("Ours-NoAlign", [0.50])],
        {"glm/Ours-NoAlign": {}},
    )
    md = report_tables.render_ablation_markdown(rows)
    assert "`UNDETERMINED`：差值 -0.1200 超过了锚点轮间极差，但缺段级成对检验的 p 值" in md
    for code, meaning in report_tables.ABLATION_VERDICTS:
        assert f"- `{code}`：{meaning}" in md


def test_ablation_table_says_how_far_the_verdict_can_be_read():
    """锚点极差只由几轮得出，估不准轮间波动，段级检验也不含轮间波动：消融表要写明差值按描述性结果读。"""
    rows = report_tables.build_ablation_delta_rows(
        [_ablation_row_inputs("Ours-Full", ANCHOR_ROUNDS), _ablation_row_inputs("Ours-NoAlign", [0.50])],
        {"glm/Ours-NoAlign": {"p_rel_pair_holm": 0.01}},
    )
    md = report_tables.render_ablation_markdown(rows)
    assert "差值按描述性结果报告" in md
    assert "不构成对轮间波动的显著性结论" in md


# ---------- 消融裁定：两个条件缺一不可，缺数据不默认通过 ----------

ANCHOR_ROUNDS = [0.60, 0.64, 0.62]          # 锚点三轮的关系端点对 F1，极差 0.04


#: 消融表用例里两个条件在 glm 轨上的表成员标记（与 matrix.yaml 的声明一致；这里写字面值，不借矩阵算期望）
ABLATION_ROLES = {
    "Ours-Full": {"in_main_table": True, "in_ablation_anchor": True},
    "Ours-NoAlign": {"in_ablation_table": True},
}


def _ablation_row_inputs(system: str, vals: list[float]) -> dict:
    return {"sys_key": f"glm/{system}", "track": "glm", "system": system, "n_rounds": len(vals),
            "in_main_table": False, "in_ablation_table": False, "in_ablation_bridge": False,
            "in_ablation_anchor": False, **ABLATION_ROLES[system],
            "entity_strict_f1_mean": 0.6, "entity_strict_f1_range": 0.0,
            "rel_pair_f1_mean": statistics.fmean(vals),
            "rel_pair_f1_range": max(vals) - min(vals),
            "triplet_strict_f1_mean": None, "triplet_strict_f1_vals": []}


def _ablation_row(anchor_vals: list[float], ablation_vals: list[float], boot: dict):
    rows = [_ablation_row_inputs("Ours-Full", anchor_vals), _ablation_row_inputs("Ours-NoAlign", ablation_vals)]
    return report_tables.build_ablation_delta_rows(rows, {"glm/Ours-NoAlign": boot})[0]


@pytest.mark.parametrize(
    ("delta", "rounds", "noise", "p", "verdict"),
    [
        (-0.12, 3, 0.04, None, "UNDETERMINED"),            # 降幅超过极差，但统计没算出来
        (-0.01, 3, 0.04, None, "WITHIN_NOISE"),            # 没超过极差：不需要 p 值就能下结论
        (-0.12, 3, 0.04, 0.20, "BEYOND_NOISE_NOT_SIGNIFICANT"),
        (-0.12, 3, 0.04, 0.01, "DROP_BEYOND_NOISE"),
        (+0.12, 3, 0.04, 0.01, "GAIN_BEYOND_NOISE"),
        (-0.12, 1, 0.00, 0.01, "PENDING_ROUNDS"),          # 锚点只有一轮，噪声上界无从建立
    ],
)
def test_ablation_verdict_needs_every_condition(delta, rounds, noise, p, verdict):
    got = report_tables.judge_ablation_delta(delta, anchor_rounds=rounds, anchor_range=noise, p_holm=p)
    assert got[0] == verdict and got[1]


def test_ablation_verdict_is_undetermined_without_a_score():
    assert report_tables.judge_ablation_delta(None, anchor_rounds=3, anchor_range=0.04, p_holm=0.01)[0] == "UNDETERMINED"


def test_ablation_table_does_not_call_a_drop_significant_when_the_test_result_is_missing():
    row = _ablation_row(ANCHOR_ROUNDS, [0.50], {})           # 统计层没有产出 p 值
    assert row["delta_rel_pair_f1"] == -0.12 and row["p_rel_pair_holm"] is None
    assert row["m14_verdict"] == "UNDETERMINED" and "p 值" in row["m14_reason"]


def test_ablation_table_passes_the_test_result_through_to_the_verdict():
    assert _ablation_row(ANCHOR_ROUNDS, [0.50], {"p_rel_pair_holm": 0.01})["m14_verdict"] == "DROP_BEYOND_NOISE"
    assert _ablation_row(ANCHOR_ROUNDS, [0.50], {"p_rel_pair_holm": 0.20})["m14_verdict"] == "BEYOND_NOISE_NOT_SIGNIFICANT"


# ---------- E3 表：没有逐条来源的条件，引证有效率印“不适用”而不是数字 ----------

def test_e3_table_prints_not_applicable_for_a_condition_without_per_item_sources(tmp_path: Path):
    judge = tmp_path / "scores" / "e3" / "judge"
    blocks = {
        "KB": {"citation_validity": {"n": 4, "mean": 0.75, "unresolved_disputes": 0}},
        "GraphRAG": {"citation_validity": {"n": 0, "mean": None, "na_reason": "n/a（上下文无逐条来源）"}},
    }
    for cond, block in blocks.items():
        (judge / cond).mkdir(parents=True)
        (judge / cond / "summary.json").write_text(
            json.dumps({cond: block}, ensure_ascii=False), encoding="utf-8")

    rep = report_tables.build_e3_qa_report(tmp_path / "scores")
    md = report_tables.render_e3_markdown(rep)

    kb_line = next(line for line in md.splitlines() if line.startswith("| KB |"))
    rag_line = next(line for line in md.splitlines() if line.startswith("| GraphRAG |"))
    assert "| 0.7500 |" in kb_line
    assert "| n/a（上下文无逐条来源） |" in rag_line


# ---------- 哪些系统进哪张表，由 matrix.yaml 的标记决定 ----------

GLM_SYSTEMS = ["Twostage", "SingleShot-Contract", "Ours-Full", "Ours-2Stage", "Ours-NoAlign", "MysterySystem"]


def _scores_of_glm_systems(tmp_path: Path, systems: list[str]) -> Path:
    """glm 轨上一批系统的评分目录：评分块只够聚合器认出系统与轨，指标都是 0。"""
    scores = tmp_path / "scores"
    (scores / "e1").mkdir(parents=True)
    (scores / "e1" / "rule_layer.json").write_text(
        json.dumps({f"glm/{name}": {"r1": {"track": "glm"}} for name in systems}), encoding="utf-8")
    return scores


def test_main_table_lists_the_systems_the_matrix_puts_there(tmp_path: Path):
    """主表的成员是 matrix.yaml 里在模型轨上标了 in_main_table 的系统：桥接条件、消融条件与矩阵没声明的系统不进主表；
    机器可读的汇总仍保留全部系统。"""
    scores = _scores_of_glm_systems(tmp_path, GLM_SYSTEMS)

    bundle = report_tables.build_all_reports(scores, tmp_path / "reports")

    md = (tmp_path / "reports" / "e1_main_table.md").read_text(encoding="utf-8")
    printed = [line.split("|")[2].strip() for line in md.splitlines() if line.startswith("| glm |")]
    assert printed == ["Twostage", "Ours-Full"]
    with open(tmp_path / "reports" / "e1_main_table.csv", encoding="utf-8-sig", newline="") as fh:
        assert [row["system"] for row in csv.DictReader(fh)] == ["Twostage", "Ours-Full"]
    assert sorted(row["system"] for row in bundle["e1_systems"]) == sorted(GLM_SYSTEMS)


def test_ablation_table_compares_the_systems_the_matrix_flags_against_the_flagged_anchor(tmp_path: Path):
    """消融差值表只列矩阵标了 in_ablation_table 或 in_ablation_bridge 的系统，锚点是标了 in_ablation_anchor 的那个；
    Twostage 只进主表，不作比较对象。"""
    rows = report_tables.aggregate_e1_systems(_scores_of_glm_systems(tmp_path, GLM_SYSTEMS) / "e1")

    compared = [(r["track"], r["system"]) for r in report_tables.build_ablation_delta_rows(rows, {})]
    assert compared == [("glm", "SingleShot-Contract"), ("glm", "Ours-2Stage"), ("glm", "Ours-NoAlign")]
