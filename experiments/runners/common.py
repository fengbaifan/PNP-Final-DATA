"""运行器共享：章文本加载、LLM 输出 JSON 对象解析三件套、runs 布局写盘、模型配置守卫、slugify 等小工具。

数组版 extract_json_array 与 Timer 已上移 expkit/jsonio.py（依赖反转：
expkit 不得反向依赖 runners——matching.py 与 b0-b3 的计时改从 jsonio 取）。
"""
from __future__ import annotations

import csv
import json
import os
import re
from pathlib import Path

from experiments.expkit.runtime import envload
from experiments.expkit.freeze import inputs
# E1 目标词表（spec §5.1/§5.2 公平性控制，2026-11-20）：GraphRAG/LightRAG 框架索引
# 注入与 Twostage 同源的九类纯标签（01-domain/taxonomy-registry.md 的 type 键），
# 直接替换框架默认词表（graphrag 3.3.0 默认 organization/person/geo/event、
# lightrag-hku 1.5.7 内置 11 类指导文本）。只传标签不传释义——九类的语境
# 边界规则（REV-016/036 等）是 Ours-*的处理变量，不进框架基线。GraphRAG 经
# settings.yaml 的 extract_graph.entity_types 注入（graphrag_runner.
# _write_settings），LightRAG 经 addon_params["entity_types_guidance"] 注入
# （lightrag_runner，文本由 entity_types_guidance() 生成）。
# 2026-11-20 起单一来源上移 expkit/entity_types.py（金标草稿预标注
# extract_windows 同词表注入+校验，见该模块 docstring），此处再导出。
from experiments.expkit.entity_types import ENTITY_TYPE_LABELS  # noqa: F401


def entity_types_guidance() -> str:
    """LightRAG 注入用九类标签指导文本（lightrag addon_params 单一非空字符串）。

    框架句式照内置默认指导的原生框架句（"Classify each entity using one
    of the following types. If no type fits, use `Other`."），只替换词表为
    ENTITY_TYPE_LABELS 纯标签清单——与 GraphRAG 注入同一来源，不带释义。
    lightrag-hku 1.5.7 语义：传入即整体替换内置默认，不叠加
    （prompt.py resolve_entity_extraction_prompt_profile：addon_params
    优先于 prompt 文件与内置默认，填入抽取 prompt 唯一槽位
    {entity_types_guidance}；非空字符串校验，空值 ValueError）。
    """
    labels = "\n".join(f"- {t}" for t in ENTITY_TYPE_LABELS)
    return ("Classify each entity using one of the following types. "
            "If no type fits, use `Other`.\n\n" + labels)


def check_models(models_cfg: dict, roles: tuple[str, ...],
                 system: str) -> dict[str, dict]:
    """框架索引前的模型配置守卫（GraphRAG/LightRAG 共用），返回 {role: 角色配置}。

    进入检查前先 load_local_env 物化 experiments/configs/.env（其次仓库根
    .env）到进程环境（setdefault，已设真实变量优先）：GraphRAG 的 graphrag 子进程
    经继承的环境变量拿到 ${ENV} 替换源，LightRAG 直读 os.environ 同样覆盖。

    - 任一角色的 model 仍为 FILL_FREEZE 占位 → ValueError（占位模型不得
      进真实索引，模型冻结后方可）；
    - 任一角色的密钥环境变量缺失 → ValueError（带 system 前缀与变量名，
      预检而非索引中途才炸）。
    """
    envload.load_local_env()
    checked: dict[str, dict] = {}
    for role in roles:
        cfg = models_cfg["roles"][role]
        if "FILL_FREEZE" in str(cfg.get("model", "")):
            raise ValueError(f"models.json 角色 {role} 的 model 仍为 FILL_FREEZE 占位"
                             "——models.json 冻结真实模型后方可真实索引")
        if not os.environ.get(cfg["api_key_env"]):
            raise ValueError(f"{system} 框架索引缺环境变量 {cfg['api_key_env']}"
                             f"（角色 {role}）")
        checked[role] = cfg
    return checked


def load_chapter_text(chapter: int) -> str:
    return inputs.chapter_markdown(chapter).read_text(encoding="utf-8-sig")


def verify_inputs_manifest() -> None:
    """CLI 入口预检：冻结 manifest 与当前输入文件一致才放行真实运行。

    Ours-*协议第 1 条强制 verify_manifest，四基线 CLI 对齐同一口径（终审 Issue 6）；不一致即 SystemExit——输入漂移必须显式处置（核明改动
    后重跑 cli_freeze 冻结新版），不得静默带过。
    """
    manifest = json.loads((inputs.REPO_ROOT / "experiments" / "configs"
                           / "inputs-manifest.json").read_text(encoding="utf-8"))
    problems = inputs.verify_manifest(manifest)
    if problems:
        raise SystemExit("输入 manifest 校验失败（源文件已变化）："
                         + "; ".join(problems)
                         + "——先核明改动再重跑 cli_freeze 冻结")


def json_object_snippet(text: str) -> dict | None:
    """从围栏/混杂文本提取首个平衡 { ... } 段并解析；无法解析返回 None。

    与 jsonio.extract_json_array 的方括号版同逻辑的对象版（自 b0/b1
    收敛至此，GraphRAG/LightRAG 复用同一实现）；同样不感知字符串内的花括号。
    """
    s = text.strip()
    if s.startswith("```"):                                  # 剥代码围栏
        s = re.sub(r"^```(?:json)?\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    start = s.find("{")
    if start < 0:
        return None
    depth = 0
    for i in range(start, len(s)):
        if s[i] == "{":
            depth += 1
        elif s[i] == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(s[start:i + 1])
                except json.JSONDecodeError:
                    return None
    return None


def parse_object(text: str, system: str, context: str = "") -> dict:
    """解析阶段输出为对象：主路径 json.loads 纯对象，失败退平衡花括号段提取。

    system/context 参数化错误前缀（如 ("Oneshot")、("Twostage", "第2块实体")），文案形如
    "Twostage 第2块实体输出无法解析为 JSON 对象：…"。
    """
    s = text.strip()
    try:
        obj = json.loads(s)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    obj = json_object_snippet(s)
    if obj is None:
        raise ValueError(f"{system} {context}输出无法解析为 JSON 对象：{s[:200]!r}")
    return obj


def require_list(data: dict, key: str, system: str, context: str = "") -> list:
    """取 data[key] 并保证为数组（缺省空数组）；否则带上下文抛 ValueError。

    防模型输出形如 {"entities": {...}} 触发难诊断的 AttributeError
    （system/context 同 parse_object 参数化错误前缀）。
    """
    v = data.get(key)
    if v is None:
        return []
    if not isinstance(v, list):
        raise ValueError(f"{system} {context}输出 {key} 非数组（{type(v).__name__}）："
                         f"{str(v)[:80]!r}")
    return v


def write_run_dir(run_dir: Path, entities: list[dict], relations: list[dict],
                  qualifiers: list[dict], evidence: list[dict],
                  cost_rows: list[dict], *,
                  entity_meta: list[dict] | None = None,
                  relation_meta: list[dict] | None = None,
                  mentions: list[dict] | None = None,
                  source_units: list[dict] | None = None,
                  external_provenance: list[dict] | None = None) -> Path:
    """写 runs 布局目录；空可选文件不落盘。

    核心表保持冻结三列/六列契约以兼容全部既有运行器与测试；v12/Schema v3 扩展信息
    （英文/中文双语名、别名集、块/段溯源列表、实体/边描述、无向边标记、提及偏移、源块原文、
    双源标记 origin/prov_ids 与外部可复现快照 external_provenance.jsonl）
    经旁路表 entity_meta.csv / relation_meta.csv / mentions.csv / source_units.jsonl /
    external_provenance.jsonl 落盘。
    """
    run_dir.mkdir(parents=True, exist_ok=True)

    def _w(name, header, rows):
        with open(run_dir / name, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=header, restval="", extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)

    def _ext_header(base: list[str], rows: list[dict]) -> list[str]:
        hdr = list(base)
        for extra in ("origin", "prov_ids"):
            if any(extra in r for r in rows):
                hdr.append(extra)
        return hdr

    _w("entities.csv", ["entity_id", "name", "type"], entities)
    _w("relations.csv",
       ["relation_id", "subject_id", "object_id", "predicate", "direction", "origin"],
       relations)
    if qualifiers:
        _w("qualifiers.csv", ["relation_id", "qual_key", "qual_value"], qualifiers)
    if evidence:
        _w("evidence.csv", ["item_id", "source_file", "source_span"], evidence)
    if entity_meta:
        _w("entity_meta.csv",
           _ext_header(["entity_id", "name_en", "name_zh", "aliases", "source_units", "description"], entity_meta),
           entity_meta)
    if relation_meta:
        _w("relation_meta.csv",
           _ext_header(["relation_id", "undirected", "source_units", "description"], relation_meta),
           relation_meta)
    if mentions:
        _w("mentions.csv",
           ["mention_id", "entity_id", "segment_id", "surface_form", "start_char", "end_char"],
           mentions)
    if source_units:
        with open(run_dir / "source_units.jsonl", "w", encoding="utf-8") as fh:
            for u in source_units:
                fh.write(json.dumps(u, ensure_ascii=False) + "\n")
    if external_provenance:
        with open(run_dir / "external_provenance.jsonl", "w", encoding="utf-8") as fh:
            for rec in external_provenance:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    with open(run_dir / "cost.jsonl", "w", encoding="utf-8") as fh:
        for row in cost_rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    return run_dir


def slugify(name: str) -> str:
    s = re.sub(r"[^0-9A-Za-z一-鿿]+", "-", str(name).strip()).strip("-").lower()
    return s or "entity"
