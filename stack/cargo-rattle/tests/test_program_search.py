# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""A program that cargo-rattle starts by name is found in the absolute folders of PATH, and never
in the current folder or a relative entry of PATH, where a cloned project could have put one.

Run: python3 -m unittest discover -s tests -v
"""

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle

WINDOWS = os.name == "nt"


class ProgramSearch(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name).resolve()
        self.project = self.dir / "project"
        self.project.mkdir()
        self.real = self.dir / "real"
        self.real.mkdir()
        self.marker = self.dir / "marker"

    def plant(self, folder, name):
        """A program that writes the marker if it is started, in `folder`."""
        ending = ".bat" if WINDOWS else ""
        path = folder / (name + ending)
        text = ("@echo off\r\necho x> \"%s\"\r\n" if WINDOWS else "#!/bin/sh\necho x > '%s'\n") % self.marker
        path.write_text(text, newline="")
        path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return path

    def environ(self, path):
        return mock.patch.dict(os.environ, {"PATH": path, "PATHEXT": ".EXE;.BAT;.CMD"})

    def test_a_program_in_the_current_folder_is_not_found(self):
        for name in ("gh", "bazel", "git", "curl"):
            self.plant(self.project, name)
        with self.environ(str(self.real)), _cwd(self.project):
            for name in ("gh", "bazel", "git", "curl"):
                self.assertIsNone(cargo_rattle.find_program(name), name)

    def test_a_relative_or_empty_entry_of_path_is_not_searched(self):
        for name in ("gh", "bazel"):
            self.plant(self.project, name)
        for entry in (".", "", "bin", os.pathsep.join([".", str(self.real)])):
            with self.environ(entry), _cwd(self.project):
                self.assertIsNone(cargo_rattle.find_program("gh"), repr(entry))

    def test_a_program_in_an_absolute_folder_of_path_is_found(self):
        planted = self.plant(self.real, "gh")
        with self.environ(os.pathsep.join([".", str(self.real)])), _cwd(self.project):
            self.assertEqual(cargo_rattle.find_program("gh"), planted)

    def test_a_path_that_the_person_names_is_used_as_it_is(self):
        planted = self.plant(self.real, "mybazel")
        with self.environ(""), _cwd(self.project):
            self.assertEqual(cargo_rattle.find_program(str(planted)), planted)
            self.assertIsNone(cargo_rattle.find_program(str(self.real / "none")))

    def test_a_relative_path_that_the_person_names_is_that_file(self):
        # `./mybazel` is the file here, and not a `mybazel` that PATH has as well.
        planted = self.plant(self.project, "mybazel")
        self.plant(self.real, "mybazel")
        with self.environ(str(self.real)), _cwd(self.project):
            for name in ("./" + planted.name, os.path.join(os.curdir, planted.name)):
                found = cargo_rattle.find_program(name)
                self.assertTrue(found.is_absolute(), name)
                self.assertTrue(found.samefile(planted), name)
            self.assertIsNone(cargo_rattle.find_program("./none"))

    def test_gh_and_bazel_are_not_started_from_the_project(self):
        self.plant(self.project, "gh")
        self.plant(self.project, "bazel")
        with self.environ(os.pathsep.join([".", str(self.real)])), _cwd(self.project):
            with self.assertRaises(cargo_rattle.Refusal):
                cargo_rattle.run_gh(["auth", "status"])
            with mock.patch.dict(os.environ, {"BAZEL": "bazel"}), \
                    self.assertRaises(SystemExit):
                cargo_rattle.run_bazel(["info"], self.project)
        self.assertFalse(self.marker.exists())


if __name__ == "__main__":
    unittest.main()
