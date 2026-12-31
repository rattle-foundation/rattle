#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Does `cargo-rattle prove` work from the published Linux package, on a machine that has no checkout? Used by
.github/workflows/prove-package.yml.

  prove_package.py fetch DEST [--repo OWNER/NAME] [--tag TAG]
      Downloads the newest published Rattle package for Linux (the newest release that is not a draft and has one),
      checks its sha256 against the release's SHA256SUMS and against the digest that GitHub holds for the asset, and
      unpacks it into DEST/rattle-x86_64-linux. Prints the tag and the sums.
  prove_package.py run PACKAGE [--plant NAME]
      Makes three packages with `cargo-rattle new --lib` in an empty folder and runs `cargo-rattle prove` in each, with
      only the package's own files and the system's on the path and an empty home:
        proved   the package as `new` makes it: exit status 0 and `Proved`
        false    its contract changed to one that its code does not keep: exit status 101, no `Proved`, the goal named
        hole     an answer in proofs/ that is a `?`: exit status 101, no `Proved`, the hole named
      Exit status 0 only if all three did what is written above. A package whose tool has `prove --fill` and lacks the
      fill.py that the option reads is refused at once, and so is one that does not keep what
      rattle/docs/package-layout.md promises to the tools that read it (left out with --plant).
  --plant NAME breaks one of the three inputs on purpose, so that the check is seen to fail: true-refused (the true package
  gets the false contract), false-accepted (the false one keeps the true contract), hole-closed (the hole is not written).

Standard library only (Python 3.11 or later, as `cargo-rattle` needs).
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from pathlib import Path

NAME = "hello"
CONTRACT = "ensures { result \u2261 x + x }"
FALSE_CONTRACT = "ensures { result \u2261 x + x + 1 }"
# An answer in proofs/ that is a hole: the default tactic is still there, and this goal is not left to it.
HOLE = (
    "\nfrom RattleGenerated.Prelude use ThisTarget\n"
    "mod proofs \u2983this_target : ThisTarget\u2984 where\n"
    f"from Rattle.{NAME}.crate.needs use double-returns-goal\n"
    "pub double-returns {\U0001d4c1} : double-returns-goal {\U0001d4c1}\n"
    "double-returns known = ?\n"
)
PLANTS = ("true-refused", "false-accepted", "hole-closed")
ARCHIVES = ("rattle-x86_64-linux.tar.xz", "rattle-x86_64-linux.tar.gz")
# What rattle/docs/package-layout.md says will not change in this package, and the three lines of its VERSION.
KEPT_FILES = ("rattle", "cargo-rattle", "antt", "antt-core", "prove/KIT.json", "VERSION", "SHA256SUMS")
KEPT_FOLDERS = ("lib", "std", "prove/source", "prove/prebuilt")
VERSION_LINES = (r"version \S+", r"commit [0-9a-f]{40}", r"repository https://github\.com/rattle-foundation/rattle")
SECONDS = 900


def fail(text):
    sys.exit(f"prove_package.py: {text}")


def get(url, token=None):
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json", "User-Agent": "prove-package-check"})
    if token and url.startswith("https://api.github.com/"):
        request.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(request, timeout=120) as answer:
        return answer.read()


def newest_release(releases, tag=None):
    """The release to take: with --tag that one, else the newest one that is not a draft and holds a Linux package."""
    candidates = [r for r in releases if not r.get("draft") and any(a.get("name") in ARCHIVES for a in r.get("assets", []))]
    if tag:
        candidates = [r for r in candidates if r.get("tag_name") == tag]
    if not candidates:
        fail("no release that is published and holds a Rattle package for Linux" + (f" with the tag {tag}" if tag else ""))
    return max(candidates, key=lambda r: r.get("published_at") or "")


def sums_of(text):
    """{file name: sha256} from sha256sum lines `HEX *NAME` (or `HEX  NAME`)."""
    found = {}
    for line in text.splitlines():
        m = re.fullmatch(r"([0-9a-f]{64}) [ *](.+)", line.strip())
        if m:
            found[m.group(2)] = m.group(1)
    return found


def outside(members, top="rattle-x86_64-linux"):
    """The first member that does not stay in the folder `top`, or None, among members whose first part is `top`.
    Extraction is confined to the folder above it, so a name or a link with `..` could still write beside the package."""
    for m in members:
        parts = m.name.split("/")
        if ".." in parts or m.name.startswith("/"):
            return m.name
        if m.issym() or m.islnk():
            to = m.linkname.split("/")
            if m.linkname.startswith("/") or ".." in to or (m.islnk() and to[0] != top):
                return f"{m.name} -> {m.linkname}"
    return None


def fetch(args):
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    releases = json.loads(get(f"https://api.github.com/repos/{args.repo}/releases?per_page=30", token))
    release = newest_release(releases, args.tag)
    asset = next(a for a in release["assets"] if a["name"] in ARCHIVES)
    wanted = []
    digest = asset.get("digest") or ""
    if digest.startswith("sha256:"):
        wanted.append(("the digest that GitHub holds for the asset", digest[len("sha256:"):]))
    listed = next((a for a in release["assets"] if a["name"] == "SHA256SUMS"), None)
    if listed:
        value = sums_of(get(listed["browser_download_url"], token).decode("utf-8", "replace")).get(asset["name"])
        if value:
            wanted.append(("SHA256SUMS of the release", value))
    if not wanted:
        fail(f"the release {release['tag_name']} names no sha256 for {asset['name']}: nothing to check the download against")
    dest = Path(args.dest)
    dest.mkdir(parents=True, exist_ok=True)
    archive = dest / asset["name"]
    start = time.monotonic()
    request = urllib.request.Request(asset["browser_download_url"], headers={"User-Agent": "prove-package-check"})
    sha = hashlib.sha256()
    with urllib.request.urlopen(request, timeout=300) as answer, open(archive, "wb") as out:
        for block in iter(lambda: answer.read(1 << 20), b""):
            sha.update(block)
            out.write(block)
    got = sha.hexdigest()
    for what, value in wanted:
        if value != got:
            fail(f"the download has sha256 {got}, and {what} says {value}")
    print(f"release {release['tag_name']}, {asset['name']}: {archive.stat().st_size} bytes in {time.monotonic() - start:.0f} s, "
          f"sha256 {got} (agrees with {' and '.join(w for w, _ in wanted)})")
    start = time.monotonic()
    with tarfile.open(archive) as tar:
        tops = {m.name.split("/", 1)[0] for m in tar.getmembers() if m.name}
        if tops != {"rattle-x86_64-linux"}:
            fail(f"the archive's top folders are {sorted(tops)}, not only rattle-x86_64-linux")
        stray = outside(tar.getmembers())
        if stray is not None:
            fail(f"the archive has a member or a link that leaves rattle-x86_64-linux: {stray!r}")
        tar.extractall(dest, filter="data")
    archive.unlink()
    print(f"unpacked in {time.monotonic() - start:.0f} s")
    print(f"tag={release['tag_name']}")


def clean_env(home):
    """The system's folders, an empty home, nothing that points at a checkout or a compiler."""
    return {"PATH": "/usr/bin:/bin", "HOME": str(home), "LANG": "C.UTF-8", "TMPDIR": str(home)}


def cargo(package, folder, env, *argv):
    started = time.monotonic()
    done = subprocess.run([sys.executable, str(Path(package) / "cargo-rattle"), *argv], cwd=folder, env=env,
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=SECONDS)
    return done.returncode, done.stdout + done.stderr, time.monotonic() - started


def judge(case, status, text):
    """What is wrong with the answer of `prove` for this case: a list of problems, empty if it is as it must be."""
    problems = []
    proved = re.search(rf"Proved `{NAME}`", text) is not None
    if case == "proved":
        if status != 0:
            problems.append(f"the exit status is {status}, not 0")
        if not proved:
            problems.append("the output has no `Proved`")
    else:
        if status != 101:
            problems.append(f"the exit status is {status}, not 101")
        if proved:
            problems.append("the output says `Proved`")
        if "nothing is proved" not in text:
            problems.append("the output does not say `nothing is proved`")
        named = {"false": "goal returns", "hole": "this hole needs"}[case]
        if named not in text:
            problems.append(f"the output does not name the open goal (`{named}`)")
        other = {"false": "this hole needs", "hole": "goal returns"}[case]
        if other in text:
            problems.append(f"the output is that of the other refusal (`{other}`)")
    return problems


def layout(package):
    """Where the package differs from what rattle/docs/package-layout.md promises: a list, empty if it does not. Links are
    not in SHA256SUMS, and Python's `__pycache__` is written by the first start of the tool."""
    problems = [f"`{name}` is not there" for name in KEPT_FILES if not (package / name).is_file()]
    problems += [f"`{name}/` is not there" for name in KEPT_FOLDERS if not (package / name).is_dir()]
    if (package / "VERSION").is_file():
        lines = (package / "VERSION").read_bytes().decode("utf-8", "replace").removesuffix("\n").split("\n")
        if len(lines) != len(VERSION_LINES) or not all(map(re.fullmatch, VERSION_LINES, lines)):
            problems.append("VERSION is not the three lines `version`, `commit` and `repository`")
    if (package / "SHA256SUMS").is_file():
        listed = {}
        for line in (package / "SHA256SUMS").read_bytes().decode("utf-8", "replace").removesuffix("\n").split("\n"):
            m = re.fullmatch(r"([0-9a-f]{64}) \*([^\r]+)", line)
            if m and m.group(2) in listed:
                problems.append(f"SHA256SUMS lists `{m.group(2)}` twice")
            elif m:
                listed[m.group(2)] = m.group(1)
            else:
                problems.append(f"SHA256SUMS has a line that is not `sha256 *name`: {line[:100]!r}")
        files = {}
        for path in package.rglob("*"):
            name = path.relative_to(package)
            if path.is_symlink():
                if name.parts != ("std", path.stem + ".rts") or os.readlink(path) != path.stem + ".rto":
                    problems.append(f"`{name.as_posix()}` is a link: only `std/NAME.rts -> NAME.rto` are")
            elif path.is_file() and name != Path("SHA256SUMS") and ("__pycache__" not in name.parts or name.as_posix() in listed):
                files[name.as_posix()] = path
        problems += [f"SHA256SUMS does not list `{name}`" for name in sorted(files.keys() - listed.keys())]
        problems += [f"SHA256SUMS lists `{name}`, which is not there" for name in sorted(listed.keys() - files.keys())]
        for name in sorted(files.keys() & listed.keys()):
            with open(files[name], "rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != listed[name]:
                    problems.append(f"`{name}` is not the file that SHA256SUMS lists")
    return problems


def make_package(package, folder, env, name=NAME):
    status, text, _ = cargo(package, folder, env, "new", name, "--lib")
    if status != 0:
        fail(f"`cargo-rattle new {name} --lib` exited with {status}: {text.strip()[-300:]}")
    return Path(folder) / name


def edit(path, old, new):
    text = path.read_text(encoding="utf-8")
    if text.count(old) != 1:
        fail(f"{path} has no single `{old}` to change: the package's template has changed")
    path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")


def run(args):
    package = Path(args.package).resolve()
    for needed in ("cargo-rattle", "rattle", "prove/KIT.json"):
        if not (package / needed).exists():
            fail(f"{package / needed} is not there: this is not a Rattle package for Linux")
    program = next(p for p in (package / "cargo_rattle.py", package / "cargo-rattle") if p.exists())
    if b"fill.py" in program.read_bytes() and not (package / "fill.py").exists():
        fail(f"{package / 'fill.py'} is not there: {program.name} reads it for `prove --fill`")
    differs = [] if args.plant else layout(package)
    if differs:
        more = f"\n  and {len(differs) - 20} more" if len(differs) > 20 else ""
        fail("the package is not as rattle/docs/package-layout.md promises:\n  " + "\n  ".join(differs[:20]) + more)
    results, failed = [], 0
    with tempfile.TemporaryDirectory(prefix="prove-package-") as tmp:
        tmp = Path(tmp)
        home = tmp / "home"
        home.mkdir()
        env = clean_env(home)
        for case in ("proved", "false", "hole"):
            work = tmp / case
            work.mkdir()
            folder = make_package(package, work, env)
            make_false = case == "false" or (case == "proved" and args.plant == "true-refused")
            if case == "false" and args.plant == "false-accepted":
                make_false = False
            if make_false:
                edit(folder / "src/lib.rt", CONTRACT, FALSE_CONTRACT)
            if case == "hole" and args.plant != "hole-closed":
                with open(folder / "proofs/Lib.antt", "a", encoding="utf-8", newline="\n") as f:
                    f.write(HOLE)
            status, text, seconds = cargo(package, folder, env, "prove")
            problems = judge(case, status, text)
            failed += bool(problems)
            results.append((case, status, seconds, problems, text))
    for case, status, seconds, problems, text in results:
        print(f"{'FAILED' if problems else 'ok    '}  {case}: exit status {status}, {seconds:.1f} s")
        for problem in problems:
            print(f"        {problem}")
        if problems:
            print("        the last lines of the output:")
            for line in text.strip().splitlines()[-12:]:
                print(f"        | {line[:200]}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and not args.plant:
        with open(summary, "a", encoding="utf-8") as f:
            f.write("### `cargo-rattle prove`, from the package alone\n\n| Package | Expected | Exit status | Seconds | Result |\n|---|---|---|---|---|\n")
            expected = {"proved": "proved (0)", "false": "refused (101)", "hole": "refused (101)"}
            for case, status, seconds, problems, _ in results:
                f.write(f"| {case} | {expected[case]} | {status} | {seconds:.1f} | {'**' + '; '.join(problems) + '**' if problems else 'as expected'} |\n")
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    f = sub.add_parser("fetch")
    f.add_argument("dest")
    f.add_argument("--repo", default="rattle-foundation/rattle")
    f.add_argument("--tag")
    r = sub.add_parser("run")
    r.add_argument("package")
    r.add_argument("--plant", choices=PLANTS)
    args = parser.parse_args()
    if args.command == "fetch":
        fetch(args)
        return 0
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
