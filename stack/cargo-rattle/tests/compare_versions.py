# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""Random indexes: what `cargo rattle add`, `update`, `update NAME`, `--precise` and `lock` choose, against Cargo.

    python3 compare_versions.py OUTDIR FIRST COUNT

Each seed is an index of 2 to 6 packages with a few versions, some yanked, and a program with the least versions of the
older releases. Cargo answers with `cargo generate-lockfile` from a local registry, without a connection. Checked besides:
every requirement is met, nothing yanked is taken, nothing goes down, a second `update` moves nothing, `lock --locked`
agrees, and `add` does not refuse where the least versions fit. One difference is on purpose and in the README: a package
stays on the line (first number, or first two below 1) of its entry, so a result older than Cargo's has a line that says
why. A seed with a finding stays in OUTDIR, and `found-FIRST.json` there says what. `test_against_cargo.py` runs a few.
"""
import hashlib, json, multiprocessing, os, random, re, shutil, subprocess, sys, zipfile
from pathlib import Path

TOOL = Path(__file__).resolve().parents[1] / "cargo-rattle"
POOL = ["0.1.0", "0.1.1", "0.1.2", "0.2.0", "0.2.1", "1.0.0", "1.0.1", "1.1.0", "1.2.0", "2.0.0"]
NAMES = ["pkga", "pkgb", "pkgc", "pkgd", "pkge", "pkgf"]


def num(v):
    return tuple(int(x) for x in v.split("."))


def meets(have, want):
    h, w = num(have), num(want)
    return h >= w and (h[0] == w[0] if w[0] else h[:2] == w[:2])


def generate(seed):
    r = random.Random(seed)
    n = r.randint(2, 6)
    index = {}
    lines = [["0.1.0", "0.1.1", "0.1.2"], ["1.0.0", "1.0.1", "1.1.0", "1.2.0"]]
    for i in range(n - 1, -1, -1):
        line = r.choice(lines)
        vers = r.sample(line, r.randint(1, len(line)))
        if r.random() < 0.2:
            vers += r.sample(["0.2.0", "0.2.1", "2.0.0"], r.randint(1, 2))
        vers.sort(key=num)
        releases = []
        deps = [NAMES[j] for j in range(i + 1, n) if r.random() < 0.4]
        for v in vers:
            if r.random() < 0.2:  # a release that needs something else than the one before
                deps = [NAMES[j] for j in range(i + 1, n) if r.random() < 0.4]
            requires = {}
            for d in deps:
                base = [x["vers"] for x in index[d]]
                requires[d] = r.choice(base[:max(1, (len(base) + 1) // 2)] if r.random() < 0.7 else base)
            releases.append({"vers": v, "requires": requires, "yanked": r.random() < 0.1, "old": False})
        keep = r.randint(1, len(releases))
        for k, rel in enumerate(releases):
            rel["old"] = k < keep
        index[NAMES[i]] = releases
    root = {}
    for d in r.sample(sorted(index), r.randint(1, min(3, n))):
        root[d] = r.choice([x["vers"] for x in index[d] if x["old"]])
    return index, root


def lowest(index, root):
    """The old state: the least versions of the old releases that meet every requirement."""
    chosen = {}
    while True:
        wants = list(root.items())
        for name, v in chosen.items():
            wants += [x for rel in index[name] if rel["vers"] == v for x in rel["requires"].items()]
        changed = False
        for dep, want in wants:
            if dep in chosen and meets(chosen[dep], want):
                continue
            fits = [x["vers"] for x in index[dep] if x["old"] and not x["yanked"] and meets(x["vers"], want)
                    and (dep not in chosen or meets(x["vers"], chosen[dep]))]
            if not fits:
                return None
            chosen[dep] = min(fits, key=num)
            changed = True
        if not changed:
            return chosen


def archive(folder, name, v, requires):
    path = folder / "arch" / ("%s-%s.zip" % (name, v))
    path.parent.mkdir(parents=True, exist_ok=True)
    top = "%s-%s/" % (name, v)
    manifest = {"name": name, "version": v, "crates": {name: {"path": "."}}}
    if requires:
        manifest["requires"] = requires
    with zipfile.ZipFile(path, "w") as z:
        for rel, text in (("Rattle.json", json.dumps(manifest)), ("src/lib.rt", "pub fn f() {}\n")):
            z.writestr(zipfile.ZipInfo(top + rel), text)
    return {"url": "https://example.org/%s-%s.zip" % (name, v), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def write(folder, index, root, state):
    shutil.rmtree(folder, ignore_errors=True)
    made = {}
    for name, releases in index.items():
        for x in releases:
            made[name, x["vers"]] = archive(folder, name, x["vers"], x["requires"])
        p = folder / "index" / "packages" / name[:2] / (name + ".json")
        p.parent.mkdir(parents=True, exist_ok=True)
        out = ['{"t":"owners","github":[{"id":1000001,"login":"someone"}]}']
        for x in releases:
            out.append(json.dumps({"t": "version", "vers": x["vers"], **made[name, x["vers"]],
                                   "size": 1, "crates": [name], "requires": x["requires"], "license": "Apache-2.0"}))
        out += [json.dumps({"t": "yank", "vers": x["vers"], "reason": "r"}) for x in releases if x["yanked"]]
        p.write_text("\n".join(out) + "\n")
        c = folder / "registry" / "index" / name[:2] / name[2:4] / name
        c.parent.mkdir(parents=True, exist_ok=True)
        c.write_text("".join(json.dumps({
            "name": name, "vers": x["vers"], "cksum": "0" * 64, "features": {}, "yanked": x["yanked"],
            "deps": [{"name": d, "req": "^" + w, "features": [], "optional": False, "default_features": True,
                      "target": None, "kind": "normal"} for d, w in x["requires"].items()]}) + "\n" for x in releases))
    app = folder / "app"
    (app / "src").mkdir(parents=True)
    (app / "src" / "main.rt").write_text("")
    (app / "Rattle.json").write_text(json.dumps({
        "name": "app", "version": "0.1.0", "crates": {"app": {"path": ".", "deps": ["std"]}}, "requires": root,
        "packages": {n: {"version": v, **made[n, v]} for n, v in state.items()}}))
    car = folder / "car"
    (car / "src").mkdir(parents=True)
    (car / "src" / "main.rs").write_text("fn main() {}\n")
    (car / "Cargo.toml").write_text('[package]\nname = "app"\nversion = "0.1.0"\nedition = "2021"\n[dependencies]\n'
                                    + "".join('%s = "%s"\n' % x for x in root.items()) + "[workspace]\n")
    (car / ".cargo").mkdir()
    (car / ".cargo" / "config.toml").write_text(
        '[source.crates-io]\nreplace-with = "local"\n[source.local]\nlocal-registry = "%s"\n' % (folder / "registry").as_posix())


def cargo_says(folder):
    car = folder / "car"
    done = subprocess.run(["cargo", "generate-lockfile", "--offline"], cwd=car, capture_output=True, text=True)
    if done.returncode:
        return None, done.stderr.strip()[-300:]
    found = re.findall(r'name = "([^"]+)"\nversion = "([^"]+)"', (car / "Cargo.lock").read_text())
    out = {}
    for name, v in found:
        if name != "app":
            out.setdefault(name, []).append(v)
    return out, ""


def rattle(tool, folder, *words):
    done = subprocess.run([sys.executable, "-B", str(tool), "update", *words, "--index", str(folder / "index")],
                          cwd=folder / "app", capture_output=True, text=True)
    data = json.loads((folder / "app" / "Rattle.json").read_text())
    return done.returncode, done.stdout + done.stderr, {n: e["version"] for n, e in data["packages"].items()}


def invalid(index, root, state, new):
    bad = []
    wants = [("the program", d, w) for d, w in root.items()]
    for name, v in new.items():
        rel = [x for x in index[name] if x["vers"] == v][0]
        wants += [(name, d, w) for d, w in rel["requires"].items()]
        if rel["yanked"] and state.get(name) != v:
            bad.append("yanked %s %s taken" % (name, v))
        if name in state and not meets(v, state[name]):
            bad.append("%s %s -> %s" % (name, state[name], v))
    bad += ["%s wants %s %s, has %s" % (a, d, w, new.get(d)) for a, d, w in wants if d not in new or not meets(new[d], w)]
    return bad


def needed(index, root, versions):
    seen, todo = set(), list(root)
    while todo:
        n = todo.pop()
        if n not in seen:
            seen.add(n)
            todo += [d for x in index[n] if x["vers"] == versions.get(n) for d in x["requires"]]
    return seen


def one(job):
    out, seed = job
    tool = TOOL
    index, root = generate(seed)
    state = lowest(index, root)
    if state is None:
        return []
    r = random.Random(seed * 7 + 1)
    folder = out / ("v%d" % seed)
    found = []

    def say(kind, **more):
        found.append({"kind": kind, "seed": seed, "root": root, "state": state, **more})

    write(folder, index, root, state)
    car, why = cargo_says(folder)
    code, text, new = rattle(tool, folder)
    if code == 0:
        for b in invalid(index, root, state, new):
            say("invalid", what=b, text=text)
        if car is not None and all(len(v) == 1 for v in car.values()):
            # (a package that `update` adds gets the least version, on purpose: the README)
            differ = {n: (v[0], new.get(n)) for n, v in car.items() if new.get(n) != v[0] and (n in state or n not in new)}
            if differ:
                older = all(b is not None and num(b) < num(a) for a, b in differ.values())
                say("older than cargo" if older else "other than cargo", differ=differ, text=text)
        for words in (["--locked"], []):  # the lock that `update` wrote is the one that `lock` finds
            done = subprocess.run([sys.executable, "-B", str(tool), "lock", "--offline", "--archives", str(folder / "arch"), *words], cwd=folder / "app",
                                  capture_output=True, text=True)
            said = done.stdout + done.stderr
            if done.returncode != 0 or (not words and "unchanged" not in said):
                say("lock after update", words=words, text=said[-600:])
        code2, text2, new2 = rattle(tool, folder)
        if code2 != 0 or any(new2.get(n) != new.get(n) for n in {*new, *new2} if n in state):
            say("second update moves", new=new, new2=new2, text=text2)
    else:
        if "Traceback" in text:
            say("traceback", text=text)
        if car is not None and all(len(v) == 1 and (n not in state or meets(v[0], state[n])) for n, v in car.items()):
            say("refuses where cargo finds", cargo=car, text=text[-500:])
    # one package by name, and by --precise
    name = r.choice(sorted(state))
    write(folder, index, root, state)
    code, text, new = rattle(tool, folder, name)
    if "Traceback" in text:
        say("traceback", text=text)
    elif code == 0:
        for b in invalid(index, root, state, new):
            say("invalid NAME", what=b, name=name, text=text)
    want = r.choice([x["vers"] for x in index[name]])
    write(folder, index, root, state)
    code, text, new = rattle(tool, folder, name, "--precise", want)
    if "Traceback" in text:
        say("traceback", text=text)
    elif code == 0:
        down = dict(state, **{name: want})  # a version that is named may be older, or yanked
        for b in invalid(index, root, down, new):
            say("invalid precise", what=b, name=name, want=want, text=text)
        if new[name] != want:
            say("precise not taken", name=name, want=want, text=text)
    # `add NAME@VERSION` into an empty program: the least versions, as far as any set fits
    name = r.choice(sorted(root))
    every = {n: [dict(x, old=True) for x in rels] for n, rels in index.items()}
    best = lowest(every, {name: root[name]})
    write(folder, index, {}, {})
    done = subprocess.run([sys.executable, "-B", str(tool), "add", "%s@%s" % (name, root[name]), "--index",
                           str(folder / "index")], cwd=folder / "app", capture_output=True, text=True)
    text = done.stdout + done.stderr
    got = {n: e["version"] for n, e in json.loads((folder / "app" / "Rattle.json").read_text())["packages"].items()}
    if "Traceback" in text:
        say("traceback", text=text)
    elif done.returncode == 0:
        asked = [x for x in index[name] if x["vers"] == root[name]][0]
        for b in invalid(index, {name: root[name]}, {name: root[name]} if asked["yanked"] else {}, got):
            say("invalid add", what=b, name=name, got=got, text=text)
        if best is not None and not asked["yanked"]:  # (the least versions are those of releases that are not)
            # (the version that is named is taken as it is, also a yanked one)
            lower = {n: (got.get(n), v) for n, v in best.items() if n != name and (n not in got or num(got[n]) < num(v))}
            if lower:
                say("add below the least", differ=lower, text=text)
    elif best is not None and all(rel["vers"] != best[n] or not rel["yanked"] for n in best for rel in index[n]):
        say("add refuses where the least versions fit", best=best, name=name, text=text[-500:])
    if not found:
        shutil.rmtree(folder, ignore_errors=True)
    return found


def main():
    out = Path(sys.argv[1]).resolve()
    first, count = int(sys.argv[2]), int(sys.argv[3])
    out.mkdir(parents=True, exist_ok=True)
    found, ran = [], 0
    with multiprocessing.Pool(int(os.environ.get("JOBS", "4"))) as pool:
        for got in pool.imap(one, [(out, s) for s in range(first, first + count)], chunksize=4):
            ran += 1
            found += got
    kinds = {}
    for f in found:
        kinds.setdefault(f["kind"], []).append(f["seed"])
    print(ran, "seeds;", {k: (len(v), v[:6]) for k, v in kinds.items()})
    (out / ("found-%d.json" % first)).write_text(json.dumps(found, indent=1))


if __name__ == "__main__":
    main()
