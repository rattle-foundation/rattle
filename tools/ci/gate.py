#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""The one required check: green only if everything that had to run did run and passed.

    gate.py --needs "$NEEDS_JSON"          # needs: toJSON(needs) of the gate job

The `plan` job says which jobs must run (plan["required"]). This script reads the
result of every job the gate needs and fails when

  * the plan is missing, or the plan job did not succeed;
  * a required job did not succeed: skipped and cancelled count as failed, because
    a skip that the plan did not ask for means a job was lost, not that it was fine;
  * a required job is not among the jobs the gate waits for (a job someone removed
    from the `needs` list would otherwise vanish quietly);
  * any job at all failed or was cancelled, required or not;
  * a job has a result this script does not know.

A job the plan did not require may be skipped (that is how a path that no change
touched stays out of the run). Exit status 0 only when nothing above applies.
"""
import argparse
import json
import sys

PASSED = "success"
FINE_WHEN_NOT_REQUIRED = {"success", "skipped"}
KNOWN = {"success", "failure", "cancelled", "skipped"}

# The jobs that a run on BuildBuddy (tools/ci/remote.py, job `rattle-remote`) stands in for: the shards of tests and proofs, not the
# compiler. They may be skipped, and only then, when that run says `pass` and its own result is success. The run itself is never
# required, and a failed, cancelled or unavailable one is no problem of its own: then these jobs run (their `if:` says so) and
# must pass like any required job.
REMOTE = "rattle-remote"
COVERED = ("rattle-tests", "rattle-proofs", "rattle-proofs-rest")

# The proofs shards that wait for the proved libraries are a job of their own, which the plan cannot name: only `rattle-select`
# knows whether a run has any. Unless it says "false", that job must pass like the one the plan named.
REST = "rattle-proofs-rest"

# The job that proves those libraries only saves time: without it every shard proves them itself, and the shards are judged on
# their own. So, like REMOTE, it is never a problem of its own, whether it failed, was cancelled or ran into its limit.
LIBRARIES = "rattle-libraries"

# Every key of the plan that a job of ci.yml reads, and the sub-keys of the ones that are objects. A plan that lacks one comes
# from a planner older or newer than this gate; "nothing is required" would be a guess, so it is red (test_plan keeps this
# list equal to what the planner writes and to what the workflow reads).
PLAN_KEYS = {"required": None, "not_run": None, "ci": None, "full": None, "event": None, "draft": None, "lean": None, "x86run": None,
             "antt": ("all", "crates", "fast", "lib", "mathlib", "run", "seconds", "slow"),
             "stack": ("all", "controls", "crates", "parts", "rattle", "rattle_tests", "run", "tests"),
             "bazel": ("all", "compiler", "enabled", "left_out", "packages", "run")}


def missing_keys(plan):
    out = []
    for key, sub in PLAN_KEYS.items():
        if key not in plan:
            out.append(key)
        elif sub and (not isinstance(plan[key], dict) or any(k not in plan[key] for k in sub)):
            out += [f"{key}.{k}" for k in sub if not isinstance(plan[key], dict) or k not in plan[key]]
    return out


def remote_passed(needs):
    """True only when the BuildBuddy run succeeded, said `pass` and counted the targets it ran. Anything else, an absent
    output included, is not a pass."""
    info = needs.get(REMOTE) if isinstance(needs, dict) else None
    if not isinstance(info, dict) or info.get("result") != PASSED:
        return False
    out = info.get("outputs")
    return isinstance(out, dict) and out.get("outcome") == "pass" and str(out.get("checked", "")).strip().isdigit()


def judge(needs):
    """Returns the list of problems; empty means the gate passes."""
    problems = []
    if not isinstance(needs, dict) or not needs:
        return ["the gate waits for no job at all"]
    plan_job = needs.get("plan")
    if not plan_job or plan_job.get("result") != PASSED:
        return [f"the plan job did not succeed (result: {(plan_job or {}).get('result', 'absent')}), so what had to run is unknown"]
    try:
        plan = json.loads(plan_job["outputs"]["plan"])
        required = plan["required"]
        if not isinstance(required, list) or not all(isinstance(j, str) for j in required):
            raise ValueError("required is not a list of names")
    except (KeyError, TypeError, ValueError) as e:
        return [f"the plan has no usable list of required jobs ({e})"]
    lacks = missing_keys(plan)
    if lacks:
        return [f"the plan lacks {', '.join(lacks)}: it was made by another version of the planner than this gate, so what had to run is unknown"]
    said = ((needs.get("rattle-select") or {}).get("outputs") or {}).get("share")
    if "rattle-proofs" in required and (said == "true" or (REST in needs and said != "false")):
        required = required + [REST]
    for job in required:
        if job not in needs:
            problems.append(f"{job}: required by the plan, but the gate does not wait for it")
    for job, info in sorted(needs.items()):
        result = (info or {}).get("result")
        if result not in KNOWN:
            problems.append(f"{job}: unknown result {result!r}")
        elif job in (REMOTE, LIBRARIES):
            continue
        elif job in COVERED and job in required and result == "skipped" and remote_passed(needs):
            continue
        elif job in required and result != PASSED:
            problems.append(f"{job}: had to run and its result is {result}")
        elif job not in required and result not in FINE_WHEN_NOT_REQUIRED:
            problems.append(f"{job}: {result}")
    # Targets that the pull request reaches and no shard holds were not checked: that is not a green ci-ok, and it is said.
    # A missing or unreadable number is not "0": the job that should have counted them did not say.
    # A pass on BuildBuddy ran every target of the selection, the ones that did not fit a shard as well.
    if "rattle-select" in required and not remote_passed(needs):
        left = str(((needs.get("rattle-select") or {}).get("outputs") or {}).get("not_run", "")).strip()
        if not left.isdigit():
            problems.append(f"rattle-select: it did not say how many targets were left out (not_run is {left!r}), so nothing can be called complete")
        elif int(left) > 0:
            problems.append(f"rattle-select: {int(left)} Bazel target(s) that this change reaches did not fit the shards of a pull request "
                            "and were not run; start nightly.yml on the branch, or split the change")
    return problems


def edits_ci(needs):
    """True when the plan says a pull request changes the CI tools or workflows (a full run by hand does not)."""
    try:
        plan = json.loads(needs["plan"]["outputs"]["plan"])
        return bool(plan["ci"]) and not plan["full"] and plan.get("event") == "pull_request"
    except (KeyError, TypeError, ValueError):
        return False


def not_run(needs):
    """What the plan says this run does not check: ci-ok may be green and must still say it."""
    try:
        listed = json.loads(needs["plan"]["outputs"]["plan"]).get("not_run", [])
        return [t for t in listed if isinstance(t, str)]
    except (KeyError, TypeError, ValueError):
        return []


def render(needs, problems):
    """A short text for the job summary."""
    lines = ["## ci-ok", ""]
    if problems:
        lines += ["**Not green.**", ""] + [f"- {p}" for p in problems]
    else:
        lines += ["Every job that had to run ran and passed."]
        if remote_passed(needs):
            lines += ["", "The Rattle targets were run on BuildBuddy (job rattle-remote), not on the runners of GitHub. "
                      "The merge queue and a release do not rely on that."]
    if edits_ci(needs):
        lines += ["", "This change edits the CI itself. The plan and this gate above ran from the base, "
                  "so they have not judged the new version: run `ci.yml` by hand on the branch "
                  "(Actions, ci, Run workflow) to test it."]
    for text in not_run(needs):
        lines += ["", f"**Not checked by this run:** {text}."]
    lines += ["", "| job | result |", "|---|---|"]
    lines += [f"| {job} | {(info or {}).get('result')} |" for job, info in sorted((needs or {}).items())]
    return "\n".join(lines) + "\n"


def main(argv):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--needs", required=True, help="the JSON of toJSON(needs)")
    ap.add_argument("--summary", help="append the report to this file ($GITHUB_STEP_SUMMARY)")
    a = ap.parse_args(argv)
    try:
        needs = json.loads(a.needs)
    except ValueError:
        needs = None
    problems = judge(needs)
    text = render(needs, problems)
    if a.summary:
        with open(a.summary, "a", encoding="utf-8") as fh:
            fh.write(text)
    print(text)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
