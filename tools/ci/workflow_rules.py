#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""The rules that every workflow file keeps, read from the text, no YAML library.

    python3 tools/ci/workflow_rules.py [FILE ...]      # no files: .github/workflows/*.yml

1. Every action is pinned to a full commit, with its version in a comment.
2. `permissions: {}` at the top; no write permission except where WRITES allows it.
3. No `pull_request_target` and no `workflow_run`: they run with secrets beside code
   that a stranger wrote.
4. No secret is read in a workflow that a pull request starts.
5. No self-hosted runner in a workflow that a pull request starts.
6. Every job has `timeout-minutes`; every workflow has a `concurrency` group.
7. Every checkout says `persist-credentials: false`.
8. No `run:` script contains `${{ github.event... }}` or `${{ github.head_ref }}`: text
   that a pull request author chose must reach a script through `env:`.
9. A job that holds a write permission (except `security-events`, the upload of code scanning), in a workflow that a pull request can start, has an
   `if:` that holds one exact guard (`github.event_name != 'pull_request'`, or `== 'schedule'`, `'workflow_dispatch'`, `'push'`) as a whole
   `&&` term, and no `||`, `!(` or comment. Every `permissions:` is `{}` or a block, never `write-all` or an inline map.
10. The composite actions in `.github/actions/` keep rules 1, 7 and 8 (no `inputs.`, `inputs[` or `format(` inside a script), and every `run:` step of one names its `shell:`.

zizmor and actionlint find more; this keeps the few rules that this repository
depends on even where those tools are not installed, and each rule has a test.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# workflow file -> write permissions it may hold
WRITES = {
    "codeql.yml": {"security-events"},
    "dependency-review.yml": set(),
    # the lanes that run by themselves open or update one issue when they are red (tools/ci/lanes.py)
    "nightly.yml": {"issues"},
    "platforms.yml": {"issues"},
    "stack-cloud.yml": {"issues"},
    "tasks.yml": {"issues"},
}
# The terms of an `if:` that keep a job away from a pull request, each in this exact spelling, joined to the rest by `&&` only.
GUARDS = {"github.event_name != 'pull_request'", "github.event_name == 'schedule'", "github.event_name == 'workflow_dispatch'",
          "github.event_name == 'push'"}
USES = re.compile(r"^\s*-?\s*uses:\s*(\S+)(.*)$")
PIN = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
WRITE = re.compile(r"""^\s+([\w-]+):\s*["']?write["']?\s*(#.*)?$""")
# `permissions:` with a value on the same line: only `{}` is allowed; anything else (write-all, an inline map) hides a permission.
PERMISSIONS_INLINE = re.compile(r"^\s*permissions:[ \t]*(\S[^#\n]*?)[ \t]*(#.*)?$")
NO_TOKEN = re.compile(r"persist-credentials:\s*false")
UNTRUSTED = re.compile(r"\$\{\{\s*(github\.event\.|github\.head_ref)")
# In a composite action's script: an input, however it is spelled, and format(), which can carry one in.
INPUT_IN_SCRIPT = re.compile(r"\$\{\{(?:(?!\}\}).)*?(\binputs\b|\bformat\s*\()")


def balanced(text):
    """Every bracket closes, in order, outside of quoted text."""
    stack = []
    for ch in re.sub(r"'[^']*'", "''", text):
        if ch in "([":
            stack.append(ch)
        elif ch in ")]":
            if not stack or stack.pop() != {")": "(", "]": "["}[ch]:
                return False
    return not stack


def guarded(condition):
    """True if this `if:` text holds an exact guard against pull requests and nothing that could undo it:
    no `||`, no `!(`, no comment, and the guard is one whole `&&` term."""
    text = " ".join(condition.split())
    whole = re.fullmatch(r"\$\{\{\s*(.*?)\s*\}\}", text)
    if whole:
        text = whole.group(1)
    # text around `${{ }}` makes the whole condition a non-empty string, which is true: nothing of it may be left
    if "${{" in text or "}}" in text:
        return False
    if "||" in text or re.search(r"!\s*\(", text) or "#" in text:
        return False
    terms = [term.strip() for term in text.split("&&")]
    if not all(balanced(term) for term in terms):
        return False
    return any(term in GUARDS for term in terms)


def top_level(text):
    """Keys at column 0 and the text of their blocks."""
    keys = {}
    current = None
    for line in text.splitlines():
        m = re.match(r"([A-Za-z0-9_-]+):(.*)$", line)
        if m:
            current = m.group(1)
            keys[current] = [m.group(2).strip()]
        elif current is not None:
            keys[current].append(line)
    return keys


def triggers(text):
    block = top_level(text).get("on") or [""]
    first = block[0]
    if first.startswith("["):
        return set(re.split(r"[\s,\[\]]+", first)) - {""}
    if first:
        return {first}
    return set(re.findall(r"^  ([a-z_]+):", "\n".join(block[1:]), re.M))


def jobs(text):
    found, current, in_jobs = {}, None, False
    for line in text.splitlines():
        top = re.match(r"([A-Za-z0-9_-]+):", line)
        if top:
            in_jobs, current = top.group(1) == "jobs", None
            continue
        if not in_jobs:
            continue
        job = re.fullmatch(r"  ([A-Za-z0-9_-]+):\s*(?:#.*)?", line)
        if job:
            current = found.setdefault(job.group(1), [])
        elif current is not None:
            current.append(line)
    return found


def run_blocks(text):
    """(line number, text) of every `run:` script."""
    lines = text.splitlines()
    out, i = [], 0
    while i < len(lines):
        m = re.match(r"^(\s*)(?:-\s+)?run:\s*(.*)$", lines[i])
        if not m:
            i += 1
            continue
        indent, rest = len(m.group(1)), m.group(2)
        if rest[:1] in ("|", ">"):
            j, body = i + 1, []
            while j < len(lines) and (not lines[j].strip() or len(lines[j]) - len(lines[j].lstrip()) > indent):
                body.append(lines[j])
                j += 1
            out.append((i + 1, "\n".join(body)))
            i = j
        else:
            out.append((i + 1, rest))
            i += 1
    return out


def checkouts(text):
    """For each checkout step: (line number, step text)."""
    lines = text.splitlines()
    out = []
    for i, line in enumerate(lines):
        if re.match(r"^\s*-?\s*uses:\s*actions/checkout@", line):
            start = i
            while start > 0 and not re.match(r"^\s*-\s", lines[start]):
                start -= 1
            dash = len(lines[start]) - len(lines[start].lstrip())
            end = i + 1
            while end < len(lines) and not (lines[end].strip() and len(lines[end]) - len(lines[end].lstrip()) <= dash):
                end += 1
            out.append((i + 1, "\n".join(lines[start:end])))
    return out


def problems(name, text):
    out = []
    on = triggers(text)
    for forbidden in ("pull_request_target", "workflow_run"):
        if forbidden in on or re.search(rf"^\s*{forbidden}\s*:", text, re.M):
            out.append(f"{name}: uses the trigger {forbidden}, which runs with secrets beside a stranger's code")
    for n, line in enumerate(text.splitlines(), 1):
        m = USES.match(line)
        if m and not m.group(1).startswith("./") and not PIN.match(m.group(1)):
            out.append(f"{name}:{n}: {m.group(1)} is not pinned to a full commit")
        if m and PIN.match(m.group(1)) and not re.search(r"#\s*v?\d", m.group(2)):
            out.append(f"{name}:{n}: {m.group(1)} has no version comment")
        w = WRITE.match(line)
        if w and w.group(1) not in WRITES.get(name, set()):
            out.append(f"{name}:{n}: write permission {w.group(1)} is not allowed in this workflow")
    for n, line in enumerate(text.splitlines(), 1):
        p = PERMISSIONS_INLINE.match(line)
        if p and p.group(1) != "{}":
            out.append(f"{name}:{n}: `permissions: {p.group(1)}` must be `{{}}` or a block of `scope: level` lines")
    top = top_level(text)
    if "permissions" not in top or top["permissions"][0] != "{}":
        out.append(f"{name}: the top level must say `permissions: {{}}`")
    from_pr = bool(on & {"pull_request", "merge_group"})
    if from_pr and re.search(r"\$\{\{\s*secrets\.(?!GITHUB_TOKEN)", text):
        out.append(f"{name}: reads a secret in a workflow that a pull request starts")
    if from_pr and "self-hosted" in text:
        out.append(f"{name}: names a self-hosted runner in a workflow that a pull request starts")
    found = jobs(text)
    if not found:
        out.append(f"{name}: no jobs found")
    for job, body in found.items():
        keys = {m.group(1) for line in body if (m := re.match(r"    ([A-Za-z0-9_-]+):", line))}
        if "uses" not in keys and "timeout-minutes" not in keys:
            out.append(f"{name}: job {job} has no timeout-minutes")
    if "concurrency" not in top and not all("concurrency:" in "\n".join(b) for b in found.values()):
        out.append(f"{name}: no concurrency group")
    for n, step in checkouts(text):
        if not re.search(r"persist-credentials:\s*false", step):
            out.append(f"{name}:{n}: checkout keeps the token on disk (persist-credentials: false is missing)")
    for n, body in run_blocks(text):
        if UNTRUSTED.search(body):
            out.append(f"{name}:{n}: a run script reads text that a pull request author chose; pass it through env:")
    if "pull_request" in on:
        for job, body in found.items():
            block = "\n".join(body)
            # security-events is how code scanning uploads its result; GitHub itself withholds it from a fork's pull request
            writes = [m.group(1) for line in body if (m := WRITE.match(line)) and m.group(1) != "security-events"]
            cond = re.search(r"^    if:(.*(?:\n      .*)*)", block, re.M)
            if writes and not (cond and guarded(cond.group(1))):
                out.append(f"{name}: job {job} holds write permission ({', '.join(writes)}) and can run for a pull request")
    return out


def action_problems(name, text):
    """The rules that a composite action keeps (it has no triggers, permissions or jobs of its own)."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        m = USES.match(line)
        if m and not m.group(1).startswith("./") and not PIN.match(m.group(1)):
            out.append(f"{name}:{n}: {m.group(1)} is not pinned to a full commit")
        if m and PIN.match(m.group(1)) and not re.search(r"#\s*v?\d", m.group(2)):
            out.append(f"{name}:{n}: {m.group(1)} has no version comment")
    for n, step in checkouts(text):
        if not NO_TOKEN.search(step):
            out.append(f"{name}:{n}: checkout keeps the token on disk (persist-credentials: false is missing)")
    lines = text.splitlines()
    for n, body in run_blocks(text):
        if UNTRUSTED.search(body) or INPUT_IN_SCRIPT.search(body):
            out.append(f"{name}:{n}: a run script reads an input or event text directly; pass it through env:")
        start = n - 1
        while start > 0 and not re.match(r"^\s*-\s", lines[start]):
            start -= 1
        dash = len(lines[start]) - len(lines[start].lstrip())
        end = n
        while end < len(lines) and not (lines[end].strip() and len(lines[end]) - len(lines[end].lstrip()) <= dash):
            end += 1
        if not re.search(r"^\s*(?:-\s+)?shell:\s*\S", "\n".join(lines[start:end]), re.M):
            out.append(f"{name}:{n}: a run step of a composite action has no shell:")
    for n, line in enumerate(text.splitlines(), 1):
        if re.search(r"\[\s+-x\s", line):
            out.append(f"{name}:{n}: tests a file with -x; an artifact does not keep the executable bit, ask with -f and use install -m 755")
    if "using: composite" not in text:
        out.append(f"{name}: not a composite action")
    return out


def main(argv):
    if argv in (["-h"], ["--help"]):
        print(__doc__.strip())
        return 0
    for name in argv:
        if not Path(name).is_file():
            print(f"workflow_rules.py: not a file: {name}", file=sys.stderr)
            return 2
    files = [Path(a) for a in argv] or sorted((ROOT / ".github/workflows").glob("*.yml"))
    actions = [] if argv else sorted((ROOT / ".github/actions").glob("*/action.yml"))
    bad = []
    for f in files:
        bad += problems(f.name, f.read_text(encoding="utf-8"))
    for f in actions:
        bad += action_problems(f"actions/{f.parent.name}", f.read_text(encoding="utf-8"))
    files = files + actions
    for line in bad:
        print(f"::error::{line}", file=sys.stderr)
    print(f"workflow-rules: {len(files)} workflow(s), {len(bad)} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
