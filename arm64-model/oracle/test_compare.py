#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests of compare.py's exit status: 2 is the harness failing, never 1, which says that a case differs.

    python3 -I oracle/test_compare.py"""
import os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
COMPARE = os.path.join(HERE, "compare.py")


def run(*args):
    return subprocess.run([sys.executable, "-I", COMPARE, *args], capture_output=True, text=True)


class ExitStatus(unittest.TestCase):
    def test_a_compiler_that_fails_is_the_harness_failing(self):
        with tempfile.NamedTemporaryFile() as oracle:
            os.chmod(oracle.name, 0o755)
            r = run("--cc", "false", "--oracle", oracle.name, "--count", "1")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("cpu.c did not build", r.stderr)

    def test_a_compiler_that_is_not_there_is_the_harness_failing(self):
        with tempfile.NamedTemporaryFile() as oracle:
            os.chmod(oracle.name, 0o755)
            r = run("--cc", "no-such-compiler", "--oracle", oracle.name, "--count", "1")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("FileNotFoundError", r.stderr)

    def test_an_emulator_that_is_not_there_is_the_harness_failing(self):
        with tempfile.NamedTemporaryFile() as oracle:
            os.chmod(oracle.name, 0o755)
            r = run("--cc", "true", "--emulator", "no-such-emulator", "--oracle", oracle.name, "--count", "1")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("FileNotFoundError", r.stderr)

    def test_an_answer_that_cannot_be_read_is_the_harness_failing(self):
        with tempfile.NamedTemporaryFile() as oracle:
            os.chmod(oracle.name, 0o755)
            r = run("--cc", "true", "--emulator", "echo", "--oracle", oracle.name, "--count", "0")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("IndexError", r.stderr)

    def test_a_missing_model_executable_is_the_harness_failing(self):
        r = run("--oracle", os.path.join(HERE, "no-such-oracle"), "--count", "1")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("lake build a64-oracle", r.stderr)

    def test_an_unknown_form_is_the_harness_failing(self):
        with tempfile.NamedTemporaryFile() as oracle:
            os.chmod(oracle.name, 0o755)
            r = run("--oracle", oracle.name, "--form", "nope")
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
