#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""One night: measure this commit, compare it with the last night that passed, and print PASS or FAIL.

    python3 tools/bench/nightly.py --results DIR

DIR keeps one file per commit and `baseline.json`, the last night that passed. A night that fails leaves
the baseline as it is, so the next one fails too until the cause is gone. To accept the new numbers,
delete `baseline.json`.

Exit status: 0 on PASS, 1 on FAIL (something got slower, failed or is gone), 2 when there is no verdict.

Standard library only; Python 3.9 or newer.
"""
import argparse
import shutil
import sys
from pathlib import Path

import compare as C
import measure as M

SUITE = Path(__file__).resolve().parent / "suite.json"


def main(argv=None, out=None, runner=M.run_process, which=shutil.which):
    out = out or sys.stdout
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", required=True, help="folder that is kept from one night to the next")
    ap.add_argument("--suite", default=str(SUITE), help="what to measure (default: suite.json beside this script)")
    ap.add_argument("--root", default=str(M.ROOT), help="repository root (default: this checkout)")
    ap.add_argument("--commit", help="commit SHA to record (default: git rev-parse HEAD)")
    args = ap.parse_args(argv)
    commit = args.commit or M.resolve_commit(Path(args.root), runner=runner)
    night = M.output_path_for(commit, out_dir=args.results)
    baseline = Path(args.results) / "baseline.json"
    measured = M.main(["--suite", args.suite, "--root", args.root, "--commit", commit, "--out", str(night)],
                      runner=runner, which=which)
    if measured == 2:
        return 2
    passed = measured == 0
    if baseline.exists():
        compared = C.main([str(baseline), str(night), "--regressions-only"], out=out)
        if compared == 2:
            return 2
        passed = passed and compared == 0
    else:
        out.write("No baseline yet: nothing to compare with.\n")
    if passed:
        shutil.copyfile(night, baseline)
    out.write("PASS\n" if passed else "FAIL\n")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
