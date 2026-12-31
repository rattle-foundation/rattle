# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""The files that people and CI start by their path are executable in Git's index. A mode gets lost
easily where a commit is made without a checkout, or on Windows, and nothing else would notice until
the command is typed.

Run: python3 -m unittest discover -s tests -v
"""

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
RUN_DIRECTLY = (
    "stack/cargo-rattle/cargo-rattle",
    "stack/cargo-rattle/make-prove-kit.py",
    "stack/cargo-rattle/starter.py",
    "stack/rattle.sh",
    "stack/test.sh",
    "stack/deploy/live/gcp.sh",
    "rattle/tests/packages/check.sh",
)


class RunDirectly(unittest.TestCase):
    def test_they_are_executable_in_the_index(self):
        try:
            done = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-s", "-z", "--", *RUN_DIRECTLY],
                                  capture_output=True, check=True)
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("this is not a Git checkout")
        modes = {path: entry.split()[0] for entry, _, path in
                 (line.partition("\t") for line in done.stdout.decode().split("\0") if line)}
        if not modes:
            self.skipTest("Git does not track these files here")
        self.assertEqual({p: modes.get(p) for p in RUN_DIRECTLY}, dict.fromkeys(RUN_DIRECTLY, "100755"))


if __name__ == "__main__":
    unittest.main()
