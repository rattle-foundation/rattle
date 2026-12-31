#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Compare two benchmark files written by measure.py and name what moved past a limit.

    python3 tools/bench/compare.py BASE.json HEAD.json
    python3 tools/bench/compare.py BASE.json HEAD.json --limit 2.0 --proof-limit 10.0
    python3 tools/bench/compare.py BASE.json HEAD.json --limit 2.0 --proof-limit none
    python3 tools/bench/compare.py BASE.json HEAD.json --markdown
    python3 tools/bench/compare.py BASE.json HEAD.json --json

Under wall-clock mode (`event == "seconds"`), build, program, and proof times default to
display-only (`none`), so timing noise is shown without failing the run while failed entries,
missing entries, and new fallbacks still exit 1.

Exit status: 0 when nothing moved past an enforced limit (and no benchmark failed or is gone),
1 when something moved beyond an enforced limit, failed or is gone (unless --allow-removed),
2 when an input file could not be read or inputs are incompatible.

Standard library only; Python 3.9 or newer.
"""
import argparse
import json
import math
import sys
from pathlib import Path

DEFAULT_EVENT = "instructions:u"
DEFAULT_LIMIT = 2.0        # percent change in builds and programs (instructions)
DEFAULT_PROOF_LIMIT = 10.0  # percent change in proof time (seconds) under perf
DEFAULT_FALLBACK_LIMIT = 0  # absolute change in fallback count
UNSET = object()


def parse_pct_limit(value):
    """Parse a non-negative finite percent threshold or 'none' (display-only, not gated)."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise argparse.ArgumentTypeError(f"expected a non-negative finite number or 'none', got {value!r}")
    if isinstance(value, str) and value.strip().lower() == "none":
        return None
    try:
        num = float(value)
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError(f"expected a non-negative finite number or 'none', got {value!r}") from exc
    if not math.isfinite(num) or num < 0:
        raise argparse.ArgumentTypeError(f"limit must be a non-negative finite number or 'none', got {value!r}")
    return num


def pct_change(base, head):
    """Percentage change from `base` to `head`, or None when base is 0 and head is non-zero."""
    if base == 0:
        return 0.0 if head == 0 else None
    return ((head - base) / base) * 100.0


def entry_ok(entry, field):
    return isinstance(entry, dict) and entry.get("status", "ok") == "ok" and isinstance(entry.get(field), (int, float))


def compare(base, head, limit=UNSET, proof_limit=UNSET, fallback_limit=DEFAULT_FALLBACK_LIMIT):
    """Compare two commit result dicts.

    Returns a dict with:
      base_commit, head_commit, event, metric, limits, moved, regressions, improvements, advisory, added, removed, failed.
    When `limit` or `proof_limit` is `None` (the default for `event == "seconds"`), those timings
    are recorded in `advisory` (shown in reports) without failing the comparison; failed entries,
    missing entries, and fallback regressions still fail.
    Raises ValueError when base and head have invalid section types, mismatched events
    (e.g. instructions:u vs seconds), invalid limits, or no baseline benchmark entries to compare.
    """
    if not isinstance(base, dict) or not isinstance(head, dict):
        raise ValueError("both benchmark inputs must be JSON objects")
    for label, doc in (("base", base), ("head", head)):
        for section in ("builds", "programs", "proofs"):
            if section in doc and not isinstance(doc[section], dict):
                raise ValueError(f"invalid {label} {section!r} section: expected an object")
    if not any(base.get(section) for section in ("builds", "programs", "proofs")):
        raise ValueError("baseline has no benchmark entries to compare")
    base_event = base.get("event", DEFAULT_EVENT)
    head_event = head.get("event", DEFAULT_EVENT)
    if base_event != head_event:
        raise ValueError(f"mismatched benchmark events: base has {base_event!r}, head has {head_event!r}")
    metric_field = "seconds" if base_event == "seconds" else "instructions"
    if limit is UNSET:
        limit = None if base_event == "seconds" else DEFAULT_LIMIT
    if proof_limit is UNSET:
        proof_limit = None if base_event == "seconds" else DEFAULT_PROOF_LIMIT
    for lim_name, lim_val in (("limit", limit), ("proof_limit", proof_limit)):
        if lim_val is not None:
            if isinstance(lim_val, bool) or not isinstance(lim_val, (int, float)) or not math.isfinite(lim_val) or lim_val < 0:
                raise ValueError(f"{lim_name} must be a non-negative finite number or None, got {lim_val!r}")
    if isinstance(fallback_limit, bool) or not isinstance(fallback_limit, int) or fallback_limit < 0:
        raise ValueError(f"fallback_limit must be a non-negative integer, got {fallback_limit!r}")

    moved = []
    advisory = []
    added = []
    removed = []
    failed = []

    def check_metric(section, name, metric, b_val, h_val, pct_limit=UNSET, abs_limit=None):
        delta = h_val - b_val
        pct = pct_change(b_val, h_val)
        if metric == "fallbacks":
            direction = "unchanged" if delta == 0 else ("more" if delta > 0 else "fewer")
        else:
            direction = "unchanged" if delta == 0 else ("slower" if delta > 0 else "faster")
        entry = {
            "section": section,
            "name": name,
            "metric": metric,
            "base": b_val,
            "head": h_val,
            "delta": round(delta, 3) if isinstance(delta, float) else delta,
            "pct": None if pct is None else round(pct, 2),
            "direction": direction,
            "regression": delta > 0,
        }
        if abs_limit is None and pct_limit is None:
            advisory.append(entry)
            return
        if abs_limit is not None:
            exceeded = abs(delta) > abs_limit
        else:
            exceeded = True if pct is None else abs(pct) > pct_limit
        if exceeded:
            moved.append(entry)

    def valid_fallbacks(ent, section, name, label):
        if "fallbacks" not in ent:
            return
        val = ent["fallbacks"]
        if not isinstance(val, int) or isinstance(val, bool) or val < 0:
            raise ValueError(f"invalid {label} fallbacks count in {section}.{name}: {val!r}")

    for section, field, pct_lim in (("builds", metric_field, limit), ("programs", metric_field, limit)):
        b_sec = base.get(section, {})
        h_sec = head.get(section, {})
        for name in sorted(set(b_sec) | set(h_sec)):
            if name not in b_sec:
                added.append({"section": section, "name": name})
                continue
            if name not in h_sec:
                removed.append({"section": section, "name": name})
                continue
            b_ent, h_ent = b_sec[name], h_sec[name]
            if not entry_ok(b_ent, field) or not entry_ok(h_ent, field):
                failed.append({"section": section, "name": name,
                               "base_status": b_ent.get("status", "invalid") if isinstance(b_ent, dict) else "invalid",
                               "head_status": h_ent.get("status", "invalid") if isinstance(h_ent, dict) else "invalid"})
                continue
            check_metric(section, name, field, b_ent[field], h_ent[field], pct_limit=pct_lim)
            if section == "builds":
                valid_fallbacks(b_ent, "builds", name, "base")
                valid_fallbacks(h_ent, "builds", name, "head")
                if b_ent.get("fallbacks") is not None and h_ent.get("fallbacks") is not None:
                    check_metric("builds", name, "fallbacks", b_ent["fallbacks"], h_ent["fallbacks"], abs_limit=fallback_limit)

    b_proofs = base.get("proofs", {})
    h_proofs = head.get("proofs", {})
    for name in sorted(set(b_proofs) | set(h_proofs)):
        if name not in b_proofs:
            added.append({"section": "proofs", "name": name})
            continue
        if name not in h_proofs:
            removed.append({"section": "proofs", "name": name})
            continue
        b_ent, h_ent = b_proofs[name], h_proofs[name]
        if not entry_ok(b_ent, "seconds") or not entry_ok(h_ent, "seconds"):
            failed.append({"section": "proofs", "name": name,
                           "base_status": b_ent.get("status", "invalid") if isinstance(b_ent, dict) else "invalid",
                           "head_status": h_ent.get("status", "invalid") if isinstance(h_ent, dict) else "invalid"})
            continue
        check_metric("proofs", name, "seconds", b_ent["seconds"], h_ent["seconds"], pct_limit=proof_limit)
        valid_fallbacks(b_ent, "proofs", name, "base")
        valid_fallbacks(h_ent, "proofs", name, "head")
        if b_ent.get("fallbacks") is not None and h_ent.get("fallbacks") is not None:
            check_metric("proofs", name, "fallbacks", b_ent["fallbacks"], h_ent["fallbacks"], abs_limit=fallback_limit)

    return {
        "base_commit": base.get("commit", "unknown"),
        "head_commit": head.get("commit", "unknown"),
        "event": base_event,
        "metric": metric_field,
        "limits": {f"{metric_field}_pct": limit, "proof_seconds_pct": proof_limit, "fallbacks": fallback_limit},
        "moved": moved,
        "regressions": [m for m in moved if m["regression"]],
        "improvements": [m for m in moved if not m["regression"]],
        "advisory": advisory,
        "added": added,
        "removed": removed,
        "failed": failed,
    }


def fmt_num(val, metric):
    if metric == "seconds":
        return f"{val:.3f}s"
    return f"{val:,}"


def fmt_delta(item):
    if item["metric"] == "fallbacks":
        return f"{item['delta']:+d} ({item['direction']})"
    if item["delta"] == 0:
        return "0.00% (unchanged)"
    pct = "new" if item["pct"] is None else f"{item['pct']:+.2f}%"
    return f"{pct} ({item['direction']})"


def fmt_pct_limit(val):
    return "shown only" if val is None else f">{val}%"


def render_text(report):
    """Plain-text report of everything that moved past a limit, advisory timings, failures, or added/removed."""
    b_sha = str(report["base_commit"])[:12]
    h_sha = str(report["head_commit"])[:12]
    lim = report["limits"]
    metric = report.get("metric", "instructions")
    pct_lim = lim.get(f"{metric}_pct", lim.get("instructions_pct"))
    advisory = report.get("advisory", [])
    lines = [
        f"bench compare: {b_sha} -> {h_sha} "
        f"(limits: {metric} {fmt_pct_limit(pct_lim)}, proofs {fmt_pct_limit(lim['proof_seconds_pct'])}, fallbacks >{lim['fallbacks']})"
    ]
    if report["moved"]:
        lines.append("")
        for m in report["moved"]:
            lines.append(
                f"  {m['section']}/{m['name']} ({m['metric']}): "
                f"{fmt_num(m['base'], m['metric'])} -> {fmt_num(m['head'], m['metric'])}  {fmt_delta(m)}"
            )
    elif advisory:
        lines.append("No gated metric moved by more than the limit.")
    else:
        lines.append("No metric moved by more than the limit.")
    if advisory:
        lines += ["", "Timings (shown only, not gated):"]
        for m in advisory:
            lines.append(
                f"  {m['section']}/{m['name']} ({m['metric']}): "
                f"{fmt_num(m['base'], m['metric'])} -> {fmt_num(m['head'], m['metric'])}  {fmt_delta(m)}"
            )
    for f in report["failed"]:
        lines.append(f"  FAILED  {f['section']}/{f['name']} (base: {f['base_status']}, head: {f['head_status']})")
    for r in report["removed"]:
        lines.append(f"  REMOVED {r['section']}/{r['name']}")
    for a in report["added"]:
        lines.append(f"  ADDED   {a['section']}/{a['name']}")
    return "\n".join(lines) + "\n"


def render_markdown(report):
    """Markdown report suitable for a job summary or nightly comment."""
    b_sha = str(report["base_commit"])[:12]
    h_sha = str(report["head_commit"])[:12]
    advisory = report.get("advisory", [])
    lines = [f"## Benchmark comparison `{b_sha}` -> `{h_sha}`", ""]
    if report["moved"]:
        lines += [
            "| kind | name | metric | base | head | change |",
            "|---|---|---|---|---|---|",
        ]
        for m in report["moved"]:
            lines.append(
                f"| {m['section']} | `{m['name']}` | {m['metric']} | "
                f"{fmt_num(m['base'], m['metric'])} | {fmt_num(m['head'], m['metric'])} | {fmt_delta(m)} |"
            )
    elif advisory:
        lines.append("No gated metric moved by more than the limit.")
    else:
        lines.append("No metric moved by more than the limit.")
    if advisory:
        lines += [
            "",
            "### Timings (shown only, not gated)",
            "",
            "| kind | name | metric | base | head | change |",
            "|---|---|---|---|---|---|",
        ]
        for m in advisory:
            lines.append(
                f"| {m['section']} | `{m['name']}` | {m['metric']} | "
                f"{fmt_num(m['base'], m['metric'])} | {fmt_num(m['head'], m['metric'])} | {fmt_delta(m)} |"
            )
    if report["failed"]:
        lines += ["", "Failed: " + ", ".join(f"`{f['section']}/{f['name']}`" for f in report["failed"])]
    if report["removed"]:
        lines += ["", "Removed: " + ", ".join(f"`{r['section']}/{r['name']}`" for r in report["removed"])]
    if report["added"]:
        lines += ["", "Added: " + ", ".join(f"`{a['section']}/{a['name']}`" for a in report["added"])]
    return "\n".join(lines) + "\n"


def main(argv=None, out=None):
    out = out or sys.stdout
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("base", help="baseline commit JSON file")
    ap.add_argument("head", help="new commit JSON file")
    ap.add_argument("--limit", type=parse_pct_limit, default=UNSET,
                    help=f"build/program percent threshold or 'none' (default: {DEFAULT_LIMIT} for perf, none for wall)")
    ap.add_argument("--proof-limit", type=parse_pct_limit, default=UNSET,
                    help=f"proof seconds percent threshold or 'none' (default: {DEFAULT_PROOF_LIMIT} for perf, none for wall)")
    ap.add_argument("--fallbacks-limit", type=int, default=DEFAULT_FALLBACK_LIMIT,
                    help=f"build and proof fallback count threshold (default: {DEFAULT_FALLBACK_LIMIT})")
    ap.add_argument("--regressions-only", action="store_true", help="exit 1 only on regressions (slower / more fallbacks) or failures")
    ap.add_argument("--allow-removed", action="store_true", help="a benchmark that is in BASE only is meant")
    ap.add_argument("--markdown", action="store_true", help="format output as Markdown")
    ap.add_argument("--json", action="store_true", help="format output as JSON")
    args = ap.parse_args(argv)
    try:
        base_data = json.loads(Path(args.base).read_text(encoding="utf-8"))
        head_data = json.loads(Path(args.head).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"compare.py: {exc}", file=sys.stderr)
        return 2
    if not isinstance(base_data, dict) or not isinstance(head_data, dict):
        print("compare.py: both input files must be JSON objects", file=sys.stderr)
        return 2
    try:
        report = compare(base_data, head_data, limit=args.limit, proof_limit=args.proof_limit, fallback_limit=args.fallbacks_limit)
    except ValueError as exc:
        print(f"compare.py: {exc}", file=sys.stderr)
        return 2
    if args.json:
        out.write(json.dumps(report, indent=2, sort_keys=True) + "\n")
    elif args.markdown:
        out.write(render_markdown(report))
    else:
        out.write(render_text(report))
    gone = bool(report["removed"]) and not args.allow_removed
    flagged = gone or bool(report["failed"]) or bool(report["regressions"] if args.regressions_only else report["moved"])
    return 1 if flagged else 0


if __name__ == "__main__":
    sys.exit(main())
