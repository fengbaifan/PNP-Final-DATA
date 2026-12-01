"""E4 沙箱组装：六种扰动都必须真的改动文本，否则中止，且不留半成品沙箱。

背景：冻结第 7 章的脚注引用是句末裸数字，旧的脚注标记规则只认 [n]，`footnotes` 两种扰动
对真实文本是空操作，对应的两个沙箱拿到的会是原文。
"""
from __future__ import annotations

import pytest

from experiments.expkit import matrix
from experiments.expkit.freeze import inputs
from experiments.runners.e4 import prepare_e4


def _workspace(tmp_path, monkeypatch):
    e4_work = tmp_path / "e4_sandboxes"
    monkeypatch.setattr(prepare_e4, "E4_WORK", e4_work)
    monkeypatch.setattr(prepare_e4, "BASE", e4_work / "_base")
    return e4_work


def test_every_perturb_sandbox_gets_text_different_from_the_original(tmp_path, monkeypatch):
    e4_work = _workspace(tmp_path, monkeypatch)
    boxes = prepare_e4.assemble_all(date_tag="20261126", from_worktree=True)
    assert len(boxes) == 6
    assert not (e4_work / "repeat").exists() and not (e4_work / "crossmodel").exists()
    raw = inputs.chapter_markdown(7).read_text(encoding="utf-8")
    for name, version in matrix.e4_perturbations():
        slot = f"{name}-{version}"
        perturbed = (e4_work / "perturb" / slot / "02-sources/02-Markdown/07_CHP-7.md").read_text(encoding="utf-8")
        assert perturbed != raw, slot


def test_prepare_e4_aborts_before_copying_when_a_perturbation_changes_nothing(tmp_path, monkeypatch):
    e4_work = _workspace(tmp_path, monkeypatch)
    real = prepare_e4.perturb.transform
    monkeypatch.setattr(
        prepare_e4.perturb, "transform",
        lambda name, version, text: text if name == "footnotes" else real(name, version, text))

    with pytest.raises(SystemExit) as exc:
        prepare_e4.assemble_all(date_tag="20261126", from_worktree=True)

    assert "footnotes" in str(exc.value)
    assert not (e4_work / "perturb").exists()    # 中止发生在拷贝任何沙箱之前
    assert not (e4_work / "repeat").exists()
