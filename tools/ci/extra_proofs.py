#!/usr/bin/env python3
# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""An AnTT check that no other step of the job `antt-proofs` runs.

    python3 -B tools/ci/extra_proofs.py disk ANTT        # rattle/logic/linux/disk/tests/planted.py, every group

It runs from the root of the repository and needs the table of system calls and the reference mounts that
.github/scripts/recheck_proved.sh leaves behind, so it comes after that step. The groups are read from the tree, so a new
one is checked without a change here, and finding none is a failure.
"""
import ast
import os
import subprocess
import sys
from pathlib import Path

PLANTED = "rattle/logic/linux/disk/tests/planted.py"
def groups(root):
    """The names in planted.py's GROUPS. The file is read, not imported."""
    for node in ast.parse((root / PLANTED).read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "GROUPS" for t in node.targets):
            return [key.value for key in node.value.keys]
    raise ValueError(f"{PLANTED} has no GROUPS")


def main(argv, root=Path("."), run=subprocess.call):
    if len(argv) != 2 or argv[0] != "disk":
        print(__doc__, file=sys.stderr)
        return 2
    what, antt = argv[0], os.path.abspath(argv[1])
    todo = [[sys.executable, "-B", PLANTED, group, antt] for group in groups(root)]
    if not todo:
        print(f"extra_proofs: nothing to check for {what}", file=sys.stderr)
        return 1
    failed = []
    for command in todo:
        print("+ " + " ".join(command[1:]), flush=True)
        if run(command, cwd=root):
            failed.append(command[-2])
    if failed:
        print(f"extra_proofs: failed: {', '.join(failed)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
