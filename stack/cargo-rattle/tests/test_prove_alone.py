# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""A library that no proved program uses is proved alone, and some checks run only on a whole program. `prove` says so,
by name, also when the package has a program that was proved beside it.

Run: python3 -m unittest discover -s tests -v
"""

import json
import unittest
from unittest import mock

import test_prove
from test_build import write
from test_cargo_rattle import cargo_rattle

NOTE = "Some checks run only on a whole program"


class Alone(test_prove.ProveBase):
    def crates(self, deps):
        return self.package(self.work / "p", {"used": ("lib", ["std"], {}), "low": ("lib", ["std"], {}),
                                              "spare": ("lib", ["std", "low"], {}), "app": ("bin", deps, {})})

    def said(self, *argv, deps):
        status, out, err = self.prove(self.crates(deps), *argv)
        self.assertEqual(status, 0, err)
        return out, " ".join(err.split())

    def test_a_library_beside_a_proved_program_that_does_not_use_it_is_named(self):
        _, err = self.said("-q", deps=["std", "used", "low"])
        self.assertIn("no program that was proved here uses the library `spare`, which was proved alone. " + NOTE, err)
        _, err = self.said(deps=["std", "used"])
        self.assertIn("uses the libraries `low`, `spare`, which were proved alone. " + NOTE, err)

    def test_nothing_is_said_when_the_program_uses_each_library_itself_or_through_another(self):
        self.assertNotIn(NOTE, self.said(deps=["std", "used", "spare"])[1])

    def test_a_library_with_no_program_says_what_it_always_said(self):
        self.assertIn("note: this proved a library alone. " + NOTE, self.prove(self.package(self.work / "l", {
            "sift": ("lib", ["std"], {})}))[2])

    def test_the_last_line_of_the_json_names_them(self):
        out, _ = self.said("--message-format", "json", deps=["std", "used", "low"])
        self.assertEqual(json.loads(out.strip().splitlines()[-1])["alone"], ["spare"])
        out, _ = self.said("--message-format", "json", deps=["std", "used", "spare"])
        self.assertNotIn("alone", json.loads(out.strip().splitlines()[-1]))

    def test_the_last_line_keeps_the_three_kinds_of_less_apart(self):
        with mock.patch.object(cargo_rattle, "_foreign_assumed", lambda project, args, proved: (["getpid"], 1)):
            out, err = self.said("--message-format", "json", deps=["std", "used", "low"])
        end = json.loads(out.strip().splitlines()[-1])
        self.assertEqual((end["assumed"], end["assumed_may_lack"], end["alone"]), (["getpid"], True, ["spare"]))
        self.assertIn("may be too short", err)
        self.assertIn(NOTE, err)


class LeftOut(test_prove.ProveBase):
    """What the package has and this run did not prove is named, by what was proved and not by the options."""

    def both(self, folder, name):
        """A package with a library and a program."""
        return self.one(folder, name, "lib.rt", "main.rt")

    def one(self, folder, name, *roots):
        write(folder / "Rattle.json", json.dumps({"name": name, "version": "0.1.0",
                                                  "crates": {name: {"path": ".", "deps": ["std"]}}}))
        for root in roots:
            write(folder / "src" / root, "fn main() {}\n" if root == "main.rt" else "pub fn f() {}\n")
        return folder

    def said(self, folder, *argv):
        status, out, err = self.prove(folder, *argv)
        self.assertEqual(status, 0, err)
        return out, " ".join(err.split())

    def test_the_program_that_lib_leaves_out_is_named(self):
        folder = self.both(self.work / "p", "two")
        self.assertIn("note: not proved, so nothing is said of it: program `two_main`", self.said(folder, "--lib")[1])
        self.assertNotIn("not proved, so", self.said(folder)[1])

    def test_the_last_line_of_the_json_names_what_was_left_out(self):
        folder = self.both(self.work / "p", "two")
        end = json.loads(self.said(folder, "--lib", "--message-format", "json")[0].strip().splitlines()[-1])
        self.assertEqual(end["targets_not_proved"], [{"kind": "program", "name": "two_main"}])
        end = json.loads(self.said(folder, "--message-format", "json")[0].strip().splitlines()[-1])
        self.assertNotIn("targets_not_proved", end)

    def test_tests_examples_and_benches_are_counted_in_the_note_and_named_in_the_json(self):
        folder = self.both(self.work / "p", "two")
        for where, name in (("tests", "slow"), ("examples", "demo"), ("benches", "speed")):
            write(folder / where / (name + ".rt"), "fn main() {}\n")
        write(folder / "tests" / "quick.rt", "fn main() {}\n")
        err = self.said(folder)[1]
        self.assertIn("nothing is said of it: 2 programs of tests/, 1 program of examples/, 1 program of benches/", err)
        self.assertNotIn("slow", err)
        end = json.loads(self.said(folder, "--message-format", "json")[0].strip().splitlines()[-1])
        self.assertEqual([(t["kind"], t["name"]) for t in end["targets_not_proved"]],
                         [("test", "quick"), ("test", "slow"), ("example", "demo"), ("bench", "speed")])

    def test_a_workspace_is_not_claimed_while_lib_leaves_a_program_out(self):
        ws = self.work / "ws"
        self.both(ws / "a", "a")
        self.one(ws / "b", "b", "lib.rt")
        (ws / "Rattle.json").write_text(json.dumps({"workspace": {"members": ["a", "b"]}}), encoding="utf-8")
        err = self.said(ws, "--lib")[1]
        self.assertNotIn("Proved the workspace", err)
        self.assertIn("but not the whole workspace", err)
        self.assertIn("Not proved: program `a_main` of a", err)
        self.assertIn("Proved the workspace", self.said(ws)[1])


if __name__ == "__main__":
    unittest.main()
