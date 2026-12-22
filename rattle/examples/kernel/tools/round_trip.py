# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Whether what the kernel prints of each file reads back as the same tree: python3 tools/round_trip.py KERNEL [FILE]...

Over the fixtures and the mutants, or over the files that are named. A file that the reader refuses has to be one that `antt check` refuses as Parse,
or antt-core where `antt check` does not read the file, for its native literals.
"""

import collections
import functools
import sys

import fixtures as f
import mutate


def run(kernel, paths):
    return f.run([kernel, "--round-trip", *paths], {"PATH": "/usr/bin:/bin"})[1].splitlines()


def refusal(row):
    return row["new"] if row["antt"] == "none" else row["antt"]


def main():
    kernel, named = sys.argv[1], sys.argv[2:]
    said = {}
    if named:
        files = named
    else:
        said = {str(f.path_of(r["file"])): refusal(r) for r in f.read_table(f.CORPUS / "reference.tsv")}
        table = {mutate.key(r): refusal(r) for r in f.read_table(mutate.TABLE)}
        said.update((str(mutate.path_of(r["file"], r["kind"], r["number"])), table[mutate.key(r)]) for r in mutate.written())
        files = sorted(said)
    parts = [files[i : i + 200] for i in range(0, len(files), 200)]
    lines = [line for part in f.in_parallel(functools.partial(run, kernel), parts) for line in part]
    words = [line.split(" ", 1) for line in lines]
    count = collections.Counter(word for word, _ in words)
    # `unread` is right where antt refuses the text too
    bad = [(word, path) for word, path in words if word != "same" and not (word == "unread" and said.get(path, "").startswith("reject Parse"))]
    print(f"{len(files)} files: {count['same']} read back as the same tree, {count['unread']} refused by the reader, {len(bad) + len(files) - len(lines)} wrong")
    for word, path in bad[:20]:
        print(f"  {word}: {path}")
    return 1 if bad or len(lines) != len(files) else 0


if __name__ == "__main__":
    sys.exit(main())
