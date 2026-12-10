"""赛后单盲池化补漏（设计说明 4.6「赛后池化」；TREC / KBP Post-run Blinded Pooling）。

在审定金标 `gold/adjudicated` 冻结、各系统初次评分之后，从各参评系统在窗口子图里给出、而金标没有覆盖的系统实体对里
各抽样至多 K 条，**剥离系统名称与内部编号**，合并去重、随机打乱成匿名编号 `P0001…` 写成 `blind_pool_sheet.csv`
（对应关系封存在 `pool_key_secret.json`）。审定人只凭原文与匿名命题单盲裁决 `accept / reject`，
`apply_blind_pool` 再把采纳的写回金标，生成完整的 `gold/pooled`，并统计各系统因此被挽回的正例。

- 金标是一份审定过的目录：实体是跨页的簇，可以跨章，所以覆盖判定与补配对都逐章做，每一章取这一章的已确认配对。
- 审定表不读参评系统自带的边描述（只有本系统带它，会暴露身份），改由程序给每一项预填证据：按主宾的名称与别名
  在页块原文里找两者同句出现的那一句，填 `evidence_page` 与 `evidence_quote`，审定人在同一盲态下核对或修改。
- 采纳的每一项都必须有能定位的证据：`evidence_page` 是窗口表里的页块，`evidence_quote` 是该页块正文的逐字子串，
  而且在页内只出现一处（出现多处就分不清指哪一处，要把引文写长）；定位不到就不能采纳。
  采纳的断言记页块、证据的起止与引文，`origin` 记 `pooled`，编号 `{页块}:p{n}`。
- 端点：贡献方那一轮里这个系统实体在这一章配到了哪个金标实体，就沿用它（几个贡献方配到了不同的金标实体就报错）；
  没配到的按归一化名称找同名的金标实体，先在这一章里找（同名的有多个时取证据引文里有它提及的那个，分不清就报错）；
  这一章没有、别的章有：恰好一个、而且名称出现在证据引文里才沿用，并把名称在引文里的出现加成它在证据页块上的一处提及
  （评分按章取配对，它在这一章没有页块就永远配不上）；都没有就新建 `{页块}:pe{n}`，并用它的名称在证据引文里的出现作为第一处提及。两个端点解析到同一个金标实体时这一项不成立，报错点名。
  谓词在词表里就记代码，不在就记原文写法。
"""
from __future__ import annotations

import csv
import json
import random
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from experiments.expkit import inputs, matrix, run_bundle
from experiments.expkit.entity_types import MENTION_TYPE_ALLOWED
from experiments.expkit.eval import window_scope
from experiments.expkit.gold import load_gold
from experiments.expkit.goldbuild.grounding import find_all_offsets
from experiments.expkit.goldbuild.sentences import split_sentences
from experiments.expkit.match import match_table
from experiments.expkit.match.match_table import load_matches, write_matches
from experiments.expkit.text_windows import chapter_of, load_pages, page_order

SHEET_HEADER = [
    "pool_id",
    "subj_name",
    "subj_type",
    "predicate",
    "obj_name",
    "obj_type",
    "evidence_page",
    "evidence_quote",
    "human_verdict",
    "canonical_pred",
    "notes",
]
VERDICTS = ("accept", "reject")


def _norm(s: Any) -> str:
    return " ".join(unicodedata.normalize("NFKC", str(s or "")).casefold().split())


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def _run_of(key: str, run_dir: Path) -> tuple[str, str, str, Path]:
    """`runs_dirs` 的一项，返回（轨, 系统, 轮次, 运行目录）。

    键可以是「轨/系统」（双轨运行根目录下的写法），也可以只是系统名；只是系统名时，轨从目录层次 `…/<轨>/<系统>/<轮次>` 里取，
    目录名不是已知模型轨的（例如测试里的 `runs/<系统>/<轮次>`）就当作没有轨。
    """
    track, sep, system = key.partition("/")
    run_dir = Path(run_dir)
    if not sep:
        system = key
        parent = run_dir.parent.parent.name
        track = parent if run_dir.parent.parent.is_dir() and parent in matrix.known_tracks() else ""
    return track, system, run_dir.name, run_dir


def _chapter_runs(run_dir: Path, windows_dir: Path | None, chapters: list[int]) -> list[tuple[int | None, dict]]:
    """这一轮在各章评测范围内的投影；不给窗口目录时只有一组，范围是全章的书内对象。"""
    if windows_dir is None:
        return [(None, window_scope.filter_book_run(run_dir))]
    return [(chapter, window_scope.project_run_to_window(run_dir, windows_dir, chapters=(chapter,)))
            for chapter in chapters]


def _pairs_by_chapter(gold, matches: list[dict], track: str, system: str, run_id: str,
                      chapter_runs: list[tuple[int | None, dict]]) -> dict[int | None, dict[str, str]]:
    """这一轮逐章的已确认配对（金标实体编号 → 系统实体编号）。合起来一条都没有时，取配对的函数照常拒评并点名轮次。"""
    by_chapter: dict[int | None, dict[str, str]] = {}
    for chapter, projection in chapter_runs:
        chapter_gold = {entity["id"] for entity in gold.entities_in(chapter)} if chapter is not None else {
            entity["id"] for entity in gold.entities}
        pairs = match_table.confirmed_pairs_for_run(
            matches, system, run_id, projection["entities"], track=track,
            gold_entities=chapter_gold, chapter=chapter, allow_empty_landed=True)
        by_chapter[chapter] = {m["gold_id"]: m["sys_id"] for m in pairs}
    if any(projection["entities"] for _, projection in chapter_runs) and not any(by_chapter.values()):
        match_table.confirmed_pairs_for_run(
            matches, system, run_id, {eid for _, projection in chapter_runs for eid in projection["entities"]},
            track=track, gold_entities={entity["id"] for entity in gold.entities})
    return by_chapter


def _form_pattern(form: str) -> re.Pattern:
    """一个名称形式在原文里的写法：词与词之间可以有空白或换行，撇号直弯都算，两侧不能紧贴字母数字。"""
    tokens = [re.escape(token).replace("'", "['’]") for token in form.split()]
    return re.compile(r"(?<!\w)" + r"\s+".join(tokens) + r"(?!\w)", re.IGNORECASE)


def _page_sentences(pages: dict) -> list[tuple[str, list[tuple[int, int, str]]]]:
    """逐页块的句子：[(页块编号, [(句起点, 句终点, 句原文), …]), …]，按页块先后。"""
    return [(page_id, [(start, end, page["text"][start:end]) for start, end in split_sentences(page["text"])])
            for page_id, page in pages.items()]


def _find_cooccurrence(subject_forms: list[str], object_forms: list[str], book: list[tuple]) -> tuple[str, int, int] | None:
    """主宾的名称（任一写法）同句出现的第一处：最先找到的页块里的那一句。找不到返回 None。"""
    subject = [_form_pattern(form) for form in subject_forms if form.strip()]
    object_ = [_form_pattern(form) for form in object_forms if form.strip()]
    for page_id, sentences in book:
        for start, end, sentence in sentences:
            if (any(p.search(sentence) for p in subject) and any(p.search(sentence) for p in object_)):
                return page_id, start, end
    return None


def build_blind_pool(
    runs_dirs: dict[str, Path | str],
    gold_dir: Path | str,
    windows_dir: Path | str | None,
    out_dir: Path | str,
    *,
    max_per_system: int = 25,
    seed: int = 20261124,
) -> dict:
    """构建剥离系统来源标签的单盲补漏审定表与封存对应关系的密钥。"""
    gold_dir, out_dir = Path(gold_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    gold = load_gold(gold_dir)
    matches = load_matches(gold_dir)
    pages = load_pages(windows_dir) if windows_dir is not None else {}
    book = _page_sentences(pages)
    edges = gold.graph_edges()

    rng = random.Random(seed)
    pooled_by_sig: dict[tuple[str, str, str], dict] = {}
    for key, rdir in sorted(runs_dirs.items()):
        track, sys_name, run_id, rpath = _run_of(key, rdir)
        chapter_runs = _chapter_runs(rpath, windows_dir, list(gold.chapters))
        g2s_by_chapter = _pairs_by_chapter(gold, matches, track, sys_name, run_id, chapter_runs)

        # 金标里成立的每一条关系，两端映射到系统实体之后，这一对系统实体（两个方向都算）就算已覆盖
        covered: set[tuple[str, str]] = set()
        for edge in edges:
            g2s = g2s_by_chapter.get(chapter_of(edge["id"].split(":")[0]) if windows_dir is not None else None, {})
            subj_sys, obj_sys = g2s.get(edge["subject"]), g2s.get(edge["object"])
            if subj_sys and obj_sys:
                covered.update({(subj_sys, obj_sys), (obj_sys, subj_sys)})

        unmatched: list[tuple[dict, dict, str, str]] = []
        seen_pairs: set[tuple[str, str]] = set()       # 同一条系统关系可以落进几章的投影，只算一次
        for _, projection in chapter_runs:
            ents = projection["entities"]
            for r in projection["relations"]:
                s_id, o_id = r["subject_id"], r["object_id"]
                if (s_id, o_id) in seen_pairs or (s_id, o_id) in covered or s_id not in ents or o_id not in ents:
                    continue
                seen_pairs.add((s_id, o_id))
                unmatched.append((r, projection, s_id, o_id))
        sampled = list(unmatched)
        rng.shuffle(sampled)
        for r, projection, s_id, o_id in sampled[:max_per_system]:
            ents, meta = projection["entities"], projection["entity_meta"]
            s_name, o_name = ents[s_id].get("name", s_id), ents[o_id].get("name", o_id)
            pred = r.get("predicate", "")
            sig = (_norm(s_name), _norm(pred), _norm(o_name))
            entry = pooled_by_sig.setdefault(sig, {
                "subj_name": s_name,
                "subj_type": ents[s_id].get("type", ""),
                "subj_forms": window_scope.entity_name_forms(s_id, ents, meta),
                "predicate": pred,
                "obj_name": o_name,
                "obj_type": ents[o_id].get("type", ""),
                "obj_forms": window_scope.entity_name_forms(o_id, ents, meta),
                "contributors": [],
            })
            # 类型取头一个给了类型的贡献方（有的系统不给类型）
            entry["subj_type"] = entry["subj_type"] or ents[s_id].get("type", "")
            entry["obj_type"] = entry["obj_type"] or ents[o_id].get("type", "")
            entry["contributors"].append({
                "system": sys_name,
                "track": track,
                "run_id": run_id,
                "run_dir": str(rpath),
                "relation_id": r["relation_id"],
                "subject_id": s_id,
                "object_id": o_id,
            })

    items = list(pooled_by_sig.values())
    rng.shuffle(items)

    sheet_rows: list[dict] = []
    secret_map: dict[str, dict] = {}
    for idx, item in enumerate(items, start=1):
        pid = f"P{idx:04d}"
        found = _find_cooccurrence(item["subj_forms"], item["obj_forms"], book)
        evidence = ({"page": found[0], "start": found[1], "end": found[2]} if found else None)
        sheet_rows.append({
            "pool_id": pid,
            "subj_name": item["subj_name"],
            "subj_type": item["subj_type"],
            "predicate": item["predicate"],
            "obj_name": item["obj_name"],
            "obj_type": item["obj_type"],
            "evidence_page": found[0] if found else "",
            "evidence_quote": pages[found[0]]["text"][found[1]:found[2]] if found else "",
            "human_verdict": "",
            "canonical_pred": item["predicate"],
            "notes": "",
        })
        secret_map[pid] = {k: item[k] for k in ("subj_name", "subj_type", "subj_forms", "predicate", "obj_name",
                                                "obj_type", "obj_forms", "contributors")} | {"evidence": evidence}

    sheet_path = out_dir / "blind_pool_sheet.csv"
    with open(sheet_path, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=SHEET_HEADER)
        writer.writeheader()
        writer.writerows(sheet_rows)
    secret_path = out_dir / "pool_key_secret.json"
    secret_path.write_text(
        json.dumps({"seed": seed, "max_per_system": max_per_system, "items": secret_map},
                   ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {"pool_size": len(sheet_rows), "sheet_path": str(sheet_path), "secret_path": str(secret_path)}


def _discover_sibling_runs(
    secret: dict,
    runs_root: Path | str | None,
) -> list[tuple[str, str, str, Path]]:
    """参评系统各轮次的运行目录（轨, 系统, 轮次, 目录），用来把池化新增的配对公平传播到没被抽中的轮次。"""
    roots: set[Path] = set()
    if runs_root is not None and Path(runs_root).is_dir():
        roots.add(Path(runs_root).resolve())
    else:
        for sec in secret.values():
            for c in sec.get("contributors", ()):
                rdir = Path(c.get("run_dir", ""))
                if c.get("run_dir") and rdir.parent.parent.is_dir():
                    roots.add(rdir.parent.parent.resolve())
    discovered: list[tuple[str, str, str, Path]] = []
    seen: set[tuple[str, str, str]] = set()
    for root in sorted(roots):
        refs, _ = run_bundle.iter_e1_runs(root, strict_rounds=False)
        for ref in refs:
            key = (ref.track, ref.system, ref.run_id)
            if key not in seen:
                seen.add(key)
                discovered.append((ref.track, ref.system, ref.run_id, ref.run_dir))
    return discovered


def _numbers_in_use(ids: Iterable[str], head: str) -> list[int]:
    """编号里以 `head` 开头、后面跟着数字的那些数字（`c7-01:pe3` 对 `c7-01:p` 不算，余下的是 `e3`）。"""
    return [int(i[len(head):]) for i in ids if i.startswith(head) and i[len(head):].isdigit()]


def _run_id_of(contrib: dict) -> str:
    return contrib.get("run_id") or Path(contrib.get("run_dir", "")).name


def _mentioned_in_quote(entity: dict[str, Any], key: str, page_id: str, start: int, end: int) -> bool:
    return any(
        m["id"].startswith(f"{page_id}:") and _norm(m["text"]) == key
        and start <= m["start"] and m["end"] <= end
        for m in entity["mentions"]
    )


def _match_scope(match: dict[str, Any]) -> tuple[str, str, str, int]:
    return (match["track"], match["system"], match["run_id"], match["chapter"])


@dataclass
class _PoolApplyState:
    """应用单盲裁决过程中的可变状态（金标实体、断言、配对及自增编号计数器）。"""

    pages: dict[str, dict[str, Any]]
    entities: list[dict[str, Any]]
    statements: list[dict[str, Any]]
    matches: list[dict[str, Any]]
    existing_matches: set[tuple[str, str, str, int, str, str]] = field(default_factory=set)
    used_gold: dict[tuple[str, str, str, int], set[str]] = field(default_factory=dict)
    used_sys: dict[tuple[str, str, str, int], set[str]] = field(default_factory=dict)
    paired_to: dict[tuple[str, str, str, int], dict[str, set[str]]] = field(default_factory=dict)
    statement_numbers: Counter[str] = field(default_factory=Counter)
    entity_numbers: Counter[str] = field(default_factory=Counter)
    mention_numbers: Counter[str] = field(default_factory=Counter)

    @classmethod
    def from_gold(cls, gold_dir: Path, pages: dict[str, dict[str, Any]]) -> _PoolApplyState:
        gold = load_gold(gold_dir)
        matches = [dict(m) for m in load_matches(gold_dir)]
        entities = [
            dict(entity, pages=list(entity["pages"]), mentions=[dict(m) for m in entity["mentions"]])
            for entity in gold.entities
        ]
        statements = [dict(statement) for statement in gold.statements]
        state = cls(pages=pages, entities=entities, statements=statements, matches=matches)

        # 一对一：同一轮、同一章里，一个金标实体、一个系统实体各只能占一次
        state.existing_matches = {(*_match_scope(m), m["gold_id"], m["sys_id"]) for m in matches}
        for m in matches:
            if m["confirmed"]:
                scope = _match_scope(m)
                state.used_gold.setdefault(scope, set()).add(m["gold_id"])
                state.used_sys.setdefault(scope, set()).add(m["sys_id"])
                state.paired_to.setdefault(scope, {}).setdefault(m["sys_id"], set()).add(m["gold_id"])

        for entity in entities:
            page_id = entity["id"].split(":")[0]
            state.entity_numbers[page_id] = max(_numbers_in_use([entity["id"]], f"{page_id}:pe"), default=0)
            for mention in entity["mentions"]:
                mention_page = mention["id"].split(":")[0]
                state.mention_numbers[mention_page] = max(
                    _numbers_in_use([mention["id"]], f"{mention_page}:m"), default=0
                )
        for statement in statements:
            page_id = statement["id"].split(":")[0]
            state.statement_numbers[page_id] = max(_numbers_in_use([statement["id"]], f"{page_id}:p"), default=0)
        return state

    def add_match_if_free(
        self,
        track: str,
        system: str,
        run_id: str,
        chapter: int,
        gid: str,
        sid: str,
        reason: str,
    ) -> bool:
        scope = (track, system, run_id, chapter)
        mkey = (*scope, gid, sid)
        if mkey in self.existing_matches:
            return True
        if gid in self.used_gold.get(scope, set()) or sid in self.used_sys.get(scope, set()):
            return False
        self.existing_matches.add(mkey)
        self.used_gold.setdefault(scope, set()).add(gid)
        self.used_sys.setdefault(scope, set()).add(sid)
        self.matches.append({
            "track": track, "system": system, "run_id": run_id, "chapter": chapter,
            "gold_id": gid, "sys_id": sid, "match_type": "exact", "tier": "blind_pool",
            "confirmed": True, "reason": reason,
        })
        return True

    def same_named_entities(self, chapter: int | None, key: str) -> list[dict[str, Any]]:
        """名称或某处提及的写法归一化之后等于 `key` 的金标实体；`chapter` 给了就只要在这一章有页块的。"""
        return [
            e for e in self.entities
            if key in {_norm(e["name"]), *(_norm(m["text"]) for m in e["mentions"])}
            and (chapter is None or any(chapter_of(p) == chapter for p in e["pages"]))
        ]

    def next_statement_id(self, page_id: str) -> str:
        self.statement_numbers[page_id] += 1
        return f"{page_id}:p{self.statement_numbers[page_id]}"

    def resolve_endpoint(
        self,
        name: str,
        sid_key: str,
        type_: str,
        *,
        pid: str,
        chapter: int,
        page_id: str,
        start: int,
        end: int,
        contributors: list[dict[str, Any]],
    ) -> str:
        """采纳项的一个端点：贡献方的配对，其次同名的金标实体，都没有就新建。"""
        # ① 贡献方那一轮里这个系统实体在这一章配到了哪个金标实体
        paired: dict[str, list[str]] = {}
        for contrib in contributors:
            scope = (contrib.get("track", ""), contrib["system"], _run_id_of(contrib), chapter)
            for gid in self.paired_to.get(scope, {}).get(contrib[sid_key], ()):
                paired.setdefault(gid, []).append(contrib["system"])
        if paired:
            if len(paired) > 1:
                detail = "、".join(f"{gid}（{'、'.join(systems)}）" for gid, systems in paired.items())
                raise ValueError(
                    f"{pid}：「{name}」在几个系统的匹配表里配到了不同的金标实体：{detail}；"
                    "这条池化项的端点没法定，请先核对这些配对"
                )
            return next(iter(paired))

        # ② 本章同名的金标实体：有多个时取证据引文里有它提及的那个
        key = _norm(name)
        candidates = self.same_named_entities(chapter, key)
        if candidates:
            if len(candidates) == 1:
                return candidates[0]["id"]
            in_quote = [e for e in candidates if _mentioned_in_quote(e, key, page_id, start, end)]
            if len(in_quote) == 1:
                return in_quote[0]["id"]
            how = "证据引文里同时出现了其中几个的提及" if in_quote else "证据引文里没有出现它的提及"
            raise ValueError(
                f"{pid}：「{name}」在这一章里有 {len(candidates)} 个同名的金标实体"
                f"（{'、'.join(e['id'] for e in candidates)}），{how}，分不清是哪一个；请把引文改成含有它的那一句"
            )

        # ③ 跨章同名实体：恰好一个且名称出现在证据引文里才沿用，并把名称在引文里的出现加成它在证据页块上的一处提及
        # （评分按章取配对，它在这一章没有页块就永远配不上）；多于一个或名称不在引文里就报错，不替人挑
        elsewhere = [e for e in self.same_named_entities(None, key) if chapter not in {chapter_of(p) for p in e["pages"]}]
        if elsewhere:
            if len(elsewhere) > 1:
                raise ValueError(
                    f"{pid}：「{name}」在别的章里有 {len(elsewhere)} 个同名的金标实体"
                    f"（{'、'.join(e['id'] for e in elsewhere)}），分不清是哪一个；请核对主宾名称与证据引文"
                )
            entity = elsewhere[0]
            hit = _form_pattern(name).search(self.pages[page_id]["text"][start:end])
            if not hit:
                raise ValueError(
                    f"{pid}：「{name}」只在别的章有金标实体（{entity['id']}），而证据引文里没有出现这个名称，"
                    "没法把它挂到这一页块上；请核对主宾名称与证据引文"
                )
            mention_start, mention_end = start + hit.start(), start + hit.end()
            if not any(m["id"].startswith(f"{page_id}:") and m["start"] == mention_start and m["end"] == mention_end
                       for m in entity["mentions"]):
                self.mention_numbers[page_id] += 1
                entity["mentions"].append({
                    "id": f"{page_id}:m{self.mention_numbers[page_id]}",
                    "segment_id": self.pages[page_id]["segment_id"],
                    "start": mention_start,
                    "end": mention_end,
                    "text": self.pages[page_id]["text"][mention_start:mention_end],
                    "type": entity["type"],
                })
                entity["pages"].append(page_id)
                entity["pages"].sort(key=page_order)
            return entity["id"]

        # ④ 都没有：新建实体，用它的名称在证据引文里的出现作为第一处提及
        hit = _form_pattern(name).search(self.pages[page_id]["text"][start:end])
        if not hit:
            raise ValueError(f"{pid}：「{name}」在证据引文里找不到，没法给它建第一处提及；请核对主宾名称与证据引文")
        mention_start, mention_end = start + hit.start(), start + hit.end()
        self.entity_numbers[page_id] += 1
        kind = type_ if type_ in MENTION_TYPE_ALLOWED else "other"
        gid = f"{page_id}:pe{self.entity_numbers[page_id]}"
        self.mention_numbers[page_id] += 1
        self.entities.append({
            "id": gid,
            "name": name,
            "type": kind,
            "pages": [page_id],
            "mentions": [{
                "id": f"{page_id}:m{self.mention_numbers[page_id]}",
                "segment_id": self.pages[page_id]["segment_id"],
                "start": mention_start,
                "end": mention_end,
                "text": self.pages[page_id]["text"][mention_start:mention_end],
                "type": kind,
            }],
        })
        return gid


def _validate_evidence_quote(
    row: dict[str, Any],
    pid: str,
    pages: dict[str, dict[str, Any]],
) -> tuple[str, int, int]:
    """校验采纳项的页块号与唯一证据引文，返回 `(page_id, start, end)`。"""
    page_id = str(row.get("evidence_page") or "").strip()
    if page_id not in pages:
        raise ValueError(f"{pid}：evidence_page 须是窗口表里的页块编号，现在是 {page_id!r}")
    text = pages[page_id]["text"]
    hits = find_all_offsets(text, str(row.get("evidence_quote") or "").strip())
    if not hits:
        raise ValueError(
            f"{pid}：evidence_quote 在 {page_id} 的正文里找不到，采纳的池化项必须带能定位的证据引文（原文逐字子串）"
        )
    if len(hits) > 1:
        raise ValueError(
            f"{pid}：evidence_quote 在 {page_id} 里出现 {len(hits)} 处，分不清指哪一处；"
            "请把引文写长一些（带上前后文），让它只对应一处"
        )
    start, end = hits[0]
    return page_id, start, end


def _propagate_to_siblings(
    state: _PoolApplyState,
    sibling_runs: list[tuple[str, str, str, Path]],
    contrib_scopes: set[tuple[str, str, str]],
    windows_dir: Path | str,
    chapter: int,
    row: dict[str, Any],
    s_gid: str,
    o_gid: str,
    pid: str,
    propagated_rescues_by_system: dict[str, int],
) -> None:
    """没被抽中这一项、但同样抽出了相应实体的轮次：按名称恰好找到一个未占用的系统实体时补上配对。"""
    for track, system, run_id, sib_dir in sibling_runs:
        if (track, system, run_id) in contrib_scopes:
            continue
        projection = window_scope.project_run_to_window(sib_dir, windows_dir, chapters=(chapter,))
        sib_ents, sib_meta = projection["entities"], projection["entity_meta"]
        scope = (track, system, run_id, chapter)
        for gid, target in ((s_gid, _norm(row["subj_name"])), (o_gid, _norm(row["obj_name"]))):
            if not target or gid in state.used_gold.get(scope, set()):
                continue
            cands = [
                eid for eid in sib_ents
                if eid not in state.used_sys.get(scope, set())
                and target in {_norm(x) for x in window_scope.entity_name_forms(eid, sib_ents, sib_meta)}
            ]
            if len(cands) == 1:
                state.add_match_if_free(track, system, run_id, chapter, gid, cands[0], f"blind_pool_propagated:{pid}")
        g2s_sib = {
            m["gold_id"]: m["sys_id"] for m in state.matches
            if _match_scope(m) == scope and m["confirmed"]
        }
        ms, mo = g2s_sib.get(s_gid), g2s_sib.get(o_gid)
        if ms and mo and any({r["subject_id"], r["object_id"]} == {ms, mo} for r in projection["relations"]):
            propagated_rescues_by_system[system] = propagated_rescues_by_system.get(system, 0) + 1


def apply_blind_pool(
    sheet_csv: Path | str,
    secret_json: Path | str,
    gold_v1_dir: Path | str,
    out_gold_v1_1_dir: Path | str,
    *,
    runs_root: Path | str | None = None,
    windows_dir: Path | str | None = None,
) -> dict[str, Any]:
    """把审定通过的遗漏正例写回金标，输出完整的 `gold/pooled`，并把新增的配对同步传播到各参评轮次。

    输出目录是一份完整的金标：`entities.jsonl`、`statements.jsonl` 是审定金标加上采纳的记录，`entity_matches.csv`
    是审定金标的匹配表加上新补的配对；另写 `blind_pool_audit.json`。全部采纳项都核对过了才写盘。
    """
    gold_v1_dir, out_dir = Path(gold_v1_dir), Path(out_gold_v1_1_dir)
    if windows_dir is None or not Path(windows_dir).is_dir():
        raise FileNotFoundError(f"apply 须给 --windows（窗口表目录）：采纳的池化项要靠页块正文定位证据，收到 {windows_dir!r}")
    pages = load_pages(windows_dir)
    state = _PoolApplyState.from_gold(gold_v1_dir, pages)
    sheet_rows = inputs.read_csv_rows(Path(sheet_csv))
    secret = json.loads(Path(secret_json).read_text(encoding="utf-8"))["items"]
    sibling_runs = _discover_sibling_runs(secret, runs_root)

    accepted = rejected = 0
    rescued_by_system: dict[str, int] = {}
    propagated_rescues_by_system: dict[str, int] = {}
    already_in_gold: list[str] = []
    for row in sheet_rows:
        pid = row["pool_id"]
        verdict = str(row.get("human_verdict") or "").strip().lower()
        if verdict not in VERDICTS:
            raise ValueError(f"{pid}：human_verdict 须填 accept 或 reject，现在是 {verdict!r}")
        if verdict == "reject":
            rejected += 1
            continue
        accepted += 1
        sec = secret[pid]
        pred = str(row.get("canonical_pred") or "").strip()
        if not pred:
            raise ValueError(f"{pid}：采纳的池化项须填 canonical_pred")
        page_id, start, end = _validate_evidence_quote(row, pid, pages)
        chapter = chapter_of(page_id)
        contributors = list(sec.get("contributors", ()))

        s_gid = state.resolve_endpoint(
            row["subj_name"], "subject_id", str(row.get("subj_type") or sec.get("subj_type") or ""),
            pid=pid, chapter=chapter, page_id=page_id, start=start, end=end, contributors=contributors,
        )
        o_gid = state.resolve_endpoint(
            row["obj_name"], "object_id", str(row.get("obj_type") or sec.get("obj_type") or ""),
            pid=pid, chapter=chapter, page_id=page_id, start=start, end=end, contributors=contributors,
        )
        if s_gid == o_gid:
            raise ValueError(
                f"{pid}：主语和宾语解析到了同一个金标实体（{s_gid}），这条池化项不是两个实体之间的关系；"
                "请改成 reject，或核对主宾名称"
            )

        if any(s["subject"] == s_gid and s["predicate"] == pred and s["object"] == o_gid
               and s["id"].split(":")[0] == page_id for s in state.statements):
            already_in_gold.append(pid)          # 审定金标在这一页已经写了这条：只补配对，不重复加断言
        else:
            state.statements.append({
                "id": state.next_statement_id(page_id),
                "segment_id": pages[page_id]["segment_id"],
                "subject": s_gid,
                "predicate": pred,
                "object": o_gid,
                "kind": "relation",
                "qualifiers": {},
                "evidence": {"start": start, "end": end, "quote": pages[page_id]["text"][start:end]},
                "origin": ["pooled"],
            })

        contrib_scopes: set[tuple[str, str, str]] = set()
        for contrib in contributors:
            track, system, run_id = contrib.get("track", ""), contrib["system"], _run_id_of(contrib)
            contrib_scopes.add((track, system, run_id))
            rescued_by_system[system] = rescued_by_system.get(system, 0) + 1
            for gid, sid in ((s_gid, contrib["subject_id"]), (o_gid, contrib["object_id"])):
                state.add_match_if_free(track, system, run_id, chapter, gid, sid, f"blind_pool:{pid}")

        _propagate_to_siblings(
            state, sibling_runs, contrib_scopes, windows_dir, chapter, row, s_gid, o_gid, pid,
            propagated_rescues_by_system,
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    _write_jsonl(out_dir / "entities.jsonl", state.entities)
    _write_jsonl(out_dir / "statements.jsonl", state.statements)
    write_matches(out_dir, state.matches)
    load_gold(out_dir)                       # 写出来的金标目录要读得回来：编号不重复、断言的端点都在

    audit = {
        "pool_total": len(sheet_rows),
        "accepted": accepted,
        "rejected": rejected,
        "already_in_gold": already_in_gold,
        "rescued_by_system": rescued_by_system,
        "propagated_rescues_by_system": propagated_rescues_by_system,
    }
    (out_dir / "blind_pool_audit.json").write_text(
        json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return audit


def main(argv: list[str] | None = None) -> None:
    import argparse

    ap = argparse.ArgumentParser(description="赛后单盲池化补漏 CLI（仅抽取纯书内窗口候选，自动排除 external）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_b = sub.add_parser("build", help="从各参评系统首轮窗口子图抽样构建匿名盲审表")
    p_b.add_argument("--runs", required=True, type=Path, help="runs 根目录（如 experiments/data/runs）")
    p_b.add_argument("--gold", required=True, type=Path, help="审定金标目录（如 experiments/data/gold/adjudicated）")
    p_b.add_argument("--windows", default=None, type=Path, help="窗口目录（如 experiments/data/windows）")
    p_b.add_argument("--out", required=True, type=Path, help="盲审表与密钥输出目录")
    p_b.add_argument("--max-per-system", type=int, default=25)
    p_b.add_argument("--seed", type=int, default=20261124)

    p_a = sub.add_parser("apply", help="应用人工单盲裁决生成完整的 gold/pooled")
    p_a.add_argument("--sheet", required=True, type=Path, help="填妥 human_verdict 的 blind_pool_sheet.csv")
    p_a.add_argument("--secret", required=True, type=Path, help="pool_key_secret.json")
    p_a.add_argument("--gold-in", required=True, type=Path, help="输入 gold/adjudicated 目录")
    p_a.add_argument("--gold-out", required=True, type=Path, help="输出 gold/pooled 目录")
    p_a.add_argument("--runs", default=None, type=Path, help="可选：runs 根目录（用于向未抽中系统同步传播新增金标实体配对）")
    p_a.add_argument("--windows", default=None, type=Path, help="窗口目录：采纳的池化项要靠页块正文定位证据")

    args = ap.parse_args(argv)
    if args.cmd == "build":
        refs, multi_track = run_bundle.iter_e1_runs(args.runs, strict_rounds=False)
        runs_dirs: dict[str, Path] = {}
        for ref in refs:
            runs_dirs.setdefault(ref.system_key(multi_track), ref.run_dir)
        res = build_blind_pool(
            runs_dirs, args.gold, args.windows, args.out,
            max_per_system=args.max_per_system, seed=args.seed,
        )
        print(f"blind pool built ({res['pool_size']} items): {res['sheet_path']}")
    else:
        res = apply_blind_pool(
            args.sheet, args.secret, args.gold_in, args.gold_out,
            runs_root=args.runs, windows_dir=args.windows,
        )
        print(f"blind pool applied (accepted={res['accepted']}, rejected={res['rejected']}): {args.gold_out}")


if __name__ == "__main__":
    main()
