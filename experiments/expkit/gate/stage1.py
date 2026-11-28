"""Stage1-Run / Stage1-Dryrun 完备性检查器：真实执行与空跑评分的编排门槛。

check(stage, ...) 以 configs/stage1-manifest.json 为期待清单做存在性检查：
- Stage1-Run：各参评系统期待轮数（run_id 首段 r<N> 计轮），run 目录走
  runpack.validate（报错按 missing 计；Ours-* 目录自动按严格口径校验，与评分层同一口径）；E4 三组（repeat r1–r3 / crossmodel
  r1 四集 CSV，目录名同样按 r<N> 前缀认领；perturb 六目录 p1/p2）与 E3 问答六条件作答目录只验产物存在；
  索引、审计抽样表五层（experiments/data/audit/）+ 原文窗口两章
  （experiments/data/drafting/windows/）。
- Stage1-Dryrun：experiments/data/output/scores/<version>/ 下必备文件清单指向各评分器真实产物路径。
输出 {"ok", "missing", "present_count"}；CLI 退出码非 0 当 ok=False。
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments.expkit import run_bundle
from experiments.expkit.gate import runpack

MANIFEST = Path(__file__).resolve().parents[2] / "configs" / "stage1-manifest.json"
STAGES = ("Stage1-Run", "Stage1-Dryrun", "Stage2-Run")


def _load() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def _round_dirs(sys_dir: Path) -> dict[str, list[Path]]:
    """run_id 首段 r<N> → 目录列表（协议 r<N>-<date> 与裸 r<N> 兼容）。"""
    out: dict[str, list[Path]] = {}
    if not sys_dir.is_dir():
        return out
    for d in sorted(sys_dir.iterdir()):
        if d.is_dir() and not d.name.startswith("_"):
            out.setdefault(d.name.split("-")[0], []).append(d)
    return out


def _check_run(cfg: dict, runs_root: Path, indexes_root: Path,
               audit_root: Path, drafting_root: Path) -> tuple[list[str], int]:
    missing: list[str] = []
    checks = 0
    for system, rounds in cfg["system_rounds"].items():
        by_round = _round_dirs(runs_root / system)
        for i in range(1, rounds + 1):
            rid = f"r{i}"
            checks += 1
            dirs = by_round.get(rid, [])
            if not dirs:
                missing.append(f"{system}: 第 {i} 轮 run 目录缺失（{rid}，需 {rounds} 轮）")
                continue
            for d in dirs:
                # Ours-* 目录自动按严格口径校验（与评分层同一口径）：缺旁路表的轮次在收口这一步就报出来，
                # 不必依赖“拷回前手工跑一遍 runpack --strict-ours”这一步不被遗漏
                res = runpack.validate(d, strict_ours=run_bundle.is_ours_run(d))
                for err in res["errors"]:
                    missing.append(f"{system}/{d.name}: {err}")

    e4 = cfg["e4"]
    for grp in ("repeat", "crossmodel"):
        if grp not in e4:
            continue
        spec = e4[grp]
        # 目录名与 E1 各系统同口径：按 r<N> 前缀认领（prepare_e4 生成的是 r<N>-<日期>）
        by_round = _round_dirs(runs_root / "E4" / grp)
        for i in range(1, spec["rounds"] + 1):
            rid = f"r{i}"
            dirs = by_round.get(rid, [])
            checks += 1
            if not dirs:
                missing.append(f"E4/{grp}/{rid}: run 目录缺失（{rid} 或 {rid}-<日期>，需 {spec['rounds']} 轮）")
                continue
            for d in dirs:
                for f in spec["files"]:
                    checks += 1
                    if not (d / f).exists():
                        missing.append(f"E4/{grp}/{d.name}/{f}: 缺失")
    for tv in e4["perturb"]["dirs"]:
        d = runs_root / "E4" / "perturb" / tv
        checks += 1
        if not d.is_dir():
            missing.append(f"E4/perturb/{tv}: run 目录缺失")
            continue
        for f in e4["perturb"]["files"]:
            checks += 1
            if not (d / f).exists():
                missing.append(f"E4/perturb/{tv}/{f}: 缺失")

    for cond, role in cfg["qa_conditions"].items():
        checks += 1
        cond_dir = runs_root / "qa" / cond
        answers = list(cond_dir.rglob("answers.csv")) if cond_dir.is_dir() else []
        if not answers:
            missing.append(f"qa/{cond}: answers.csv 缺失（布局 {cond}/{role}/<run_id>/）")

    for name in cfg["indexes"]:
        checks += 1
        if not (indexes_root / name).exists():
            missing.append(f"索引 {name}: 缺失（{indexes_root}）")
    for layer in cfg["audit_layers"]:
        checks += 1
        if not (audit_root / f"{layer}.csv").exists():
            missing.append(f"experiments/data/audit/{layer}.csv: 缺失（{audit_root}）")
    for ch in cfg["window_chapters"]:
        checks += 1
        if not (drafting_root / "windows" / f"windows-ch{ch}.csv").exists():
            missing.append(f"experiments/data/drafting/windows/windows-ch{ch}.csv: 缺失（{drafting_root}）")
    return missing, checks


def _check_dryrun(cfg: dict, scores_root: Path) -> tuple[list[str], int]:
    missing: list[str] = []
    checks = 0
    for f in cfg["files"]:
        checks += 1
        if not (scores_root / cfg["version"] / f).exists():
            missing.append(f"experiments/data/output/scores/{cfg['version']}/{f}: 缺失")
    return missing, checks


def _check_stage2_run(
    runs_root: Path,
    tracks: tuple[str, ...] | None = None,
) -> tuple[list[str], int]:
    """Stage2-Run 双模型分层完备性与同源元数据检查（读取 matrix.yaml）。"""
    from experiments.expkit import matrix

    missing: list[str] = []
    checks = 0
    target_tracks = tracks or matrix.known_tracks()
    for trk in target_tracks:
        expected = matrix.expected_stage2_rounds(trk)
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
    return missing, checks


def check(stage: str, runs_root=None, scores_root=None, indexes_root=None,
          audit_root=None, drafting_root=None, *, tracks: tuple[str, ...] | None = None) -> dict:
    """stage ∈ {"Stage1-Run", "Stage1-Dryrun", "Stage2-Run"}；返回 {"ok", "missing", "present_count"}。"""
    manifest = _load()
    if stage == "Stage1-Run":
        missing, checks = _check_run(manifest["Stage1-Run"], Path(runs_root),
                                     Path(indexes_root), Path(audit_root),
                                     Path(drafting_root))
    elif stage == "Stage1-Dryrun":
        missing, checks = _check_dryrun(manifest["Stage1-Dryrun"], Path(scores_root))
    elif stage == "Stage2-Run":
        missing, checks = _check_stage2_run(Path(runs_root), tracks=tracks)
    else:
        raise ValueError(f"未知阶段：{stage}")
    return {"ok": not missing, "missing": missing, "present_count": checks - len(missing)}


def main() -> None:
    ap = argparse.ArgumentParser(description="Stage1-Run / Stage1-Dryrun 完备性检查（编排门槛）")
    ap.add_argument("--stage", required=True, choices=STAGES)
    ap.add_argument("--runs", default="experiments/data/runs")
    ap.add_argument("--scores", default="experiments/data/output/scores")
    ap.add_argument("--indexes", default="experiments/.work/index")
    ap.add_argument("--audit", default="experiments/data/audit")
    ap.add_argument("--drafting", default="experiments/data/drafting")
    args = ap.parse_args()
    res = check(args.stage, runs_root=args.runs, scores_root=args.scores,
                indexes_root=args.indexes, audit_root=args.audit,
                drafting_root=args.drafting)
    for m in res["missing"]:
        print(f"MISSING {m}")
    print(f"stage {args.stage}: ok={res['ok']} "
          f"present={res['present_count']} missing={len(res['missing'])}")
    raise SystemExit(0 if res["ok"] else 1)


if __name__ == "__main__":
    main()
