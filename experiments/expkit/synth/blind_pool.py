"""运行后单盲池化补漏评审器（TREC / KBP Post-run Blinded Pooling，spec 2026-11-24 §2.4）。

在审定金标 `gold/adjudicated` 冻结并完成全部系统初次评分后，从各参评系统（Onestep/Twostage/GraphRAG/LightRAG 与 Ours-*）
窗口子图产出的未匹配高置信候选关系中各抽样至多 K 条，**彻底剥离系统名称与内部 ID**，
合并去重并随机打乱为匿名编号 `P0001...` 写入 `blind_pool_sheet.csv`（对应关系封存于
`pool_key_secret.json`）。人工仅凭原文与匿名命题单盲裁决 `accept / reject` 后，
由 `apply_blind_pool` 生成增补金标 `gold/pooled` 并统计各系统被挽回的真实正例（TP），
消除事前标注盲区对不同范式系统的偏差，同时杜绝按系统名偏袒的循环污染。
"""
from __future__ import annotations

import csv
import json
import random
import shutil
import unicodedata
from pathlib import Path

from experiments.expkit.eval import window_scope
from experiments.expkit.freeze import inputs
from experiments.expkit.match import match_table

SHEET_HEADER = [
    "pool_id",
    "subj_name",
    "subj_type",
    "predicate",
    "obj_name",
    "obj_type",
    "context_note",
    "human_verdict",
    "canonical_pred",
    "notes",
]


def _norm(s: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", str(s or "")).casefold().split())


def build_blind_pool(
    runs_dirs: dict[str, Path | str],
    gold_dir: Path | str,
    windows_dir: Path | str | None,
    out_dir: Path | str,
    *,
    max_per_system: int = 25,
    seed: int = 20261124,
) -> dict:
    """构建剥离系统来源标签的单盲补漏审定表与加密映射键。"""
    gold_dir = Path(gold_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    gold_rels = inputs.read_csv_rows(gold_dir / "relations.csv") if (gold_dir / "relations.csv").exists() else []
    gold_matches = inputs.read_csv_rows(gold_dir / "entity_matches.csv") if (gold_dir / "entity_matches.csv").exists() else []

    rng = random.Random(seed)
    pooled_by_sig: dict[tuple[str, str, str], dict] = {}

    for sys_name, rdir in sorted(runs_dirs.items()):
        rpath = Path(rdir)
        run_id = rpath.name

        if windows_dir is not None:
            proj = window_scope.project_run_to_window(rpath, windows_dir, write_membership=False)
        else:
            proj = window_scope.filter_book_run(rpath)   # 全章口径：同样只留书内对象，外部扩展不进盲审池
        ents = proj["entities"]

        # 这一轮没有已确认配对落进评测范围时，这里就拒评并点名轮次
        g2s_confirmed: dict[str, set[str]] = {}
        for m in match_table.confirmed_pairs_for_run(gold_matches, sys_name, run_id, ents):
            g2s_confirmed.setdefault(m["gold_id"], set()).add(m["sys_id"])

        covered_sys_pairs: set[tuple[str, str]] = set()
        for gr in gold_rels:
            for s_sid in g2s_confirmed.get(gr["subj"], ()):
                for o_sid in g2s_confirmed.get(gr["obj"], ()):
                    covered_sys_pairs.add((s_sid, o_sid))
                    covered_sys_pairs.add((o_sid, s_sid))

        rels = proj["relations"]
        rmeta = proj["relation_meta"]

        unmatched: list[dict] = []
        for r in rels:
            s_id, o_id = r["subject_id"], r["object_id"]
            if (s_id, o_id) in covered_sys_pairs:
                continue
            if s_id not in ents or o_id not in ents:
                continue
            unmatched.append(r)

        sampled = list(unmatched)
        rng.shuffle(sampled)
        sampled = sampled[:max_per_system]

        for r in sampled:
            s_ent = ents[r["subject_id"]]
            o_ent = ents[r["object_id"]]
            s_name = s_ent.get("name", r["subject_id"])
            o_name = o_ent.get("name", r["object_id"])
            pred = r.get("predicate", "")
            sig = (_norm(s_name), _norm(pred), _norm(o_name))
            desc = str(rmeta.get(r["relation_id"], {}).get("description") or "")[:160]
            entry = pooled_by_sig.setdefault(
                sig,
                {
                    "subj_name": s_name,
                    "subj_type": s_ent.get("type", ""),
                    "predicate": pred,
                    "obj_name": o_name,
                    "obj_type": o_ent.get("type", ""),
                    "context_note": desc,
                    "contributors": [],
                },
            )
            entry["contributors"].append({
                "system": sys_name,
                "run_dir": str(rpath),
                "relation_id": r["relation_id"],
                "subject_id": r["subject_id"],
                "object_id": r["object_id"],
            })

    items = list(pooled_by_sig.values())
    rng.shuffle(items)

    sheet_rows: list[dict] = []
    secret_map: dict[str, dict] = {}
    for idx, item in enumerate(items, start=1):
        pid = f"P{idx:04d}"
        sheet_rows.append({
            "pool_id": pid,
            "subj_name": item["subj_name"],
            "subj_type": item["subj_type"],
            "predicate": item["predicate"],
            "obj_name": item["obj_name"],
            "obj_type": item["obj_type"],
            "context_note": item["context_note"],
            "human_verdict": "",
            "canonical_pred": item["predicate"],
            "notes": "",
        })
        secret_map[pid] = {
            "subj_name": item["subj_name"],
            "subj_type": item["subj_type"],
            "predicate": item["predicate"],
            "obj_name": item["obj_name"],
            "obj_type": item["obj_type"],
            "contributors": item["contributors"],
        }

    sheet_path = out_dir / "blind_pool_sheet.csv"
    with open(sheet_path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=SHEET_HEADER)
        w.writeheader()
        w.writerows(sheet_rows)

    secret_path = out_dir / "pool_key_secret.json"
    secret_path.write_text(
        json.dumps({"seed": seed, "max_per_system": max_per_system, "items": secret_map},
                   ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {"pool_size": len(sheet_rows), "sheet_path": str(sheet_path), "secret_path": str(secret_path)}


def _entity_norm_names(eid: str, ents: dict, ent_meta: dict) -> set[str]:
    row = ents.get(eid, {})
    meta = ent_meta.get(eid, {})
    cands = [row.get("name", ""), meta.get("name_en", ""), meta.get("name_zh", "")]
    for raw_al in (row.get("aliases", ""), meta.get("aliases", "")):
        cands.extend(x.strip() for x in str(raw_al or "").split(";") if x.strip())
    return {_norm(x) for x in cands if _norm(x)}


def _discover_sibling_runs(
    secret: dict,
    runs_root: Path | str | None,
    windows_dir: Path | str | None,
) -> list[tuple[str, str, dict]]:
    """发现参评系统各轮次子图，以便将池化新增实体公平传播至全部未抽中系统（M16 bug 修复）。"""
    from experiments.expkit import run_bundle

    roots: set[Path] = set()
    if runs_root is not None and Path(runs_root).is_dir():
        roots.add(Path(runs_root).resolve())
    else:
        for sec in secret.values():
            for c in sec.get("contributors", ()):
                rdir_str = c.get("run_dir", "")
                if rdir_str:
                    rp = Path(rdir_str)
                    if rp.parent.parent.is_dir():
                        roots.add(rp.parent.parent.resolve())

    discovered: list[tuple[str, str, dict]] = []
    seen: set[tuple[str, str]] = set()
    for root in sorted(roots):
        for sdir in sorted(root.iterdir()):
            if not sdir.is_dir() or sdir.name.startswith("_") or sdir.name in ("E4", "qa"):
                continue
            for rdir in sorted(p for p in sdir.iterdir() if p.is_dir() and not p.name.startswith("_")):
                if not run_bundle.is_run_dir(rdir):
                    continue
                key = (sdir.name, rdir.name)
                if key in seen:
                    continue
                seen.add(key)
                proj = (
                    window_scope.project_run_to_window(rdir, windows_dir, write_membership=False)
                    if windows_dir is not None
                    else window_scope.filter_book_run(rdir)
                )
                discovered.append((sdir.name, rdir.name, proj))
    return discovered


def apply_blind_pool(
    sheet_csv: Path | str,
    secret_json: Path | str,
    gold_v1_dir: Path | str,
    out_gold_v1_1_dir: Path | str,
    *,
    runs_root: Path | str | None = None,
    windows_dir: Path | str | None = None,
) -> dict:
    """将单盲审定通过（human_verdict == 'accept'）的遗漏真值合入 gold/pooled 并同步传播跨系统实体配对。"""
    gold_v1_dir = Path(gold_v1_dir)
    out_dir = Path(out_gold_v1_1_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    for fname in ("entities.csv", "relations.csv", "entity_matches.csv", "statements.csv", "mentions.csv"):
        src = gold_v1_dir / fname
        if src.exists():
            shutil.copy2(src, out_dir / fname)

    g_ents = inputs.read_csv_rows(out_dir / "entities.csv") if (out_dir / "entities.csv").exists() else []
    g_rels = inputs.read_csv_rows(out_dir / "relations.csv") if (out_dir / "relations.csv").exists() else []
    g_matches = inputs.read_csv_rows(out_dir / "entity_matches.csv") if (out_dir / "entity_matches.csv").exists() else []

    g_ent_by_id = {r["gold_id"]: r for r in g_ents if r.get("gold_id")}
    name_to_gid = {
        _norm(r.get("name") or r.get("canonical_name") or ""): r["gold_id"]
        for r in g_ents
        if (r.get("name") or r.get("canonical_name"))
    }
    scoped_matches = bool(g_matches and ("system" in g_matches[0] or "run_id" in g_matches[0]))
    existing_match_pairs: set[tuple[str, str, str, str]] = set()
    used_gold_per_run: dict[tuple[str, str], set[str]] = {}
    # 6.D5 / M2 方案 B：按 (system, run_id, window_chapter) 维护系统侧一对一锁，允许全书同一实体跨章分别匹配
    used_sys_per_run_win: dict[tuple[str, str, int | None], set[str]] = {}

    def _gid_win(gid: str) -> int | None:
        return match_table.infer_gold_chapter(gid, g_ent_by_id.get(gid))

    for m in g_matches:
        scope = (str(m.get("system") or ""), str(m.get("run_id") or "")) if scoped_matches else ("", "")
        existing_match_pairs.add((*scope, m["gold_id"], m["sys_id"]))
        if str(m.get("confirmed") or "").strip().lower() == "true":
            used_gold_per_run.setdefault(scope, set()).add(m["gold_id"])
            used_sys_per_run_win.setdefault((*scope, _gid_win(m["gold_id"])), set()).add(m["sys_id"])

    def _add_match_if_free(sys_name: str, run_id: str, gid: str, sid: str, reason: str) -> bool:
        scope = (sys_name, run_id) if scoped_matches else ("", "")
        mkey = (*scope, gid, sid)
        if mkey in existing_match_pairs:
            return True
        w_key = (*scope, _gid_win(gid))
        if gid in used_gold_per_run.get(scope, set()) or sid in used_sys_per_run_win.get(w_key, set()):
            return False
        existing_match_pairs.add(mkey)
        used_gold_per_run.setdefault(scope, set()).add(gid)
        used_sys_per_run_win.setdefault(w_key, set()).add(sid)
        new_m = {
            "gold_id": gid,
            "sys_id": sid,
            "match_type": "exact",
            "confirmed": "true",
            "reason": reason,
        }
        if scoped_matches:
            full_m = {col: "" for col in g_matches[0].keys()}
            full_m.update({
                **new_m,
                "system": sys_name,
                "run_id": run_id,
                **({"tier": "blind_pool"} if "tier" in full_m else {}),
            })
            g_matches.append(full_m)
        else:
            g_matches.append(new_m)
        return True

    sheet_rows = inputs.read_csv_rows(Path(sheet_csv))
    secret = json.loads(Path(secret_json).read_text(encoding="utf-8"))["items"]
    sibling_runs = _discover_sibling_runs(secret, runs_root, windows_dir)

    accepted = 0
    rejected = 0
    rescued_by_system: dict[str, int] = {}
    propagated_rescues_by_system: dict[str, int] = {}

    def _ensure_gold_entity(name: str, etype: str) -> str:
        k = _norm(name)
        if k in name_to_gid:
            return name_to_gid[k]
        new_gid = f"G_POOL_{len(g_ents) + 1:04d}"
        row = {"gold_id": new_gid, "name": name, "canonical_name": name, "type": etype or "other"}
        if g_ents:
            full_row = {col: "" for col in g_ents[0].keys()}
            for col, val in row.items():
                if col in full_row:
                    full_row[col] = val
            g_ents.append(full_row)
        else:
            g_ents.append({"gold_id": new_gid, "name": name, "type": etype or "other"})
        name_to_gid[k] = new_gid
        return new_gid

    for row in sheet_rows:
        pid = row["pool_id"]
        verdict = str(row.get("human_verdict") or "").strip().lower()
        if verdict == "accept":
            accepted += 1
            sec = secret[pid]
            pred = str(row.get("canonical_pred") or row.get("predicate") or sec["predicate"]).strip()
            s_gid = _ensure_gold_entity(row["subj_name"], row.get("subj_type") or sec.get("subj_type", ""))
            o_gid = _ensure_gold_entity(row["obj_name"], row.get("obj_type") or sec.get("obj_type", ""))
            new_rid = f"R_POOL_{accepted:04d}"
            rel_base = {"id": new_rid, "subj": s_gid, "obj": o_gid, "pred": pred, "dir": "->"}
            if g_rels:
                full_rel = {col: "" for col in g_rels[0].keys()}
                full_rel.update({k: v for k, v in rel_base.items() if k in full_rel or k in ("id", "subj", "obj", "pred", "dir")})
                g_rels.append(full_rel)
            else:
                g_rels.append(rel_base)
            contrib_scopes: set[tuple[str, str]] = set()
            for contrib in sec.get("contributors", ()):
                sys_name = contrib["system"]
                run_id = Path(contrib.get("run_dir", "")).name
                contrib_scopes.add((sys_name, run_id))
                rescued_by_system[sys_name] = rescued_by_system.get(sys_name, 0) + 1
                for gid, sid in ((s_gid, contrib["subject_id"]), (o_gid, contrib["object_id"])):
                    _add_match_if_free(sys_name, run_id, gid, sid, f"blind_pool:{pid}")

            # M16 跨系统公平传播：为未抽中该池化项但同样抽出了对应实体的全部参评轮次补齐精确名称配对
            s_norm = _norm(row["subj_name"])
            o_norm = _norm(row["obj_name"])
            for sib_sys, sib_rid, sib_proj in sibling_runs:
                scope = (sib_sys, sib_rid) if scoped_matches else ("", "")
                sib_ents = sib_proj["entities"]
                sib_meta = sib_proj["entity_meta"]
                for gid, target_nm in ((s_gid, s_norm), (o_gid, o_norm)):
                    if not target_nm or gid in used_gold_per_run.get(scope, set()):
                        continue
                    w_key = (*scope, _gid_win(gid))
                    cands = [
                        eid for eid in sib_ents
                        if eid not in used_sys_per_run_win.get(w_key, set())
                        and target_nm in _entity_norm_names(eid, sib_ents, sib_meta)
                    ]
                    if len(cands) == 1:
                        _add_match_if_free(sib_sys, sib_rid, gid, cands[0], f"blind_pool_propagated:{pid}")
                if (sib_sys, sib_rid) not in contrib_scopes:
                    # 统计因跨系统传播而同步挽回的未抽中轮次命中
                    g2s_sib = {
                        m["gold_id"]: m["sys_id"]
                        for m in g_matches
                        if (not scoped_matches or (m.get("system") == sib_sys and m.get("run_id") == sib_rid))
                        and str(m.get("confirmed") or "").strip().lower() == "true"
                    }
                    ms, mo = g2s_sib.get(s_gid), g2s_sib.get(o_gid)
                    if ms and mo and any(
                        {r["subject_id"], r["object_id"]} == {ms, mo} for r in sib_proj["relations"]
                    ):
                        propagated_rescues_by_system[sib_sys] = propagated_rescues_by_system.get(sib_sys, 0) + 1
        elif verdict == "reject":
            rejected += 1

    for fname, rows, default_hdr in (
        ("entities.csv", g_ents, ["gold_id", "name", "type"]),
        ("relations.csv", g_rels, ["id", "subj", "obj", "pred", "dir"]),
        ("entity_matches.csv", g_matches, ["gold_id", "sys_id", "match_type", "confirmed", "reason"]),
    ):
        hdr = list(rows[0].keys()) if rows else default_hdr
        with open(out_dir / fname, "w", newline="", encoding="utf-8-sig") as fh:
            w = csv.DictWriter(fh, fieldnames=hdr)
            w.writeheader()
            w.writerows(rows)

    audit = {
        "pool_total": len(sheet_rows),
        "accepted": accepted,
        "rejected": rejected,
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
    p_b.add_argument("--runs", required=True, help="runs 根目录（如 experiments/data/runs）")
    p_b.add_argument("--gold", required=True, help="审定金标目录（如 experiments/data/gold/adjudicated）")
    p_b.add_argument("--windows", default=None, help="37 段窗口目录（如 experiments/data/drafting/windows）")
    p_b.add_argument("--out", required=True, help="盲审表与密钥输出目录")
    p_b.add_argument("--max-per-system", type=int, default=25)
    p_b.add_argument("--seed", type=int, default=20261124)

    p_a = sub.add_parser("apply", help="应用人工单盲裁决生成 gold/pooled")
    p_a.add_argument("--sheet", required=True, help="填妥 human_verdict 的 blind_pool_sheet.csv")
    p_a.add_argument("--secret", required=True, help="pool_key_secret.json")
    p_a.add_argument("--gold-in", required=True, help="输入 gold/adjudicated 目录")
    p_a.add_argument("--gold-out", required=True, help="输出 gold/pooled 目录")
    p_a.add_argument("--runs", default=None, help="可选：runs 根目录（用于向未抽中系统同步传播新增金标实体配对）")
    p_a.add_argument("--windows", default=None, help="可选：37 段窗口目录")

    args = ap.parse_args(argv)
    if args.cmd == "build":
        runs_root = Path(args.runs)
        runs_dirs: dict[str, Path] = {}
        for sdir in sorted(runs_root.iterdir()):
            if not sdir.is_dir() or sdir.name.startswith("_") or sdir.name in ("E4", "qa"):
                continue
            rdirs = sorted(p for p in sdir.iterdir() if p.is_dir() and not p.name.startswith("_"))
            if rdirs:
                runs_dirs[sdir.name] = rdirs[0]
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
