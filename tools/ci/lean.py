#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Builds one Lean model the way its own folders say: `lake build` in each folder that holds a lakefile of it.

    python3 tools/ci/lean.py x86-model        # also: arm64-model ptx-model win-model

Lean itself is installed by .github/actions/lean (the release archive, checked by sha256). For arm64-model,
a successful build is followed by the Darwin byte-load probe and the tiny source and image
check. Both use local test data. Neither runs a Mac executable.
A model's `lean-toolchain` file must name
the version that `lean --version` prints: otherwise lake would try to download another toolchain through elan.
Standard library only.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# model -> the folders to run `lake build` in, in this order. x86-model's own lakefile builds its four packages.
# win-call imports the Lean of win-user and of x86-model/x86, so plan.py selects win-model for a change there too.
FOLDERS = {"x86-model": (".",), "arm64-model": (".",), "ptx-model": (".",),
           "win-model": ("win-user/lean", "win-load/lean", "win-call/lean")}


def toolchain(folder):
    text = (Path(folder) / "lean-toolchain").read_text(encoding="utf-8").strip()
    m = re.fullmatch(r"leanprover/lean4:v(\d+\.\d+\.\d+)", text)
    if not m:
        raise SystemExit(f"{folder}/lean-toolchain says {text!r}, which is not a plain release")
    return m.group(1)


def installed(runner=subprocess.run):
    out = runner(["lean", "--version"], capture_output=True, text=True).stdout
    m = re.search(r"version (\d+\.\d+\.\d+)", out)
    return m.group(1) if m else None


def build(model, root=ROOT, runner=subprocess.run):
    if model not in FOLDERS:
        raise SystemExit(f"{model} is not a Lean model that CI knows ({', '.join(sorted(FOLDERS))})")
    for sub in FOLDERS[model]:
        folder = Path(root) / model / sub
        want, have = toolchain(folder), installed(runner)
        if want != have:
            raise SystemExit(f"{folder} wants Lean {want}, and {have} is installed")
        status = runner(["lake", "build"], cwd=folder).returncode
        if not status and model == "arm64-model":
            status = runner(["lake", "env", "lean", "--run", "darwin/probes/digit_pair_controls.lean"], cwd=folder).returncode
        if status:
            return status
    if model != "arm64-model":
        return 0
    status = runner(["lake", "env", "lean", "--run", "darwin/probes/inline_read.lean"], cwd=folder).returncode
    if status:
        return status
    return runner([sys.executable, "-B", "darwin/probes/tiny_image.py", "--example"], cwd=folder).returncode


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sys.exit(build(sys.argv[1]))
