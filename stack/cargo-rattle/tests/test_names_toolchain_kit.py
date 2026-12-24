# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""The names in a toolchain archive and in a proof kit are held to the rules of every system.

Run: python3 -m unittest discover -s tests -v
"""

import io
import tarfile
import tempfile
import unittest
from pathlib import Path

from test_cargo_rattle import cargo_rattle


class Toolchain(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name).resolve()
        self.stage = self.dir / "stage"
        self.stage.mkdir()

    def test_the_rules_of_windows_hold_on_every_system(self):
        ok = cargo_rattle._toolchain_part_ok
        for bad in ("nul", "con.txt", "COM1", "COM\u00b9", "lpt\u00b2.x", "a.", "a ", " a"):
            self.assertFalse(ok(bad), bad)
        for good in ("com", "comet", "COM10x", "a.b"):
            self.assertTrue(ok(good), good)
        kit = cargo_rattle._kit_path_ok
        for bad in ("a/nul", "a/con.txt", "a/foo.", "a/ b", "a//b"):
            self.assertFalse(kit(bad), bad)
        self.assertTrue(kit("a/b.txt"))

    def test_the_names_of_a_tar_are_held_to_the_rules_of_every_system(self):
        ok = cargo_rattle._toolchain_path_ok
        for good in ("bin/rattle", "std/std.rti", "a-b/c_d.e"):
            self.assertTrue(ok(good), good)
        for bad in ("", "/abs", "../x", "a/../x", "C:/x", "a:b", "a\\b", "a//b", "a/./b", "x\n"):
            self.assertFalse(ok(bad), bad)

    @unittest.skipUnless(cargo_rattle.os.name == "nt", "Windows reads these names differently")
    def test_on_windows_a_device_name_and_a_trailing_dot_are_refused(self):
        ok = cargo_rattle._toolchain_path_ok
        for bad in ("a/aux", "NUL.txt", "dots.", "space "):
            self.assertFalse(ok(bad), bad)

    def test_a_tar_that_names_a_place_outside_is_refused_and_nothing_is_written(self):
        archive = self.dir / "t.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            for name in ("ok/file", "../escaped", "C:/escaped"):
                info = tarfile.TarInfo(name)
                info.size = 1
                tar.addfile(info, io.BytesIO(b"x"))
        with self.assertRaises(SystemExit):
            cargo_rattle.unpack_toolchain(archive, self.stage)
        self.assertFalse((self.dir / "escaped").exists())


class KitNames(unittest.TestCase):
    def test_a_kit_names_only_places_below_itself(self):
        ok = cargo_rattle._kit_path_ok
        self.assertTrue(ok("prebuilt/checked_logic/a.rti"))
        for bad in ("", "/etc/x", "../x", "a/../x", "C:/x", "C:x", "a:b", "a\\b", "a\0b", 3):
            self.assertFalse(ok(bad), bad)


if __name__ == "__main__":
    unittest.main()
