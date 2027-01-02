#!/usr/bin/env python3
# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""Two AnTT checks that no other step of the job `antt-proofs` runs.

    python3 -B tools/ci/extra_proofs.py disk ANTT        # rattle/logic/linux/disk/tests/planted.py, every group
    python3 -B tools/ci/extra_proofs.py win-model ANTT   # every AnTT library of win-model/

Both run from the root of the repository. `disk` needs the table of system calls and the reference mounts that
.github/scripts/recheck_proved.sh leaves behind, so it comes after that step. The groups and the libraries are read from
the tree, so a new one is checked without a change here, and finding none is a failure.
"""
import ast
import json
import os
import subprocess
import sys
from pathlib import Path

PLANTED = "rattle/logic/linux/disk/tests/planted.py"
# The x86 model mounts AnTT's libraries through this link (x86-model/env.sh makes it too), and win-call mounts the model.
LINK = "x86-model/antt.lib"


def groups(root):
    """The names in planted.py's GROUPS. The file is read, not imported."""
    for node in ast.parse((root / PLANTED).read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "GROUPS" for t in node.targets):
            return [key.value for key in node.value.keys]
    raise ValueError(f"{PLANTED} has no GROUPS")


def libraries(root):
    """The source folder of every AnTT project under win-model/."""
    found = []
    for project in sorted(root.glob("win-model/*/antt/antt-project.json")):
        src = json.loads(project.read_text(encoding="utf-8")).get("src", ".")
        found.append((project.parent / src).relative_to(root).as_posix())
    return found


def commands(root, what, antt):
    if what == "disk":
        return [[sys.executable, "-B", PLANTED, group, antt] for group in groups(root)]
    return [[antt, "check", "--no-cache", folder] for folder in libraries(root)]


def main(argv, root=Path("."), run=subprocess.call):
    if len(argv) != 2 or argv[0] not in ("disk", "win-model"):
        print(__doc__, file=sys.stderr)
        return 2
    what, antt = argv[0], os.path.abspath(argv[1])
    todo = commands(root, what, antt)
    if not todo:
        print(f"extra_proofs: nothing to check for {what}", file=sys.stderr)
        return 1
    if what == "win-model" and not os.path.lexists(root / LINK):
        os.symlink(os.path.join("..", "antt", "lib"), root / LINK, target_is_directory=True)
    failed = []
    for command in todo:
        print("+ " + " ".join(command[1:] if what == "disk" else command), flush=True)
        if run(command, cwd=root):
            failed.append(command[-2] if what == "disk" else command[-1])
    if failed:
        print(f"extra_proofs: failed: {', '.join(failed)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
