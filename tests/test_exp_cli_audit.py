"""cli_audit（E2 建成知识库五层抽样审计命令行）各子命令的编排接线测试。"""
import json
import re
from pathlib import Path

import pytest

from experiments.expkit.audit import cli_audit


class FakeAuditClient:
    """按 audit.md 提示词中的「层级：X」回对应合法 JSON（只用于 E2 审计表预裁决）。"""

    AUDIT = {
        "entities": {"type_ok": "ok", "boundary_verdict": "ok", "merge_target": "",
                     "corrected_type": "", "audit_note": ""},
        "statements": {"claim_faithful": "yes", "qualifiers_ok": "na",
                       "span_ok": "ok", "audit_note": ""},
        "relations": {"endpoints_ok": "ok", "predicate_ok": "ok", "direction_ok": "ok",
                      "corrected_direction": "", "qualifiers_ok": "na",
                      "evidence_ok": "ok", "verdict": "accept", "audit_note": ""},
        "decisions": {"identity_ok": "ok", "verdict": "agree", "audit_note": ""},
        "fields": {"value_supported": "yes", "origin_correct": "yes",
                   "audit_note": ""},
    }

    def __init__(self):
        self.n = 0

    def chat(self, messages, temperature=0.0, max_tokens=None):
        self.n += 1
        prompt = messages[0]["content"]
        m = re.search(r"层级：(\S+)", prompt)
        obj = {"values": self.AUDIT[m.group(1)]}
        return json.dumps(obj, ensure_ascii=False), {"prompt_tokens": 1, "completion_tokens": 1}

    def cost_row(self, usage, **kw):
        return {"usd": 0.0, "tokens_in": 1, "tokens_out": 1, "calls": 1, **kw}


def _layer_names() -> list[str]:
    return list(json.loads(Path(cli_audit.DEFAULT_LAYERS).read_text(encoding="utf-8"))["layers"])


def test_cmd_sheets(tmp_path):
    """sheets 子命令：按 layers.json 生成审计抽样表与 _meta.json。"""
    tables = tmp_path / "tables"
    tables.mkdir()
    (tables / "entities.csv").write_text("id,type\ne1,person\ne2,place\n", encoding="utf-8")
    spec = tmp_path / "layers.json"
    spec.write_text(json.dumps({
        "seed": 7,
        "layers": {
            "entities": {
                "file": "entities.csv",
                "id": "id",
                "format": "csv",
                "strata": ["type"],
                "n": 2,
                "adjudication_fields": ["type_ok"],
            }
        },
    }), encoding="utf-8")
    out = tmp_path / "audit"
    cli_audit.main(["sheets", "--tables", str(tables), "--layers-config", str(spec), "--out", str(out)])
    assert (out / "entities.csv").is_file()
    meta = json.loads((out / "_meta.json").read_text(encoding="utf-8"))
    assert meta["seed"] == 7 and meta["layers"]["entities"]["sampled"] == 2


def test_cmd_preannotate(tmp_path, monkeypatch):
    """preannotate 子命令：两个模型各出一遍审计表预裁决草稿（E2 轨道）。"""
    audit = tmp_path / "audit"
    audit.mkdir()
    for layer in _layer_names():
        (audit / f"{layer}.csv").write_text(f"id,subject_ku_id\n{layer}-1,units/x\n", encoding="utf-8")
    models = tmp_path / "models.json"
    models.write_text(json.dumps({"roles": {}}), encoding="utf-8")
    fake = FakeAuditClient()
    monkeypatch.setattr("experiments.expkit.runtime.llm.client_for_role", lambda models, role: fake)
    drafts = tmp_path / "drafts"
    cli_audit.main(["preannotate", "--models", str(models), "--audit", str(audit), "--out", str(drafts)])
    for role in ("annot_a", "annot_b"):
        for layer in _layer_names():
            assert (drafts / role / f"{layer}.csv").exists()
        cost = (drafts / role / "cost.jsonl").read_text(encoding="utf-8")
        assert '"system": "synth"' in cost
    assert fake.n == 2 * 5


def test_preannotate_walks_the_layers_of_the_layer_spec(tmp_path, monkeypatch):
    """审计有哪些层以层规格为准：规格里只有两层，就只预裁决这两层。"""
    keep = ("entities", "relations")
    audit = tmp_path / "audit"
    audit.mkdir()
    for layer in keep:
        (audit / f"{layer}.csv").write_text(f"id,subject_ku_id\n{layer}-1,units/x\n", encoding="utf-8")
    spec = tmp_path / "layers.json"
    spec.write_text(json.dumps({"layers": {layer: {"id": "id"} for layer in keep}}), encoding="utf-8")
    models = tmp_path / "models.json"
    models.write_text(json.dumps({"roles": {}}), encoding="utf-8")
    fake = FakeAuditClient()
    monkeypatch.setattr("experiments.expkit.runtime.llm.client_for_role", lambda models, role: fake)

    cli_audit.main(["preannotate", "--models", str(models), "--audit", str(audit),
                    "--out", str(tmp_path / "drafts"), "--layers-config", str(spec)])

    assert fake.n == 2 * len(keep)
    for role in ("annot_a", "annot_b"):
        assert sorted(p.stem for p in (tmp_path / "drafts" / role).glob("*.csv")) == ["entities", "relations"]


def test_cmd_diff(tmp_path):
    """diff 子命令：逐层比对两份审计预裁决草稿，写出一致项与分歧队列。"""
    layers_cfg = tmp_path / "layers.json"
    layers_cfg.write_text(json.dumps({"layers": {
        layer: {"id": "id"} for layer in _layer_names()}}), encoding="utf-8")
    drafts = tmp_path / "drafts"
    for role, verdict in (("a", "accept"), ("b", "accept")):
        d = drafts / role
        d.mkdir(parents=True)
        for layer in _layer_names():
            (d / f"{layer}.csv").write_text(f"id,verdict\n{layer}-1,{verdict}\n", encoding="utf-8")
    out = tmp_path / "audit-diff"
    cli_audit.main(["diff", "--drafts", str(drafts), "--roles", "a,b",
                    "--out", str(out), "--layers-config", str(layers_cfg)])
    assert sorted(p.name for p in out.glob("merged-*.csv")) == sorted(f"merged-{layer}.csv" for layer in _layer_names())


def test_diff_walks_the_layers_of_the_layer_spec(tmp_path):
    """审计比对按层规格走：规格里没有的层不比，也不会因为草稿目录里缺它的表而报错。"""
    keep = ("statements", "fields")
    spec = tmp_path / "layers.json"
    spec.write_text(json.dumps({"layers": {layer: {"id": "id"} for layer in keep}}), encoding="utf-8")
    drafts = tmp_path / "drafts"
    for role, verdict in (("a", "accept"), ("b", "accept")):
        d = drafts / role
        d.mkdir(parents=True)
        for layer in keep:
            (d / f"{layer}.csv").write_text(f"id,verdict\n{layer}-1,{verdict}\n", encoding="utf-8")
    out = tmp_path / "audit-diff"

    cli_audit.main(["diff", "--drafts", str(drafts), "--roles", "a,b",
                    "--out", str(out), "--layers-config", str(spec)])

    assert sorted(p.name for p in out.glob("merged-*.csv")) == ["merged-fields.csv", "merged-statements.csv"]


def test_diff_requires_two_roles(tmp_path):
    with pytest.raises(SystemExit):
        cli_audit.main(["diff", "--drafts", str(tmp_path), "--roles", "a", "--out", str(tmp_path)])


def test_preannotate_concurrency_plumbing(tmp_path, monkeypatch):
    """preannotate（审计表预裁决）把 --concurrency 传到 fill_audit；缺省 5。"""
    import experiments.expkit.audit.preannotate as audit_pa
    from experiments.expkit.runtime import llm
    seen = {}
    monkeypatch.setattr(llm, "load_models", lambda p: {})
    monkeypatch.setattr(llm, "client_for_role", lambda models, role: object())
    monkeypatch.setattr(audit_pa, "fill_audit",
                        lambda src, layer, client, out, retries, concurrency:
                        seen.setdefault("fill", (retries, concurrency)))
    base = ["preannotate", "--audit", str(tmp_path),
            "--roles", "annot_b", "--out", str(tmp_path / "o")]
    cli_audit.main(base + ["--concurrency", "4"])
    assert seen == {"fill": (1, 4)}
    seen.clear()
    cli_audit.main(base)
    assert seen == {"fill": (1, 5)}
