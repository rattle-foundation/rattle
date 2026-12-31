# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Check job weights without network access or repository history."""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import proof_job_reuse as jobs  # noqa: E402


def job(number, name, end):
    return [number, name, "success", "2026-12-26T23:59:59Z", end]


class Weights(unittest.TestCase):
    def setUp(self):
        self.merge = dict(pr=7, head="abc", merge="def", reused=3, units=6, coarse=0, groups={
            "bazel_proofs": dict(reused=2, units=2), "bazel_tests": dict(reused=1, units=2),
            "antt_checks": dict(reused=0, units=2)})
        self.run = dict(pr=7, head="abc", run=8, attempt=2, total=10, earlier=2, skipped=3, jobs=[
            job(1, "Rattle proofs, shard 1 of 2", "2026-12-27T00:00:02Z"),
            job(2, "Rattle proofs, shard 2 of 2", "2026-12-27T00:00:01Z"),
            job(3, "Rattle tests, shard 1 of 2", "2026-12-27T00:00:08Z"),
            job(4, "antt, release build and the standard library", "2026-12-27T00:00:05Z"),
            job(5, "plan", "2026-12-27T00:01:19Z")])

    def output(self):
        with redirect_stdout(io.StringIO()) as out:
            jobs.show([self.run], [self.merge])
        return out.getvalue()

    def test_elapsed_once_per_job_and_no_credit_for_mixed(self):
        report = self.output()
        for line in ("Earlier job records: 2", "Skipped: 3", "Coverage: 20/100 (20.00%)",
                     "Weighted: 5/20 (25.00%)", "Unweighted: 2/4 (50.00%)", "Including mixed: 14/20 (70.00%)"):
            self.assertIn(line, report)

    def test_unknown_duration_is_reported_and_excluded(self):
        self.run["jobs"][0][-1] = None
        self.run["jobs"][1][-2] = None
        report = self.output()
        self.assertIn("2 missing", report)
        self.assertIn("Weighted: 0/15", report)
        self.assertIn("Unweighted: 0/2", report)
        with self.assertRaises(ValueError):
            jobs.seconds("2026-12-26T00:00:01Z", "2026-12-26T00:00:00Z")

    def test_empty_shard_needs_evidence(self):
        name = "Rattle proofs, shard 1 of 1"
        marker = "no proofs target is reached by this change: nothing to run"
        self.assertEqual(jobs.group_for(name, marker), "empty")
        with self.assertRaises(ValueError):
            jobs.group_for(name)
        with self.assertRaises(ValueError):
            jobs.group_for("Rattle tests, shard 1 of 1", marker)

    def test_incomplete_duplicate_or_mismatched_sample(self):
        for change in [dict(total=11), dict(head="wrong"), dict(pr=8), dict(jobs=self.run["jobs"][:1] * 5)]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                jobs.count([{**self.run, **change}], [self.merge])
        with self.assertRaises(ValueError):
            jobs.count([self.run] * 2, [self.merge] * 2)
        with self.assertRaises(ValueError):
            jobs.count([], [self.merge])


class Snapshot(unittest.TestCase):
    def test_published_job_totals(self):
        runs = json.loads(jobs.SAMPLE.read_text(encoding="utf-8"))
        self.assertEqual(len(runs), 50)
        self.assertEqual(sum(r["skipped"] for r in runs), 744)
        self.assertEqual(sum(r["earlier"] for r in runs), 44)
        # Check the projection independently of which groups have unchanged inputs.
        groups = {k: dict(units=1, reused=0) for k in ("bazel_tests", "bazel_proofs", "antt_checks",
                                                       "antt_crates", "stack_crates")}
        totals, selected, _ = jobs.count(runs, [dict(r, groups=groups) for r in runs])
        self.assertEqual(len(selected), 25)
        self.assertEqual({k: (v["jobs"], v["seconds"], v["missing"]) for k, v in totals.items()}, {
            "bazel_proofs": (61, 141382, 0), "bazel_tests": (39, 105792, 0), "antt_checks": (2, 1749, 0),
            "antt_crates": (11, 9701, 0), "stack_crates": (20, 923, 0),
            "empty": (10, 1320, 0), "other": (388, 91308, 0)})
