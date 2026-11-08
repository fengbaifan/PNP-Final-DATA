from experiments.expkit.stability import perturb
BASE = ("The Cardinal Barberini commissioned three paintings.\n"
        "Guercino arrived in Rome in 1621.\n\n"
        "His patron died soon after [1]. The workshop continued.\n")


def test_transform_registry_and_versions():
    for name in ("reflow", "headers", "footnotes"):
        for v in ("v1", "v2"):
            out = perturb.transform(name, v, BASE)
            assert isinstance(out, str) and out
    assert perturb.transform("reflow", "v1", BASE) == perturb.transform("reflow", "v1", BASE)
    assert perturb.transform("reflow", "v1", BASE) != perturb.transform("reflow", "v2", BASE)
    try:
        perturb.transform("nope", "v1", BASE)
        assert False
    except ValueError:
        pass


def test_semantics_preserved():
    # reflow：词序列完全不变
    assert perturb.transform("reflow", "v2", BASE).split() == BASE.split()
    # headers：去掉注入行后词序列不变
    out = perturb.transform("headers", "v1", BASE)
    injected = [ln for ln in out.splitlines() if perturb.is_header_line(ln)]
    assert injected and ln_check(out, injected)
    # footnotes：标记集合不变、去标记后词序列不变
    out2 = perturb.transform("footnotes", "v1", BASE)
    assert perturb.marker_set(out2) == perturb.marker_set(BASE)


def ln_check(out, injected):
    kept = [ln for ln in out.splitlines() if ln not in injected]
    return " ".join(kept).split() == BASE.split()
