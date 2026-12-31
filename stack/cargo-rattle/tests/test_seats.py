# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""stack/seats, the small app of one rule under a contract.

Without a compiler: the program is one file under 100 lines, and the line that its README says to break is there
once. Where RATTLE_COMPILER names the folder of a built Rattle: its tests pass, each of three planted bugs makes
them fail, and on Linux it is proved and the broken line is refused as the README says.

Run: python3 -m unittest discover -s tests -v
"""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from test_cargo_rattle import _cwd, run_cargo_rattle

STACK = Path(__file__).resolve().parents[2]
RIGHT, WRONG = "want <= SEATS - taken", "want <= SEATS"
# name: (exact text of src/main.rt, replacement, the test that must fail)
PLANTED = {
    "the seats that are taken are not counted": (RIGHT, WRONG, "book_fits_up_to_the_last_seat"),
    "post books without asking book": (
        """let Some(after) = book(before, want) else {
        return page(409, before, "That many seats are not free.");
    };""", "let after = book(before, want).unwrap_or(before);", "the_routes_book_and_refuse"),
    "the lock is let go between reading and writing": (
        "    match db.execute(", "    drop(db);\n    let Ok(mut db) = app.db.lock() else { return failed() };\n"
        "    match db.execute(", "of_two_who_want_the_last_seat_one_gets_it"),
}


class Seats(unittest.TestCase):
    source = (STACK / "seats" / "src" / "main.rt").read_text(encoding="utf-8")

    def test_the_program_is_one_small_file_and_the_readme_breaks_a_line_of_it(self):
        self.assertLess(len(self.source.splitlines()), 100)
        for old, _, test in PLANTED.values():
            self.assertEqual(self.source.count(old), 1, old)
            self.assertIn("fn %s()" % test, (STACK / "seats" / "src" / "tests.rs").read_text(encoding="utf-8"))
        readme = (STACK / "seats" / "README.md").read_text(encoding="utf-8")
        for block in (RIGHT, WRONG):
            self.assertIn("```text\n%s\n```" % block, readme)

    def copy(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for name in ("seats", "server", "http", "http2", "runtime", "datetime", "db"):
            shutil.copytree(STACK / name, Path(tmp.name) / name, ignore=shutil.ignore_patterns("target"))
        return Path(tmp.name) / "seats"

    def cargo(self, folder, *argv):
        with _cwd(folder):
            got, out, err = run_cargo_rattle(*argv, "--compiler", os.environ["RATTLE_COMPILER"])
        return got, out + err

    @unittest.skipUnless(os.environ.get("RATTLE_COMPILER"), "needs a built Rattle")
    @unittest.skipIf(sys.platform == "darwin", "the app was not tried on a Mac yet")
    def test_the_tests_pass_and_each_planted_bug_fails_one(self):
        folder = self.copy()
        got, said = self.cargo(folder, "test")
        self.assertEqual(got, 0, said)
        for name, (old, new, test) in PLANTED.items():
            with self.subTest(name):
                (folder / "src" / "main.rt").write_text(self.source.replace(old, new), encoding="utf-8")
                # A race is not lost every time: 8 runs of 10 see the dropped lock.
                for _ in range(8):
                    got, said = self.cargo(folder, "test")
                    if got:
                        break
                self.assertNotEqual(got, 0, said)
                self.assertIn("tests::%s ... FAILED" % test, said)

    @unittest.skipUnless(os.environ.get("RATTLE_COMPILER") and sys.platform == "linux", "proofs run on Linux")
    def test_it_is_proved_and_the_broken_line_is_refused(self):
        folder = self.copy()
        got, said = self.cargo(folder, "prove")
        self.assertEqual(got, 0, said)
        self.assertIn("Proved", said)
        (folder / "src" / "main.rt").write_text(self.source.replace(RIGHT, WRONG), encoding="utf-8")
        got, said = self.cargo(folder, "prove")
        self.assertNotEqual(got, 0, said)
        self.assertIn("the `ensures fits` does not follow. taken = 20, want = 1, now = 21", said)


if __name__ == "__main__":
    unittest.main()
