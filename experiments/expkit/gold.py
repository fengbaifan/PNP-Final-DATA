"""金标两表的契约与只读加载入口（设计说明 4.6、4.7）。

金标目录里有 `entities.jsonl`（一行一个实体，也就是跨页合并后的一个簇）和 `statements.jsonl`（一行一条断言）。
所有读金标的代码只经这里读，不再各自读文件；窗口页块读写与原书行号换算在 `expkit.text_windows`，
实体匹配表 `entity_matches.csv` 的读写与筛选在 `expkit.match.match_table`。

实体是跨页的簇：编号取簇里较前那个实体的编号，`pages` 列出它的提及分布在哪些页块。一个簇可以跨章，
所以按章取实体时它在哪些章有页块就出现在哪些章；断言按它所在的页块分章。
"""
from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from experiments.expkit.text_windows import chapter_of, page_order

ENTITIES_FILE = "entities.jsonl"
STATEMENTS_FILE = "statements.jsonl"

ENTITY_FIELDS = ("id", "name", "type", "pages", "mentions")
MENTION_FIELDS = ("id", "segment_id", "start", "end", "text", "type")
STATEMENT_FIELDS = ("id", "segment_id", "subject", "predicate", "object", "kind", "qualifiers", "evidence", "origin")

#: 限定只有这六个键。前三个是范围上的限定，后三个是认识上的限定。
QUALIFIER_KEYS = ("time", "role", "scope", "polarity", "modality", "attribution")
#: 等于「没写」的取值：没写 polarity 就是肯定，没写 modality 就是作者直陈。
QUALIFIER_DEFAULTS = {"polarity": "affirmed", "modality": "stated"}

PREDICATES_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "predicates.json"
#: 各评分版本的金标目录，相对数据根目录。空跑草稿（synth-draft）只取两个模型都提出的候选，不是金标，放在 drafting/ 下。
GOLD_SUBDIR_BY_VERSION = {
    "synth-draft": "drafting/synth-draft",
    "adjudicated": "gold/adjudicated",
    "pooled": "gold/pooled",
}
DATA_ROOT = "experiments/data"
DEFAULT_GOLD_BY_VERSION = {version: f"{DATA_ROOT}/{subdir}" for version, subdir in GOLD_SUBDIR_BY_VERSION.items()}

#: 完整对象编号：`{页块}:{前缀}{数字}`（断言无前缀 / n / p，实体 e / ne / pe，提及 m / nm）。
OBJECT_ID_RE = re.compile(r"^(c\d+-\d+):(ne|pe|nm|n|p|e|m)?(\d+)$")
#: 页内短实体编号（抽断言模型输出及属性宾语误写检查用，如 e18、E3）。
LOCAL_ENTITY_ID_RE = re.compile(r"^e\d+$", re.IGNORECASE)
_KIND_BY_PREFIX = {
    "": "statement", "n": "statement", "p": "statement",
    "e": "entity", "ne": "entity", "pe": "entity",
    "m": "mention", "nm": "mention",
}
_RANK_BY_PREFIX = {
    "e": 0, "": 0, "m": 0,
    "ne": 1, "n": 1, "nm": 1,
    "pe": 2, "p": 2,
}


class GoldError(ValueError):
    """金标目录的内容不合用：缺字段、编号重复、引用解析不到。说明里带文件名与编号。"""


# ---------- 编号契约与断言判据 ----------

def kind_of(object_id: str) -> str:
    """对象编号说明它是什么：statement、entity 或 mention。"""
    match = OBJECT_ID_RE.fullmatch(object_id) if isinstance(object_id, str) else None
    if not match:
        raise ValueError(f"对象编号 {object_id!r} 须形如「页块:编号」（如 c7-10:e7、c7-10:010）")
    return _KIND_BY_PREFIX[match.group(2) or ""]


def id_key(object_id: str) -> tuple:
    """编号的先后：页块、种类（候选在前，人工补录、池化在后）、数字。"""
    match = OBJECT_ID_RE.fullmatch(object_id) if isinstance(object_id, str) else None
    if not match:
        raise ValueError(f"对象编号 {object_id!r} 须形如「页块:编号」（如 c7-10:e7、c7-10:010）")
    page, prefix, number = match.groups()
    return (page_order(page), _RANK_BY_PREFIX[prefix or ""], int(number))


def looks_like_entity_id(value: str) -> bool:
    """一个字符串长得像页内实体编号（如 e18、E3）。"""
    return bool(LOCAL_ENTITY_ID_RE.fullmatch(value))


def is_graph_edge(statement: dict) -> bool:
    """成立的图谱边：两个实体之间的关系，原文没有否定，也不是未实现的设想。"""
    if statement["kind"] != "relation":
        return False
    qualifiers = statement["qualifiers"]
    return qualifiers.get("polarity") != "negated" and qualifiers.get("modality") != "hypothetical"


def plain_modality(value: object) -> str:
    """情态限定去掉首尾空白、统一小写；没写的当作直陈（stated）。"""
    return str(value or "").strip().lower() or "stated"


def is_marked_epistemic(statement: dict) -> bool:
    """这条断言带认识论标记：原文否定了它、它不是作者直陈（存疑、设想、转述），或交待了转述的出处。"""
    qualifiers = statement.get("qualifiers") or {}
    return (
        qualifiers.get("polarity", "affirmed") != "affirmed"
        or plain_modality(qualifiers.get("modality")) != "stated"
        or bool(str(qualifiers.get("attribution") or "").strip())
    )


# ---------- 金标只读加载 ----------

@dataclass(frozen=True)
class Gold:
    """一个金标目录读进来的内容。"""
    directory: Path
    entities: tuple[dict, ...]
    statements: tuple[dict, ...]
    chapters: tuple[int, ...]
    _by_id: dict[str, dict] = field(default_factory=dict, repr=False, compare=False)

    def entity(self, entity_id: str) -> dict:
        """按编号取实体；没有就报错。"""
        try:
            return self._by_id[entity_id]
        except KeyError:
            raise GoldError(f"{self.directory} 的金标里没有实体 {entity_id}") from None

    def has_entity(self, entity_id: str) -> bool:
        return entity_id in self._by_id

    def pages(self) -> tuple[str, ...]:
        """金标覆盖的页块，按先后。"""
        return tuple(sorted({p for e in self.entities for p in e["pages"]}, key=page_order))

    def entities_in(self, chapter: int) -> list[dict]:
        """在这一章有页块的实体。"""
        return [e for e in self.entities if any(chapter_of(p) == chapter for p in e["pages"])]

    def statements_in(self, chapter: int) -> list[dict]:
        """所在页块属于这一章的断言。"""
        return [s for s in self.statements if chapter_of(s["id"].split(":")[0]) == chapter]

    def graph_edges(self) -> list[dict]:
        """成立的图谱边：`kind` 为 `relation`、原文没有否定、也不是未实现的设想。"""
        return [s for s in self.statements if is_graph_edge(s)]


def _read_jsonl(path: Path, what: str) -> list[tuple[str, dict]]:
    if not path.is_file():
        raise FileNotFoundError(f"缺金标文件：{path}")
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise GoldError(f"{path.name} 第 {number} 行不是合法的 JSON：{exc}") from None
        if not isinstance(obj, dict):
            raise GoldError(f"{path.name} 第 {number} 行不是一个对象")
        rows.append((f"{path.name}:{number}", obj))
    return rows


def _check_fields(obj: dict, fields: Sequence[str], where: str, what: str) -> None:
    missing = [name for name in fields if name not in obj]
    if missing:
        raise GoldError(f"{where}：这条{what}缺字段 {missing}")


def _id_parts(value, where: str, what: str) -> tuple[str, str]:
    match = OBJECT_ID_RE.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise GoldError(f"{where}：这条{what}的编号 {value!r} 须形如「页块:编号」（如 c7-10:e7）")
    return match.group(1), f"{match.group(2) or ''}{match.group(3)}"


def _load_entities(path: Path) -> list[dict]:
    entities, by_id, mention_ids = [], {}, set()
    for where, row in _read_jsonl(path, "实体"):
        _check_fields(row, ENTITY_FIELDS, where, "实体")
        _id_parts(row["id"], where, "实体")
        if row["id"] in by_id:
            raise GoldError(f"{where}：实体编号 {row['id']} 重复")
        if not isinstance(row["pages"], list) or not row["pages"]:
            raise GoldError(f"{where}：实体 {row['id']} 的 pages 须是非空的页块编号列表")
        mentions = []
        for mention in row["mentions"]:
            _check_fields(mention, MENTION_FIELDS, where, "提及")
            mention_page, _ = _id_parts(mention["id"], where, "提及")
            if mention["id"] in mention_ids:
                raise GoldError(f"{where}：提及编号 {mention['id']} 重复")
            mention_ids.add(mention["id"])
            if not isinstance(mention["start"], int) or not isinstance(mention["end"], int) or mention["type"] is None:
                raise GoldError(f"{where}：提及 {mention['id']} 的 start、end 须是整数，type 不能是空")
            mentions.append(mention_page)
        pages = sorted(set(mentions), key=page_order)
        if pages != list(row["pages"]):
            raise GoldError(f"{where}：实体 {row['id']} 的 pages {row['pages']} 与它的提及所在的页块 {pages} 不一致")
        by_id[row["id"]] = row
        entities.append(row)
    if not entities:
        raise GoldError(f"{path.name} 里一个实体都没有")
    return entities


def _load_statements(path: Path, entities: Sequence[dict]) -> list[dict]:
    known = {e["id"] for e in entities}
    statements, seen = [], set()
    for where, row in _read_jsonl(path, "断言"):
        _check_fields(row, STATEMENT_FIELDS, where, "断言")
        _id_parts(row["id"], where, "断言")
        if row["id"] in seen:
            raise GoldError(f"{where}：断言编号 {row['id']} 重复")
        seen.add(row["id"])
        if row["subject"] not in known:
            raise GoldError(f"{where}：断言 {row['id']} 的主语 {row['subject']!r} 不是金标里的实体编号")
        if row["kind"] == "relation":
            if row["object"] not in known:
                raise GoldError(f"{where}：断言 {row['id']} 的宾语 {row['object']!r} 不是金标里的实体编号")
            if row["object"] == row["subject"]:
                raise GoldError(f"{where}：断言 {row['id']} 的主语和宾语是同一个实体（{row['subject']}）")
        elif row["kind"] == "attribute":
            if not isinstance(row["object"], str) or not row["object"].strip():
                raise GoldError(f"{where}：断言 {row['id']} 是属性断言，属性值不能是空的")
        else:
            raise GoldError(f"{where}：断言 {row['id']} 的 kind 须是 relation 或 attribute")
        if not isinstance(row["qualifiers"], dict) or set(row["qualifiers"]) - set(QUALIFIER_KEYS):
            raise GoldError(f"{where}：断言 {row['id']} 的 qualifiers 须是只含六个限定键的对象")
        evidence = row["evidence"]
        if (not isinstance(evidence, dict) or not isinstance(evidence.get("quote"), str)
                or not isinstance(evidence.get("start"), int) or not isinstance(evidence.get("end"), int)):
            raise GoldError(f"{where}：断言 {row['id']} 的 evidence 须有 start、end（整数）与 quote")
        if not isinstance(row["origin"], list) or not row["origin"] or not all(isinstance(x, str) for x in row["origin"]):
            raise GoldError(f"{where}：断言 {row['id']} 的 origin 须是不空的字符串列表（候选编号、added 或 pooled）")
        statements.append(row)
    return statements


def load_gold(gold_dir: Path | str) -> Gold:
    """读一个金标目录：两张表都在、字段齐全、编号不重复、断言的主语与宾语都解析得到且不是同一个实体，否则报错点名。"""
    gold_dir = Path(gold_dir)
    if not gold_dir.is_dir():
        raise FileNotFoundError(f"金标目录不存在：{gold_dir}")
    entities = _load_entities(gold_dir / ENTITIES_FILE)
    statements = _load_statements(gold_dir / STATEMENTS_FILE, entities)
    chapters = tuple(sorted({chapter_of(p) for e in entities for p in e["pages"]}))
    return Gold(gold_dir, tuple(entities), tuple(statements), chapters, {e["id"]: e for e in entities})
