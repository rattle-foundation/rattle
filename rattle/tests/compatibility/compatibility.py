#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Do the programs that a release built still build, run and prove with a newer package?

    compatibility.py --package FOLDER --sources REPOSITORY [--record] [--only NAME]... [-j N]

FOLDER is an unpacked Linux package (rattle, std/, prove/, cargo-rattle, antt). Each program of
programs.json is copied into a fresh folder, built, run, tested and proved with that package, and
what happened is compared with expected/NAME.json and expected/NAME.statements. Any difference
fails. --record writes these files in place of comparing. See README.md.

Exit status: 0 nothing changed, 1 something changed, 2 the check could not run.
"""

import argparse
import concurrent.futures
import difflib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE_FOLDERS = ("src", "specs", "proofs", "lemmas")
# the definitions of a contracts module that say what a clause means
CLAUSE = re.compile(
    r"-(requires|ensures|total_if|panics_only_if|canceled|always|invariant|spec)(-[^.\"]*)?(\.@abbrev)?$")
# lines that say nothing of their own: an alias of another definition, a wrapper around one, and the
# clause of a function that wrote none
EMPTY = re.compile(
    r'"[^"]+" = (\(lam [^ ()]+ )*('
    r'\(def "[^"]*"( 𝓁)*\)'
    r'|\(\(def "RattleOwnership\.Formula\.Binders\.Raised" .*'
    r'|\(\(def "RattleGenerated\.Logic\.Claims\.(AllOf|AnyOf)" 𝓁\) \(\(def "RattleGenerated\.Logic\.nil" 𝓁 \+ 1\) \(Type 𝓁\)\)\)'
    r')\)*$')
TIMEOUT = 900


class Broken(Exception):
    """The check itself can't run."""


def run(command, cwd, env, stdin=b""):
    try:
        done = subprocess.run(command, cwd=cwd, env=env, input=stdin, capture_output=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return "timeout", "", "timeout after %d s" % TIMEOUT
    return done.returncode, done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace")


def first_error(text):
    lines = text.splitlines()
    for line in lines:
        if line.lstrip().startswith(("error", "Error")):
            return line.strip()[:200]
    return lines[-1].strip()[:200] if lines else ""


def source_files(folder):
    """The files that are the program, as (relative path, path). Build output and pages are not."""
    found = []
    for path in sorted(folder.rglob("*")):
        relative = path.relative_to(folder)
        if not path.is_file() or "target" in relative.parts or "__pycache__" in relative.parts:
            continue
        if path.name in ("BUILD.bazel", "README.md", "output", "expected.txt", "Rattle.lock.json"):
            continue
        found.append((relative.as_posix(), path))
    return found


def parts(entry, sources, corpus):
    """The folders that make the program up, as (place in the package, folder): the program's own,
    and each crate that it needs, under crates/."""
    main = corpus / entry["own"] if "own" in entry else sources / entry["from"]
    others = sorted(entry.get("with", {}).items())
    return [("", main)] + [("crates/%s/" % crate, sources / folder) for crate, folder in others]


def source_hash(entry, sources, corpus):
    digest = hashlib.sha256(json.dumps(entry, sort_keys=True).encode())
    for place, folder in parts(entry, sources, corpus):
        for name, path in source_files(folder):
            digest.update((place + name).encode() + b"\0" + path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()


def lay_out(entry, sources, corpus, work):
    """A cargo rattle package of the program in `work`."""
    for place, folder in parts(entry, sources, corpus):
        for name, path in source_files(folder):
            # of a crate that the program needs, only the crate
            if place and name.split("/")[0] not in SOURCE_FOLDERS:
                continue
            if place + name in entry.get("omit", []):
                continue
            target = work / (place + name)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
    if not (work / "Rattle.json").is_file():
        name = entry["crate"]
        crates = {name: {"path": ".", "deps": entry.get("deps", ["std"])}}
        for crate, deps in entry.get("crate_deps", {}).items():
            crates[crate] = {"path": "crates/" + crate, "deps": deps}
        manifest = {"name": re.sub("[^a-z0-9]", "", name), "version": "0.1.0", "crates": crates}
        (work / "Rattle.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def statements(work, package, env):
    """What the clauses of the program's crates mean, as the kernel holds them."""
    out = []
    crates = work / "target" / "prove" / "crates"
    for theorem in sorted(crates.glob("*/*.theorem.cache")):
        crate = theorem.name[: -len(".theorem.cache")]
        for module in sorted(theorem.glob("Rattle-%s-*contracts.oantt" % crate)):
            code, text, error = run([str(package / "antt"), "print", str(module)], work, env)
            if code != 0:
                raise Broken("antt print %s: %s" % (module.name, first_error(error or text)))
            for line in text.splitlines():
                if line.startswith('"'):
                    name = line[1:].split('"', 1)[0]
                    if CLAUSE.search(name) and line.startswith('"%s" = ' % name) and not EMPTY.match(line):
                        out.append(line)
    return "".join(line + "\n" for line in sorted(out))


def proved_names(work):
    record = work / "target" / "prove" / "record.json"
    if not record.is_file():
        return None
    programs = json.loads(record.read_text(encoding="utf-8")).get("programs", {})
    return {name: entry.get("named", {}) for name, entry in sorted(programs.items())}


def outcome(binary, work, env, entry):
    stdin = entry.get("stdin", "").encode()
    code, out, err = run([str(binary)] + entry.get("args", []), work, env, stdin)
    result = {"status": code, "stdout": out}
    if code != 0:
        # a panic's line, without where the standard library stands
        result["stderr"] = [re.sub(r":\d+:\d+", "", line) for line in err.splitlines()[:3]]
    return result


def cargo(package, verb, work, env, *more):
    return run([sys.executable, str(package / "cargo-rattle"), verb, "--compiler", str(package)] + list(more), work, env)


def observe(entry, sources, corpus, package, scratch):
    """Everything that is compared, and the time it took."""
    started = time.monotonic()
    absent = [str(folder.name) for _, folder in parts(entry, sources, corpus) if not folder.is_dir()]
    if absent:
        return {"missing": "no folder %s" % ", ".join(absent)}, "", 0.0
    work = Path(scratch) / entry["name"] / "package"
    work.mkdir(parents=True)
    lay_out(entry, sources, corpus, work)
    env = dict(os.environ)
    env.update(HOME=str(work.parent), RATTLE_COMPILER=str(package), PATH="%s:%s" % (package, env.get("PATH", "")),
               ANTT_CACHE_DIR=str(work.parent / "antt-cache"))
    seen = {"source": source_hash(entry, sources, corpus)}
    what = ""

    code, out, err = cargo(package, "build", work, env)
    seen["build"] = "ok" if code == 0 else "refused: " + first_error(err + out)
    crate = entry["crate"]
    binary = work / "target" / "debug" / crate
    if code == 0 and binary.is_file() and not entry.get("no_run"):
        seen["run"] = outcome(binary, work, env, entry)

    if entry.get("test"):
        code, out, err = cargo(package, "test", work, env)
        lines = sorted(line for line in out.splitlines() if line.startswith("test ") and " ... " in line)
        summary = re.findall(r"test result: \w+\. \d+ passed; \d+ failed", out)
        seen["test"] = {"status": code, "lines": lines, "summary": summary}

    if entry.get("no_prove"):
        # built and run only: said in the record, so that it is not mistaken for a proof
        seen["prove"] = "not asked"
        shutil.rmtree(work.parent, ignore_errors=True)
        return steady(seen, scratch), what, time.monotonic() - started

    code, out, err = cargo(package, "prove", work, env)
    proved = re.findall(r"Proved (`.*?`(?:, `.*?`)*)", out + err)
    if code == 0 and proved:
        seen["prove"] = "proved"
        seen["proved"] = proved
        seen["axioms"] = sorted(set(re.findall(r"^\s*axiom .*$", out + err, re.M)))
        seen["items"] = proved_names(work)
        what = statements(work, package, env)
        verified = work / "target" / "prove" / "bin" / crate
        if "run" in seen:
            seen["proved_run"] = outcome(verified, work, env, entry) if verified.is_file() else "no executable"
    else:
        seen["prove"] = "not proved: " + (first_error(err + out) or "exit %s without `Proved`" % code)

    # wrong variants: each still builds, and none may be proved
    for number, edit in enumerate(entry.get("reject", [])):
        target = work / edit["file"]
        text = target.read_text(encoding="utf-8")
        if text.count(edit["old"]) != 1:
            seen["reject%d" % number] = "the text to change is not there exactly once"
            continue
        target.write_text(text.replace(edit["old"], edit["new"]), encoding="utf-8")
        built, _, _ = cargo(package, "build", work, env)
        code, out, err = cargo(package, "prove", work, env)
        target.write_text(text, encoding="utf-8")
        if code == 0 or "Proved `" in out + err:
            seen["reject%d" % number] = "PROVED a wrong variant"
        elif built != 0:
            seen["reject%d" % number] = "the wrong variant does not build, so it tests nothing"
        else:
            seen["reject%d" % number] = "refused"

    shutil.rmtree(work.parent, ignore_errors=True)
    return steady(seen, scratch), what, time.monotonic() - started


def steady(value, scratch):
    """`value` without the folder of this run, which every run names anew."""
    if isinstance(value, str):
        return value.replace(str(Path(scratch).resolve()), "<scratch>").replace(scratch, "<scratch>")
    if isinstance(value, dict):
        return {key: steady(item, scratch) for key, item in value.items()}
    if isinstance(value, list):
        return [steady(item, scratch) for item in value]
    return value


def differences(name, seen, what, expected):
    """One line for each thing that changed."""
    record_file = expected / (name + ".json")
    if not record_file.is_file():
        return ["no record: run with --record and read what it wrote"]
    old = json.loads(record_file.read_text(encoding="utf-8"))
    found = []
    if old.get("prove") == "proved" and seen.get("prove") != "proved":
        how = "it still builds" if seen.get("build") == "ok" else "and it no longer builds"
        found.append("NO LONGER PROVED, %s: %s" % (how, seen.get("prove")))
    for key in sorted(set(old) | set(seen)):
        if old.get(key) != seen.get(key):
            found.append("%s: %s -> %s" % (key, json.dumps(old.get(key))[:300], json.dumps(seen.get(key))[:300]))
    statement_file = expected / (name + ".statements")
    before = statement_file.read_text(encoding="utf-8") if statement_file.is_file() else ""
    if before != what:
        changed = [line[:240] for line in difflib.unified_diff(before.splitlines(), what.splitlines(), lineterm="", n=0)
                   if line.startswith(("-\"", "+\""))]
        found.append("STATEMENTS changed: what a clause means is not what was recorded")
        found += changed[:8]
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--sources", required=True, type=Path, help="the tree that the `from` programs are read from")
    parser.add_argument("--corpus", type=Path, default=HERE, help="where programs.json and expected/ are")
    parser.add_argument("--record", action="store_true")
    parser.add_argument("--only", action="append", default=[])
    parser.add_argument("-j", "--jobs", type=int, default=4)
    parser.add_argument("--json", type=Path, help="also write the results here")
    args = parser.parse_args()
    corpus = args.corpus.resolve()
    package, sources = args.package.resolve(), args.sources.resolve()
    for needed in ("rattle", "cargo-rattle", "antt", "std", "prove"):
        if not (package / needed).exists():
            raise Broken("%s is not a package with a proof kit: no %s" % (package, needed))
    programs = json.loads((corpus / "programs.json").read_text(encoding="utf-8"))["programs"]
    names = [entry["name"] for entry in programs]
    if not programs or len(set(names)) != len(names):
        raise Broken("programs.json is empty or names a program twice")
    unknown = sorted(set(args.only) - set(names))
    if unknown:
        raise Broken("no program %s" % ", ".join(unknown))
    chosen = [entry for entry in programs if not args.only or entry["name"] in args.only]
    expected = corpus / "expected"
    changed, results = 0, {}
    orphans = sorted(path.stem for path in expected.glob("*.json") if path.stem not in names)
    for name in orphans:
        print("FAIL %-32s a record with no program in programs.json" % name)
        changed += 1
    with tempfile.TemporaryDirectory() as scratch, concurrent.futures.ThreadPoolExecutor(args.jobs) as pool:
        futures = {pool.submit(observe, entry, sources, corpus, package, scratch): entry["name"] for entry in chosen}
        for future in concurrent.futures.as_completed(futures):
            name = futures[future]
            seen, what, seconds = future.result()
            results[name] = {"seconds": round(seconds, 1), "seen": seen}
            verdict = "missing" if "missing" in seen else \
                "proved" if seen["prove"] == "proved" else "built" if seen["build"] == "ok" else "refused"
            if args.record:
                if "missing" in seen or any(str(v).startswith(("PROVED", "the ")) for k, v in seen.items() if k.startswith("reject")):
                    print("FAIL %-32s not recorded: %s" % (name, json.dumps(seen)[:400]))
                    changed += 1
                    continue
                expected.mkdir(exist_ok=True)
                (expected / (name + ".json")).write_text(json.dumps(seen, indent=1, sort_keys=True) + "\n", encoding="utf-8")
                (expected / (name + ".statements")).write_text(what, encoding="utf-8")
                note = "" if verdict == "proved" else "  " + (seen["build"] if verdict == "refused" else seen["prove"])[:300]
                print("rec  %-32s %-7s %6.1fs%s" % (name, verdict, seconds, note), flush=True)
                continue
            found = differences(name, seen, what, expected)
            changed += bool(found)
            results[name]["changes"] = found
            print("%-4s %-32s %-7s %6.1fs" % ("FAIL" if found else "ok", name, verdict, seconds), flush=True)
            for line in found:
                print("       " + line)
    if args.json:
        args.json.write_text(json.dumps(results, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print("%d programs, %d changed, %.0f s of work" % (len(chosen), changed, sum(r["seconds"] for r in results.values())))
    return 1 if changed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Broken as error:
        print("error: %s" % error, file=sys.stderr)
        sys.exit(2)
