# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Runs a kernel over the files that the reference tables hold, and compares.

    python3 tools/compare.py KERNEL [--mutants] [--area AREA]... [--list OUTCOME] [--why]

KERNEL reads one file and prints one line: `accept` (status 0), `reject KIND ITEM` (1), `unsupported WHY ITEM` (4) or
`limit WHAT` (3). Anything else it does counts as FALSE_NO where the reference says yes, and as FAULT where it says no.

  AGREE        both yes (`yes`), or both no (`no`; `kind` counts those of the same KIND)
  UNSUPPORTED  the kernel refuses the file for want of a rule, or meets a limit
  FALSE_NO     the reference says yes and the kernel no
  FALSE_YES    the kernel says yes where the header or any of antt, new and proved says no. Status 1 if there is one.
"""

import argparse
import collections
import functools
import sys

import fixtures as f
import mutate

STATUS = {"accept": 0, "reject": 1, "limit": 3, "unsupported": 4}


def run_kernel(kernel, path):
    text = path.read_text(encoding="utf-8")
    natives = f.natives_of(text)
    flags = [*f.axioms_flag(text), *(["--allow-native-ext", "nat,char,string"] if natives else [])]
    if natives == "over":
        flags += ["--library", str(f.PRIM)]
    prints = f.PRINTS.findall(text)
    if prints:
        flags += ["--library"]
    status, out, _ = f.run([kernel, *flags, str(path)], {"PATH": "/usr/bin:/bin"})
    lines = out.splitlines()
    if prints:
        found = [line.strip() for line in lines[1:-1]]
        return "accept" if found == prints and status == 1 else f"reject Lines {found}"
    if natives == "over" and len(lines) > 2 and status in (0, 1):
        # a line for each of the two files, one for each item that is refused, and the sum
        assert lines[0].startswith("accept "), lines[0]
        refused = [line.strip() for line in lines[2:-1]]
        lines = [refused[0] if refused else "accept"]
        status = STATUS.get(lines[0].split(" ")[0]) if refused or status == 0 else status
    first = lines[0].split(" ")[0] if lines else ""
    if len(lines) != 1 or STATUS.get(first) != status or (first == "accept" and lines[0] != "accept"):
        return f"fault status {status}, {len(lines)} lines"
    return lines[0]


def outcome_of(row, answer):
    says = [row[k] for k in ("header", "antt", "new", "proved") if row.get(k, "none") != "none"]
    if answer == "accept":
        return "AGREE yes" if all(f.yes(v) for v in says) else "FALSE_YES"
    if answer.startswith(("unsupported", "limit")):
        return "UNSUPPORTED"
    # one yes is enough to look at it: the kernels differ by themselves on few files
    if f.yes(row["antt"]) or f.yes(row["new"]) or f.yes(row.get("header", "none")):
        return "FALSE_NO"
    if answer.startswith("fault"):
        return "FAULT"
    kinds = {v.split()[1] for v in says if v.startswith("reject")}
    return "AGREE kind" if answer.split()[1:2] and answer.split()[1] in kinds else "AGREE no"


def compare_one(kernel, item):
    path, row = item
    return row, run_kernel(kernel, path)


def rows_of(mutants, areas):
    if mutants:
        table = {mutate.key(r): r for r in f.read_table(mutate.TABLE)}
        made = mutate.written()
        assert [mutate.key(r) for r in made] == list(table), "mutants.tsv is of other mutants: run tools/mutate.py"
        items = [(mutate.path_of(r["file"], r["kind"], r["number"]), table[mutate.key(r)]) for r in made]
    else:
        rows = f.read_table(f.CORPUS / "reference.tsv")
        items = [(f.path_of(r["file"]), r) for r in rows]
        for path, row in items:
            assert f.sha256(path.read_bytes()) == row["sha256"], f"{path} has changed: run tools/reference.py"
    return [(p, r) for p, r in items if not areas or f.area_of(r["file"]) in areas]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kernel")
    parser.add_argument("--mutants", action="store_true")
    parser.add_argument("--area", action="append", default=[])
    parser.add_argument("--list", metavar="OUTCOME")
    parser.add_argument("--why", action="store_true", help="counts the causes of UNSUPPORTED")
    args = parser.parse_args()

    counts, why, shown = collections.defaultdict(collections.Counter), collections.Counter(), []
    items = rows_of(args.mutants, args.area)
    for row, answer in f.in_parallel(functools.partial(compare_one, args.kernel), items):
        outcome = outcome_of(row, answer)
        for area in (f.area_of(row["file"]), "total"):
            counts[area]["files"] += 1
            counts[area][outcome] += 1
        if outcome == "UNSUPPORTED":
            why[" ".join(answer.split()[:2])] += 1
        if outcome in ("FALSE_YES", "FAULT") or (args.list and outcome.startswith(args.list)):
            which = " ".join([row["file"], row.get("kind", ""), row.get("number", "")]).strip()
            shown.append(f"{outcome}: {which}: kernel `{answer}`; new `{row['new']}`")

    print(f"{'area':18}{'files':>7}{'yes':>7}{'no':>7}{'(kind)':>8}{'UNSUPPORTED':>13}{'FALSE_NO':>10}{'FALSE_YES':>11}{'FAULT':>7}")
    for area in sorted(counts, key=lambda a: (a == "total", a)):
        c = counts[area]
        no = c["AGREE no"] + c["AGREE kind"]
        print(f"{area:18}{c['files']:7}{c['AGREE yes']:7}{no:7}{c['AGREE kind']:8}{c['UNSUPPORTED']:13}{c['FALSE_NO']:10}{c['FALSE_YES']:11}{c['FAULT']:7}")
    c = counts["total"]
    agree = c["AGREE yes"] + c["AGREE no"] + c["AGREE kind"]
    print(f"agree {agree} / {c['files']}, unsupported {c['UNSUPPORTED']} / {c['files']}, {c['FALSE_NO']} FALSE_NO, {c['FALSE_YES']} FALSE_YES, {c['FAULT']} FAULT")
    if args.why:
        for cause, n in why.most_common():
            print(f"  {n:6} {cause}")
    for line in shown[:40]:
        print(line)
    if len(shown) > 40:
        print(f"... and {len(shown) - 40} more")
    return 1 if c["FALSE_YES"] else 0


if __name__ == "__main__":
    sys.exit(main())
