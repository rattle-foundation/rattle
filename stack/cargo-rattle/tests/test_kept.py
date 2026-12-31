# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""What a release built, each later release of its line builds too, and the program does the same.

`fixtures/kept/VERSION/NAME/` is a package as it was when VERSION came out (NOTE.txt there). Its manifests and its
lock file are read in every run of the tests. It is built and run only when $RATTLE_COMPILER names a compiler package
for Linux (the folder with `rattle` and `std/`), so set that before a release.

Run: python3 -m unittest discover -s tests -p test_kept.py -v
"""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
KEPT = HERE / "fixtures/kept"
TOOL = HERE.parent / "cargo-rattle"
REAL = os.environ.get("RATTLE_COMPILER")


class Kept(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(prefix="cargo-rattle-kept-")
        self.addCleanup(work.cleanup)
        self.work = Path(work.name)
        # Nothing of the person who runs this: no config, no toolchain, no other `std/`.
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("RATTLE_", "CARGO_RATTLE_"))}
        self.env.update(HOME=str(self.work), USERPROFILE=str(self.work))

    def packages(self):
        """(name, a copy to work in) of each package that is kept."""
        found = sorted(file.parent for file in KEPT.glob("*/*/Rattle.json"))
        self.assertGreaterEqual(len(found), 3, "a package is gone from %s: NOTE.txt there says when one may go, and then "
                                "this number goes down with it" % KEPT)
        for package in found:
            name = package.relative_to(KEPT).as_posix()
            copy = Path(shutil.copytree(package, self.work / name))
            for path in (copy, *copy.rglob("*")):  # a build writes there, also when the checkout is read-only
                path.chmod(path.stat().st_mode | stat.S_IWUSR)
            yield name, copy

    def cargo_rattle(self, folder, *argv):
        done = subprocess.run([sys.executable, "-B", str(TOOL), *argv], cwd=folder, env=self.env, encoding="utf-8",
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=900)
        self.assertEqual(done.returncode, 0, "%s: %s" % (" ".join(argv[:2]), done.stderr[-2000:]))
        return done.stdout

    def test_the_files_of_a_kept_package_still_mean_the_same(self):
        for name, folder in self.packages():
            with self.subTest(name):
                self.assertIn("is up to date", self.cargo_rattle(folder, "lock", "--locked"))
                self.assertEqual(json.loads(self.cargo_rattle(folder, "metadata"))["problems"], [])

    @unittest.skipUnless(REAL and sys.platform.startswith("linux"), "needs $RATTLE_COMPILER, a compiler package for Linux")
    def test_a_kept_package_still_builds_and_does_the_same(self):
        for name, folder in self.packages():
            with self.subTest(name):
                for command in ("check", "build", "test"):
                    out = self.cargo_rattle(folder, command, "--compiler", os.path.abspath(REAL))
                self.assertIn("test result: ok. 1 passed; 0 failed;", out)
                if (folder / "run.out").is_file():
                    self.assertEqual(self.cargo_rattle(folder, "run", "--compiler", os.path.abspath(REAL)),
                                     (folder / "run.out").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
