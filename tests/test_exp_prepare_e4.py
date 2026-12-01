"""E4 沙箱组装：规则取自当前工作区；六种扰动都必须真的改动文本，否则中止，且不留半成品沙箱。

背景：第 7 章原文的脚注引用是句末裸数字，旧的脚注标记规则只认 [n]，`footnotes` 两种扰动
对真实文本是空操作，对应的两个沙箱拿到的会是原文。
"""
from __future__ import annotations

import json
import subprocess

import pytest

from experiments.expkit import inputs, matrix
from experiments.runners.e4 import prepare_e4


def _workspace(tmp_path, monkeypatch):
    e4_work = tmp_path / "e4_sandboxes"
    monkeypatch.setattr(prepare_e4, "E4_WORK", e4_work)
    monkeypatch.setattr(prepare_e4, "BASE", e4_work / "_base")
    return e4_work


def test_every_perturb_sandbox_gets_text_different_from_the_original(tmp_path, monkeypatch):
    e4_work = _workspace(tmp_path, monkeypatch)
    boxes = prepare_e4.assemble_all(date_tag="20261126")
    assert len(boxes) == 6
    assert not (e4_work / "repeat").exists() and not (e4_work / "crossmodel").exists()
    raw = inputs.chapter_markdown(7).read_text(encoding="utf-8")
    for name, version in matrix.e4_perturbations():
        slot = f"{name}-{version}"
        perturbed = (e4_work / "perturb" / slot / "02-sources/02-Markdown/07_CHP-7.md").read_text(encoding="utf-8")
        assert perturbed != raw, slot


def test_every_perturb_sandbox_records_the_commit_its_rules_came_from(tmp_path, monkeypatch):
    """规则取自组装时的工作区，每个沙箱的记录里都要有工作区所在的提交，以及规则文件有无未提交改动。"""
    if subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True).returncode != 0:
        pytest.skip("不在 git 仓库里，提交号无从对照")
    e4_work = _workspace(tmp_path, monkeypatch)
    prepare_e4.assemble_all(date_tag="20261126")

    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    for name, version in matrix.e4_perturbations():
        prov = json.loads(
            (e4_work / "perturb" / f"{name}-{version}" / "PROVENANCE.json").read_text(encoding="utf-8")
        )
        assert prov["rules_commit"] == head
        assert isinstance(prov["rules_dirty"], bool)


def test_prepare_e4_aborts_before_copying_when_a_perturbation_changes_nothing(tmp_path, monkeypatch):
    e4_work = _workspace(tmp_path, monkeypatch)
    real = prepare_e4.perturb.transform
    monkeypatch.setattr(
        prepare_e4.perturb, "transform",
        lambda name, version, text: text if name == "footnotes" else real(name, version, text))

    with pytest.raises(SystemExit) as exc:
        prepare_e4.assemble_all(date_tag="20261126")

    assert "footnotes" in str(exc.value)
    assert not (e4_work / "perturb").exists()    # 中止发生在拷贝任何沙箱之前
    assert not (e4_work / "repeat").exists()
