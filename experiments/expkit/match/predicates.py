"""受控谓词表 predicates.json 的生成与读取：generate 从 01-domain/relation-domain-range.yml 派生它；其余函数从它取谓词 → (domain, range) 表、对称谓词集、相容簇与提示词释义。"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

PLURAL = {"persons": "person", "families": "family", "institutions": "institution",
          "places": "place", "works": "work", "archives": "archive", "terms": "term",
          "procedures": "procedure", "events": "event"}

#: 谓词 → (domain 类型列表, range 类型列表)
Table = dict[str, tuple[list[str], list[str]]]


DEFAULT_CONFIG = Path(__file__).resolve().parents[2] / "configs" / "predicates.json"


def load(json_path: Path = DEFAULT_CONFIG) -> Table:
    """读取 predicates.json，返回谓词 → (domain, range) 元组表。"""
    data = json.loads(Path(json_path).read_text(encoding="utf-8-sig"))
    return {pred: (spec["domain"], spec["range"])
            for pred, spec in data["domain_range"].items()}


def load_vocabulary(json_path: Path = DEFAULT_CONFIG) -> set[str]:
    """规范谓词表里的全部代码。"""
    return set(load(json_path))


def load_raw(json_path: Path) -> dict:
    """读取 predicates.json 完整字典（含 symmetric、gloss_zh/en、compat_groups）。"""
    return json.loads(Path(json_path).read_text(encoding="utf-8-sig"))


def _ensure_raw(source: Path | str | dict) -> dict:
    if isinstance(source, dict):
        return source
    return load_raw(Path(source))


def symmetric_predicates(source: Path | str | dict) -> set[str]:
    """返回声明为 symmetric=true 的谓词集合（支持传入路径或 load_raw 字典）。"""
    data = _ensure_raw(source)
    return {
        pred
        for pred, spec in (data.get("domain_range") or {}).items()
        if spec.get("symmetric") is True
    }


def compat_classes(source: Path | str | dict) -> set[frozenset[str]]:
    """返回宽松关系评测使用的相容谓词簇集合（支持传入路径或 load_raw 字典）。"""
    data = _ensure_raw(source)
    groups = data.get("compat_groups") or {}
    return {frozenset(items) for items in groups.values() if len(items) >= 2}


def prompt_glossary_lines(source: Path | str | dict, lang: str = "zh") -> str:
    """生成带 (domain -> range) 签名与一句话判别定义的提示词谓词清单（GoLLIE 范式）。"""
    data = _ensure_raw(source)
    dr = data.get("domain_range") or {}
    lines: list[str] = []
    gloss_key = "gloss_zh" if lang == "zh" else "gloss_en"
    for pred in sorted(dr):
        spec = dr[pred]
        dom = "/".join(spec.get("domain") or [])
        rng = "/".join(spec.get("range") or [])
        arrow = "<->" if spec.get("symmetric") else "->"
        gloss = str(spec.get(gloss_key) or spec.get("gloss_en") or "").strip()
        if gloss:
            lines.append(f"- {pred} ({dom} {arrow} {rng}): {gloss}")
        else:
            lines.append(f"- {pred} ({dom} {arrow} {rng})")
    return "\n".join(lines)


def generate(yml_path: Path, out_path: Path, source: str | None = None,
             version: int | str | None = None) -> None:
    raw = yaml.safe_load(Path(yml_path).read_text(encoding="utf-8-sig"))
    raw_dr = raw["domain_range"]
    legal = set(PLURAL.values())
    out_dr: dict[str, dict] = {}
    for pred in sorted(raw_dr):
        spec = raw_dr[pred]
        domain, rng = spec["domain"], spec["range"]
        illegal = (set(domain) | set(rng)) - legal
        if illegal:
            raise ValueError(f"{pred}: domain/range 含非法类型 {sorted(illegal)}，"
                             f"合法为九类单数名 {sorted(legal)}")
        entry: dict = {"domain": list(domain), "range": list(rng)}
        for opt_key in ("symmetric", "gloss_zh", "gloss_en"):
            if opt_key in spec:
                entry[opt_key] = spec[opt_key]
        out_dr[pred] = entry

    data: dict = {
        "source": source if source is not None else "01-domain/relation-domain-range.yml",
        "version": raw.get("version") if version is None else version,
        "domain_range": out_dr,
        "predicates": sorted(out_dr),
    }
    if "compat_groups" in raw:
        data["compat_groups"] = {
            k: list(v) for k, v in sorted(raw["compat_groups"].items())
        }
    Path(out_path).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
