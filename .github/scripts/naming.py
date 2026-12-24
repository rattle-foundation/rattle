#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Enforce NAMING.yaml: names follow Rust or plain English, never an invented name.

1. Each folder in stack/ and each rattle/bazel/*.bzl file is named only with
   words from NAMING.yaml's `words` list (split on - and _, trailing digits
   ignored, so http2 is http).
2. A name from the `retired` list appears in no tracked file but
   NAMING.yaml and the files its entry lists. A copyright line and a
   "Modified by" line, which the Apache License asks us to keep, do not count.
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from project_dir import PROJECT

ROOT = Path(__file__).resolve().parents[2]

# What the license asks us to keep: the copyright line and the "Modified by" line.
LICENSE_LINE = re.compile(r"Copyright \d{4}(?:-\d{4})? Open Rattle contributors|Modified by the Open Rattle contributors",
                          re.IGNORECASE)
# In every text LICENSE_LINE matches, in lower case.
LICENSE_WORDS = b"open rattle contributors"
# The only characters outside ASCII that `re.IGNORECASE` takes for an ASCII letter (i, i, s and k), in UTF-8.
ASCII_LOOKALIKES = tuple(c.encode() for c in "\u0130\u0131\u017f\u212a")


def entries(text, key):
    """The one-line JSON entries listed under the top-level `key:` of a YAML file."""
    found, inside = [], False
    for line in text.splitlines():
        if line and not line[0].isspace() and not line.startswith("#"):
            if inside:
                break
            inside = line.rstrip() == f"{key}:"
            continue
        if inside and line.strip().startswith("- {"):
            found.append(json.loads(line.strip()[2:]))
    if not found:
        raise ValueError(f"NAMING.yaml has no entries under {key}:")
    return found


def tracked(root):
    out = subprocess.run(["git", "-C", str(root), "ls-files", "-z"], check=True, capture_output=True).stdout
    return [p for p in out.decode().split("\0") if p]


def names_to_check(files):
    """(what, name) for each stack/ folder and each rattle/bazel/*.bzl file."""
    seen = set()
    for path in files:
        parts = path.split("/")
        if parts[0] == "stack" and len(parts) > 2 and parts[1] not in seen:
            seen.add(parts[1])
            yield f"stack/{parts[1]}/", parts[1]
        if len(parts) == 3 and parts[:2] == ["rattle", "bazel"] and parts[2].endswith(".bzl"):
            yield path, parts[2][:-4]


def quick_words(names):
    """The lower-case bytes one of which is in each file that can hold a name, or None if bytes cannot tell.

    LICENSE_WORDS is one of them, since taking a license line out can join the text around it into a name.
    """
    if all(name.isascii() and name.isprintable() for name in names):
        return [LICENSE_WORDS, *(name.lower().encode() for name in names)]
    return None


def may_hold_a_name(raw, words):
    """Whether a file's bytes need the exact search. False only if that search would find nothing."""
    if words is None or (not raw.isascii() and any(c in raw for c in ASCII_LOOKALIKES)):
        return True
    lowered = raw.lower()
    return any(word in lowered for word in words)


def searched_text(raw):
    """The text in which a name counts: none if it is not UTF-8, and without the license lines."""
    try:
        body = raw.decode("utf-8")
    except UnicodeDecodeError:
        return ""
    return LICENSE_LINE.sub("", body.replace("\r\n", "\n").replace("\r", "\n"))


def check(root, files):
    text = (root / PROJECT / "NAMING.yaml").read_text(encoding="utf-8")
    words = {entry["word"] for entry in entries(text, "words")}
    errors = []
    for what, name in names_to_check(files):
        for word in re.split(r"[-_]", name):
            if re.sub(r"\d+$", "", word) not in words:
                errors.append(f"{what}: the word {word!r} is not in NAMING.yaml's words list. Use Rust's word or a plain "
                              f"English one, never an invented name; if it is one, add an entry for it there")
    retired = entries(text, "retired")
    rules = [(re.compile(re.escape(entry["name"]), re.IGNORECASE), set(entry["kept_only_in"]))
             for entry in retired]
    any_name = re.compile("|".join(re.escape(entry["name"]) for entry in retired), re.IGNORECASE)
    quick = quick_words([entry["name"] for entry in retired])
    matches = [[] for _ in rules]
    for path in files:
        if path == f"{PROJECT}/NAMING.yaml" or all(path in kept for _, kept in rules):
            continue
        try:
            raw = (root / path).read_bytes()
        except (FileNotFoundError, IsADirectoryError):
            raw = b""
        body = searched_text(raw) if may_hold_a_name(raw, quick) else ""
        if not (any_name.search(path) or any_name.search(body)):
            continue
        for (pattern, kept), found in zip(rules, matches):
            if path not in kept and (pattern.search(path) or pattern.search(body)):
                found.append(path)
    # Report in the order of the retired names, then the order of the files.
    for entry, found in zip(retired, matches):
        name, instead = entry["name"], entry["instead"]
        errors.extend(f"{path}: uses the retired name {name!r}; use {instead} (NAMING.yaml)" for path in found)
    return errors


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if a name breaks NAMING.yaml")
    ap.parse_args(argv)
    errors = check(ROOT, tracked(ROOT))
    for e in errors:
        print(e, file=sys.stderr)
    if errors:
        return 1
    print("naming: every name follows NAMING.yaml")
    return 0


if __name__ == "__main__":
    sys.exit(main())
