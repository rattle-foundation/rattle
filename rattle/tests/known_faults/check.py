#!/usr/bin/env python3
# Copyright 2026 The TwinRattle authors
# SPDX-License-Identifier: Apache-2.0

"""Asks the compiler about faults of its front end that its documents list or listed, one small program for each.

    check.py --rattle RATTLE --std FOLDER [--jobs N] [--only NUMBER]... [--rustc] [--update]

FOLDER is what `bootstrap/release/make-std.sh` fills. No Bazel and no network. `answers.json` has, for each program,
how it ends when `rustc` builds its twin, and today's answer of ours:

    differs   it ends otherwise than in Rust, or `rustc` refuses it and ours doesn't: the documented fault
    refused   ours refuses it, and `rustc` doesn't: an error in place of the fault, or for 008 the fault itself
    as rustc  both do the same

`ours` is how it ends with our compiler, or the first error of a refusal. This fails if either is another one than in
the file. It also fails if a compiler gives no answer: if it runs out of time or breaks down, or if it can't even build
an empty program. If a fault is back, that is a bug. If one is gone, write the new answer into the file (`--update`
does), and take the fault's line out of `docs/THREAT_MODEL_DETAILS.md`.

It builds with `--unproved`, so it says nothing of what is proved. Some of the programs have undefined behavior on
purpose, so run it in a sandbox. `--rustc` builds the twins too, and checks what the file says of them.
"""

import argparse
import concurrent.futures
import hashlib
import json
import os
import signal
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
LIBRARIES = "core os access heap global alloc std".split()
BUILD_LIMIT, RUN_LIMIT = 600, 60


def run(command, limit, folder):
    """The status, the output and the first error, or None for the status if the time ran out."""
    try:
        done = subprocess.run(command, cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, timeout=limit)
    except subprocess.TimeoutExpired:
        return None, b"", "the time ran out"
    lines = done.stderr.decode("utf-8", "replace").splitlines()
    return done.returncode, done.stdout, next((line for line in lines if line.startswith("error")), "")


def verdict(status, error):
    """"built", "refused", or "broken" with the reason. Both compilers refuse a program with status 1 and an error."""
    if status == 0:
        return "built"
    if status == 1 and error and "compiler bug" not in error:
        return "refused"
    return "broken: status %s, %s" % (status, error or "no error")


def ending(program, folder):
    """How a program ends. A panic is the signal SIGILL here, and the status 101 in Rust."""
    status, output, _ = run([program], RUN_LIMIT, folder)
    if status is None:
        return "hangs"
    if status in (-signal.SIGILL, 101):
        return "panics"
    how = "signal %d" % -status if status < 0 else "status %d" % status
    return how + (", output " + hashlib.sha256(output).hexdigest()[:16] if output else "")


def file_of(number, *names):
    return next((path for name in names for path in [os.path.join(HERE, number, name)] if os.path.isfile(path)), None)


def with_rattle(rattle, std, source, dep, edition, folder):
    """How the program ends, or what `verdict` says, and the first error."""
    below = ",".join(LIBRARIES)
    crates = [",".join(["%s=%s" % (name, os.path.join(std, name + ".rti"))] + LIBRARIES[:at])
              for at, name in enumerate(LIBRARIES)]
    if dep:
        crates.append("dep=%s,%s" % (dep, below))
    crates.append("fault=%s,%s%s" % (source, "dep," if dep else "", below))
    options = ["--edition", "fault/" + edition] if edition else []
    program = os.path.join(folder, "ours")
    status, _, error = run([rattle, "build", "--unproved", "--crate-name", "fault", "--output", program,
                            "--library-crates", below] + options + crates, BUILD_LIMIT, folder)
    said = verdict(status, error)
    return (ending(program, folder), "") if said == "built" else (said, error)


def with_rustc(source, dep, edition, folder):
    options = ["rustc", "-O", "--edition"]
    extern = []
    if dep:
        library = os.path.join(folder, "libdep.rlib")
        status, _, error = run(options + ["2024", "--crate-type", "lib", "--crate-name", "dep", "-o", library, dep],
                               BUILD_LIMIT, folder)
        if status != 0:
            return "broken: dep.rs: status %s, %s" % (status, error or "no error")
        extern = ["--extern", "dep=" + library]
    program = os.path.join(folder, "twin")
    status, _, error = run(options + [edition or "2024", *extern, "-C", "overflow-checks=on", "--crate-name", "twin",
                                      "-o", program, source], BUILD_LIMIT, folder)
    said = verdict(status, error)
    return ending(program, folder) if said == "built" else said


def answer(ours, rustc):
    if ours == rustc:
        return "as rustc"
    return "refused" if ours == "refused" else "differs"


def ask(rattle, std, item, also_rustc):
    number, edition = item["program"], item.get("edition")
    dep = file_of(number, "dep.rs")
    with tempfile.TemporaryDirectory() as folder:
        ours, error = with_rattle(rattle, std, file_of(number, "main.rt", "main.rs"), dep, edition, folder)
        rustc = with_rustc(file_of(number, "twin.rs"), dep, edition, folder) if also_rustc else item["rustc"]
    return dict(item, rustc=rustc, today=answer(ours, rustc), ours=error or ours), ours, error


def no_answers(rattle, std, also_rustc):
    """Why no answer would count: a compiler that can't build an empty program refuses all the others too."""
    with tempfile.TemporaryDirectory() as folder:
        source = os.path.join(folder, "empty.rs")
        with open(source, "w", encoding="utf-8") as opened:
            opened.write("fn main() {}\n")
        ours, error = with_rattle(rattle, std, source, None, None, folder)
        if ours != "status 0":
            return "Our compiler doesn't build an empty program: %s %s" % (ours, error)
        rustc = with_rustc(source, None, None, folder) if also_rustc else "status 0"
        return "" if rustc == "status 0" else "rustc doesn't build an empty program: " + rustc


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rattle", required=True)
    parser.add_argument("--std", required=True)
    parser.add_argument("--jobs", type=int, default=os.cpu_count())
    parser.add_argument("--only", action="append")
    parser.add_argument("--rustc", action="store_true")
    parser.add_argument("--update", action="store_true")
    options = parser.parse_args()
    file = os.path.join(HERE, "answers.json")
    with open(file, encoding="utf-8") as opened:
        items = json.load(opened)
    rattle, std = os.path.abspath(options.rattle), os.path.abspath(options.std)
    chosen = [item for item in items if not options.only or item["program"] in options.only]
    if not chosen:
        sys.exit("no such program")
    why = no_answers(rattle, std, options.rustc)
    if why:
        sys.exit(why)
    with concurrent.futures.ThreadPoolExecutor(options.jobs) as pool:
        asked = list(pool.map(lambda item: ask(rattle, std, item, options.rustc), chosen))
    broken = ["%s, %s: %s" % (new["program"], who, said) for new, ours, _ in asked
              for who, said in (("our compiler", ours), ("rustc", new["rustc"])) if said.startswith("broken")]
    if broken:
        sys.exit("No answer that counts.\n" + "\n".join(broken))
    wrong = 0
    for old, (new, ours, error) in zip(chosen, asked):
        if new["rustc"] != old["rustc"]:
            wrong += 1
            print("%s: rustc says %s, and the file %s" % (old["program"], new["rustc"], old["rustc"]))
        if new["today"] != old["today"]:
            wrong += 1
            print("%s: %s, and the file says %s. It ends with %s here, and with %s in Rust.%s\n    %s" % (
                old["program"], new["today"], old["today"], ours, old["rustc"], " " + error if error else "", old["documented"]))
        elif new["ours"] != old["ours"]:
            wrong += 1
            print("%s: still \"%s\", but it ends otherwise.\n    now:      %s\n    the file: %s" % (
                old["program"], new["today"], new["ours"], old["ours"]))
    counts = ["%d %s" % (sum(new["today"] == word for new, _, _ in asked), word) for word in ("differs", "refused", "as rustc")]
    print("%d programs: %s. %s" % (len(asked), ", ".join(counts), "%d changed." % wrong if wrong else "All as in answers.json."))
    if options.update:
        by_number = {new["program"]: new for new, _, _ in asked}
        with open(file, "w", encoding="utf-8", newline="\n") as opened:
            json.dump([by_number.get(item["program"], item) for item in items], opened, indent=1, ensure_ascii=False)
            opened.write("\n")
        return 0
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
