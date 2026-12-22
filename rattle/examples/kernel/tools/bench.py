# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""How long this kernel and the two Rust kernels take, and how much memory.

    python3 tools/bench.py KERNEL [--texts FOLDER] [--runs N]

FOLDER is one that `tools/library.py --texts` has filled from `antt/lib`. One job at a time. It prints the median of the runs, of the processor time and
of the time on the clock, and the most memory of any process. On a busy machine only the processor time tells much.
"""

import argparse
import os
import resource
import statistics
import subprocess
import time
from pathlib import Path

import fixtures as f

LIBRARY = ["std.Sorted", "std.Former", "solver.Order", "native.Bits"]
AXIOMS = "Prim.Axiom.lem,Prim.Axiom.ac"


def measured(command):
    """(processor seconds, seconds, MB, status) of one process."""
    start = time.monotonic()
    process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_CORE, (0, 0)))
    _, status, usage = os.wait4(process.pid, 0)
    process.returncode = os.waitstatus_to_exitcode(status)
    return usage.ru_utime + usage.ru_stime, time.monotonic() - start, usage.ru_maxrss / 1024, process.returncode


def below(module, order):
    """The module's file after those of the modules that it rests on, which are a part of the ones before it."""
    import library

    needed, texts = set(), {p.name.removesuffix(".core.antt"): p for p in order}

    def visit(name):
        if name not in needed:
            needed.add(name)
            for x in set(library.QUOTED.findall(texts[name].read_text(encoding="utf-8"))):
                while "." in x:
                    x = x.rsplit(".", 1)[0]
                    if x in texts:
                        visit(x)
                        break

    visit(module)
    return [str(p) for p in order if p.name.removesuffix(".core.antt") in needed]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("kernel")
    parser.add_argument("--texts", metavar="FOLDER")
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()

    core = str(f.TOOLS / "antt-core")
    accepted = [p for p in f.fixture_files() if "accept" in p.parts and f.FIXTURES in p.parents]
    single = lambda command: [[*command, *f.axioms_flag(p.read_text(encoding="utf-8")), str(p)] for p in accepted]
    inputs = [("fixtures/accept", single([args.kernel]), single([core, "-j", "1", "--kernel", "new"]), single([core, "-j", "1", "--kernel", "proved"]))]
    if args.texts:
        order = [Path(p) for p in (Path(args.texts) / "order").read_text().split()]
        prim = str(Path(args.texts) / "Prim.core.antt")
        for module in [*LIBRARY, "antt/lib"]:
            files = [str(p) for p in order] if module == "antt/lib" else below(module, order)
            rust = lambda kernel: [[core, "-j", "1", "--kernel", kernel, "--allow-axioms", AXIOMS, "--allow-native-ext", "nat,list,char,string", *files]]
            ours = [[args.kernel, "--allow-axioms", AXIOMS, "--allow-native-ext", "nat,char,string", "--library", prim, *files]]
            inputs.append((module, ours, rust("new"), rust("proved")))

    print(f"load {os.getloadavg()[0]:.0f}, median of {args.runs}: processor seconds / seconds / MB, and `!` where a file was not accepted")
    print(f"{'':18}{'this kernel':>26}{'antt-core new':>26}{'antt-core proved':>26}")
    for name, *three in inputs:
        cells = []
        for commands in three:
            runs = []
            for _ in range(args.runs):
                each = [measured(command) for command in commands]
                runs.append((sum(e[0] for e in each), sum(e[1] for e in each), max(e[2] for e in each), any(e[3] for e in each)))
            cpu, clock, memory = (statistics.median(r[k] for r in runs) for k in range(3))
            cells.append(f"{cpu:.2f} / {clock:.2f} / {memory:.0f}{' !' if runs[0][3] else ''}")
        print(f"{name:18}" + "".join(f"{cell:>26}" for cell in cells), flush=True)


if __name__ == "__main__":
    main()
