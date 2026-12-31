# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""An old Python (Ubuntu 22.04 has 3.10) is told what is needed, in one sentence, and not left with a traceback
at `import tomllib`. The words agree with those of cargo-rattle.cmd and windows/launcher.rs.

Run: python3 -m unittest discover -s tests -v
"""

import ast
import re
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "cargo-rattle"


class OldPython(unittest.TestCase):
    def source(self):
        return SCRIPT.read_text(encoding="utf-8")

    def test_the_file_is_read_by_python_3_8_up_to_the_check(self):
        ast.parse(self.source(), feature_version=(3, 8))
        head = self.source().split("\nimport argparse\n")[0]
        imports = re.findall(r"^(?:import|from) .*$", head, re.M)
        self.assertEqual(imports, ["import sys"])  # nothing else is loaded before the version is known

    def test_python_3_10_gets_a_sentence_and_a_status_that_is_not_zero(self):
        run = subprocess.run(
            [sys.executable, "-I", "-c",
             "import sys\nsys.version_info = (3, 10, 12, 'final', 0)\nsrc = open(sys.argv[1], encoding='utf-8').read()\n"
             "exec(compile(src[:src.index('\\nimport argparse\\n')], sys.argv[1], 'exec'), {'__name__': '__main__'})\n"
             "print('went on')", str(SCRIPT)],
            capture_output=True, text=True, timeout=60)
        self.assertNotEqual(run.returncode, 0)
        self.assertNotIn("went on", run.stdout)
        self.assertNotIn("Traceback", run.stderr)
        self.assertEqual(len(run.stderr.strip().splitlines()), 1, run.stderr)
        for word in ("needs Python 3.11 or later", "Python 3.10.12", "python3.12 cargo-rattle"):
            self.assertIn(word, run.stderr)

    def test_python_3_10_is_shown_a_newer_one_that_is_there(self):
        run = subprocess.run(
            [sys.executable, "-I", "-c",
             "import shutil, sys\nsys.version_info = (3, 10, 12, 'final', 0)\n"
             "shutil.which = lambda n: '/usr/bin/' + n if n == 'python3.11' else None\n"
             "src = open(sys.argv[1], encoding='utf-8').read()\n"
             "exec(compile(src[:src.index('\\nimport argparse\\n')], sys.argv[1], 'exec'), {'__name__': '__main__'})",
             str(SCRIPT)], capture_output=True, text=True, timeout=60)
        self.assertIn("`python3.11 cargo-rattle ...`", run.stderr)

    def test_the_words_begin_as_those_of_the_windows_starters(self):
        start = "cargo-rattle: this needs Python 3.11 or later"
        root = SCRIPT.parent
        self.assertIn(start, (root / "windows" / "launcher.rs").read_text(encoding="utf-8"))
        self.assertIn(start, (root / "cargo-rattle.cmd").read_text(encoding="utf-8"))
        self.assertIn(start, self.source())

    def test_python_3_11_goes_on(self):
        if sys.version_info < (3, 11):
            self.skipTest("this Python is older")
        run = subprocess.run([sys.executable, "-I", str(SCRIPT), "rattle", "--help"],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(run.returncode, 0, run.stderr)


if __name__ == "__main__":
    unittest.main()
