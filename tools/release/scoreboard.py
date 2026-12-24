#!/usr/bin/env python3
"""scoreboard.py OLD.json NEW.json: the small table of old and new numbers for the notes of a release.

Each fact file has the same fixed keys (see facts/preview-3.template.json). A number is
{"value": N, "source": "where it comes from"} or null, and null prints as "not measured".
A worse number is called worse, in words. Exit code 2 means the input is malformed.
"""
import json
import sys

PAIRS = ["theorems", "test_programs"]
PACKAGES = ["build", "prove", "total"]
PROGRAMS = ["binary_trees", "wordcount", "sha256", "numbers", "sieve", "nbody", "sort", "matmul"]
BUILDS = ["linux_dev", "linux_release", "windows_dev", "windows_release"]
TOP = {"release", "date", "theorems", "test_programs", "vs_rust", "packages_of_others",
       "download_mb", "seconds_to_first_proof", "hello_build_seconds"}
FASTER, SLOWER = 0.95, 1.05
NOISE = 0.05  # times and ratios within 5 percent of each other count as the same


class Bad(Exception):
    pass


def cell(v, where):
    if v is None:
        return None
    if not isinstance(v, dict) or set(v) - {"value", "source"} or "value" not in v:
        raise Bad(f"{where}: expected null or {{\"value\": number, \"source\": text}}")
    n = v["value"]
    if isinstance(n, bool) or not isinstance(n, (int, float)) or n < 0:
        raise Bad(f"{where}: value is not a number")
    if not isinstance(v.get("source", ""), str) or not v.get("source"):
        raise Bad(f"{where}: a number needs a source")
    return n


def group(d, keys, where):
    if d is None:
        d = {}
    if not isinstance(d, dict) or set(d) - set(keys):
        raise Bad(f"{where}: unknown key {sorted(set(d) - set(keys)) if isinstance(d, dict) else d}")
    return {k: cell(d.get(k), f"{where}.{k}") for k in keys}


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError) as e:
        raise Bad(f"{path}: {e}")
    if not isinstance(d, dict) or set(d) - TOP:
        raise Bad(f"{path}: unknown key {sorted(set(d) - TOP) if isinstance(d, dict) else d}")
    for k in ("release", "date"):
        if not isinstance(d.get(k), str) or not d[k]:
            raise Bad(f"{path}: {k} is missing")
    try:
        return {
            "release": d["release"], "date": d["date"],
            "theorems": group(d.get("theorems"), ["passed", "total"], "theorems"),
            "test_programs": group(d.get("test_programs"), ["passed", "total"], "test_programs"),
            "vs_rust": group(d.get("vs_rust"), PROGRAMS, "vs_rust"),
            "packages": group(d.get("packages_of_others"), PACKAGES, "packages_of_others"),
            "download": cell(d.get("download_mb"), "download_mb"),
            "first_proof": cell(d.get("seconds_to_first_proof"), "seconds_to_first_proof"),
            "hello": group(d.get("hello_build_seconds"), BUILDS, "hello_build_seconds"),
        }
    except Bad as e:
        raise Bad(f"{path}: {e}")


def num(x):
    return f"{x:,.0f}" if float(x).is_integer() else f"{x:,.2f}".rstrip("0").rstrip(".")


def verdict(old, new, higher_better, tol):
    """'better', 'worse' or 'same', in words; None when a side is missing."""
    if old is None or new is None:
        return None
    if old == new or (tol and old and abs(new - old) <= tol * abs(old)):
        return "same"
    return "better" if (new > old) == higher_better else "worse"


def change(old, new, higher_better, tol, unit=""):
    v = verdict(old, new, higher_better, tol)
    if v is None:
        return "not measured" if old is None and new is None else "no comparison"
    if v == "same":
        return "same"
    pct = (new - old) / old * 100 if old else None
    return f"{v} ({pct:+.0f} %)" if pct is not None else v


def counts(old, new, key):
    """The change of a row `N of M`. Fewer things counted is never "same" or "better": the row says so."""
    a, b, ta, tb = old[key], new[key], old["total"], new["total"]
    if None in (a, b, ta, tb) or not ta or not tb:
        return change(None if a is None or not ta else a, None if b is None or not tb else b, True, 0)
    fa, fb = a / ta, b / tb
    if tb < ta:
        return f"worse ({num(ta - tb)} fewer counted)" if fb <= fa else f"no comparison ({num(ta - tb)} fewer counted)"
    if fa == fb:
        return "same" if ta == tb else f"better ({num(tb - ta)} more counted)"
    return "better" if fb > fa else "worse"


def slower_change(old, new):
    """The change of the row of slow programs. Both releases must have measured the same programs. More slow programs are
    worse, fewer are better; if as many are slow, the worst ratio decides."""
    a, b = ({k for k, r in v.items() if r is not None} for v in (old, new))
    if not a and not b:
        return "not measured"
    if a != b:
        return "no comparison" if not a or not b else "no comparison (other programs measured)"
    (sa, _, _, wa), (sb, _, _, wb) = worst(old), worst(new)
    if sa != sb:
        return "better" if sb < sa else "worse"
    return change(wa, wb, False, NOISE)


def frac(c):
    p, t = c["passed"], c["total"]
    return None if p is None or t in (None, 0) else p / t


def pair_text(c):
    p, t = c["passed"], c["total"]
    if p is None and t is None:
        return "not measured"
    if p is None or t is None:
        return "not measured"
    return f"{num(p)} of {num(t)}"


def rust_word(r):
    return "faster" if r < FASTER else "slower" if r > SLOWER else "level"


def rust_text(r):
    return "not measured" if r is None else f"{r:.2f} ({rust_word(r)})"


def secs(x):
    return "not measured" if x is None else f"{x:.1f} s" if x >= 1 else f"{x:.2f} s"


def table(rows):
    out = ["| " + " | ".join(rows[0]) + " |", "|---|---:|---:|---|"]
    return "\n".join(out + ["| " + " | ".join(r) + " |" for r in rows[1:]]) + "\n"


def count_text(c, key):
    return "not measured" if c[key] is None or c["total"] is None else f"{num(c[key])} of {num(c['total'])}"


def worst(v):
    """(slower count, measured count, worst program, worst ratio) of the eight programs; None when none is measured."""
    got = {k: r for k, r in v.items() if r is not None}
    if not got:
        return None
    k = max(got, key=got.get)
    return sum(1 for r in got.values() if r > SLOWER), len(got), k, got[k]


def render(old, new):
    o, n = old, new
    mb = lambda x: "not measured" if x is None else f"{x:,.0f} MB"
    full = [("What", o["release"], n["release"], "Change")]
    short = [full[0]]

    def add(label, a, b, ch, key=None, in_short=None):
        """key: the numbers behind the row; a row that neither release has measured stays out of the short table."""
        full.append((label, a, b, ch))
        if in_short and key is not None and any(v is not None for v in key):
            short.append((in_short, a, b, ch))

    for key, label in (("theorems", "Theorems passed"), ("test_programs", "Test programs passed")):
        add(label, pair_text(o[key]), pair_text(n[key]), counts(o[key], n[key], "passed"),
            (frac(o[key]), frac(n[key])), label)
    po, pn = o["packages"], n["packages"]
    for key, label in (("build", "Packages of others that build"), ("prove", "Packages of others that prove")):
        fo = None if po[key] is None or not po["total"] else po[key] / po["total"]
        fn = None if pn[key] is None or not pn["total"] else pn[key] / pn["total"]
        add(label, count_text(po, key), count_text(pn, key), counts(po, pn, key), (fo, fn), label if key == "prove" else None)
    add("Download, Linux", mb(o["download"]), mb(n["download"]), change(o["download"], n["download"], False, 0),
        (o["download"], n["download"]), None)
    add("Time to the first proof", secs(o["first_proof"]), secs(n["first_proof"]),
        change(o["first_proof"], n["first_proof"], False, NOISE), (o["first_proof"], n["first_proof"]), None)
    names = {"linux_dev": "Build of hello, Linux, dev", "linux_release": "Build of hello, Linux, release",
             "windows_dev": "Build of hello, Windows, dev", "windows_release": "Build of hello, Windows, release"}
    for k in BUILDS:
        add(names[k], secs(o["hello"][k]), secs(n["hello"][k]), change(o["hello"][k], n["hello"][k], False, NOISE),
            (o["hello"][k], n["hello"][k]), "Release build of hello, Windows" if k == "windows_release" else None)
    for k in PROGRAMS:
        a, b = o["vs_rust"][k], n["vs_rust"][k]
        add(f"`{k}`, time divided by Rust's", rust_text(a), rust_text(b), change(a, b, False, NOISE))
    wo, wn = worst(o["vs_rust"]), worst(n["vs_rust"])
    wt = lambda w: "not measured" if w is None else f"{w[0]} of {w[1]}, worst `{w[2]}` {w[3]:.2f}"
    if wo or wn:
        slower = ("Programs slower than Rust", wt(wo), wt(wn), slower_change(o["vs_rust"], n["vs_rust"]))
    # the short table keeps the order of the issue: counts, the slow programs, Windows build, first proof, download
    order = ["Theorems passed", "Test programs passed", "Packages of others that prove", "Programs slower than Rust",
             "Release build of hello, Windows", "Time to the first proof", "Download, Linux"]
    byname = {r[0]: r for r in short[1:]}
    if wo or wn:
        byname["Programs slower than Rust"] = slower
    for r in full[1:]:
        if r[0] in ("Time to the first proof", "Download, Linux") and any(x != "not measured" for x in r[1:3]):
            byname[r[0]] = r
    short = [full[0]] + [byname[k] for k in order if k in byname]
    note = "Below 0.95 is faster than Rust, 0.95 to 1.05 is level, above 1.05 is slower. Times within 5 percent of each other are called the same.\n"
    return (table(short) + "\n<details>\n<summary>The full table</summary>\n\n" + table(full) + "\n" + note + "\n</details>\n")


def main(argv):
    if len(argv) != 3:
        print("usage: scoreboard.py OLD.json NEW.json", file=sys.stderr)
        return 2
    try:
        old, new = load(argv[1]), load(argv[2])
    except Bad as e:
        print(f"scoreboard: {e}", file=sys.stderr)
        return 2
    sys.stdout.buffer.write(render(old, new).encode("utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
