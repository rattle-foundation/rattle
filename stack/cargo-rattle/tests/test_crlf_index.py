# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""A folder index that Git for Windows checked out with `core.autocrlf` has CRLF line ends. There it
reads as what the repository stores; elsewhere, and from an address, a CR stays what it is.

Run: python3 -m unittest discover -s tests -v
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle
from test_update import FakeIndex, entry


class CrlfIndex(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.prog = self.dir / "prog"
        self.prog.mkdir()
        self.index = FakeIndex(self.dir / "index")
        self.index.add("tiny", {"0.1.0": {}, "0.1.1": {}})
        (self.index.folder / "reserved.txt").write_bytes(b"core\nstd\n")
        for file in self.index.folder.rglob("*"):
            if file.is_file():
                file.write_bytes(file.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))

    def run_it(self, checkouts_have_crlf, *argv):
        with mock.patch.object(cargo_rattle, "_CRLF_CHECKOUTS", checkouts_have_crlf), _cwd(self.prog):
            return run_cargo_rattle(*argv, "--index", str(self.index.folder))

    def packages(self):
        return json.loads((self.prog / "Rattle.json").read_text(encoding="utf-8"))["packages"]

    def test_add_search_and_update_read_it(self):
        for argv in (("add", "tiny@0.1.0"), ("search", "tiny"), ("update",)):
            code, out, err = self.run_it(True, *argv)
            self.assertEqual(code, 0, out + err)
            if argv[0] == "search":
                self.assertIn("tiny", out)
        self.assertEqual(self.packages(), {"tiny": entry("tiny", "0.1.1")})

    def test_a_reserved_name_is_the_name_without_the_cr(self):
        with mock.patch.object(cargo_rattle, "_CRLF_CHECKOUTS", True):
            index = cargo_rattle.IndexSource(str(self.index.folder))
            self.assertEqual(cargo_rattle.read_reserved(index), ["core", "std"])

    def test_where_git_writes_no_crlf_the_cr_is_refused_as_before(self):
        code, out, err = self.run_it(False, "add", "tiny")
        self.assertNotEqual(code, 0, out + err)
        self.assertIn("data follows the JSON value", out + err)

    def test_what_git_writes_so_is_the_system(self):
        self.assertEqual(cargo_rattle._CRLF_CHECKOUTS, cargo_rattle.os.name == "nt")


if __name__ == "__main__":
    unittest.main()
