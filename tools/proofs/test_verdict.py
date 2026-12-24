# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests of verdict.py with made-up results: python3 -m unittest discover -s tools/proofs"""
import unittest
import verdict as V


def t(status, **kw):
    return {"status": status, "seconds": 1.0, "cached": False, **kw}


def collected(targets, selected=None, allt=None, error="", phases=None, ws="stack/http"):
    return {"workspaces": {ws: {"targets": targets, "selected": selected if selected is not None else len(targets),
                                "all": allt if allt is not None else len(targets), "error": error, "why": "x", "log_tail": ""}},
            "antt": [], "phases": phases or []}


OK = {"exit": 0}


class Judge(unittest.TestCase):
    def judge(self, col, is_main=False, container=OK, prev=None):
        targets = V.flatten(col, prev, is_main)
        return V.judge(col, targets, is_main, container)[0], targets

    def test_all_pass_and_all_selected_is_full(self):
        self.assertEqual(self.judge(collected({"//:a": t("pass")}))[0], "PASS-FULL")

    def test_fewer_selected_than_exist_is_scoped_never_full(self):
        v, _ = self.judge(collected({"//:a": t("pass")}, selected=1, allt=4))
        self.assertEqual(v, "PASS-SCOPED")

    def test_a_target_that_did_not_run_is_incomplete_never_pass(self):
        v, _ = self.judge(collected({"//:a": t("pass"), "//:b": t("not-run")}, selected=2, allt=2))
        self.assertEqual(v, "INCOMPLETE")

    def test_a_kill_leaves_incomplete_with_the_reason(self):
        col = collected({"//:a": t("pass"), "//:b": t("not-run")})
        v, text = V.judge(col, V.flatten(col), False, {"exit": 137, "killed": "time limit of 4 hours"})
        self.assertEqual(v, "INCOMPLETE")
        self.assertIn("time limit", text)

    def test_failure_new_versus_known_on_main(self):
        prev = {"targets": {"stack/http://:a": {"status": "fail"}, "stack/http://:b": {"status": "pass"}}}
        v, targets = self.judge(collected({"//:a": t("fail")}), prev=prev)
        self.assertEqual((v, targets["stack/http://:a"]["main"]), ("FAIL-KNOWN", "fail"))
        v, targets = self.judge(collected({"//:a": t("fail"), "//:b": t("fail")}), prev=prev)
        self.assertEqual(v, "FAIL")
        v, _ = self.judge(collected({"//:c": t("build-failed")}), prev=prev)
        self.assertEqual(v, "FAIL")        # main never ran it: unknown counts as new

    def test_a_failure_on_main_itself_is_fail(self):
        self.assertEqual(self.judge(collected({"//:a": t("timeout")}), is_main=True)[0], "FAIL")

    def test_a_query_error_alone_is_error_not_pass(self):
        col = collected({}, selected=0, allt=0, error="bazel query failed: no such package")
        self.assertEqual(self.judge(col)[0], "ERROR")

    def test_a_query_error_beside_passing_targets_is_incomplete(self):
        col = collected({"//:a": t("pass")})
        col["workspaces"]["stack/crypto"] = {"targets": {}, "selected": 0, "all": 0, "error": "query failed", "why": "x", "log_tail": ""}
        self.assertEqual(self.judge(col)[0], "INCOMPLETE")

    def test_no_index_is_error(self):
        self.assertEqual(self.judge({"workspaces": {}, "antt": [], "phases": []}, container={"exit": 137})[0], "ERROR")

    def test_missing_compiler_is_error(self):
        col = collected({}, phases=[{"name": "setup", "status": "fail", "note": "compiler x missing", "t": 0}])
        self.assertEqual(self.judge(col)[0], "ERROR")

    def test_nothing_reached(self):
        col = collected({}, selected=0, allt=5)
        self.assertEqual(self.judge(col)[0], "NOTHING-RUN")

    def test_antt_check_failure_counts(self):
        col = collected({"//:a": t("pass")})
        col["antt"] = [{"project": "reference", "exit": 1, "seconds": 3, "excerpt": "bad"}]
        v, targets = self.judge(col)
        self.assertEqual(v, "FAIL")
        self.assertEqual(targets["antt check reference"]["status"], "fail")

    def test_antt_checks_that_did_not_run_are_incomplete_never_pass(self):
        start = {"name": "antt", "status": "start", "note": "", "t": 0}
        fail = {"name": "antt", "status": "fail", "note": "bazel build @antt_src//:antt failed", "t": 1}
        for phases in ([start, fail], [start]):       # the build failed; the driver died inside the checks
            for targets in ({"//:a": t("pass")}, {}):
                col = collected(targets, selected=len(targets), allt=1, phases=phases)
                self.assertEqual(self.judge(col)[0], "INCOMPLETE")
        ran = collected({"//:a": t("pass")}, phases=[start, {"name": "antt", "status": "ok", "note": "", "t": 1}])
        self.assertEqual(self.judge(ran)[0], "PASS-FULL")


class State(unittest.TestCase):
    def test_main_keeps_what_a_scoped_run_did_not_run(self):
        prev = {"targets": {"a": {"status": "pass"}, "b": {"status": "fail"}}}
        res = {"targets": {"a": {"status": "fail", "seconds": 2}, "c": {"status": "not-run", "seconds": 0}}, "tree": "T", "commit": "C",
               "verdict": "FAIL", "finished": "now"}
        st = V.merge_main(prev, res)
        self.assertEqual({k: v["status"] for k, v in st["targets"].items()}, {"a": "fail", "b": "fail"})


class Text(unittest.TestCase):
    def result(self, verdict="FAIL", **kw):
        return {"name": "n", "verdict": verdict, "verdict_text": "x", "tree": "t" * 40, "commit": "c" * 40, "base": None,
                "compiler": {"name": "c5", "sha256": "ab" * 32}, "started": "s", "finished": "f", "seconds": 61, "limits": {},
                "workspaces": {"stack/http": {"selected": 1, "all": 3, "why": "w"}}, "trusted_input": False, "phases": [],
                "left_out": [("tools/x.py", "no proof reads it")],
                "targets": {"stack/http://:a": {"status": "fail", "seconds": 1, "cached": False, "main": "pass", "excerpt": "line ~~~~ evil\n```"}}, **kw}

    def test_render_names_what_was_left_out_and_says_a_pass_is_not_proof(self):
        text = V.render(self.result())
        self.assertIn("LEFT OUT in stack/http: 2 proof targets", text)
        self.assertIn("LEFT OUT path tools/x.py", text)
        self.assertIn("a pass is not proof", text)
        self.assertIn("NOT built from this tree", text)

    def test_a_fence_in_a_log_cannot_close_ours(self):
        c = V.comment(self.result())
        self.assertEqual(c.count("~~~~"), 2)
        self.assertIn("Left out", c)


if __name__ == "__main__":
    unittest.main()
