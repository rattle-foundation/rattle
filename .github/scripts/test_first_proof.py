"""Tests for first_proof.py's matching; the antt runs themselves are in the macOS job."""
import subprocess
import sys
import unittest
from pathlib import Path

import first_proof as F


class Matching(unittest.TestCase):
    def test_timing_matches_any_time(self):
        self.assertEqual(F.missing(["x: done in 0.02 s"], "x: done in 13.5 s\n"), [])

    def test_ellipsis_matches_a_prefix_only(self):
        self.assertEqual(F.missing(["a, b; …"], "a, b; c d\n"), [])
        self.assertEqual(F.missing(["a, b; …"], "a, c; b\n"), ["a, b; …"])

    def test_a_changed_line_is_missing(self):
        self.assertEqual(F.missing(["4 admitted"], "3 admitted\n"), ["4 admitted"])

    def test_the_doc_has_every_section(self):
        text = F.DOC.read_text(encoding="utf-8")
        for heading, *_ in F.CASES:
            self.assertTrue(F.shown_output(text, heading), heading)
        self.assertEqual(F.blocks(text, "## 2.")[0], (F.PROJECT / F.LIB).read_text(encoding="utf-8").splitlines())


class CommandLine(unittest.TestCase):
    def run_script(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(Path(F.__file__).resolve()), *args],
            cwd=F.ROOT,
            capture_output=True,
            text=True,
        )

    def test_help_options_print_usage_and_exit_successfully(self):
        for option in ("--help", "-h"):
            with self.subTest(option=option):
                result = self.run_script(option)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("Usage:", result.stdout)
                self.assertNotIn("Traceback", result.stderr)

    def test_a_missing_binary_is_a_one_line_usage_error(self):
        result = self.run_script("missing-antt-binary-for-first-proof-test")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertEqual(len((result.stdout + result.stderr).splitlines()), 1)

    def test_wrong_argument_count_is_a_one_line_usage_error(self):
        for args in ((), ("first", "second")):
            with self.subTest(args=args):
                result = self.run_script(*args)
                self.assertEqual(result.returncode, 2)
                self.assertIn("usage: first_proof.py ANTT_BINARY", result.stderr)
                self.assertNotIn("Traceback", result.stdout + result.stderr)
                self.assertEqual(len((result.stdout + result.stderr).splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
