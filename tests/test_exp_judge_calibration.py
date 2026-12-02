import json

from experiments.scoring import judge_calibration as jc


def _set(n_ok, n_bad):
    rows = []
    for i in range(n_ok + n_bad):
        rows.append({"item_id": f"i{i}", "metric_type": "evidence_support",
                     "payload": {"fact": f"f{i}", "span_text": f"s{i}"},
                     "human_verdict": {"score": 1}})
    return rows


class FixedJudge:
    def __init__(self, scores):
        self.scores = list(scores); self.i = 0
    def run_metric(self, metric_type, payload):
        s = self.scores[self.i]; self.i += 1
        return {"score": s, "reason": "r"}


def test_agreement_pass_and_fail(tmp_path):
    ok = jc.calibrate(_set(9, 1), judge=FixedJudge([1] * 9 + [0]),
                      judge_name="judge_a", threshold=0.85, out_dir=tmp_path)
    assert ok["agreement"] == 0.9 and ok["pass"] is True
    bad = jc.calibrate(_set(5, 5), judge=FixedJudge([1] * 5 + [0] * 5),
                       judge_name="judge_b", threshold=0.85, out_dir=tmp_path)
    assert bad["pass"] is False and "建议" in bad["guidance"]


def test_mixed_language_set_schema():
    rows = [json.loads(x) for x in open(
        "tests/fixtures/calibration-set-example.jsonl", encoding="utf-8")]
    assert len(rows) >= 8
    assert any("据 Haskell" in str(r) or "可能" in str(r) for r in rows)   # 中文限定
    assert all(r["human_verdict"]["score"] in (0, 1) for r in rows)


def test_main_takes_the_judge_list_and_threshold_from_the_config(tmp_path, monkeypatch):
    """不传 --judges 时按配置里的名单逐个校准，门槛取配置：名单与门槛只写在 judges.json 里。"""
    from experiments.scoring import judge_layer as jl

    cfg = {"judges": ["jx"],
           "thresholds": {"calibration_agreement": 0.7, "faithfulness": 0.5, "multi_hop_correctness": 0.5},
           "dispute_score_gap": 0.5}
    cfg_path = tmp_path / "judges.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    set_path = tmp_path / "set.jsonl"
    set_path.write_text(json.dumps(_set(1, 0)[0]) + "\n", encoding="utf-8")
    built, seen = {}, {}

    def fake_build(cls, name, models_path=None, resolver=None, thresholds=None):
        built[name] = thresholds
        return FixedJudge([1])

    def fake_calibrate(items, judge, judge_name, threshold, out_dir):
        seen.update(judge_name=judge_name, threshold=threshold)
        return {"agreement": 1.0, "pass": True}

    monkeypatch.setattr(jl.JudgeRuntime, "build", classmethod(fake_build))
    monkeypatch.setattr(jc, "calibrate", fake_calibrate)

    jc.main(["--set", str(set_path), "--config", str(cfg_path), "--out", str(tmp_path / "out")])

    assert seen == {"judge_name": "jx", "threshold": 0.7}
    assert built == {"jx": cfg["thresholds"]}
