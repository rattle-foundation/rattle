#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""The test targets with the tag `manual` that no part of the whole run reaches, against the list that gives the reason for each.

    python3 tools/ci/manual_tests.py check [--root rattle] [--bazel bazel]

A `select` in this workspace must name a local `config_setting` or `//conditions:default`. The query that decides whether
a test always builds a crate can see an edge to a setting. A direct platform constraint looks like an ordinary dependency.

`bazel test //...` skips a target with `manual`, so a test that is marked so is run by nobody unless a pattern names it. The whole
run takes `//compiler:proved`, `//compiler:verdicts` and `//...`; the first two reach the theorem tests and the verdicts, which are
`manual` on purpose. Every other `manual` test is in `rattle/tests/manual-tests.txt` with the reason and a word: `run` (the whole run
names it, from the file) or `red` (it is known to fail and is left out of the count, with the reason). A `manual` test that is not in
the file, or a line of the file for a target that is no longer `manual` or no longer exists, fails this check: a test cannot be
forgotten without a word, and the file cannot go stale.

`bazel query` builds nothing. Standard library only.
"""
import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

LIST = "tests/manual-tests.txt"
WHOLE_RUN = "//compiler:proved + //compiler:verdicts"
QUERY = ('attr(tags, "\\bmanual\\b", tests(//...)) except tests(%s) except kind(".*_test rule", deps(%s))' % (WHOLE_RUN, WHOLE_RUN))


def bazel_query(expr, cwd, bazel="bazel"):
    done = subprocess.run([bazel, "query", expr, "--keep_going", "--noshow_progress", "--output=label"], cwd=cwd,
                          capture_output=True, text=True)
    if done.returncode not in (0, 3):  # 3: some package did not load, the labels that did are still answered
        raise RuntimeError(f"bazel query failed in {cwd} (exit {done.returncode}): {done.stderr[-600:]}")
    return {line.strip() for line in done.stdout.splitlines() if line.startswith("//")}


def read_list(path):
    """{label: (reason, word)}; a line that is not `label | reason | run-or-red` is an error, never skipped."""
    rows, problems = {}, []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        if len(parts) != 3 or not parts[0].startswith("//") or not parts[1] or parts[2] not in ("run", "red"):
            problems.append(f"{path}:{number}: want `//label | reason | run` or `| red`, got: {line}")
        elif parts[0] in rows:
            problems.append(f"{path}:{number}: {parts[0]} is listed twice")
        else:
            rows[parts[0]] = (parts[1], parts[2])
    return rows, problems


def check(root, query=bazel_query, bazel="bazel"):
    """The lines to print, empty when the list and Bazel agree."""
    rows, problems = read_list(Path(root) / LIST)
    found = query(QUERY, root, bazel)
    if not found:
        problems.append("bazel named no manual test at all: the query is broken, not the tree")
    for label in sorted(found - set(rows)):
        problems.append(f"{label} is `manual`, no part of the whole run reaches it and {LIST} gives no reason: add a line")
    for label in sorted(set(rows) - found):
        problems.append(f"{LIST} lists {label}, which is not a `manual` test that the whole run misses: take the line out")
    return problems


def select_problems(lines):
    """Read the rules after macro expansion. Only a key matters, not a constraint used as an attribute value."""
    settings = {"//conditions:default"}
    uses = set()
    seen = False
    for line in lines:
        rule = json.loads(line)["rule"]
        seen = True
        if rule["ruleClass"] == "config_setting":
            settings.add(rule["name"])
        for attr in rule.get("attribute", ()):
            if attr["type"] == "SELECTOR_LIST":
                for part in attr["selectorList"]["elements"]:
                    for entry in part["entries"]:
                        uses.add((entry["label"], rule["name"], attr["name"]))
    if not seen:
        raise RuntimeError("bazel named no rules when checking select keys")
    problems = []
    for key, target, attr in sorted(uses):
        if key in settings:
            continue
        problems.append(f"{target}, {attr}: select key {key} is not a config_setting in this workspace; "
                        "wrap a platform constraint in config_setting(constraint_values = [...])")
    return problems


def check_selects(root, bazel):
    # The full answer is tens of MB. Read one rule at a time, only after the query succeeded.
    with tempfile.TemporaryFile() as rules:
        done = subprocess.run([bazel, "query", 'kind(" rule$", //...)', "--noshow_progress", "--output=streamed_jsonproto",
                               "--noproto:flatten_selects", "--noproto:default_values", "--noproto:rule_inputs_and_outputs"],
                              cwd=root, stdout=rules, stderr=subprocess.PIPE, text=True)
        if done.returncode:
            raise RuntimeError(f"bazel query for select keys failed in {root} (exit {done.returncode}): {done.stderr[-600:]}")
        rules.seek(0)
        return select_problems(rules)


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["check"])
    ap.add_argument("--root", default="rattle")
    ap.add_argument("--bazel", default="bazel")
    args = ap.parse_args(argv)
    problems = check(args.root, bazel=args.bazel)
    problems.extend(check_selects(args.root, args.bazel))
    for p in problems:
        print(p)
    print(f"manual-tests: {'ok' if not problems else str(len(problems)) + ' problem(s)'}")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
