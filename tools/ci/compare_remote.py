#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Compares, target by target, what the run on BuildBuddy and the shards on GitHub said in one run of ci.yml.

    gh run view RUN --log > run.log
    python3 tools/ci/compare_remote.py run.log

Both print Bazel's summary line for each test, `//pkg:name   PASSED in 1.2s` (or `(cached) PASSED`, FAILED, TIMEOUT, FLAKY, ...).
The first side is the job `rattle-remote`, the second the jobs `Rattle tests, shard N of M` and `Rattle proofs, shard N of M`; a run
that had `BUILDBUDDY_COMPARE=on` has both. The report lists the targets that only one side ran and the targets whose verdicts
differ. Exit status 0 only when there is nothing to list and both sides ran at least one target.

Standard library only.
"""
import re
import sys

REMOTE = "Rattle, the same targets on BuildBuddy"
GITHUB = ("Rattle tests, shard", "Rattle proofs, shard")
LINE = re.compile(r"(//[^\s:]+:[^\s]+)\s+(?:\(cached\)\s+)?(PASSED|FAILED|TIMEOUT|FLAKY|NO STATUS|SKIPPED|INCOMPLETE)\b")


def read(lines):
    """-> {"remote": {target: verdict}, "github": {target: verdict}} from the lines of `gh run view --log`."""
    sides = {"remote": {}, "github": {}}
    for line in lines:
        job, _, rest = line.partition("\t")
        side = "remote" if job.startswith(REMOTE) else "github" if job.startswith(GITHUB) else None
        found = LINE.search(rest) if side else None
        if found:
            sides[side][found.group(1)] = found.group(2)
    return sides


def compare(sides):
    """-> (problems, text). A problem is a target on one side only or with two verdicts."""
    remote, github = sides["remote"], sides["github"]
    problems = []
    if not remote:
        problems.append("the run on BuildBuddy printed no target: it did not run, or its log is not in this file")
    if not github:
        problems.append("the shards on GitHub printed no target: they did not run (set BUILDBUDDY_COMPARE=on) or their log is not in this file")
    problems += [f"only on BuildBuddy: {t} {remote[t]}" for t in sorted(set(remote) - set(github))] if github else []
    problems += [f"only on GitHub: {t} {github[t]}" for t in sorted(set(github) - set(remote))] if remote else []
    problems += [f"differ: {t} BuildBuddy {remote[t]}, GitHub {github[t]}" for t in sorted(set(remote) & set(github)) if remote[t] != github[t]]
    text = f"BuildBuddy: {len(remote)} targets, GitHub: {len(github)} targets, in both: {len(set(remote) & set(github))}"
    return problems, text


def main(argv):
    if len(argv) != 1:
        print(__doc__)
        return 2
    with open(argv[0], encoding="utf-8", errors="replace") as fh:
        problems, text = compare(read(fh))
    print(text)
    for p in problems:
        print(p)
    print("same answer for every target" if not problems else f"{len(problems)} difference(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
