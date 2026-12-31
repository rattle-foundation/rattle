# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Checks of the benchmark driver without building the programs."""
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bench


class Driver(unittest.TestCase):
    @patch.object(bench, "environment", return_value={"perf_counters_usable": {}})
    def setUp(self, environment):
        from argparse import Namespace
        self.driver = bench.Bench(Namespace(pkg=".", work=".", only="csv_sales", pin=True))

    def compare(self, a, b, status=0):
        results = [subprocess.CompletedProcess([], status, out) for out in (a, b)]
        with patch.object(subprocess, "run", side_effect=results) as run:
            self.driver.compare_outputs("build", ["rustc-release", "rattle-O3"], "small", self.driver.programs)
        self.assertFalse(run.call_args.kwargs.get("text"))

    def test_stdout_must_match_byte_for_byte(self):
        with self.assertRaises(SystemExit):
            self.compare(b"1\n", b"1\r\n")
        with self.assertRaises(SystemExit):
            self.compare(b"", b"", status=1)
        self.compare(b"1\n", b"1\n")
        self.assertEqual(self.driver.res["outputs"], {"build/csv_sales": "1\n"})

    @unittest.skipUnless(hasattr(os, "wait4"), "bench.py measures with wait4")
    def test_each_run_must_keep_the_untimed_answer(self):
        d = self.driver
        d.a.pin, d.a.perf, d.a.sha_rounds = False, False, 1
        d.a.warmup, d.a.runs = 1, 2
        with tempfile.TemporaryDirectory() as tmp:
            program = Path(tmp, "sales")
            count = Path(tmp, "sales.count")
            for turn, change, why in [(2, "exit 7", "warm-up 1: .* exited with 7"),
                                      (2, "exit 0", "warm-up 1: .* output differs"),
                                      (4, r"printf '1\r\n'", "round 2: .* output differs"),
                                      (3, r"printf '1\nextra'", "round 1: .* output differs")]:
                with self.subTest(turn=turn, change=change), patch.object(d, "build_cmd", return_value=(None, None, program)):
                    count.write_text("0")
                    program.write_text(f'''#!/bin/sh
n=$(($(cat "$0.count") + 1))
echo "$n" > "$0.count"
if [ "$n" = {turn} ]; then {change}; else echo 1; fi
''')
                    program.chmod(0o700)
                    with self.assertRaisesRegex(SystemExit, why):
                        d.run_stage("run", ["rattle-O3"], "big")
                    self.assertNotIn("rattle-O3/csv_sales", d.res["run"])


# `perf stat -x, -o FILE -e LIST COMMAND`: writes the counters to FILE, as perf does, and runs COMMAND
PERF = """#!/bin/sh
echo "100,,instructions" > "$4"
shift 6
exec "$@"
"""


@unittest.skipUnless(hasattr(os, "wait4"), "bench.py measures with wait4")
class PerfOutput(unittest.TestCase):
    def test_a_link_at_an_old_name_is_not_written_through(self):
        with tempfile.TemporaryDirectory() as folder:
            perf, victim = Path(folder, "perf"), Path(folder, "victim")
            perf.write_text(PERF)
            perf.chmod(perf.stat().st_mode | stat.S_IXUSR)
            victim.write_text("keep")
            guessed = f"/tmp/perf.{os.getpid()}.csv"
            os.symlink(victim, guessed)
            path = os.environ["PATH"]
            os.environ["PATH"] = folder + os.pathsep + path
            try:
                result = bench.timed(["true"], perf=True)
            finally:
                os.environ["PATH"] = path
                if os.path.islink(guessed):
                    os.remove(guessed)
            self.assertEqual(victim.read_text(), "keep")
            self.assertEqual(result["perf:instructions"], 100)
