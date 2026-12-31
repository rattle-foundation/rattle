# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""A link that leads to another computer. Windows signs the user in there as soon as a program asks what is at the link.
So on Windows every look at a path is judged first: a command stops at such a link, and has asked nothing of where it
leads. A link to a place on this computer is used as before, and so is every link on other systems.

The program is told here that it runs on Windows. The share is a folder of this computer, and a link to it is written
with two slashes in front: the program takes that for another computer, and the system finds the folder, so a look
through the link succeeds and is noted.

Run: python3 -m unittest discover -s tests -v
"""

import builtins
import contextlib
import glob
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import types
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import test_build
from test_build import write
from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle

# What a program asks the system by. The first look at a link itself, and not at what it leads to. The last are in
# `os.path`: only on Windows do they ask the system without the others.
ITSELF = ("link", "lstat", "readlink", "remove", "rename", "replace", "rmdir", "symlink", "unlink")
THROUGH = ("access", "chdir", "chmod", "listdir", "mkdir", "open", "stat", "truncate", "utime")
OF_PATHS = ("exists", "isdir", "isfile", "isjunction", "islink", "lexists", "realpath")
REAL = {name: getattr(os, name) for name in ITSELF + THROUGH + ("scandir",)}
REAL_OPEN, REAL_PATH = io.open, os.path.realpath
KEEPERS = [os, os.path, io, builtins] + [it for it in (getattr(glob, "_StringGlobber", None),) if it]


class Entry:
    """An entry of a folder. What it says of a link without a look at where it leads is not noted."""

    def __init__(self, entry, look):
        self.entry, self.look, self.name, self.path = entry, look, entry.name, entry.path

    def __fspath__(self):
        return self.path

    def is_symlink(self):
        return self.entry.is_symlink()

    def is_junction(self):
        return False

    def ask(self, what, follow_symlinks):
        if follow_symlinks:
            self.look(self.path)
        return getattr(self.entry, what)(follow_symlinks=follow_symlinks)

    def is_dir(self, *, follow_symlinks=True):
        return self.ask("is_dir", follow_symlinks)

    def is_file(self, *, follow_symlinks=True):
        return self.ask("is_file", follow_symlinks)

    def stat(self, *, follow_symlinks=True):
        return self.ask("stat", follow_symlinks)


class Entries:
    def __init__(self, entries):
        self.entries = iter(entries)

    def __iter__(self):
        return self

    def __next__(self):
        return next(self.entries)

    def __enter__(self):
        return self

    def __exit__(self, *error):
        pass

    def close(self):
        pass


@contextlib.contextmanager
def noted(share):
    """The looks of a program at a place in the folder SHARE, in the order that they come."""
    looks, busy = [], []

    def look(path, itself=False):
        if busy or not isinstance(path, (str, bytes, os.PathLike)):
            return
        busy.append(True)
        try:
            full = os.path.abspath(os.fsdecode(path))
            real = os.path.join(REAL_PATH(os.path.dirname(full)), os.path.basename(full)) if itself else REAL_PATH(full)
            if Path(real).is_relative_to(share):
                looks.append(full)
        finally:
            busy.pop()

    def scandir(path="."):
        look(path)
        with REAL["scandir"](path) as entries:
            return Entries([Entry(entry, look) for entry in entries])

    def plain(name):
        def call(*words, **more):
            for path in words[name == "symlink":2]:  # which gets the text of the link first
                look(path, name in ITSELF or more.get("follow_symlinks") is False)
            return REAL[name](*words, **more)
        return call

    def opened(path, *args, **kwargs):
        look(path)
        return REAL_OPEN(path, *args, **kwargs)

    def realpath(path, **kwargs):
        look(path)
        busy.append(True)
        try:
            return REAL_PATH(path, **kwargs)
        finally:
            busy.pop()

    with contextlib.ExitStack() as stack:
        plain_ones = {name: plain(name) for name in ITSELF + THROUGH}
        stack.enter_context(mock.patch.multiple(os, scandir=scandir, **plain_ones))
        stack.enter_context(mock.patch.object(os.path, "realpath", realpath))
        stack.enter_context(mock.patch.object(builtins, "open", opened))
        stack.enter_context(mock.patch.object(io, "open", opened))
        held = getattr(glob, "_StringGlobber", None)  # which holds `os.scandir` itself on Python 3.13
        if getattr(held, "scandir", None) is REAL["scandir"]:
            stack.enter_context(mock.patch.object(held, "scandir", staticmethod(scandir)))
        yield looks


class Ended:
    """A process that ended well and said nothing."""
    returncode, stdin, stdout, stderr = 0, None, None, None

    def __init__(self, command, *args, **kwargs):
        self.args = command

    def __enter__(self):
        return self

    def __exit__(self, *error):
        pass

    def communicate(self, input=None, timeout=None):
        return b"", b""

    def poll(self):
        return 0

    def wait(self, timeout=None):
        return 0


def package(folder, manifest, **more):
    write(folder / "Rattle.json", json.dumps(dict(manifest, **more)))


def repository(repo):
    """Projects as one clone brings them: `app` takes `dep` by its path, `takes` takes an archive, `module` is a project
    of Bazel, `rust` one of Cargo, `port` a workspace of Cargo, `space` and `flat` are two of Rattle, `bare` has a
    rattle.toml alone, and `fresh` no manifest."""
    for name in ("app", "dep", "solo"):
        folder = repo / name
        write(folder / "src/lib.rt", "/// ```\n/// let a = 1;\n/// ```\npub fn %s_f() {}\nmod m;\nmod n;\n" % name)
        write(folder / "src/m.rt", "pub fn g() {}\n")
        write(folder / "src/n/mod.rs", "mod o;\n")
        write(folder / "src/n/o.rt", "pub fn h() {}\n")
        write(folder / "crates/x/src/lib.rt", "pub fn %s_x() {}\n" % name)
        for file in ("proofs/Lib.antt", "assets/notes.txt", "README.md"):
            write(folder / file, "x\n")
        for file in ("tests/one.rt", "benches/b.rt", "examples/e.rt", "fuzz/fuzz_targets/z.rt"):
            write(folder / file, "fn main() {}\n")
        write(folder / "rattle.toml", '[package]\nlicense = "Apache-2.0"\n')
        manifest = {"name": name, "version": "0.1.0", "crates": {
            name: {"path": ".", "deps": ["std", "dep"] if name == "app" else ["std"]},
            name + "_x": {"path": "crates/x", "deps": ["std"]}}}
        package(folder, manifest, **({"packages": {"dep": {"version": "0.1.0", "path": "../dep"}},
                                      "requires": {"dep": "0.1.0"}} if name == "app" else {}))
    write(repo / "app/.rattle/config.toml",
          '[alias]\nzz = "tree"\n[registry]\ndefault = "x"\n[registries.x]\nindex = "idx"\n')
    write(repo / "app/idx/packages/ti/tiny.json", "{}\n")
    write(repo / "app/vendor/keep/a.txt", "x\n")
    write(repo / "app/target/debug/.fingerprint/x", "x\n")
    package(repo / "takes", {"name": "takes", "version": "0.1.0", "crates": {}, "requires": {"tiny": "0.1.0"},
                             "packages": {"tiny": {"version": "0.1.0", "sha256": "0" * 64,
                                                   "url": "https://example.org/tiny-0.1.0.zip"}}})
    write(repo / "module/MODULE.bazel", 'module(name = "app")\n')
    write(repo / "module/BUILD.bazel", "")
    write(repo / "module/target/x/BUILD.bazel", "")
    write(repo / "port/Cargo.toml", '[package]\nname="port"\nversion="0.1.0"\n[workspace]\nmembers=["q*"]\n')
    write(repo / "port/src/lib.rs", "pub fn f() {}\n")
    write(repo / "port/q1/Cargo.toml", '[package]\nname="q1"\nversion="0.1.0"\n[dependencies]\nq2={path="../q2"}\n')
    write(repo / "port/q2/Cargo.toml", '[package]\nname="q2"\nversion="0.1.0"\n')
    for name in ("q1", "q2"):
        write(repo / "port" / name / "src/lib.rs", "pub fn q() {}\n")
    write(repo / "rust/Cargo.toml", '[package]\nname="rust"\nversion="0.1.0"\n')
    write(repo / "rust/src/lib.rs", "pub fn f() {}\n")
    write(repo / "rust/target/rattle-try/01-rust-lib-rust/x", "x\n")
    package(repo / "space", {"workspace": {"members": ["a", "more/*"], "exclude": ["out"]}})
    for name in ("a", "more/b", "out"):
        package(repo / "space" / name, {"name": Path(name).name, "version": "0.1.0", "crates": {}},
                **({"packages": {"dep": {"version": "0.1.0", "path": "../../dep"}}} if name == "a" else {}))
    package(repo / "flat", {"workspace": {"members": ["*"]}})
    package(repo / "flat/c", {"name": "c", "version": "0.1.0", "crates": {}})
    write(repo / "bare/rattle.toml", '[package]\nname = "bare"\nversion = "0.1.0"\n')
    write(repo / "bare/src/lib.rt", "pub fn f() {}\n")
    write(repo / "fresh/src/main.rt", "fn main() {}\n")
    return repo


# {(the folder that the person is in, the words that follow `cargo rattle`): places that the command opens}. A place
# that is not in the repository is one that a command looks for. REPO is the full name of the repository.
AWAY = "../../unrelated"  # a folder that has nothing to do with the repository
OPENED = {
    ("app", "build"): ("app/Rattle.json", "app/src", "app/src/lib.rt", "app/src/n", "app/src/n/o.rt", "app/crates/x",
                       "app/crates/x/src/lib.rt", "app/assets", "app/assets/notes.txt", "dep", "dep/Rattle.json",
                       "dep/src/m.rt", "dep/crates"),
    ("solo", "build"): ("solo/src/target", "solo/src/target/x.rt"),  # only the package's own `target` is left out
    ("app", "check"): ("app/proofs/Lib.antt", "dep/src/n"),
    ("app", "run"): ("app/src/lib.rt", "dep/src"),
    ("app", "test"): ("app/tests", "app/tests/one.rt"),
    ("app", "test --doc"): ("app/src/m.rt", "dep/src/lib.rt"),
    ("app", "status"): ("app/src/n", "dep/src/n"),
    ("app", "contracts"): ("app/crates/x/src", "dep/src/m.rt"),
    ("solo", "bench"): ("solo/benches", "solo/benches/b.rt"),
    ("solo", "fuzz list"): ("solo/fuzz/fuzz_targets", "solo/fuzz/fuzz_targets/z.rt"),
    ("app", "fmt --check"): ("app/examples/e.rt",),
    ("app", "fmt --check src"): ("app/src", "app/src/m.rt"),
    ("", "fmt --check fresh"): ("fresh", "fresh/src/main.rt"),
    (AWAY, "fmt --check REPO/app/src/m.rt"): ("app", "app/src", "app/src/m.rt"),
    (AWAY, "fmt --check REPO/app/src/n"): ("app/src/n", "app/src/n/o.rt"),
    ("", "build --manifest-path app/Rattle.json"): ("app", "app/Rattle.json", "app/src/m.rt"),
    (AWAY, "build --manifest-path REPO/app/Rattle.json"): ("app", "app/Rattle.json", "app/src/m.rt", "dep"),
    (AWAY, "check --manifest-path REPO/app/Rattle.json"): ("app", "dep/src/n"),
    (AWAY, "status --manifest-path REPO/app/Rattle.json"): ("app/Rattle.json", "app/src"),
    ("app", "build --target-dir ../out"): ("out", "out/debug"),
    ("app", "pack"): ("app/README.md", "app/target"),
    ("", "pack app"): ("app/README.md", "app-0.1.0.zip"),
    (AWAY, "pack REPO/app"): ("app", "app/assets"),
    ("solo", "publish --url https://example.org/solo-0.1.0.zip"): ("solo/rattle.toml", "solo/assets"),
    ("", "publish app"): ("app-0.1.0.zip",),
    ("bare", "pack"): ("bare/src/lib.rt",),
    ("", "publish bare --url https://example.org/bare-0.1.0.zip"): ("bare/src", "bare/rattle.toml"),
    ("bare", "tree"): ("bare/BUILD.bazel", "bare/rattle.toml"),
    ("bare", "metadata"): ("bare/BUILD.bazel",),
    ("bare", "lock"): ("bare/BUILD.bazel",),
    ("app", "tree"): ("dep", "dep/Rattle.json"),
    (AWAY, "tree REPO/app"): ("app", "app/Rattle.json", "dep/Rattle.json"),
    ("app", "metadata"): ("dep/Rattle.json",),
    ("app", "lock"): ("dep/Rattle.json", "Rattle.json"),
    ("app", "lock --locked"): ("app/Rattle.lock.json",),
    ("space", "tree"): ("space/a", "space/more", "space/more/b", "space/more/b/Rattle.json", "space/out", "dep",
                        "space/more/target/Rattle.json"),
    ("space/a", "lock"): ("space/Rattle.json", "space/more/b/Rattle.json"),
    ("flat", "tree"): ("flat/target/Rattle.json",),  # `*` asks of `target` too whether it is a member
    ("app", "vendor"): ("app/vendor/keep",),
    ("app", "update"): ("dep/Rattle.json", "app/.rattle", "app/.rattle/config.toml"),
    ("app", "zz"): (".rattle/config.toml", "app/.rattle"),
    ("app", "remove dep"): ("dep",),
    ("app", "add --path ../dep"): ("dep", "dep/Rattle.json"),
    ("solo", "add --path REPO/dep"): ("dep", "dep/Rattle.json"),
    ("solo", "add --path ../app"): ("dep",),  # which `app` takes by its path
    ("app", "search x"): ("app/idx/packages/ti", ".rattle/config.toml"),
    ("app", "search x --index ../index"): ("index", "index/packages/ti"),
    ("app", "add tiny --index ../index"): ("index/packages", "index/packages/ti/tiny.json"),
    ("takes", "tree --archives ../archives"): ("archives", "archives/tiny-0.1.0.zip"),
    ("takes", "vendor --archives ../archives"): ("archives/tiny-0.1.0.zip",),
    ("app", "add file://REPO/files/a.zip"): ("files", "files/a.zip"),
    ("app", "proof-status"): ("app/rattle.toml",),
    ("app", "clean"): ("app/Rattle.json",),
    ("app", "guide --agents"): ("app/Rattle.json",),
    ("app", "new sub/other"): ("app/sub",),
    ("app", "toolchain show"): ("app/rattle-toolchain.toml",),
    ("module", "test"): ("module/MODULE.bazel",),
    ("module", "install --path ."): ("module/MODULE.bazel",),
    ("module", "import-bazel"): ("module/BUILD.bazel", "module/target", "module/target/x"),
    ("rust", "try"): ("rust/Cargo.toml", "rust/src/lib.rs", "rust/target/rattle-try",
                      "rust/target/rattle-try/01-rust-lib-rust"),
    ("port", "try"): ("port/q1", "port/q1/Cargo.toml"),
    ("port/q1", "try"): ("port/q2", "port/q2/src/lib.rs"),
    ("fresh", "init"): ("fresh/src", "fresh/src/main.rt", "fresh/.gitignore"),
}
COMPILES = ("build", "check", "run", "test", "bench", "status", "contracts", "fmt", "try", "watch")


@unittest.skipIf(os.name == "nt", "only POSIX finds a folder of this computer by a path with two slashes in front")
class Shares(test_build.Base):
    windows = True

    def setUp(self):
        super().setUp()
        write(self.compiler / "rattle_format.exe")
        patch = mock.patch.object(cargo_rattle, "run_compiler", lambda command, cwd, *more: self.fake(command, cwd))
        patch.start()
        self.addCleanup(patch.stop)
        self.repo = repository(self.work / "repo")
        (self.repo / AWAY).mkdir()
        self.share = self.tmp / "share"
        ended = mock.Mock(returncode=1, stdout=b"", stderr=b"")
        for name, value in (("Popen", Ended), ("run", mock.Mock(return_value=ended))):
            patch = mock.patch.object(subprocess, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        patch = mock.patch.object(cargo_rattle, "fetch", side_effect=cargo_rattle.Refusal("offline", "no network here"))
        patch.start()
        self.addCleanup(patch.stop)

    def fresh(self):
        """The repository as it was cloned."""
        for folder in (self.repo, self.share, self.tmp / "away"):
            shutil.rmtree(folder, ignore_errors=True)
        repository(self.repo)
        self.fake.calls.clear()

    def lead_away(self, place, to=None):
        """Put what is at PLACE of the repository into the folder TO (the share), and a link to it at PLACE."""
        here, there = self.repo / place, (to or self.share) / "it"
        there.parent.mkdir(exist_ok=True)
        if here.exists():
            shutil.move(here, there)
        elif here.suffix:
            write(there)
        else:
            there.mkdir()
        here.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(("/" if to is None else "") + str(there), here)

    def command(self, folder, words):
        words = words.replace("REPO", str(self.repo)).split()
        if words[0] in COMPILES:
            words += ["--compiler", str(self.compiler)]
        with _cwd(self.repo / folder), noted(self.share) as looks:
            try:
                code, out, err = run_cargo_rattle(*words)
            except Exception as error:  # the stand-ins do not answer all that a command asks later on
                code, out, err = "raised", "", repr(error)
        return code, out, err, looks

    def stops(self, folder, words, place):
        """The command stops at the link at PLACE before anything looked through it, and has built nothing."""
        with self.subTest(command=words, link=place):
            code, _, err, looks = self.command(folder, words)
            self.assertEqual(looks, [], err)
            self.assertEqual(code, 1, err)
            self.assertIn("%s is a link to another computer" % (self.repo / place), err)
            # `try` asks the compiler for the settings of the system, and gives it nothing of the project.
            self.assertEqual([words for words, _ in self.fake.calls if "--print" not in words], [])

    def test_a_command_stops_at_such_a_link_wherever_it_would_open_it(self):
        for (folder, words), places in OPENED.items():
            for place in places:
                self.fresh()
                self.lead_away(place)
                self.stops(folder, words, place)

    def test_a_link_to_a_place_on_this_computer_is_followed_to_the_next_link(self):
        for folder, words, away, place in (("app", "build", "app/src/n", "o.rt"),
                                           ("app", "test --doc", "app/src/n", "o.rt"),
                                           ("app", "fmt --check", "app/tests", "one.rt"),
                                           ("app", "tree", "dep", "Rattle.json"),
                                           ("space", "tree", "space/more", "b/Rattle.json"),
                                           ("app", "build", "app/assets", "notes.txt")):
            self.fresh()
            beside = Path(away).parent / "beside"
            shutil.move(self.repo / away, self.repo / beside)
            os.symlink("beside", self.repo / away)
            self.lead_away(beside / place)
            self.stops(folder, words, beside / place)

    def test_two_folders_in_the_home_folder_itself(self):
        self.repo = self.tmp / "home"
        for folder, words, place in (("app", "build", "dep/src/m.rt"), ("app", "tree", "dep/Rattle.json"),
                                     ("space/a", "lock", "space/more/b/Rattle.json"),
                                     ("", "pack app", "app/README.md")):
            self.fresh()
            self.lead_away(place)
            self.stops(folder, words, place)
        for words in ("build", "check", "test --doc", "status", "fmt --check"):
            self.fresh()
            shutil.move(self.repo / "app/src", self.repo / "other")
            os.symlink("../other", self.repo / "app/src")
            self.lead_away("other/lib.rt")
            self.stops("app", words, "other/lib.rt")

    def test_a_build_removes_a_link_below_target_itself(self):
        self.lead_away("app/target/debug/old.rto")
        code, _, err, looks = self.command("app", "build")
        self.assertEqual((code, looks), (0, []), err)
        self.assertFalse(os.path.lexists(self.repo / "app/target/debug/old.rto"))

    def test_clean_removes_a_target_that_leads_to_another_computer(self):
        self.lead_away("app/target")
        code, _, err, looks = self.command("app", "clean")
        self.assertEqual((code, looks), (0, []), err)
        self.assertFalse(os.path.lexists(self.repo / "app/target"))
        self.assertTrue((self.share / "it/debug/.fingerprint/x").is_file())

    def test_a_link_to_a_place_on_this_computer_changes_nothing(self):
        """The answer is the one that comes without the judgment: also where that is a refusal."""
        def answer(folder, words, place):
            self.fresh()
            away = self.tmp / "away"
            write(away / "own.txt", "x")
            os.symlink("/" + str(self.share), away / "yours")  # no command asks what a folder of yours holds
            for link, text in [("data", away), ("up", ".."), ("round", "round"), ("in", "in/x"), ("0", "own.txt")] + [
                    (str(n), str(n - 1)) for n in range(1, 45)]:
                os.symlink(text, self.repo / "app" / link)
            self.lead_away(place, to=away)
            code, out, err, looks = self.command(folder, words)
            self.assertNotIn("is a link to another computer", err)
            self.assertEqual(looks, [])
            return code, out, re.sub(r"\d+\.\d+s|cargo-rattle-fmt-\w+", "", err), list(self.fake.calls)
        for case in (("app", "build", "app/assets"), ("app", "build", "app/src/m.rt"), ("app", "build", "app/target"),
                     ("app", "build", "dep"), ("app", "status", "app/src/n"), ("app", "tree", "dep/Rattle.json"),
                     ("app", "zz", "app/.rattle"), ("space", "lock", "space/more/b")):
            with self.subTest(case=case):
                judged = answer(*case)
                with mock.patch.multiple(cargo_rattle, _LOOKS=(), _LOOKS_AT_A_LINK=()):
                    self.assertEqual(judged, answer(*case))

    def test_other_systems_judge_no_link(self):
        self.lead_away("app/assets/notes.txt")
        os.rename(self.compiler / "rattle.exe", self.compiler / "rattle")
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
                mock.patch.object(cargo_rattle, "_judge", side_effect=AssertionError("it was judged")):
            code, _, err, _ = self.command("app", "build")
        self.assertEqual(code, 0, err)

    def test_a_link_that_only_lies_in_your_home_folder_can_be_one_of_a_project(self):
        """An archive that was unpacked there can have brought it."""
        self.repo = self.tmp / "home"
        self.fresh()
        shutil.move(self.repo / "app/src/n", self.repo / "parts")
        os.symlink("../../parts", self.repo / "app/src/n")
        self.lead_away("parts")
        for folder, words in (("app", "test --doc"), ("", "build --manifest-path app/Rattle.json"),
                              ("", "fmt --check parts")):
            self.stops(folder, words, "parts")

    def test_your_own_settings_and_compiler_may_lie_on_another_computer(self):
        home = self.tmp / "home"
        write(self.share / "it/config.toml", '[alias]\nmy = "tree"\n')
        (home / ".rattle").mkdir(parents=True)
        os.symlink("/%s/it/config.toml" % self.share, home / ".rattle/config.toml")
        os.symlink("/%s" % self.compiler, home / "rattle-x86_64-windows")
        code, out, err, _ = self.command("solo", "my")
        self.assertEqual((code, out), (0, "solo v0.1.0 (%s)\n" % (self.repo / "solo")), err)
        with mock.patch.dict(globals(), COMPILES=()):
            code, _, err, _ = self.command("solo", "build")
        self.assertEqual(code, 0, err)

    def test_you_may_work_in_a_folder_that_a_link_of_yours_leads_to(self):
        shutil.move(self.repo, self.share)
        os.symlink("/%s" % self.share, self.repo)
        code, _, err, _ = self.command("solo", "build")
        self.assertEqual(code, 0, err)
        os.symlink("//nobody.invalid/it", self.share / "solo/src/target")
        code, _, err, _ = self.command("solo", "build")
        self.assertEqual(code, 1, err)
        self.assertIn("/solo/src/target is a link to another computer", err)

    def test_a_label_of_bazel_is_no_path(self):
        (self.share / "it").mkdir(parents=True)
        code, _, err, looks = self.command("module", "test --target /%s" % (self.share / "it"))
        self.assertEqual((code, looks), (1, []), err)
        self.assertIn("bazel is not installed", err)

    def test_a_compiler_package_is_not_looked_for_behind_such_a_link(self):
        for place in ("rattle.exe", "std", "rattle-x86_64-windows"):
            with self.subTest(link=place):
                self.fresh()
                write(self.repo / "rattle.exe")
                write(self.repo / "std/std.rti")
                self.lead_away(place)
                with mock.patch.dict(globals(), COMPILES=()):
                    code, _, err, looks = self.command("app", "build")
                self.assertEqual((code, looks), (1, []), err)
                self.assertIn("no Rattle compiler found", err)

    def test_doctor_names_such_a_link_in_its_list(self):
        self.lead_away("rattle-toolchain.toml")
        code, out, err, looks = self.command("app", "doctor --quick")
        self.assertEqual((code, looks), (101, []), err)
        link = self.repo / "rattle-toolchain.toml"
        self.assertIn("fix: cargo rattle: %s is a link to another computer" % link, out)

    def test_watch_judges_a_link_that_comes_while_it_runs(self):
        turns = []

        def sleep(_):
            turns.append(len(turns))
            if len(turns) == 3:
                for thread in set(threading.enumerate()) - {threading.current_thread()}:
                    thread.join(10)  # it reads the files as they were
                self.lead_away("app/src/n")
                looks.clear()
            if len(turns) > 9:
                raise KeyboardInterrupt
        with mock.patch.object(cargo_rattle.Watch.__init__, "__defaults__", (None, sleep, lambda: 1.0 * len(turns))), \
                _cwd(self.repo / "app"), noted(self.share) as looks:
            code, out, err = run_cargo_rattle("watch", "--compiler", str(self.compiler))
        self.assertEqual(looks, [])
        self.assertIn("app/src/n is a link to another computer", out + err)
        self.assertGreaterEqual(len(turns), 3)


class EveryLook(test_build.Base):
    """The judge is before every function of Python that asks the system about a path, so no command has to think of
    it."""
    windows = True

    def setUp(self):
        super().setUp()
        self.share, self.app = self.tmp / "share", self.work / "app"
        write(self.share / "f", "x")
        write(self.app / "src/lib.rt")
        self.link = self.app / "far"
        # Windows does not find a folder of this computer by a path with two slashes in front, and need not find one.
        self.far = "//nobody.invalid/share" if os.name == "nt" else "/%s" % self.share
        try:
            os.symlink(self.far, self.link, target_is_directory=True)
            os.symlink("far", self.app / "near", target_is_directory=True)
        except OSError as error:
            self.skipTest("no links here: %s" % error)

    def functions(self):
        return {(keeper, name): value for keeper in KEEPERS for name, value in vars(keeper).items() if callable(value)}

    def who(self, functions):
        """Which object each name holds. A judged function equals the one it wraps (`shutil` needs that), so the
        functions themselves cannot tell whether one was replaced or put back."""
        return {key: id(value) for key, value in functions.items()}

    def test_none_looks_through_such_a_link(self):
        beside, unlike = self.work / "beside", self.work / "unlike"
        write(beside, "x")
        ways = (
            lambda path: os.access(path, os.R_OK), lambda path: os.chdir(path), lambda path: os.chmod(path, 0o700),
            lambda path: os.listdir(path), lambda path: os.mkdir(path), lambda path: os.makedirs(path + "/a/b"),
            lambda path: os.open(path, os.O_RDONLY), lambda path: os.scandir(path), lambda path: os.stat(path),
            lambda path: os.truncate(path, 0), lambda path: os.utime(path), lambda path: next(os.walk(path)),
            lambda path: os.stat(os.fsencode(path)), lambda path: os.stat(path=path),
            lambda path: os.path.exists(path), lambda path: os.path.isdir(path), lambda path: os.path.isfile(path),
            lambda path: os.path.getsize(path), lambda path: os.path.realpath(path),
            lambda path: os.path.samefile(self.app, path),
            lambda path: open(path), lambda path: open(file=path), lambda path: io.open(path),
            lambda path: Path(path).exists(), lambda path: Path(path).is_dir(), lambda path: Path(path).is_file(),
            lambda path: Path(path).stat(), lambda path: Path(path).resolve(), lambda path: Path(path).read_bytes(),
            lambda path: Path(path).write_text("x"), lambda path: Path(path).touch(),
            lambda path: list(Path(path).iterdir()), lambda path: list(Path(path).glob("*/x")),
            lambda path: list(Path(path).rglob("*")), lambda path: glob.glob(path + "/*/x"),
            lambda path: list(self.app.glob("%s/*" % os.path.relpath(path, self.app))),
            lambda path: shutil.copyfile(path, beside), lambda path: shutil.copy2(path, beside),
            lambda path: shutil.copytree(path, unlike), lambda path: shutil.move(beside, path + "/x"),
            lambda path: shutil.which("x", path=path), lambda path: tempfile.mkdtemp(dir=path),
            lambda path: tempfile.TemporaryFile(dir=path), lambda path: zipfile.ZipFile(path),
            lambda path: tarfile.open(path),
        )
        # These ask for a link itself. The way to it can lead through another one.
        itself = (
            lambda path: os.lstat(path), lambda path: os.stat(path, follow_symlinks=False),
            lambda path: os.readlink(path), lambda path: Path(path).is_symlink(),
            lambda path: os.path.islink(path), lambda path: os.path.lexists(path),
            lambda path: getattr(os.path, "isjunction", os.path.islink)(path), lambda path: os.symlink("x", path),
            lambda path: os.remove(path), lambda path: os.unlink(path), lambda path: os.rmdir(path),
            lambda path: os.rename(path, unlike), lambda path: os.rename(beside, path),
            lambda path: os.replace(path, unlike), lambda path: os.replace(beside, path),
            lambda path: os.link(path, unlike), lambda path: os.link(beside, path), lambda path: shutil.rmtree(path),
        )
        behind = [self.link / "f", self.app / "near/f"]
        # What follows a colon in a name is a stream of the file.
        for path, asked in [(path, ways) for path in [self.link, self.app / "near", "%s:x" % self.link] + behind] + [
                (path, itself) for path in behind]:
            for number, way in enumerate(asked):
                with self.subTest(path=path, way=number, itself=asked is itself), noted(self.share) as looks:
                    with self.assertRaises(SystemExit) as stop, cargo_rattle.judged_looks():
                        way(str(path))
                    self.assertIn("%s is a link to another computer" % self.link, str(stop.exception))
                    self.assertEqual(looks, [])
        with cargo_rattle.judged_looks(), os.scandir(self.app) as entries:
            for entry in [entry for entry in entries if entry.name != "src"]:
                for ask in (entry.is_dir, entry.is_file, entry.stat):
                    with self.subTest(entry=entry.name, ask=ask), noted(self.share) as looks:
                        self.assertRaises(SystemExit, ask)
                        self.assertEqual(looks, [])

    def test_the_copy_of_windows_is_judged(self):
        """`shutil.copy2` hands both places to the system there."""
        copies = []
        windows = types.SimpleNamespace(CopyFile2=lambda *words: copies.append(words))
        with mock.patch.dict(sys.modules, _winapi=windows), cargo_rattle.judged_looks():
            for words in ((str(self.link), "x", 0), ("x", str(self.link / "f"), 0)):
                self.assertRaises(SystemExit, windows.CopyFile2, *words)
            windows.CopyFile2("x", "y", 0)
        self.assertEqual(copies, [("x", "y", 0)])

    def test_a_look_is_judged_while_another_thread_judges(self):
        judge, ends = cargo_rattle.refuse_share, []

        def look():
            try:
                os.stat(self.link)
            except SystemExit as end:
                ends.append(str(end))

        def slow(path):
            if threading.current_thread() is threading.main_thread():
                other = threading.Thread(target=look)
                other.start()
                other.join()
            judge(path)
        with mock.patch.object(cargo_rattle, "refuse_share", slow), cargo_rattle.judged_looks():
            os.stat(self.app)
        self.assertEqual(len(ends), 1)
        self.assertIn("%s is a link to another computer" % self.link, ends[0])

    def test_a_refusal_is_no_permission(self):
        """`doctor` and `watch` go on after one."""
        with noted(self.share) as looks, cargo_rattle.judged_looks():
            for path in (self.link / "f", self.link / "f", self.link, self.link):
                self.assertRaises(SystemExit, os.stat, path)
        self.assertEqual(looks, [])

    def test_what_is_asked_of_the_link_itself_is_answered(self):
        with noted(self.share) as looks, cargo_rattle.judged_looks():
            self.assertTrue(os.path.islink(self.link) and self.link.is_symlink() and os.path.lexists(self.link))
            self.assertFalse(getattr(os.path, "isjunction", lambda path: False)(self.link))
            self.assertTrue(os.readlink(self.link).replace("\\", "/").endswith(self.far.strip("/")))
            # Windows says of a link to a folder that is there already: access denied
            self.assertRaises((FileExistsError, PermissionError), os.symlink, "x", self.link)
            self.assertEqual(os.lstat(self.link).st_ino, os.stat(self.link, follow_symlinks=False).st_ino)
            with os.scandir(self.app) as entries:
                found = {entry.name: entry for entry in entries}
            self.assertEqual(sorted(found), ["far", "near", "src"])
            self.assertTrue(found["far"].is_symlink())
            self.assertFalse(found["far"].is_dir(follow_symlinks=False) or found["far"].is_file(follow_symlinks=False))
            # not `st_ino`: Windows gives none with the entries of a folder
            self.assertEqual(found["far"].stat(follow_symlinks=False).st_mode, os.lstat(self.link).st_mode)
            self.assertEqual(os.fspath(found["far"]), str(self.link))
            self.assertEqual(sorted(path.name for path in self.app.iterdir()), ["far", "near", "src"])
            os.rename(self.link, self.app / "other")
            os.replace(self.app / "other", self.link)
            with _cwd(self.app):
                os.symlink("far/x", "third")  # the first word is the text of the link, and no place
            with contextlib.suppress(OSError):  # not every system makes a second name for a link
                os.link(self.link, self.app / "fourth")
            os.remove(self.app / "third")
            with contextlib.suppress(NotADirectoryError):  # only Windows removes a link to a folder like a folder
                os.rmdir(self.app / "near")
            shutil.rmtree(self.app)  # the links, and nothing behind them
        self.assertEqual(looks, [])
        self.assertFalse(self.app.exists())
        self.assertTrue((self.share / "f").is_file())

    def test_a_link_of_your_own_is_followed(self):
        """One among the toolchains or in a folder of PATH, and one on the way to the folder that you are in, to this
        program or its Python, to a place where a compiler is looked for or to one that an environment variable
        names."""
        home, real = self.tmp / "home", os.path.realpath
        write(home / ".rattle/toolchains/x/f")

        def realpath(path, **kwargs):  # Windows does not follow some kinds of links, and says so with an error
            if str(path).startswith(str(self.tmp)):
                raise OSError("the link cannot be followed because its type is disabled")
            return real(path, **kwargs)

        def allowed(link, **names):
            with mock.patch.dict(os.environ, names), cargo_rattle.judged_looks():
                try:
                    os.path.exists(link / "f")
                except SystemExit:
                    return False
            return True
        for link, own in ((".rattle/own", True), (".rattle/toolchains/own", True), (".rattle/toolchains/x/own", False),
                          ("Downloads", True), ("rattle-x86_64-windows", True), ("own", False), ("app/own", False)):
            with self.subTest(link=link):
                (home / link).parent.mkdir(exist_ok=True)
                os.symlink(self.far, home / link, target_is_directory=True)
                self.assertIs(allowed(home / link), own)
                with mock.patch.object(os.path, "realpath", realpath):
                    self.assertIs(allowed(home / link), own)
        shutil.rmtree(home / ".rattle")
        os.symlink(self.far, home / ".rattle", target_is_directory=True)
        self.assertTrue(allowed(home / ".rattle"))
        self.assertFalse(allowed(self.link))
        there = str(self.link / "x")
        for keeper, name, value in ((os, "getcwd", lambda: there), (sys, "executable", there),
                                    (cargo_rattle, "__file__", there)):
            with self.subTest(name=name), mock.patch.object(keeper, name, value):
                self.assertTrue(allowed(self.link))
        self.assertTrue(allowed(self.link, PATH=os.pathsep.join(["x", str(self.app)])))
        self.assertFalse(allowed(self.link, PATH=str(self.app / "src")))
        self.assertFalse(allowed(self.link, PATH=str(self.work)))
        os.symlink(self.app, self.work / "bin", target_is_directory=True)
        self.assertTrue(allowed(self.link, PATH=str(self.work / "bin")))
        with mock.patch.object(os.path, "realpath", lambda path, **kwargs: "%s by its long name" % path):
            self.assertTrue(allowed(self.link, PATH=str(self.app)))
        self.assertTrue(allowed(self.link, DATA=os.pathsep.join(["x", str(self.app / "near/x")])))
        with _cwd(self.app):  # a place that is named from the folder that you are in can be one of a project
            self.assertFalse(allowed(self.link, DATA="far", PATH=os.pathsep.join(["", "."])))
        os.symlink(self.far, self.share / "next", target_is_directory=True)
        self.assertTrue(allowed(self.link / "next", DATA=str(self.link / "next/x")))

    def test_the_functions_of_python_are_put_back(self):
        before = self.functions()
        with cargo_rattle.judged_looks():
            self.assertNotEqual(self.who(self.functions()), self.who(before))
            self.assertIn(os.stat, os.supports_follow_symlinks)  # `shutil` asks this before it copies
        self.assertEqual(self.who(self.functions()), self.who(before))
        with self.assertRaises(SystemExit), cargo_rattle.judged_looks():
            os.stat(self.link)
        self.assertEqual(self.who(self.functions()), self.who(before))

    def test_a_thread_that_still_reads_while_the_program_ends_is_judged(self):
        before = self.functions()
        try:
            with mock.patch.object(cargo_rattle, "__name__", "__main__"), cargo_rattle.judged_looks():
                pass
            self.assertRaises(SystemExit, os.stat, self.link)
        finally:
            for (keeper, name), value in before.items():
                if vars(keeper)[name] is not value:
                    setattr(keeper, name, value)

    def test_no_part_of_python_keeps_a_function_that_is_not_judged(self):
        """A module or a class that has a name of its own for one would ask past the judge."""
        users = ("os", "io", "glob", "pathlib", "shutil", "tempfile", "zipfile", "cargo_rattle")
        parts = [module for name, module in sorted(sys.modules.items()) if name.partition(".")[0] in users]
        parts += [value for module in parts for value in vars(module).values() if isinstance(value, type)]
        functions = {id(getattr(keeper, name)) for keeper in KEEPERS[:4]
                     for name in ITSELF + THROUGH + OF_PATHS + ("scandir",) if callable(getattr(keeper, name, None))}
        self.assertGreater(len(functions), 20)
        with cargo_rattle.judged_looks():
            self.assertEqual([(part, name) for part in parts for name in list(vars(part))
                              if id(getattr(part, name, None)) in functions], [])


class WhereLinksLead(unittest.TestCase):
    """What Windows says of a link, whose full names start with two backslashes, a question mark and a backslash."""

    def leads(self, links, path, **more):
        def readlink(at):
            if str(at) not in links:
                raise OSError("not a link")
            return links[str(at)]
        with mock.patch.object(os, "readlink", readlink):
            found = cargo_rattle._link_to_another_computer(path, **more)
        return None if found is None else str(found)

    @unittest.skipIf(os.name == "nt", "the paths of this test are those of POSIX")
    def test_a_name_that_is_not_surely_one_of_this_computer_is_one_of_another(self):
        disk = "\\\\?\\Volume{01234567-0123-0123-0123-0123456789ab}\\"
        for text, elsewhere in (("\\\\?\\C:\\x", False), (disk, False), (disk.lower(), False), (disk[:-1], False),
                                ("../x", False), (disk + "x", True),
                                ("/x", False), ("\\\\?\\UNC\\host\\share", True),
                                ("\\\\host\\share", True), ("//host/share", True),
                                ("\\\\?\\unc\\host\\share", True), ("\\\\?\\Other\\host\\share", True),
                                ("\\\\.\\C:\\x", True), ("\\??\\UNC\\host\\share", True)):
            with self.subTest(text=text):
                self.assertEqual(self.leads({"/p/a": text}, "/p/a/f"), "/p/a" if elsewhere else None)
        # A disk that is mounted in a folder is no link to a path: the way goes on below that folder.
        self.assertEqual(self.leads({"/p/a": disk, "/p/a/f": "//host/share"}, "/p/a/f"), "/p/a/f")

    @unittest.skipIf(os.name == "nt", "the paths of this test are those of POSIX")
    def test_links_that_lead_nowhere_and_long_chains(self):
        self.assertIsNone(self.leads({"/p/a": "b", "/p/b": "a"}, "/p/a/f"))
        self.assertIsNone(self.leads({"/p/a": "a/x"}, "/p/a/f"))
        self.assertIsNone(self.leads({"/p/a": "."}, "/p/a/a/a/f"))
        self.assertEqual(self.leads({"/p/a": ".", "/p/b": "//host/share"}, "/p/a/a/b/f"), "/p/b")
        chain = {"/p/%d" % n: "%d" % (n + 1) for n in range(100)}
        self.assertIsNone(self.leads(chain, "/p/37"))  # 63 links, and Windows follows no more
        self.assertEqual(self.leads(chain, "/p/36"), "/p/99")

    @unittest.skipIf(os.name == "nt", "the paths of this test are those of POSIX")
    def test_the_name_of_a_stream_is_no_part_of_the_name_of_a_file(self):
        for links, path in (({"/p/a": "//host/share"}, "/p/a:x"), ({"/p/a": "//host/share"}, "/p/a:x:$DATA/f"),
                            ({"/p/b": "a:x", "/p/a": "//host/share"}, "/p/b")):
            with self.subTest(links=links, path=path):
                self.assertEqual(self.leads(links, path), "/p/a")

    def test_windows_is_asked_by_the_whole_name(self):
        for path, name in (("C:\\p\\a.", "\\\\?\\C:\\p\\a."), ("\\\\host\\share\\a", "\\\\?\\UNC\\host\\share\\a"),
                           ("\\\\?\\C:\\p", "\\\\?\\C:\\p"), ("\\\\.\\C:\\p", "\\\\.\\C:\\p"), ("/p/a", "/p/a")):
            self.assertEqual(cargo_rattle._whole_name(path), name)
        asked = mock.Mock(side_effect=OSError("not a link"))
        with mock.patch.multiple(cargo_rattle, IS_WINDOWS=True, _harmless=set(),
                                 _whole_name="the whole name of {}".format), mock.patch.object(os, "readlink", asked):
            cargo_rattle._judge("/p/a")
        self.assertEqual([call.args[0] for call in asked.call_args_list],
                         ["the whole name of " + os.path.abspath(path) for path in ("/p", "/p/a")])

    @unittest.skipIf(os.name == "nt", "the paths of this test are those of POSIX")
    def test_the_way_goes_on_behind_a_link_of_your_own(self):
        links = {"/p/a": "//host/share", "//host/share/b": "/q", "/q/c": "//host/more"}
        self.assertEqual(self.leads(links, "/p/a/b/c/d", own=lambda link: str(link) == "/p/a"), "/q/c")


class OnThisSystem(test_build.Base):
    """The same with a link to a name that no computer can have, so that it runs on Windows too."""
    windows = True

    def test_a_build_stops_at_a_link_to_another_computer(self):
        folder = self.work / "p"
        package(folder, {"name": "p", "version": "0.1.0", "crates": {"p": {"path": "."}}})
        write(folder / "src/main.rt", "fn main() {}\n")
        self.assertEqual(self.run_in(folder, "build", "--compiler", str(self.compiler))[0], 0)
        self.fake.calls.clear()
        for name in ("assets", "src/m.rt"):
            with self.subTest(link=name):
                try:
                    os.symlink("//nobody.invalid/share", folder / name, target_is_directory=name == "assets")
                except OSError as error:
                    self.skipTest("no links here: %s" % error)
                code, _, err = self.run_in(folder, "build", "--compiler", str(self.compiler))
                self.assertEqual(code, 1, err)
                self.assertIn("is a link to another computer", err)
                self.assertEqual(self.fake.calls, [])
                (folder / name).rmdir() if os.name == "nt" and name == "assets" else (folder / name).unlink()


if __name__ == "__main__":
    unittest.main()
