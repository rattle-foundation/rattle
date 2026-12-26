# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""gate.py: green only if everything that had to run did run and passed."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gate as G  # noqa: E402


def full_plan(required, **more):
    plan = {"required": required, "not_run": [], "ci": False, "full": False, "event": "pull_request", "draft": False, "lean": [],
            "x86run": False, "wasm": False, "antt": {k: False for k in G.PLAN_KEYS["antt"]}, "stack": {k: False for k in G.PLAN_KEYS["stack"]},
            "bazel": {k: False for k in G.PLAN_KEYS["bazel"]}}
    plan.update(more)
    return plan


def needs(required, results, plan_result="success", **extra):
    out = {"plan": {"result": plan_result, "outputs": {"plan": json.dumps(full_plan(required))}}}
    out.update({job: {"result": r, "outputs": {}} for job, r in results.items()})
    out.update(extra)
    return out


REQUIRED = ["plan", "stage1-repo", "stack-tests"]


class Gate(unittest.TestCase):
    def test_a_change_to_the_ci_says_where_to_test_it(self):
        plan = {"required": REQUIRED, "ci": True, "full": False, "event": "pull_request"}
        n = needs(REQUIRED, {"stage1-repo": "success", "stack-tests": "success"})
        n["plan"]["outputs"]["plan"] = json.dumps(plan)
        self.assertIn("run `ci.yml` by hand", G.render(n, []))
        plan["ci"] = False
        n["plan"]["outputs"]["plan"] = json.dumps(plan)
        self.assertNotIn("by hand", G.render(n, []))

    def test_a_green_run_still_says_what_it_did_not_check(self):
        plan = full_plan(REQUIRED, not_run=["Rattle's own tests and proofs: no compiler is pinned yet"])
        n = needs(REQUIRED, {"stage1-repo": "success", "stack-tests": "success"})
        n["plan"]["outputs"]["plan"] = json.dumps(plan)
        self.assertEqual(G.judge(n), [])
        self.assertIn("Not checked by this run:** Rattle's own tests and proofs", G.render(n, []))

    def test_a_plan_with_no_list_of_unchecked_things_prints_none(self):
        n = needs(REQUIRED, {"stage1-repo": "success", "stack-tests": "success"})
        self.assertNotIn("Not checked", G.render(n, []))

    def test_targets_that_did_not_fit_the_shards_make_it_red(self):
        n = needs(REQUIRED + ["rattle-select"], {"stage1-repo": "success", "stack-tests": "success"})
        n["rattle-select"] = {"result": "success", "outputs": {"not_run": "1694"}}
        problems = G.judge(n)
        self.assertEqual(len(problems), 1)
        self.assertIn("1694", problems[0])
        n["rattle-select"]["outputs"]["not_run"] = "0"
        self.assertEqual(G.judge(n), [])

    def test_a_select_job_that_does_not_say_how_many_were_left_out_is_red(self):
        req = REQUIRED + ["rattle-select"]
        for outputs in ({}, {"not_run": ""}, {"not_run": "many"}):
            n = needs(req, {"stage1-repo": "success", "stack-tests": "success", "rattle-select": "success"})
            n["rattle-select"]["outputs"] = outputs
            problems = G.judge(n)
            self.assertEqual(len(problems), 1, outputs)
            self.assertIn("not_run", problems[0])
        n["rattle-select"]["outputs"] = {"not_run": "0"}
        self.assertEqual(G.judge(n), [])

    def test_a_plan_that_lacks_a_key_the_gate_knows_is_red_not_nothing_to_do(self):
        for key in list(G.PLAN_KEYS) + ["bazel.enabled", "antt.lib"]:
            plan = full_plan(REQUIRED)
            if "." in key:
                a, b = key.split(".")
                del plan[a][b]
            else:
                del plan[key]
            n = needs(REQUIRED, {"stage1-repo": "success", "stack-tests": "success"})
            n["plan"]["outputs"]["plan"] = json.dumps(plan)
            problems = G.judge(n)
            self.assertEqual(len(problems), 1, key)
            self.assertIn(key, problems[0])

    def test_all_required_jobs_passing_is_green(self):
        self.assertEqual(G.judge(needs(REQUIRED, {"stage1-repo": "success", "stack-tests": "success"})), [])

    def test_a_failed_job_is_red(self):
        self.assertTrue(G.judge(needs(REQUIRED, {"stage1-repo": "failure", "stack-tests": "success"})))

    def test_a_skipped_required_job_is_red(self):
        problems = G.judge(needs(REQUIRED, {"stage1-repo": "success", "stack-tests": "skipped"}))
        self.assertEqual(len(problems), 1)
        self.assertIn("stack-tests", problems[0])

    def test_a_cancelled_required_job_is_red(self):
        self.assertTrue(G.judge(needs(REQUIRED, {"stage1-repo": "success", "stack-tests": "cancelled"})))

    def test_a_skipped_job_that_nothing_required_is_fine(self):
        self.assertEqual(G.judge(needs(REQUIRED, {"stage1-repo": "success", "stack-tests": "success", "landing": "skipped"})), [])

    def test_a_failed_job_that_nothing_required_is_still_red(self):
        self.assertTrue(G.judge(needs(REQUIRED, {"stage1-repo": "success", "stack-tests": "success", "landing": "failure"})))

    def test_a_cancelled_job_that_nothing_required_is_still_red(self):
        self.assertTrue(G.judge(needs(REQUIRED, {"stage1-repo": "success", "stack-tests": "success", "macos": "cancelled"})))

    def test_a_required_job_the_gate_does_not_wait_for_is_red(self):
        self.assertTrue(G.judge(needs(REQUIRED, {"stage1-repo": "success"})))

    def test_a_plan_that_did_not_succeed_is_red(self):
        for result in ("failure", "skipped", "cancelled"):
            # the plan job is not itself in the list here: the verdict must come from its result alone
            self.assertTrue(G.judge(needs(["stage1-repo"], {"stage1-repo": "success"}, plan_result=result)), result)

    def test_no_plan_at_all_is_red(self):
        self.assertTrue(G.judge({"stage1-repo": {"result": "success"}}))

    def test_a_plan_without_a_required_list_is_red(self):
        n = needs(REQUIRED, {"stage1-repo": "success"})
        for bad in ("{}", "not json", json.dumps({"required": "plan"}), json.dumps({"required": [1]})):
            n["plan"]["outputs"]["plan"] = bad
            self.assertTrue(G.judge(n), bad)
        del n["plan"]["outputs"]
        self.assertTrue(G.judge(n))

    def test_nothing_to_wait_for_is_red(self):
        for n in ({}, None, [], "x"):
            self.assertTrue(G.judge(n), repr(n))

    def test_an_unknown_result_is_red(self):
        self.assertTrue(G.judge(needs(REQUIRED, {"stage1-repo": "success", "stack-tests": "neutral"})))
        self.assertTrue(G.judge(needs(REQUIRED, {"stage1-repo": "success", "stack-tests": None})))

    def test_the_command_line_exits_one_when_red_and_zero_when_green(self):
        green = json.dumps(needs(REQUIRED, {"stage1-repo": "success", "stack-tests": "success"}))
        red = json.dumps(needs(REQUIRED, {"stage1-repo": "success", "stack-tests": "skipped"}))
        self.assertEqual(G.main(["--needs", green]), 0)
        self.assertEqual(G.main(["--needs", red]), 1)
        self.assertEqual(G.main(["--needs", "not json"]), 1)

    def test_the_report_names_each_problem(self):
        n = needs(REQUIRED, {"stage1-repo": "success", "stack-tests": "skipped"})
        text = G.render(n, G.judge(n))
        self.assertIn("stack-tests", text)
        self.assertIn("Not green", text)


if __name__ == "__main__":
    unittest.main()
