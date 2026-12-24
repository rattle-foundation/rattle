#!/usr/bin/env python3
# Copyright 2026 The Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Keep the repository root and stack/ crate list from growing by accident.

Both allowed lists live in one small file (LAYOUT.yaml under project_dir.PROJECT):
- `root`: tracked files and folders at the repository root.
- `stack_crates`: crates in `stack/`.

A folder in `stack/` counts as a crate when it is listed in `stack/test.sh`'s
`CRATES=(...)` (the same convention `tools/ci/stack_scope.py` uses) or holds a
tracked `Cargo.toml`, `Rattle.json`, `BUILD.bazel`, or `src/` directory directly
inside it. Non-crate tool/helper folders such as `stack/cargo-rattle/` and
`stack/cloud/` are not counted as crates.

Only git-tracked files (`git ls-files -z`) are checked, so local build outputs
and scratch folders never cause failures. Stale entries in either list are also
reported so removed items do not leave silent slots behind.

    python3 -B .github/scripts/repo_layout.py
"""
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from project_dir import PROJECT  # noqa: E402

LAYOUT_FILE = "LAYOUT.yaml"
CRATE_MARKERS = {"Cargo.toml", "Rattle.json", "BUILD.bazel"}
CRATE_DIRS = {"src"}
ROOT_WHERE = (
    "put docs under docs/, scripts or helpers under tools/ or .github/scripts/, "
    "language code under rattle/, antt/, or stack/, or model files under the "
    "matching *-model/ folder"
)


def parse_layout(text):
    """Return (root_entries, stack_crates, problems) from LAYOUT.yaml text."""
    lists = {"root": [], "stack_crates": []}
    section = None
    problems = []
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not raw[0].isspace():
            key = line.split(":", 1)[0].strip()
            section = key if key in lists else None
            continue
        if section is not None:
            m = re.match(r"^  - (\S+)$", line)
            if not m:
                problems.append(f"{PROJECT}/{LAYOUT_FILE}:{lineno}: invalid list entry {raw.strip()!r}")
                continue
            lists[section].append(m.group(1))
    for key, values in lists.items():
        seen, dups = set(), set()
        for value in values:
            if value in seen:
                dups.add(value)
            seen.add(value)
        for dup in sorted(dups):
            problems.append(f"{PROJECT}/{LAYOUT_FILE}: duplicate entry {dup!r} under {key}")
    return set(lists["root"]), set(lists["stack_crates"]), problems


def tracked(root):
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], check=True, capture_output=True).stdout
    return [p for p in out.decode("utf-8").split("\0") if p]


def actual_root(files):
    """Return (root_names, root_dirs) from tracked paths."""
    names, dirs = set(), set()
    for path in files:
        head, sep, _ = path.partition("/")
        if head:
            names.add(head)
            if sep:
                dirs.add(head)
    return names, dirs


def stack_crates_from_test_sh(root):
    path = root / "stack" / "test.sh"
    if not path.is_file():
        return set()
    text = path.read_text(encoding="utf-8")
    m = re.search(r"^CRATES=\(\n(.*?)^\)", text, re.M | re.S)
    if not m:
        return set()
    return {row[0] for row in re.findall(r'^\s*"([\w-]+):(\w+):([\w,]*)"', m.group(1), re.M)}


def actual_stack_crates(root, files):
    found = stack_crates_from_test_sh(root)
    for path in files:
        parts = path.split("/")
        if len(parts) < 3 or parts[0] != "stack":
            continue
        name, child = parts[1], parts[2]
        if (len(parts) == 3 and child in CRATE_MARKERS) or (len(parts) >= 4 and child in CRATE_DIRS):
            found.add(name)
    return found


def check(root, files=None):
    layout_path = root / PROJECT / LAYOUT_FILE
    if not layout_path.is_file():
        return [f"{PROJECT}/{LAYOUT_FILE}: missing"]
    allowed_root, allowed_crates, problems = parse_layout(layout_path.read_text(encoding="utf-8"))
    if files is None:
        files = tracked(root)

    root_names, root_dirs = actual_root(files)
    for name in sorted(root_names - allowed_root):
        kind = "folder" if name in root_dirs else "file"
        problems.append(
            f"root {kind} '{name}' is not listed in {PROJECT}/{LAYOUT_FILE}; "
            f"{ROOT_WHERE}, or add '{name}' to `root:` in a pull request explaining why it belongs at the root"
        )
    for name in sorted(allowed_root - root_names):
        problems.append(
            f"{PROJECT}/{LAYOUT_FILE}: root entry '{name}' is listed but no longer tracked in the root; remove it"
        )

    crates = actual_stack_crates(root, files)
    for name in sorted(crates - allowed_crates):
        problems.append(
            f"stack/{name}/ is a new crate not listed in {PROJECT}/{LAYOUT_FILE}; "
            f"a new crate in stack/ must be named in an issue first, then added to `stack_crates:` "
            f"(and to stack/test.sh) in the pull request that adds it"
        )
    for name in sorted(allowed_crates - crates):
        problems.append(
            f"{PROJECT}/{LAYOUT_FILE}: stack crate '{name}' is listed but no longer present in stack/; remove it"
        )
    return problems


def main():
    root = Path(__file__).resolve().parents[2]
    problems = check(root)
    for line in problems:
        print(line, file=sys.stderr)
    if not problems:
        print("repo-layout: root folder and stack/ stay within their lists")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
