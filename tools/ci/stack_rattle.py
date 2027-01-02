#!/usr/bin/env python3
# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""The crates of stack/ with the Rattle compiler (job `stack-rattle`): rustc alone builds them everywhere else.

    python3 -B tools/ci/stack_rattle.py PACKAGE BASE [CRATE...]

PACKAGE holds `rattle` and `std/`. BASE is a folder with the base of the change (its stack/ and rattle/examples/).
Without names, every crate of stack/test.sh. All three run, and any one of them makes it fail:

1. stack/rattle.sh PACKAGE CRATE...: builds and runs the tests with the compiler, against its own list of what does not
   pass yet.
2. `cargo rattle test` in each crate, as its user runs it. Some crates do not pass that today, and no list of them is kept
   here: a crate that fails is run again in BASE, and only what the change breaks counts, which is a crate that built
   there and does not now, or a test that passed there and fails now. A test of rattle.sh's KNOWN_TEST_FAILS may fail.
3. The formatter `rattle_format` is built with PACKAGE's compiler (about 5 s), put into PACKAGE, and the class
   `RealFormatter` of stack/cargo-rattle/tests/test_fmt.py runs it; no other job has a formatter, so there it is skipped.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# The seconds that one crate's `cargo rattle test` may take, its build included.
LIMIT = 600
FAILED = re.compile(r"^test (.+?) \.\.\. FAILED", re.M)
RESULT = re.compile(r"^test result: ", re.M)
# A doc test is named by its line, which any edit above it moves.
LINE = re.compile(r"\(line \d+\)")


def crates(root):
    """{folder: crate name} from stack/test.sh, in its order."""
    block = re.search(r"^CRATES=\(\n(.*?)^\)", (root / "stack/test.sh").read_text(encoding="utf-8"), re.M | re.S)[1]
    return dict(re.findall(r'^\s*"([\w-]+):(\w+):', block, re.M))


def known(root):
    """The tests that rattle.sh says fail under Rattle, as `crate::path`."""
    block = re.search(r"^KNOWN_TEST_FAILS=\(\n(.*?)^\)", (root / "stack/rattle.sh").read_text(encoding="utf-8"), re.M | re.S)[1]
    return set(re.findall(r'^\s*"([^"|]+)\|', block, re.M))


def outcome(status, said, name):
    """The failed tests of one run, or None when the run did not get as far as its tests' results (it did not build, it
    refused the package, it ran out of time)."""
    if status == 0:
        return set()
    failed = {f"{name}::{LINE.sub('(line)', t)}" for t in FAILED.findall(said)}
    return failed if failed and RESULT.search(said) else None


def broken(head, base, allowed):
    """What the change broke, as text, or None. `base` is False for a crate that the base doesn't have."""
    if head is None:
        return None if base is None else "`cargo rattle test` did not get to the results of its tests"
    new = head - allowed - (base or set())
    # A crate that did not build in the base says nothing about its tests there.
    if base is None or not new:
        return None
    return "fails now: " + ", ".join(sorted(new))


def cargo_rattle(root, folder, package, run=subprocess.run):
    command = [sys.executable, "-B", str(root / "stack/cargo-rattle/cargo-rattle"), "test",
               "--manifest-path", str(root / "stack" / folder / "Rattle.json")]
    env = {**os.environ, "RATTLE_COMPILER": str(package)}
    try:
        done = run(command, env=env, cwd=root / "stack" / folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                   stderr=subprocess.STDOUT, timeout=LIMIT)
    except subprocess.TimeoutExpired:
        return 124, f"did not end in {LIMIT} s"
    return done.returncode, done.stdout.decode("utf-8", "replace")


# The formatter is no crate of stack/ and make-std.sh does not build it: the compiler compiles it with the steps of the
# bootstrap, into $1, linked as $1/cli.
FORMAT = """
source bootstrap/steps.sh
set -euo pipefail
compile "$2" "$1" tools/format/cli
link "$2" "$1" cli
"""


def formatter(root, package, run=subprocess.run):
    """Why the real formatter's tests did not pass, or None. A skip is a failure: here the formatter is there."""
    with tempfile.TemporaryDirectory(prefix="rattle-format-") as out:
        built = run(["bash", "-c", FORMAT, "bash", out, str(package / "rattle")], cwd=root / "rattle")
        if built.returncode or not (Path(out) / "cli").is_file():
            return "rattle_format did not build"
        shutil.copy2(Path(out) / "cli", package / "rattle_format")
    command = [sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests", "-p", "test_fmt.py", "-k", "RealFormatter", "-v"]
    done = run(command, cwd=root / "stack/cargo-rattle", env={**os.environ, "RATTLE_FORMAT_FOLDER": str(package)},
               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    said = done.stdout.decode("utf-8", "replace")
    print(said, flush=True)
    if done.returncode:
        return "the tests with the real rattle_format failed"
    if "skipped" in said or not re.search(r"^Ran [1-9]", said, re.M):
        return "the tests with the real rattle_format did not run"
    return None


def main(argv, root=Path("."), run=subprocess.run):
    if len(argv) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    root = Path(root).resolve()
    package, base, wanted = Path(argv[0]).resolve(), Path(argv[1]).resolve(), argv[2:]
    names = crates(root)
    unknown = [c for c in wanted if c not in names]
    if unknown or not names:
        print(f"stack_rattle: no crate {', '.join(unknown)} in stack/test.sh", file=sys.stderr)
        return 2
    print("== stack/rattle.sh", flush=True)
    script = run(["bash", str(root / "stack/rattle.sh"), str(package), *wanted], cwd=root).returncode
    print("== the real rattle_format", flush=True)
    why = formatter(root, package, run)
    allowed, problems = known(root), [f"rattle_format: {why}"] if why else []
    print("== cargo rattle test, crate by crate", flush=True)
    for folder in wanted or names:
        name = names[folder]
        status, said = cargo_rattle(root, folder, package, run)
        head = outcome(status, said, name)
        if head is not None and head <= allowed:
            print(f"ok    {folder}", flush=True)
            continue
        if not (base / "stack" / folder / "Rattle.json").is_file():
            before = set()  # a new crate has to pass
        else:
            before = outcome(*cargo_rattle(base, folder, package, run), name)
        why = broken(head, before, allowed)
        if why is None:
            print(f"as in the base, not passing: {folder}", flush=True)
            continue
        problems.append(f"{folder}: {why}")
        print(f"FAIL  {folder}: {why}\n{said[-4000:]}", flush=True)
    for problem in problems:
        print(f"stack_rattle: {problem}")
    if script:
        print(f"stack_rattle: stack/rattle.sh failed (status {script})")
    return 1 if problems or script else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
