#!/usr/bin/env python3
# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""python3 bench/test_measure.py: bench/measure.sh hands every file name to the checker as it
stands, whatever characters are in it, and a checker that fails only under --timings ends the run
with a message. Runs a copy of the script over a stand-in checker in a
scratch folder. Linux only: the script needs GNU realpath and stat, and /usr/bin/time."""
import os
import shutil
import subprocess
import tempfile
import unittest


@unittest.skipUnless(os.path.exists("/usr/bin/time") and os.path.exists("/proc/loadavg"), "needs GNU time on Linux")
class Measure(unittest.TestCase):
    def test_no_file_name_runs_and_a_failure_is_said(self):
        run_the_script()


def run_the_script():
    here = os.path.dirname(os.path.abspath(__file__))
    with tempfile.TemporaryDirectory() as top:
        for folder in ("bench/workload", "fixtures/accept", "out"):
            os.makedirs(os.path.join(top, folder))
        shutil.copy(os.path.join(here, "measure.sh"), os.path.join(top, "bench"))
        stand_in = os.path.join(top, "checker")
        with open(stand_in, "w") as f:
            f.write('#!/bin/sh\nfor a; do printf \'%s\\n\' "$a" >> "$SEEN"; done\n')
        os.chmod(stand_in, 0o755)
        # each name would make a file of its own if a shell read it as source
        names = [
            "fixtures/accept/a$(>pwned1).antt",
            "bench/workload/b$(>pwned2).antt",
            "c$(>pwned3).antt",
            "fixtures/accept/d';>pwned4;'.antt",
        ]
        for name in names:
            open(os.path.join(top, name), "w").close()
        seen = os.path.join(top, "out", "seen")
        env = dict(os.environ, SEEN=seen, EXTRA=os.path.join(top, names[2]))
        run = subprocess.run(
            ["bash", os.path.join(top, "bench", "measure.sh"), stand_in, "1"],
            env=env, cwd=os.path.join(top, "out"), capture_output=True, text=True,
        )
        assert run.returncode == 0, run.stdout + run.stderr
        made = [f for _, _, files in os.walk(top) for f in files if f.startswith("pwned")]
        assert not made, f"a file name ran as a command: {made}"
        with open(seen) as f:
            read = f.read()
        for name in names:
            assert os.path.basename(name) in read, f"the checker did not get {name}"
        # the pass that reads the admission times throws the checker's own words away
        with open(stand_in, "w") as f:
            f.write('#!/bin/sh\nfor a; do [ "$a" = --timings ] && exit 3; done\nexit 0\n')
        run = subprocess.run(
            ["bash", os.path.join(top, "bench", "measure.sh"), stand_in, "1"],
            env=env, cwd=os.path.join(top, "out"), capture_output=True, text=True,
        )
        assert run.returncode != 0, run.stdout
        assert "measure.sh: failed at line" in run.stderr, f"ended without a word: {run.stderr!r}"


if __name__ == "__main__":
    unittest.main()
