"""Build the offline E2 reviewer. No checkout, dependency install or writes to knowledge tables."""
from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import io
import json
import re
import subprocess
from collections import Counter
from functools import lru_cache
from pathlib import Path, PurePosixPath

import yaml

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
# The five experiment sheets use the snapshot before the two branches diverged.
# The names, segments and sources below did not change on the experiments side.
BASE = "0908338be8fa8364767387896bc167e5c5ba6b66"
REV = "91630ef52fb9c026c6c49615741ecab0f8dcf4ec"
SAMPLE_SHA256 = "31af32ccea6b5330583b1e63ffe08b56665aad5d0ff569f54830cc1742dddc0a"
ORDER = ("statements", "relations", "entities", "decisions", "fields")
TABLES = "04-knowledge/tables/"
AUDIT = "experiments/data/audit/"


def git_text(ref, path):
    raw = subprocess.check_output(
        ["git", "show", f"{ref}:{path}"], cwd=REPO
    )
    if path.endswith("/03-2-Index-CSV/A.csv"):
        return raw.decode("cp1252")  # same damaged index bytes as build_entity_candidates.py
    return raw.decode("utf-8-sig")


def rows(content):
    return list(csv.DictReader(io.StringIO(content, newline="")))


def index_by(items, key):
    result = {r[key]: r for r in items}
    if len(items) != len(result) or "" in result:
        raise ValueError(f"Duplicate or empty key {key}")
    return result


def unpack(s):
    return ast.literal_eval(s) if s else []


def norm(s):
    return " ".join(s.split())


def serial(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


@lru_cache(maxsize=None)
def source(path):
    if not path.startswith("02-sources/02-Markdown/") or ".." in PurePosixPath(path).parts:
        return []
    return git_text(BASE, path).splitlines()


def lines(path, start, end, extra=0):
    text = source(path.replace("\\", "/"))
    if not start or not text or not (0 < start <= end <= len(text)):
        return ""
    return "\n".join(text[max(0, start - 1 - extra):end + extra]).strip()


def numbered_ranges(s):
    match = re.search(r"(?i)(?:\blines?\s*|\bL\s*|行\s*)(\d+)(?:\s*[-–—~]\s*L?(\d+))?", s)
    if match:
        return int(match[1]), int(match[2] or match[1])
    return 0, 0


@lru_cache(maxsize=None)
def index_csv(name):
    if not re.fullmatch(r"[A-Za-z0-9.，_-]+\.csv", name):
        return []
    return rows(git_text(BASE, "02-sources/03-Index/03-2-Index-CSV/" + name))


def evidence_for_candidate(c, segs, ku_by_path):
    ref = c.get("candidate_source_ref", "")
    details = {}
    if c.get("index_entry_id"):
        file, _, row = c["index_entry_id"].partition("#")
        if row.isdigit() and int(row) < len(index_csv(file)):
            data = index_csv(file)[int(row)]
            details.update(cite="原书索引 · " + c["index_entry_id"],
                           excerpt=" · ".join(v for v in data.values() if v))
    elif ref.startswith("04-knowledge/") and ref in ku_by_path:
        record = ku_by_path[ref]
        details.update(cite="知识元登记 · " + record["card_path"],
                       excerpt=record["canonical_name"] + "  " + record["name_en"])
    else:
        seg, _, anchor = ref.partition("#")
        if seg in segs:
            s = segs[seg]
            a, b = numbered_ranges(anchor)
            if not a:
                a, b = int(s["line_start"]), int(s["line_end"])
            path = s["source_file"]
            if seg.startswith("chp-1:") and (a < s["line_start"] or b > s["line_end"]):
                path = "02-sources/02-Markdown/01_CHP-1.md"
            excerpt = lines(path, a, b)
            if excerpt:
                details.update(cite=f"{Path(path).name} · L{a}–{b}", excerpt=excerpt,
                               context=lines(path, a, b, 1))
    return details


def field_sources(records):
    """Resolve S numbers only inside the corresponding immutable KU card."""
    paths = list(dict.fromkeys("04-knowledge/" + r["ku_id"] + ".md" for r in records))
    specs = "".join(f"{BASE}:{p}\n" for p in paths).encode()
    output = io.BytesIO(subprocess.check_output(["git", "cat-file", "--batch"], cwd=REPO, input=specs))
    sources = {}
    for path in paths:
        header = output.readline().split()
        if len(header) != 3 or header[1] != b"blob":
            raise ValueError(f"Missing card: {path}")
        body = output.read(int(header[2])).decode("utf-8-sig").replace("\r\n", "\n")
        output.readline()
        front = yaml.safe_load(body.split("\n---", 1)[0].strip())
        sources[path] = front.get("sources", [])
    return sources


def field_evidence(row, sources, citations):
    refs, unresolved = [], []
    for key in re.findall(r"S(\d+)", row["source_ref"]):
        n = int(key)
        if n < 1 or n > len(sources):
            unresolved.append("S" + key)
            continue
        item = sources[n-1]
        if item.get("citation") not in citations:
            unresolved.append("S" + key)
            continue
        loc = item.get("evidence_ref") or {}
        where = loc.get("source_file") or ""
        a, b = numbered_ranges(str(loc.get("source_span") or ""))
        sample = lines(where, a, b) if a else ""
        quotes = [q["text"] for q in item.get("original_quotes") or [] if isinstance(q, dict) and q.get("text")]
        refs.append(dict(label="S" + key, location=str(item.get("location") or ""),
                         span=str(loc.get("source_span") or ""), file=where,
                         text=sample, quotes=[] if sample else quotes))
    return dict(refs=refs, unresolved=unresolved)


def extra_passages(path, span, cited, first):
    """Show disjoint lines as separate excerpts, without guessing cross-chapter filenames."""
    passages, seen = [], [norm(first)]

    def add(file, a, b):
        text = lines(file, a, b)
        if text and not any(norm(text) in old for old in seen):
            seen.append(norm(text))
            passages.append({"file": Path(file).name, "lines": f"L{a}–{b}", "text": text})

    for sid in re.findall(r"\bst-[a-zA-Z0-9_-]+", span):
        if sid in cited:
            st = cited[sid]
            q = st["qualifiers"]
            add(st["source_file"], q["source_line_start"], q["source_line_end"])
    same_file = re.match(r"(?i)lines?\s+([\d\s,–—-]+)", span)
    if same_file:
        for part in same_file[1].split(",")[1:]:
            a, b = numbered_ranges("lines " + part.strip())
            add(path, a, b)
    return passages


def prepare(read):
    specs = json.loads(read("experiments/configs/layers.json"))["layers"]
    enums = json.loads(read("experiments/configs/preannotate.json"))
    meta = json.loads(read(AUDIT + "_meta.json"))
    cases = {}
    for k in ORDER:
        data = rows(read(AUDIT + k + ".csv"))
        fields = set(specs[k]["adjudication_fields"])
        if len(data) != meta["layers"][k]["sampled"] or set(enums[k]) != fields:
            raise ValueError(f"Sheet/config mismatch for {k}")
        if any(r.get(f) != "" for r in data for f in fields):
            raise ValueError("Expected unlabelled sample rows, never expose existing decisions")
        cases[k] = index_by(data, specs[k]["id"])
    gloss = dict(re.findall(r"(?ms)^  ([a-z_]+):\n(?:    [^\n]*\n)*?    gloss_zh: ([^\n]+)", read("01-domain/relation-domain-range.yml")))
    kus = rows(git_text(BASE, TABLES + "ku-manifest.csv"))
    ku_by_path = {k["card_path"]: k for k in kus}
    labels = {k["ku_id"]: k["canonical_name"] or k["name_en"] for k in kus}
    candidates = index_by(rows(git_text(BASE, TABLES + "entity-candidates.csv")), "candidate_id")
    segs = {r["segment_id"]: r for r in map(json.loads, git_text(BASE, TABLES + "segments.jsonl").splitlines())}
    aids = json.loads((HERE / "reading.json").read_text(encoding="utf-8"))
    rel_refs = {key for row in cases["relations"].values()
                for key in re.findall(r"\bst-[a-zA-Z0-9_-]+", row["source_span"])}
    cited = {r["statement_id"]: r for r in map(json.loads, git_text(BASE, TABLES + "book-statements.jsonl").splitlines())
             if r["statement_id"] in rel_refs}
    field_cards = field_sources(cases["fields"].values())
    result, ids = [], set()
    for k in ORDER:
        for idx, (key, row) in enumerate(cases[k].items(), 1):
            if key in ids:
                raise ValueError(key)
            ids.add(key)
            r = dict(id=key, layer=k, no=idx, raw=row)
            if k == "statements":
                q = unpack(row["qualifiers"])
                a, b = int(q["source_line_start"]), int(q["source_line_end"])
                path = row["source_file"]
                excerpt = row["original_quote"]
                loc = lines(path, a, b)
                is_exact = bool(excerpt.strip()) and norm(excerpt) in norm(loc)
                r.update(claim=q["claim"], excerpt=excerpt, context=lines(path, a, b, 1),
                         match=is_exact, chapter=row["chapter"], cite=f"{Path(path).name} · L{a}–{b}",
                         speaker=q.get("speaker"), scope=q.get("qualification"),
                         page=q.get("printed_page") or q.get("print_page"))
                entry = aids[key]
                if not entry["zh"] or entry.get("cue", "") not in excerpt:
                    raise ValueError(f"Invalid reading aid {key}")
                r.update(zh=entry["zh"], translation=entry.get("translation"), cue=entry.get("cue"))
            elif k == "relations":
                path, span = row["source_file"], row["source_span"]
                a, b = numbered_ranges(span)
                for sid in re.findall(r"\bst-[a-zA-Z0-9_-]+", span):
                    if not a and sid in cited and cited[sid]["source_file"] == path:
                        q = cited[sid]["qualifiers"]
                        a, b = q["source_line_start"], q["source_line_end"]
                        break
                excerpt = lines(path, a, b)
                r.update(left=labels.get(row["subject_ku_id"], row["subject_ku_id"]),
                         right=labels.get(row["object_ku_id"], row["object_ku_id"]),
                         gloss=gloss[row["predicate"]], cite=span,
                         excerpt=excerpt, context=lines(path, a, b, 1),
                         extra=extra_passages(path, span, cited, excerpt),
                         urls=[path] if path.startswith(("https://", "http://")) else [])
            elif k in ("decisions", "entities"):
                c = candidates[row["candidate_id"]] if k == "decisions" else row
                r.update(name=c["canonical_name"], kind=c["suggested_type"], detail=c["detail"],
                         target=labels.get(row.get("ku_id"), row.get("ku_id", "")),
                         ref=c["candidate_source_ref"] or c["index_entry_id"],
                         **evidence_for_candidate(c, segs, ku_by_path))
            else:
                r.update(name=labels.get(row["ku_id"], row["ku_id"]),
                         urls=unpack(row["source_urls"]), citations=unpack(row["source_citations"]))
                r.update(field_evidence(row, field_cards["04-knowledge/" + row["ku_id"] + ".md"], r["citations"]))
            result.append({f: v for f, v in r.items() if v is not None and v != ""})
    # Keep the original row numbers for exports. Open on the example shown to students.
    fingerprint = hashlib.sha256(serial([r["raw"] for r in result]).encode()).hexdigest()
    if fingerprint != SAMPLE_SHA256 or set(aids) != set(cases["statements"]):
        raise ValueError("Unexpected audit snapshot or translation set. Check source version before building.")
    return dict(version=REV, dataset=fingerprint, rows=result,
                enums={k: enums[k] for k in ORDER}, meta=meta)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, help="Directory with the unmodified files at REV. Otherwise use local Git objects.")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    def read(path):
        if args.snapshot:
            return (args.snapshot / path).read_bytes().decode("utf-8-sig")
        return git_text(REV, path)
    data = prepare(read)
    def template(name):
        return (HERE / name).read_text(encoding="utf-8")
    html = template("shell.html").replace("/*STYLE*/", template("style.css")).replace("/*SCRIPT*/", template("app.js"))
    html = html.replace("__DATA__", serial(data).replace("<", "\\u003c"))
    args.out.write_text(html, encoding="utf-8", newline="\n")
    for kind in ORDER:
        selected = [r for r in data["rows"] if r["layer"] == kind]
        print(kind, len(selected), Counter("excerpt" if r.get("excerpt") else "links" if r.get("urls") else "citation" for r in selected))
    print("Quote contained in specified lines:", sum(r.get("match", False) for r in data["rows"]))
    print(data["dataset"], args.out)


if __name__ == "__main__":
    main()
