# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Small things that a new user meets on the first day: the command that a message names, counts of one, the
functions that nobody wrote, and a next step that fits the package.

Run: python3 -m unittest discover -s tests -v
"""

import argparse
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_cargo_rattle import cargo_rattle, run_cargo_rattle
from test_check_watch import Case as WatchCase
from test_contracts import listed
from test_prove import ProveBase

ROOT = Path(__file__).resolve().parent.parent


class TheCommandThatAMessageNames(unittest.TestCase):
    """The installer brings no Cargo: in a package, without a `cargo` on PATH, only `cargo-rattle` can be typed."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        for folder in ("package", "checkout", "work", "cargo", "none"):
            (self.tmp / folder).mkdir()
        shutil.copyfile(ROOT / "cargo-rattle", self.tmp / "package" / "cargo_rattle.py")
        shutil.copyfile(ROOT / "starter.py", self.tmp / "package" / "cargo-rattle")
        shutil.copyfile(ROOT / "cargo-rattle", self.tmp / "checkout" / "cargo-rattle")
        (self.tmp / "cargo" / ("cargo.exe" if os.name == "nt" else "cargo")).write_bytes(b"")

    def said(self, where, path, *argv):
        done = subprocess.run([sys.executable, str(self.tmp / where / "cargo-rattle"), *argv], cwd=self.tmp / "work",
                              env=dict(os.environ, PATH=str(self.tmp / path), PYTHONIOENCODING="utf-8"),
                              capture_output=True, encoding="utf-8", timeout=120)
        return done.stdout + done.stderr

    def test_a_package_on_a_system_without_cargo_says_cargo_rattle(self):
        for argv in (["build"], ["--help"], ["--version"], [], ["nonsense"]):
            with self.subTest(argv=argv):
                said = self.said("package", "none", *argv)
                self.assertIn("cargo-rattle", said)
                self.assertNotIn("cargo rattle", said)
        self.assertIn("`cargo-rattle new NAME` starts a package", self.said("package", "none", "build"))

    def test_with_cargo_or_in_a_checkout_it_is_cargo_rattle(self):
        for where, path, argv in (("package", "cargo", ["build"]), ("package", "none", ["rattle", "build"]),
                                  ("checkout", "none", ["build"])):
            with self.subTest(where=where, path=path, argv=argv):
                self.assertIn("`cargo rattle new NAME` starts a package", self.said(where, path, *argv))


    def test_json_is_never_rewritten_a_list_as_little_as_an_object(self):
        """`proof-status --json` prints a list, and the texts in it are those of rattle.toml."""
        (self.tmp / "work" / "rattle.toml").write_text(
            '[package]\nname = "tiny"\n\n[proof]\nchecked_by = "cargo rattle prove"\n', encoding="utf-8")
        for argv in (["proof-status", "--json"], ["metadata"]):
            with self.subTest(argv=argv):
                (self.tmp / "work" / "Rattle.json").write_text(json.dumps(
                    {"name": "tiny", "version": "0.1.0", "rattle": "cargo rattle"}), encoding="utf-8")
                self.assertIn('"cargo rattle', self.said("package", "none", *argv))


class TheNameInFrontOfAMessage(unittest.TestCase):
    """A message that is shown inside another one loses the command's name, in either spelling."""

    def test_both_spellings_come_off_and_only_in_front(self):
        for name in ("cargo rattle", "cargo-rattle"):
            self.assertEqual(cargo_rattle._problem_text("%s: no kit: run `%s: x`" % (name, name)),
                             "no kit: run `%s: x`" % name)


class CountsOfOne(WatchCase):
    def test_watch_says_one_function_states_and_one_goal(self):
        w, _, _ = self.watch([])
        w.proof = {"state": "never", "unproved": 1}
        self.assertIn("1 function states a contract that no proof covers; `cargo rattle prove` proves it",
                      w._proof_line())
        w.proof = {"state": "never", "unproved": 2}
        self.assertIn("2 functions state a contract", w._proof_line())
        w.proof = {"state": "proved", "functions": 1, "up_to": 0}
        self.assertTrue(w._proof_line().endswith("1 function"), w._proof_line())
        w.proof = {"state": "refused", "verdict": "refused", "goals": 1, "errors": 1}
        self.assertIn("(1 goal, 1 error)", w._proof_line())


class WhatNobodyWrote(unittest.TestCase):
    def test_contracts_does_not_show_the_allocator_of_std_and_keeps_other_macros(self):
        lines = listed("one_of_each::midpoint")
        function = next(line for line in lines if line["reason"] == "function")
        allocator = dict(function, path="hello::__default_allocator::unnamed-definition-2", from_macro=True)
        own = dict(function, path="hello::of_my_macro", from_macro=True)
        text = cargo_rattle.contracts_text([function, allocator, own])
        self.assertNotIn("__default_allocator", text)
        self.assertIn("hello::of_my_macro  ", text)


class NextSteps(unittest.TestCase):
    def test_strength_with_no_public_function_says_why_it_asked_none(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cargo_rattle._st_report(argparse.Namespace(message_format="human", function=[]), None, [], 0, 0.1)
        self.assertIn("No function was asked about: `strength` asks each `pub fn`", out.getvalue())

    def test_proof_status_in_a_package_points_to_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Rattle.json").write_text("{}", encoding="utf-8")
            old = os.getcwd()
            os.chdir(tmp)
            try:
                code, _, err = run_cargo_rattle("proof-status")
            finally:
                os.chdir(old)
        self.assertEqual(code, 1)
        self.assertIn("`cargo rattle status`", err)


class AfterAProof(ProveBase):
    def test_the_note_does_not_send_to_a_folder_that_may_not_be_there(self):
        folder = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        code, _, err = self.prove(folder)
        self.assertEqual(code, 0, err)
        self.assertIn("meets its contracts (`requires`, `ensures`, and specs/ if there is one)", err)


if __name__ == "__main__":
    unittest.main()
