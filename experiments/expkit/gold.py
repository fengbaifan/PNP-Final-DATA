"""读金标目录（设计说明 4.6、4.7）：两张表、实体匹配表、页块。

金标目录里有 `entities.jsonl`（一行一个实体，也就是跨页合并后的一个簇）和 `statements.jsonl`（一行一条断言）；
评分时实体匹配往同一目录写 `entity_matches.csv`（记每个系统实体配到了哪个金标实体）。所有读金标的代码只经这里读，
不再各自读文件。页块（窗口表）也从这里读，页块内偏移换算成原书行号的方法只有这一份。

实体是跨页的簇：编号取簇里较前那个实体的编号，`pages` 列出它的提及分布在哪些页块。一个簇可以跨章，
所以按章取实体时它在哪些章有页块就出现在哪些章；断言按它所在的页块分章。
"""
from __future__ import annotations

import csv
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from experiments.expkit import inputs
from experiments.expkit.match import predicates

ENTITIES_FILE = "entities.jsonl"
STATEMENTS_FILE = "statements.jsonl"
MATCHES_FILE = "entity_matches.csv"

#: 实体匹配表的列。`chapter` 记这一条配对属于哪一章：跨章的簇在每章各有一条一对一的配对。
MATCH_COLUMNS = ("track", "system", "run_id", "chapter", "gold_id", "sys_id", "match_type", "tier", "confirmed", "reason")

ENTITY_FIELDS = ("id", "name", "type", "pages", "mentions")
MENTION_FIELDS = ("id", "segment_id", "start", "end", "text", "type")
STATEMENT_FIELDS = ("id", "segment_id", "subject", "predicate", "object", "kind", "qualifiers", "evidence", "origin")
QUALIFIER_KEYS = ("time", "role", "scope", "polarity", "modality", "attribution")

PREDICATES_CONFIG = Path(__file__).resolve().parents[1] / "configs" / "predicates.json"
#: 各评分版本的金标目录，相对数据根目录。空跑草稿（synth-draft）只取两个模型都提出的候选，不是金标，放在 drafting/ 下。
GOLD_SUBDIR_BY_VERSION = {
    "synth-draft": "drafting/synth-draft",
    "adjudicated": "gold/adjudicated",
    "pooled": "gold/pooled",
}
DATA_ROOT = "experiments/data"
DEFAULT_GOLD_BY_VERSION = {version: f"{DATA_ROOT}/{subdir}" for version, subdir in GOLD_SUBDIR_BY_VERSION.items()}

_ID_RE = re.compile(r"^(c\d+-\d+):(\w+)$")
_WINDOWS_FILE_RE = re.compile(r"^windows-ch(\d+)\.csv$")


class GoldError(ValueError):
    """金标目录的内容不合用：缺字段、编号重复、引用解析不到。说明里带文件名与编号。"""


# ---------- 页块 ----------

def page_index(page: str) -> str:
    """页块编号里章内的序号两位数字（c7-10 → 10）。"""
    return page.split("-", 1)[1]


def read_pages(windows_csv: Path, chapter: int) -> list[dict]:
    """窗口表的行，每行加 `page`（页块编号，序号就是行序）；chapter、line_start、line_end 转成整数。"""
    with open(windows_csv, encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))
    return [
        {
            "page": f"c{chapter}-{index:02d}",
            "segment_id": row["segment_id"],
            "chapter": chapter,
            "source_file": row["source_file"],
            "line_start": int(row["line_start"]),
            "line_end": int(row["line_end"]),
            "text": row["text"],
        }
        for index, row in enumerate(rows, start=1)
    ]


def page_order(page: str) -> tuple[int, int]:
    """页块的先后：章、页序（c7-10 → (7, 10)）。"""
    chapter, _, index = page[1:].partition("-")
    return (int(chapter), int(index))


def chapter_of(page: str) -> int:
    """页块所在的章。"""
    return page_order(page)[0]


def load_pages(windows_dir: Path, chapters: Sequence[int] | None = None) -> dict[str, dict]:
    """窗口表里的全部页块，键是页块编号、按先后排；`chapters` 给了就只读这几章。"""
    windows_dir = Path(windows_dir)
    found = sorted((int(_WINDOWS_FILE_RE.match(p.name).group(1)), p) for p in windows_dir.glob("windows-ch*.csv"))
    wanted = [p for chapter, p in found if chapters is None or chapter in set(chapters)]
    if not wanted:
        raise FileNotFoundError(f"{windows_dir} 里没有窗口表（windows-ch<章>.csv）")
    return {
        page["page"]: page
        for path in wanted
        for page in read_pages(path, int(_WINDOWS_FILE_RE.match(path.name).group(1)))
    }


def line_numbers(page: dict, start: int, end: int) -> tuple[int, int]:
    """页块内 `[start, end)` 这段文字在原书里的起止行号：页块首行的行号加上到该位置为止的换行数。"""
    text = page["text"]
    first = page["line_start"] + text[:start].count("\n")
    last = page["line_start"] + text[:max(start, end - 1)].count("\n")
    return (first, last)


# ---------- 金标 ----------

def load_vocabulary() -> set[str]:
    """规范谓词表里的全部代码。"""
    return set(predicates.load(PREDICATES_CONFIG))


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

    def mentions(self) -> list[dict]:
        """全部提及，摊平成一行一处，带上所属实体的编号（`entity`）。"""
        return [{"entity": e["id"], **m} for e in self.entities for m in e["mentions"]]

    def graph_edges(self) -> list[dict]:
        """成立的图谱边：`kind` 为 `relation`、原文没有否定、也不是未实现的设想。"""
        return [s for s in self.statements if is_graph_edge(s)]

    def vocab_edges(self, vocabulary: set[str]) -> list[dict]:
        """成立的图谱边里谓词在词表中的那些（三元组指标用）。"""
        return [s for s in self.graph_edges() if s["predicate"] in vocabulary]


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
    match = _ID_RE.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise GoldError(f"{where}：这条{what}的编号 {value!r} 须形如「页块:编号」（如 c7-10:e7）")
    return match.group(1), match.group(2)


def _load_entities(path: Path) -> list[dict]:
    entities, by_id, mention_ids = [], {}, set()
    for where, row in _read_jsonl(path, "实体"):
        _check_fields(row, ENTITY_FIELDS, where, "实体")
        page, _ = _id_parts(row["id"], where, "实体")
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


def load_gold(gold_dir: Path) -> Gold:
    """读一个金标目录：两张表都在、字段齐全、编号不重复、断言的主语与宾语都解析得到，否则报错点名。"""
    gold_dir = Path(gold_dir)
    if not gold_dir.is_dir():
        raise FileNotFoundError(f"金标目录不存在：{gold_dir}")
    entities = _load_entities(gold_dir / ENTITIES_FILE)
    statements = _load_statements(gold_dir / STATEMENTS_FILE, entities)
    chapters = tuple(sorted({chapter_of(p) for e in entities for p in e["pages"]}))
    return Gold(gold_dir, tuple(entities), tuple(statements), chapters, {e["id"]: e for e in entities})


# ---------- 实体匹配表 ----------

def parse_match_rows(rows: Sequence[dict]) -> list[dict]:
    """匹配表的行读成程序用的样子：`chapter` 是整数、`confirmed` 是布尔；表头与 `MATCH_COLUMNS` 不同即报错。"""
    if rows and list(rows[0]) != list(MATCH_COLUMNS):
        raise GoldError(f"实体匹配表的表头须是 {list(MATCH_COLUMNS)}，现在是 {list(rows[0])}")
    return [
        {**row, "chapter": int(row["chapter"]),
         "confirmed": str(row["confirmed"]).strip().lower() in ("true", "1")}
        for row in rows
    ]


def match_rows_for_csv(rows: Sequence[dict]) -> list[dict]:
    """匹配表的行写成 CSV 里用的样子：`chapter` 是数字、`confirmed` 是 true 或 false。"""
    return [{**row, "chapter": int(row["chapter"]), "confirmed": "true" if row["confirmed"] else "false"} for row in rows]


def load_matches(gold_dir: Path) -> list[dict]:
    """读 `entity_matches.csv`；没有这个文件返回空表。"""
    path = Path(gold_dir) / MATCHES_FILE
    return parse_match_rows(inputs.read_csv_rows(path)) if path.is_file() else []


def write_matches(gold_dir: Path, rows: Sequence[dict]) -> Path:
    """按固定的列顺序写 `entity_matches.csv`。"""
    path = Path(gold_dir) / MATCHES_FILE
    inputs.write_csv_rows(path, list(MATCH_COLUMNS), match_rows_for_csv(rows))
    return path
