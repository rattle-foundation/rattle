#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""build.sh and make-std.sh, which people download, run with the tools that a Mac has too.

`realpath` and `nproc` are stand-ins that do no more than a Mac's, so a GNU option is found on Linux as well. The compiler is
one that only writes down its words and makes the files that it is asked for. Needs bash."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
RATTLE = HERE.parents[1]
REALPATH = """#!/bin/sh
case $1 in -*) echo "realpath: illegal option" >&2; exit 1 ;; esac
[ -e "$1" ] || exit 1
exec "%s" "$1"
"""
COMPILER = """#!%s
import os, sys
words = sys.argv[1:]
with open(os.environ["RECORD"], "a") as f:
    print(*words, sep="\\t", file=f)
for option, value in zip(words, words[1:]):
    if words[0] != "build" and option in ("--output", "--codegen-output", "--export-output"):
        open(value, "w").close()
"""


@unittest.skipIf(os.name == "nt", "the package is for Linux")
class PackageScripts(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="package scripts ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.package, self.tools, self.work = self.root / "package", self.root / "tools", self.root / "work"
        for made in (self.package / "std", self.tools, self.work / "real"):
            made.mkdir(parents=True)
        for name in ("build.sh", "make-std.sh"):
            shutil.copy(HERE / name, self.package)
        (self.package / "std/std.rti").touch()
        self.program(self.package / "rattle", COMPILER % sys.executable)
        self.program(self.tools / "realpath", REALPATH % shutil.which("realpath"))
        self.program(self.tools / "nproc", "#!/bin/sh\nexit 127\n")

    def program(self, path, text):
        path.write_text(text)
        path.chmod(0o755)

    def run_script(self, name, *args):
        """Runs a script of the package in `work`. Returns the words of each call of the compiler."""
        record = self.root / "record"
        record.unlink(missing_ok=True)
        done = subprocess.run(["bash", str(self.package / name), *map(str, args)], cwd=self.work, capture_output=True, text=True,
                              env={"PATH": f"{self.tools}:{os.environ['PATH']}", "HOME": str(self.root), "RECORD": str(record)})
        self.assertEqual(done.returncode, 0, done.stderr)
        return [line.split("\t") for line in record.read_text().splitlines()]

    def test_the_output_may_be_in_a_folder_that_does_not_exist_yet(self):
        (self.work / "app.rt").touch()
        (self.work / "link").symlink_to("real")
        (self.work / "real/old").touch()
        for output in ("new", "none/deeper/new", "link/new", "link/old", "link/none/new", "none/../new", "none/./new", "../new",
                       "two words/new", self.root / "none/new", "/none/new"):
            with self.subTest(output):
                call, = self.run_script("build.sh", "app.rt", output)
                self.assertEqual(call[call.index("--output") + 1], os.path.realpath(self.work / output))

    def test_the_library_goes_into_a_new_folder_beside_the_caller(self):
        (self.work / "rattle").symlink_to(RATTLE)
        calls = self.run_script("make-std.sh", "rattle", "new/std")
        self.assertTrue((self.work / "new/std/std.rti").is_file())
        self.assertEqual(os.readlink(self.work / "new/std/std.rts"), "std.rto")
        threads = {call[call.index("--threads") + 1] for call in calls if call[0] == "object"}
        self.assertEqual(len(threads), 1)
        self.assertGreater(int(threads.pop()), 0)


if __name__ == "__main__":
    unittest.main()
