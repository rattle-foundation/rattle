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
import io
import json
import shutil
import sys
from pathlib import Path

import compare as C
import measure as M

SUITE = Path(__file__).resolve().parent / "suite.json"


def render_initial_markdown(result, passed):
    """Markdown summary for a first night with no baseline yet."""
    sha = str(result.get("commit", "unknown"))[:12]
    event = result.get("event", M.EVENT)
    metric = "seconds" if event == M.WALL_EVENT else "instructions"
    lines = [
        f"## Benchmark run `{sha}`",
        "",
        f"No baseline yet: nothing to compare with (counter: `{event}`).",
        "",
        "| kind | name | status | value |",
        "|---|---|---|---|",
    ]
    for section in ("builds", "programs"):
        for name, entry in sorted(result.get(section, {}).items()):
            status = entry.get("status", "unknown")
            if status == "ok" and metric in entry:
                val = C.fmt_num(entry[metric], metric)
                if section == "builds" and isinstance(entry.get("fallbacks"), int) and not isinstance(entry.get("fallbacks"), bool):
                    val = f"{val}, {entry['fallbacks']} fallbacks"
            else:
                val = entry.get("error", status)
            lines.append(f"| {section} | `{name}` | {status} | {val} |")
    for name, entry in sorted(result.get("proofs", {}).items()):
        status = entry.get("status", "unknown")
        if status == "ok" and "seconds" in entry:
            fb = entry.get("fallbacks", 0)
            val = f"{C.fmt_num(entry['seconds'], 'seconds')}, {fb} fallbacks"
        else:
            val = entry.get("error", status)
        lines.append(f"| proofs | `{name}` | {status} | {val} |")
    lines += ["", f"Verdict: **{'PASS' if passed else 'FAIL'}**"]
    return "\n".join(lines) + "\n"


def write_report(path, text):
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8", newline="\n")


def main(argv=None, out=None, runner=M.run_process, which=shutil.which):
    out = out or sys.stdout
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", required=True, help="folder that is kept from one night to the next")
    ap.add_argument("--suite", default=str(SUITE), help="what to measure (default: suite.json beside this script)")
    ap.add_argument("--root", default=str(M.ROOT), help="repository root (default: this checkout)")
    ap.add_argument("--commit", help="commit SHA to record (default: git rev-parse HEAD)")
    ap.add_argument("--counter", choices=M.COUNTERS, default="perf",
                    help="counter for builds and programs: 'perf' (instructions:u, default) or 'wall' (seconds)")
    ap.add_argument("--limit", type=C.parse_pct_limit, default=C.UNSET,
                    help=f"build/program percent threshold or 'none' (default: {C.DEFAULT_LIMIT} for perf, none for wall)")
    ap.add_argument("--proof-limit", type=C.parse_pct_limit, default=C.UNSET,
                    help=f"proof seconds percent threshold or 'none' (default: {C.DEFAULT_PROOF_LIMIT} for perf, none for wall)")
    ap.add_argument("--fallbacks-limit", type=int, default=C.DEFAULT_FALLBACK_LIMIT,
                    help=f"build and proof fallback count threshold (default: {C.DEFAULT_FALLBACK_LIMIT})")
    ap.add_argument("--report", help="write a Markdown comparison report to this file")
    args = ap.parse_args(argv)
    commit = args.commit or M.resolve_commit(Path(args.root), runner=runner)
    night = M.output_path_for(commit, out_dir=args.results)
    baseline = Path(args.results) / "baseline.json"
    measured = M.main(
        ["--suite", args.suite, "--root", args.root, "--commit", commit, "--counter", args.counter, "--out", str(night)],
        runner=runner,
        which=which,
    )
    if measured == 2:
        return 2
    passed = measured == 0
    compare_flags = [
        "--regressions-only",
        "--fallbacks-limit", str(args.fallbacks_limit),
    ]
    if args.limit is not C.UNSET:
        compare_flags += ["--limit", "none" if args.limit is None else str(args.limit)]
    if args.proof_limit is not C.UNSET:
        compare_flags += ["--proof-limit", "none" if args.proof_limit is None else str(args.proof_limit)]
    report_md = None
    if baseline.exists():
        compared = C.main([str(baseline), str(night), *compare_flags], out=out)
        if compared == 2:
            if args.report:
                write_report(args.report, f"## Benchmark comparison `{commit[:12]}`\n\nComparison returned no verdict (exit 2); baseline kept.\n")
            return 2
        passed = passed and compared == 0
        if args.report:
            md_buf = io.StringIO()
            C.main([str(baseline), str(night), *compare_flags, "--markdown"], out=md_buf)
            report_md = md_buf.getvalue() + f"\nVerdict: **{'PASS' if passed else 'FAIL'}**\n"
    else:
        out.write("No baseline yet: nothing to compare with.\n")
        if args.report:
            result = json.loads(night.read_text(encoding="utf-8"))
            report_md = render_initial_markdown(result, passed)
    if args.report and report_md is not None:
        write_report(args.report, report_md)
    if passed:
        shutil.copyfile(night, baseline)
    out.write("PASS\n" if passed else "FAIL\n")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
