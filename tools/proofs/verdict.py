# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""From what bep.collect found to a verdict, a text and a ready comment. No I/O, no Bazel: all of it is tested with made-up input.

Verdicts: PASS-FULL (every proof target of every workspace ran and passed), PASS-SCOPED (no failure in what ran; the text says how
much did not), FAIL (a failure that main does not have; for main: any failure), FAIL-KNOWN (every failure is also on main),
INCOMPLETE (a target or the antt checks did not run, or the run was cut short), NOTHING-RUN (no target reached; nothing is claimed),
ERROR (the tool could not judge: no result at all). Nothing here writes PASS for a target that did not run."""

BAD = ("fail", "timeout", "build-failed")


def flatten(collected, prev_main=None, is_main=False):
    """All targets of all workspaces and the antt checks, as {key: entry}. A key is `workspace + label`. For a tree that is not
    main each failing entry also gets `main`: pass, fail, ... or `unknown` (main never ran that target)."""
    pm = (prev_main or {}).get("targets", {})
    out = {}
    for ws, w in collected.get("workspaces", {}).items():
        for label, t in w["targets"].items():
            out[f"{ws}:{label}"] = dict(t)
    for a in collected.get("antt", []):
        st = "pass" if a["exit"] == 0 else ("timeout" if a["exit"] == 124 else "fail")
        e = {"status": st, "seconds": a["seconds"], "cached": False}
        if a.get("excerpt"):
            e["excerpt"] = a["excerpt"]
        out[f"antt check {a['project']}"] = e
    if not is_main:
        for k, e in out.items():
            m = pm.get(k)
            e["main"] = m["status"] if m else "unknown"
    return out


def judge(collected, targets, is_main, container):
    """-> (verdict, text). `container` is {"exit": int, "killed": str?, "oom": bool?}."""
    wss = collected.get("workspaces", {})
    errors = [f"{w}: {v['error'][:300]}" for w, v in wss.items() if v.get("error")]
    selected = sum(v["selected"] for v in wss.values())
    everything = sum(v["all"] for v in wss.values())
    notrun = [k for k, e in targets.items() if e["status"] == "not-run"]
    bad = {k: e for k, e in targets.items() if e["status"] in BAD}
    ran = len(targets) - len(notrun)
    setup = [p for p in collected.get("phases", []) if p["name"] == "setup" and p["status"] == "fail"]
    if setup:
        return "ERROR", "the tool could not judge this tree: " + setup[0]["note"] + ". Nothing here is a result."
    if errors and not ran:
        return "ERROR", "the tool could not judge this tree: " + "; ".join(errors) + ". Nothing here is a result."
    if not wss:
        return "ERROR", "the run left no index: the container ended before it selected anything (" + str(container) + "). Nothing here is a result."
    if is_main and bad:
        return "FAIL", f"{len(bad)} target(s) fail on main"
    if not is_main:
        new = {k: e for k, e in bad.items() if e.get("main") != "fail" and e.get("main") not in ("timeout", "build-failed")}
        known = {k: e for k, e in bad.items() if k not in new}
        if new:
            return "FAIL", f"{len(new)} failing target(s) that main does not fail" + (f", {len(known)} that main fails too" if known else "")
        if known:
            return "FAIL-KNOWN", f"{len(known)} failing target(s), all of them failing on main too; nothing new"
    if errors:
        return "INCOMPLETE", "no failure seen, but a workspace could not be queried: " + "; ".join(errors)
    if notrun:
        cut = f" ({container.get('killed')})" if container.get("killed") else ""
        return "INCOMPLETE", f"no failure seen, but {len(notrun)} of {len(targets)} selected target(s) did not run{cut}"
    if container.get("killed") or container.get("oom"):
        return "INCOMPLETE", "the container was cut short: " + str(container)
    antt = [p for p in collected.get("phases", []) if p["name"] == "antt"]
    if antt and not any(p["status"] == "ok" for p in antt):
        note = antt[-1]["note"] or "the run ended inside them"
        return "INCOMPLETE", "no failure seen, but the antt checks did not run: " + note
    if selected == 0 and not targets:
        return "NOTHING-RUN", "the change reaches no proof target; nothing was run, so nothing is claimed"
    if selected < everything:
        return "PASS-SCOPED", f"no failure in the {ran} selected target(s); {everything - selected} of {everything} proof targets were not run"
    return "PASS-FULL", f"all {ran} proof targets pass (with the pinned compiler, not one built from this tree)"


def merge_main(prev, res):
    """Main's state: the last status of every target. What this run did not run keeps its old entry (the diff cannot reach it)."""
    targets = dict((prev or {}).get("targets", {}))
    for k, e in res["targets"].items():
        if e["status"] != "not-run":
            targets[k] = {"status": e["status"], "tree": res["tree"], "seconds": e["seconds"]}
    return {"commit": res["commit"], "tree": res["tree"], "verdict": res["verdict"], "targets": targets, "finished": res["finished"]}


def dur(s):
    s = int(s)
    return f"{s // 3600}h{s % 3600 // 60:02d}m" if s >= 3600 else f"{s // 60}m{s % 60:02d}s"


def fence(text):
    return "~~~~\n" + text.replace("~~~~", "~ ~~~").rstrip() + "\n~~~~"


def render(res):
    """The result file: a verdict line, then what ran, what failed (with the first lines), and what was left out."""
    L = [f"proofs result: {res['name']}  {res['verdict']}", res["verdict_text"], ""]
    L.append(f"tree      {res['tree']}  (commit {res['commit'][:12]}, base {(res.get('base') or 'none')[:12]})")
    comp = res["compiler"]
    L.append(f"compiler  '{comp['name']}' sha256 {comp['sha256'][:16]}; NOT built from this tree"
             + ("; the change reaches rattle/compiler, so a failure may come from a compiler older than the tree" if res.get("compiler_reached") else ""))
    L.append(f"run       bazel {res.get('bazel', '?')}  {res['started']} .. {res['finished']}  container {dur(res['seconds'])}  "
             f"limits {res['limits']}")
    for ws, w in res["workspaces"].items():
        L.append(f"scope     {ws}: {w['selected']} of {w['all']} proof targets selected ({w['why']})" + (f"  ERROR {w['error'][:200]}" if w.get("error") else ""))
    if not res["trusted_input"]:
        L.append("trust     the tree is not main: its own code could have written these inputs. A failure is evidence; a pass is not proof.")
    tg = res["targets"]
    cnt = {}
    for e in tg.values():
        cnt[e["status"]] = cnt.get(e["status"], 0) + 1
    L.append("counts    " + (", ".join(f"{v} {k}" for k, v in sorted(cnt.items())) or "none") + f"  ({sum(1 for e in tg.values() if e['cached'])} from the disk cache)")
    L.append("")
    for k, e in sorted(tg.items()):
        if e["status"] in BAD + ("flaky",):
            L.append(f"[{e['status']}] {k}  {e['seconds']}s" + (f"   main: {e['main']}" if "main" in e else ""))
            if e.get("excerpt"):
                L.append(fence(e["excerpt"]))
    nr = sorted(k for k, e in tg.items() if e["status"] == "not-run")
    if nr:
        L.append(f"NOT RUN ({len(nr)}): " + ", ".join(nr[:12]) + (" ..." if len(nr) > 12 else ""))
    for ws, w in res["workspaces"].items():
        if w["all"] > w["selected"]:
            L.append(f"LEFT OUT in {ws}: {w['all'] - w['selected']} proof targets that no changed file reaches")
    for path, why in res.get("left_out", [])[:40]:
        L.append(f"LEFT OUT path {path}: {why}")
    if len(res.get("left_out", [])) > 40:
        L.append(f"LEFT OUT ... and {len(res['left_out']) - 40} more paths")
    L.append("phases    " + ", ".join(f"{p['name']} {p['status']}" + (f" ({p['note']})" if p["note"] else "") for p in res["phases"]))
    ok = sorted(k for k, e in tg.items() if e["status"] == "pass")
    L += ["", f"passed ({len(ok)}): " + ", ".join(ok[:30]) + (" ..." if len(ok) > 30 else "")]
    return "\n".join(L) + "\n"


def comment(res):
    """A comment to read and post by hand. Log excerpts are text of the tree: fenced, cut, never trusted."""
    tg = res["targets"]
    bad = sorted((k, e) for k, e in tg.items() if e["status"] in BAD + ("flaky",))
    L = [f"Proof run on `{res['commit'][:12]}` (tree `{res['tree'][:12]}`): **{res['verdict']}**. {res['verdict_text']}", ""]
    sel = sum(w["selected"] for w in res["workspaces"].values())
    allt = sum(w["all"] for w in res["workspaces"].values())
    L.append(f"What ran: {sel} of {allt} proof targets, with the compiler `{res['compiler']['name']}` ({res['compiler']['sha256'][:12]}), "
             f"which is not built from this tree, in a container without network. Took {dur(res['seconds'])}.")
    if bad:
        L += ["", "| target | result | on main |", "|---|---|---|"]
        L += [f"| `{k}` | {e['status']} | {e.get('main', '-')} |" for k, e in bad[:30]]
        for k, e in bad[:5]:
            if e.get("excerpt"):
                L += ["", f"`{k}`:", "", fence(e["excerpt"][:1500])]
    nr = [k for k, e in tg.items() if e["status"] == "not-run"]
    if nr:
        L += ["", f"Not run: {len(nr)} selected target(s)."]
    if allt > sel:
        L += ["", f"Left out (no changed file reaches them): {allt - sel} proof targets."]
    if not res["trusted_input"]:
        L += ["", "The tree's own code ran in the container, so only a failure is evidence."]
    return "\n".join(L) + "\n"
