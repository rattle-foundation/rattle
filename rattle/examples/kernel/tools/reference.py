# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""The verdicts of the two Rust kernels on every fixture, kept in corpus/reference.tsv.

    python3 tools/reference.py             runs the three commands on each file whose hash is not in the table
    python3 tools/reference.py --summary   reads the table and says how far the verdicts agree
"""

import sys

import fixtures as f

TABLE = f.CORPUS / "reference.tsv"
NAMES = ["file", "sha256", "header", "antt", "new", "proved", "seconds"]


def row_of(path):
    data = path.read_bytes()
    text = data.decode("utf-8")
    three, seconds, _ = f.verdicts(path, text)
    return {
        "file": f.name_of(path),
        "sha256": f.sha256(data),
        "header": f.header_of(text),
        "antt": three[0],
        "new": three[1],
        "proved": three[2],
        "seconds": ",".join(f"{s:.2f}" for s in seconds),
    }


def make():
    known = {r["sha256"]: r for r in f.read_table(TABLE)} if TABLE.exists() else {}
    files = f.fixture_files()
    rows = []
    fresh = [p for p in files if f.sha256(p.read_bytes()) not in known]
    for path in files:
        row = known.get(f.sha256(path.read_bytes()))
        if row:
            rows.append({**row, "file": f.name_of(path)})
    rows += f.in_parallel(row_of, fresh)
    f.write_table(TABLE, NAMES, sorted(rows, key=lambda r: r["file"]))
    print(f"{len(fresh)} files run, {len(rows)} in {TABLE.name}")


def summary():
    rows = f.read_table(TABLE)
    stated = [r for r in rows if r["header"] != "none"]

    def agrees(row):
        # antt's last line names the kind, and antt-core's line the item, quoted where it is no plain name. A header may
        # leave the item out (antt/fixtures/README.md), and then the kind alone is compared, as the project's own gate does.
        verdict, *rest = row["header"].split(" ", 2)
        if verdict == "accept":
            return row["antt"] == "accept"
        kind, item = rest
        return row["antt"] == f"reject {kind}" and item in ("-", row["new"].split(" ", 2)[-1].strip('"'))

    bad = [r for r in stated if not agrees(r)]
    apart = [r for r in rows if f.disagree([r["antt"], r["new"], r["proved"]])]
    kinds = [r for r in rows if r["new"] != r["proved"]]
    print(f"header agrees with antt on {len(stated) - len(bad)} of {len(stated)}")
    print(f"new and proved agree on {len(rows) - len(kinds)} of {len(rows)} (yes or no: {len(rows) - len(apart)} of {len(rows)})")
    for r in bad:
        print(f"  header: {r['file']}: header {r['header']}; antt {r['antt']}; new {r['new']}")
    for r in kinds:
        print(f"  kernels: {r['file']}: new {r['new']}; proved {r['proved']}")
    for r in rows:
        if r["header"] == "none":
            print(f"  no header: {r['file']}: antt {r['antt']}; new {r['new']}; proved {r['proved']}")
    return 1 if apart else 0


if __name__ == "__main__":
    if "--summary" in sys.argv[1:]:
        sys.exit(summary())
    make()
