#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Makes the proof kit of one compiler from the kit of another that was built from the same commit.

  replay-prove-kit.py --kit rattle-x86_64-linux/prove --compiler rattle.exe --out KIT [--jobs N]

The results in a kit belong to the build of the compiler that made them. Bazel makes those of the compiler for Linux
(make-prove-kit.py), and the compiler for Windows needs its own. So this copies the texts and the recipe of the kit, checks the copy
against its KIT.json, and runs each step of the recipe with COMPILER. No result of the other kit is copied or read.
`cargo rattle prove --recheck` looks at the recipe with the same code.

N steps run at once (default: 1). The work is in a folder beside KIT, which is removed at the end, unless the process is killed. KIT is
there only once all steps ended well, and if the texts and the results are then still as the steps read and made them.
compare-prove-kits.py says whether two kits differ in more than the build of the compiler.
"""
import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from importlib.machinery import SourceFileLoader
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load(name):
    """The program NAME beside this one, as a module."""
    loader = SourceFileLoader(re.sub(r"\W", "_", name), str(HERE / name))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


cargo_rattle, packer = load("cargo-rattle"), load("make-prove-kit.py")
BIN = packer.BIN.rstrip("/")
die = packer.die


def check_commit(compiler, commit, unstamped):
    """The compiler and the kit's texts are of one commit: another library has other results. With UNSTAMPED the user vouches for a
    compiler that says no commit, as one that nobody released."""
    try:
        said = subprocess.run([str(compiler), "--version"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60).stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        die("%s can't be started (%s)" % (compiler, e))
    found = re.search(r"\(commit (\S+), target ", said)
    if found is not None and found[1] == "unknown":
        if not unstamped:
            die("%s doesn't say of which commit it is. If it was built from %s, add --unstamped" % (compiler, commit))
    elif found is None or found[1] != commit:
        die("%s says %r, and the kit's texts are of the commit %s" % (compiler, said, commit))


def copy_texts(kit, data, new):
    """Copies what the steps read of the kit KIT to NEW, and only then checks it: from here on nothing outside can change it."""
    names = ("logic.hashes", "linux_logic.hashes", "recipe.json")
    texts = {rel: entry for rel, entry in data["files"].items() if rel in names or rel.startswith("source/")}
    for rel in texts:
        if not cargo_rattle._kit_path_ok(rel) or rel.casefold().startswith("source/" + packer.BIN.split("/")[0]):
            die("the kit has %r among its texts, a place outside it or of a step's result" % rel)
        if not (kit / rel).is_file():
            die("%s lists %s, which is not there" % (kit / "KIT.json", rel))
        packer.copy_file(kit / rel, new / rel)
    copy = cargo_rattle.Kit(new, dict(data, files=texts))
    copy.verify()
    copy.read_recipe()
    copy.check_replay()
    return copy


def needs(steps):
    """For each step the numbers of those that make what it reads."""
    made = {path: number for number, step in enumerate(steps) for path in step["writes"]}
    result = []
    for number, step in enumerate(steps):
        words = [part for word in step["args"] + [step["copy_from"] or ""] for part in (word, word.partition("=")[2])]
        result.append({made[word] for word in words if word in made} - {number})
    return result


def hashes(path):
    """{name: hash} of each file in the folder PATH, or of the file PATH."""
    return {p.relative_to(path): packer.sha256_of(p) for p in (path, *path.rglob("*")) if p.is_file()}


def run_step(compiler, work, step):
    """Runs one step in WORK, or ends with what the compiler said. Returns {path: its hashes} of its results, and a line on the step."""
    for path in step["writes"]:
        (work / path).parent.mkdir(parents=True, exist_ok=True)
        if path.endswith(".cache"):  # a folder that Bazel makes before the step, and no result
            (work / path).mkdir(exist_ok=True)
    if step["copy_from"]:
        shutil.copytree(work / step["copy_from"], work / step["writes"][0])
    what = "%s of %s" % (step["mnemonic"][6:].lower(), step["label"])
    began = time.monotonic()
    try:
        with cargo_rattle._temporary_folder() as temporary:
            status, out, err = cargo_rattle._prove_exec([str(compiler)] + step["args"], work, cargo_rattle._step_environment(temporary), what)
    except cargo_rattle.StepTimedOut as e:
        die(str(e))
    said = out + "\n" + err  # a note begins its line
    if status != 0:
        die("the %s ended with the status %d and said:\n%s" % (what, status, said[-4000:]))
    if re.search(cargo_rattle._COMPILER_NOTE.pattern, said, re.M):
        die("the %s said that it checks no proof" % what)
    made = {path: hashes(work / path) for path in step["writes"] if not path.endswith(".cache")}
    missing = [path for path in made if not made[path]]
    if missing:
        die("the %s ended with the status 0 and made no %s" % (what, missing[0]))
    if step["copy_from"] and hashes(work / step["copy_from"]) == made[step["writes"][0]]:
        die("the %s ended with the status 0 and left %s as it was" % (what, step["writes"][0]))
    for path in step["writes"]:  # what antt keeps beside a result fills the disk, and no step reads it (rattle/bazel/step_cache.sh)
        shutil.rmtree(work / (path if path.endswith(".cache") else path + ".cache"), ignore_errors=True)
    return made, "%s (%.0f s)" % (what, time.monotonic() - began)


def replay(compiler, work, steps, jobs):
    """Runs all STEPS in WORK, JOBS at once, each after those that make what it reads. Returns {path: its hashes} of all results."""
    before, waiting, running, ended, results = needs(steps), list(range(len(steps))), {}, set(), {}
    with ThreadPoolExecutor(jobs) as pool:
        while waiting or running:
            for number in [n for n in waiting if before[n] <= ended][:jobs - len(running)]:
                waiting.remove(number)
                running[pool.submit(run_step, compiler, work, steps[number])] = number
            if not running:
                die("steps need each other in a circle")
            for job in wait(running, return_when=FIRST_COMPLETED)[0]:
                ended.add(running.pop(job))
                made, line = job.result()
                results.update(made)
                print("%d of %d: %s" % (len(ended), len(steps), line), flush=True)
    return results


def main(argv=None):
    cargo_rattle.read_exit_codes()
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--kit", type=Path, required=True, help="the kit (a folder `prove`) whose texts and recipe are used")
    p.add_argument("--compiler", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--unstamped", action="store_true", help="take a compiler that doesn't say of which commit it is")
    args = p.parse_args(argv)
    if args.jobs < 1:
        die("--jobs has to be at least 1")
    source, compiler, out = args.kit.resolve(), args.compiler.resolve(), args.out.resolve()
    if os.path.lexists(out):
        die("%s is there already" % out)
    if out.is_relative_to(source):
        die("%s is inside the kit %s, which has only the files that its KIT.json lists" % (out, source))
    if not compiler.is_file():
        die("%s is no file" % compiler)
    if not (source / "KIT.json").is_file():
        die("%s is no proof kit: it has no KIT.json" % source)
    try:
        data = json.loads((source / "KIT.json").read_text(encoding="utf-8"))
        commit, files, known = data["commit"], data["files"], (data["format"], data["library"]) == (packer.FORMAT, packer.LIBRARY)
    except (ValueError, KeyError, TypeError) as e:
        die("%s can't be read (%s)" % (source / "KIT.json", e))
    if not known or type(files) is not dict:
        die("%s is no kit that this program reads" % source)
    before = packer.sha256_of(compiler)
    check_commit(compiler, commit, args.unstamped)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=out.name + ".work-", dir=out.parent) as folder:
        work, new = Path(folder) / "root", Path(folder) / "kit"
        kit = copy_texts(source, data, new)
        shutil.copytree(new / "source", work)
        for name in ("logic.hashes", "linux_logic.hashes"):
            packer.copy_file(new / name, work / BIN / "bazel" / name)
        held = replay(compiler, work, kit.recipe, args.jobs)
        kit.verify()
        held.update({path.name: hashes(path) for path in (new / "source").iterdir()})
        held.update({"%s/bazel/%s" % (BIN, name): hashes(new / name) for name in ("logic.hashes", "linux_logic.hashes")})
        packer.copy_results(work / BIN, new)
        for path, was in held.items():
            if hashes(work / path) != was:
                die("%s changed while the steps ran" % path)
        if packer.sha256_of(compiler) != before:
            die("%s changed while it ran" % compiler)
        packer.seal(new, before, commit)
        if os.path.lexists(out):
            die("%s was made by somebody else meanwhile" % out)
        os.rename(new, out)


if __name__ == "__main__":
    main()
