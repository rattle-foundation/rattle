# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""A command that is stopped while it writes `Rattle.json` leaves the old file whole: the new
text goes to a file beside it, which then takes its name.

Run: python3 -m unittest discover -s tests -v
"""

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import cargo_rattle


class Stopped(BaseException):
    pass


def stop(*_):
    raise Stopped()


class HalfWritten(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.file = self.dir / "Rattle.json"
        self.file.write_bytes(b"the old text\n")

    def test_a_stop_before_the_new_file_is_whole_leaves_the_old_one(self):
        with mock.patch.object(cargo_rattle.os, "fsync", stop), self.assertRaises(Stopped):
            cargo_rattle.write_plain(self.file, "the new text\n")
        self.assertEqual(self.file.read_bytes(), b"the old text\n")
        self.assertEqual(os.listdir(self.dir), ["Rattle.json"])

    def test_the_new_text_takes_the_place_of_the_old(self):
        cargo_rattle.write_plain(self.file, "the new text\n")
        self.assertEqual(self.file.read_bytes(), b"the new text\n")
        self.assertEqual(os.listdir(self.dir), ["Rattle.json"])

    @unittest.skipIf(os.name == "nt", "modes of Unix")
    def test_the_file_keeps_its_mode(self):
        self.file.chmod(0o640)
        cargo_rattle.write_plain(self.file, "the new text\n")
        self.assertEqual(stat.S_IMODE(self.file.stat().st_mode), 0o640)

    def test_a_file_that_may_not_be_written_stays(self):
        self.file.chmod(0o444)
        self.addCleanup(self.file.chmod, 0o644)
        if os.access(self.file, os.W_OK):
            self.skipTest("this user may write every file")
        with self.assertRaises(PermissionError):
            cargo_rattle.write_plain(self.file, "the new text\n")
        self.assertEqual(self.file.read_bytes(), b"the old text\n")

    def test_a_reader_that_holds_the_file_for_a_moment_is_waited_for(self):
        plain, calls = os.replace, []

        def busy_once(a, b):
            calls.append(b)
            if len(calls) == 1:
                raise PermissionError("in use")
            plain(a, b)

        with mock.patch.object(cargo_rattle.os, "replace", busy_once), \
                mock.patch.object(cargo_rattle.os, "name", "nt"):
            try:
                cargo_rattle._replace(self.dir / "Rattle.json", self.dir / "other.json")
            except PermissionError:
                self.fail("the rename was not tried again")
        self.assertEqual(len(calls), 2)
        self.assertEqual(os.listdir(self.dir), ["other.json"])


if __name__ == "__main__":
    unittest.main()
