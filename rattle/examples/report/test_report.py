# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""The report example: the files are whole, and with a compiler it is proved and each wrong body is refused.

Run: python3 -B -m unittest discover -s rattle/examples/report -v
     RATTLE_COMPILER=/path/to/rattle-x86_64-linux python3 -B -m unittest discover -s rattle/examples/report -v
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
CARGO_RATTLE = REPO / "stack" / "cargo-rattle" / "cargo-rattle"
COMPILER = os.environ.get("RATTLE_COMPILER", "")

# What `tally` says, and each way to break it: the file, the text and what takes its place.
MISTAKES = {
    "the first amount is left out": ("src/lib.rt", "for i in 0..groups.len()", "for i in 1..groups.len()"),
    "an amount is added twice": ("src/lib.rt", ".checked_add(amounts[i])?", ".checked_add(amounts[i])?.checked_add(amounts[i])?"),
    "a total is wrapped": ("src/lib.rt", ".checked_add(amounts[i])?", ".wrapping_add(amounts[i])"),
    "the contract claims one too many": ("src/lib.rt", "sum t \u2261 sum amounts.now", "sum t \u2261 sum amounts.now + 1"),
}


def read(part):
    return (HERE / part).read_text(encoding="utf-8")


class Files(unittest.TestCase):
    """The files, with no compiler."""

    def test_each_folder_that_the_manifest_names_is_there(self):
        for name, package in json.loads(read("Rattle.json"))["packages"].items():
            self.assertTrue((HERE / package["path"] / "Rattle.json").is_file(), name)

    def test_each_file_that_the_page_names_is_there(self):
        for part in re.findall(r"\| `([^`]+)` \|", read("README.md")):
            self.assertTrue((HERE / part).exists(), part)

    def test_each_mistake_changes_its_file(self):
        for name, (part, old, _) in MISTAKES.items():
            self.assertEqual(read(part).count(old), 1, name)

    def test_the_proof_has_no_way_round(self):
        for part in ("src/lib.rt", "proofs/Lib.antt", "proofs/Invariants.antt"):
            self.assertNotRegex(read(part), r"unproved|axiom|admit|\bsorry\b|unconfined", part)


@unittest.skipUnless(COMPILER and sys.platform.startswith("linux") and shutil.which("cargo"),
                     "needs Linux, cargo and RATTLE_COMPILER")
class Proofs(unittest.TestCase):
    """The real tools."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        work = Path(temporary.name)
        self.example = work / "rattle" / "examples" / "report"
        shutil.copytree(HERE, self.example, ignore=shutil.ignore_patterns("target", "__pycache__"))
        for package in ("args", "csv"):
            shutil.copytree(REPO / "stack" / package, work / "stack" / package)

    def cargo_rattle(self, *words):
        return subprocess.run([sys.executable, str(CARGO_RATTLE), *words], cwd=self.example, text=True,
                              capture_output=True, timeout=900, env=dict(os.environ, RATTLE_COMPILER=os.path.abspath(COMPILER)))

    def test_it_is_proved_and_its_tests_pass(self):
        for words in (["prove"], ["test"]):
            out = self.cargo_rattle(*words)
            self.assertEqual(out.returncode, 0, out.stdout + out.stderr)

    def test_each_mistake_is_refused(self):
        source = self.example / "src" / "lib.rt"
        right = source.read_text(encoding="utf-8")
        for name, (_, old, new) in MISTAKES.items():
            with self.subTest(name):
                source.write_text(right.replace(old, new), encoding="utf-8")
                out = self.cargo_rattle("prove")
                self.assertNotEqual(out.returncode, 0, out.stdout)
                self.assertIn("so nothing is proved", out.stderr)


if __name__ == "__main__":
    unittest.main()
