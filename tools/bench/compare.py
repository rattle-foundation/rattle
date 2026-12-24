#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Compare two benchmark files written by measure.py and name what moved past a limit.

    python3 tools/bench/compare.py BASE.json HEAD.json
    python3 tools/bench/compare.py BASE.json HEAD.json --limit 2.0 --proof-limit 10.0
    python3 tools/bench/compare.py BASE.json HEAD.json --markdown
    python3 tools/bench/compare.py BASE.json HEAD.json --json

Exit status: 0 when nothing moved by more than the limit (and no benchmark failed or is gone),
1 when something moved beyond the limit, failed or is gone (unless --allow-removed),
2 when an input file could not be read.

Standard library only; Python 3.9 or newer.
"""
import argparse
import json
import sys
from pathlib import Path

DEFAULT_LIMIT = 2.0        # percent change in instructions (builds and programs)
DEFAULT_PROOF_LIMIT = 10.0  # percent change in proof time (seconds)
DEFAULT_FALLBACK_LIMIT = 0  # absolute change in fallback count


def pct_change(base, head):
    """Percentage change from `base` to `head`, or None when base is 0 and head is non-zero."""
    if base == 0:
        return 0.0 if head == 0 else None
    return ((head - base) / base) * 100.0


def entry_ok(entry, field):
    return isinstance(entry, dict) and entry.get("status", "ok") == "ok" and isinstance(entry.get(field), (int, float))


def compare(base, head, limit=DEFAULT_LIMIT, proof_limit=DEFAULT_PROOF_LIMIT, fallback_limit=DEFAULT_FALLBACK_LIMIT):
    """Compare two commit result dicts.

    Returns a dict with:
      base_commit, head_commit, limits, moved, regressions, improvements, added, removed, failed.
    """
    moved = []
    added = []
    removed = []
    failed = []

    def check_metric(section, name, metric, b_val, h_val, pct_limit=None, abs_limit=None):
        delta = h_val - b_val
        pct = pct_change(b_val, h_val)
        if abs_limit is not None:
            exceeded = abs(delta) > abs_limit
        else:
            exceeded = True if pct is None else abs(pct) > pct_limit
        if not exceeded:
            return
        direction = "slower" if delta > 0 else "faster"
        if metric == "fallbacks":
            direction = "more" if delta > 0 else "fewer"
        moved.append({
            "section": section,
            "name": name,
            "metric": metric,
            "base": b_val,
            "head": h_val,
            "delta": round(delta, 3) if isinstance(delta, float) else delta,
            "pct": None if pct is None else round(pct, 2),
            "direction": direction,
            "regression": delta > 0,
        })

    for section, field, pct_lim in (("builds", "instructions", limit), ("programs", "instructions", limit)):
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
        if isinstance(b_ent.get("fallbacks"), int) and isinstance(h_ent.get("fallbacks"), int):
            check_metric("proofs", name, "fallbacks", b_ent["fallbacks"], h_ent["fallbacks"], abs_limit=fallback_limit)

    return {
        "base_commit": base.get("commit", "unknown"),
        "head_commit": head.get("commit", "unknown"),
        "limits": {"instructions_pct": limit, "proof_seconds_pct": proof_limit, "fallbacks": fallback_limit},
        "moved": moved,
        "regressions": [m for m in moved if m["regression"]],
        "improvements": [m for m in moved if not m["regression"]],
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
    pct = "new" if item["pct"] is None else f"{item['pct']:+.2f}%"
    return f"{pct} ({item['direction']})"


def render_text(report):
    """Plain-text report of everything that moved past a limit, failed, or was added/removed."""
    b_sha = str(report["base_commit"])[:12]
    h_sha = str(report["head_commit"])[:12]
    lim = report["limits"]
    lines = [
        f"bench compare: {b_sha} -> {h_sha} "
        f"(limits: instructions >{lim['instructions_pct']}%, proofs >{lim['proof_seconds_pct']}%, fallbacks >{lim['fallbacks']})"
    ]
    if report["moved"]:
        lines.append("")
        for m in report["moved"]:
            lines.append(
                f"  {m['section']}/{m['name']} ({m['metric']}): "
                f"{fmt_num(m['base'], m['metric'])} -> {fmt_num(m['head'], m['metric'])}  {fmt_delta(m)}"
            )
    else:
        lines.append("No metric moved by more than the limit.")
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
    else:
        lines.append("No metric moved by more than the limit.")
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
    ap.add_argument("--limit", type=float, default=DEFAULT_LIMIT, help=f"instruction percent threshold (default: {DEFAULT_LIMIT})")
    ap.add_argument("--proof-limit", type=float, default=DEFAULT_PROOF_LIMIT,
                    help=f"proof seconds percent threshold (default: {DEFAULT_PROOF_LIMIT})")
    ap.add_argument("--fallbacks-limit", type=int, default=DEFAULT_FALLBACK_LIMIT,
                    help=f"proof fallback count threshold (default: {DEFAULT_FALLBACK_LIMIT})")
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
    report = compare(base_data, head_data, limit=args.limit, proof_limit=args.proof_limit, fallback_limit=args.fallbacks_limit)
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
