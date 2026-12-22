# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""What the harness's programs share: the fixtures, their headers, and how each kernel is run."""

import hashlib
import os
import re
import subprocess
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORPUS = HERE.parent / "corpus"
ANTT_ROOT = HERE.parents[3] / "antt"
FIXTURES = ANTT_ROOT / "fixtures"
OWN = HERE.parent / "tests"
PRIM = OWN / "native" / "Prim.core.antt"
JUDGE_TESTS = ANTT_ROOT / "kernels" / "judge" / "tests"
TOOLS = Path(os.environ.get("ANTT_TOOLS", ANTT_ROOT / "target" / "release"))
# Files that a run makes and nobody keeps. In memory where the system has it: on a busy disk, making a folder takes longer
# than a kernel does.
SCRATCH = Path(os.environ.get("SCRATCH", "/dev/shm" if os.access("/dev/shm", os.W_OK) else tempfile.gettempdir()))
JOBS = int(os.environ.get("JOBS", "8"))
SECONDS = 120

HEADER = re.compile(r"-- expect: (?:(accept)|reject \[(\w+)\] ?(.*))$")
# A test of the native extensions says of which module its operations are: `over` that of the extensions, which antt-core has built in and this
# kernel reads from PRIM, or its `own`, which nothing but this kernel reads
NATIVES = re.compile(r"^-- natives: (over|own)$", re.M)
# What the kernel prints of the items that it refuses, as it goes through the file with `--library`
PRINTS = re.compile(r"^-- prints: (.*)$", re.M)
AXIOM = re.compile(r'^axiom +("[^"\n]*"|[^\s{:]+)', re.M)


def fixture_files():
    """Every core text that the comparison is over, sorted."""
    files = []
    for tree in ("accept", "reject"):
        files += (FIXTURES / tree).rglob("*.core.antt")
        files += (OWN / tree).glob("*.core.antt")
        files += (OWN / "native" / tree).glob("*.core.antt")
    files += (OWN / "library").glob("*.core.antt")
    files += JUDGE_TESTS.glob("*.core.antt")
    return sorted(files)


def name_of(path):
    """The file's name in the tables: its path below antt/, or below examples/kernel/ for this kernel's own tests."""
    path = Path(path).resolve()
    return str(path.relative_to(HERE.parent if path.is_relative_to(OWN) else ANTT_ROOT))


def path_of(name):
    return (HERE.parent if name.startswith("tests/") else ANTT_ROOT) / name


def area_of(name):
    parts = name.split("/")
    if parts[1] in ("native", "library"):
        return parts[1]
    return {"fixtures": parts[2], "tests": "own"}.get(parts[0], "judge-tests")


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def header_of(text):
    """`accept`, `reject KIND ITEM`, or `none` where the file states no verdict."""
    found = HEADER.match(text.split("\n", 1)[0].strip())
    if not found:
        return "none"
    if found[1]:
        return "accept"
    return f"reject {found[2]} {found[3].strip() or '-'}"


def run(command, env=None, seconds=SECONDS):
    """(exit status, output, seconds). Status 124: it was stopped at the time limit."""
    start = time.monotonic()
    try:
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env, timeout=seconds)
        status, out = done.returncode, done.stdout
    except subprocess.TimeoutExpired as stopped:
        status, out = 124, stopped.stdout or b""
    return status, out.decode("utf-8", "replace"), time.monotonic() - start


def axioms_flag(text):
    names = [name.strip('"') for name in AXIOM.findall(text)]
    return ["--allow-axioms", ",".join(names)] if names else []


def antt_verdict(path, text):
    """What `antt check` says, with an empty cache of its own."""
    with tempfile.TemporaryDirectory(prefix="antt-cache-", dir=SCRATCH) as cache:
        env = {"PATH": "/usr/bin:/bin", "ANTT_CACHE_DIR": cache}
        command = [str(TOOLS / "antt"), "check", "--no-cache", *axioms_flag(text), str(path)]
        status, out, seconds = run(command, env)
    if status == 0:
        return "accept", seconds, out
    if status == 1:
        kinds = re.findall(r"^rejected \[(\w+)\]", out, re.M)
        return f"reject {kinds[-1] if kinds else '?'}", seconds, out
    return ("limit" if status in (3, 124) else f"fault {status}"), seconds, out


# `antt-core: "FILE": ITEM: LINE:COLUMN: KIND: words`; ITEM is absent before any definition
CORE_LINE = re.compile(r'^antt-core: "[^\n]*?\.core\.antt": (?:(.*?): )?\d+:\d+: (\w+):', re.M)


def natives_of(text):
    found = NATIVES.search(text)
    return found[1] if found else None


def core_verdict(kernel, path, text):
    """What `antt-core` with this kernel alone says."""
    natives = ["--allow-native-ext", "nat,list,char,string"] if natives_of(text) else []
    command = [str(TOOLS / "antt-core"), "--kernel", kernel, *axioms_flag(text), *natives, str(path)]
    status, out, seconds = run(command, {"PATH": "/usr/bin:/bin"})
    if status == 0:
        return ("accept" if out.rstrip().endswith("passed") else "fault 0"), seconds, out
    if status == 1:
        found = CORE_LINE.search(out)
        return (f"reject {found[2]} {found[1] or '-'}" if found else "reject ? -"), seconds, out
    return ("limit" if status in (3, 124) else f"fault {status}"), seconds, out


def verdicts(path, text):
    """The three reference verdicts of one file, in the order antt, new, proved, and the seconds they took."""
    natives = natives_of(text)
    if PRINTS.search(text):
        return ["none"] * 3, [0] * 3, [""] * 3
    if natives:
        # `antt check` enables no extension in a core file
        two = [core_verdict(kernel, path, text) if natives == "over" else ("none", 0, "") for kernel in ("new", "proved")]
        return ["none"] + [v for v, _, _ in two], [0] + [s for _, s, _ in two], [""] + [o for _, _, o in two]
    three = [antt_verdict(path, text), core_verdict("new", path, text), core_verdict("proved", path, text)]
    return [v for v, _, _ in three], [s for _, s, _ in three], [o for _, _, o in three]


def yes(verdict):
    return verdict == "accept"


def disagree(three):
    """Whether the three verdicts differ in what matters: one says yes and another does not."""
    return len({yes(v) for v in three if v != "none"}) > 1


def in_parallel(function, items, jobs=JOBS):
    """`function` over `items`, in order, in processes."""
    items = list(items)
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        yield from pool.map(function, items, chunksize=max(1, min(32, len(items) // (jobs * 8))))


def read_table(path):
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    names = lines[0].split("\t")
    return [dict(zip(names, line.split("\t"))) for line in lines[1:]]


def write_table(path, names, rows):
    lines = ["\t".join(names)] + ["\t".join(str(row[n]) for n in names) for row in rows]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
