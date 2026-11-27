"""Onestep 朴素单发基线：单提示全章抽取（spec §5.1 下界参照）。

无阶段划分、无词表约束：提示不注入谓词表与分类边界规则（那是 Twostage / Ours-Full 的
变量），故 Onestep 结果作为无约束抽取的下界参照。模型输出为单个 JSON 对象
{"entities": [...], "relations": [...]}（对象是主路径，围栏/混杂文本兜底提取）。
"""
from __future__ import annotations

import argparse
from pathlib import Path

from experiments.expkit.runtime import jsonio, llm
from experiments.runners import common

_CONFIGS = Path(__file__).resolve().parents[1] / "configs"
PROMPT = _CONFIGS / "prompts" / "onestep.md"
_MODELS_CFG = _CONFIGS / "models.json"


def run(chapter_text: str, client, out_root: Path, run_id: str,
        prompt_path: Path = PROMPT) -> Path:
    """单提示全章抽取，写 experiments/data/runs/Onestep/<run_id> 布局；返回 run 目录。

    entities/relations 均空时按同一提示重试一次，仍空抛 ValueError；
    两次调用的成本行都进 cost.jsonl（第二行 stage=onestep-retry）。
    重试语义：temp=0 下同提示重试仍有意义，因供应商侧非比特确定性
    （DeepSeek/GLM 实测如此），退化输出换一次采样可能自愈；仅"可解析
    但双空"重试——不可解析或字段类型不对（多为截断/格式崩坏）时同
    prompt 重试无益，直接抛错保住可诊断性。
    """
    tmpl = prompt_path.read_text(encoding="utf-8")
    messages = [{"role": "user",
                 "content": tmpl.replace("{CHAPTER_TEXT}", chapter_text)}]
    cost_rows: list[dict] = []
    ents_raw: list = []
    rels_raw: list = []
    for stage in ("onestep", "onestep-retry"):
        with jsonio.Timer() as t:
            text, usage = client.chat(messages)
        cost_rows.append(client.cost_row(usage, system="Onestep", run_id=run_id,
                                         stage=stage, seconds=t.seconds))
        data = common.parse_object(text, "Onestep")
        ents_raw = common.require_list(data, "entities", "Onestep")
        rels_raw = common.require_list(data, "relations", "Onestep")
        if ents_raw or rels_raw:
            break
    else:
        raise ValueError("Onestep 空结果（两次调用 entities/relations 均为空）")

    name_to_id: dict[str, str] = {}
    used_ids: set[str] = set()

    def _alloc_id(name) -> str:
        base = common.slugify(name)
        eid, k = base, 2
        while eid in used_ids:
            eid = f"{base}-{k}"
            k += 1
        name_to_id[name] = eid
        used_ids.add(eid)
        return eid

    entities = [{"entity_id": _alloc_id(e.get("name")),
                 "name": str(e.get("name", "")),
                 "type": str(e.get("type", ""))}
                for e in ents_raw]

    # 关系：端点经名称表映射；名称表未含的（模型笔误）建幽灵实体并补进 entities，
    # 保证 relations 端点都有声明实体。
    relations: list[dict] = []
    qualifiers: list[dict] = []
    for i, r in enumerate(rels_raw, 1):
        rid = f"rel-{i:04d}"
        for endpoint in (r.get("subject"), r.get("object")):
            if endpoint not in name_to_id:
                entities.append({"entity_id": _alloc_id(endpoint),
                                 "name": str(endpoint), "type": ""})
        relations.append({"relation_id": rid,
                          "subject_id": name_to_id[r.get("subject")],
                          "object_id": name_to_id[r.get("object")],
                          "predicate": str(r.get("predicate", "")),
                          "direction": "->", "origin": "book"})
        quals = r.get("qualifiers")
        if quals is None:
            quals = {}
        if not isinstance(quals, dict):
            raise ValueError(f"Onestep 输出 relation {rid} 的 qualifiers 非对象"
                             f"（{type(quals).__name__}）：{str(quals)[:80]!r}")
        for k, v in quals.items():
            qualifiers.append({"relation_id": rid, "qual_key": k,
                               "qual_value": str(v)})

    return common.write_run_dir(out_root / "Onestep" / run_id, entities, relations,
                                qualifiers, [], cost_rows)


def main() -> None:
    ap = argparse.ArgumentParser(description="Onestep 朴素单发基线：单提示全章抽取")
    ap.add_argument("--chapter", type=int, required=True, help="章号（如 7）")
    ap.add_argument("--run-id", default="r1")
    ap.add_argument("--out-root", default="experiments/data/runs",
                    help="runs 根目录（cwd 相对路径）")
    args = ap.parse_args()
    common.verify_inputs_manifest()
    models = llm.load_models(_MODELS_CFG)
    client = llm.client_for_role(models, "onestep_main")
    run_dir = run(chapter_text=common.load_chapter_text(args.chapter), client=client,
                  out_root=Path(args.out_root), run_id=args.run_id)
    print(f"Onestep done: chapter {args.chapter} run {args.run_id} -> {run_dir}")


if __name__ == "__main__":
    main()
