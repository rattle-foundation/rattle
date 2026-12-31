#!/usr/bin/env python3
# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Weight unchanged input groups by elapsed time in the PR runs behind #732.

    python3 tools/ci/proof_job_reuse.py

Offline measurement only. See antt/docs/remote-cache-threat-model.md for
the GitHub query, projection, job mapping and limits of the comparison.
"""
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import proof_reuse  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
TIP = "248870d637339ce4f33873c161db01575895f483"
SAMPLE = ROOT / "antt/docs/proof-reuse-jobs.json"
GROUPS = {
    "stage 1, stack tests (the affected crates)": "stack_crates",
    "stage 1, antt tests (the quick crates)": "antt_crates",
    "antt, release build and the standard library": "antt_checks",
}
SHARDS = {"Rattle tests": "bazel_tests", "Rattle proofs": "bazel_proofs", "antt tests": "antt_crates"}


def group_for(name, marker=None):
    shard = re.fullmatch(r"(Rattle tests|Rattle proofs|antt tests), shard (\d+) of (\d+)", name)
    if marker is not None:
        # bazel_select.matrix emits 1 of 1 even for an empty target list.
        if shard and shard[1].startswith("Rattle ") and shard[2] == shard[3] == "1":
            kind = shard[1].split()[1]
            if marker == f"no {kind} target is reached by this change: nothing to run":
                return "empty"
        raise ValueError(f"unexpected log marker for {name}")
    if shard:
        if shard[1].startswith("Rattle ") and shard[3] == "1":
            raise ValueError(f"unverified singleton in this sample: {name}")
        return SHARDS[shard[1]]
    return GROUPS.get(name, "other")


def seconds(start, end):
    if not start or not end:
        return None
    def utc(value):
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    duration = (utc(end) - utc(start)).total_seconds()
    if duration < 0:
        raise ValueError("job ends before it starts")
    return int(duration)


def count(runs, merges):
    """One observation per distinct job. Never spread a group's unit share over a shard."""
    groups = defaultdict(Counter)
    seen_runs, seen_jobs = set(), set()
    selected = []
    detail = []
    for run, merge in zip(runs, merges, strict=True):
        if run["head"] != merge["head"] or run["pr"] != merge["pr"] or run["run"] in seen_runs:
            raise ValueError(f"duplicate run or wrong PR head at {merge['merge']}")
        seen_runs.add(run["run"])
        if len(run["jobs"]) + run["skipped"] + run["earlier"] != run["total"]:
            raise ValueError(f"incomplete job list for {run['run']}")
        mapped = Counter()
        for job, name, result, start, end, *marker in run["jobs"]:
            if job in seen_jobs or result != "success":
                raise ValueError(f"duplicate or unsuccessful job {job}")
            seen_jobs.add(job)
            group = group_for(name, *marker)
            row = groups[group]
            row["jobs"] += 1
            elapsed = seconds(start, end)
            if elapsed is None:
                row["missing"] += 1
                continue
            row["seconds"] += elapsed
            if group in ("empty", "other"):
                continue
            inputs = merge["groups"][group]
            if not inputs["units"]:
                raise ValueError(f"no modeled inputs for {job}")
            state = ("unchanged" if inputs["reused"] == inputs["units"]
                     else "mixed" if inputs["reused"] else "changed")
            row[state] += elapsed
            row[state + "_jobs"] += 1
            mapped[state] += elapsed
        if mapped:
            selected.append(merge)
        detail.append((run["pr"], run["run"], run["attempt"], mapped))
    return groups, selected, detail


def measure(root):
    report = proof_reuse.measure(root, TIP, 50)
    for merge in report["merges"]:
        # Join on both the merge's PR number and the full second parent.
        rev = merge["merge"]
        parents, subject = proof_reuse.git(root, "show", "-s", "--format=%P%n%s", rev).decode().splitlines()
        base, head = parents.split()
        merge["head"] = head
        merge["pr"] = int(re.match(r"Merge pull request #(\d+) ", subject)[1])
        # The checked synthetic merge can predate the final merge. At least
        # require the same set of changed paths on the PR branch.
        def paths(a, b):
            return proof_reuse.git(root, "diff-tree", "-r", "--name-only", "--no-renames", "-z", a, b)
        fork = proof_reuse.git(root, "merge-base", base, head).decode().strip()
        if paths(fork, head) != paths(base, rev):
            raise ValueError(f"different PR and merge paths at {rev}")
    return report["merges"]


def show(runs, merges):
    groups, selected, detail = count(runs, merges)
    print("PR run attempt unchanged_s mixed_s changed_s")
    for pr, run, attempt, times in detail:
        print(pr, run, attempt, times["unchanged"], times["mixed"], times["changed"])
    for rows in [merges, selected]:
        if rows:
            s = proof_reuse.summary(rows)
            print(f"Full checks on {len(rows)} merges: {s['reused']}/{s['units']}, mean {s['mean']:.2%}")
    print("Earlier job records:", sum(r["earlier"] for r in runs))
    print("Skipped:", sum(r["skipped"] for r in runs))
    print("group jobs missing seconds unchanged_jobs unchanged_s mixed_jobs mixed_s changed_jobs changed_s")
    groups["mapped"] = sum((v for k, v in groups.items() if k not in ("other", "empty")), Counter())
    for name, row in sorted(groups.items()):
        print(name, *(row[k] for k in ("jobs", "missing", "seconds", "unchanged_jobs", "unchanged",
                                       "mixed_jobs", "mixed", "changed_jobs", "changed")))
    mapped = groups["mapped"]
    all_jobs = mapped + groups["other"] + groups["empty"]
    print(f"All started: {all_jobs['jobs']} jobs, {all_jobs['seconds']} timed seconds, {all_jobs['missing']} missing")
    for label, n, d in [("Coverage", mapped["seconds"], all_jobs["seconds"]),
                        ("Unweighted", mapped["unchanged_jobs"], mapped["jobs"] - mapped["missing"]),
                        ("Weighted", mapped["unchanged"], mapped["seconds"]),
                        ("Including mixed", mapped["unchanged"] + mapped["mixed"], mapped["seconds"])]:
        print(f"{label}: {n}/{d} ({n / d:.2%})" if d else f"{label}: no data")


if __name__ == "__main__":
    sample = json.loads(SAMPLE.read_text(encoding="utf-8"))
    show(sample, measure(ROOT))
