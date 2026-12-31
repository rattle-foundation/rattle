# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""AnTT reads a .antt file only with LF line ends. `new` and `init` keep them so with a .gitattributes, and the
refusal of a file with CRLF says what to type.

Run: python3 -m unittest discover -s tests -v
"""

import contextlib
import io
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle

SAID = """error: carriage return (U+000D): use LF line endings
 --> proofs/Lib.antt:1:96
  |
"""


class LineEnds(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def test_new_and_init_keep_antt_and_rt_files_at_lf(self):
        for command in ("new", "init"):
            folder = self.tmp / command
            if command == "init":
                folder.mkdir()
            code, _, err = run_cargo_rattle(command, str(folder))
            self.assertEqual(code, 0, err)
            self.assertEqual((folder / ".gitattributes").read_bytes(), b"*.antt text eol=lf\n*.rt text eol=lf\n")

    def test_init_leaves_a_gitattributes_that_is_there(self):
        folder = self.tmp / "old"
        folder.mkdir()
        (folder / ".gitattributes").write_bytes(b"* -text\r\n")
        code, _, err = run_cargo_rattle("init", str(folder))
        self.assertEqual(code, 0, err)
        self.assertEqual((folder / ".gitattributes").read_bytes(), b"* -text\r\n")

    def test_the_refusal_of_crlf_says_why_and_what_to_type_and_the_command_works(self):
        lines = cargo_rattle.crlf_antt_help(SAID, self.tmp)
        self.assertEqual(len(lines), 2, lines)
        self.assertIn("LF line ends", lines[0])
        self.assertIn("*.antt text eol=lf", lines[0])
        (self.tmp / "proofs").mkdir()
        file = self.tmp / "proofs" / "Lib.antt"
        file.write_bytes(b"a\r\nb \xe2\x86\x92\r\n")
        code, path = lines[1].strip().split(' -c "', 1)[1][:-1].split('" "')
        self.assertEqual(path, file.as_posix())
        subprocess.run([sys.executable, "-c", code, path], cwd=Path(__file__).parent, check=True)
        self.assertEqual(file.read_bytes(), b"a\nb \xe2\x86\x92\n")

    def test_on_windows_the_command_starts_with_a_python_that_runs(self):
        for working, word in ((("python", "py"), "python"), (("py",), "py"), ((), None)):
            def run(words, **_):
                return types.SimpleNamespace(returncode=0 if Path(words[0]).name in working else 9009)

            with self.subTest(working), mock.patch.object(cargo_rattle, "IS_WINDOWS", True), \
                    mock.patch.object(cargo_rattle, "find_program", Path), \
                    mock.patch.object(cargo_rattle.subprocess, "run", run):
                line = cargo_rattle.crlf_antt_help(SAID, self.tmp)[1].strip()
            if word:
                self.assertTrue(line.startswith(word + ' -c "'), line)
            else:
                self.assertTrue(line.startswith("(save ") and line.endswith("in your editor)"), line)

    def test_build_and_check_print_the_help_too(self):
        stub = types.SimpleNamespace(crash=None, seen_output=[SAID], project=types.SimpleNamespace(folder=self.tmp))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            cargo_rattle.Build.fail(stub, types.SimpleNamespace(name="app"))
        self.assertIn("help: AnTT reads a .antt file only with LF line ends", err.getvalue())

    def test_no_help_for_another_error_or_another_file(self):
        self.assertEqual(cargo_rattle.crlf_antt_help("error: unknown name\n --> proofs/Lib.antt:1:1\n", self.tmp), [])
        self.assertEqual(cargo_rattle.crlf_antt_help(SAID.replace(".antt", ".rt"), self.tmp), [])


if __name__ == "__main__":
    unittest.main()
