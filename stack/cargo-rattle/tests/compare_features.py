# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""Random programs, written for Cargo and for `cargo rattle`: are the same packages built, with the same features?

    python3 compare_features.py OUTDIR FIRST COUNT [--listed] [--workspace] [--dev]

Each seed is 2 to 7 packages in folders, as `Cargo.toml` and as `Rattle.json`, with only what both can say, and five sets
of the feature flags. Cargo answers with `cargo tree`, `cargo rattle` with what it would hand to its compiler; nothing is
compiled. `--listed` gives every package a `packages` with all that it reaches, as `add` writes them; `--workspace` makes
some of them members; `--dev` adds dev-dependencies, compared as `test` takes them. A program that differs stays in OUTDIR,
and `differ-FIRST.json` there says how. `test_against_cargo.py` runs a few seeds where `cargo` is found.
"""
import argparse, contextlib, importlib.machinery, importlib.util, io, json, multiprocessing, os, random, shutil, subprocess, sys
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "cargo-rattle"


def load(tool):
    loader = importlib.machinery.SourceFileLoader("cr", str(tool))
    spec = importlib.util.spec_from_loader("cr", loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["cr"] = mod
    loader.exec_module(mod)
    return mod


def generate(seed, dev_too):
    r = random.Random(seed)
    n = r.randint(2, 7)
    pkgs = [{"name": "p%d" % i, "deps": {}, "features": {}, "dev": {}} for i in range(n)]
    for i in range(n - 1, -1, -1):
        p = pkgs[i]
        own = ["f%d" % k for k in range(r.randint(0, 4))]
        for j in range(i + 1, n):
            if r.random() < (0.45 if j == i + 1 else 0.3):
                t = pkgs[j]
                p["deps"][t["name"]] = {"optional": r.random() < 0.45, "default": r.random() < 0.7,
                                        "features": sorted(r.sample(sorted(t["all"]), min(len(t["all"]), r.choice([0, 0, 1, 2]))))}
        optional = [d for d, s in p["deps"].items() if s["optional"]]
        # which optional dependencies some feature names with `dep:` (those get no feature of their own name)
        by_dep = [d for d in optional if own and r.random() < 0.3]
        implicit = [d for d in optional if d not in by_dep]
        names = own + (["default"] if r.random() < 0.6 else [])
        for f in names:
            items = []
            for _ in range(r.choice([0, 1, 2, 2, 3, 4])):
                kind = r.choice(["own", "dep", "slash", "slash", "weak", "weak", "implicit"])
                if kind == "own" and own:
                    items.append(r.choice(own))
                elif kind == "dep" and by_dep:
                    items.append("dep:" + r.choice(by_dep))
                elif kind in ("slash", "weak") and p["deps"]:
                    d = r.choice(sorted(optional if kind == "weak" else p["deps"]) or [None])
                    if d and pkgs[int(d[1:])]["all"]:
                        items.append("%s%s/%s" % (d, "?" if kind == "weak" else "", r.choice(sorted(pkgs[int(d[1:])]["all"]))))
                elif kind == "implicit" and implicit:
                    items.append(r.choice(implicit))
            p["features"][f] = [x for x in dict.fromkeys(items) if x != f]
        for d in by_dep:
            if not any("dep:" + d in v for v in p["features"].values()):
                p["features"].setdefault(r.choice(names or ["f9"]), []).append("dep:" + d)
        p["all"] = set(p["features"]) | {d for d in implicit}
    # every package is a dependency of one before it: an entry that nothing requires is a thing Cargo cannot say
    for j in range(1, n):
        if not any(pkgs[j]["name"] in q["deps"] for q in pkgs[:j]):
            pkgs[r.randrange(j)]["deps"][pkgs[j]["name"]] = {"optional": False, "default": True, "features": []}
    if dev_too:
        root = pkgs[0]
        for t in pkgs[1:]:
            if t["name"] not in root["deps"] and r.random() < 0.3:
                root["dev"][t["name"]] = {"optional": False, "default": r.random() < 0.7,
                                          "features": sorted(r.sample(sorted(t["all"]), min(len(t["all"]), r.choice([0, 1]))))}
    root = pkgs[0]
    flags = []
    for _ in range(5):
        items = []
        for _ in range(r.choice([0, 0, 1, 2])):
            if root["all"] and r.random() < 0.6:
                items.append(r.choice(sorted(root["all"])))
            elif root["deps"]:
                d = r.choice(sorted(root["deps"]))
                t = pkgs[int(d[1:])]
                if t["all"]:
                    weak = "?" if root["deps"][d]["optional"] and r.random() < 0.5 else ""
                    items.append("%s%s/%s" % (d, weak, r.choice(sorted(t["all"]))))
        flags.append({"features": items, "all": r.random() < 0.15, "nodefault": r.random() < 0.3})
    return pkgs, flags


def write(folder, pkgs, members=(), listed_too=False):
    shutil.rmtree(folder, ignore_errors=True)
    byname = {p["name"]: p for p in pkgs}
    root = pkgs[0]

    def listed_by(who):
        seen, todo = [], list(who["deps"]) + list(who["dev"])
        while todo:
            n = todo.pop()
            if n not in seen:
                seen.append(n)
                todo += list(byname[n]["deps"])
        out = {}
        for n in sorted(seen):
            out[n] = {"version": "0.1.0", "path": "../" + n}
            if who["deps"].get(n, {}).get("optional"):
                out[n]["optional"] = True
        return out

    for p in pkgs:
        d = folder / p["name"]
        (d / "src").mkdir(parents=True)
        (d / "src" / "lib.rs").write_text("")
        toml = '[package]\nname = "%s"\nversion = "0.1.0"\nedition = "2021"\n' % p["name"]
        for table, deps in (("dependencies", p["deps"]), ("dev-dependencies", p["dev"])):
            toml += "[%s]\n" % table
            for name, s in deps.items():
                toml += '%s = { path = "../%s", optional = %s, default-features = %s, features = %s }\n' % (
                    name, name, str(s["optional"]).lower(), str(s["default"]).lower(), json.dumps(s["features"]))
        toml += "[features]\n" + "".join("%s = %s\n" % (f, json.dumps(v)) for f, v in p["features"].items())
        if members:
            pass
        elif p is root:
            toml += "[workspace]\n"
        (d / "Cargo.toml").write_text(toml)
        requires = {}
        for name, s in list(p["deps"].items()) + list(p["dev"].items()):
            want = {"version": "0.1.0"}
            if s["optional"]:
                want["optional"] = True
            if not s["default"]:
                want["default_features"] = False
            if s["features"]:
                want["features"] = s["features"]
            requires[name] = want if len(want) > 1 else "0.1.0"
        crate = {"path": ".", "deps": ["std"] + list(p["deps"])}
        if p["dev"]:
            crate["test_deps"] = list(p["dev"])
        m = {"name": p["name"], "version": "0.1.0", "crates": {p["name"]: crate}, "features": p["features"]}
        if requires:
            m["requires"] = requires
        if p is root or p["name"] in members or listed_too:
            listed = listed_by(p)
            if listed:
                m["packages"] = listed
        (d / "Rattle.json").write_text(json.dumps(m))


    if members:
        (folder / "Cargo.toml").write_text('[workspace]\nresolver = "2"\nmembers = %s\n' % json.dumps([p["name"] for p in pkgs]))
        (folder / "Rattle.json").write_text(json.dumps({"workspace": {"members": list(members)}}))


def cargo_says(folder, flags, member="p0", dev=False, workspace=False):
    cmd = ["cargo", "tree", "--offline", "--prefix", "none", "-e", "normal,dev" if dev else "normal", "-f", "{p}|{f}"]
    cmd += ["-p", member] if workspace else []
    if flags["features"]:
        cmd += ["--features", ",".join(flags["features"])]
    cmd += ["--all-features"] if flags["all"] else []
    cmd += ["--no-default-features"] if flags["nodefault"] else []
    done = subprocess.run(cmd, cwd=folder if workspace else folder / member, capture_output=True, text=True)
    if done.returncode:
        return "refused", done.stderr.strip().splitlines()[-6:]
    out = {}
    for line in done.stdout.splitlines():
        if "|" in line:
            what, features = line.rsplit("|", 1)
            features = features.replace(" (*)", "")
            out.setdefault(what.split()[0], set()).update(f for f in features.split(",") if f)
    return "ok", {k: sorted(v) for k, v in out.items()}


def rattle_says(cr, folder, flags, member="p0", dev=False):
    args = argparse.Namespace(manifest_path=str(folder / member / "Rattle.json"), features=[",".join(flags["features"])],
                              all_features=flags["all"], no_default_features=flags["nodefault"], quiet=True, offline=True,
                              locked=False, warned=True, cmd="build", target_dir=None)
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(err):
            project = cr.load_project(args)
            order = cr.crate_order(project, [member] + (project.crates[member].test_deps if dev else []))
    except SystemExit as e:
        return "refused", (err.getvalue() + str(e.code)).strip().splitlines()[-3:]
    on = {project.crates[c].package.name for c in order}
    return "ok", {p: project.package_features.get(p, []) for p in on}


def one(job):
    """What the two say about the program of one seed, as [(kind, seed, flags, cargo, rattle)]."""
    out, seed, how = job
    cr = sys.modules.get("cr") or load(TOOL)
    dev, workspace = "--dev" in how, "--workspace" in how
    pkgs, flags = generate(seed, dev)
    folder = out / ("s%d" % seed)
    r = random.Random(seed * 3 + 2)
    members = ["p0"] + [p["name"] for p in pkgs[1:] if r.random() < 0.4] if workspace else []
    write(folder, pkgs, members, "--listed" in how)
    results = []
    for f in flags:
        for member in members or ["p0"]:
            mine = f
            if member != "p0":
                have = next(p["all"] for p in pkgs if p["name"] == member)
                mine = dict(f, features=sorted(x for x in have if r.random() < 0.3))
            a, b = cargo_says(folder, mine, member, dev, workspace), rattle_says(cr, folder, mine, member, dev)
            kind = "same" if a == b else "both refused" if a[0] == b[0] == "refused" else "differ"
            results.append((kind, seed, dict(mine, member=member), a, b))
    if all(r[0] != "differ" for r in results):
        shutil.rmtree(folder, ignore_errors=True)
    return results


def main():
    out, first, count = Path(sys.argv[1]).resolve(), int(sys.argv[2]), int(sys.argv[3])
    jobs = [(out, seed, sys.argv[4:]) for seed in range(first, first + count)]
    seen, differ = {"same": 0, "both refused": 0, "differ": 0}, []
    with multiprocessing.Pool(int(os.environ.get("JOBS", "4"))) as pool:
        for results in pool.imap(one, jobs, chunksize=4):
            for kind, seed, f, a, b in results:
                seen[kind] += 1
                if kind == "differ":
                    differ.append({"seed": seed, "flags": f, "cargo": a, "rattle": b})
    print(seen, "programs", len({d["seed"] for d in differ}))
    (out / ("differ-%d.json" % first)).write_text(json.dumps(differ, indent=1))


if __name__ == "__main__":
    main()
