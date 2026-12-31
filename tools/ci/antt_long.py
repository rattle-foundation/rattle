#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""AnTT's long tests, which its landing gate leaves out: one part of them, each test by itself.

    python3 -B tools/ci/antt_long.py PART      # PART is one of PARTS below

What is long is read when this runs, from the two lists of the gate: LANDING_SKIP in antt/devloop.sh (test programs) and
antt/tools/par-tests/landing-skip-tests.txt (single tests, marked #[ignore]). A test that is added there runs the next night.
A name that runs nothing is a failure: the test harness answers "ok" for a name that it does not know. A program with
`harness = false` prints no count, so it goes by its exit status.

One test at a time, because one alone takes up to 10 GiB and the runner has 16.
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ANTT = ROOT / "antt"
# This one takes about as long as each of the other parts (41 minutes in the measured run).
ALONE = ("antt", "incremental_oracle")
PARTS = ("incremental-oracle", "programs", "names-1", "names-2")


def landing_skip(text):
    """LANDING_SKIP of devloop.sh, as (package, test target), read as bash reads it. A word of another form stops the run."""
    lines = re.sub(r"(?m)(^|\s)#.*", "", text)   # a comment may hold a parenthesis
    found = re.search(r"^LANDING_SKIP=\(([^)]*)\)", lines, re.M)
    words = found.group(1).split() if found else []
    odd = [w for w in words if not re.fullmatch(r"[\w-]+:[\w-]+", w)]
    if odd or len(set(words)) != len(words):
        sys.exit(f"antt_long.py: LANDING_SKIP holds a word twice, or one that is not package:target: {odd or words}")
    return [tuple(w.split(":")) for w in words]


def lists(antt):
    """The programs, as (package, test target), and the single tests, as (cargo's words for their program, name)."""
    programs = landing_skip((antt / "devloop.sh").read_text(encoding="utf-8"))
    spec = importlib.util.spec_from_file_location("par_tests", antt / "tools/par-tests/par_tests.py")
    par_tests = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(par_tests)
    names = []
    for program, tests in par_tests.sections(antt / "tools/par-tests/landing-skip-tests.txt").items():
        package, target = program.split(":")
        words = ("--lib",) if target.endswith(" (unit tests)") else ("--test", target)
        names += [(("-p", package, *words), name) for name in tests]
    if ALONE not in programs or len(programs) < 2 or len(names) < 2:
        sys.exit(f"antt_long.py: the lists do not hold what the parts are cut from: {programs}, {len(names)} names")
    return programs, names


def work(part, programs, names):
    """What a part runs, as (cargo's words for the program, the name of one test or None for the whole program)."""
    if part == "incremental-oracle":
        chosen = [ALONE]
    elif part == "programs":
        chosen = [p for p in programs if p != ALONE]
    else:
        return names[PARTS.index(part) - PARTS.index("names-1")::2]
    return [(("-p", package, "--test", target), None) for package, target in chosen]


def build(words):
    """Builds one test program; its path, its package's folder, and whether it has the test harness."""
    made = subprocess.run(["cargo", "test", "--locked", "--no-run", "--message-format=json-render-diagnostics", *words],
                          cwd=ANTT, stdout=subprocess.PIPE, text=True)
    if made.returncode != 0:
        sys.exit(f"antt_long.py: {' '.join(words)} did not build: cargo's messages are above")
    found = [m for m in map(json.loads, made.stdout.splitlines()) if m.get("executable") and m.get("profile", {}).get("test")]
    if len(found) != 1:
        sys.exit(f"antt_long.py: {' '.join(words)} gave {len(found)} test programs, not one")
    manifest = Path(found[0]["manifest_path"])
    own = [t for t in tomllib.loads(manifest.read_text(encoding="utf-8")).get("test", []) if t["name"] == found[0]["target"]["name"]]
    return found[0]["executable"], str(manifest.parent), all(t.get("harness", True) for t in own)


def verdict(status, said, name, harness):
    """What is wrong with one run, or None. A single test must have run once, a program at least one test."""
    if status != 0:
        return f"ended with status {status}"
    if not harness:
        return None
    ran = sum(int(n) for n in re.findall(r"(?m)^test result: ok\. (\d+) passed;", said))
    if ran == 0 or name and ran != 1:
        return f"ran {ran} tests"
    return None


def tell(line):
    """Prints a line and adds it to the summary at once, so that a run that is stopped still shows how far it came."""
    print(line, flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as out:
            out.write(f"    {line}\n")


def main(argv):
    if len(argv) != 1 or argv[0] not in PARTS:
        sys.exit("usage: antt_long.py " + "|".join(PARTS))
    todo = work(argv[0], *lists(ANTT))
    start = time.monotonic()
    built = {words: build(words) for words in dict.fromkeys(words for words, _ in todo)}
    tell(f"{len(todo)} to run; the build took {time.monotonic() - start:.0f} s")
    bad = 0
    for words, name in todo:
        program, folder, harness = built[words]
        print(f"starts {name or words[-1]}", flush=True)
        start = time.monotonic()
        done = subprocess.run([program, *(["--ignored", "--exact", name] if name else [])], cwd=folder,
                              env={**os.environ, "CARGO_MANIFEST_DIR": folder}, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors="replace")
        wrong = verdict(done.returncode, done.stdout, name, harness)
        if wrong:
            bad += 1
            print(done.stdout, flush=True)
        # (a program may hold tests that are ignored for a reason of their own: they are counted here, not run)
        ignored = 0 if name else sum(map(int, re.findall(r"(?m)^test result: .*?(\d+) ignored;", done.stdout)))
        note = (": " + wrong if wrong else "") + (f" ({ignored} ignored)" if ignored else "")
        tell(f"{'FAILED' if wrong else 'ok':6} {time.monotonic() - start:6.0f} s  {name or words[-1]}{note}")
    tell(f"{len(todo) - bad} of {len(todo)} passed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
