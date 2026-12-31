#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Plants faults and requires that compatibility.py notices each one.

    controls.py --package FOLDER --sources REPOSITORY

The faults stand for what a newer package could do to a program: refuse it, stop proving it, drop or
weaken a clause on the way to the theorem, prove a false claim, or compile another program. Each is
planted by a stand-in for cargo-rattle around the real one, or in a copy of the records, and first
the unchanged set must pass.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHECK = HERE / "compatibility.py"

STAND_IN = '''#!/usr/bin/env python3
import os, pathlib, subprocess, sys
REAL = pathlib.Path(%(real)r)
HERE = str(pathlib.Path(__file__).resolve().parent)
args = [str(REAL) if a == HERE else a for a in sys.argv[1:]]
verb, plant = args[0], os.environ.get("PLANT", "")
os.environ["RATTLE_COMPILER"] = str(REAL)

def real():
    return subprocess.run([sys.executable, str(REAL / "cargo-rattle")] + args).returncode

def edit(old, new):
    for path in pathlib.Path("src").rglob("*.rt"):
        text = path.read_text(encoding="utf-8")
        if old in text:
            path.write_text(text.replace(old, new), encoding="utf-8")
            return path, text
    sys.exit("control: the text to change is not there: " + old)

if plant == "refused" and verb == "build":
    print("error: this release refuses the program", file=sys.stderr)
    sys.exit(101)
if plant == "not-proved" and verb == "prove":
    print("error: goal left open", file=sys.stderr)
    sys.exit(101)
if plant == "only-built" and verb == "prove":
    args[0] = "build"
    sys.exit(real())
if plant == "proves-anything" and verb == "prove":
    real()
    print("      Proved `contracts` (0 steps)")
    sys.exit(0)
if plant.startswith("translate:") and verb == "prove":
    old, new = plant[len("translate:"):].split(" => ")
    path, text = edit(old, new)
    code = real()
    path.write_text(text, encoding="utf-8")
    sys.exit(code)
if plant == "other-program" and verb == "build":
    code = real()
    for binary in pathlib.Path("target/debug").iterdir():
        if binary.is_file() and os.access(binary, os.X_OK):
            binary.write_text("#!/bin/sh\\necho another program\\nexit 3\\n")
    sys.exit(code)
if plant.startswith("source:") and verb in ("build", "prove"):
    old, new = plant[len("source:"):].split(" => ")
    path, text = edit(old, new)
    code = real()
    path.write_text(text, encoding="utf-8")
    sys.exit(code)
if plant == "test-fails" and verb == "test":
    edit("a.saturating_add(b)", "a.wrapping_add(b)")
sys.exit(real())
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--sources", required=True, type=Path)
    args = parser.parse_args()
    real, sources = args.package.resolve(), args.sources.resolve()
    scratch = Path(tempfile.mkdtemp())
    shadow = scratch / "package"
    shadow.mkdir()
    for item in real.iterdir():
        if item.name != "cargo-rattle":
            (shadow / item.name).symlink_to(item)
    (shadow / "cargo-rattle").write_text(STAND_IN % {"real": str(real)}, encoding="utf-8")

    def check(corpus, only, plant=""):
        command = [sys.executable, str(CHECK), "--package", str(shadow), "--sources", str(sources), "--corpus", str(corpus)]
        for name in only:
            command += ["--only", name]
        done = subprocess.run(command, env=dict(os.environ, PLANT=plant), capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr

    def copy(name):
        corpus = scratch / name
        shutil.copytree(HERE, corpus, ignore=shutil.ignore_patterns("__pycache__"))
        return corpus

    def manifest(corpus, change):
        path = corpus / "programs.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["programs"] = change(data["programs"])
        path.write_text(json.dumps(data), encoding="utf-8")

    used = ["contracts", "escrow", "model", "tests"]
    plain = copy("plain")
    code, out = check(plain, used)
    if code != 0:
        print(out)
        print("FAIL the unchanged programs don't pass, so no control says anything")
        return 1
    print("ok   the unchanged programs pass")

    controls = []

    def control(what, needle, only, plant="", corpus=None, status=1):
        controls.append((what, needle, only, plant, corpus or plain, status))

    control("a program no longer builds", "build:", ["contracts"], "refused")
    control("a program is no longer proved", "NO LONGER PROVED", ["contracts"], "not-proved")
    control("a proved program is now only built", "NO LONGER PROVED, it still builds", ["contracts"], "only-built")
    control("an ensures got weaker on the way to the theorem", "STATEMENTS changed", ["contracts"],
            "translate:result.0 + result.1 ≡ n => result.0 + result.1 ≤ n")
    control("an ensures was dropped on the way to the theorem", "STATEMENTS changed", ["contracts"],
            "translate:    ensures same { result.0 ≡ result.1 }\\n => ")
    control("a requires got stronger on the way to the theorem", "STATEMENTS changed", ["contracts"],
            "translate:requires even { n % 2 ≡ 0 } => requires even { n % 4 ≡ 0 }")
    control("a type invariant got weaker", "STATEMENTS changed", ["model"],
            "translate:ghost within: { value ≤ limit }, => ghost within: { value ≤ limit + 1 },")
    control("a wrong claim is proved", "PROVED a wrong variant", ["contracts"], "proves-anything")
    control("the program does something else", "run:", ["contracts"], "other-program")
    control("another output that the proof and the tests allow", "2 above 100", ["escrow"],
            "source:count += 1; => count += 0;")
    control("a test fails", "test:", ["tests"], "test-fails")

    edited = copy("edited")
    source = edited / "programs" / "contracts" / "src" / "main.rt"
    source.write_text(source.read_text(encoding="utf-8") + "// edited\\n", encoding="utf-8")
    control("a program was edited and not recorded again", "source:", ["contracts"], corpus=edited)

    dropped = copy("dropped")
    manifest(dropped, lambda programs: [p for p in programs if p["name"] != "model"])
    control("a program was taken out and its record stayed", "a record with no program", ["contracts"], corpus=dropped)

    bare = copy("bare")
    (bare / "expected" / "contracts.json").unlink()
    control("a program has no record", "no record", ["contracts"], corpus=bare)

    empty = copy("empty")
    manifest(empty, lambda programs: [])
    control("the list of programs is empty", "empty", [], corpus=empty, status=2)

    failed = 0
    for what, needle, only, plant, corpus, status in controls:
        code, out = check(corpus, only, plant)
        noticed = code == status and needle in out
        failed += not noticed
        print("%-4s %s" % ("ok" if noticed else "FAIL", what))
        if not noticed:
            print("     wanted exit %d and %r, got exit %d:\\n%s" % (status, needle, code, out[-1500:]))
    shutil.rmtree(scratch, ignore_errors=True)
    print("%d controls, %d not noticed" % (len(controls), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
