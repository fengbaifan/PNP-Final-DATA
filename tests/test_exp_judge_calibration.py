import json

from experiments.scoring import judge_calibration as jc


def _pack(n_ok, n_bad):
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
    ok = jc.calibrate(_pack(9, 1), judge=FixedJudge([1] * 9 + [0]),
                      judge_name="judge_a", threshold=0.85, out_dir=tmp_path)
    assert ok["agreement"] == 0.9 and ok["pass"] is True
    bad = jc.calibrate(_pack(5, 5), judge=FixedJudge([1] * 5 + [0] * 5),
                       judge_name="judge_b", threshold=0.85, out_dir=tmp_path)
    assert bad["pass"] is False and "建议" in bad["guidance"]


def test_mixed_language_pack_schema():
    rows = [json.loads(x) for x in open(
        "tests/fixtures/calibration-pack-example.jsonl", encoding="utf-8")]
    assert len(rows) >= 8
    assert any("据 Haskell" in str(r) or "可能" in str(r) for r in rows)   # 中文限定
    assert all(r["human_verdict"]["score"] in (0, 1) for r in rows)
