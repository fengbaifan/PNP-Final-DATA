"""Ours-* 消融沙箱的裁剪：各条件的规则差异写在 configs/ablations.yaml 里；裁剪对不上文档结构时中止，不留半成品沙箱。"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml

from experiments.runners.ours import prepare_ours

SPECS = yaml.safe_load(prepare_ours.ABLATIONS_YAML.read_text(encoding="utf-8"))["conditions"]

TAXONOMY = (
    "# 对象表达类型\n\n| type | 内容 |\n|---|---|\n| person | 人物 |\n\n"
    "claim 是可判断的断言。\n\n"
    "## 按语境辨认边界（REV-016）\n\n- 即使这里改了措辞也能按标题裁掉。\n\n"
    "## 家族、成员与家户（REV-036）\n\n- 第二节语境规则。\n\n"
    "类型数量不是提取配额，也不是完整性证明。逐行阅读后，所有有独立意义的对象都须明确处置。\n"
)
PIPELINE = (
    "# 流水线\n\n| 阶段 | 产物 | 做法 | 验收 |\n|---|---|---|---|\n"
    "| S3 身份对齐 | `alignment.csv` | 原做法 | 原验收 |\n"
)


def _box(tmp_path: Path, *skill_names: str) -> Path:
    box = tmp_path / "box"
    (box / ".agents").mkdir(parents=True)
    (box / ".agents" / "pipeline.md").write_text(PIPELINE, encoding="utf-8")
    for skill in skill_names:
        d = box / ".agents" / "skills" / skill
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(f"---\nname: {skill}\n---\n\n# {skill}\n原规则。\n", encoding="utf-8")
    return box


def _with_taxonomy(box: Path, text: str) -> Path:
    path = box / "01-domain" / "taxonomy-registry.md"
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_noalign_verify_skill_is_the_text_declared_in_the_ablation_spec(tmp_path):
    box = _box(tmp_path, "verify")

    prepared = prepare_ours.apply_trim("Ours-NoAlign", box)

    written = (box / ".agents" / "skills" / "verify" / "SKILL.md").read_text(encoding="utf-8")
    assert written == SPECS["Ours-NoAlign"].get("skill_replacements", {}).get("verify")
    assert ".agents/skills/verify/SKILL.md（整文件替换为消融版）" in prepared


def test_two_stage_disabled_skills_carry_the_note_declared_in_the_ablation_spec(tmp_path):
    box = _box(tmp_path, "verify", "enrich", "ingest", "relate")

    prepare_ours.apply_trim("Ours-2Stage", box)

    note = SPECS["Ours-2Stage"].get("disabled_skill_note")
    for skill in ("verify", "enrich"):
        written = (box / ".agents" / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
        _, frontmatter, body = written.split("---\n")
        assert f"name: {skill}\n" in frontmatter and f"（Ours-2Stage 消融：不单独执行）" in body
        assert note and body.endswith(note + "\n")


@pytest.mark.parametrize(
    "replace_old, replace_new",
    [
        ("## 家族、成员与家户（REV-036）", "## 别的标题"),       # 一个关键词都没命中：不能只裁一半
        ("## 家族、成员与家户（REV-036）", "## 家族、成员与家户\n\n## 家族、成员与家户"),  # 命中两处：不知道该裁哪个
    ],
)
def test_nocontext_trim_aborts_unless_each_dropped_heading_is_hit_exactly_once(tmp_path, replace_old, replace_new):
    box = _box(tmp_path, "ingest")
    taxonomy = _with_taxonomy(box, TAXONOMY.replace(replace_old, replace_new))

    with pytest.raises(SystemExit, match="家族、成员与家户"):
        prepare_ours.apply_trim("Ours-NoContext", box)

    assert taxonomy.read_text(encoding="utf-8") == TAXONOMY.replace(replace_old, replace_new)   # 没有写回半截


def test_nocontext_trim_aborts_when_the_tail_conclusion_would_be_cut(tmp_path):
    """尾部结语跟在被裁小节之后、没有自己的二级标题，靠锚点认出来。锚点句被改了措辞，就中止而不是连它一起裁掉。"""
    box = _box(tmp_path, "ingest")
    reworded = TAXONOMY.replace("类型数量不是提取配额", "类型数目不是配额")
    taxonomy = _with_taxonomy(box, reworded)

    with pytest.raises(SystemExit, match="类型数量不是提取配额"):
        prepare_ours.apply_trim("Ours-NoContext", box)

    assert taxonomy.read_text(encoding="utf-8") == reworded


def test_nocontext_trim_keeps_the_tail_conclusion_and_drops_everything_inside_the_removed_sections(tmp_path):
    box = _box(tmp_path, "ingest")
    with_paragraph = TAXONOMY.replace(
        "- 即使这里改了措辞也能按标题裁掉。\n",
        "- 即使这里改了措辞也能按标题裁掉。\n\n小节里的一段说明，同属被裁的规则。\n",
    )
    _with_taxonomy(box, with_paragraph)

    prepare_ours.apply_trim("Ours-NoContext", box)

    after = (box / "01-domain" / "taxonomy-registry.md").read_text(encoding="utf-8")
    for gone in ("按标题裁掉", "小节里的一段说明", "第二节语境规则"):
        assert gone not in after, gone
    for kept in ("| person | 人物 |", "claim 是可判断的断言。", "类型数量不是提取配额", "所有有独立意义的对象都须明确处置"):
        assert kept in after, kept
    assert after.index("claim 是可判断的断言。") < after.index("类型数量不是提取配额")


def test_noalign_replaces_the_stage_row_not_a_record_table_row_starting_with_the_same_code(tmp_path):
    """pipeline.md 里另有一张过程记录表，首列写作 `S3–S6（…）`；它不是阶段定义行，不能算作 S3 行的第二个命中。"""
    box = _box(tmp_path, "verify")
    with_record_table = PIPELINE + (
        "\n## 过程记录位置\n\n| 阶段 | 记录位置 |\n|---|---|\n"
        "| S3–S6（对齐、KU、补足、关系） | `03-processing/<task-id>/process/knowledge.md` |\n"
    )
    (box / ".agents" / "pipeline.md").write_text(with_record_table, encoding="utf-8")

    prepare_ours.apply_trim("Ours-NoAlign", box)

    after = (box / ".agents" / "pipeline.md").read_text(encoding="utf-8")
    assert "| S3 身份对齐（Ours-NoAlign 消融） |" in after and "原验收" not in after
    assert "| S3–S6（对齐、KU、补足、关系） | `03-processing/<task-id>/process/knowledge.md` |" in after


@pytest.mark.parametrize("cond", ["Ours-2Stage", "Ours-NoAlign", "Ours-NoEvidence", "Ours-NoContext"])
def test_every_ablation_can_be_trimmed_on_the_current_rule_snapshot(tmp_path, cond):
    """拿仓库里当下的规则快照（.agents 与 01-domain）裁一遍：任何一种消融都须组装得出来。"""
    box = tmp_path / "box"
    for rel in (".agents", "01-domain"):
        shutil.copytree(Path(rel), box / rel, ignore=shutil.ignore_patterns("__pycache__"))

    trimmed = prepare_ours.apply_trim(cond, box)

    assert trimmed


def test_aborted_assembly_leaves_no_half_trimmed_sandbox(tmp_path, monkeypatch):
    base = tmp_path / "base"
    (base / ".agents" / "skills" / "ingest").mkdir(parents=True)
    (base / ".agents" / "skills" / "ingest" / "SKILL.md").write_text(
        "---\nname: ingest\n---\n\n# ingest\n正文。\n", encoding="utf-8")
    (base / "01-domain").mkdir()
    (base / "01-domain" / "taxonomy-registry.md").write_text(
        TAXONOMY.replace("类型数量不是提取配额", "类型数目不是配额"), encoding="utf-8")
    ours_runs = tmp_path / "ours_runs"
    monkeypatch.setattr(prepare_ours, "BASE", base)
    monkeypatch.setattr(prepare_ours, "OURSRUNS", ours_runs)

    with pytest.raises(SystemExit):
        prepare_ours.assemble("Ours-NoContext", "r1-x", {"files": [], "frozen_at": "2026-12-01"})

    assert not (ours_runs / "Ours-NoContext" / "r1-x").exists()
