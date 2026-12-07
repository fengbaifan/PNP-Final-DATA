import pytest

from experiments.expkit.runtime import jsonio


def test_load_object_repairs_common_model_output():
    assert jsonio.load_object('```json\n{"a": "he said {hi}"}\n```') == {"a": "he said {hi}"}
    assert jsonio.load_object('{"q": "a } b", "n": 1}') == {"q": "a } b", "n": 1}
    assert jsonio.load_object("{'a': 'x', 'b': [1,2,],}") == {"a": "x", "b": [1, 2]}
    assert jsonio.load_object('结果如下：{"entities": [{"name": "Rubens"}], "relations": []} 完') == {
        "entities": [{"name": "Rubens"}], "relations": []}


def test_load_object_rejects_non_object():
    for bad in ("没有 JSON", "", '[{"a": 1}]', '{"a": 1}\n{"b": 2}'):
        with pytest.raises(ValueError):
            jsonio.load_object(bad)


def test_load_array_and_rejects_non_array():
    assert jsonio.load_array('```json\n[{"a": 1}]\n```') == [{"a": 1}]
    assert jsonio.load_array('前言 [{"gold_id": "g1"}] 后缀') == [{"gold_id": "g1"}]
    for bad in ("没有数组", "", '{"a": 1}'):
        with pytest.raises(ValueError):
            jsonio.load_array(bad)


def test_loads_never_raises():
    assert jsonio.loads("没有 JSON") == ""
    assert jsonio.loads("[1, 2]") == [1, 2]
    assert jsonio.loads('{"a": "x", "b": [1,') == {"a": "x", "b": [1]}      # loads 只管修复，截断与否由 load_* 判断


def test_truncated_output_is_rejected_instead_of_repaired():
    """输出被截断时，修复出来的是一份更短却合法的结果；照单全收就等于悄悄丢了后半截。"""
    truncated = '{"mentions": [{"text": "Alpha", "type": "person"}], "statements": [{"subject": "e1", "predicate": "was'
    for loader in (jsonio.load_object, jsonio.load_array):
        with pytest.raises(ValueError, match="截断"):
            loader(truncated)
    with pytest.raises(ValueError, match="截断"):
        jsonio.load_object('```json\n{"entities": [{"name": "Rubens"}, {"name": "Vel')
    with pytest.raises(ValueError, match="截断"):
        jsonio.load_array('[{"gold_id": "g1", "sys_id": "s1"}, {"gold_id": "g2"')
    # 结构闭合、只是带尾逗号或单引号之类的，照常修复
    assert jsonio.load_object("{'a': 'x',}") == {"a": "x"}
    assert jsonio.load_array("前言 [1, 2,] 后记") == [1, 2]


def test_timer_records_seconds():
    with jsonio.Timer() as t:
        pass
    assert t.seconds >= 0.0


def test_require_list_rejects_non_object_elements():
    from experiments.runners import common
    assert common.require_list({}, "entities", "Onestep") == []
    assert common.require_list({"entities": [{"name": "Rubens"}]}, "entities", "Onestep") == [{"name": "Rubens"}]
    with pytest.raises(ValueError, match="entities 第 0 项不是对象"):
        common.require_list({"entities": ["Rubens"]}, "entities", "Onestep")


def test_require_list_can_demand_non_empty_fields():
    from experiments.runners import common
    good = {"entities": [{"name": "Rubens", "type": "person"}, {"name": "Titian"}]}
    assert common.require_list(good, "entities", "Onestep", fields=("name",)) == good["entities"]
    with pytest.raises(ValueError, match="entities 第 1 项缺 name"):
        common.require_list({"entities": [{"name": "Rubens"}, {"type": "person"}]},
                            "entities", "Onestep", fields=("name",))
