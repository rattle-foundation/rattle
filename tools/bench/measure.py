#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Measure builds and programs in user-space instructions, and proofs in time and fallbacks.

    python3 tools/bench/measure.py --suite tools/bench/suite.json --out-dir bench-results
    python3 tools/bench/measure.py --build matmul="echo build" --program matmul="echo run" --out commit.json

Runs each build and program under `perf stat -x , -e instructions:u -- CMD`, takes the median
over `--runs` repetitions, and writes one JSON file per commit. For proofs, records wall-clock
seconds and how many functions fell back to the slower generator.

Standard library only; Python 3.9 or newer.
"""
import argparse
import datetime as dt
import json
import os
import re
import shlex
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EVENT = "instructions:u"
WALL_EVENT = "seconds"
COUNTERS = ("perf", "wall")
SCHEMA = 1

# Matches a summary count (e.g. "3 functions fell back", "fallbacks: 3", or
# "O3 declined 3 of 10 functions"), whole-build optimization retry notes
# (notes.rt: "so the library isn't optimized", "so nothing is optimized",
# "so nothing is specialized or inlined"), or individual fallback lines
# ("`fn` is left to the baseline generator (...)"), never CLI options like "--no-fallback".
FALLBACK_COUNT_RE = re.compile(
    r"(?:(\d+)\s+functions?\s+fell\s+back|(?<![-\w])fallbacks?\s*[:=]\s*(\d+)|O3\s+declined\s+(\d+)\s+of\s+\d+\s+functions?)",
    re.I,
)
FALLBACK_RETRY_RE = re.compile(
    r"so\s+(?:the\s+library\s+isn't\s+optimized|nothing\s+is\s+optimized|nothing\s+is\s+specialized\s+or\s+inlined)",
    re.I,
)
FALLBACK_LINE_RE = re.compile(
    r"(?:(?<![-\w])(?:fell\s+back|falling\s+back|fallback)(?![-\w])|is\s+left\s+to\s+the\s+baseline\s+generator)",
    re.I,
)


def parse_instructions(report):
    """Parse the user-space instruction count from what `perf stat -x , -o FILE` wrote to FILE.

    Sums across hybrid CPU PMUs (e.g. cpu_core/instructions:u/ and cpu_atom/instructions:u/).
    Returns an int, or None when no valid count was reported (e.g. `<not counted>`).
    """
    total = 0
    found = False
    for line in report.splitlines():
        # `value,unit,event,...`: the unit of a count is empty.
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3 and not parts[1] and "instructions" in parts[2] and parts[0].isdigit():
            total += int(parts[0])
            found = True
    return total if found else None


def count_fallbacks(output, pattern=None):
    """Count functions or whole-build optimization retries that fell back in compiler output."""
    if pattern:
        return len(re.findall(pattern, output, re.M))
    lines = output.splitlines()
    retry_lines = [bool(FALLBACK_RETRY_RE.search(line)) for line in lines]
    retries = sum(retry_lines)
    summary = FALLBACK_COUNT_RE.findall(output)
    if summary:
        return retries + sum(int(next(g for g in groups if g)) for groups in summary)
    return retries + sum(
        1 for line, is_retry in zip(lines, retry_lines)
        if not is_retry and FALLBACK_LINE_RE.search(line)
    )


def normalize_entry(entry):
    """Turn a suite entry (list of args, shell string, or dict) into a normalized dict."""
    if isinstance(entry, str):
        return {"cmd": shlex.split(entry), "cwd": ".", "env": {}}
    if isinstance(entry, list):
        return {"cmd": [str(x) for x in entry], "cwd": ".", "env": {}}
    if isinstance(entry, dict):
        cmd = entry.get("cmd")
        if isinstance(cmd, str):
            cmd = shlex.split(cmd)
        if not isinstance(cmd, list) or not cmd:
            raise ValueError("suite entry must have a non-empty 'cmd'")
        out = {
            "cmd": [str(x) for x in cmd],
            "cwd": str(entry.get("cwd", ".")),
            "env": {str(k): str(v) for k, v in (entry.get("env") or {}).items()},
        }
        if "fallback_pattern" in entry:
            out["fallback_pattern"] = str(entry["fallback_pattern"])
        return out
    raise ValueError(f"unsupported suite entry: {type(entry).__name__}")


def load_suite(path):
    """Load builds, programs and proofs from a JSON suite file."""
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("suite file must be a JSON object")
    out = {}
    for section in ("builds", "programs", "proofs"):
        sec = raw.get(section, {})
        if not isinstance(sec, dict):
            raise ValueError(f"suite section {section!r} must be a JSON object")
        out[section] = {str(name): normalize_entry(val) for name, val in sec.items()}
    return out


def parse_named_cmds(items):
    """Parse `NAME=CMD` CLI flags into {name: normalized_entry}."""
    out = {}
    for item in items or ():
        if "=" not in item:
            raise ValueError(f"expected NAME=CMD, got {item!r}")
        name, cmd = item.split("=", 1)
        name = name.strip()
        if not name or not cmd.strip():
            raise ValueError(f"expected NAME=CMD, got {item!r}")
        out[name] = normalize_entry(cmd)
    return out


def run_process(cmd, cwd, env):
    """Default runner: execute cmd and return (returncode, stdout, stderr, seconds)."""
    full_env = {**os.environ, "LC_ALL": "C", **env}
    t0 = time.monotonic()
    done = subprocess.run(cmd, cwd=cwd, env=full_env, capture_output=True, text=True)
    return done.returncode, done.stdout, done.stderr, time.monotonic() - t0


def resolve_commit(root, runner=run_process):
    """Return the HEAD commit SHA in `root`, or 'unknown' if git is unavailable."""
    try:
        rc, out, _, _ = runner(["git", "rev-parse", "HEAD"], cwd=str(root), env={})
    except OSError:
        return "unknown"
    sha = out.strip()
    return sha if rc == 0 and sha else "unknown"


def measure_perf_entry(entry, root, runs=1, perf="perf", event=EVENT, runner=run_process, record_fallbacks=False):
    """Measure one build or program entry under `perf stat -x , -e instructions:u`.

    perf writes its counts to a file of its own: the measured program prints to stderr too.
    """
    cwd = str(Path(root) / entry["cwd"])
    samples = []
    seconds = []
    fallbacks = []
    for _ in range(runs):
        with tempfile.TemporaryDirectory(prefix="bench-") as scratch:
            report = Path(scratch) / "perf.csv"
            cmd = [perf, "stat", "-x", ",", "-o", str(report), "-e", event, "--", *entry["cmd"]]
            try:
                rc, stdout, stderr, elapsed = runner(cmd, cwd=cwd, env=entry.get("env", {}))
                counted = report.read_text(encoding="utf-8", errors="replace") if report.is_file() else ""
            except OSError as exc:
                return {"status": "failed", "error": str(exc)}
        if rc != 0:
            tail = (stderr.strip().splitlines() or stdout.strip().splitlines() or [""])[-1][:300]
            return {"status": "failed", "exit": rc, "error": tail}
        count = parse_instructions(counted)
        if count is None:
            return {"status": "failed", "error": f"could not parse {event} from perf stat output"}
        samples.append(count)
        seconds.append(elapsed)
        if record_fallbacks:
            fallbacks.append(count_fallbacks(stdout + "\n" + stderr, entry.get("fallback_pattern")))
    res = {
        "status": "ok",
        "instructions": int(round(statistics.median(samples))),
        "samples": samples,
        "seconds": round(statistics.median(seconds), 3),
    }
    if record_fallbacks:
        res["fallbacks"] = max(fallbacks)
    return res


def measure_wall_entry(entry, root, runs=1, runner=run_process, record_fallbacks=False):
    """Measure one build or program entry in wall-clock seconds (never forging instructions)."""
    cwd = str(Path(root) / entry["cwd"])
    samples = []
    fallbacks = []
    for _ in range(runs):
        try:
            rc, stdout, stderr, elapsed = runner(entry["cmd"], cwd=cwd, env=entry.get("env", {}))
        except OSError as exc:
            return {"status": "failed", "error": str(exc)}
        if rc != 0:
            tail = (stderr.strip().splitlines() or stdout.strip().splitlines() or [""])[-1][:300]
            return {"status": "failed", "exit": rc, "error": tail}
        samples.append(round(elapsed, 3))
        if record_fallbacks:
            fallbacks.append(count_fallbacks(stdout + "\n" + stderr, entry.get("fallback_pattern")))
    res = {
        "status": "ok",
        "seconds": round(statistics.median(samples), 3),
        "samples": samples,
    }
    if record_fallbacks:
        res["fallbacks"] = max(fallbacks)
    return res


def measure_proof_entry(entry, root, runner=run_process):
    """Measure one proof crate: wall-clock seconds and fallback count."""
    cwd = str(Path(root) / entry["cwd"])
    try:
        rc, stdout, stderr, elapsed = runner(entry["cmd"], cwd=cwd, env=entry.get("env", {}))
    except OSError as exc:
        return {"status": "failed", "error": str(exc)}
    combined = stdout + "\n" + stderr
    fallbacks = count_fallbacks(combined, entry.get("fallback_pattern"))
    res = {"status": "ok" if rc == 0 else "failed", "seconds": round(elapsed, 3), "fallbacks": fallbacks}
    if rc != 0:
        res["exit"] = rc
        res["error"] = (stderr.strip().splitlines() or stdout.strip().splitlines() or [""])[-1][:300]
    return res


def measure_suite(suite, root=ROOT, commit=None, runs=1, perf="perf", event=None, counter="perf", runner=run_process, now=None):
    """Run every build, program and proof in `suite` and return the commit result dict.

    Proofs run in suite insertion order (so base libraries like core and std are proved and cached
    before leaf programs); output JSON still uses sort_keys=True for deterministic serialization.
    """
    if counter not in COUNTERS:
        raise ValueError(f"unsupported counter: {counter!r}")
    sha = commit or resolve_commit(root, runner=runner)
    stamp = (now or dt.datetime.now(dt.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    if counter == "wall":
        actual_event = WALL_EVENT if event is None else event
        builds = {name: measure_wall_entry(entry, root, runs=runs, runner=runner, record_fallbacks=True)
                  for name, entry in sorted(suite.get("builds", {}).items())}
        programs = {name: measure_wall_entry(entry, root, runs=runs, runner=runner)
                    for name, entry in sorted(suite.get("programs", {}).items())}
    else:
        actual_event = EVENT if event is None else event
        builds = {name: measure_perf_entry(entry, root, runs=runs, perf=perf, event=actual_event, runner=runner, record_fallbacks=True)
                  for name, entry in sorted(suite.get("builds", {}).items())}
        programs = {name: measure_perf_entry(entry, root, runs=runs, perf=perf, event=actual_event, runner=runner)
                    for name, entry in sorted(suite.get("programs", {}).items())}
    proofs = {name: measure_proof_entry(entry, root, runner=runner)
              for name, entry in suite.get("proofs", {}).items()}
    return {
        "schema": SCHEMA,
        "commit": sha,
        "timestamp": stamp,
        "event": actual_event,
        "runs": runs,
        "builds": builds,
        "programs": programs,
        "proofs": proofs,
    }


def has_failures(result):
    """True when any measured build, program or proof failed."""
    for section in ("builds", "programs", "proofs"):
        for entry in result.get(section, {}).values():
            if entry.get("status") != "ok":
                return True
    return False


def output_path_for(commit, out=None, out_dir=None):
    """Target JSON file path for a commit result."""
    if out:
        return Path(out)
    short = re.sub(r"[^A-Za-z0-9._-]", "_", commit[:12] or "unknown")
    base = Path(out_dir) if out_dir else Path(".")
    return base / f"{short}.json"


def main(argv=None, runner=run_process, which=shutil.which):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--suite", help="JSON file naming builds, programs and proofs to measure")
    ap.add_argument("--build", action="append", metavar="NAME=CMD", help="add or override a build command")
    ap.add_argument("--program", action="append", metavar="NAME=CMD", help="add or override a program command")
    ap.add_argument("--proof", action="append", metavar="NAME=CMD", help="add or override a proof command")
    ap.add_argument("--root", default=str(ROOT), help="repository root for relative cwds (default: this checkout)")
    ap.add_argument("--commit", help="commit SHA to record (default: git rev-parse HEAD)")
    ap.add_argument("--runs", type=int, default=1, help="repetitions per build/program; median is kept (default: 1)")
    ap.add_argument("--perf", default="perf", help="perf executable (default: perf)")
    ap.add_argument("--counter", choices=COUNTERS, default="perf",
                    help="counter for builds and programs: 'perf' (instructions:u, default) or 'wall' (seconds)")
    ap.add_argument("--out", help="write result JSON to this exact file (use '-' for stdout)")
    ap.add_argument("--out-dir", help="write one file per commit (<short-sha>.json) in this folder")
    args = ap.parse_args(argv)
    if args.runs < 1:
        print("measure.py: --runs must be at least 1", file=sys.stderr)
        return 2
    try:
        suite = load_suite(args.suite) if args.suite else {"builds": {}, "programs": {}, "proofs": {}}
        suite["builds"].update(parse_named_cmds(args.build))
        suite["programs"].update(parse_named_cmds(args.program))
        suite["proofs"].update(parse_named_cmds(args.proof))
    except (OSError, ValueError) as exc:
        print(f"measure.py: {exc}", file=sys.stderr)
        return 2
    if not any(suite.values()):
        print("measure.py: nothing to measure (pass --suite or --build/--program/--proof)", file=sys.stderr)
        return 2
    if args.counter == "perf" and (suite["builds"] or suite["programs"]) and which is not None and not which(args.perf):
        print(f"measure.py: {args.perf!r} is not installed; install linux-perf to count {EVENT}", file=sys.stderr)
        return 2
    result = measure_suite(
        suite,
        root=Path(args.root),
        commit=args.commit,
        runs=args.runs,
        perf=args.perf,
        counter=args.counter,
        runner=runner,
    )
    text = json.dumps(result, indent=2, sort_keys=True) + "\n"
    if args.out == "-":
        sys.stdout.write(text)
    else:
        dest = output_path_for(result["commit"], out=args.out, out_dir=args.out_dir)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8", newline="\n")
        print(f"wrote {dest}")
    return 1 if has_failures(result) else 0


if __name__ == "__main__":
    sys.exit(main())
