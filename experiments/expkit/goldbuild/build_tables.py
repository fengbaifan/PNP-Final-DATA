"""建库（设计说明 4.6）：候选目录加审定记录，产出金标的两张表。

- `synth-draft`（空跑草稿）：不要审定记录，只取两个模型都提出的候选断言，用来空跑评测装置、不进正式评测。
- `adjudicated`（审定金标）：必须有审定记录，每一条候选断言都要有人定过。

金标的实体是跨页的簇：编号取簇代表实体的编号，`pages` 列出提及分布在哪些页块。断言的主语、宾语写簇编号。
写出 `entities.jsonl`、`statements.jsonl`、`summary.json` 与 `build-meta.json`。
"""
from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from experiments.expkit.gold import OBJECT_ID_RE, id_key, looks_like_entity_id
from experiments.expkit.goldbuild.adjudication.records import Record, load_records
from experiments.expkit.goldbuild.grounding import find_all_offsets, find_evidence_span
from experiments.expkit.goldbuild.sentences import split_sentences
from experiments.expkit.text_windows import chapter_of, load_pages, page_order

MODES = ("synth-draft", "adjudicated")
ROLES = ("annot_a", "annot_b")
STATEMENT_COUNTS = ("kept_both", "kept_single", "edited", "added", "pooled", "dropped")
ORIGIN_TAG = {"add": "added", "pooled": "pooled"}


class GoldBuildError(ValueError):
    """建不了库：候选不全、审定记录有缺或有错、引用解析不到。说明里点名页块、编号与条数。"""


@dataclass
class Mention:
    id: str
    start: int
    end: int
    text: str
    type: str | None
    proposed_by: tuple[str, ...] = ()
    dropped: bool = False


@dataclass
class Entity:
    id: str
    name: str
    type: str | None
    mentions: list[Mention] = field(default_factory=list)
    dropped: bool = False

    def live_mentions(self) -> list[Mention]:
        return [m for m in self.mentions if not m.dropped]


@dataclass
class Statement:
    id: str
    page: str
    subject: str
    predicate: str
    object: str
    kind: str
    qualifiers: dict[str, str]
    start: int
    end: int
    origins: list[str]
    proposed_by: tuple[str, ...] = ()
    decision: str | None = None        # keep / edit / drop / add
    decision_index: int = 0


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _write_jsonl(path: Path, rows: Sequence[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


class _State:
    """建库过程中的全部内容：各页块、页内实体与提及、候选断言、默认簇（并查集）、合并建议。"""

    def __init__(self, pages: dict[str, dict], rows: Sequence[dict], rejected_items: Sequence[dict]):
        self.pages = pages
        self._spans: dict[str, list[tuple[int, int]]] = {}
        self.entities: dict[str, Entity] = {}
        self.statements: list[Statement] = []
        self.rejected_items = list(rejected_items)
        self.suggestions: dict[str, set[str]] = {}
        for doc in pages.values():
            for entity in doc["entities"]:
                self.entities[entity["id"]] = Entity(
                    entity["id"], entity["name"], entity["type"],
                    [Mention(m["id"], m["start"], m["end"], m["text"], m["type"], tuple(m["proposed_by"]))
                     for m in entity["mentions"]])
            for statement in doc["statements"]:
                self.statements.append(Statement(
                    statement["id"], doc["page"], statement["subject"], statement["predicate"], statement["object"],
                    statement["kind"], dict(statement["qualifiers"]), statement["evidence"]["start"],
                    statement["evidence"]["end"], [statement["id"]], tuple(statement["proposed_by"])))
        # 并查集：初值是候选目录给出来的默认簇
        self._parent: dict[str, str] = {}
        for row in rows:
            if row["id"] in self.entities:
                self._parent[row["id"]] = row["cluster"] if row["cluster"] in self.entities else row["id"]
        for row in rows:
            if row["id"] not in self.entities:
                continue
            for other in row["merge_suggestions"]:
                if other in self.entities:
                    self.suggestions.setdefault(row["id"], set()).add(other)
                    self.suggestions.setdefault(other, set()).add(row["id"])

    def page_text(self, page: str) -> str:
        return self.pages[page]["text"]

    def segment_id(self, page: str) -> str:
        return self.pages[page]["segment_id"]

    def sentence_of(self, page: str, start: int) -> int:
        """页块里起点落在 `start` 的那一句话是第几句（从 1 起）。"""
        if page not in self._spans:
            self._spans[page] = split_sentences(self.page_text(page))
        return next(i for i, (begin, end) in enumerate(self._spans[page], start=1) if begin <= start < end)

    def find(self, entity_id: str) -> str:
        """这个实体所在簇的根。"""
        while self._parent.get(entity_id, entity_id) != entity_id:
            entity_id = self._parent[entity_id]
        return entity_id

    def union(self, moved: str, kept: str) -> None:
        """把 `moved` 所在的簇并入 `kept` 所在的簇。"""
        self._parent[self.find(moved)] = self.find(kept)

    def detach(self, entity_id: str) -> None:
        """让这个实体离开当前的簇、自成一簇。"""
        self._parent[entity_id] = entity_id

    def declare(self, entity_id: str) -> None:
        """登记一个新补录的实体：它自成一簇。"""
        self._parent[entity_id] = entity_id

    def members(self, root: str) -> list[Entity]:
        return sorted((e for e in self.entities.values() if self.find(e.id) == root), key=lambda e: id_key(e.id))

    def representative(self, root: str) -> Entity | None:
        """簇的代表实体：根还在就用根；根已被删或不在这次建的页块里，取排在最前的其余成员。"""
        root_entity = self.entities.get(root)
        if root_entity is not None and not root_entity.dropped:
            return root_entity
        return next((e for e in self.members(root) if not e.dropped), None)

    def cluster_id(self, entity_id: str) -> str | None:
        """一个实体最终归到的簇编号；这个簇已经没有成员时返回 None。"""
        rep = self.representative(self.find(entity_id))
        return rep.id if rep is not None else None

    def used_ids(self) -> set[str]:
        """已经占用的全部编号（断言、实体、提及）。"""
        return ({s.id for s in self.statements} | set(self.entities)
                | {m.id for e in self.entities.values() for m in e.mentions})

    def mention(self, mention_id: str) -> tuple[Mention, Entity]:
        """按编号找一处提及，连同它现在所属的实体。"""
        for entity in self.entities.values():
            for mention in entity.mentions:
                if mention.id == mention_id:
                    return mention, entity
        raise KeyError(mention_id)


def _load_state(candidates_dir: Path, windows_dir: Path | None, pages: Sequence[str] | None) -> _State:
    candidates_dir = Path(candidates_dir)
    if not candidates_dir.is_dir():
        raise GoldBuildError(f"候选目录不存在：{candidates_dir}")
    for name in ("entities.jsonl", "manifest.json"):        # 缺了清单，跨页的簇与合并建议会无声地丢掉，所以不按「没有」处理
        if not (candidates_dir / name).is_file():
            raise GoldBuildError(f"候选目录不全，缺 {candidates_dir / name}")
    manifest = json.loads((candidates_dir / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("failed"):
        pending = sorted({f["page"] for f in manifest["failed"]}, key=page_order)
        raise GoldBuildError("这些页块的候选没有生成，先把没通过的步骤重跑：" + "、".join(pending))
    docs: dict[str, dict] = {}
    for path in sorted(candidates_dir.glob("ch*/*.json")):
        doc = json.loads(path.read_text(encoding="utf-8"))
        docs[doc["page"]] = doc
    if windows_dir is not None:
        # 核对候选覆盖了窗口表：没指定页块时看窗口表里的全部页块（整章没跑也要点名），指定了就只看这几页所在的章
        chapters = None if pages is None else sorted({chapter_of(p) for p in pages})
        missing = [p for p in load_pages(windows_dir, chapters) if p not in docs and (pages is None or p in pages)]
        if missing:
            raise GoldBuildError("这些页块在窗口表里有、候选目录里没有：" + "、".join(sorted(missing, key=page_order)))
    if pages is not None:
        absent = [p for p in pages if p not in docs]
        if absent:
            raise GoldBuildError("这些页块在候选目录里没有：" + "、".join(sorted(absent, key=page_order)))
        docs = {p: doc for p, doc in docs.items() if p in pages}
    if not docs:
        raise GoldBuildError(f"候选目录里一个页块都没有：{candidates_dir}")
    rows = _read_jsonl(candidates_dir / "entities.jsonl")
    return _State(docs, rows, manifest.get("rejected_items", []))


def _dry_run(state: _State, roles: Sequence[str]) -> dict:
    """空跑草稿：只取两个模型都提出的候选断言与它们的实体。"""
    wanted = set(roles)
    kept = [s for s in state.statements if wanted <= set(s.proposed_by)]
    for statement in state.statements:
        statement.decision = "keep" if statement in kept else "drop"
    shared = {e.id for e in state.entities.values() if any(wanted <= set(m.proposed_by) for m in e.mentions)}
    shared_clusters = {state.find(x) for x in shared}
    # 被保留的断言引用到的实体也留（属性断言只有主语是实体），否则这些断言的端点会悬空
    referenced = {x for s in kept for x in ((s.subject, s.object) if s.kind == "relation" else (s.subject,))}
    keep = shared_clusters | {state.find(x) for x in referenced if x in state.entities}
    for entity in state.entities.values():
        if state.find(entity.id) not in keep:
            entity.dropped = True
        elif entity.id in referenced and entity.id not in shared:
            pass            # 被保留断言引用到、自己没有双模型提及的实体：全部候选提及都留，保住名称与页块归属
        elif state.find(entity.id) in shared_clusters:
            for mention in entity.mentions:                 # 有两个模型都提出的提及时，只留这些提及
                mention.dropped = not wanted <= set(mention.proposed_by)
    for entity in state.entities.values():                  # 类型留空的实体临时取首处提及的类型
        if entity.type is None and entity.mentions:
            entity.type = entity.mentions[0].type
    return {name: 0 for name in STATEMENT_COUNTS} | {"kept_both": len(kept)}


# ---------- 审定模式 ----------

def _fail(record, message: str) -> GoldBuildError:
    where = f"{record.where}：" if record.where else ""
    return GoldBuildError(f"{where}{message}")


def _entity(state: _State, record: Record, entity_id: str) -> Entity:
    entity = state.entities.get(entity_id)
    if entity is None:
        if entity_id.split(":")[0] not in state.pages:
            raise _fail(record, f"实体 {entity_id} 所在的页块不在这次建的范围内")
        raise _fail(record, f"没有编号为 {entity_id} 的实体")
    return entity


def _check_new_id(state: _State, record: Record, prefix: str) -> None:
    """补录的对象编号须是 `{页块}:{前缀}{数字}`，页块在这次建的范围内，编号还没用过。"""
    match = OBJECT_ID_RE.fullmatch(record.object)
    if not match or (match.group(2) or "") != prefix or match.group(1) not in state.pages:
        raise _fail(record, f"补录的对象编号须形如「页块:{prefix}数字」、页块在这次建的范围内，现在是 {record.object}")
    if record.object in state.used_ids():
        raise _fail(record, f"编号 {record.object} 已经用过")


def _locate(state: _State, record: Record, page: str, quote: str, context: str | None, what: str) -> tuple[int, int]:
    """在页块正文里给一段引文定位：恰好一处才算；出现多处时须用 `context`（一段包含它的原文，恰好命中一处）指明。"""
    text = state.page_text(page)
    hits = find_all_offsets(text, quote)
    if context:
        places = find_all_offsets(text, context)
        if len(places) != 1:
            raise _fail(record, f"{what}的上下文在 {page} 的正文里命中 {len(places)} 处，须恰好命中一处")
        start, end = places[0]
        hits = [(s, e) for s, e in hits if start <= s and e <= end]
    if not hits:
        raise _fail(record, f"{what}「{quote}」在 {page} 的正文里找不到")
    if len(hits) > 1:
        raise _fail(record, f"{what}「{quote}」在 {page} 的正文里有 {len(hits)} 处，请在 context 里给一段包含它的原文上下文，指明是哪一处")
    return hits[0]


def _ground_evidence(state: _State, record: Record, page: str, quote: str, context: str | None) -> tuple[int, int]:
    """断言的证据引文定位：不给 `context` 时须在页内恰好一处，出现多处就要用 `context` 指明是哪一处。

    逐字找不到时容许省略号之类的摘引差异（人手写的补录与改写），对得上就用对得上的那一处。
    """
    if context:
        return _locate(state, record, page, quote, context, "证据引文")
    hits = find_all_offsets(state.page_text(page), quote)
    if len(hits) > 1:
        raise _fail(record, f"{record.object} 的证据引文「{quote}」在 {page} 的正文里有 {len(hits)} 处，"
                            "请在 context 里给一段包含它的原文上下文，指明是哪一处")
    if len(hits) == 1:
        return hits[0]
    span = find_evidence_span(state.page_text(page), quote)
    if span is None:
        raise _fail(record, f"{record.object} 的证据引文「{quote}」在 {page} 的正文里找不到")
    return span


def _check_endpoints(state: _State, record: Record, subject: str, object_: str, kind: str) -> None:
    if subject not in state.entities:
        raise _fail(record, f"断言的主语 {subject} 不是已知的实体编号")
    if kind == "relation":
        if object_ not in state.entities:
            raise _fail(record, f"断言的宾语 {object_} 不是已知的实体编号")
        if subject == object_:
            raise _fail(record, f"断言的主语和宾语是同一个实体（{subject}）")
    elif not object_.strip() or looks_like_entity_id(object_):
        raise _fail(record, "属性断言的宾语是属性值的原文，不能像实体编号")


def _add_entity(state: _State, record: Record, reserved: set[str]) -> None:
    _check_new_id(state, record, "ne")
    page = record.object.split(":")[0]
    entity = Entity(record.object, record.entity.name, record.entity.type)
    for quote in record.entity.mentions:
        start, end = _locate(state, record, page, quote.text, quote.context, "提及")
        number = 1
        while f"{page}:nm{number}" in state.used_ids() | reserved:
            number += 1
        entity.mentions.append(Mention(f"{page}:nm{number}", start, end, state.page_text(page)[start:end], record.entity.type))
    state.entities[entity.id] = entity
    state.declare(entity.id)


def _add_mention(state: _State, record: Record) -> None:
    _check_new_id(state, record, "nm")
    owner = _entity(state, record, record.mention.entity)
    if owner.dropped:
        raise _fail(record, f"实体 {owner.id} 已经被删除，不能再给它补提及")
    page = record.object.split(":")[0]
    start, end = _locate(state, record, page, record.mention.text, record.mention.context, "提及")
    owner.mentions.append(Mention(record.object, start, end, state.page_text(page)[start:end], owner.type))


def _add_statement(state: _State, record: Record) -> None:
    _check_new_id(state, record, "n")
    content = record.statement
    _check_endpoints(state, record, content.subject, content.object, content.kind)
    page = record.object.split(":")[0]
    start, end = _ground_evidence(state, record, page, content.evidence, content.context)
    state.statements = [s for s in state.statements if s.id != record.object]        # 重新补录同一个编号：以最后一条为准
    state.statements.append(Statement(
        record.object, page, content.subject, content.predicate, content.object, content.kind,
        content.qualifiers.given(), start, end, [ORIGIN_TAG["add"]], (), "add", record.index))


def _apply_edit(state: _State, record: Record, statement: Statement) -> None:
    change = record.set
    if change.subject is not None:
        statement.subject = change.subject
    if change.predicate is not None:
        statement.predicate = change.predicate
    if change.object is not None:
        statement.object = change.object
    if change.kind is not None:
        statement.kind = change.kind
    if change.qualifiers is not None:
        statement.qualifiers = change.qualifiers.given()
    _check_endpoints(state, record, statement.subject, statement.object, statement.kind)
    if change.evidence is not None:
        statement.start, statement.end = _ground_evidence(
            state, record, statement.page, change.evidence, change.context)


def _counts(by_page: dict[str, int], unit: str) -> str:
    return "、".join(f"{page} {by_page[page]} {unit}" for page in sorted(by_page, key=page_order))


def _adjudicated(state: _State, records: Sequence[Record], roles: Sequence[str]) -> tuple[dict, int]:
    """审定金标：把审定记录应用到候选上，检查没有遗漏，返回（断言的计数，并入的次数）。"""
    records = [r for r in records if r.object.split(":")[0] in state.pages]      # 只建几页时，别页的记录用不上
    merges = 0
    decided: set[frozenset[str]] = set()

    # 1 实体：先补录；「不是同一对象」逐对记下；名称、类型、归簇分别取最后一条。
    reserved = {r.object for r in records if r.action == "add"}           # 补录记录里写明的编号，别的补录不要占用
    for record in records:
        if record.action == "add" and record.entity is not None:
            _add_entity(state, record, reserved)
    for record in records:
        if record.action == "keep_apart":
            if record.from_entity.split(":")[0] not in state.pages:
                continue                           # 对方在这次没建的页块上：这一对不在范围内
            _entity(state, record, record.object)
            _entity(state, record, record.from_entity)
            decided.add(frozenset((record.object, record.from_entity)))
    # 同一人同一时刻导出的实体决定可同时改名、定型、拆分再归簇。
    # 跨次校订仍以最后一次为准；删除覆盖此前动作，后续重新裁决仍可撤销删除。
    changes: dict[str, dict[str, Record]] = defaultdict(dict)
    for r in records:
        if r.object_kind != "entity" or r.action not in ("merge", "detach", "set_type", "rename", "drop"):
            continue
        fields = changes[r.object]
        previous = next(iter(fields.values()), None)
        if r.action == "drop" or "drop" in fields or (
            previous is not None and (previous.by, previous.at) != (r.by, r.at)
        ):
            fields.clear()
        if r.action == "detach":
            fields.pop("merge", None)
        fields[r.action] = r
    decisions = (r for fields in changes.values() for r in fields.values())
    for record in sorted(decisions, key=lambda r: r.index):
        entity = _entity(state, record, record.object)
        if record.action == "merge":
            state.union(entity.id, _entity(state, record, record.into).id)
            merges += 1
        elif record.action == "detach":
            root = state.find(entity.id)
            if root == entity.id and len(state.members(root)) > 1:
                raise _fail(record, f"{entity.id} 是它所在簇的代表（簇的编号就是它），要拆开请对另一个成员用 detach")
            state.detach(entity.id)
        elif record.action == "set_type":
            entity.type = record.type
        elif record.action == "rename":
            entity.name = record.name
        else:
            entity.dropped = True

    # 2 提及：迁走或删掉记下序号，后面要查哪些断言因此需要重新决定
    moves: list[tuple[int, int, str, int]] = []            # 起点、终点、迁走或删掉之前所属的实体、记录序号
    final = {r.object: r for r in records if r.object_kind == "mention" and r.action in ("move", "drop")}
    for record in sorted(final.values(), key=lambda r: r.index):
        try:
            mention, owner = state.mention(record.object)
        except KeyError:
            raise _fail(record, f"没有编号为 {record.object} 的提及") from None
        if record.action == "move":
            target = _entity(state, record, record.to)
            owner.mentions.remove(mention)
            target.mentions.append(mention)
        else:
            mention.dropped = True
        moves.append((mention.start, mention.end, owner.id, record.index))
    for record in records:
        if record.action == "add" and record.mention is not None:
            _add_mention(state, record)
    # 一处提及算不算数，只看它自己的最终决定是不是 drop、它最终所在的实体有没有被删：
    # 所以实体被删之后名下提及的作废放在迁走之后，按最终的归属统一处理，不在第 1 步里跟着删除动作一起标
    for entity in state.entities.values():
        if entity.dropped:
            for mention in entity.mentions:
                mention.dropped = True

    # 3 断言：补录的先建起来，再应用每条断言最终的那一条决定
    candidate_ids = {s.id for s in state.statements}
    final = {}
    for record in records:
        if record.object_kind != "statement":
            continue
        if record.action == "add":
            if record.object in candidate_ids:
                raise _fail(record, f"{record.object} 已经是候选断言的编号；补录的新断言请用「页块:n数字」")
            _add_statement(state, record)
        else:
            final[record.object] = record
    known = {s.id for s in state.statements}
    for object_id in final:
        if object_id not in known:
            raise _fail(final[object_id], f"没有编号为 {object_id} 的候选断言或补录断言")
    for statement in state.statements:
        record = final.get(statement.id)
        if record is None:
            continue                                   # 候选断言走到这里就是还没有决定
        if record.action == "edit":
            _apply_edit(state, record, statement)
        statement.decision = record.action
        statement.decision_index = record.index

    # 4 完整性检查：问题攒在一起报，按页块计数
    problems: list[str] = []
    pending = Counter(s.page for s in state.statements if s.decision is None)
    if pending:
        problems.append("候选断言还没有决定：" + _counts(pending, "条"))
    pending_pairs: Counter = Counter()
    for first, others in state.suggestions.items():
        for second in others:
            if id_key(first) >= id_key(second):
                continue                               # 一对只看一次
            if chapter_of(first.split(":")[0]) != chapter_of(second.split(":")[0]):
                continue                               # 跨章的建议不作要求
            a, b = state.entities[first], state.entities[second]
            if a.dropped or b.dropped or state.find(a.id) == state.find(b.id) or frozenset((a.id, b.id)) in decided:
                continue
            pending_pairs[first.split(":")[0]] += 1
    if pending_pairs:
        problems.append("同章的合并建议还没有回答（并入或明确不是同一对象）：" + _counts(pending_pairs, "对"))
    untyped: dict[str, list[str]] = defaultdict(list)
    for root in {state.find(e.id) for e in state.entities.values()}:
        rep = state.representative(root)
        if rep is not None and rep.type is None:
            untyped[rep.id.split(":")[0]].append(rep.id)
    if untyped:
        problems.append("实体的类型还空着（须定型、删除或并入有类型的实体）：" + _counts({p: len(ids) for p, ids in untyped.items()}, "个")
                        + "（" + "、".join(x for ids in untyped.values() for x in sorted(ids, key=id_key)) + "）")
    dangling: dict[str, list[str]] = defaultdict(list)
    for statement in state.statements:
        if statement.decision in (None, "drop"):
            continue
        endpoints = (statement.subject, statement.object) if statement.kind == "relation" else (statement.subject,)
        for entity_id in endpoints:
            entity = state.entities[entity_id]
            if entity.dropped or not entity.live_mentions():
                dangling[entity_id].append(statement.id)
    if dangling:
        problems.append("这些断言的主语或宾语所指的实体已经被删掉、或者一处提及都不剩了："
                        + "；".join(f"{'、'.join(ids)} 指向 {entity_id}" for entity_id, ids in sorted(dangling.items(), key=lambda kv: id_key(kv[0]))))
    stale = []
    for statement in state.statements:
        if statement.decision not in ("keep", "edit"):
            continue
        endpoints = {statement.subject, statement.object} if statement.kind == "relation" else {statement.subject}
        if any(statement.decision_index < index and statement.start < end and start < statement.end and owner in endpoints
               for start, end, owner, index in moves):
            stale.append(statement.id)
    if stale:
        problems.append("提及被迁走或删掉之后，这些断言还没有重新决定：" + "、".join(sorted(stale, key=id_key)))
    loops = [s.id for s in state.statements
             if s.decision in ("keep", "edit", "add") and s.kind == "relation" and state.find(s.subject) == state.find(s.object)]
    if loops:
        problems.append("并入之后主语和宾语成了同一个实体的断言，请删除或改写：" + "、".join(sorted(loops, key=id_key)))
    if problems:
        raise GoldBuildError("审定记录还不全，建不了审定金标：\n" + "\n".join(f"- {problem}" for problem in problems))

    counts = {name: 0 for name in STATEMENT_COUNTS}
    for statement in state.statements:
        if statement.decision == "keep":
            counts["kept_both" if set(roles) <= set(statement.proposed_by) else "kept_single"] += 1
        elif statement.decision in ("edit", "add", "drop"):
            counts[{"edit": "edited", "add": "added", "drop": "dropped"}[statement.decision]] += 1
    return counts, merges


def _entity_rows(state: _State) -> list[dict]:
    rows = []
    for root in sorted({state.find(e.id) for e in state.entities.values()}, key=lambda r: id_key(r)):
        rep = state.representative(root)
        if rep is None:
            continue
        mentions = [
            {"id": m.id, "segment_id": state.segment_id(m.id.split(":")[0]), "start": m.start, "end": m.end,
             "text": m.text, "type": m.type}
            for entity in state.members(root) for m in entity.live_mentions()
        ]
        mentions.sort(key=lambda m: (page_order(m["id"].split(":")[0]), m["start"], m["end"], id_key(m["id"])))
        if not mentions:
            continue
        rows.append({
            "id": rep.id, "name": rep.name, "type": rep.type,
            "pages": sorted({m["id"].split(":")[0] for m in mentions}, key=page_order),
            "mentions": mentions,
        })
    return rows


def _merged_origins(group: Sequence[dict]) -> list[str]:
    """并成一条之后的来历：候选编号按先后排在前面，人工补录与池化的标记排在后面。"""
    origins = {origin for row in group for origin in row["origin"]}
    return (sorted((o for o in origins if o not in ORIGIN_TAG.values()), key=id_key)
            + sorted(o for o in origins if o in ORIGIN_TAG.values()))


def _statement_rows(state: _State) -> list[dict]:
    """保留下来的断言。并入实体或改写之后，同一句里主语、谓词、宾语、限定都相同的断言并成一条，`origin` 记全部来源。"""
    groups: dict[tuple, list[dict]] = {}
    for statement in state.statements:
        if statement.decision not in ("keep", "edit", "add"):
            continue
        subject = state.cluster_id(statement.subject)
        object_ = state.cluster_id(statement.object) if statement.kind == "relation" else statement.object
        row = {
            "id": statement.id, "segment_id": state.segment_id(statement.page),
            "subject": subject, "predicate": statement.predicate, "object": object_,
            "kind": statement.kind, "qualifiers": statement.qualifiers,
            "evidence": {"start": statement.start, "end": statement.end,
                         "quote": state.page_text(statement.page)[statement.start:statement.end]},
            "origin": list(statement.origins),
        }
        key = (statement.page, state.sentence_of(statement.page, statement.start), subject, statement.predicate,
               object_, statement.kind, json.dumps(statement.qualifiers, ensure_ascii=False, sort_keys=True))
        groups.setdefault(key, []).append(row)
    rows = []
    for group in groups.values():
        group.sort(key=lambda r: id_key(r["id"]))            # 留下的那条取编号较前的候选
        group[0]["origin"] = _merged_origins(group)
        rows.append(group[0])
    return sorted(rows, key=lambda r: (page_order(r["id"].split(":")[0]), r["evidence"]["start"], r["evidence"]["end"], id_key(r["id"])))


def build_gold(
    candidates_dir: Path,
    out_dir: Path,
    *,
    mode: str,
    windows_dir: Path | None = None,
    record_dir: Path | None = None,
    roles: Sequence[str] = ROLES,
    pages: Sequence[str] | None = None,
) -> dict:
    """把候选目录（加审定记录）建成金标的两张表，写进 `out_dir`，返回 `summary.json` 的内容。"""
    if mode not in MODES:
        raise GoldBuildError(f"mode 须是 {MODES} 之一，现在是 {mode!r}")
    out_dir = Path(out_dir)
    if mode == "synth-draft" and any(part.lower() == "gold" for part in out_dir.resolve().parts):
        raise GoldBuildError(f"空跑草稿不是金标，不能写进 {out_dir}（路径里不能有 gold 这一段）")
    state = _load_state(candidates_dir, windows_dir, pages)
    if mode == "synth-draft":
        counts, merges = _dry_run(state, roles), 0
    else:
        counts, merges = _adjudicated(state, load_records(record_dir) if record_dir is not None else [], roles)
    entity_rows, statement_rows = _entity_rows(state), _statement_rows(state)
    summary = {
        "mode": mode, "pages": len(state.pages), "entities": len(entity_rows),
        "statements": {name: counts.get(name, 0) for name in STATEMENT_COUNTS},
        "merges": merges, "rejected_items": len(state.rejected_items),
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_jsonl(out_dir / "entities.jsonl", entity_rows)
    _write_jsonl(out_dir / "statements.jsonl", statement_rows)
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (out_dir / "build-meta.json").write_text(json.dumps({
        "mode": mode, "candidates": str(candidates_dir), "records": None if record_dir is None else str(record_dir),
        "windows": None if windows_dir is None else str(windows_dir), "built_at": datetime.now().isoformat(timespec="seconds"),
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return summary
