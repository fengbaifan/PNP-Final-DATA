from experiments.expkit.stability import perturb

BASE = ("The Cardinal Barberini commissioned three paintings.\n"
        "Guercino arrived in Rome in 1621.\n\n"
        "His patron died soon after [1]. The workshop continued.\n")


def test_transform_registry_and_variants():
    for name in ("reflow", "headers", "footnotes"):
        for v in ("p1", "p2"):
            out = perturb.transform(name, v, BASE)
            assert isinstance(out, str) and out
    assert perturb.transform("reflow", "p1", BASE) == perturb.transform("reflow", "p1", BASE)
    assert perturb.transform("reflow", "p1", BASE) != perturb.transform("reflow", "p2", BASE)
    try:
        perturb.transform("nope", "p1", BASE)
        assert False
    except ValueError:
        pass


def test_semantics_preserved():
    assert perturb.transform("reflow", "p2", BASE).split() == BASE.split()
    out = perturb.transform("headers", "p1", BASE)
    injected = [ln for ln in out.splitlines() if perturb.is_header_line(ln)]
    assert injected and ln_check(out, injected)
    out2 = perturb.transform("footnotes", "p1", BASE)
    assert perturb.marker_set(out2) == perturb.marker_set(BASE)


def ln_check(out, injected):
    kept = [ln for ln in out.splitlines() if ln not in injected]
    return " ".join(kept).split() == BASE.split()
