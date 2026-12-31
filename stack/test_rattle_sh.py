#!/usr/bin/env python3
"""rattle.sh fails when a crate that was asked for is not built, or when its tests are not those of rustc's build.
Run: python3 -B stack/test_rattle_sh.py

A stand-in takes the place of the compiler: it refuses the crate named in REFUSE and accepts every other, lists as a
crate's tests the lines of LIST, and links programs that pass."""

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "rattle.sh"
STAND_IN = """#!/bin/sh
command=$1 output= last=
for word; do
  [ "$last" = --crate-name ] && [ "$word" = "$REFUSE" ] && { echo "error: refused by the stand-in"; exit 1; }
  [ "$last" = --output ] && output=$word
  last=$word
done
[ -z "$output" ] && exit 0
case $command in
  test-list) printf '%s' "$LIST" > "$output" ;;
  link) printf '#!/bin/sh\\nexit 50\\n' > "$output" && chmod +x "$output" ;;
  *) : > "$output" ;;
esac
"""


def build(folder, out, crate, refuse="", listed=""):
    package = Path(folder, "package")
    (package / "std").mkdir(parents=True, exist_ok=True)
    (package / "std" / "std.rti").touch()
    compiler = package / "rattle"
    compiler.write_text(STAND_IN, newline="\n")
    compiler.chmod(0o755)
    env = dict(os.environ, REFUSE=refuse, LIST=listed, STACK_OUT=str(out))
    return subprocess.run(["bash", str(SCRIPT), str(package), crate], env=env, capture_output=True, text=True)


class Blocked(unittest.TestCase):
    def build_server(self, folder, out):
        return build(folder, out, "server", refuse="runtime")

    def test_a_crate_blocked_by_one_below_fails_the_run(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder, "test outputs", "nested")
            run = self.build_server(folder, out)
            self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
            self.assertIn("ERROR: server: not built, since runtime does not build: error: refused by the stand-in", run.stdout)
            self.assertNotIn("everything is as listed", run.stdout)
            self.assertEqual((out / "log" / "runtime.lib").read_text().strip(), "failed")

    def test_an_output_file_stops_the_run_before_the_first_build(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder, "out")
            out.touch()
            run = self.build_server(folder, out)
            self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
            self.assertNotIn("== libraries", run.stdout)

    def test_the_run_fails_if_it_cannot_record_a_blocked_library(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder, "out")
            (out / "log" / "server.lib").mkdir(parents=True)
            run = self.build_server(folder, out)
            self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
            self.assertNotIn("everything is as listed", run.stdout)

    def test_a_trailing_newline_cannot_redirect_the_outputs(self):
        with tempfile.TemporaryDirectory() as folder:
            other = Path(folder, "out")
            other.mkdir()
            run = self.build_server(folder, Path(folder, "out\n"))
            self.assertEqual(run.returncode, 2, run.stdout + run.stderr)
            self.assertNotIn("== libraries", run.stdout)
            self.assertEqual(list(other.iterdir()), [])


@unittest.skipUnless(shutil.which("rustc"), "rustc is not installed")
class Names(unittest.TestCase):
    def test_a_test_that_only_rustcs_build_has_fails_the_run_by_name(self):
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder, "out")
            run = build(folder, out, "csv")
            self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
            names = re.findall(r"(?m)^ERROR: csv::(\S+) is a test of rustc's build and not of Rattle's", run.stdout)
            self.assertTrue(names, run.stdout + run.stderr)
            # With the same tests listed, the same crate passes; with one of them gone, that one is named.
            listed = "".join("%d csv::%s returns\n" % (i, name) for i, name in enumerate(names))
            run = build(folder, out, "csv", listed=listed)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            run = build(folder, out, "csv", listed=listed.partition("\n")[2])
            self.assertEqual(run.returncode, 1, run.stdout + run.stderr)
            self.assertIn("ERROR: csv::%s is a test of rustc's build" % names[0], run.stdout)
            self.assertIn("1 problem(s)", run.stdout)


if __name__ == "__main__":
    unittest.main()
