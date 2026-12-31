# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""`audit` and `update` fail where the index holds something else than a file for a package they ask about: a folder
or a pipe says nothing about it, and status 0 would say that all is well. No test opens a connection.

Run: python3 -m unittest discover -s tests -v
"""

import os
import shutil
import unittest

from test_cargo_rattle import _cwd, run_cargo_rattle
from test_update import UpdateTests, entry


class NotAFile(unittest.TestCase):
    setUp, program = UpdateTests.setUp, UpdateTests.program

    def broken(self, make):
        self.index.add("tiny", {"0.1.0": {}})
        self.program({"tiny": entry("tiny", "0.1.0")})
        record = self.index.folder / "packages" / "ti" / "tiny.json"
        self.assertTrue(record.is_file())
        record.unlink()
        make(record)

    def both_fail(self):
        for command in ("audit", "update"):
            with self.subTest(command), _cwd(self.prog):
                code, out, err = run_cargo_rattle(command, "--index", str(self.index.folder))
                self.assertEqual(code, 1, out + err)
                self.assertIn("tiny.json\" is not a file", err)

    def test_a_folder_in_the_place_of_a_record(self):
        self.broken(os.mkdir)
        self.both_fail()

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no pipe in a folder here")
    def test_a_pipe_in_the_place_of_a_record(self):
        self.broken(os.mkfifo)
        self.both_fail()

    def test_a_package_that_the_index_does_not_have_is_still_only_a_note(self):
        self.broken(lambda record: None)
        with _cwd(self.prog):
            code, out, err = run_cargo_rattle("audit", "--index", str(self.index.folder))
        self.assertEqual(code, 0, err)
        self.assertIn("is not in the index (skipped)", out)
