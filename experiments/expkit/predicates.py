"""从 01-domain/relation-domain-range.yml 派生受控谓词表与 (domain,range) 方向表。"""
from __future__ import annotations

import json
from pathlib import Path

import yaml

PLURAL = {"persons": "person", "families": "family", "institutions": "institution",
          "places": "place", "works": "work", "archives": "archive", "terms": "term",
          "procedures": "procedure", "events": "event"}

#: decide_direction 消费的 (domain, range) 元组表：谓词 → (domain 类型列表, range 类型列表)
Table = dict[str, tuple[list[str], list[str]]]


def ku_type(ku_id: str) -> str | None:
    parts = str(ku_id).strip("/").split("/")
    if len(parts) == 3 and parts[0] == "units" and parts[1] in PLURAL and parts[2]:
        return PLURAL[parts[1]]
    if len(parts) == 2 and parts[0] in PLURAL and parts[1]:
        return PLURAL[parts[0]]
    return None


def parse_domain_range(yml_path: Path) -> Table:
    data = yaml.safe_load(Path(yml_path).read_text(encoding="utf-8-sig"))
    return {pred: (spec["domain"], spec["range"])
            for pred, spec in data["domain_range"].items()}


def load(json_path: Path) -> Table:
    """读取 generate 产出的 predicates.json，转成 decide_direction 需要的元组表。

    形状兼容助手：json 里是 {pred: {domain: [...], range: [...]}} 的 dict-of-dicts，
    直接喂 decide_direction 会把 dict 当类型列表（恒 False，静默全 unknown），
    必须经本函数转成 (domain, range) 元组。"""
    data = json.loads(Path(json_path).read_text(encoding="utf-8-sig"))
    return {pred: (spec["domain"], spec["range"])
            for pred, spec in data["domain_range"].items()}


def decide_direction(subj_ku: str, obj_ku: str, predicate: str,
                     table: Table) -> str:
    """'->' 正向（subj∈domain ∧ obj∈range 且不满足反向）；'<-' 反向；
    'ambiguous' 双向皆可（对称谓词）；'unconstrained' 谓词不在表内，由消费方裁决，
    勿当作 '->'；'unknown' 交匹配协议裁决，不静默定向。unknown 有两条路径：
    (1) 任一端 ku_type 解析不出类型；(2) 两端类型均可解析、但对谓词既非正向也非
    反向（谓词标签与两端类型错配）。两路同入裁决队列。"""
    if predicate not in table:
        return "unconstrained"
    s, o = ku_type(subj_ku), ku_type(obj_ku)
    if s is None or o is None:
        return "unknown"
    domain, rng = table[predicate]
    fwd = s in domain and o in rng
    rev = s in rng and o in domain
    if fwd and not rev:
        return "->"
    if rev and not fwd:
        return "<-"
    if fwd and rev:
        return "ambiguous"
    return "unknown"


def generate(yml_path: Path, out_path: Path, source: str | None = None,
             version: int | str | None = None) -> None:
    raw = yaml.safe_load(Path(yml_path).read_text(encoding="utf-8-sig"))
    table = {pred: (spec["domain"], spec["range"])
             for pred, spec in raw["domain_range"].items()}
    legal = set(PLURAL.values())
    for pred, (domain, rng) in table.items():
        illegal = (set(domain) | set(rng)) - legal
        if illegal:
            raise ValueError(f"{pred}: domain/range 含非法类型 {sorted(illegal)}，"
                             f"合法为九类单数名 {sorted(legal)}")
    data = {"source": source if source is not None else "01-domain/relation-domain-range.yml",
            "version": raw.get("version") if version is None else version,
            "domain_range": {p: {"domain": d, "range": r}
                             for p, (d, r) in sorted(table.items())},
            "predicates": sorted(table)}
    Path(out_path).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
