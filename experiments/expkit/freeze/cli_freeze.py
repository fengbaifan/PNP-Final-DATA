"""冻结实验输入清单：表 + 第7/15章原书 + 分类/关系契约（spec §3）。"""
from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

from experiments.expkit.freeze import inputs
FROZEN_TABLES = [
    "relations.csv", "alignment.csv", "mentions.csv", "book-statements.jsonl",
    "entity-candidates.csv", "ku-manifest.csv", "enrichment.jsonl",
    "s2-coverage.csv", "sources.csv", "candidate-backlog.csv", "id-redirects.csv",
]
FROZEN_CONTRACTS = [
    "01-domain/taxonomy-registry.md",
    "01-domain/relation-domain-range.yml",
]
CHAPTERS = [7, 15]


def collect_paths() -> list[Path]:
    paths = [inputs.TABLES_DIR / n for n in FROZEN_TABLES]
    paths += [inputs.REPO_ROOT / n for n in FROZEN_CONTRACTS]
    paths += [inputs.chapter_markdown(c) for c in CHAPTERS]
    missing = [str(p) for p in paths if not p.exists()]
    if missing:
        raise SystemExit(f"缺失输入文件：{missing}")
    return paths


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--frozen-at", default=None, help="ISO 时间；缺省取当前 UTC")
    ap.add_argument("--out", default="experiments/configs/inputs-manifest.json")
    args = ap.parse_args()
    frozen_at = args.frozen_at or dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    manifest = inputs.build_manifest(collect_paths(), frozen_at=frozen_at)
    out = inputs.REPO_ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8", newline="\n")
    problems = inputs.verify_manifest(manifest)
    if problems:
        raise SystemExit(f"verify failed: {problems}")
    print(f"frozen {len(manifest['files'])} files -> {out}; verify=OK")


if __name__ == "__main__":
    main()
