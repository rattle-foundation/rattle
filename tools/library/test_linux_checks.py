#!/usr/bin/env python3
# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""The files of `std` that generate-linux.sh writes and that can be compared without antt or a compiler: the twins that
a build without proofs calls, and the two Windows twins. The others, src/os/linux.rt and its proofs, need antt:
run rattle/library/std/generate-linux.sh and look at `git diff`."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
STD = ROOT / "rattle/library/std"
SEAM = ROOT / "rattle/tests/unproved/std_windows/seam/gen.py"


def run(*args):
    # the output goes where not every sign of a clause can be written, as into a pipe on Windows
    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    return subprocess.run([sys.executable, "-B", *map(str, args)], capture_output=True, text=True, encoding="cp1252",
                          env=env)


class Generated(unittest.TestCase):
    def test_unproved_rt_is_what_the_generator_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp)
            (copy / "src/os/linux").mkdir(parents=True)  # the generator writes beside its own file, so it runs in a copy
            shutil.copy(STD / "generate-linux-checks.py", copy)
            shutil.copy(STD / "src/os/linux.rt", copy / "src/os")
            out = run(copy / "generate-linux-checks.py")
            self.assertEqual(out.returncode, 0, out.stderr)
            written = (copy / "src/os/linux/unproved.rt").read_text(encoding="utf-8")
        self.assertTrue(written == (STD / "src/os/linux/unproved.rt").read_text(encoding="utf-8"),
                        "src/os/linux/unproved.rt is not what generate-linux-checks.py writes: "
                        "run python3 rattle/library/std/generate-linux-checks.py")

    def test_the_windows_twins_are_what_gen_py_writes(self):
        out = run(SEAM, "--check", STD / "src")  # writes nothing
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)


if __name__ == "__main__":
    unittest.main()
