# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests of run.py (the plan from real git objects in a throwaway repository) and of driver.py (with a fake bazel)."""
import os
import subprocess
import tempfile
import types
import unittest

ROOT = tempfile.mkdtemp(prefix="proofs-test-")
os.environ["PROOFS_ROOT"] = ROOT
import run  # noqa: E402
import driver  # noqa: E402


def git(*a):
    subprocess.run(["git", "-C", ROOT, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)


def commit(files, msg):
    for path, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(ROOT, path)) or ROOT, exist_ok=True)
        with open(os.path.join(ROOT, path), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    git("add", "-A")
    git("commit", "-q", "-m", msg)
    return subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()


class Plan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        git("init", "-q")
        cls.a = commit({"rattle/MODULE.bazel": "", "rattle/BUILD.bazel": "", "rattle/library/std/BUILD.bazel": "", "rattle/library/std/a.rt": "1",
                        "stack/http/MODULE.bazel": "", "stack/http/BUILD.bazel": "", "stack/http/src/head.rt": "1", "docs/x.md": "1"}, "a")
        cls.b = commit({"stack/http/src/head.rt": "2"}, "b")
        cls.c = commit({"rattle/library/std/a.rt": "2", "docs/x.md": "2"}, "c")
        git("mv", "rattle/library/std/a.rt", "docs/a.rt")
        cls.d = commit({}, "d")
        cls.e = commit({"rattle/library/std/é.rt": "1"}, "e")

    def test_a_file_moved_out_of_a_package_still_reaches_it(self):
        plan, changed, _ = run.make_plan(self.c, self.d, False)
        self.assertEqual(sorted(changed), ["docs/a.rt", "rattle/library/std/a.rt"])
        self.assertEqual(plan.rattle_packages, {"library/std"})

    def test_a_path_that_is_not_ascii_reaches_its_package(self):
        plan, changed, _ = run.make_plan(self.d, self.e, False)
        self.assertEqual(changed, ["rattle/library/std/é.rt"])
        self.assertEqual(plan.rattle_packages, {"library/std"})

    def test_a_stack_change_reaches_only_its_workspace(self):
        plan, changed, tree = run.make_plan(self.a, self.b, False)
        pj = run.plan_json(plan, changed, tree)
        self.assertEqual(changed, ["stack/http/src/head.rt"])
        by = {w["path"]: w for w in pj["workspaces"]}
        self.assertIsNone(by["rattle"]["reach"])
        self.assertIn("//:*", by["stack/http"]["reach"])
        self.assertFalse(pj["antt"])

    def test_a_rattle_change_reaches_the_stack_through_at_rattle_and_docs_are_left_out(self):
        plan, changed, tree = run.make_plan(self.b, self.c, False)
        pj = run.plan_json(plan, changed, tree)
        by = {w["path"]: w for w in pj["workspaces"]}
        self.assertIn("//library/std:*", by["rattle"]["reach"])
        self.assertIn("@rattle//library/std:*", by["stack/http"]["reach"])
        self.assertEqual([p for p, _ in plan.left_out], ["docs/x.md"])

    def test_all_selects_everything(self):
        plan, changed, tree = run.make_plan(None, self.c, True)
        pj = run.plan_json(plan, changed, tree)
        self.assertTrue(all(w["reach"] == w["everything"] for w in pj["workspaces"]))
        self.assertTrue(pj["antt"])
        self.assertEqual(pj["workspaces"][0]["builds"], ["//compiler:verdicts"])


class Driver(unittest.TestCase):
    def fake(self, code, out, err):
        return lambda args, cwd, **kw: types.SimpleNamespace(returncode=code, stdout=out, stderr=err)

    def test_query_returns_labels(self):
        driver.bazel = self.fake(0, "//a:x\n//a:y\n", "")
        self.assertEqual(driver.query("e", "/", []), ({"//a:x", "//a:y"}, []))

    def test_a_package_that_does_not_load_is_returned_not_hidden(self):
        err = ("ERROR: /w/tests/unproved/BUILD.bazel:153:5: duplicate keyword argument: name\n"
               "ERROR: package contains errors: tests/unproved\n")
        driver.bazel = self.fake(3, "//a:x\n", err)
        labels, errors = driver.query("e", "/", [])
        self.assertEqual(labels, {"//a:x"})
        self.assertEqual(errors[0]["package"], "tests/unproved")
        self.assertIn("duplicate keyword", errors[0]["message"])

    def test_any_other_failure_raises(self):
        driver.bazel = self.fake(7, "", "ERROR: no registry\n")
        with self.assertRaises(RuntimeError):
            driver.query("e", "/", [])


if __name__ == "__main__":
    unittest.main()
