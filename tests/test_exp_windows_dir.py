"""原文窗口目录在装置里只有一个位置。

窗口表是从两章原文切出的冻结评测范围，金标推导与各版本的评分共用，不属于草稿。各命令的缺省值都指向它，
目录里两章的窗口表齐全，旧位置不再留一份副本（两份副本会各自漂移）。
"""
from __future__ import annotations

from pathlib import Path

import pytest

from experiments import cli as exp_cli
from experiments.expkit.synth import text_windows


def test_the_windows_directory_holds_both_chapters_and_has_no_copy_left_under_drafting():
    windows_dir = Path(text_windows.DEFAULT_WINDOWS_DIR)

    assert (windows_dir / "windows-ch7.csv").is_file()
    assert (windows_dir / "windows-ch15.csv").is_file()
    assert (windows_dir / "_meta.json").is_file()
    assert not Path("experiments/data/drafting/windows").exists()


@pytest.mark.parametrize("argv", [["eval"], ["report"], ["diagnose", "--system", "Ours-Full"]])
def test_cli_defaults_point_at_the_frozen_windows_directory(argv):
    assert exp_cli.build_parser().parse_args(argv).windows == text_windows.DEFAULT_WINDOWS_DIR
