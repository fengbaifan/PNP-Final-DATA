"""实验收口完备性门禁（单一真源读取 experiments/configs/matrix.yaml）。

- `Stage2-Run`：校验双模型轨（`runs/<track>/<System>/r<N>*`）轮次完备性、严格 `Ours-*` 打包契约
  与复现元数据 `_meta.json`（含多轮模型版本一致性）；传入 `--full`（或显式提供 `indexes_root` /
  `audit_root` / `windows_root`）时，一并校验 E4 六个排版扰动变体、E3 六个问答条件、检索底座索引、
  E2 五层审计表与两章原文窗口。
- `Stage1-Dryrun`：校验装置空跑在 `output/scores/synth-draft/` 下产出的评分文件齐备性。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments.expkit import matrix, run_bundle
from experiments.expkit.gate import runpack
from experiments.expkit.synth.text_windows import DEFAULT_WINDOWS_DIR

STAGES = ("Stage2-Run", "Stage1-Dryrun")


def _round_dirs(sys_dir: Path) -> dict[str, list[Path]]:
    """run_id 首段 r<N> → 目录列表（协议 r<N>-<date> 与裸 r<N>）。"""
    out: dict[str, list[Path]] = {}
    if not sys_dir.is_dir():
        return out
    for d in sorted(sys_dir.iterdir()):
        if d.is_dir() and not d.name.startswith("_"):
            out.setdefault(d.name.split("-")[0], []).append(d)
    return out


def _check_stage2_run(
    runs_root: Path,
    *,
    tracks: tuple[str, ...] | None = None,
    indexes_root: Path | None = None,
    audit_root: Path | None = None,
    windows_root: Path | None = None,
    full_suite: bool = False,
) -> tuple[list[str], int]:
    """双模型轨完备性、严格 Ours-* 契约、_meta.json 同源性及可选全套实验资产检查。"""
    raw = matrix.load_raw_matrix()
    missing: list[str] = []
    checks = 0
    target_tracks = tracks or matrix.known_tracks()
    for trk in target_tracks:
        expected = matrix.expected_rounds(trk)
        trk_root = runs_root / trk
        for system, rounds in expected.items():
            by_round = _round_dirs(trk_root / system)
            seen_models: set[str] = set()
            for i in range(1, rounds + 1):
                rid = f"r{i}"
                checks += 1
                dirs = by_round.get(rid, [])
                if not dirs:
                    missing.append(f"{trk}/{system}: 第 {i} 轮 run 目录缺失（{rid}，需 {rounds} 轮）")
                    continue
                if len(dirs) > 1:
                    missing.append(
                        f"{trk}/{system}: 第 {i} 轮存在多个冲突目录 {[d.name for d in dirs]}，须保持每轮唯一"
                    )
                for d in dirs:
                    res = runpack.validate(d, strict_ours=run_bundle.is_ours_run(d))
                    for err in res["errors"]:
                        missing.append(f"{trk}/{system}/{d.name}: {err}")
                    meta_file = d / "_meta.json"
                    if not meta_file.is_file():
                        missing.append(f"{trk}/{system}/{d.name}: 缺少复现元数据 _meta.json")
                    else:
                        try:
                            mdata = json.loads(meta_file.read_text(encoding="utf-8"))
                            snap = str(mdata.get("snapshot_id") or mdata.get("model") or "").strip()
                            if snap:
                                seen_models.add(snap)
                        except Exception as exc:
                            missing.append(f"{trk}/{system}/{d.name}: _meta.json 无法解析（{exc}）")
            if len(seen_models) > 1:
                missing.append(f"{trk}/{system}: 多轮 snapshot_id/model 不一致 {sorted(seen_models)}")

    if full_suite or any(p is not None for p in (indexes_root, audit_root, windows_root)):
        for tv in raw.get("e4_perturbations") or ():
            d = runs_root / "E4" / "perturb" / tv
            checks += 1
            if not d.is_dir():
                missing.append(f"E4/perturb/{tv}: run 目录缺失")
                continue
            for f in run_bundle.CORE_FILES:
                checks += 1
                if not (d / f).exists():
                    missing.append(f"E4/perturb/{tv}/{f}: 缺失")

        for cond, cspec in (raw.get("qa_conditions") or {}).items():
            if cspec.get("optional"):
                continue
            checks += 1
            cond_dir = runs_root / "qa" / cond
            answers = list(cond_dir.rglob("answers.csv")) if cond_dir.is_dir() else []
            if not answers:
                missing.append(f"qa/{cond}: answers.csv 缺失（布局 {cond}/{cspec.get('role')}/<run_id>/）")

        if indexes_root is not None:
            for label, name in (raw.get("e3_indexes") or {}).items():
                checks += 1
                if not (indexes_root / name).exists():
                    missing.append(f"索引 {label}（{name}）: 缺失（{indexes_root}）")

        if audit_root is not None:
            for layer in raw.get("audit_layers") or ():
                checks += 1
                if not (audit_root / f"{layer}.csv").exists():
                    missing.append(f"experiments/data/audit/{layer}.csv: 缺失（{audit_root}）")

        if windows_root is not None:
            for ch in (raw.get("evaluation_scope") or {}).get("chapters") or (7, 15):
                checks += 1
                window_csv = windows_root / f"windows-ch{ch}.csv"
                if not window_csv.exists():
                    missing.append(f"{window_csv}: 缺失")

    return missing, checks


def dryrun_expected_files(path: Path | str = matrix.MATRIX_PATH) -> list[str]:
    """Stage1-Dryrun 评分目录下应齐备的文件：matrix.yaml 列出的，加上每个主问答条件各一份裁判汇总。"""
    raw = matrix.load_raw_matrix(Path(path).resolve())
    listed = list(raw.get("dryrun_score_files") or [])
    return listed + [f"e3/judge/{cond}/summary.json" for cond in matrix.main_qa_conditions(path)]


def _check_dryrun(scores_root: Path, version: str = "synth-draft") -> tuple[list[str], int]:
    missing: list[str] = []
    checks = 0
    for f in dryrun_expected_files():
        checks += 1
        if not (scores_root / version / f).exists():
            missing.append(f"experiments/data/output/scores/{version}/{f}: 缺失")
    return missing, checks


def check(
    stage: str,
    runs_root=None,
    scores_root=None,
    indexes_root=None,
    audit_root=None,
    windows_root=None,
    *,
    tracks: tuple[str, ...] | None = None,
    full_suite: bool = False,
) -> dict:
    """stage ∈ {"Stage2-Run", "Stage1-Dryrun"}；返回 {"ok", "missing", "present_count"}。"""
    if stage == "Stage2-Run":
        missing, checks = _check_stage2_run(
            Path(runs_root),
            tracks=tracks,
            indexes_root=Path(indexes_root) if indexes_root is not None else None,
            audit_root=Path(audit_root) if audit_root is not None else None,
            windows_root=Path(windows_root) if windows_root is not None else None,
            full_suite=full_suite,
        )
    elif stage == "Stage1-Dryrun":
        missing, checks = _check_dryrun(Path(scores_root))
    else:
        raise ValueError(f"未知阶段：{stage!r}（可选：{STAGES}）")
    return {"ok": not missing, "missing": missing, "present_count": checks - len(missing)}


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="实验收口完备性门禁（单一真源读取 matrix.yaml）")
    ap.add_argument("--stage", required=True, choices=STAGES)
    ap.add_argument("--runs", default="experiments/data/runs")
    ap.add_argument("--scores", default="experiments/data/output/scores")
    ap.add_argument("--tracks", default=None, help="可选：逗号分隔过滤模型轨（如 deepseek,glm）")
    ap.add_argument("--full", action="store_true", help="Stage2-Run 同时检查 E3/E4/索引/审计表/窗口")
    ap.add_argument("--indexes", default="experiments/.work/index")
    ap.add_argument("--audit", default="experiments/data/audit")
    ap.add_argument("--windows", default=DEFAULT_WINDOWS_DIR, help="原文窗口目录")
    args = ap.parse_args(argv)
    trks = tuple(x.strip() for x in args.tracks.split(",") if x.strip()) if args.tracks else None
    res = check(
        args.stage,
        runs_root=args.runs,
        scores_root=args.scores,
        indexes_root=args.indexes if args.full else None,
        audit_root=args.audit if args.full else None,
        windows_root=args.windows if args.full else None,
        tracks=trks,
        full_suite=args.full,
    )
    for m in res["missing"]:
        print(f"MISSING {m}")
    print(f"stage {args.stage}: ok={res['ok']} present={res['present_count']} missing={len(res['missing'])}")
    raise SystemExit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
