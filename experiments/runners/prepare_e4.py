"""E4 稳定性实验自包含沙箱组装脚本（与 prepare_ours.py 同构，落实 e4-runs.md）。

用法（仓库根）：
    python -m experiments.runners.prepare_e4 [--from-worktree] [--date YYYYMMDD]

一键在 `experiments/.work/e4/` 下组装全部 10 个隔离沙箱：
- `repeat/r1-<date> .. r3-<date>`：冻结原始 `07_CHP-7.md` + 规则快照（无联网纯书内 S2+S3，
  r1 同步导出 entities.csv / relations.csv 作扰动基线）；
- `perturb/{reflow,headers,footnotes}-{p1,p2}`：调用 `expkit.stability.perturb.transform`
  生成确定性扰动版 `07_CHP-7.md` 写入沙箱（不放入原始未扰动文本，杜绝偷看原行号）；
- `crossmodel/r1-<date>`：同 `repeat`，指定 `e4_cross` 异源模型执行。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tarfile
import io
from datetime import datetime, timezone
from pathlib import Path

from experiments.expkit.stability import perturb
from experiments.runners import prepare_ours

REPO = prepare_ours.REPO
E4_WORK = REPO / "experiments" / ".work" / "e4"
BASE = E4_WORK / "_base"
E4_PROTO = REPO / "experiments" / "protocols" / "e4-runs.md"

E4_WHITELIST = [
    ".agents",
    "01-domain",
    "02-sources/02-Markdown/07_CHP-7.md",
]
PERTURB_SPECS = [
    ("reflow", "p1"), ("reflow", "p2"),
    ("headers", "p1"), ("headers", "p2"),
    ("footnotes", "p1"), ("footnotes", "p2"),
]


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _extract_base(from_worktree: bool) -> None:
    if BASE.exists():
        shutil.rmtree(BASE)
    if from_worktree:
        BASE.mkdir(parents=True)
        for rel in E4_WHITELIST:
            src = REPO / rel
            dst = BASE / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
        return
    r = subprocess.run(
        ["git", "-C", str(REPO), "archive", prepare_ours.PIN, "--", *E4_WHITELIST],
        capture_output=True,
    )
    if r.returncode != 0:
        sys.exit(f"[abort] git archive 失败：{r.stderr.decode(errors='replace')}")
    BASE.mkdir(parents=True)
    with tarfile.open(fileobj=io.BytesIO(r.stdout)) as tf:
        tf.extractall(BASE, filter="data")


def _agents_md(group: str, slot: str, cost_system: str, extra_task: str) -> str:
    return f"""# E4 稳定性隔离沙箱（{group}/{slot}）

这是 E4 稳定性实验的自包含运行沙箱。本文件具有最高优先级。

## 硬约束

1. 本地文件读写严格限于本沙箱目录内，严禁访问主仓库、金标或任何兄弟轮次目录。
2. **全程闭卷离线执行**：不调用任何外部网页/数据库搜索工具（E4 专职测量书内协议与排版扰动稳定性）。
3. 唯一输入源文为 `02-sources/02-Markdown/07_CHP-7.md`，规则依据为本目录 `.agents/` 与 `01-domain/` 快照。
4. 最终产物写本目录根，中间过程写 `work/`；`cost.jsonl` 中 `system` 字段必填 `"{cost_system}"`。

## 本轮任务

{extra_task}
"""


def assemble_all(
    *,
    date_tag: str,
    from_worktree: bool = False,
    include_legacy_groups: bool = False,
) -> list[Path]:
    full_manifest = json.loads(prepare_ours.FULL_MANIFEST.read_text(encoding="utf-8"))
    expected_ch7 = next(
        e["sha256"] for e in full_manifest["files"]
        if e["path"] == "02-sources/02-Markdown/07_CHP-7.md"
    )
    _extract_base(from_worktree=from_worktree)
    ch7_base = BASE / "02-sources/02-Markdown/07_CHP-7.md"
    raw_text = ch7_base.read_text(encoding="utf-8")
    if prepare_ours.sha256_file(ch7_base) != expected_ch7:
        shutil.rmtree(BASE, ignore_errors=True)
        sys.exit("[abort] 07_CHP-7.md 哈希与 inputs-manifest.json 不符")

    created: list[Path] = []

    # 先算出全部扰动文本并逐个核对确实改动了原文，再拷贝沙箱：任何一种扰动对冻结原文是空操作时
    # 立即中止、不留半成品。否则对应沙箱照常生成，拿到的却是未扰动原文，白跑一轮还浑然不觉。
    perturbed_texts: dict[str, str] = {}
    for tname, ver in PERTURB_SPECS:
        slot = f"{tname}-{ver}"
        p_text = perturb.transform(tname, ver, raw_text)
        if p_text == raw_text:
            shutil.rmtree(BASE, ignore_errors=True)
            sys.exit(f"[abort] 扰动 {slot} 没有改变第 7 章文本（空操作），已中止，未生成任何沙箱")
        perturbed_texts[slot] = p_text

    def _init_box(rel_dir: str) -> Path:
        box = E4_WORK / rel_dir
        if box.exists():
            sys.exit(f"[abort] E4 沙箱已存在：{box}")
        shutil.copytree(BASE, box)
        (box / "work").mkdir(exist_ok=True)
        shutil.copy(E4_PROTO, box / "PROTOCOL.md")
        return box

    # 2026-11-27 全局减负整合（议题 4）：默认仅生成 6 个排版中性扰动沙箱；
    # 交付物重复稳定性直接复用 E1 Ours-Full ×3，跨模型协议验证由 E1 双模型主表（6.D1）承载。
    if include_legacy_groups:
        for i in range(1, 4):
            rid = f"r{i}-{date_tag}"
            box = _init_box(f"repeat/{rid}")
            extra = (
                "对第 7 章执行书内 S2+S3，在运行目录根产出 `mentions.csv`、`statements.csv`、"
                "`identity-groups.csv`、`relation-candidates.csv`、"
                "`entities.csv`（书内实体，供扰动基线比对）、`relations.csv`（书内 formal 关系，供扰动基线比对）、"
                "`cost.jsonl` 与 `_meta.json`。"
            )
            (box / "AGENTS.md").write_text(_agents_md("repeat", rid, "E4-repeat", extra), encoding="utf-8")
            (box / "PROVENANCE.json").write_text(json.dumps({
                "group": "repeat", "run_id": rid, "source_sha256": expected_ch7,
                "prepared_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            created.append(box)

    # perturb ×6（写入扰动文本，彻底覆盖未扰动原文）
    for tname, ver in PERTURB_SPECS:
        slot = f"{tname}-{ver}"
        box = _init_box(f"perturb/{slot}")
        p_text = perturbed_texts[slot]
        p_bytes = p_text.encode("utf-8")
        (box / "02-sources/02-Markdown/07_CHP-7.md").write_bytes(p_bytes)
        extra = (
            f"本目录 `07_CHP-7.md` 已施加确定性中性扰动 `{slot}`。对第 7 章执行书内抽取，"
            "在运行目录根产出 `entities.csv`、`relations.csv`、`cost.jsonl` 与 `_meta.json`。"
        )
        (box / "AGENTS.md").write_text(_agents_md("perturb", slot, "E4-perturb", extra), encoding="utf-8")
        (box / "PROVENANCE.json").write_text(json.dumps({
            "group": "perturb", "transform": tname, "variant": ver,
            "base_ch7_sha256": expected_ch7,
            "perturbed_ch7_sha256": _sha256_bytes(p_bytes),
            "prepared_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        created.append(box)

    if include_legacy_groups:
        cm_id = f"r1-{date_tag}"
        box = _init_box(f"crossmodel/{cm_id}")
        extra = (
            "使用 `models.json` 中配置的异源模型角色 `e4_cross` 对第 7 章执行书内 S2+S3，"
            "在运行目录根产出 `mentions.csv`、`statements.csv`、`identity-groups.csv`、"
            "`relation-candidates.csv`、`cost.jsonl` 与 `_meta.json`。"
        )
        (box / "AGENTS.md").write_text(_agents_md("crossmodel", cm_id, "E4-crossmodel", extra), encoding="utf-8")
        (box / "PROVENANCE.json").write_text(json.dumps({
            "group": "crossmodel", "run_id": cm_id, "role": "e4_cross",
            "source_sha256": expected_ch7,
            "prepared_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        created.append(box)

    shutil.rmtree(BASE, ignore_errors=True)
    return created


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="组装 E4 排版中性扰动 6 个隔离沙箱（可选 --include-legacy-groups）")
    ap.add_argument("--from-worktree", action="store_true", help="从当前工作树而非 git archive 提取规则快照")
    ap.add_argument("--date", default=datetime.now().strftime("%Y%m%d"), help="轮次日期后缀 YYYYMMDD")
    ap.add_argument("--include-legacy-groups", action="store_true",
                    help="可选：额外生成旧版 repeat×3 与 crossmodel×1 中间表沙箱")
    args = ap.parse_args(argv)
    boxes = assemble_all(
        date_tag=args.date,
        from_worktree=args.from_worktree,
        include_legacy_groups=args.include_legacy_groups,
    )
    for b in boxes:
        print(f"ok  {b.relative_to(REPO)}")
    print(f"done ({len(boxes)} E4 sandboxes)")


if __name__ == "__main__":
    main()
