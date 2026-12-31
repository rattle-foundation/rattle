#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""The weekly run on GitHub's free runners (.github/workflows/nightly-packages.yml): join the shards, compare with the last run.

    python3 tools/packages/weekly.py merge   --manifest M.jsonl --release TAG --out DIR ROWS.jsonl...
    python3 tools/packages/weekly.py summary --current DIR [--previous DIR]

`merge` writes DIR/merged.jsonl (one row per package) and DIR/meta.json. Missing, duplicate or wrong-version rows
make it exit 1; only unambiguous results are kept. `summary` prints Markdown for the run's summary: the counts, then what newly fails
since the last run on the same package version. A version that passed last time and does not now is a thing for us to look at, and the text
says so: the cause may be the compiler's, not the package's. Nothing here is a verdict on a package or its author.
Standard library only.
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import crater  # noqa: E402
from crater import clean  # noqa: E402


def name_of(name):
    """A package name as the index spells it, or cleaned text if it is anything else."""
    return name if re.fullmatch(r"[a-z][a-z0-9_-]{0,63}", str(name)) else clean(name, 64)


def merge(files, expected):
    rows, bad = crater.index_rows((row for f in files for row in crater.load_jsonl(f)), expected)
    return [rows[k] for k in sorted(rows)], bad


def missing(manifest, rows):
    have = {r["name"] for r in rows}
    return sorted(e["name"] for e in manifest if "error" not in e and e.get("newest", True) and e["name"] not in have)


def write_merged(folder, rows, release, tried):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "merged.jsonl", "w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n")
    (folder / "meta.json").write_text(json.dumps({"release": release, "packages": len(rows), "expected": tried}), encoding="utf-8", newline="\n")


def load(folder):
    folder = Path(folder)
    meta = json.loads((folder / "meta.json").read_text("utf-8")) if (folder / "meta.json").exists() else {}
    return crater.load_jsonl(folder / "merged.jsonl"), meta


def paired(previous, current):
    """Each current row with the last run's result for that package version, if any."""
    before = {(r["name"], r["version"]): r for r in previous}
    for row in current:
        yield before.get((row["name"], row["version"])), row


def newly_failing(previous, current):
    """(name, what it was, what it is, cause) for versions that were ok and are not."""
    found = []
    for old, row in paired(previous, current):
        if old and old["verdict"] == "ok" and row["verdict"] != "ok":
            now = row["verdict"] if row["verdict"] in ("sha256", "unpack", "error") else row.get("summary", row["verdict"])
            found.append((row["name"], old.get("summary", "ok"), now, row.get("cause", row["verdict"])))
    return found


def newly_passing(previous, current):
    return [row["name"] for old, row in paired(previous, current) if old and old["verdict"] != "ok" and row["verdict"] == "ok"]


def summary(current, meta, previous=None, previous_meta=None):
    """Markdown. `previous` is None for the first run."""
    lines = ["## Packages of the index, checked, built and proved", ""]
    lines.append("Compiler: release `%s`. %d packages (the newest version of each, as the index named them)." % (
        clean(meta.get("release", "?")), len(current)))
    lines += ["", crater.report(current, previous, ("this run", "last run")) if previous is not None else crater.report(current, None, ("this run",))]
    if previous is None:
        lines += ["No earlier run left its numbers behind, so there is nothing to compare yet.", ""]
        return "\n".join(lines) + "\n"
    if previous_meta and previous_meta.get("release") != meta.get("release"):
        lines += ["The last run used release `%s`; this one uses `%s`." % (clean(previous_meta.get("release", "?")), clean(meta.get("release", "?"))), ""]
    bad = newly_failing(previous, current)
    lines += ["### What newly fails (%d)" % len(bad), "",
              "These package versions passed in the last run and do not pass now. We list them so that we look; a failure here may well be "
              "ours (the compiler, the library or the checker) and not the package's, and nobody should read it as a fault of the package "
              "or its author until we have looked.", ""]
    lines += ["- `%s`: %s, now %s (%s)" % (name_of(n), a, clean(b), clean(c)) for n, a, b, c in bad] or ["- none"]
    good = newly_passing(previous, current)
    if good:
        lines += ["", "Newly passing (%d): %s." % (len(good), ", ".join("`%s`" % name_of(n) for n in good[:40]) + (" and more" if len(good) > 40 else ""))]
    names_now, names_before = {r["name"] for r in current}, {r["name"] for r in previous}
    new = sorted(names_now - names_before)
    if new:
        failing = [r["name"] for r in current if r["name"] in new and r["verdict"] != "ok"]
        lines += ["", "New in the index since the last run: %d (%d of them do not pass: %s)." % (
            len(new), len(failing), ", ".join("`%s`" % name_of(n) for n in failing[:20]) or "none")]
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("merge")
    m.add_argument("--manifest", required=True)
    m.add_argument("--release", required=True)
    m.add_argument("--out", required=True)
    m.add_argument("rows", nargs="+")
    s = sub.add_parser("summary")
    s.add_argument("--current", required=True)
    s.add_argument("--previous")
    a = ap.parse_args(argv)
    if a.cmd == "merge":
        manifest = crater.load_jsonl(a.manifest)
        expected = {e["name"]: e["vers"] for e in crater.select(manifest)}
        rows, bad = merge(a.rows, expected)
        lost = missing(manifest, rows)
        write_merged(a.out, rows, a.release, len(expected))
        print("%d rows, %d expected" % (len(rows), len(expected)))
        if bad:
            print("duplicate results or an unexpected package version: " + " ".join(map(name_of, bad[:50])))
        if lost:
            print("no row for: " + " ".join(map(name_of, lost[:50])))
        return 1 if bad or lost else 0
    current, meta = load(a.current)
    previous, previous_meta = load(a.previous) if a.previous and (Path(a.previous) / "merged.jsonl").exists() else (None, None)
    sys.stdout.write(summary(current, meta, previous, previous_meta))
    return 0


if __name__ == "__main__":
    sys.exit(main())
