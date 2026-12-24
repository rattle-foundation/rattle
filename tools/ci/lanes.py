#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""The two small jobs that every nightly lane needs: "did anything change since the last green run?" and "tell people it is red".

    python3 tools/ci/lanes.py changed --repo OWNER/REPO --workflow platforms.yml --sha SHA [--github-output FILE]
    python3 tools/ci/lanes.py busy --repo OWNER/REPO --workflow ci.yml --prefix rattle/ --prefix antt/ [--github-output FILE]
    python3 tools/ci/lanes.py report --repo OWNER/REPO --title TEXT --state red|green --url RUN_URL --sha SHA

`changed` prints `changed=true` unless the newest successful run of the workflow on `main` was made for exactly this commit.
A lane that was never green, or a question GitHub cannot answer, counts as changed: the lane then runs, never the other way.

`busy` prints `busy=true` when a pull request has an unfinished run of the workflow and changes a file under one of the
prefixes, or a run names no pull request (a branch of this repository without one, or a fork): a night by hand that took its
8 runners then would make that pull request wait for slots, since the plan has 20 at once. A question GitHub cannot answer
(the token may not read the files of a pull request) counts as busy and is said: a night must not guess that nobody is running.

`report` keeps ONE issue per lane, found by its exact title and the label `ci-red`. Red: it opens the issue, or
adds a comment to the one that is open. Green: it comments and closes it. It never opens a second issue, never
touches an issue with another title, and writes nothing but those comments. The token is the workflow's own
(`GH_TOKEN`), with `issues: write` on the one job that runs this.

Only the standard library and the `gh` program (preinstalled on GitHub's runners).
"""
import argparse
import json
import subprocess
import sys

LABEL = "ci-red"


def gh(*args, runner=subprocess.run):
    done = runner(["gh", *args], capture_output=True, text=True)
    return done.returncode, done.stdout, done.stderr


def must(what, result):
    """`result` is what gh() returned; a failure raises, so that a job never says it told people when it did not."""
    code, _, err = result
    if code != 0:
        raise RuntimeError(f"{what}: {err[-300:]}")
    return result


def last_green_sha(repo, workflow, runner=subprocess.run):
    """The commit of the newest successful run of `workflow` on main, or None."""
    code, out, _ = gh("api", f"repos/{repo}/actions/workflows/{workflow}/runs?branch=main&status=success&per_page=1",
                      "--jq", ".workflow_runs[0].head_sha // empty", runner=runner)
    sha = out.strip()
    return sha if code == 0 and len(sha) == 40 else None


def changed(repo, workflow, sha, runner=subprocess.run):
    return last_green_sha(repo, workflow, runner) != sha


def busy(repo, workflow, prefixes, runner=subprocess.run):
    """Numbers of the pull requests that wait for or use runners and touch `prefixes`. 0 stands for a run that names no pull
    request, -1 for a question that GitHub did not answer."""
    waiting = []
    for status in ("queued", "in_progress", "waiting"):
        code, out, _ = gh("api", f"repos/{repo}/actions/workflows/{workflow}/runs?event=pull_request&status={status}&per_page=100",
                          "--jq", "[.workflow_runs[] | [.pull_requests[].number]]", runner=runner)
        if code != 0:
            waiting.append(-1)
            continue
        try:
            for numbers in json.loads(out or "[]"):
                waiting += numbers or [0]
        except ValueError:
            waiting.append(-1)
    found = []
    for number in sorted(set(waiting)):
        if number <= 0:
            found.append(number)
            continue
        code, out, _ = gh("api", f"repos/{repo}/pulls/{number}/files?per_page=100", "--paginate", "--jq", ".[].filename", runner=runner)
        if code != 0:
            found.append(-1)
        elif any(name.startswith(tuple(prefixes)) for name in out.split()):
            found.append(number)
    return found


def find_issue(repo, title, runner=subprocess.run):
    """The number of the open issue with exactly this title and the label, or None."""
    code, out, _ = gh("issue", "list", "--repo", repo, "--label", LABEL, "--state", "open", "--limit", "100", "--json", "number,title",
                      runner=runner)
    if code != 0:
        raise RuntimeError("could not list issues")
    for i in json.loads(out or "[]"):
        if i["title"] == title:
            return i["number"]
    return None


def report(repo, title, state, url, sha, runner=subprocess.run):
    """Returns what it did, as a sentence."""
    number = find_issue(repo, title, runner)
    short = sha[:12]
    if state == "red":
        text = f"Red again on {short}: {url}"
        if number is not None:
            must("could not comment on the issue", gh("issue", "comment", str(number), "--repo", repo, "--body", text, runner=runner))
            return f"commented on issue {number}"
        body = (f"This lane failed on commit {short}.\n\nRun: {url}\n\nThe log of the run says which step. "
                "This issue is closed by the lane itself when it is green again; later red runs add a comment here.")
        gh("label", "create", LABEL, "--repo", repo, "--color", "B60205", "--description", "A lane that runs by itself is red", runner=runner)
        code, out, err = gh("issue", "create", "--repo", repo, "--title", title, "--label", LABEL, "--body", body, runner=runner)
        if code != 0:
            raise RuntimeError("could not open the issue: " + err[-300:])
        return f"opened {out.strip()}"
    if number is None:
        return "green, and no issue is open"
    must("could not comment on the issue", gh("issue", "comment", str(number), "--repo", repo, "--body", f"Green again on {short}: {url}", runner=runner))
    must("could not close the issue", gh("issue", "close", str(number), "--repo", repo, runner=runner))
    return f"closed issue {number}"


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("changed")
    c.add_argument("--repo", required=True)
    c.add_argument("--workflow", required=True)
    c.add_argument("--sha", required=True)
    c.add_argument("--github-output")
    b = sub.add_parser("busy")
    b.add_argument("--repo", required=True)
    b.add_argument("--workflow", required=True)
    b.add_argument("--prefix", action="append", required=True)
    b.add_argument("--github-output")
    r = sub.add_parser("report")
    r.add_argument("--repo", required=True)
    r.add_argument("--title", required=True)
    r.add_argument("--state", required=True, choices=["red", "green"])
    r.add_argument("--url", required=True)
    r.add_argument("--sha", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "changed":
        yes = changed(a.repo, a.workflow, a.sha)
        line = f"changed={'true' if yes else 'false'}"
        print(line + ("" if yes else " (the last green run was for this very commit)"))
        if a.github_output:
            with open(a.github_output, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        return 0
    if a.cmd == "busy":
        found = busy(a.repo, a.workflow, a.prefix)
        line = f"busy={'true' if found else 'false'}"
        names = {0: "a run that names no pull request", -1: "a question that GitHub did not answer"}
        print(line + (" (" + ", ".join(f"pull request #{n}" if n > 0 else names[n] for n in found) + ")" if found else ""))
        if a.github_output:
            with open(a.github_output, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        return 0
    print(report(a.repo, a.title, a.state, a.url, a.sha))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
