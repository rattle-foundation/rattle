# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""A word on the command line of controls.py that picks no row is an error, never "0 of 0 caught"."""
import contextlib
import io
import unittest
from unittest import mock

import controls


class Choice(unittest.TestCase):
    def test_a_word_that_picks_no_row_is_an_error(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = controls.main(["no_such_module_anywhere"])
        self.assertEqual(code, 2)
        self.assertIn("no control matches", err.getvalue())

    def test_a_word_that_picks_rows_lists_them(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = controls.main(["--list", "test_plan"])
        self.assertEqual(code, 0)
        self.assertIn("test_plan", out.getvalue())

    def test_a_row_whose_other_tests_are_skipped_on_windows_or_a_mac_is_no_miss_there(self):
        want, skipped = {"test_a", "test_b"}, {"test_b": "'needs bash'"}
        self.assertEqual(controls.verdict(want, {"test_a"}, set(), skipped, "linux")[0], "missed")
        for platform in ("win32", "darwin"):
            self.assertEqual(controls.verdict(want, {"test_a"}, set(), skipped, platform)[0], "skipped")
            self.assertEqual(controls.verdict(want, {"test_a"}, set(), {}, platform)[0], "missed")

    def test_a_miss_is_named_again_at_the_end(self):
        rows = [("a file", "old", "new", "test_x", f"test_{i}") for i in range(100)]
        ran = lambda row: (set() if row[4] == "test_3" else {row[4]}, set(), {})
        out = io.StringIO()
        with mock.patch.multiple(controls, CONTROLS=rows, run=ran), contextlib.redirect_stdout(out):
            code = controls.main([])
        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue().splitlines()[-2:],
                         ["MISSED  test_x.test_3 (a file): no test failed", "ci-controls: 99 of 100 caught"])

    def test_a_skip_is_told_apart_on_windows_and_a_mac_and_is_a_miss_elsewhere(self):
        want, skipped = {"test_a"}, {"test_a": "'needs bash'"}
        self.assertEqual(controls.verdict(want, {"test_a"}, set(), {}, "linux")[0], "caught")
        self.assertEqual(controls.verdict(want, set(), set(), skipped, "linux")[0], "missed")
        self.assertEqual(controls.verdict(want, set(), set(), skipped, "win32"), ("skipped", "'needs bash'"))
        self.assertEqual(controls.verdict(want, set(), set(), skipped, "darwin"), ("skipped", "'needs bash'"))
        # a test that ran and did not fail is a miss, also on Windows and a Mac; so is a failure of another test
        for platform in ("win32", "darwin"):
            self.assertEqual(controls.verdict(want, set(), set(), {}, platform)[0], "missed")
            self.assertEqual(controls.verdict(want, {"test_b"}, set(), skipped, platform)[0], "missed")
            self.assertEqual(controls.verdict(want, set(), {"test_a"}, {}, platform)[0], "missed")
        # and where only one of two wanted tests was skipped, the other one ran and caught nothing
        self.assertEqual(controls.verdict({"test_a", "test_b"}, set(), set(), skipped, "darwin")[0], "missed")


if __name__ == "__main__":
    unittest.main()
