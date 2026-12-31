#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Build random programs with rustc and with Rattle, run both, and report where they differ.

    python3 tools/fuzz/run.py --rattle PACKAGE/build.sh                    on Linux
    python tools\\fuzz\\run.py --rattle %USERPROFILE%\\.rattle\\current\\build.cmd   on Windows
    ... --start 100 --seeds 50 --o3-every 10 --baseline-every 5 --whole-program-every 20 --out fuzz-out

One build at a time. A program that differs, that Rattle refuses, or that crashes the compiler is kept in OUT/seed-N/.
Exit status: 0 no difference, 1 a difference or a compiler crash, 2 the run cannot be trusted (rustc refused a generated
program, a build took too long, or nothing was compared).
"""
import argparse
import collections
import os
import re
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate  # noqa: E402
import mir  # noqa: E402

EXE = ".exe" if os.name == "nt" else ""
DIALECT = "#![dialect(Rust)]\n"
RUSTC_FLAGS = ["--edition", "2021", "-C", "overflow-checks=on", "-A", "warnings", "-A", "arithmetic_overflow",
               "-A", "unconditional_panic"]
# How a panic ends a Rattle program: rattle/docs/REFERENCE.md, "A panic aborts". rustc's ends with 101.
RATTLE_PANIC = (0xC000001D,) if os.name == "nt" else (-4, 132)

Result = collections.namedtuple("Result", "status out err")
# The levels of a build, with what each adds to the command: a plain build is a dev build (specialized generics, inlining and
# registers); --baseline is the baseline generator alone; -O3 runs every pass, and with --whole-program all crates as one.
LEVELS = {"default": [], "--baseline": ["--baseline"], "-O3": ["-O3"], "-O3 --whole-program": ["-O3", "--whole-program"]}
NO_PLACE = "(the panic report has no place)"
# Rattle's panic in a signed 128-bit division does not tell a zero divisor from an overflow, and says both.
MERGED = {"attempt to divide by zero, or with overflow": ("attempt to divide by zero", "attempt to divide with overflow"),
          "attempt to calculate the remainder with a divisor of zero, or with overflow": (
              "attempt to calculate the remainder with a divisor of zero", "attempt to calculate the remainder with overflow")}
# Rattle's message for a range that is out of bounds is shorter than rustc's, and says so (rattle/docs/language/slices-and-vectors.md,
# strings.md): a panic with one of rustc's longer messages and this one at the same line is the same panic. The texts of rustc 1.100.0
# and 1.100.1, for the forms of the group `exits`: "range start index 4 out of range for slice of length 3", "slice index starts at 3 but
# ends at 2", "range end index 5 out of range for slice of length 3", "end byte index 2 is not a char boundary; it is inside 'é' (bytes
# 1..3 of string)", "start byte index 2 is not a char boundary; ...", "end byte index 20 is out of bounds for string of length 6",
# "start byte index 20 is out of bounds for string of length 6", "byte range starts at 4 but ends at 2". Older rustc: "byte index N is
# not a char boundary", "begin <= end (4 <= 2) when slicing `...`".
SHORTER = {"range out of bounds, or not on a char boundary": re.compile(
    r"slice index starts at \d+ but ends at \d+|range (start|end) index \d+ out of range for slice of length \d+|"
    r"(start|end) byte index \d+ is (not a char boundary|out of bounds)|byte index \d+ is (not a char boundary|out of bounds)|"
    r"byte range starts at \d+ but ends at \d+|begin <= end")}


def limited(command, cwd, seconds):
    """Run a command; on a timeout kill it with its children and return status None."""
    group = {} if os.name == "nt" else {"start_new_session": True}
    with subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **group) as process:
        try:
            out, err = process.communicate(timeout=seconds)
            return Result(process.returncode, out, err)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, check=False)
            else:
                os.killpg(process.pid, signal.SIGKILL)
            out, err = process.communicate()
            return Result(None, out, err)


def panic_of(err):
    """(line, message) of a panic's report, or None. The column is left out: the two compilers may count it differently.
    Rattle's report of a panic in 128-bit arithmetic has no place (`panicked: MESSAGE`): its line is None."""
    text = err.decode("utf-8", "replace")
    found = re.search(r"panicked at [^\n]*?:(\d+):\d+:\r?\n(.*?)(?:\r?\n(?:note: |stack backtrace:)|\Z)", text, re.S)
    if found:
        return int(found.group(1)), found.group(2).strip()
    found = re.search(r"^panicked: (.*?)\r?$", text, re.M)
    return (None, found.group(1).strip()) if found else None


def difference(reference, got, panic_statuses=RATTLE_PANIC):
    """What differs between rustc's run and Rattle's, beyond what is documented; None if nothing does."""
    if got.status is None:
        return "Rattle's program did not end in time"
    panicked = reference.status == 101 and panic_of(reference.err) is not None
    if panicked:
        if got.status not in panic_statuses:
            return f"exit status: rustc's program panicked, Rattle's ended with {got.status}"
        theirs, ours = panic_of(reference.err), panic_of(got.err)
        if ours is None or (ours[1] != theirs[1] and theirs[1] not in MERGED.get(ours[1], ())
                            and not (ours[1] in SHORTER and SHORTER[ours[1]].match(theirs[1]))) or (
                ours[0] is not None and ours[0] != theirs[0]):
            return f"panic: rustc's {theirs}, Rattle's {ours}"
    elif got.status != reference.status:
        return f"exit status: rustc's {reference.status}, Rattle's {got.status}"
    if got.out != reference.out:
        ours, theirs = got.out.splitlines(), reference.out.splitlines()
        if ours == theirs:
            # Only the line endings differ, so no line does: name the byte instead of a line past the last one.
            at = next((i for i, (a, b) in enumerate(zip(reference.out, got.out)) if a != b),
                      min(len(reference.out), len(got.out)))
            near = slice(max(0, at - 8), at + 8)
            return (f"output: the same lines, but the line endings differ at byte {at + 1}: "
                    f"rustc's {reference.out[near]!r}, Rattle's {got.out[near]!r}")
        line = next((i for i, (a, b) in enumerate(zip(ours, theirs)) if a != b), min(len(ours), len(theirs)))
        return (f"output, first at line {line + 1}: rustc's {theirs[line] if line < len(theirs) else '(ended)'!r}, "
                f"Rattle's {ours[line] if line < len(ours) else '(ended)'!r}")
    return None


def refusal(built):
    """True for a compiler that says no; False for one that fails in another way."""
    text = built.out + built.err
    return built.status == 1 and b"error" in text and b"panicked at" not in text and b"internal compiler error" not in text


def first_error(built):
    lines = (built.err + b"\n" + built.out).decode("utf-8", "replace").splitlines()
    return next((line.strip() for line in lines if line.startswith("error")), f"status {built.status}")


def keep(out, seed, source, notes):
    folder = out / f"seed-{seed}"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "p.rs").write_text("\n" + source, encoding="utf-8", newline="\n")
    (folder / "p.rt").write_text(DIALECT + source, encoding="utf-8", newline="\n")
    (folder / "report.txt").write_text("\n".join(notes) + "\n", encoding="utf-8")


def compare(reference, got, panic_statuses=RATTLE_PANIC):
    found = difference(reference, got, panic_statuses)
    if found:
        return "differs", found
    panic = panic_of(got.err) if reference.status == 101 else None
    return "same", NO_PLACE if panic and panic[0] is None else ""


def interpret(work, options, reference, notes):
    """The CLI status belongs to the tool. The first line of its outcome file belongs to the program."""
    built = limited(mir.command(options.rattle, "p", "p.rt", "p.rtm"), work, options.build_timeout)
    if built.status is None:
        return "slow", "MIR generation timed out"
    if built.status != 0 or not Path(work, "p.rtm").is_file():
        notes.append((built.out + built.err).decode("utf-8", "replace"))
        return "refused" if refusal(built) else "crashed", first_error(built)
    command = [str(mir.compiler(options.rattle)), "interpret", "--crate-name", "p", "--output", "outcome"]
    got = limited(command + [str(options.std_mir / f"{name}.rtm") for name in mir.LIBRARIES] + ["p.rtm"], work, options.run_timeout)
    if got.status is None:
        return "slow", "interpreter timed out"
    notes.append("--- interpret\n" + (got.out + got.err).decode("utf-8", "replace"))
    path = Path(work, "outcome")
    outcome = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    notes.append(outcome)
    first = outcome.partition("\n")[0]
    if got.status != 0:
        # Preview 4 writes the outcome, then exits 1 and appends its own line to the program's stderr.
        # Never accept a failed command on the strength of an outcome file alone.
        trailer = f"error: the program was stopped, since it {first}\n".encode()
        if (got.status != 1 or first not in ("aborted: UserAbort", "ran out of steps", "needs a system call that the interpreter doesn't have")
                or not got.err.endswith(trailer)):
            return "crashed", first_error(got)
        got = got._replace(err=got.err.removesuffix(trailer))
    status = re.fullmatch(r"(?:returned|exited with status) ([0-9]{1,3})", first)
    if status and int(status[1]) <= 255:
        got = got._replace(status=int(status[1]))
    elif first == "aborted: UserAbort":
        got = got._replace(status=RATTLE_PANIC[0])
    elif first == "ran out of steps":
        return "slow", first
    elif first == "needs a system call that the interpreter doesn't have":
        return "refused", first
    else:
        return "crashed", first or "missing interpreter outcome"
    # An explicit exit (even 132 on Linux) is distinct from UserAbort.
    kind, detail = compare(reference, got, () if status else RATTLE_PANIC)
    if kind == "differs":
        notes.append(f"--- rustc: status {reference.status}\n" + (reference.out + reference.err).decode("utf-8", "replace"))
    return kind, detail


def run_seed(seed, options, levels):
    """[(kind, level, detail)] for one seed. `kind`: same, differs, crashed, refused, slow, or generator."""
    source = generate.generate(seed, options.features)
    results, notes = [], [f"seed {seed}"]
    with tempfile.TemporaryDirectory(prefix="rattle-fuzz-", ignore_cleanup_errors=True) as work:
        # Relative names: build.cmd refuses a path with a comma, and a panic's report names the file.
        # The empty first line of p.rs gives both files the same line numbers.
        Path(work, "p.rs").write_text("\n" + source, encoding="utf-8", newline="\n")
        Path(work, "p.rt").write_text(DIALECT + source, encoding="utf-8", newline="\n")
        built = limited([options.rustc, *RUSTC_FLAGS, "p.rs", "-o", "reference" + EXE], work, options.build_timeout)
        reference = None
        if built.status == 0:
            reference = limited([str(Path(work, "reference" + EXE))], work, options.run_timeout)
        if built.status is None or (reference is not None and reference.status is None):
            detail = "rustc timed out" if reference is None else "reference program timed out"
            keep(options.out, seed, source, notes + [detail])
            return [("slow", "rustc", detail)], False
        if reference is None or not 0 <= reference.status < 128:
            detail = built.err if reference is None else f"status {reference.status}".encode()
            keep(options.out, seed, source, notes + ["rustc's side failed:", detail.decode("utf-8", "replace")])
            return [("generator", "rustc", first_error(built))], False
        for level in levels:
            program = f"rattle{''.join(c for c in level if c.isalnum())}{EXE}"
            command = [str(options.rattle), "p.rt", program] + LEVELS[level]
            built = limited(command, work, options.build_timeout)
            if built.status is None:
                results.append(("slow", level, "the build did not end in time"))
            elif built.status != 0 or not Path(work, program).exists():
                kind = "refused" if refusal(built) else "crashed"
                results.append((kind, level, first_error(built)))
                notes.append((built.out + built.err).decode("utf-8", "replace"))
            else:
                got = limited([str(Path(work, program))], work, options.run_timeout)
                kind, detail = compare(reference, got)
                results.append((kind, level, detail))
                if kind == "differs":
                    for who, ran in (("rustc", reference), ("rattle " + level, got)):
                        notes.append(f"--- {who}: status {ran.status}\n" + (ran.out + ran.err).decode("utf-8", "replace"))
        if options.interp_every and (seed - options.start + options.interp_offset) % options.interp_every == 0:
            kind, detail = interpret(work, options, reference, notes)
            results.append((kind, "interp", detail))
    if any(kind != "same" for kind, _, _ in results):
        keep(options.out, seed, source, [f"{kind} {level}: {detail}" for kind, level, detail in results] + notes)
    return results, reference.status == 101


def check_package(parser, options, interp_flag):
    """Resolve paths before running in a temporary folder. Only interpretation needs the library MIR."""
    if not options.rattle.is_file():
        parser.error(f"--rattle: no file {options.rattle}")
    options.rattle = options.rattle.resolve()
    if interp_flag:
        std = mir.standard_library(options.rattle)
        options.std_mir = options.std_mir.resolve() if options.std_mir else std
        needed = [mir.compiler(options.rattle)] + [options.std_mir / f"{name}.rtm" for name in mir.LIBRARIES]
        needed += [std / f"{name}.{ext}" for name in ("core", "std") for ext in ("rti", "rtc")]
        for path in needed:
            if not path.is_file():
                parser.error(f"{interp_flag}: missing {path} (see mir.py and --std-mir)")


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rattle", required=True, type=Path, help="the build script of a Rattle package: build.sh or build.cmd")
    parser.add_argument("--rustc", default="rustc")
    parser.add_argument("--start", type=int, default=0, help="the first seed (default 0)")
    parser.add_argument("--seeds", type=int, default=50, help="how many seeds (default 50)")
    parser.add_argument("--o3-every", type=int, default=0, metavar="N", help="also build every Nth seed with -O3 (default: none)")
    parser.add_argument("--baseline-every", type=int, default=0, metavar="N", help="also build every Nth seed with --baseline (default: none)")
    parser.add_argument("--whole-program-every", type=int, default=0, metavar="N",
                        help="also build every Nth seed with -O3 --whole-program (default: none)")
    parser.add_argument("--interp-every", type=int, default=0, metavar="N", help="also interpret every Nth seed (default: none)")
    parser.add_argument("--std-mir", type=Path, help="library .rtm files made by mir.py (default: package std folder)")
    parser.add_argument("--interp-offset", type=int, default=0, help="seeds already run by night.py before this chunk")
    parser.add_argument("--features", metavar="LIST", help="only these groups of constructs, as in FEATURES of generate.py, "
                        "separated by commas; `none` for the plain programs (default: every group, taken by chance)")
    parser.add_argument("--out", type=Path, default=Path("fuzz-out"), help="where programs are kept (default fuzz-out)")
    parser.add_argument("--build-timeout", type=float, default=900, metavar="SECONDS")
    parser.add_argument("--run-timeout", type=float, default=30, metavar="SECONDS")
    options = parser.parse_args(argv)
    if options.interp_every < 0:
        parser.error("--interp-every must be nonnegative")
    check_package(parser, options, "--interp-every" if options.interp_every else None)
    if options.features is not None:
        options.features = [name for name in options.features.split(",") if name and name != "none"]
        unknown = sorted(set(options.features) - set(generate.FEATURES))
        if unknown:
            parser.error(f"--features: unknown {', '.join(unknown)}; the groups are {', '.join(generate.FEATURES)}")
    return options


def report(count, errors, out):
    """The final table and exit status. night.py checks both against the individual seeds."""
    total, lines = collections.Counter(), []
    for (kind, level), n in sorted(count.items()):
        total[kind] += n
        lines.append(f"  {level:8} {kind:9} {n}")
    for message, n in errors.most_common():
        lines.append(f"  refused {n} times: {message}")
    if total["differs"] or total["crashed"]:
        lines.append(f"kept in {out}")
        status = 1
    else:
        status = 2 if total["generator"] or total["slow"] or not total["same"] else 0
    return "\n".join(lines), status


def main(argv=None):
    options = parse(argv)
    count, errors, panics = collections.Counter(), collections.Counter(), 0
    for seed in range(options.start, options.start + options.seeds):
        due = lambda every: every > 0 and (seed - options.start) % every == 0
        levels = ["default"] + [level for level, every in (("--baseline", options.baseline_every), ("-O3", options.o3_every),
                                                          ("-O3 --whole-program", options.whole_program_every)) if due(every)]
        results, panicked = run_seed(seed, options, levels)
        panics += panicked
        fields = []
        for kind, level, detail in results:
            # A diagnostic or the program's output must not introduce another level or seed.
            detail = detail.rstrip().replace("; ", r"\x3b ").replace("\r", r"\r").replace("\n", r"\n")
            fields.append(f"{level} {kind} {detail}".rstrip())
            count[kind, level] += 1
            if kind == "refused":
                errors[detail] += 1
        print(f"seed {seed}: " + "; ".join(fields), flush=True)
    print(f"\nseeds {options.start}..{options.start + options.seeds - 1}; {panics} of the programs panic under rustc")
    table, status = report(count, errors, options.out)
    if table:
        print(table)
    return status


if __name__ == "__main__":
    sys.exit(main())
