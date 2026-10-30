"""冻结输入的读取、哈希与 manifest 校验（spec §3、§11.2）。"""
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


def build_manifest(paths: list[Path], frozen_at: str) -> dict:
    return {
        "frozen_at": frozen_at,
        "files": [
            {
                "path": (p.relative_to(REPO_ROOT) if p.is_relative_to(REPO_ROOT) else p).as_posix(),
                "bytes": p.stat().st_size,
                "sha256": sha256_file(p),
            }
            for p in paths
        ],
    }


def verify_manifest(manifest: dict, base: Path = REPO_ROOT) -> list[str]:
    problems = []
    for entry in manifest["files"]:
        p = base / entry["path"]
        if not p.exists():
            problems.append(f"{entry['path']}: missing")
            continue
        if sha256_file(p) != entry["sha256"]:
            problems.append(f"{entry['path']}: sha256 mismatch")
    return problems
