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
            "x86run": False, "antt": {k: False for k in G.PLAN_KEYS["antt"]}, "stack": {k: False for k in G.PLAN_KEYS["stack"]},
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


class RemoteRun(unittest.TestCase):
    """The run on BuildBuddy may stand in for the test and proof shards of GitHub, and only by saying `pass`."""
    BASE = REQUIRED + ["rattle-select", "rattle-compiler", "rattle-tests", "rattle-proofs"]

    def make(self, remote=None, covered="skipped", not_run="0", remote_result="success"):
        results = {"stage1-repo": "success", "stack-tests": "success", "rattle-compiler": "success", "rattle-tests": covered,
                   "rattle-proofs": covered}
        n = needs(self.BASE, results)
        n["rattle-select"] = {"result": "success", "outputs": {"not_run": not_run}}
        if remote is not None:
            n["rattle-remote"] = {"result": remote_result, "outputs": remote}
        return n

    def test_a_pass_on_buildbuddy_lets_the_github_jobs_stay_skipped(self):
        n = self.make({"outcome": "pass", "checked": "812"})
        self.assertEqual(G.judge(n), [])
        self.assertIn("run on BuildBuddy", G.render(n, []))

    def test_a_pass_covers_the_targets_that_did_not_fit_a_shard(self):
        self.assertEqual(G.judge(self.make({"outcome": "pass", "checked": "812"}, not_run="1694")), [])

    def test_skipped_jobs_with_no_remote_run_are_red(self):
        self.assertEqual(len(G.judge(self.make())), 2)

    def test_every_answer_but_pass_leaves_the_skipped_jobs_red(self):
        for outcome in ("failed", "unavailable", "timeout", "skipped", "", "PASS", "passed", True):
            with self.subTest(outcome=outcome):
                self.assertEqual(len(G.judge(self.make({"outcome": outcome, "checked": "812"}))), 2)

    def test_a_pass_with_no_count_or_no_outputs_is_not_a_pass(self):
        for outputs in ({"outcome": "pass"}, {"outcome": "pass", "checked": "none"}, {"outcome": "pass", "checked": ""}, {}, None):
            with self.subTest(outputs=outputs):
                self.assertEqual(len(G.judge(self.make(outputs))), 2)

    def test_the_run_itself_must_have_succeeded(self):
        for result in ("failure", "cancelled", "skipped"):
            with self.subTest(result=result):
                self.assertEqual(len(G.judge(self.make({"outcome": "pass", "checked": "812"}, remote_result=result))), 2)

    def test_a_failed_remote_run_is_no_problem_when_the_github_jobs_ran_and_passed(self):
        for result in ("success", "failure", "cancelled", "skipped"):
            with self.subTest(result=result):
                n = self.make({"outcome": "unavailable", "checked": "none"}, covered="success", remote_result=result)
                self.assertEqual(G.judge(n), [])

    def test_a_failed_remote_run_does_not_hide_a_red_github_job(self):
        n = self.make({"outcome": "failed", "checked": "none"}, covered="success")
        n["rattle-tests"]["result"] = "failure"
        self.assertEqual(len(G.judge(n)), 1)

    def test_a_pass_does_not_excuse_a_job_that_failed(self):
        n = self.make({"outcome": "pass", "checked": "812"})
        n["rattle-proofs"]["result"] = "failure"
        self.assertEqual(len(G.judge(n)), 1)

    def test_a_pass_does_not_excuse_the_compiler_job(self):
        n = self.make({"outcome": "pass", "checked": "812"})
        n["rattle-compiler"]["result"] = "skipped"
        self.assertEqual(len(G.judge(n)), 1)
        self.assertIn("rattle-compiler", G.judge(n)[0])

    def test_a_pass_excuses_the_test_and_proof_jobs_and_no_others(self):
        n = self.make({"outcome": "pass", "checked": "812"})
        n["stack-tests"]["result"] = "skipped"
        self.assertEqual(len(G.judge(n)), 1)
        self.assertIn("stack-tests", G.judge(n)[0])

    def test_a_remote_run_that_is_not_in_the_gates_needs_excuses_nothing(self):
        n = self.make()
        self.assertNotIn("rattle-remote", n)
        self.assertEqual(len(G.judge(n)), 2)


if __name__ == "__main__":
    unittest.main()
