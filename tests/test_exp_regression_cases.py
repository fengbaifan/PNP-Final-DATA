"""提取提示词语义准则回归集（2026-11-20 试点三轮实测提炼）。

fixture：tests/fixtures/extract-regression-cases.json（第 7 章真实密集段
+ 18 案例及应否提取判定）。提示词/准则改动后，设 EXTRACT_REGRESSION_API=1
跑真实 API 回归（draft_a 占位模型 ≈¥0.35/次）；默认跳过，不进常规测试。
"""
import json
import os
from pathlib import Path

import pytest

FIXTURE = Path(__file__).parent / "fixtures" / "extract-regression-cases.json"


def _load():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_fixture_wellformed():
    """离线自检：id 唯一、枚举合法、probe 非空、正文段真实存在。"""
    fx = _load()
    ids = [c["id"] for c in fx["cases"]]
    assert len(ids) == len(set(ids))
    assert len(fx["segment_text"].splitlines()) >= 8        # 密集段非空壳
    for c in fx["cases"]:
        assert c["expect"] in ("present", "absent")
        assert c["where"] and all(w in ("text", "pred_free", "obj",
                                        "mention_text") for w in c["where"])
        assert c["probe"].strip()


@pytest.mark.skipif(not os.environ.get("EXTRACT_REGRESSION_API"),
                    reason="真实 API 回归（≈¥0.35/次）：EXTRACT_REGRESSION_API=1 手动跑")
def test_extract_prompt_semantic_regression_real_api():
    """判定准则：subj 必须特定实体；内容=关系或既定属性；评价/描绘/无实体
    主语不提取；语法位置无关（定语内离散事实照提）。18 案例逐条断言。"""
    from experiments.expkit.entity_types import ENTITY_TYPE_LABELS
    from experiments.expkit.runtime import batch, envload
    from experiments.expkit.runtime.llm import client_for_role, load_models
    from experiments.expkit.synth import preannotate as pa

    envload.load_local_env()
    models = load_models(Path("experiments/configs/models.json"))
    client = client_for_role(models, "draft_a")

    template = (pa.PROMPTS / "extract.md").read_text(encoding="utf-8")
    prompt = (template.replace("{TEXT}", _load()["segment_text"])
              .replace("{TYPES}", "/".join(ENTITY_TYPE_LABELS))
              .replace("{PREDS}", pa._predicates_line()))
    check = pa.make_extract_check(
        pa.load_predicate_table(pa.CONFIGS / "predicates.json"))
    obj, problems, _usage, _elapsed = batch.chat_until_ok(client, prompt, check, 1)
    assert obj is not None, f"解析失败：{problems}"

    failures = []
    for c in _load()["cases"]:
        hay = {w: " \n ".join(str(it.get(w, "")) for it in
                              (obj.get("mentions") if w == "mention_text"
                               else obj.get("statements")) or [])
               for w in ("text", "pred_free", "obj", "mention_text")}
        found = any(c["probe"].casefold() in hay[w].casefold() for w in c["where"])
        if c["expect"] == "present" and not found:
            failures.append(f"{c['id']}: 应出现「{c['probe']}」而未出现")
        if c["expect"] == "absent" and found:
            failures.append(f"{c['id']}: 「{c['probe']}」不应作为主张/表面形式出现")
        if c.get("pred"):
            hits = [st for st in obj.get("statements") or []
                    if c["probe"].casefold() in str(st.get("text", "")).casefold()]
            if hits and not any(st.get("pred") == c["pred"] for st in hits):
                failures.append(f"{c['id']}: 「{c['probe']}」应映射 {c['pred']}，"
                                f"实际 {[st.get('pred') for st in hits]}")
    assert not failures, "；".join(failures)
