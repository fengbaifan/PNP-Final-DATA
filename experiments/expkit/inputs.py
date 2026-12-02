"""仓库里固定位置的东西与最基本的文件读写。

这里放的是全装置都要用的几样：仓库根、知识表目录、原书目录各在哪里；csv 与 jsonl 怎么读、csv 怎么写；
文件哈希怎么算；某一章的整章原书是哪个文件。它只描述位置和读法，不核对内容与哪个版本一致——
迭代期不钉版本，版本以仓库的 tag 为准（见 experiments/README.md「版本、复现与数据入库」）。
"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
TABLES_DIR = REPO_ROOT / "04-knowledge" / "tables"
MARKDOWN_DIR = REPO_ROOT / "02-sources" / "02-Markdown"


def read_csv_rows(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def write_csv_rows(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    """按给定的列顺序写出 CSV（带 BOM，Excel 打开中文不乱码）；行里多出的键不写，缺的键留空。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def read_jsonl(path: Path) -> list[dict]:
    out = []
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def chapter_markdown(chapter: int) -> Path:
    """整章主文件（如 07_CHP-7.md）；_intro/_sec_* 分节文件不属于整章输入。"""
    exact = MARKDOWN_DIR / f"{chapter:02d}_CHP-{chapter}.md"
    if not exact.exists():
        siblings = sorted(p.name for p in MARKDOWN_DIR.glob(f"*CHP-{chapter}*.md"))
        raise FileNotFoundError(f"缺整章文件 {exact}；目录内有：{siblings}")
    return exact
