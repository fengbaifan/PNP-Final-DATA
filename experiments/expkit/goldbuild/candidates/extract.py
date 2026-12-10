"""调模型的两个步骤（设计说明 4.2 第 1 步抽实体、第 3 步抽断言）。

注：第 2 步是按页合并两个角色的实体产出并生成统一实体清单，没有独立子命令，直接在第 3 步开始前按页动态重建。

每页每模型每一步的原始输出落一个 JSON 文件（`<原始输出根>/<角色>/<步骤>/ch<章>/<序号>.json`），连同用量与耗时；
校验不过的带着问题清单让模型重试。重试用尽仍有问题：整份结构不对或被截断的，把 `problems` 记下来、`accepted` 记 null；
只是个别条目不过的，其余条目保留，没过的逐条记在 `rejected`（序号、原因、模型的原话），不悄悄丢弃，也不连坐整页。
已经有通过输出的页块再跑时跳过（断点续跑）；没通过的重新调用。输出记录带着它所依赖的输入——抽断言的记录带着
它依据的实体清单——第 1 步重做过、清单变了，旧的断言输出就不再算通过，免得被静默复用并挂到错的实体上。
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NotRequired, Protocol, TypedDict

from pydantic import ValidationError

from experiments.expkit.entity_types import ENTITY_TYPE_LABELS
from experiments.expkit.gold import PREDICATES_CONFIG
from experiments.expkit.goldbuild.candidates.citations import citation_authors, names_citation
from experiments.expkit.goldbuild.candidates.entities import load_raw, page_entities_from_raw
from experiments.expkit.goldbuild.candidates.locate import locate_mentions
from experiments.expkit.goldbuild.candidates.statements import check_statements, render_entity_list
from experiments.expkit.goldbuild.schemas import MentionsOutput, StatementsOutput, pydantic_problems
from experiments.expkit.match.predicates import prompt_glossary_lines
from experiments.expkit.runtime.batch import append_cost_row, chat_until_ok, run_pool
from experiments.expkit.text_windows import page_index, read_pages

EXPERIMENTS_ROOT = Path(__file__).resolve().parents[3]
PROMPTS = EXPERIMENTS_ROOT / "configs" / "prompts" / "preannotate"

_CHAPTER_FILE_RE = re.compile(r"^windows-ch(\d+)\.csv$")


class PageWindow(TypedDict):
    """原文窗口表中的单页记录。"""

    segment_id: str
    chapter: int
    source_file: str
    line_start: int
    line_end: int
    text: str
    page: str


class ExtractSummary(TypedDict):
    """单角色单章的抽取统计汇总。"""

    done: int
    failed: int
    calls: int
    rejected: int
    blocked: NotRequired[list[str]]


class LLMClient(Protocol):
    """抽取步骤所需的最小 LLM 客户端接口。"""

    def chat(self, *args: Any, **kwargs: Any) -> tuple[str, dict[str, Any]]: ...

    def cost_row(self, *args: Any, **kwargs: Any) -> dict[str, Any]: ...


CheckFn = Callable[[dict[str, Any]], tuple[list[str], dict[str, Any]]]
PageTaskBuilder = Callable[[PageWindow], tuple[str, CheckFn]]
InputBindingsFn = Callable[[PageWindow], dict[str, Any]]


@dataclass(frozen=True)
class BatchOptions:
    """页级批量抽取的运行控制参数。"""

    validation_retries: int = 2
    concurrency: int = 5
    pages: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if self.concurrency < 1:
            raise ValueError("concurrency 须 >= 1")
        if self.validation_retries < 0:
            raise ValueError("validation_retries 不能是负数")


def check_mentions(payload: dict[str, Any], page_text: str) -> tuple[list[str], dict[str, Any]]:
    """校验抽实体一步的输出。

    结构有错就只返回结构错误。通过了先整理清单：原样重复的一行（文字、类型、组号、上下文都相同）并成一条；
    同一处出现（文字与上下文都相同）被列了多次却给了不同的组号，是自相矛盾，报错让模型改。
    最后给每条提及定位，定位失败的说明带上序号；落在出处注里交待文献出处的作者或书名上的提及也点名报出。
    """
    # ① Schema 结构校验
    try:
        parsed = MentionsOutput.model_validate(payload)
    except ValidationError as exc:
        return pydantic_problems(exc), payload

    # ② 去重与同处组号冲突检查
    mentions: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str, str]] = set()
    problems: list[str] = []
    for mention in parsed.mentions:
        row = mention.model_dump()
        key = (row["text"], row["type"], row["group"], row["context"])
        if key in seen:
            continue
        seen.add(key)
        index = len(mentions)
        earlier = [x for x in mentions if (x["text"], x["context"]) == (row["text"], row["context"])]
        if any(x["type"] == row["type"] and x["group"] != row["group"] for x in earlier):
            groups = sorted({x["group"] for x in earlier + [row]})
            problems.append(
                f"mentions.{index}: 提及「{row['text']}」的同一处出现被列了多次且组号不同（{'、'.join(groups)}）；"
                f"同一处提及只能归一个实体")
        mentions.append(row)

    # ③ 原文字符定位
    located = locate_mentions(page_text, mentions)
    problems += [f"mentions.{i}: {result}" for i, result in enumerate(located) if isinstance(result, str)]

    # ④ 过滤出处注里交待文献出处的作者或书名（提示词已要求排除，模型照列的点名让它删）
    cited = citation_authors(page_text)
    problems += [f"mentions.{i}: 「{m['text']}」是出处注里交待文献出处的作者或书名，不是实体，删掉这一条"
                 for i, (m, span) in enumerate(zip(mentions, located))
                 if isinstance(span, tuple) and names_citation(span[0], span[1], cited)]
    return problems, {"mentions": mentions}


def _chapter_of(windows_csv: Path) -> int:
    match = _CHAPTER_FILE_RE.match(Path(windows_csv).name)
    if not match:
        raise ValueError(f"窗口表文件名须形如 windows-ch<章>.csv：{windows_csv}")
    return int(match.group(1))


def _filter_pages(pages: Sequence[PageWindow], wanted: Sequence[str] | None) -> list[PageWindow]:
    return [p for p in pages if wanted is None or p["page"] in wanted]


def _page_output_path(out_dir: Path, page: PageWindow) -> Path:
    return out_dir / f"{page_index(page['page'])}.json"


def _has_passed(path: Path, page: PageWindow, input_bindings: dict[str, Any] | None = None) -> bool:
    """这一页已有通过的原始输出，而且它仍然对得上这一页、对得上它当初依据的输入（input_bindings），才算通过。"""
    if not path.is_file():
        return False
    record = json.loads(path.read_text(encoding="utf-8"))
    return record.get("problems") is None and record.get("segment_id") == page["segment_id"] and all(
        record.get(key) == value for key, value in (input_bindings or {}).items()
    )


def _rejected_count(path: Path) -> int:
    """一页原始输出里被拒的条目数（文件不存在记 0）。"""
    if not path.is_file():
        return 0
    return len(json.loads(path.read_text(encoding="utf-8")).get("rejected", []))


#: 带序号的逐条问题：`mentions.3: …`（定位等问题）或 `mentions.3.context: …`（结构校验落在某一条的某个字段上）
_ITEM_PROBLEM_RE = re.compile(r"^(mentions|statements)\.(\d+)((?:\.\w+)*)\s*: (.+)$")
_ITEM_NAME = {"mentions": "mention", "statements": "statement"}


def _drop_invalid_items(problems: list[str], payload: Any) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """单轮按条剔除：带序号的逐条问题只拒那一条，其余条目保留。

    结构性的问题（没有序号，例如整份不是合法结构、输出被截断）无从逐条处置，整份作废。
    返回（保留下来的输出；整份作废时是 None，被拒的条目，各自带着原因与原文）。
    """
    flagged: dict[str, dict[int, str]] = {}
    for problem in problems:
        match = _ITEM_PROBLEM_RE.match(problem)
        if not match:
            return None, []
        list_name, index, field, message = match.groups()
        # 落在某个字段上的问题，原因里带上字段名（如「context: 上下文须包含提及文字」）
        flagged.setdefault(list_name, {})[int(index)] = f"{field[1:]}: {message}" if field else message
    kept: dict[str, list[Any]] = {}
    rejected: list[dict[str, Any]] = []
    for key, indexes in flagged.items():
        items = payload.get(key) if isinstance(payload, dict) else None
        if not isinstance(items, list):
            return None, []
        kept[key] = []
        for index, item in enumerate(items):
            if index in indexes:
                rejected.append({"index": index, "problem": indexes[index],
                                 _ITEM_NAME[key]: item})
            else:
                kept[key].append(item)
    if rejected and not any(kept.values()):
        return None, []          # 一条都没留下：这一步等于没做成，仍按没通过处理
    return kept, rejected


def _salvage_until_valid(
    check: CheckFn,
    problems: list[str],
    payload: Any,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    """重试用尽后循环剔除并复检，直到没有新的逐条问题。

    结构校验只报出错的那几条，这一轮后面的校验（定位、出处注）没轮到别的条目；去掉它们之后要补上。
    """
    rejected: list[dict[str, Any]] = []
    while problems and payload is not None:
        payload, dropped = _drop_invalid_items(problems, payload)
        if payload is None:
            return None, []
        rejected += dropped
        problems, payload = check(payload)
    return payload, rejected


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    """先写临时文件再改名，免得写一半中断留下坏文件。"""
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=1)
            fh.write("\n")
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


class _CallCounter:
    """给客户端包一层，数这次任务里真的调了多少次模型（重试也算）；其余照原样转给客户端。"""

    def __init__(self, client: LLMClient):
        self._client = client
        self._lock = threading.Lock()
        self.calls = 0

    def chat(self, *args: Any, **kwargs: Any) -> tuple[str, dict[str, Any]]:
        reply = self._client.chat(*args, **kwargs)
        with self._lock:
            self.calls += 1
        return reply

    def cost_row(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return self._client.cost_row(*args, **kwargs)


def _extract_pages(
    selected: Sequence[PageWindow],
    out_dir: Path,
    client: LLMClient,
    stage: str,
    task_builder: PageTaskBuilder,
    schema: dict[str, Any],
    options: BatchOptions,
    input_bindings: InputBindingsFn | None = None,
) -> ExtractSummary:
    """逐页并发调模型、校验重试并落盘；返回 `ExtractSummary`。

    `input_bindings(page)` 给出这一页的输出必须记下、并且续跑时要对得上的输入（例如抽断言依据的实体清单）；
    对不上就当作没有通过，重新调用。
    """
    cost_path = out_dir / "cost.jsonl"
    counter = _CallCounter(client)
    page_bindings = {page["page"]: input_bindings(page) if input_bindings else {} for page in selected}
    pending = [p for p in selected if not _has_passed(_page_output_path(out_dir, p), p, page_bindings[p["page"]])]

    def process_page(page: PageWindow) -> None:
        prompt, check = task_builder(page)
        payload, problems, usage, elapsed = chat_until_ok(
            counter, prompt, check, options.validation_retries, json_schema=schema,
        )
        append_cost_row(client, usage, cost_path, stage=stage, seconds=elapsed)
        rejected: list[dict[str, Any]] = []
        if problems:
            # 重试用尽：逐条的问题只拒那一条，其余条目保留；结构性的问题整份作废
            salvaged, rejected = _salvage_until_valid(check, problems, payload)
            if salvaged is not None:
                payload, problems = salvaged, None
        _write_json_atomic(_page_output_path(out_dir, page), {
            "page": page["page"],
            "segment_id": page["segment_id"],
            "accepted": None if problems else payload,
            "problems": problems,
            "usage": usage,
            "seconds": round(elapsed, 3),
            **page_bindings[page["page"]],
            "rejected": rejected,
        })

    run_pool(pending, process_page, options.concurrency)
    done = sum(1 for p in selected if _has_passed(_page_output_path(out_dir, p), p, page_bindings[p["page"]]))
    return {
        "done": done,
        "failed": len(selected) - done,
        "calls": counter.calls,
        "rejected": sum(_rejected_count(_page_output_path(out_dir, p)) for p in selected),
    }


def extract_entities(
    windows_csv: Path,
    client: LLMClient,
    out_dir: Path,
    *,
    options: BatchOptions = BatchOptions(),
    prompts_dir: Path = PROMPTS,
) -> ExtractSummary:
    """第 1 步：让一个模型逐页列出实体提及。"""
    chapter = _chapter_of(windows_csv)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    template = (prompts_dir / "entities.md").read_text(encoding="utf-8")
    types_line = "/".join((*ENTITY_TYPE_LABELS, "other"))

    def build_page_task(page: PageWindow) -> tuple[str, CheckFn]:
        prompt = template.replace("{TEXT}", page["text"]).replace("{TYPES}", types_line)
        return prompt, lambda payload: check_mentions(payload, page["text"])

    selected = _filter_pages(read_pages(windows_csv, chapter), options.pages)
    return _extract_pages(
        selected, out_dir, client, "extract_entities",
        build_page_task, MentionsOutput.model_json_schema(), options,
    )


def extract_statements(
    windows_csv: Path,
    raw_root: Path,
    client: LLMClient,
    out_dir: Path,
    *,
    roles: tuple[str, str] = ("annot_a", "annot_b"),
    options: BatchOptions = BatchOptions(),
    prompts_dir: Path = PROMPTS,
    predicates_path: Path = PREDICATES_CONFIG,
) -> ExtractSummary:
    """第 3 步：在正文加统一实体清单上让一个模型逐页写断言。

    `roles` 是参与的两个角色：实体清单按它们第 1 步的输出重建，所以须恰好两个；只重跑其中一个角色由调用方决定。
    某一页只要有其中一个角色的第 1 步输出不全或没通过，这一页就做不了：记进 `blocked`（写作「页块（角色、角色）」）
    并计入 `failed`，其余页块照常进行；第 1 步补齐后重跑同一条命令，只做缺的那几页。
    """
    if len(roles) != 2:
        raise ValueError("抽断言依据两个角色的实体清单建清单，roles 须恰好两个角色")
    chapter = _chapter_of(windows_csv)
    out_dir = Path(out_dir)
    selected = _filter_pages(read_pages(windows_csv, chapter), options.pages)

    missing: dict[str, list[str]] = {}
    for page in selected:
        for other in roles:
            record = load_raw(raw_root, other, "entities", chapter, page["page"])
            if record is None or record["problems"]:
                missing.setdefault(page["page"], []).append(other)
    selected = [page for page in selected if page["page"] not in missing]
    if selected:
        out_dir.mkdir(parents=True, exist_ok=True)

    template = (prompts_dir / "statements.md").read_text(encoding="utf-8")
    glossary = prompt_glossary_lines(predicates_path, lang="zh")
    entity_lists: dict[str, str] = {}

    def entity_list_of(page: PageWindow) -> str:
        """这一页当前的实体清单（给模型看的那一份），每页只算一次。"""
        if page["page"] not in entity_lists:
            pe = page_entities_from_raw(raw_root, page, roles)
            entity_lists[page["page"]] = render_entity_list(pe, page["text"])
        return entity_lists[page["page"]]

    def build_page_task(page: PageWindow) -> tuple[str, CheckFn]:
        entity_list = entity_list_of(page)
        pe = page_entities_from_raw(raw_root, page, roles)
        prompt = (template.replace("{TEXT}", page["text"])
                  .replace("{ENTITIES}", entity_list)
                  .replace("{PREDS}", glossary))
        return prompt, lambda payload: check_statements(payload, page["text"], pe)

    # 断言是看着某一版实体清单写的：记录里带上这一版清单，第 1 步重做过之后旧的断言输出就不会被复用
    summary = _extract_pages(
        selected, out_dir, client, "extract_statements",
        build_page_task, StatementsOutput.model_json_schema(), options,
        input_bindings=lambda page: {"entity_list": entity_list_of(page)},
    )
    return {
        **summary,
        "failed": summary["failed"] + len(missing),
        "blocked": [f"{page}（{'、'.join(who)}）" for page, who in missing.items()],
    }
