#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests of tools/fuzz/generate.py and run.py (no Rattle compiler required):
    python3 -m unittest discover -s tools/fuzz -p 'test_*.py'
"""
import contextlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import generate  # noqa: E402
import run  # noqa: E402


def ran(status=0, out=b"1\n", err=b""):
    return run.Result(status, out, err)


RUSTC_PANIC = b"\nthread 'main' (7) panicked at p.rs:3:48:\nattempt to add with overflow\nnote: run with `RUST_BACKTRACE=1`\n"
RATTLE_PANIC = b"panicked at p.rt:3:47:\nattempt to add with overflow\n"


class Generate(unittest.TestCase):
    def run_script(self, *args):
        return subprocess.run(
            [sys.executable, "-B", str(HERE / "generate.py"), *args],
            cwd=HERE.parents[1],
            capture_output=True,
            text=True,
        )

    def test_help_options_print_usage_and_exit_successfully(self):
        for option in ("--help", "-h"):
            with self.subTest(option=option):
                result = self.run_script(option)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("usage: generate.py SEED", result.stdout)
                self.assertNotIn("Traceback", result.stderr)

    def test_a_non_integer_seed_is_a_one_line_usage_error(self):
        result = self.run_script("not-a-seed")
        self.assertEqual(result.returncode, 2)
        self.assertNotIn("Traceback", result.stdout + result.stderr)
        self.assertEqual(len((result.stdout + result.stderr).splitlines()), 1)

    def test_a_seed_gives_the_same_program_in_another_process(self):
        for seed in (0, 17):
            texts = {subprocess.run([sys.executable, "-B", str(HERE / "generate.py"), str(seed)], capture_output=True,
                                    env={**os.environ, "PYTHONHASHSEED": hashes}, check=True).stdout for hashes in ("1", "2")}
            self.assertEqual(len(texts), 1)
            self.assertEqual(texts.pop().decode().replace("\r\n", "\n"), generate.generate(seed))

    def test_seeds_differ(self):
        self.assertEqual(len({generate.generate(seed) for seed in range(20)}), 20)

    def test_the_programs_together_use_each_construct(self):
        text = "".join(generate.generate(seed) for seed in range(40))
        for part in ("struct S0", "enum E0", "Vec<", "match ", "loop {", "while ", "for ", ".wrapping_", ".checked_",
                     ".push(", ".iter_mut()", "return ", "break 'l", "continue 'l", ".unwrap()"):
            self.assertIn(part, text)

    @unittest.skipUnless(shutil.which("rustc"), "rustc is needed")
    def test_rustc_accepts_the_programs_and_they_end(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as work:
            for seed in range(6):
                Path(work, "p.rs").write_text(generate.generate(seed), encoding="utf-8")
                built = run.limited(["rustc", *run.RUSTC_FLAGS, "p.rs", "-o", "p" + run.EXE], work, 300)
                self.assertEqual(built.status, 0, built.err.decode())
                got = run.limited([str(Path(work, "p" + run.EXE))], work, 30)
                self.assertIn(got.status, (0, 101))
                self.assertTrue(got.out or got.status == 101)


class Difference(unittest.TestCase):
    def test_equal_runs(self):
        self.assertIsNone(run.difference(ran(), ran()))

    def test_another_output(self):
        self.assertIn("line 2", run.difference(ran(out=b"1\n2\n"), ran(out=b"1\n3\n")))
        self.assertIn("(ended)", run.difference(ran(out=b"1\n2\n"), ran(out=b"1\n")))

    def test_another_exit_status(self):
        self.assertIn("exit status", run.difference(ran(), ran(run.RATTLE_PANIC[0])))

    def test_the_documented_status_of_a_panic_is_no_difference(self):
        self.assertIsNone(run.difference(ran(101, err=RUSTC_PANIC), ran(run.RATTLE_PANIC[0], err=RATTLE_PANIC)))

    def test_a_panic_must_be_the_same_one(self):
        reference = ran(101, err=RUSTC_PANIC)
        for err in (RATTLE_PANIC.replace(b"add", b"subtract"), RATTLE_PANIC.replace(b":3:", b":4:"), b""):
            self.assertIn("panic", run.difference(reference, ran(run.RATTLE_PANIC[0], err=err)))
        self.assertIn("panicked", run.difference(reference, ran(0)))

    def test_a_program_that_does_not_end(self):
        self.assertIn("in time", run.difference(ran(), ran(None)))

    def test_refusal_and_crash(self):
        self.assertTrue(run.refusal(ran(1, b"", b"error[E0599]: no method named `x`\n")))
        self.assertFalse(run.refusal(ran(1, b"", b"panicked at a.rt:1:1:\nerror")))
        self.assertFalse(run.refusal(ran(0xC000001D, b"", b"error")))


class Run(unittest.TestCase):
    """main(), with a fake in place of both compilers and of the programs."""

    def campaign(self, rattle_build=ran(), rattle_run=ran(), rustc_build=ran(), extra=()):
        def limited(command, cwd, seconds):
            name = Path(command[0]).name
            if name == "rustc":
                return rustc_build
            if name == "build.sh":
                if rattle_build.status == 0:
                    Path(cwd, command[2]).write_bytes(b"")
                return rattle_build
            return ran() if name.startswith("reference") else rattle_run

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(run, "limited", limited):
            script = Path(folder, "build.sh")
            script.write_text("")
            out, said = Path(folder, "out"), io.StringIO()
            with contextlib.redirect_stdout(said):
                status = run.main(["--rattle", str(script), "--seeds", "2", "--out", str(out), *extra])
            kept = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
            return status, said.getvalue(), kept

    def test_no_difference(self):
        status, said, kept = self.campaign(extra=["--o3-every", "2"])
        self.assertEqual((status, kept), (0, []))
        self.assertRegex(said, r"-O3 +same +1\b")
        self.assertRegex(said, r"baseline +same +2\b")

    def test_a_difference_keeps_the_seed_and_the_file(self):
        status, said, kept = self.campaign(rattle_run=ran(out=b"2\n"))
        self.assertEqual(status, 1)
        self.assertIn("seed 1: baseline differs", said)
        self.assertEqual(kept[:3], ["seed-0/p.rs", "seed-0/p.rt", "seed-0/report.txt"])

    def test_a_refused_program_is_no_miscompilation(self):
        status, said, kept = self.campaign(rattle_build=ran(1, b"", b"error: no such thing\n"))
        self.assertEqual(status, 2)  # nothing was compared
        self.assertIn("refused 2 times: error: no such thing", said)
        self.assertNotIn("differs", said)
        self.assertEqual(len(kept), 6)

    def test_a_compiler_crash(self):
        status, said, _ = self.campaign(rattle_build=ran(139, b"", b""))
        self.assertEqual(status, 1)
        self.assertIn("crashed", said)

    def test_rustc_refusing_is_a_fault_of_the_generator(self):
        status, said, _ = self.campaign(rustc_build=ran(1, b"", b"error: bad\n"))
        self.assertEqual(status, 2)
        self.assertIn("generator", said)


if __name__ == "__main__":
    unittest.main()
