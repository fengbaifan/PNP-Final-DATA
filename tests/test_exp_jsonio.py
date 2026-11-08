import pytest

from experiments.expkit.runtime import jsonio
def test_extract_json_array_fenced_and_raw():
    assert jsonio.extract_json_array('```json\n[{"a": 1}]\n```') == [{"a": 1}]
    assert jsonio.extract_json_array('前言 [{"a": 1}] 后缀') == [{"a": 1}]
    with pytest.raises(ValueError, match="JSON"):
        jsonio.extract_json_array("没有数组")


def test_timer_records_seconds():
    with jsonio.Timer() as t:
        pass
    assert t.seconds >= 0.0
