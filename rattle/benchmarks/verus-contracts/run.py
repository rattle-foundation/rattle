#!/usr/bin/env python3
# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Run the 20 Verus/Rattle contract trials (right + planted-bug wrong versions) with `cargo-rattle prove`."""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

HERE = pathlib.Path(__file__).resolve().parent
TRIALS_DIR = HERE / "trials"


def _is_nonneg_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_contract_clause_goal(name: object) -> bool:
    return isinstance(name, str) and (
        name == "returns" or (name.startswith("returns-") and bool(name[len("returns-") :].strip()))
    )


def classify_prove_result(returncode: int, events: list[dict]) -> tuple[str, list[str], list[str]]:
    """Classify a `cargo-rattle prove --message-format json` invocation.

    Enforces `stack/cargo-rattle/PROVE-JSON.md` (`version == 1`):
    - Exactly one `prove-finished` event must appear, and it must be the last
      event in the stream.
    - Every `goal` event is an unproved goal (`open`, `refused`, or `timed_out`
      in `PROVE-JSON.md`); only `status == "refused"` with a non-blank string
      `name` counts as a refused goal. Any `timed_out`, `open`, unknown, or
      malformed `goal` event is classified as `error`.
    - Every `error` event is counted (including malformed ones missing a valid
      `message`) and forces `error`.
    - `prove-finished` must carry non-negative integer `exit_status`, `goals`,
      and `errors` matching `returncode`, the number of `goal` events, and the
      number of `error` events respectively, with zero `timed_out` and no
      truthy `assumed` or `assumed_may_lack` fields.
    """
    goal_events: list[dict] = []
    finished_events: list[dict] = []
    refused_goals: list[str] = []
    errors: list[str] = []
    malformed: list[str] = []
    error_event_count = 0

    for ev in events:
        if not isinstance(ev, dict):
            malformed.append("non-object JSON event")
            continue
        version = ev.get("version")
        if isinstance(version, bool) or version != 1:
            malformed.append(f"unsupported or missing JSON event version {version!r}")
            continue
        reason = ev.get("reason")
        if not isinstance(reason, str) or not reason:
            malformed.append("JSON event missing valid reason")
            continue
        if reason == "goal":
            goal_events.append(ev)
            name = ev.get("name")
            status = ev.get("status")
            if not isinstance(name, str) or not name.strip():
                malformed.append("goal event missing valid name")
                continue
            if status == "refused":
                refused_goals.append(name)
            elif status == "timed_out":
                malformed.append(f"goal {name!r} timed_out")
            elif status == "open":
                malformed.append(f"goal {name!r} is open")
            else:
                malformed.append(f"goal {name!r} has unexpected status {status!r}")
        elif reason == "error":
            error_event_count += 1
            msg = ev.get("message")
            if isinstance(msg, str) and msg.strip():
                errors.append(msg)
            else:
                errors.append("malformed error event missing valid message")
        elif reason == "prove-finished":
            finished_events.append(ev)
        # Per PROVE-JSON.md, skip unknown reasons with version == 1 (e.g. unfold-suggestion).

    if len(finished_events) == 0:
        return (
            "error",
            refused_goals,
            errors + malformed or [f"missing prove-finished JSON event (exit status {returncode})"],
        )
    if len(finished_events) > 1:
        return (
            "error",
            refused_goals,
            errors + malformed + [f"duplicate prove-finished JSON events ({len(finished_events)})"],
        )

    finished = finished_events[0]
    if events[-1] is not finished:
        malformed.append("prove-finished event is not the last JSON event")

    if malformed:
        return "error", refused_goals, errors + malformed

    verdict = finished.get("verdict")
    reported_exit = finished.get("exit_status")
    reported_errors = finished.get("errors")
    reported_goals = finished.get("goals")
    reported_timed_out = finished.get("timed_out", 0)

    if not (_is_nonneg_int(reported_exit) and _is_nonneg_int(reported_errors) and _is_nonneg_int(reported_goals)):
        return (
            "error",
            refused_goals,
            errors or ["missing or non-integer exit_status/errors/goals in prove-finished event"],
        )

    if not _is_nonneg_int(reported_timed_out) or reported_timed_out != 0:
        return "error", refused_goals, errors or [f"timed_out goals reported ({reported_timed_out!r})"]

    if finished.get("assumed") or finished.get("assumed_may_lack"):
        return (
            "error",
            refused_goals,
            errors
            + [
                f"untrusted proof assumptions reported (assumed={finished.get('assumed')!r}, "
                f"assumed_may_lack={finished.get('assumed_may_lack')!r})"
            ],
        )

    if reported_exit != returncode:
        return (
            "error",
            refused_goals,
            errors or [f"mismatched exit_status={reported_exit} vs returncode={returncode}"],
        )

    if reported_errors != error_event_count:
        return (
            "error",
            refused_goals,
            errors + [f"mismatched errors={reported_errors} vs error_events={error_event_count}"],
        )

    if reported_goals != len(goal_events):
        return (
            "error",
            refused_goals,
            errors + [f"mismatched goals={reported_goals} vs goal_events={len(goal_events)}"],
        )

    if error_event_count > 0 or reported_errors > 0 or errors:
        return "error", refused_goals, errors or [f"reported {reported_errors} error(s)"]

    if (
        returncode == 0
        and verdict == "proved"
        and reported_exit == 0
        and reported_errors == 0
        and reported_goals == 0
        and len(goal_events) == 0
        and len(refused_goals) == 0
    ):
        return "proved", refused_goals, errors

    if (
        returncode == 101
        and verdict == "refused"
        and reported_exit == returncode
        and reported_errors == 0
        and reported_goals >= 1
        and len(goal_events) == reported_goals
        and len(refused_goals) == reported_goals
    ):
        return "refused", refused_goals, errors

    detail = (
        finished.get("message")
        or f"unexpected verdict={verdict!r} exit_status={returncode} reported_goals={reported_goals} refused_goals={len(refused_goals)}"
    )
    return "error", refused_goals, errors or [detail]


def _compiler_command(compiler: str | pathlib.Path) -> list[str]:
    """Build the command prefix to invoke `cargo-rattle` portably across POSIX and Windows."""
    raw = os.fspath(compiler)
    is_explicit_path = (
        raw.startswith("~")
        or "/" in raw
        or "\\" in raw
        or (len(raw) >= 2 and raw[1] == ":")
        or raw in (".", "..")
    )
    expanded = pathlib.Path(raw).expanduser()
    if is_explicit_path or expanded.exists():
        expanded = expanded.resolve()

    if expanded.is_dir():
        if (expanded / "cargo-rattle").is_file():
            cargo_rattle = expanded / "cargo-rattle"
        elif (expanded / "cargo-rattle.exe").is_file():
            cargo_rattle = expanded / "cargo-rattle.exe"
        else:
            cargo_rattle = expanded / "cargo-rattle"
        cargo_rattle = cargo_rattle.resolve()
    else:
        cargo_rattle = expanded

    if cargo_rattle.suffix.lower() == ".py":
        return [sys.executable, "-B", str(cargo_rattle)]
    try:
        with cargo_rattle.open("rb") as f:
            head = f.read(128)
    except OSError:
        return [str(cargo_rattle)]
    if head.startswith(b"#!") and b"python" in head.splitlines()[0].lower():
        return [sys.executable, "-B", str(cargo_rattle)]
    return [str(cargo_rattle)]


def prove_package(compiler: str | pathlib.Path, pkg_dir: pathlib.Path, target_dir: pathlib.Path, jobs: int) -> dict:
    t0 = time.monotonic()
    try:
        proc = subprocess.run(
            [
                *_compiler_command(compiler),
                "prove",
                "--message-format",
                "json",
                "--target-dir",
                str(target_dir),
                "-j",
                str(jobs),
            ],
            cwd=str(pkg_dir),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        elapsed = round(time.monotonic() - t0, 2)
        return {
            "status": "error",
            "returncode": -1,
            "wall_seconds": elapsed,
            "goals": [],
            "errors": [str(exc)],
            "stdout": "",
            "stderr": str(exc),
        }

    elapsed = round(time.monotonic() - t0, 2)
    events = []
    for line in proc.stdout.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            events.append({"reason": "error", "version": 1, "message": f"malformed JSON stdout line: {line[:120]}"})
    status, goals, errors = classify_prove_result(proc.returncode, events)
    return {
        "status": status,
        "returncode": proc.returncode,
        "wall_seconds": elapsed,
        "goals": goals,
        "errors": errors,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


def unexpected_right(row: dict) -> bool:
    status = row["right"]["status"]
    return status != "error" and status != row["expected_right"]


def summarize(rows: list[dict]) -> dict:
    proved = sum(1 for r in rows if r["right"]["status"] == "proved")
    refused = sum(1 for r in rows if r["right"]["status"] == "refused")
    errors = sum(1 for r in rows if r["right"]["status"] == "error" or r["wrong"]["status"] == "error")
    wrong_proved = sum(1 for r in rows if r["wrong"]["status"] == "proved")
    bugs_caught = sum(
        1
        for r in rows
        if r["right"]["status"] == "proved"
        and r["wrong"]["status"] == "refused"
        and any(_is_contract_clause_goal(g) for g in (r["wrong"].get("goals") or ()))
        and not r["wrong"].get("errors")
    )
    return {
        "total": len(rows),
        "proved": proved,
        "refused": refused,
        "errors": errors,
        "unexpected_right": sum(unexpected_right(r) for r in rows),
        "bugs_caught": bugs_caught,
        "wrong_proved": wrong_proved,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--compiler", required=True, type=str, help="Path to unpacked rattle release folder or cargo-rattle")
    ap.add_argument("--only", nargs="*", help="Run only these trial IDs")
    ap.add_argument("--jobs", type=int, default=2, help="Compiler threads per prove call (default: 2)")
    ap.add_argument("--workers", type=int, default=2, help="Parallel packages to prove (default: 2)")
    ap.add_argument("--out", type=pathlib.Path, help="Optional JSON output file for detailed results")
    args = ap.parse_args(argv)

    meta = json.loads((HERE / "trials.json").read_text(encoding="utf-8"))
    for m in meta:
        if m.get("expected_right") not in ("proved", "refused"):
            print(f"error: {m['id']}: expected_right must be proved or refused", file=sys.stderr)
            return 2
    if args.only:
        want = set(args.only)
        meta = [m for m in meta if m["id"] in want]
        if not meta:
            print(f"error: no matching trials in {sorted(want)}", file=sys.stderr)
            return 2

    with tempfile.TemporaryDirectory(prefix="rattle-verus-contracts-") as tmp:
        tmp_path = pathlib.Path(tmp)
        rows: list[dict] = []

        def run_pair(m: dict) -> dict:
            tid = m["id"]
            right = prove_package(args.compiler, TRIALS_DIR / tid / "right", tmp_path / f"{tid}_right", args.jobs)
            wrong = prove_package(args.compiler, TRIALS_DIR / tid / "wrong", tmp_path / f"{tid}_wrong", args.jobs)
            print(
                f"{tid:30s} right={right['status']:7s} ({right['wall_seconds']:5.2f}s) "
                f"wrong={wrong['status']:7s} ({wrong['wall_seconds']:5.2f}s)",
                flush=True,
            )
            return {
                "id": tid, "module": m["module"], "item": m["item"],
                "expected_right": m["expected_right"], "right": right, "wrong": wrong,
            }

        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
            futs = [pool.submit(run_pair, m) for m in meta]
            for fut in concurrent.futures.as_completed(futs):
                rows.append(fut.result())

    rows.sort(key=lambda r: r["id"])
    for row in rows:
        tid = row["id"]
        for side in ("right", "wrong"):
            result = row[side]
            if result["status"] == "error":
                print(f"{tid}/{side}: error: {result['errors'][0]}", file=sys.stderr)
        if unexpected_right(row):
            print(f"{tid}/right: expected {row['expected_right']}, got {row['right']['status']}", file=sys.stderr)
        if row["wrong"]["status"] == "proved":
            print(f"{tid}/wrong: expected refused, got proved", file=sys.stderr)
    stats = summarize(rows)
    print(
        f"\ntrials: {stats['total']} | proved: {stats['proved']} | refused: {stats['refused']} "
        f"| errors: {stats['errors']} | planted bugs caught: {stats['bugs_caught']}/{stats['proved']} "
        f"| wrong proved: {stats['wrong_proved']} | unexpected right: {stats['unexpected_right']}"
    )
    if args.out:
        args.out.write_text(json.dumps({"summary": stats, "trials": rows}, indent=2) + "\n", encoding="utf-8", newline="\n")
    if stats["unexpected_right"] or stats["wrong_proved"] or stats["errors"] or stats["bugs_caught"] < stats["proved"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
