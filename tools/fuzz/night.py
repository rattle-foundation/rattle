#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""One night of random programs for a few minutes, with a new seed, and what to keep when something differs.

    python3 tools/fuzz/night.py --rattle PACKAGE/build.sh [--minutes 12] [--date YYYY-MM-DD | --first-seed N] --out DIR

It prints the first seed at once, so that anybody can repeat the night. Every seed gets a plain build, every second seed
gets `-O3`, every fourth gets `-O3 --whole-program`. Optionally interpret every Nth seed. Compare each with rustc.
DIR keeps the sources and report for each difference. The first three seeds with differences go to reduce.py.
DIR/summary.md says what the night did.
Exit status: 0 nothing differed, 1 a difference or a crash, 2 the night cannot be trusted (incomplete results, a chunk without a
compiled comparison, no requested interpreter comparison, or a timeout building, interpreting or running the reference).
DIR stays on the machine.
"""
import argparse
import collections
import datetime
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import run  # noqa: E402

BASE = 10 ** 11        # far above every seed that free_night.py gives to its shards
DAY = 10 ** 6
CHUNK = 8
O3_EVERY, WHOLE_EVERY = 2, 4  # both divide CHUNK


def first_seed(date):
    return BASE + (date - datetime.date(2026, 1, 1)).days * DAY


def read_chunk(stdout, first, offset, interp_every, found):
    """Read exactly the scheduled outcomes, or None. Never search diagnostic text for a level or a count."""
    progress, _, footer = stdout.partition("\n\n")
    lines = progress.split("\n")
    if len(lines) != CHUNK:
        return None
    count, errors, differing = collections.Counter(), collections.Counter(), []
    for i, line in enumerate(lines):
        seed = first + i
        prefix = f"seed {seed}: "
        if not line.startswith(prefix):
            return None
        fields = line[len(prefix):].split("; ")
        if len(fields) == 1 and (failure := re.fullmatch(r"rustc (generator|slow)(?: .*)?", fields[0])):
            count[failure[1], "rustc"] += 1
            continue  # rustc failed before any of this seed's builds or interpretation
        levels = ["default"]
        if i % O3_EVERY == 0:
            levels.append("-O3")
        if i % WHOLE_EVERY == 0:
            levels.append("-O3 --whole-program")
        if interp_every and (offset + i) % interp_every == 0:
            levels.append("interp")
        if len(fields) != len(levels):
            return None
        bad = []
        for level, field in zip(levels, fields):
            if not field.startswith(level + " "):
                return None
            kind, _, detail = field[len(level) + 1:].partition(" ")
            if kind not in ("same", "differs", "crashed", "refused", "slow"):
                return None
            count[kind, level] += 1
            if kind == "refused":
                errors[detail] += 1
            if kind in ("differs", "crashed"):
                bad.append((seed, level, kind))
        if bad:
            # Keep one level per seed. A crash at another level must not hide a difference.
            differing.append(next((item for item in bad if item[2] == "differs"), bad[0]))

    heading, _, table = footer.partition("\n")
    match = re.fullmatch(rf"seeds {first}\.\.{first + CHUNK - 1}; ([0-9]+) of the programs panic under rustc", heading)
    references = CHUNK - count["generator", "rustc"] - count["slow", "rustc"]
    if not match or match[1] not in map(str, range(references + 1)):
        return None
    expected, status = run.report(count, errors, found)
    if table != expected + "\n":
        return None
    return count, differing, status


def compiled(count):
    return sum(n for (kind, level), n in count.items() if level != "interp" and kind in ("same", "differs"))


def powershell(command):
    """PowerShell literal strings. cmd.exe can expand %names% even between double quotes."""
    def quote(word):
        return "'" + re.sub(r"['‘’‚‛]", r"\g<0>\g<0>", word) + "'"
    return "& " + " ".join(map(quote, command))


def main(argv=None, runner=subprocess.run, clock=time.monotonic):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rattle", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--minutes", type=float, default=12)
    parser.add_argument("--reduce-minutes", type=float, default=6, help="for each program that differs (default 6)")
    parser.add_argument("--date")
    parser.add_argument("--first-seed", type=int)
    parser.add_argument("--build-timeout", type=float, default=240)
    parser.add_argument("--run-timeout", type=float, default=30)
    parser.add_argument("--interp-every", type=int, default=0, metavar="N", help="also interpret every Nth seed")
    parser.add_argument("--std-mir", type=Path, help="library .rtm files made by mir.py")
    options = parser.parse_args(argv)
    if options.interp_every < 0:
        parser.error("--interp-every must be nonnegative")

    show = powershell if sys.platform == "win32" else shlex.join
    shell = " in PowerShell" if sys.platform == "win32" else ""
    common = ["--rattle", str(options.rattle), "--build-timeout", str(options.build_timeout), "--run-timeout", str(options.run_timeout)]
    library = ["--std-mir", str(options.std_mir)] if options.std_mir else []
    levels = ["--o3-every", str(O3_EVERY), "--whole-program-every", str(WHOLE_EVERY)]
    if options.interp_every:
        levels += ["--interp-every", str(options.interp_every), *library]

    date = datetime.date.fromisoformat(options.date) if options.date else datetime.datetime.now(datetime.timezone.utc).date()
    start = options.first_seed if options.first_seed is not None else first_seed(date)
    if start < 0:
        parser.error("--first-seed must be nonnegative")
    options.out.mkdir(parents=True, exist_ok=True)
    # Never pick up another night's program, report or reduction, even for the same seed.
    found = options.out / "found"
    if found.exists():
        found = Path(tempfile.mkdtemp(prefix="found-", dir=options.out))
    command = [sys.executable, "-B", str(HERE / "run.py"), *common, "--out", str(found)]
    repeat = [*command, "--start", str(start), "--seeds", "N", *levels]
    print(f"seeds from {start} on. To repeat{shell}: {show(repeat)}", flush=True)
    began, longest, seeds = clock(), 0.0, 0
    total, differing, problems = collections.Counter(), [], []
    # On Windows the pipe otherwise uses the local code page, including for the folder in the table.
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    with open(options.out / "log.txt", "a", encoding="utf-8", newline="\n") as log:
        log.write(f"\n{date}: first seed {start}, output {found.name}/\n")
        while clock() - began + 1.5 * longest < options.minutes * 60:
            t0 = clock()
            first = start + seeds
            offset = ["--interp-offset", str(seeds)] if options.interp_every else []
            done = runner([*command, "--start", str(first), "--seeds", str(CHUNK), *levels, *offset],
                          env=env, capture_output=True, encoding="utf-8", errors="replace")
            longest = max(longest, clock() - t0)
            log.write(done.stdout + done.stderr)
            log.flush()
            chunk = read_chunk(done.stdout, first, seeds, options.interp_every, found)
            if chunk is None:
                problems.append(f"Missing or inconsistent results from seed {first} (run.py status {done.returncode}); see log.txt.")
                break
            count, bad, expected = chunk
            total.update(count)
            differing.extend(bad)
            seeds += CHUNK
            if not compiled(count):
                problems.append(f"No compiled comparison in seeds {first}..{first + CHUNK - 1}.")
            if done.returncode != expected:
                problems.append(f"Unexpected run.py status {done.returncode} from seed {first}; see log.txt.")
                break
    if not seeds and not problems:
        problems.append("Nothing was compared.")
    if any(kind == "slow" for kind, _ in total):
        problems.append("A build, interpreter or reference run took too long.")
    interpreted = total["same", "interp"] + total["differs", "interp"]
    if options.interp_every and not interpreted:
        problems.append("No interpreter comparison.")
    status = 1 if differing else 2 if problems else 0
    counts = {f"{level} {kind}": n for (kind, level), n in total.items()}
    reductions, reduced = [], []
    for seed, level, kind in differing:
        if len(reductions) == 3:
            break
        folder = found / f"seed-{seed}"
        if kind == "differs" and (folder / "p.rs").is_file():
            reduce = [sys.executable, "-B", str(HERE / "reduce.py"), *common, "--file", str(folder / "p.rs"),
                      f"--level={level}", "--out", str(folder / "reduced"), "--max-minutes", str(options.reduce_minutes)]
            if level == "interp":
                reduce += library
            done = runner(reduce, env=env, capture_output=True, encoding="utf-8", errors="replace")
            reductions.append(show(reduce))
            (folder / "reduce.txt").write_text(done.stdout + done.stderr, encoding="utf-8", newline="\n")
            if done.returncode == 0 and all((folder / "reduced" / name).is_file() for name in ("p.rs", "p.rt")):
                reduced.append(seed)
    summary = [f"## Random programs against rustc, {date}", "",
               f"First seed {start}; {seeds} programs; {compiled(total)} builds compared with rustc's."]
    if options.interp_every:
        summary.append(f"{interpreted} interpreter comparisons.")
    summary += ["", "| level and kind | count |", "|---|---|"] + [f"| {key} | {n} |" for key, n in sorted(counts.items())]
    if found.is_dir():
        summary += ["", f"This night's files are in `{found.name}/`."]
    if problems:
        summary += ["", "**Incomplete night.** " + " ".join(problems)]
    if differing:
        seed, level, _ = differing[0]
        replay = [*command, "--start", str(seed), "--seeds", "1"]
        if level == "interp":
            replay += ["--interp-every", "1", *library]
        elif level == "-O3":
            replay += ["--o3-every", "1"]
        elif level == "-O3 --whole-program":
            replay += ["--whole-program-every", "1"]
        summary += ["", "**A difference.** Seeds: " + ", ".join(f"{s} ({level}, {kind})" for s, level, kind in differing) +
                    ".",
                    f"To repeat one{shell}: `{show(replay)}`."]
        if reductions:
            summary += ["", "Reduced seeds: " + (", ".join(map(str, reduced)) or "none") + ".",
                        f"To repeat the reductions{shell}:"] + [f"- `{cmd}`" for cmd in reductions]
    (options.out / "summary.md").write_text("\n".join(summary) + "\n", encoding="utf-8", newline="\n")
    result = {"first_seed": start, "seeds": seeds, "counts": counts, "differing": differing, "found": found.name,
              "reduced": reduced, "problems": problems, "status": status}
    (options.out / "result.json").write_text(json.dumps(result, indent=1), encoding="utf-8", newline="\n")
    print("\n".join(summary))
    return status


if __name__ == "__main__":
    sys.exit(main())
