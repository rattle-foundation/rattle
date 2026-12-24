# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Turns what a Bazel run left behind (its build event stream, its log, the failed actions' stderr) into one status per
selected target. It never says `pass` for a target without evidence: a target with no event is `not-run`.

Run as a script it reads /work/out (the folder that the driver in the container wrote) and prints one JSON text; run.py
sends this file to a second container, with the volume mounted read-only and no network. Everything it reads was
written by code of the tree under test, so it is evidence, not proof (the README says what follows from that).
Standard library only; Python 3.9 or newer."""
import json
import os
import re
import sys

CTRL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]|\x1b\[[0-9;]*[A-Za-z]")
STATUS = {"PASSED": "pass", "FLAKY": "flaky", "FAILED": "fail", "TIMEOUT": "timeout", "FAILED_TO_BUILD": "build-failed"}


def clean(text, cols=220):
    return CTRL.sub("", text)[:cols]


def excerpt(text, lines=30, cols=220):
    """The first `lines` non-empty lines, control characters taken out, each cut to `cols`."""
    rows = [clean(r, cols) for r in text.splitlines()]
    return "\n".join([r for r in rows if r.strip()][:lines])


def local(uri):
    return uri[len("file://"):] if isinstance(uri, str) and uri.startswith("file://") else None


def parse_events(lines):
    """-> (summaries, results, failed_actions, aborted, completed): everything the stream says, by label."""
    summ, results, failed, aborted, completed = {}, {}, {}, {}, {}
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        i = e.get("id", {})
        if "testSummary" in i:
            s = e.get("testSummary", {})
            dur = str(s.get("totalRunDuration", "0s"))
            try:
                secs = float(dur[:-1]) if dur.endswith("s") else 0.0
            except ValueError:
                secs = 0.0
            summ[i["testSummary"]["label"]] = {"status": s.get("overallStatus", "NO_STATUS"), "seconds": secs,
                                               "runs": s.get("totalRunCount", 0),
                                               "logs": [local(x.get("uri", "")) for x in s.get("failed", [])]}
        elif "testResult" in i:
            r = e.get("testResult", {})
            results.setdefault(i["testResult"]["label"], []).append(
                bool(r.get("cachedLocally") or r.get("executionInfo", {}).get("cachedRemotely")))
        elif "actionCompleted" in i:
            a = e.get("action", {})
            if a.get("success", True) is False:
                failed.setdefault(i["actionCompleted"].get("label", ""), []).append(local(a.get("stderr", {}).get("uri", "")))
        elif "targetCompleted" in i:
            label = i["targetCompleted"].get("label", "")
            if "aborted" in e:
                aborted[label] = e["aborted"].get("description", "")
            elif "completed" in e:
                completed[label] = bool(e["completed"].get("success"))
    return summ, results, failed, aborted, completed


def log_failures(log):
    """Labels that the log says failed to build: `//x:y   FAILED TO BUILD`."""
    return set(re.findall(r"^(\S+)\s+FAILED TO BUILD", log, re.M))


def log_block(log, package):
    """The first ERROR line that names the package and the lines after it."""
    rows = [CTRL.sub("", r) for r in log.splitlines()]
    at = next((n for n, r in enumerate(rows) if r.startswith("ERROR:") and package in r), None)
    return "\n".join(r[:400] for r in rows[at:at + 14]) if at is not None else ""


def statuses(selected, builds, events, log, read_file):
    """One entry per selected test label and per built label: {status, seconds, cached, excerpt?}.
    `read_file(path)` returns a file's text or None (a function, so that tests need no files)."""
    summ, results, failed, aborted, completed = events
    out = {}
    failed_to_build = log_failures(log)
    for label in list(selected) + list(builds):
        s = summ.get(label)
        if s and s["status"] in STATUS:
            st = STATUS[s["status"]]
            d = {"status": st, "seconds": round(s["seconds"], 1), "cached": bool(results.get(label)) and all(results[label])}
            if st != "pass":
                text = read_file(s["logs"][0]) if s["logs"] and s["logs"][0] else None
                d["excerpt"] = excerpt(text) if text else "(no log)"
            out[label] = d
        elif label in builds and label in completed and completed[label]:
            out[label] = {"status": "pass", "seconds": 0.0, "cached": False}
        elif label in failed_to_build or label in failed or label in aborted or completed.get(label) is False:
            ex = ""
            for path in failed.get(label, []):
                text = read_file(path) if path else None
                if text:
                    ex = excerpt(text)
                    break
            ex = ex or clean(aborted.get(label, ""), 600) or log_block(log, label.split(":")[0].lstrip("/@")) or "(no message found)"
            out[label] = {"status": "build-failed", "seconds": 0.0, "cached": False, "excerpt": ex}
        else:
            out[label] = {"status": "not-run", "seconds": 0.0, "cached": False}
    return out


def read_text(path, limit=400000):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(limit)
    except (OSError, TypeError):
        return None


def collect(out_dir="/work/out"):
    """Reads the driver's index.json and everything it names. Returns the dict that run.py turns into a result."""
    def rd(name, default=""):
        return read_text(os.path.join(out_dir, name)) or default
    try:
        index = json.loads(rd("index.json", "{}"))
    except ValueError:
        index = {}
    res = {"index": index, "phases": [], "workspaces": {}, "bazel_version": rd("bazel.version").strip(),
           "compiler_sha256": rd("compiler.sha").strip()}
    for row in rd("phases.txt").splitlines():
        parts = row.split(" ", 3) + ["", ""]
        res["phases"].append({"t": int(parts[0]) if parts[0].isdigit() else 0, "name": parts[1], "status": parts[2], "note": parts[3].strip()})
    for ws in index.get("workspaces", []):
        w = ws["id"]
        d = os.path.join(out_dir, w)
        selected, builds = ws.get("selected", []), ws.get("builds", [])
        events = parse_events((read_text(os.path.join(d, "bep.json")) or "").splitlines())
        log = read_text(os.path.join(d, "bazel.log")) or ""
        res["workspaces"][ws["path"]] = {
            "all": ws.get("all", 0), "selected": len(selected) + len(builds), "why": ws.get("why", ""),
            "error": ws.get("error", ""), "exit": (read_text(os.path.join(d, "bazel.exit")) or "").strip(),
            "targets": {**statuses(selected, builds, events, log, read_text),
                        **{f"load:{e['package']}": {"status": "build-failed", "seconds": 0.0, "cached": False,
                                                    "excerpt": excerpt(e["message"], 6, 300)} for e in ws.get("load_errors", [])}},
            "log_tail": "\n".join(clean(r, 220) for r in log.splitlines()[-30:]),
            "left_out": ws.get("left_out", [])}
    res["antt"] = []
    for row in rd("antt/status.txt").splitlines():
        rc, secs, name = row.split(" ", 2)
        res["antt"].append({"project": name, "exit": int(rc), "seconds": int(secs),
                            "excerpt": excerpt(rd("antt/" + re.sub(r"[^a-z]", "_", name) + ".log"), 25) if rc != "0" else ""})
    return res


if __name__ == "__main__":
    print(json.dumps(collect(sys.argv[1] if len(sys.argv) > 1 else "/work/out")))
