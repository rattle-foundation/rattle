#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Make the library MIR for rattle interpret once, from sources matching the package."""
import argparse
import os
import subprocess
import time
from pathlib import Path

# The crates of the package's build script and their direct dependencies (library/*/BUILD.bazel).
LIBRARIES = {"core": (), "os": ("core",), "access": ("core", "os"), "heap": ("core", "access", "os"),
             "global": ("core",), "alloc": ("core", "global"), "std": ("core", "access", "alloc", "global", "heap", "os")}


def compiler(build):
    return build.with_name("rattle.exe" if os.name == "nt" else "rattle")


def standard_library(build):
    return Path(os.environ.get("RATTLE_STD") or build.parent / "std").resolve()


def command(build, name, source, output):
    """Use the package's interfaces, and the same checks and casts as build for the program."""
    args = [str(compiler(build)), "mir", "--library-crates", ",".join(LIBRARIES), "--crate-name", name, "--output", str(output)]
    std = standard_library(build)
    if name not in LIBRARIES:
        args += ["--checks", name, "--lossy-casts", name]
    for dep in LIBRARIES.get(name, ("core", "std")):
        args += ["--interface", str(std / f"{dep}.rti"), "--codegen-interface", str(std / f"{dep}.rtc")]
    return args + [str(source)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rattle", type=Path, required=True, help="the package's build.sh or build.cmd")
    parser.add_argument("--sources", type=Path, required=True, help="rattle/ at the commit printed by rattle --version")
    parser.add_argument("--out", type=Path, required=True, help="a new folder for the seven .rtm files")
    parser.add_argument("--timeout", type=float, help="seconds for all the crates together (exit 124 on timeout)")
    args = parser.parse_args()
    deadline = time.monotonic() + args.timeout if args.timeout is not None else None
    args.out.mkdir(parents=True)
    for name in LIBRARIES:
        source = Path("library", name, "src", "lib.rt")
        cmd = command(args.rattle.resolve(), name, source, args.out.resolve() / f"{name}.rtm")
        remaining = deadline - time.monotonic() if deadline is not None else None
        if remaining is not None and remaining <= 0:
            raise SystemExit(124)
        try:
            subprocess.run(cmd, cwd=args.sources, check=True, timeout=remaining)
        except subprocess.TimeoutExpired:
            # run() has killed and waited for the compiler, not just the script that started it.
            raise SystemExit(124) from None


if __name__ == "__main__":
    main()
