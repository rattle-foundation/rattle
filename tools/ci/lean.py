#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Builds one Lean model the way its own folder says: `lake build` in the folder that holds its lakefile.

    python3 tools/ci/lean.py x86-model        # also: arm64-model ptx-model win-model

Lean itself is installed by .github/actions/lean (the release archive, checked by sha256). This script only picks
the folder and runs `lake build`, so that a person can do the same by hand. A model's `lean-toolchain` file must name
the version that `lean --version` prints: otherwise lake would try to download another toolchain through elan.
Standard library only.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# model -> the folder to run `lake build` in. x86-model's own lakefile builds its four packages.
FOLDERS = {"x86-model": ".", "arm64-model": ".", "ptx-model": ".", "win-model": "win-user/lean"}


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
    folder = Path(root) / model / FOLDERS[model]
    want, have = toolchain(folder), installed(runner)
    if want != have:
        raise SystemExit(f"{folder} wants Lean {want}, and {have} is installed")
    return runner(["lake", "build"], cwd=folder).returncode


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    sys.exit(build(sys.argv[1]))
