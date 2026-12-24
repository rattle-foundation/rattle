#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Runs the proofs that a change reaches. The one command of tools/proofs; see README.md.

    python3 tools/proofs/run.py BASE HEAD            what the change reaches, then run it in a container (limits below)
    python3 tools/proofs/run.py BASE HEAD --plan     only which workspaces and packages it reaches; no container, seconds
    python3 tools/proofs/run.py BASE HEAD --query    also ask Bazel for the exact targets (a short container run), build nothing
    python3 tools/proofs/run.py --all HEAD           every proof of the tree (use --main for the tree of main)

BASE and HEAD are commits (any name git knows). The tree of HEAD runs only inside a container: no network, no capabilities,
a user without rights, a read-only root file system, its own volume and two read-only caches. Limits: --cpus, --mem (GB),
--hours, --disk (GB). It prints per target passed, failed, build-failed or not run, the first lines of a failure, what it left
out and why, and whether main fails the same. It posts nothing. Needs Python 3.9+ and git; --plan needs nothing else."""
import argparse
import datetime as dt
import json
import os
import shlex
import subprocess
import sys
import tarfile
import io
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import reach  # noqa: E402
import verdict as V  # noqa: E402

ROOT = Path(os.environ.get("PROOFS_ROOT") or HERE.parents[1])
IMAGE = os.environ.get("PROOFS_IMAGE", "proofs-bazel:9.3.1")
VOL_CACHE = os.environ.get("PROOFS_CACHE_VOLUME", "pw-cache")     # repository cache and compilers, mounted read-only
VOL_DISK = os.environ.get("PROOFS_DISK_VOLUME", "pw-disk")        # Bazel disk cache: written only by a run of main
STATE = Path(os.environ.get("PROOFS_STATE") or ROOT / ".proofs")


def pinned():
    """(name, sha256) of the compiler that runs the proofs, from tools/proofs/pinned-compiler.txt."""
    for line in (HERE / "pinned-compiler.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            name, sha = line.split()[:2]
            return name, sha
    raise SystemExit("tools/proofs/pinned-compiler.txt names no compiler")


def docker_cmd():
    """`docker`, or what PROOFS_DOCKER says (a wrapper that runs it somewhere else)."""
    if os.environ.get("PROOFS_DOCKER"):
        return shlex.split(os.environ["PROOFS_DOCKER"])
    return ["docker"]


def heavy_cmd():
    """A wrapper that starts a detached container when a machine has room (PROOFS_HEAVY), or None: plain `docker run -d`."""
    if os.environ.get("PROOFS_HEAVY"):
        return shlex.split(os.environ["PROOFS_HEAVY"])
    return None


ENV = {**os.environ, "MSYS_NO_PATHCONV": "1", "PYTHONUTF8": "1"}


def run(cmd, inp=None, timeout=None, check=True):
    r = subprocess.run(cmd, input=inp, capture_output=True, timeout=timeout, env=ENV)
    if check and r.returncode:
        raise RuntimeError(f"{' '.join(map(str, cmd))[:160]}: exit {r.returncode}: {r.stderr.decode('utf-8', 'replace')[-500:]}")
    return r


def git(*a, check=True, inp=None):
    r = run(["git", "-C", str(ROOT), "-c", "core.autocrlf=false", *a], inp=inp, check=check)
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else None


def dk(*a, inp=None, timeout=120, check=True):
    return run([*docker_cmd(), *a], inp=inp, timeout=timeout, check=check).stdout.decode("utf-8", "replace")


def log(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), *a, file=sys.stderr, flush=True)


# ---- the plan: git only ----------------------------------------------------------------------------------------------
def make_plan(base, head, everything):
    tree_paths = [p for p in git("ls-tree", "-r", "-z", "--name-only", head).split("\0") if p]
    build_dirs = {p.rsplit("/", 1)[0] if "/" in p else "" for p in tree_paths if p.rsplit("/", 1)[-1] in ("BUILD.bazel", "BUILD")}
    # -z: git quotes a non-ASCII path otherwise; --no-renames: a file moved away must still reach its package
    changed = [] if everything else [p for p in git("diff", "-z", "--name-only", "--no-renames", base, head).split("\0") if p]
    plan = reach.make_plan(changed, tree_paths, lambda d: d in build_dirs, "everything requested (--all)" if everything else None)
    return plan, changed, tree_paths


def plan_json(plan, changed, tree_paths):
    """What the driver in the container needs: per workspace the queries, from reach.py (git decides, Bazel only resolves)."""
    wss = []
    antt = bool(plan.full) or any(p.startswith(("antt/", "rattle/logic/", "rattle/reference/")) for p in changed)
    for w in plan.workspaces:
        reach_q, all_q = reach.selection_queries(plan, w)
        why = plan.full.get(w) or (f"{len(plan.packages[w])} changed package(s)" + (f" + {len(plan.rattle_packages)} of rattle/ seen through @rattle" if w != reach.RATTLE and plan.rattle_packages else "")
                                   if reach_q else "no changed path reaches it")
        wss.append({"id": w.replace("/", "_"), "path": w, "reach": reach_q, "everything": all_q, "why": why, "left_out": [],
                    "builds": reach.built_not_tested(plan, w), "builds_all": ["//compiler:verdicts"] if w == reach.RATTLE else []})
    return {"workspaces": wss, "antt": antt}


def print_plan(plan, changed):
    print(f"changed paths: {len(changed)}")
    for w in plan.workspaces:
        if w in plan.full:
            print(f"  {w}: ALL proofs ({plan.full[w]})")
        else:
            ps = sorted(p or "(root package)" for p in plan.packages[w]) + (["@rattle//" + p for p in sorted(plan.rattle_packages)] if w != reach.RATTLE else [])
            print(f"  {w}: " + (", ".join(ps[:12]) + (" ..." if len(ps) > 12 else "") if ps else "nothing reached"))
    if plan.left_out:
        print(f"left out ({len(plan.left_out)} paths no proof reads):")
        for p, why in plan.left_out[:15]:
            print(f"  {p}: {why}")
        if len(plan.left_out) > 15:
            print(f"  ... and {len(plan.left_out) - 15} more")


# ---- the container ---------------------------------------------------------------------------------------------------------
def tar_bytes(files):
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w") as tf:
        for name, data in files.items():
            ti = tarfile.TarInfo(name)
            ti.size, ti.mode = len(data), 0o644
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


def stage(vol, head, plan, pj):
    """The tree of HEAD (only what the proofs read), the plan and the driver go into a fresh volume. The archive is made
    by git from objects: nothing of the tree runs on this machine. With PROOFS_VM_REPO (a bare repository on the docker host that
    holds an old main) only a thin pack travels, 30 s instead of minutes."""
    paths = ["rattle", "antt", "x86-model", *[w for w in plan.workspaces if w != reach.RATTLE]]
    extra = tar_bytes({"pw/driver.py": (HERE / "driver.py").read_bytes(), "pw/plan.json": json.dumps(pj).encode()})
    common = ["run", "-i", "--rm", "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
              "--mount", f"type=volume,src={vol},dst=/work", "--entrypoint", "bash"]
    finish = "head -c %d | tar -C /work -xf -; chmod a-w /work/pw/driver.py; du -sm /work/tree | cut -f1" % len(extra)
    vm_repo = os.environ.get("PROOFS_VM_REPO")
    if vm_repo:
        vm_main = dk("run", "--rm", "--network", "none", "--mount", f"type=bind,src={vm_repo},dst=/repo.git,readonly", "--entrypoint", "git",
                     IMAGE, "-c", "safe.directory=*", "--git-dir=/repo.git", "rev-parse", "main").strip()
        r = run(["git", "-C", str(ROOT), "merge-base", head, vm_main], check=False)
        common_c = r.stdout.decode().strip() if r.returncode == 0 else ""
        if common_c:
            pack = run(["git", "-C", str(ROOT), "pack-objects", "--revs", "--thin", "--stdout"], inp=f"{head}\n^{common_c}\n".encode()).stdout
            script = ("set -e; git config --global --add safe.directory '*'; mkdir -p /work/tree /work/pw /work/g; cd /work/g; git init -q --bare .; "
                      "echo /repo.git/objects > objects/info/alternates; head -c %d > /work/pack; git index-pack --stdin --fix-thin < /work/pack > /dev/null; "
                      "rm -f /work/pack; git archive --format=tar %s %s | tar -C /work/tree -xf -; " % (len(pack), head, " ".join(paths))) + finish
            out = dk(*common[:-2], "--mount", f"type=bind,src={vm_repo},dst=/repo.git,readonly", "--entrypoint", "bash", IMAGE, "-c", script,
                     inp=pack + extra, timeout=3600)
            return int(out.strip().splitlines()[-1])
    tree = run(["git", "-C", str(ROOT), "-c", "core.autocrlf=false", "archive", "--format=tar", head, *paths]).stdout
    script = "set -e; mkdir -p /work/tree /work/pw; head -c %d | tar -C /work/tree -xf -; " % len(tree) + finish
    out = dk(*common, IMAGE, "-c", script, inp=tree + extra, timeout=3600)
    return int(out.strip().splitlines()[-1])


def start(name, cpus, mem, args, heavy=True):
    h = heavy_cmd() if heavy else None
    for _ in range(60):
        if h:
            r = run([*h, name, str(cpus), str(mem), *args], check=False, timeout=700)
            if r.returncode == 0:
                return
            if r.returncode != 75:
                raise RuntimeError("heavy wrapper: " + (r.stderr + r.stdout).decode("utf-8", "replace")[-400:])
            log("waiting for a place on the machine")
        else:
            dk("run", "-d", "--name", name, "--cpus", str(cpus), "--memory", f"{mem}g", *args)
            return
    raise RuntimeError("no place on the machine in nine hours")


def wait(name, hours, disk_gb):
    t0, last_du, v = time.time(), 0, None
    while v is None:
        time.sleep(30)
        try:
            st = dk("inspect", "-f", "{{.State.Status}} {{.State.ExitCode}} {{.State.OOMKilled}}", name, check=False).split()
        except (subprocess.TimeoutExpired, RuntimeError):
            continue
        if st and st[0] in ("exited", "dead"):
            v = {"exit": int(st[1]), "oom": st[2] == "true"}
        elif time.time() - t0 > hours * 3600:
            dk("kill", name, check=False)
            v = {"exit": 137, "killed": f"time limit of {hours} hours"}
        elif time.time() - last_du > 300:        # du walks Bazel's whole tree: minutes on a busy disk, so rarely
            last_du = time.time()
            try:
                du = dk("exec", name, "du", "-sm", "/work", check=False, timeout=600).split()
            except (subprocess.TimeoutExpired, RuntimeError):
                du = []
            if du and du[0].isdigit() and int(du[0]) > disk_gb * 1024:
                dk("kill", name, check=False)
                v = {"exit": 137, "killed": f"disk limit of {disk_gb} GB ({du[0]} MB)"}
    v["seconds"] = int(time.time() - t0)
    return v


def collect(vol):
    """bep.py runs in a second container, from our text on stdin, with the volume read-only and no network."""
    out = dk("run", "-i", "--rm", "--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--read-only",
             "--memory", "2g", "--mount", f"type=volume,src={vol},dst=/work,readonly", "--entrypoint", "python3", IMAGE, "-I", "-",
             inp=(HERE / "bep.py").read_bytes(), timeout=1800)
    return json.loads(out)


def container_run(a, head, plan, pj, is_main, name):
    vol = f"proofs-{dt.datetime.now().strftime('%m%d%H%M%S')}-{name[:10].lower()}".replace("_", "-")
    cname = vol
    comp, sha = pinned()
    if a.compiler:
        comp, sha = a.compiler, None
    env = {"PW_CPUS": a.cpus, "PW_MEMGB": a.mem, "PW_COMPILER": comp, "PW_DISKRW": 1 if is_main else 0, "PW_ANTT": 1,
           "PW_QUERY_ONLY": 1 if a.query else 0}
    args = ["--network", "none", "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--init", "--pids-limit", "8192",
            "--memory-swap", f"{a.mem}g", "--ulimit", "nofile=1048576:1048576", "--read-only", "--tmpfs", "/tmp:rw,exec,size=512m",
            "--mount", f"type=volume,src={vol},dst=/work", "--mount", f"type=volume,src={VOL_CACHE},dst=/cache,readonly",
            "--mount", f"type=volume,src={VOL_DISK},dst=/disk" + ("" if is_main else ",readonly"),
            *[x for k, v in env.items() for x in ("-e", f"{k}={v}")], "--entrypoint", "python3", IMAGE, "/work/pw/driver.py"]
    try:
        log(f"staging {head[:9]} into {vol}")
        size = stage(vol, head, plan, pj)
        log(f"staged {size} MB; starting the container (limits: {a.cpus} cpus, {a.mem} GB, {a.hours} h, {a.disk} GB disk)")
        start(cname, a.cpus, a.mem, args, heavy=not a.query)
        v = wait(cname, a.hours, a.disk)
        v["log_tail"] = dk("logs", "--tail", "15", cname, check=False)[-1200:]
        try:
            c = collect(vol)
        except Exception:
            a.keep = True
            raise
        return c, v, comp, sha
    finally:
        dk("rm", "-f", cname, check=False)
        if not a.keep:
            dk("volume", "rm", "-f", vol, check=False)


# ---- the one step with network ---------------------------------------------------------------------------------------------
PRIME = r"""set -u
mkdir -p /cache/locks /work/home /work/tmp; export HOME=/work/home
Q=(--repository_cache=/cache/repo --repo_contents_cache=/work/rcc --define checked=off --noshow_progress --keep_going)
cp /cache/compilers/%s /work/tree/rattle/build/rattle 2>/dev/null || { mkdir -p /work/tree/rattle/build; cp /cache/compilers/%s /work/tree/rattle/build/rattle; }
for ws in %s; do
  id=$(echo "$ws" | tr / _)
  cd /work/tree/$ws
  [ "$ws" = rattle ] || bazel --output_user_root=/work/bz mod deps --repository_cache=/cache/repo --repo_contents_cache=/work/rcc --lockfile_mode=update 2>&1 | tail -3
  bazel --output_user_root=/work/bz fetch "${Q[@]}" //... 2>&1 | tail -3
  [ "$ws" = rattle ] || { cp MODULE.bazel.lock /cache/locks/$id.lock && echo "lock $id: $(wc -c < MODULE.bazel.lock) bytes"; }
done
cd /work/tree/rattle && bazel --output_user_root=/work/bz build --nobuild "${Q[@]}" @antt_src//:antt 2>&1 | tail -2
ls /cache/locks; du -sm /cache/repo | cut -f1
"""


def prime(a):
    """Fills the cache volume: the repository cache (what Bazel's repository rules download) and one lock file per stack workspace
    (so that a run needs no registry). The only step with network: run it for a tree that maintainers have read, never for a pull
    request. A tree that later needs something new then ends as ERROR (not in the cache) until main has it."""
    head = git("rev-parse", a.commits[0] + "^{commit}")
    plan, changed, tree_paths = make_plan(None, head, True)
    pj = plan_json(plan, changed, tree_paths)
    vol = "proofs-prime"
    dk("volume", "rm", "-f", vol, check=False)
    comp, _ = pinned()
    stage(vol, head, plan, pj)
    script = PRIME % (comp, comp, " ".join(plan.workspaces))
    print(dk("run", "--rm", "--cpus", "4", "--memory", "12g", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
             "--mount", f"type=volume,src={vol},dst=/work", "--mount", f"type=volume,src={VOL_CACHE},dst=/cache",
             "--entrypoint", "bash", IMAGE, "-c", script, timeout=3000))
    dk("volume", "rm", "-f", vol, check=False)
    return 0


# ---- results ---------------------------------------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("commits", nargs="+", metavar="BASE HEAD", help="two commits; with --all only HEAD")
    ap.add_argument("--plan", action="store_true", help="only the workspaces and packages the change reaches (no container)")
    ap.add_argument("--query", action="store_true", help="also ask Bazel for the exact targets, build nothing")
    ap.add_argument("--all", action="store_true", help="every proof of HEAD")
    ap.add_argument("--prime", action="store_true", help="the one step WITH network: fill the cache volume from the tree of HEAD (main only)")
    ap.add_argument("--main", action="store_true", help="HEAD is the tree of main: trusted code, writes the disk cache, saves the state")
    ap.add_argument("--name", help="name in the result files (default: the short commit)")
    ap.add_argument("--compiler", help="a compiler file of the cache volume, instead of the pinned one (it is named in the result)")
    ap.add_argument("--cpus", type=int, default=12)
    ap.add_argument("--mem", type=int, default=28, help="GB")
    ap.add_argument("--hours", type=float, default=4.0)
    ap.add_argument("--disk", type=int, default=None, help="GB of the run's own volume (default 40; 120 for --all)")
    ap.add_argument("--keep", action="store_true", help="keep the run's volume")
    ap.add_argument("--state", default=str(STATE))
    a = ap.parse_args()
    if a.prime:
        return prime(a)
    base, head = (None, a.commits[0]) if a.all else (a.commits + [None])[:2]
    if not a.all and head is None:
        ap.error("give BASE and HEAD (or --all HEAD)")
    a.disk = a.disk or (120 if a.all else 40)
    base_c = git("rev-parse", base + "^{commit}") if base else None
    head_c = git("rev-parse", head + "^{commit}")
    plan, changed, tree_paths = make_plan(base_c, head_c, a.all)
    print_plan(plan, changed)
    if a.plan:
        return 0
    pj = plan_json(plan, changed, tree_paths)
    if not plan.selects_anything() and not a.all:
        print("\nNOTHING-RUN: the change reaches no proof target; nothing was run, so nothing is claimed.")
        return 0
    name = a.name or head_c[:9]
    started = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    c, v, comp, sha = container_run(a, head_c, plan, pj, a.main, name)
    state = Path(a.state)
    prev = json.loads((state / "main.json").read_text()) if (state / "main.json").exists() else None
    sha_run = c.get("compiler_sha256", "")
    targets = V.flatten(c, prev, a.main)
    left = [(p, w) for p, w in plan.left_out]
    verdict, text = V.judge(c, targets, a.main, v)
    if a.query:
        sel = sum(w["selected"] for w in c["workspaces"].values())
        tot = sum(w["all"] for w in c["workspaces"].values())
        if verdict != "ERROR":
            verdict, text = "QUERY-ONLY", f"{sel} of {tot} proof targets reached by the change; nothing was built, nothing is claimed"
        targets = {}
    if sha and sha_run and sha_run != sha:
        verdict, text = "ERROR", f"the compiler that ran has sha256 {sha_run[:16]}, the pinned one is {sha[:16]}: not judged"
    res = {"name": name, "commit": head_c, "tree": git("rev-parse", head_c + "^{tree}"), "base": base_c, "started": started,
           "finished": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), "seconds": v["seconds"], "container": {k: v[k] for k in ("exit", "oom", "killed") if k in v},
           "limits": {"cpus": a.cpus, "mem_gb": a.mem, "hours": a.hours, "disk_gb": a.disk}, "compiler": {"name": comp, "sha256": sha_run},
           "compiler_reached": any(p == "compiler" or p.startswith("compiler/") for p in plan.rattle_packages) or reach.RATTLE in plan.full,
           "bazel": c.get("bazel_version"), "workspaces": {k: {x: y for x, y in w.items() if x != "targets"} for k, w in c["workspaces"].items()},
           "targets": targets, "phases": c["phases"], "left_out": left, "trusted_input": a.main, "verdict": verdict, "verdict_text": text}
    out = state / "results"
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{dt.datetime.now().strftime('%Y%m%d-%H%M')}-{name}"
    (out / f"{stem}.txt").write_text(V.render(res), encoding="utf-8", newline="\n")
    (out / f"{stem}.comment.md").write_text(V.comment(res), encoding="utf-8", newline="\n")
    (out / f"{stem}.json").write_text(json.dumps(res, indent=1), encoding="utf-8", newline="\n")
    if a.main and not a.query and verdict != "ERROR" and not v.get("killed"):
        (state / "main.json").write_text(json.dumps(V.merge_main(prev, res), indent=1), encoding="utf-8", newline="\n")
    print()
    print(V.render(res))
    print(f"files: {out / stem}.txt  (and .comment.md, .json)")
    return 1 if verdict.startswith("FAIL") else (2 if verdict in ("INCOMPLETE", "ERROR") else 0)


if __name__ == "__main__":
    sys.exit(main())
