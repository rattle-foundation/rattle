# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for a project deep in folders on Windows, where a path of 260 characters and more is refused unless the
setting LongPathsEnabled is on, which it is not by default: the words of each failure, the form of a path that
Windows takes at any length, and that a command which fails leaves no half of its work. They run on any system.

Run: python3 -m unittest discover -s tests -v
"""

import builtins
import errno
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from test_build import Base
from test_cargo_rattle import cargo_rattle


class Words(unittest.TestCase):
    def test_a_copy_into_a_path_that_is_too_long_says_so(self):
        error = shutil.Error([("from", "to" + "x" * 250, "[WinError 206] The filename or extension is too long")])
        self.assertIn("too long", cargo_rattle.explain_os_error(error))

    def test_a_file_that_cannot_be_opened_is_not_called_unwritable(self):
        error = PermissionError(errno.EACCES, "Permission denied", str(Path(__file__)))
        with mock.patch.object(builtins, "open", side_effect=PermissionError(errno.EACCES, "held")):
            said = cargo_rattle.explain_os_error(error)
        self.assertIn("cannot open", said)
        self.assertIn("cannot write", cargo_rattle.explain_os_error(error))  # one that can be read was a write

    def test_a_manifest_that_is_held_is_said_in_words(self):
        words = cargo_rattle._unread("Rattle.json", PermissionError(errno.EACCES, "Permission denied", "Rattle.json"))
        self.assertIn("Another program holds it", words)
        self.assertNotIn("Errno", words)

    def test_the_form_without_a_limit_is_not_shown(self):
        error = PermissionError(errno.EACCES, "Permission denied", "\\\\?\\C:\\gone")
        self.assertNotIn("\\\\?\\", cargo_rattle.explain_os_error(error))

    def test_a_file_that_is_held_for_a_moment_is_removed(self):
        left = [PermissionError(errno.EACCES, "held")] * 3

        def remove(path):
            if left:
                raise left.pop()

        with tempfile.NamedTemporaryFile() as file, mock.patch.object(cargo_rattle.time, "sleep"):
            cargo_rattle._make_writable(remove, file.name, None)
        self.assertEqual(left, [])

    def test_a_test_program_with_a_path_that_is_too_long_says_what_to_do(self):
        error = OSError(errno.ENOENT, "The filename or extension is too long")
        error.winerror = 206
        run = cargo_rattle._TestRun.__new__(cargo_rattle._TestRun)
        run.lock, run.running, run.stopped = threading.Lock(), set(), False
        run.job = mock.Mock()
        with mock.patch.object(cargo_rattle.subprocess, "Popen", side_effect=error), \
                self.assertRaises(SystemExit) as stop:
            run.process(Path("harness"), ("name",), None)
        self.assertIn("Move the project to a shorter folder", str(stop.exception.code))


class LongForm(unittest.TestCase):
    def test_on_windows_a_path_gets_the_form_without_a_limit(self):
        with mock.patch.object(cargo_rattle, "_SYSTEM_IS_WINDOWS", True), \
                mock.patch.object(os.path, "abspath", str):
            self.assertEqual(cargo_rattle._long("C:\\a"), "\\\\?\\C:\\a")
            self.assertEqual(cargo_rattle._long("\\\\host\\share"), "\\\\?\\UNC\\host\\share")
            self.assertEqual(cargo_rattle._long("\\\\?\\C:\\a"), "\\\\?\\C:\\a")
        with mock.patch.object(cargo_rattle, "_SYSTEM_IS_WINDOWS", False):
            self.assertEqual(cargo_rattle._long("/a"), "/a")


class Commands(Base):
    windows = os.name == "nt"  # `clean` opens files as the system that runs it does

    def project(self):
        status, out, err = self.run_in(self.work, "new", "app")
        self.assertEqual(status, 0, out + err)
        return self.work / "app"

    def test_the_program_goes_into_place_and_target_is_removed_by_the_long_form(self):
        app = self.project()
        with mock.patch.object(cargo_rattle, "_long", wraps=cargo_rattle._long) as long:
            status, out, err = self.run_in(app, "build", "--compiler", str(self.compiler))
            self.assertEqual(status, 0, out + err)
            names = [Path(call.args[0]).name for call in long.call_args_list]
            suffix = ".exe" if self.windows else ""
            self.assertIn(".app.part" + suffix, names)
            self.assertIn("app" + suffix, names)
            long.reset_mock()
            status, out, err = self.run_in(app, "clean")
            self.assertEqual(status, 0, out + err)
            self.assertIn("target", [Path(call.args[0]).name for call in long.call_args_list])
        self.assertFalse((app / "target").exists())

    def failing_at(self, name):
        """`write_plain` that fails for the file NAME, as Windows does for a path that is too long."""
        real = cargo_rattle.write_plain

        def write(path, data):
            if Path(path).name == name:
                raise OSError(errno.ENAMETOOLONG, "File name too long", str(path))
            return real(path, data)

        return mock.patch.object(cargo_rattle, "write_plain", write)

    def test_a_new_that_fails_leaves_no_folder(self):
        with self.failing_at("main.rt"):
            status, out, err = self.run_in(self.work, "new", "app")
        self.assertEqual(status, 1, out + err)
        self.assertIn("too long", err)
        self.assertFalse((self.work / "app").exists())
        self.project()

    def test_an_init_that_fails_can_be_run_again(self):
        (self.work / "app").mkdir()
        with self.failing_at("main.rt"):
            status, out, err = self.run_in(self.work / "app", "init")
        self.assertEqual(status, 1, out + err)
        self.assertFalse((self.work / "app" / "Rattle.json").exists())
        status, out, err = self.run_in(self.work / "app", "init")
        self.assertEqual(status, 0, out + err)


if __name__ == "__main__":
    unittest.main()
