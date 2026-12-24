# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests of bep.py with made-up build events and logs: python3 -m unittest discover -s tools/proofs"""
import json
import os
import tempfile
import unittest
import bep


def ev(**kw):
    return json.dumps(kw)


def summary(label, status, secs="1.5s", failed=()):
    return ev(id={"testSummary": {"label": label}}, testSummary={"overallStatus": status, "totalRunDuration": secs, "totalRunCount": 1,
                                                               "failed": [{"uri": u} for u in failed]})


class Parse(unittest.TestCase):
    def events(self, *lines):
        return bep.parse_events(lines)

    def statuses(self, selected, builds, lines, log="", files=None):
        return bep.statuses(selected, builds, self.events(*lines), log, lambda p: (files or {}).get(p))

    def test_pass_fail_timeout_flaky(self):
        out = self.statuses(["//a:p", "//a:f", "//a:t", "//a:k"], [], [
            summary("//a:p", "PASSED"), summary("//a:f", "FAILED", failed=["file:///l/f.log"]),
            summary("//a:t", "TIMEOUT"), summary("//a:k", "FLAKY")], files={"/l/f.log": "boom\n\nsecond\n"})
        self.assertEqual({k: v["status"] for k, v in out.items()}, {"//a:p": "pass", "//a:f": "fail", "//a:t": "timeout", "//a:k": "flaky"})
        self.assertEqual(out["//a:f"]["excerpt"], "boom\nsecond")
        self.assertEqual(out["//a:p"]["seconds"], 1.5)
        self.assertNotIn("excerpt", out["//a:p"])

    def test_a_target_without_any_event_is_not_run_never_pass(self):
        out = self.statuses(["//a:x"], ["//c:verdicts"], [])
        self.assertEqual(out["//a:x"]["status"], "not-run")
        self.assertEqual(out["//c:verdicts"]["status"], "not-run")

    def test_a_built_target_passes_only_on_a_completed_success(self):
        ok = ev(id={"targetCompleted": {"label": "//c:verdicts"}}, completed={"success": True})
        bad = ev(id={"targetCompleted": {"label": "//c:other"}}, completed={"success": False})
        out = self.statuses([], ["//c:verdicts", "//c:other"], [ok, bad])
        self.assertEqual(out["//c:verdicts"]["status"], "pass")
        self.assertEqual(out["//c:other"]["status"], "build-failed")

    def test_a_test_that_does_not_build_has_no_summary_but_the_log_and_actions_say_so(self):
        action = ev(id={"actionCompleted": {"label": "//t:bare_test"}}, action={"success": False, "stderr": {"uri": "file:///e/err"}})
        out = self.statuses(["//t:bare_test", "//t:other_test"], [], [action], log="//t:other_test    FAILED TO BUILD\nERROR: /w/t/BUILD.bazel:6:13: x failed\n",
                            files={"/e/err": "the theorem has goals\nthat are not proved\n"})
        self.assertEqual(out["//t:bare_test"]["status"], "build-failed")
        self.assertIn("goals", out["//t:bare_test"]["excerpt"])
        self.assertEqual(out["//t:other_test"]["status"], "build-failed")
        self.assertIn("ERROR: /w/t/BUILD.bazel", out["//t:other_test"]["excerpt"])

    def test_garbage_lines_and_unknown_status_do_not_pass_a_target(self):
        out = self.statuses(["//a:x"], [], ["not json", "{}", summary("//a:x", "NO_STATUS")])
        self.assertEqual(out["//a:x"]["status"], "not-run")

    def test_control_characters_and_long_lines_are_cut(self):
        text = "\x1b[31mred\x1b[0m\x07 " + "x" * 500 + "\n" + "\n".join(f"line{i}" for i in range(100))
        ex = bep.excerpt(text, lines=3, cols=20)
        rows = ex.splitlines()
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(len(r) <= 20 for r in rows))
        self.assertNotIn("\x1b", ex)
        self.assertNotIn("\x07", ex)

    def test_cached_only_when_every_run_was_cached(self):
        r1 = ev(id={"testResult": {"label": "//a:p"}}, testResult={"cachedLocally": True})
        r2 = ev(id={"testResult": {"label": "//a:p"}}, testResult={})
        out = self.statuses(["//a:p"], [], [summary("//a:p", "PASSED"), r1])
        self.assertTrue(out["//a:p"]["cached"])
        out = self.statuses(["//a:p"], [], [summary("//a:p", "PASSED"), r1, r2])
        self.assertFalse(out["//a:p"]["cached"])


class Collect(unittest.TestCase):
    def test_reads_a_folder_the_driver_left(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(f"{d}/stack_http")
            os.makedirs(f"{d}/antt")
            def w(n, t):
                with open(f"{d}/{n}", "w", encoding="utf-8") as f:
                    f.write(t)
            w("index.json", json.dumps({"workspaces": [{"id": "stack_http", "path": "stack/http", "why": "1 package", "selected": ["//:head"], "builds": [], "all": 3}]}))
            w("phases.txt", "100 select:stack/http ok 1 of 3\n101 end ok \n")
            w("compiler.sha", "abc\n")
            w("stack_http/bep.json", summary("//:head", "PASSED") + "\n")
            w("stack_http/bazel.log", "line\n")
            w("stack_http/bazel.exit", "0\n")
            w("antt/status.txt", "1 5 reference\n")
            w("antt/reference.log", "bad\nthing\n")
            res = bep.collect(d)
        self.assertEqual(res["compiler_sha256"], "abc")
        self.assertEqual(res["workspaces"]["stack/http"]["targets"]["//:head"]["status"], "pass")
        self.assertEqual(res["workspaces"]["stack/http"]["all"], 3)
        self.assertEqual(res["antt"][0]["excerpt"], "bad\nthing")
        self.assertEqual(res["phases"][0]["name"], "select:stack/http")

    def test_an_empty_folder_gives_no_workspaces_not_a_crash(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(bep.collect(d)["workspaces"], {})


if __name__ == "__main__":
    unittest.main()
