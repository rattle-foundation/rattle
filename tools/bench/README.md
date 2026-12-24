# tools/bench

Measure compiler builds and compiled programs in user-space instructions (`perf stat -e instructions:u`),
record proof times and fallback counts per crate, write one JSON file per commit, and compare two commits
to name what moved by more than a limit.

    python3 tools/bench/measure.py --suite SUITE.json --out-dir results/
    python3 tools/bench/compare.py results/BASE.json results/HEAD.json --limit 2.0
    python3 -m unittest discover -s tools/bench -p 'test_*.py'

## Each night

On Linux, with the compiler in `rattle/build/rattle`:

    (cd rattle && bazel build --output_groups=code //library/{core,os,access,heap,global,alloc,std})
    python3 tools/bench/nightly.py --results DIR

This measures `suite.json` (six programs: their builds at `-O3` without proofs, and their runs), compares with the
last night that passed, and ends in `PASS` or `FAIL`. Keep `DIR` from one night to the next. A night fails when
something is more than 2% slower, fails or is gone; after a failure, delete `DIR/baseline.json` to accept the new
numbers. The baseline moves with each night that passes, so several changes below 2% can add up unnoticed.
The suite has no proofs yet.

## Suite file format

A JSON object with optional `builds`, `programs`, and `proofs` maps. Each entry is a command list, a shell
string, or `{"cmd": [...], "cwd": "...", "env": {...}}`. Proof entries may also set `fallback_pattern`
(a regular expression matched against stdout and stderr).

## Exit status

- `measure.py`: `0` all benchmarks succeeded, `1` at least one failed, `2` bad arguments or missing `perf`.
- `compare.py`: `0` nothing moved past the limit (and no failures), `1` something moved past the limit or failed
  (with `--regressions-only`, only regressions and failures exit `1`), `2` unreadable input.

`compare.py` also exits 1 for a benchmark that is in the base file only; `--allow-removed` says that it is meant.
