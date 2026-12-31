#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Does the changed code still get past the front end that builds the first compiler?

    python3 tools/ci/source_check.py --base SHA              # the crates that the change since SHA touches
    python3 tools/ci/source_check.py --crates files          # these
    python3 tools/ci/source_check.py --planted               # the planted bug: passes only if it is refused

A build from source compiles the compiler with the reference front end (rattle/reference), which takes
less of the language than the compiler does. A build that starts from a compiler, as every other job
does, never asks it. This runs the first part of that build, `stage0.sh --check`, on the changed crates:
the same parsing, names, translation and rattle/bootstrap/skipped. There is no list of rules here.

`antt` has to be at rattle/build/cargo/release/antt. Linux only. What it does not reach is in LIMITS.
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TOP = "compiler/cli/bootstrap"  # the crate that stage 1 builds
# A change here can change what is refused anywhere, so every crate is translated. It is the reference itself, what
# its antt projects mount or link to, and the lists and steps that the build runs it with.
EVERYWHERE = re.compile(
    r"^(?!.*\.md$)(rattle/(reference/|bootstrap/(skipped$|modules\.sh$|mounts/|backend/)|library/core/specs/|"
    r"logic/(semantics|guarantees/typecheck|triples)/|"
    r"compiler/(lemmas/|(base|body|limits|syntax|backend/x86/assembler)/specs/))|antt/lib/)")
# A change of the check, or of what writes the generated crates: these crates are translated, so that the check, the
# generator and the manifest's writer run.
CHECK_ITSELF = re.compile(
    r"^(tools/ci/source_check\.py|\.github/workflows/source-build\.yml|rattle/bootstrap/steps\.sh|"
    r"rattle/bazel/(BUILD\.bazel|hash_(sources|library)\.sh)|"
    r"rattle/compiler/(cli/source-hash|proving/logic-hashes)/quote\.sh)$")
# The crates that steps.sh writes under build/ and that the build translates, with the files that only they are made of.
GENERATED = {
    "compiler/backend/abi/tables/listings:table_listings":
        re.compile(r"^rattle/compiler/backend/abi/tables/(listings/line\.rt$|(assembly|model|runtime)/.*\.antt$)"),
    "compiler/cli/source-hash:compiler_source": re.compile(r"^rattle/compiler/cli/source-hash/quote\.sh$"),
}
# Where a link may stand for a file of somewhere else, mostly of third_party/.
LINKED = ("rattle/bootstrap", "rattle/compiler", "rattle/library", "rattle/logic", "rattle/reference", "antt/lib")
LIMITS = ("Not checked: a function whose body is refused and that the program needs (only the backend finds it), "
          "crates that use a changed crate without being changed, a change of AnTT outside antt/lib (its elaborator, "
          "say), the backend, and stages 2 to 5.")
REFUSED = re.compile(r"^error: skipped lacks (\S+?): (.*)$", re.M)
# What to do about a refusal, by the reason that the reference gives. The reason is its own; this is only advice.
ADVICE = (
    ("in a static or", "the reference can't compute this value. Use only literals, constants, struct, tuple and array "
     "expressions and calls of a `const fn`; or start a static as `None` and make the value at its first use, as "
     "std::any does for its table of names"),
    ("header is refused", "write the item's header without what the reference can't read"),
)
OTHERWISE = "write it another way"
SEE = "rattle/reference/README.md, \"Programs with no verdict\", lists what the reference refuses"
# The planted bug: a static made by a call that is no `const fn`, which is what broke the build.
PLANTED = "fn one() -> u8 {\n    1\n}\n\npub static PLANTED: u8 = one();\n"


def bash(script, *args):
    return ["bash", "-euo", "pipefail", "-c", "source bootstrap/steps.sh\n" + script, "source_check", *args]


def shell(script, *args, root=ROOT, **kw):
    """Runs bash in rattle/ with the bootstrap's steps."""
    return subprocess.run(bash(script, *args), cwd=root / "rattle", **kw)


def closure(crate, root=ROOT):
    return shell('crates "$1"', crate, root=root, check=True, capture_output=True, text=True).stdout.split()


def name(label):
    return re.split(r"[/:]", label)[-1]


def with_links(changed, root=ROOT):
    """`changed`, and the names that links give to these files. The target may be gone."""
    found, root = set(changed), Path(os.path.realpath(root))
    for top in LINKED:
        for folder, folders, files in os.walk(root / top):
            for entry in (*folders, *files):
                link = Path(folder, entry)
                if not link.is_symlink():
                    continue
                # Not only this link: rattle/third_party is one too, and most targets are reached through it.
                target = Path(os.path.realpath(link))
                if not target.is_relative_to(root):
                    continue
                target, name_of_link = target.relative_to(root).as_posix(), link.relative_to(root).as_posix()
                found.update(name_of_link + path[len(target):] for path in changed
                             if path == target or path.startswith(target + "/"))
    return found


def reads(label, path):
    """Whether this crate is made of this file. It goes by the name alone, so a deleted file still counts."""
    folder = "rattle/" + label.split(":")[0]
    return (path == folder + "/BUILD.bazel" or path.startswith(folder + "/src/") and path.endswith(".rt")
            or label in GENERATED and bool(GENERATED[label].match(path)))


def affected(changed, labels, root=ROOT):
    """The labels, of `labels`, that have to be translated."""
    changed = with_links(changed, root)
    if any(EVERYWHERE.match(path) for path in changed):
        return list(labels)
    itself = any(CHECK_ITSELF.match(path) for path in changed)
    return [label for label in labels
            if itself and label in GENERATED or any(reads(label, path) for path in changed)]


def changed_since(base, root=ROOT):
    done = subprocess.run(["git", "diff", "--name-only", "--no-renames", f"{base}...HEAD"], cwd=root,
                          check=True, capture_output=True, text=True)
    return done.stdout.splitlines()


def locate(path, folders):
    """(file, line, kind) of an item such as files::disk::READ. `folders` maps a crate's name to its src folder."""
    crate, *parts = path.split("::")
    src = folders.get(crate)
    if src is None or not parts:
        return None, None, "item"
    file, module = src / "lib.rt", parts[:-1]
    while module:
        nested = src.joinpath(*module).with_suffix(".rt")
        if nested.is_file():
            file = nested
            break
        module = module[:-1]
    if not file.is_file():
        return None, None, "item"
    declared = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(static|const|fn|struct|enum|trait|type)\s+(?:mut\s+)?"
                          + re.escape(parts[-1]) + r"\b")
    for number, line in enumerate(file.read_text(encoding="utf-8").splitlines(), 1):
        found = declared.match(line)
        if found:
            return file, number, found.group(1)
    return file, None, "item"


def messages(output, folders, root=ROOT):
    """One (annotation, text) for each refusal that stage0.sh reported."""
    out = []
    for path, reason in REFUSED.findall(output):
        file, line, kind = locate(path, folders)
        where = file.relative_to(root).as_posix() if file else None
        advice = next((text for part, text in ADVICE if part in reason), OTHERWISE)
        at = f"{where}:{line}" if line else where or "(file not found)"
        text = (f"{at}: {kind} {path}: a build from source can't translate it: {reason}.\n"
                f"  Instead: {advice}. {SEE}.")
        props = ",".join([f"file={where}"] * bool(where) + [f"line={line}"] * bool(line))
        out.append((f"::error {props}::{path}: {reason}. Instead: {advice}.", text))
    return out


def stage0(manifest, crates, work, root=ROOT):
    """Runs stage0.sh --check and returns its status and what it printed."""
    env = dict(os.environ, WORK=str(work))
    # Printed as it comes: a run takes long, and a job that hits its time limit should show how far it got.
    command = bash('JOBS=${JOBS:-$(jobs_that_fit)} SKIPPED=$PWD/bootstrap/skipped '
                   'reference/stage0/stage0.sh --check "$@"', str(manifest), *crates)
    lines = []
    with subprocess.Popen(command, cwd=root / "rattle", env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace") as run:
        for line in run.stdout:
            print(line, end="", flush=True)
            lines.append(line)
    return run.returncode, "".join(lines)


def judge(status, output, folders, root=ROOT):
    """The exit status of the check. Only a run that stage0.sh ended well passes."""
    found = messages(output, folders, root)
    for annotation, text in found:
        if os.environ.get("GITHUB_ACTIONS"):
            print(annotation)
        print("error: " + text)
    if status == 0 and not found:
        return 0
    if not found:
        print(f"error: stage0.sh --check stopped with status {status} before it could judge; see above")
    return 1


def check(labels, root=ROOT, extra=()):
    """Translates these crates. `extra` are (name, root file, dependencies) of crates that are no part of the tree."""
    order = closure(TOP, root)
    needed = set()
    for label in [*labels, *(label for label in order if any(name(label) in deps for _, _, deps in extra))]:
        needed.update(closure(label, root))
    needed = [label for label in order if label in needed]
    shell("generate_sources", root=root, check=True)
    with tempfile.TemporaryDirectory(prefix="source-check-") as tmp:
        tmp = Path(tmp)
        manifest = shell('write_manifest "$@"', *needed, root=root, check=True, capture_output=True, text=True).stdout
        for crate, file, dependencies in extra:
            manifest += f"{crate} {file} {' '.join(dependencies)}\n"
        (tmp / "crates").write_text(manifest, encoding="utf-8")
        wanted = [name(label) for label in labels] + [crate for crate, _, _ in extra]
        status, output = stage0(tmp / "crates", wanted, tmp / "work", root)
    folders = {name(label): root / "rattle" / label.split(":")[0] / "src" for label in needed}
    folders.update({crate: Path(file).parent for crate, file, _ in extra})
    return status, output, folders


def planted(root=ROOT):
    """0 only if the planted static is refused under its name."""
    with tempfile.TemporaryDirectory(prefix="planted-", dir=root) as tmp:
        src = Path(tmp) / "src"
        src.mkdir()
        (src / "lib.rt").write_text(PLANTED, encoding="utf-8")
        status, output, _ = check([], root, extra=[("planted", src / "lib.rt", ["core"])])
    if status != 0 and "planted::PLANTED" in [path for path, _ in REFUSED.findall(output)]:
        print("caught: the planted static is refused")
        return 0
    print("error: the planted static passed: this check has gone blind")
    return 1


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--base", help="translate the crates that the change since this commit touches")
    which.add_argument("--crates", help="translate these crates, by name or label, with commas")
    which.add_argument("--all", action="store_true")
    which.add_argument("--planted", action="store_true")
    parser.add_argument("--list", action="store_true", help="say which crates, and run nothing")
    args = parser.parse_args(argv)
    if args.planted:
        return planted()
    order = closure(TOP)
    if args.all:
        labels = order
    elif args.crates:
        asked = args.crates.split(",")
        labels = [label for label in order if label in asked or name(label) in asked]
        if len(labels) != len(asked):
            parser.error(f"not crates of {TOP}: {args.crates}")
    else:
        labels = affected(changed_since(args.base), order)
    print("crates to translate: " + (" ".join(map(name, labels)) or "none"), flush=True)
    if args.list:
        if os.environ.get("GITHUB_OUTPUT"):
            with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
                out.write(f"crates={','.join(labels)}\n")
        return 0
    if not labels:
        return 0
    status, output, folders = check(labels)
    result = judge(status, output, folders)
    print(LIMITS)
    return result


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
