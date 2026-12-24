# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Runs INSIDE the container (python3, no network, user without rights) and does the Bazel part of tools/proofs.

Reads /work/pw/plan.json, which run.py wrote from the git diff (the host decides what is selected; this script only asks Bazel
for the labels): per workspace a query for what the change reaches and one for everything. It then builds and tests what
it reached and leaves files in /work/out/: index.json, phases.txt, and per workspace bep.json, bazel.log, bazel.exit.
It never judges a result: bep.py reads the files, run.py decides.

Environment: PW_CPUS PW_MEMGB PW_COMPILER (a file of /cache/compilers) PW_DISKRW (1: may write /disk) PW_QUERY_ONLY (1: do not build)."""
import json
import os
import re
import shutil
import subprocess
import sys
import time

W = "/work"
OUT = f"{W}/out"
TREE = f"{W}/tree"
CPUS = os.environ.get("PW_CPUS", "4")
MEMGB = int(os.environ.get("PW_MEMGB", "8"))
RW = os.environ.get("PW_DISKRW") == "1"
QUERY_ONLY = os.environ.get("PW_QUERY_ONLY") == "1"
os.environ.update(HOME=f"{W}/home", TMPDIR=f"{W}/tmp", LC_ALL="C.UTF-8")


def phase(name, status, note=""):
    with open(f"{OUT}/phases.txt", "a", encoding="utf-8") as f:
        f.write(f"{int(time.time())} {name} {status} {note}\n")


def bazel(args, cwd, stdout=None, stderr=None, timeout=None):
    return subprocess.run(["bazel", f"--output_user_root={W}/bz", *args], cwd=cwd, stdout=stdout, stderr=stderr,
                          text=True, timeout=timeout)


def flags():
    """Flags for every Bazel call. The disk cache is read-only for a run that must not write the shared one: it gets its own
    folder (Bazel wants a writable tmp/) with links to the shared ac/ and cas/, and uploads nothing."""
    common = ["--repository_cache=/cache/repo", f"--repo_contents_cache={W}/rcc", "--define", "checked=off", "--noshow_progress"]
    if RW:
        os.makedirs("/disk/ac", exist_ok=True)
        os.makedirs("/disk/cas", exist_ok=True)
        cache = ["--disk_cache=/disk", "--experimental_disk_cache_gc_max_size=150G", "--experimental_disk_cache_gc_idle_delay=1m"]
    else:
        dc = f"{W}/dc"
        os.makedirs(f"{dc}/tmp", exist_ok=True)
        for d in ("ac", "cas"):
            if os.path.isdir(f"/disk/{d}") and not os.path.exists(f"{dc}/{d}"):
                os.symlink(f"/disk/{d}", f"{dc}/{d}")
        cache = [f"--disk_cache={dc}", "--remote_upload_local_results=false"]
    return common, common + cache + [f"--jobs={CPUS}", f"--local_resources=cpu={CPUS}", f"--local_resources=memory={MEMGB * 900}"]


def query(expr, cwd, qflags):
    """-> (labels, load_errors). With --keep_going a package that does not load does not hide the others: its error is returned
    (a package that fails to load is a failure of the tree, said as such), and the rest of the answer is used."""
    r = bazel(["query", expr, *qflags, "--keep_going"], cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    labels = {l for l in r.stdout.splitlines() if l.strip()}
    errors = []
    if r.returncode not in (0, 3):
        raise RuntimeError(f"bazel query failed in {cwd}: {r.stderr[-600:]}")
    if r.returncode == 3 or "package contains errors" in r.stderr:
        pkgs = sorted(set(re.findall(r"package contains errors: ([^\s:]+)", r.stderr)))
        rows = [l for l in r.stderr.splitlines() if l.startswith("ERROR:")]
        for p in pkgs or ["(unknown)"]:
            msg = [l for l in rows if p in l][:3] or rows[:3]
            errors.append({"package": p, "message": "\n".join(l[:300] for l in msg)})
    return labels, errors


def main():
    os.makedirs(OUT, exist_ok=True)
    for d in ("home", "tmp"):
        os.makedirs(f"{W}/{d}", exist_ok=True)
    plan = json.load(open(f"{W}/pw/plan.json", encoding="utf-8"))
    comp = os.environ.get("PW_COMPILER", "")
    os.makedirs(f"{TREE}/rattle/build", exist_ok=True)
    try:
        subprocess.run(["cp", f"/cache/compilers/{comp}", f"{TREE}/rattle/build/rattle"], check=True)
        os.chmod(f"{TREE}/rattle/build/rattle", 0o755)
        sha = subprocess.run(["sha256sum", f"{TREE}/rattle/build/rattle"], capture_output=True, text=True).stdout.split()[0]
    except (OSError, subprocess.CalledProcessError, IndexError):
        phase("setup", "fail", f"compiler {comp} missing")
        return 3
    open(f"{OUT}/compiler.sha", "w").write(sha + "\n")
    qflags, bflags = flags()
    v = subprocess.run(["bazel", f"--output_user_root={W}/bz", "version"], capture_output=True, text=True, cwd=f"{TREE}/rattle").stdout
    open(f"{OUT}/bazel.version", "w").write("".join(l for l in v.splitlines(True) if "Build label" in l))
    index = {"workspaces": [], "antt": False}
    status = 0
    for ws in plan["workspaces"]:
        wid = ws["id"]
        d = f"{OUT}/{wid}"
        os.makedirs(d, exist_ok=True)
        entry = {"id": wid, "path": ws["path"], "why": ws["why"], "left_out": ws.get("left_out", []), "selected": [], "builds": [], "all": 0}
        index["workspaces"].append(entry)
        cwd = f"{TREE}/{ws['path']}"
        phase(f"select:{ws['path']}", "start")
        try:
            lock = f"/cache/locks/{wid}.lock"
            if not os.path.exists(f"{cwd}/MODULE.bazel.lock") and os.path.exists(lock):
                shutil.copy(lock, f"{cwd}/MODULE.bazel.lock")      # made by `run.py --prime` from main's tree: no registry needed
            everything, errs = query(ws["everything"], cwd, qflags)
            entry["load_errors"] = errs
            entry["all"] = len(everything)
            reach = (query(ws["reach"], cwd, qflags)[0] & everything) if ws["reach"] else set()
            queryable = []
            for extra in ws.get("builds_all", []):
                try:
                    query(extra, cwd, qflags)
                    queryable.append(extra)
                except RuntimeError:
                    pass
            builds = [b for b in ws.get("builds", []) if b in queryable]
            entry["selected"], entry["builds"] = sorted(reach), builds
            entry["all"] = len(everything) + len(queryable)
        except RuntimeError as e:
            entry["error"] = str(e)
            open(f"{d}/bazel.log", "w").write(str(e))
            phase(f"select:{ws['path']}", "fail", "bazel query failed")
            status = 4
            continue
        phase(f"select:{ws['path']}", "ok", f"{len(entry['selected']) + len(builds)} of {entry['all']}")
        labels = entry["selected"] + builds
        if QUERY_ONLY or not labels:
            continue
        open(f"{d}/targets.txt", "w").write("\n".join(labels) + "\n")
        phase(f"bazel:{ws['path']}", "start")
        with open(f"{d}/bazel.log", "w") as log:
            r = bazel(["test", *bflags, "--keep_going", "--flaky_test_attempts=2", "--test_output=errors", "--verbose_failures",
                       f"--build_event_json_file={d}/bep.json", f"--target_pattern_file={d}/targets.txt"], cwd, stdout=log, stderr=subprocess.STDOUT)
        open(f"{d}/bazel.exit", "w").write(f"{r.returncode}\n")
        phase(f"bazel:{ws['path']}", "done", f"exit {r.returncode}")
    json.dump(index, open(f"{OUT}/index.json", "w"))
    if plan.get("antt") and not QUERY_ONLY and os.environ.get("PW_ANTT", "1") == "1":
        antt_checks(qflags, bflags)
    phase("end", "ok")
    return status


def antt_checks(qflags, bflags):
    """`antt check logic/...` and `antt check reference`, with the antt that Bazel builds from antt/."""
    cwd = f"{TREE}/rattle"
    phase("antt", "start")
    r = bazel(["build", "@antt_src//:antt", *bflags], cwd, stdout=open(f"{OUT}/antt-build.log", "w"), stderr=subprocess.STDOUT)
    if r.returncode:
        phase("antt", "fail", "bazel build @antt_src//:antt failed")
        return
    c = bazel(["cquery", "@antt_src//:antt", "--output=files", *bflags], cwd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    exe = os.path.realpath(os.path.join(cwd, c.stdout.split()[0])) if c.stdout.split() else ""
    os.makedirs(f"{OUT}/antt", exist_ok=True)
    for proj in ("logic/...", "reference"):
        name = "".join(ch if ch.isalpha() and ch.islower() else "_" for ch in proj)
        t = time.time()
        with open(f"{OUT}/antt/{name}.log", "w") as log:
            try:
                rc = subprocess.run([exe, "check", proj], cwd=cwd, stdout=log, stderr=subprocess.STDOUT, timeout=5400).returncode
            except subprocess.TimeoutExpired:
                rc = 124
        open(f"{OUT}/antt/status.txt", "a").write(f"{rc} {int(time.time() - t)} {proj}\n")
    phase("antt", "ok")


if __name__ == "__main__":
    sys.exit(main())
