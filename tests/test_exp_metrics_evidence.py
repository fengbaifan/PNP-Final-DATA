from experiments.expkit.analysis import metrics
SPANS = {("f.md", "L1-2"): "Guercino painted the altarpiece.",
         ("f.md", "L3"): "Clement XI commissioned the medallion."}


def resolver(source_file, span):
    return SPANS.get((source_file, span))


def test_evidence_localization_rate():
    ev = [{"item_id": "r1", "source_file": "f.md", "source_span": "L1-2"},
          {"item_id": "r2", "source_file": "f.md", "source_span": "L9"},
          {"item_id": "r3", "source_file": "g.md", "source_span": "L1-2"}]
    res = metrics.evidence_localization_rate(ev, resolver)
    assert res["localized"] == 1 and res["total"] == 3
    assert abs(res["rate"] - 1 / 3) < 1e-9
