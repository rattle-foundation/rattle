# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""A crate name that cannot work in a Rattle.json that a person wrote: one sentence, and no error of the compiler.
`new` and `init` refuse such names already (test_build.py).

Run: python3 -m unittest discover -s tests -v
"""

import json
import unittest
from unittest import mock

from test_build import Base, write
from test_cargo_rattle import cargo_rattle


class ByHand(Base):
    def package(self, name, kind="lib"):
        folder = self.work / "p"
        write(folder / "src" / (kind + ".rt"), "pub fn a() {}\n" if kind == "lib" else "fn main() {}\n")
        write(folder / "Rattle.json", json.dumps(
            {"name": name, "version": "0.1.0", "crates": {name: {"path": ".", "deps": ["std"]}}}))
        return folder

    def test_a_keyword_library_that_a_crate_needs(self):
        for name in ("static", "requires", "gen"):
            with self.subTest(name):
                folder = self.project("app_" + name)
                write(folder / "lib" / "src" / "lib.rt", "pub fn a() {}\n")
                write(folder / "Rattle.json", json.dumps({"name": "app", "version": "0.1.0", "crates": {
                    "app": {"path": ".", "deps": ["std", name]}, name: {"path": "lib", "deps": ["std"]}}}))
                code, _, err = self.build(folder)
                self.assertEqual(code, 1, err)
                self.assertIn("needs `%s`, which is a keyword of the language, so no code can `use` it" % name, err)
                self.assertIn("such as `%s_lib`" % name, err)

    def test_a_crate_with_a_name_of_the_library(self):
        for name, kind in (("core", "lib"), ("std", "lib"), ("os", "main")):
            with self.subTest(name):
                code, _, err = self.build(self.package(name, kind))
                self.assertEqual(code, 1, err)
                self.assertIn('the crate "%s"' % name, err)
                self.assertIn("has the name of a crate in Rattle's library", err)
                (self.work / "p" / "src" / (kind + ".rt")).unlink()

    def test_a_keyword_crate_that_no_crate_needs_is_built(self):
        for kind in ("main", "lib"):
            with self.subTest(kind):
                code, _, err = self.build(self.package("static", kind))
                self.assertEqual(code, 0, err)
                (self.work / "p" / "src" / (kind + ".rt")).unlink()

    def test_names_that_work_are_kept(self):
        for name in ("spec", "proof", "test", "union"):
            with self.subTest(name):
                code, _, err = self.build(self.package(name))
                self.assertEqual(code, 0, err)


class Tests(unittest.TestCase):
    def test_no_tests_for_a_program_whose_name_the_harness_cannot_say(self):
        target = mock.Mock()
        target.crate.name = "static"
        with self.assertRaises(SystemExit) as stop:
            cargo_rattle.link_harness(mock.Mock(), target, io=False)
        self.assertIn("`static` is a keyword of the language, so its tests cannot be built", str(stop.exception))

    def test_the_contract_words_can_be_tested(self):
        for name in ("requires", "ensures", "ghost", "gen", "hello"):
            cargo_rattle._refuse_untestable(name)
