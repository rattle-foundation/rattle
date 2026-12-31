# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""`clean` beside a command that writes into the target folder says so and removes nothing.

Run: python3 -m unittest discover -s tests -v
"""

import tempfile
import unittest
from pathlib import Path

from test_cargo_rattle import cargo_rattle, run_cargo_rattle


class CleanBeside(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name)
        (self.dir / "Rattle.json").write_text('{"name": "app", "version": "0.1.0"}', encoding="utf-8")
        for folder in ("debug", "release", "debug/deeper"):
            (self.dir / "target" / folder).mkdir(parents=True, exist_ok=True)
            (self.dir / "target" / folder / "made").write_text("x", encoding="utf-8")

    def clean(self, *argv):
        return run_cargo_rattle("clean", "--manifest-path", str(self.dir / "Rattle.json"), *argv)

    def test_a_build_that_is_writing_stops_clean_and_nothing_is_removed(self):
        for busy, argv in (("debug", ()), ("release", ("--release",)), ("debug/deeper", ())):
            with self.subTest(busy), cargo_rattle._one_at_a_time(self.dir / "target" / busy):
                code, _, err = self.clean(*argv)
                self.assertEqual(code, 1, err)
                self.assertIn("another cargo rattle is writing in", err)
                self.assertTrue((self.dir / "target" / busy / "made").is_file())
                self.assertTrue((self.dir / "target" / "release" / "made").is_file())

    def test_with_nothing_beside_it_clean_removes_the_folder(self):
        with cargo_rattle._one_at_a_time(self.dir / "target" / "debug"):
            pass
        code, _, err = self.clean()
        self.assertEqual(code, 0, err)
        self.assertFalse((self.dir / "target").exists())
