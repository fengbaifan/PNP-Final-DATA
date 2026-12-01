"""Ours-* 沙箱：规则一律取自当前工作区；运行记录（PROVENANCE.json）记下规则所在的提交与有无未提交改动。"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from experiments.runners.ours import prepare_ours


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def _assemble_via_command(tmp_path, monkeypatch) -> tuple[Path, dict]:
    """走一遍真实的组装命令。落盘位置换到临时目录，不碰 experiments/.work。"""
    monkeypatch.setattr(prepare_ours, "OURSRUNS", tmp_path / "ours_runs")
    monkeypatch.setattr(prepare_ours, "BASE", tmp_path / "ours_runs" / "_base")
    out_root = tmp_path / "out"
    prepare_ours.main(["Ours-Full", "r1-x", "--out-root", str(out_root)])
    box = out_root / "Ours-Full" / "r1-x"
    return box, json.loads((box / "PROVENANCE.json").read_text(encoding="utf-8"))


def test_sandbox_rules_are_a_copy_of_the_working_tree(tmp_path, monkeypatch):
    """沙箱里的规则与原文就是工作区里当下的文件：迭代期不钉版本，也不从 git 历史取旧快照。"""
    box, _ = _assemble_via_command(tmp_path, monkeypatch)

    for rel in prepare_ours.WHITELIST:
        src, dst = Path(rel), box / rel
        if src.is_dir():
            files = [f for f in src.rglob("*") if f.is_file() and "__pycache__" not in f.parts]
            for f in files:
                assert f.read_bytes() == (dst / f.relative_to(src)).read_bytes(), str(f)
        else:
            assert src.read_bytes() == dst.read_bytes(), rel


def test_run_record_names_the_commit_the_rules_came_from(tmp_path, monkeypatch):
    """规则取自组装时的工作区，所以记录的是工作区所在的提交，以及规则文件有无未提交改动。"""
    if _git("rev-parse", "HEAD").returncode != 0:
        pytest.skip("不在 git 仓库里，提交号无从对照")
    _, prov = _assemble_via_command(tmp_path, monkeypatch)

    head = _git("rev-parse", "HEAD").stdout.strip()
    dirty = bool(_git("status", "--porcelain", "--", *prepare_ours.WHITELIST).stdout.strip())
    assert prov["rules_commit"] == head
    assert prov["rules_dirty"] is dirty
    assert "pin_commit" not in prov


def test_sandbox_still_assembles_outside_a_git_repository(tmp_path, monkeypatch):
    """源码若是下载的压缩包而不是 git 仓库，照样能组装沙箱；记录里如实写提交未知，而不是拒绝组装。"""
    bare = tmp_path / "downloaded_source"
    for rel in prepare_ours.WHITELIST:
        src, dst = Path(rel), bare / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)
    monkeypatch.setattr(prepare_ours, "REPO", bare)
    monkeypatch.setattr(prepare_ours, "OURSRUNS", tmp_path / "ours_runs")
    monkeypatch.setattr(prepare_ours, "BASE", tmp_path / "ours_runs" / "_base")
    out_root = tmp_path / "out"

    prepare_ours.main(["Ours-Full", "r1-x", "--out-root", str(out_root)])

    prov = json.loads((out_root / "Ours-Full" / "r1-x" / "PROVENANCE.json").read_text(encoding="utf-8"))
    assert prov["rules_commit"] == ""
    assert prov["rules_dirty"] is None
