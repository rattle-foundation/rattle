# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `prove`: the steps that it runs, in what order and with which arguments, and above all
when it refuses. The compiler is a stand-in (`_prove_exec`, the one place where `prove` starts it),
so no proof kit of a real compiler is needed. A last layer runs the real compiler, and only when
$RATTLE_COMPILER names a compiler package that has a `prove/` folder.

The rule that these tests keep: a missing or changed file of the kit, a step that fails, and a step
that leaves no output are each a refusal, and the word `Proved` is printed only after every step
has run. `Controls` plants each fault in the check itself and shows that its test would then fail.

Run: python3 -m unittest discover -s tests -v
"""

import ast
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import threading
import unittest
from pathlib import Path
from unittest import mock

from test_build import Base, make_compiler, write
from test_cargo_rattle import SCRIPT, _cwd, cargo_rattle, run_cargo_rattle

LIBRARY = ["core", "os", "access", "global", "alloc", "heap", "std"]
LIB_DEPS = {"core": [], "os": ["core"], "global": ["core"], "access": ["core", "os"],
            "alloc": ["core", "global"], "heap": ["core", "access", "os"],
            "std": ["core", "access", "alloc", "global", "heap", "os"]}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def make_kit(compiler):
    """prove/ beside the stand-in compiler: the files that a kit has, each as KIT.json lists it."""
    kit = Path(compiler) / "prove"
    recipe = []
    for name in LIBRARY:
        args = ["interface", "--crate-name", name]
        for dep in LIB_DEPS[name]:
            args += ["--interface", "bazel-out/k8-fastbuild/bin/library/%s/%s.rti" % (dep, dep)]
        recipe.append({"label": "//library/%s:%s" % (name, name), "mnemonic": "RattleInterface",
                       "args": args, "copy_from": None, "writes": []})
    for label, hashes in (("//bazel:checked_logic", "logic.hashes"), ("//bazel:checked_linux_logic", "linux_logic.hashes")):
        logic = ["logic", "--logic-hashes", hashes, "--logic", "std=antt/lib/src", "--logic", "native=antt/lib/native/src"]
        if "linux" in label:
            logic += ["--logic", "RattleLinuxHost=logic/linux/host/src"]
        recipe.append({"label": label, "mnemonic": "RattleLogic", "args": logic, "copy_from": None, "writes": []})
    write(kit / "recipe.json", json.dumps(recipe))
    write(kit / "logic.hashes", "std x\n")
    write(kit / "linux_logic.hashes", "std x\n")
    write(kit / "source/antt/lib/src/Lib.antt", "-- logic\n")
    write(kit / "source/antt/lib/native/src/Lib.antt", "-- native\n")
    write(kit / "source/logic/linux/host/src/Lib.antt", "-- host\n")
    write(kit / "prebuilt/checked_logic/libraries", "x")
    write(kit / "prebuilt/checked_linux_logic/libraries", "x")
    for name in LIBRARY:
        for ext in ("rti", "rtc", "rtb", "contracts", "contracts.below", "contracts.layouts",
                    "contracts.records", "theorem", "typing"):
            write(kit / "prebuilt/library" / name / ("%s.%s" % (name, ext)), "%s %s" % (name, ext))
    seal(compiler)
    return kit


def seal(compiler):
    """Writes KIT.json for what prove/ holds now, for the stand-in compiler."""
    kit = Path(compiler) / "prove"
    files = {}
    for base, _, names in os.walk(kit):
        for n in names:
            p = Path(base) / n
            rel = p.relative_to(kit).as_posix()
            if rel != "KIT.json":
                files[rel] = [p.stat().st_size, sha(p.read_bytes())]
    exe = Path(compiler) / cargo_rattle.compiler_names()[0]
    data = {"format": 1, "compiler_sha256": sha(exe.read_bytes()), "library": LIBRARY, "files": files}
    write(kit / "KIT.json", json.dumps(data))


class Exec:
    """The stand-in for `_prove_exec`: records each command and writes what that step writes."""

    def __init__(self):
        self.calls = []
        self.fail_on = None  # a step name, like `theorem`
        self.fail_status = 1  # how a failing step ends
        self.fail_text = "error: `small` has goals that its tactic doesn't prove\n"  # what it says
        self.fail_at = None  # the number of the call that fails
        self.silent_on = None  # a step that ends with status 0 and writes nothing
        self.say_on = None  # (step, text): a step that says this on stderr and succeeds
        self.envs = []  # the environment of each step
        self.after = None  # called with the number of the call, once the call has been recorded
        # `contract-list` proves nothing and is not a step, so it is kept apart from `calls`
        self.lists = []  # each such command
        self.foreign = {}  # {crate: the foreign functions that the compiler names}
        self.reads = {}  # {crate: the files that the compiler says it read beside the root, from its folder}
        self.includes = {}  # {crate: the same for `include_str!` and `include_bytes!`}
        self.list_ends = None  # None: a whole list; "refused", "nothing" or "cut": no list that counts

    def __call__(self, command, cwd, env, what):
        if command[1] == "contract-list":
            self.lists.append(list(command))
            if self.list_ends == "refused":
                return 1, "", "error: no list\n"
            if self.list_ends != "nothing":
                crate = command[command.index("--crate-name") + 1]
                root = Path(command[-1])  # the real one writes its folder with `/` too, and the rest as it is asked for
                files, included = ([root.parent.as_posix() + "/" + name for name in names.get(crate, [])] for names in (self.reads, self.includes))
                lines = [{"reason": "crate", "version": 1, "files": [{"path": name} for name in [root.as_posix()] + files], "included_files": included}]
                lines += [{"reason": "function", "version": 1, "path": name, "implementation": "foreign"}
                          for name in self.foreign.get(crate, [])]
                if self.list_ends != "cut":
                    lines.append({"reason": "contracts-finished", "version": 1})
                path = Path(command[command.index("--output") + 1])
                path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
            return 0, "", ""
        self.calls.append((list(command), Path(cwd)))
        self.envs.append(dict(env))
        if self.after:
            self.after(len(self.calls))
        step = command[1]
        if self.say_on and step == self.say_on[0]:
            return 0, "", self.say_on[1]
        if step == self.fail_on or self.fail_at == len(self.calls):
            return self.fail_status, "", self.fail_text
        if step == self.silent_on:
            return 0, "", ""
        for flag in ("--output", "--codegen-output", "--export-output"):
            if flag in command:
                path = Path(command[command.index(flag) + 1])
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"out")
                if step == "contracts" and flag == "--output":
                    for suffix in (".below", ".layouts", ".records"):
                        Path(str(path) + suffix).write_bytes(b"out")
        return 0, "", ""

    def steps(self):
        return [c[1] for c, _ in self.calls]

    def words(self, i, flag):
        c = self.calls[i][0]
        return [c[j + 1] for j, w in enumerate(c) if w == flag]


class ProveBase(Base):
    def setUp(self):
        super().setUp()
        self.kit = make_kit(self.compiler)
        self.exec = Exec()
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", self.exec)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.real_memory = cargo_rattle._memory_for_recheck
        room = mock.patch.object(cargo_rattle, "_memory_for_recheck", return_value=(1 << 40, None))  # not this machine's
        self.memory = room.start()
        self.addCleanup(room.stop)
        # one step after the other, so that the calls come in one order; `TwoAtOnce` runs two
        self.beside(False)

    def beside(self, yes):
        patcher = mock.patch.object(cargo_rattle, "_room_for_two", lambda: yes)
        patcher.start()
        self.addCleanup(patcher.stop)

    def package(self, folder, crates, name="app"):
        """A package: `crates` is {name: (kind, deps, {file: text})}."""
        folder = Path(folder)
        entries = {}
        for crate, (kind, deps, files) in crates.items():
            entries[crate] = {"path": "crates/" + crate, "deps": deps}
            root = "main.rt" if kind == "bin" else "lib.rt"
            write(folder / "crates" / crate / "src" / root, "fn f() {}\n")
            for rel, text in files.items():
                write(folder / "crates" / crate / rel, text)
        write(folder / "Rattle.json", json.dumps({"name": name, "version": "0.1.0", "crates": entries}))
        return folder

    def prove(self, folder, *extra):
        return self.run_in(folder, "prove", "--compiler", str(self.compiler), *extra)


class SrcBinNotProved(ProveBase):
    def test_a_program_of_src_bin_that_no_crate_is_made_of_is_said_not_proved(self):
        folder = self.package(self.work / "app", {"app": ("bin", ["std"], {"src/bin/x.rt": "fn main() {}\n"})})
        status, out, err = self.prove(folder)
        self.assertEqual(status, 0, err)
        self.assertIn("warning: crates/app/src/bin/x.rt is not built", err)
        self.assertIn("note: not proved, so nothing is said of it: program `crates/app/src/bin/x.rt`", err)
        status, out, err = self.prove(folder, "--message-format", "json")
        self.assertEqual(json.loads(out.splitlines()[-1])["targets_not_proved"],
                         [{"kind": "program", "name": "crates/app/src/bin/x.rt"}])


class Texts(unittest.TestCase):
    def test_the_hash_of_a_file_is_of_all_of_it(self):
        with tempfile.TemporaryDirectory() as folder:
            for size in (0, 1, (1 << 18) + 1, (9 << 20) + 1):
                data = bytes(range(251)) * (size // 251 + 1)
                file = Path(folder) / str(size)
                file.write_bytes(data[:size])
                self.assertEqual(cargo_rattle._hash_file(file), hashlib.sha256(data[:size]).hexdigest())

    def test_whether_a_disk_ignores_case_is_what_the_disk_does(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ("prove", "123"):  # by a name without letters nothing can be said
                (Path(folder) / name).mkdir()
                self.assertEqual(cargo_rattle._ignores_case(Path(folder) / name), name == "prove" and (Path(folder) / "PROVE").exists())


class TwoAtOnce(ProveBase):
    """The theorem of a crate's tests runs beside the next step: see `Prove.run_two`."""

    room_for_two = staticmethod(cargo_rattle._room_for_two)

    def program(self):
        return self.package(self.work / "p", {"app": ("bin", ["std"], {})})

    def meet(self):
        """The stand-in, but the step of the tests ends only once the theorem has started (or after 30 s)."""
        theorem, met = threading.Event(), []

        def run(command, cwd, env, what):
            made = self.exec(command, cwd, env, what)
            if command[1] == "theorem" and "--tests" in command:
                met.append(theorem.wait(30))
            elif command[1] == "theorem":
                theorem.set()
            return made
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", run)
        patcher.start()
        self.addCleanup(patcher.stop)
        return met

    def test_the_theorem_starts_while_the_tests_are_proved(self):
        self.beside(True)
        met = self.meet()
        status, _, err = self.prove(self.program())
        self.assertEqual(status, 0, err)
        self.assertEqual(met, [True])
        self.assertEqual(self.exec.steps(), ["interface", "bodies", "theorem", "theorem", "verdict"])

    def test_one_after_the_other_without_room(self):
        self.beside(False)
        status, _, err = self.prove(self.program())
        self.assertEqual(status, 0, err)
        self.assertEqual(self.exec.steps(), ["interface", "bodies", "theorem", "theorem", "verdict"])

    def test_room_needs_two_processors_and_memory(self):
        for threads, left, room in ((4, 8 << 30, True), (1, 8 << 30, False), (4, 6 << 30, False), (4, None, False)):
            with self.subTest(threads=threads, left=left), \
                    mock.patch.object(cargo_rattle, "_default_threads", lambda: threads), \
                    mock.patch.object(cargo_rattle, "_memory_left", lambda: left):
                self.assertEqual(self.room_for_two(), room)

    def test_on_windows_memory_is_what_is_free_and_can_be_committed(self):
        for said in ([5, 3], [3, 5]):
            with self.subTest(said), mock.patch.object(cargo_rattle, "IS_WINDOWS", True), \
                    mock.patch.object(cargo_rattle, "_windows_memory_left", lambda: list(said)):
                self.assertEqual(cargo_rattle._memory_left(), 3)

    @unittest.skipUnless(os.name == "nt", "Windows is asked")
    def test_windows_says_how_much_memory_is_left(self):
        for left in cargo_rattle._windows_memory_left():
            self.assertEqual(left % 4096, 0)  # whole pages, so it is no number of another field
            self.assertTrue(16 << 20 < left < 1 << 46, left)
        self.assertEqual(len(cargo_rattle._windows_memory_left()), 2)

    def test_a_refusal_of_either_step_stops_the_proof_and_the_tests_are_told_first(self):
        self.beside(True)
        pkg = self.program()
        for bad, told in (((True,), "proof of `app` with its tests"), ((False,), "proof of `app`"),
                          ((True, False), "proof of `app` with its tests")):
            with self.subTest(bad=bad):
                def run(command, cwd, env, what, bad=bad):
                    made = self.exec(command, cwd, env, what)
                    if command[1] == "theorem" and ("--tests" in command) in bad:
                        return 1, "", "error: it does not hold\n"
                    return made
                self.exec.calls.clear()
                with mock.patch.object(cargo_rattle, "_prove_exec", run):
                    status, _, err = self.prove(pkg)
                self.assertNotEqual(status, 0)
                self.assertIn("the %s failed" % told, err)
                self.assertNotIn("Proved", err)
                self.assertNotIn("verdict", self.exec.steps())

    def test_what_a_step_made_is_noted_before_the_other_one_ends(self):
        self.beside(True)
        library = self.package(self.work / "l", {"sift": ("lib", ["std"], {})})
        for pkg, late, early in ((self.program(), "app.tests.theorem", "app.theorem"),
                                 (self.program(), "app.theorem", "app.tests.theorem"),
                                 (library, "sift.tests.theorem", "sift.contracts")):
            with self.subTest(early=early):
                written, ended = threading.Event(), []

                def run(command, cwd, env, what):
                    result = self.exec(command, cwd, env, what)
                    if "--output" not in command:
                        return result
                    output = Path(command[command.index("--output") + 1])
                    if output.name == early:
                        ended.append(output)
                        written.set()
                    elif output.name == late:
                        self.assertTrue(written.wait(30))
                        time.sleep(1)  # the other compiler has ended: whoever writes now is not the step
                        ended[0].write_text("another text", encoding="utf-8")
                    return result
                with mock.patch.object(cargo_rattle, "_prove_exec", run):
                    status, _, err = self.prove(pkg)
                self.assertEqual(status, 4, err)
                self.assertIn("is not as this proof left it", err)
                self.assertNotIn("Proved", err)

    def test_an_error_of_the_step_beside_is_not_lost(self):
        self.beside(True)

        def run(command, cwd, env, what):
            if "--tests" in command:
                raise cargo_rattle.StepTimedOut("the %s took too long" % what)
            return self.exec(command, cwd, env, what)
        with mock.patch.object(cargo_rattle, "_prove_exec", run):
            status, _, err = self.prove(self.program())
        self.assertNotEqual(status, 0)
        self.assertIn("proof of `app` with its tests took too long", err)
        self.assertNotIn("Proved", err)


class Steps(ProveBase):
    def test_the_kit_is_loaded_once_and_the_foreign_functions_are_still_named(self):
        pkg = self.package(self.work / "p", {"app": ("bin", ["std"], {})})
        write(pkg / "crates" / "app" / "src" / "main.rt",
              'unsafe extern "C" {\n    safe fn getpid() -> i32;\n}\nfn main() {}\n')
        load, loads = cargo_rattle.Kit.load, []

        def counted(*args, **kwargs):
            loads.append(1)
            return load(*args, **kwargs)
        with mock.patch.object(cargo_rattle.Kit, "load", counted):
            status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertEqual(len(loads), 1)
        self.assertIn("proved up to assumptions: 1 foreign function (app::getpid)", err)

    def test_step_limit_reaches_proof_steps(self):
        pkg = self.package(self.work / "p", {
            "sift": ("lib", ["std"], {}),
            "app": ("bin", ["sift"], {}),
        })
        status, _, err = self.prove(pkg, "--step-limit", "80000000")
        self.assertEqual(status, 0, err)
        bounded = {"contracts", "theorem", "typing", "verdict"}
        self.assertTrue(bounded.issubset(self.exec.steps()))
        for index, step in enumerate(self.exec.steps()):
            self.assertEqual(self.exec.words(index, "--step-limit"),
                             ["80000000"] if step in bounded else [])

    def test_step_limit_rejects_nonpositive_and_overflowing_values(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        for value in ("0", "-1", str(2**64)):
            with self.subTest(value=value):
                status, _, err = self.prove(pkg, "--step-limit", value)
                self.assertNotEqual(status, 0)
                self.assertIn("--step-limit must be a positive number below 2^64", err)
        self.assertEqual(self.exec.steps(), [])

    def test_a_library_runs_the_steps_of_the_rules_in_order(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {
            "specs/Lib.antt": "-- s\n", "proofs/Lib.antt": "-- p\n", "proofs/Invariants.antt": "-- i\n"})})
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertEqual(self.exec.steps(), ["interface", "theorem", "contracts", "theorem", "typing"])
        self.assertIn("Proved `sift`", err)
        self.assertRegex(err, r"Proved `sift` \(\d+ steps, \d+\.\d+s\) for x86_64-linux")
        # the tests' theorem has the proofs, the specs and --tests; the crate's own has --contracts of its own
        tests = self.exec.calls[1][0]
        self.assertIn("--tests", tests)
        self.assertEqual(self.exec.words(1, "--spec")[0].split("=")[0], "Lib.antt")
        self.assertEqual([w.split("=")[0] for w in self.exec.words(1, "--antt")], ["Invariants.antt", "Lib.antt"])
        self.assertEqual(self.exec.words(2, "--library-crates"), [",".join(LIBRARY)])
        contracts = [Path(c).name for c in self.exec.words(2, "--contracts")]
        self.assertEqual(contracts, ["%s.contracts" % n for n in LIBRARY])
        own = [Path(c).name for c in self.exec.words(3, "--contracts")]
        self.assertEqual(own[-1], "sift.contracts")
        typing = [Path(c).name for c in self.exec.words(4, "--contracts")]
        self.assertEqual(typing, ["%s.contracts" % n for n in LIBRARY])
        self.assertIn("--untracked", self.exec.calls[3][0])
        self.assertIn("--then-typing", self.exec.calls[3][0])

    def test_every_step_gets_the_logic_of_the_kit_and_a_checked_logic(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        self.assertEqual(self.prove(pkg)[0], 0)
        for i in (1, 2, 3, 4):
            self.assertEqual(Path(self.exec.words(i, "--logic-hashes")[0]).name, "logic.hashes")
            self.assertEqual(Path(self.exec.words(i, "--checked-logic")[0]).name, "checked_logic")
            logic = self.exec.words(i, "--logic")
            self.assertTrue(all(str(self.kit / "source") in w for w in logic), logic)

    def test_a_crate_that_names_another_gets_its_contracts_and_comes_after_it(self):
        pkg = self.package(self.work / "p", {
            "app_b": ("lib", ["std", "app_a"], {}), "app_a": ("lib", ["std"], {})})
        self.assertEqual(self.prove(pkg)[0], 0)
        names = [Path(c[c.index("--output") + 1]).name for c, _ in self.exec.calls if c[1] == "interface"]
        self.assertEqual(names, ["app_a.rti", "app_b.rti"])
        b_contracts = [c for c, _ in self.exec.calls if c[1] == "contracts" and "app_b" in c]
        self.assertIn("app_a.contracts", [Path(w).name for w in b_contracts[0]])
        typing = [c for c, _ in self.exec.calls if c[1] == "typing" and "app_b" in c][0]
        order = [Path(w).name for w in typing if w.endswith(".contracts")]
        self.assertEqual(order, ["%s.contracts" % n for n in LIBRARY] + ["app_a.contracts"])

    def test_a_program_gets_a_verdict_over_the_theorems_in_postorder(self):
        pkg = self.package(self.work / "p", {"app": ("bin", ["std"], {})})
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertEqual(self.exec.steps(), ["interface", "bodies", "theorem", "theorem", "verdict"])
        verdict = self.exec.calls[-1][0]
        self.assertEqual(Path(self.exec.words(4, "--logic-hashes")[0]).name, "linux_logic.hashes")
        theorems = [Path(w).name for w in verdict if w.endswith(".theorem")]
        self.assertEqual(theorems, ["%s.theorem" % n for n in LIBRARY] + ["app.theorem"])
        self.assertEqual(len(self.exec.words(4, "--bodies")), len(LIBRARY) + 1)
        self.assertTrue((pkg / "target" / "prove" / "bin" / "app").is_file())


class WindowsVerdict(ProveBase):
    """A `prove` on Windows is about the program for Linux, and each yes says so: nobody may take it for the `.exe`."""
    windows = True

    def test_the_text_says_which_program_it_is_about(self):
        pkg = self.package(self.work / "p", {"app": ("bin", ["std"], {})})
        for words in ((), ("-q",)):
            status, _, err = self.prove(pkg, *words)
            self.assertEqual(status, 0, err)
            self.assertRegex(err, r"Proved `app` .* for x86_64-linux, not for Windows\n")
            self.assertRegex(err, r"the proved program \S+, which runs on Linux\n")
            self.assertIn("No proof covers a program for Windows (`.exe`)", err)

    def test_a_no_says_nothing_of_a_program(self):
        self.exec.fail_on = "theorem"
        status, _, err = self.prove(self.package(self.work / "p", {"app": ("bin", ["std"], {})}))
        self.assertEqual(status, 101, err)
        self.assertNotIn("this proof is about", err)

    def test_on_linux_it_is_the_program_that_build_makes(self):
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False):
            compiler = make_compiler(self.tmp / "linux")
            make_kit(compiler)
            status, _, err = self.run_in(self.package(self.work / "p", {"app": ("bin", ["std"], {})}),
                                         "prove", "--compiler", str(compiler))
        self.assertEqual(status, 0, err)
        self.assertNotIn(".exe", err)

    def test_the_download_of_the_kit_is_the_one_of_the_compiler_s_version(self):
        shutil.rmtree(self.kit)
        write(self.compiler / "VERSION", "version 0.1.0\ncommit %s\n" % ("a" * 40))
        status, _, err = self.prove(self.package(self.work / "p", {"app": ("bin", ["std"], {})}))
        self.assertEqual(status, 1, err)
        self.assertIn("/releases/tag/v0.1.0 and unpack it in ", err)
        self.assertIn("Download rattle-x86_64-windows-prove.zip (604 MB, 3.3 GB unpacked) from ", err)

    def test_a_kit_of_another_version_says_both_commits_and_what_to_do(self):
        write(self.compiler / "VERSION", "version 0.1.0\ncommit %s\n" % ("a" * 40))
        data = json.loads((self.kit / "KIT.json").read_text())
        write(self.kit / "KIT.json", json.dumps(dict(data, commit="b" * 40)))
        (self.compiler / cargo_rattle.compiler_names()[0]).write_bytes(b"another compiler")
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", True):
            status, _, err = self.prove(self.package(self.work / "p", {"app": ("bin", ["std"], {})}))
        self.assertEqual((status, self.exec.calls), (1, []), err)
        for part in ("is for another compiler than", "the kit is of commit bbbbbbbbbbbb and the compiler of commit "
                     "aaaaaaaaaaaa. Remove the folder", "rattle-x86_64-windows-prove.zip"):
            self.assertIn(part, err)

    def test_a_package_without_a_kit_is_refused(self):
        shutil.rmtree(self.kit)
        status, _, err = self.prove(self.package(self.work / "p", {"app": ("bin", ["std"], {})}))
        self.assertEqual((status, self.exec.calls), (1, []), err)
        self.assertIn("this compiler package for Windows has no proof kit", err)
        for part in ("Download rattle-x86_64-windows-prove.zip (604 MB, 3.3 GB unpacked) from ", "unpack it in %s," % self.compiler.resolve(),
                     str(self.compiler.resolve() / "prove" / "KIT.json"), "-Prove"):
            self.assertIn(part, err)
        self.assertNotIn(cargo_rattle.LINUX_PACKAGE, err)  # its `rattle` does not run here


class LineEnds(ProveBase):
    def test_no_text_is_written_with_the_line_ends_of_the_system(self):
        """The compiler refuses a CR in a .antt file, and Windows writes one where nobody says `newline`."""
        found, looked = [], 0
        for script in ("cargo-rattle", "fill.py", "starter.py", "make-prove-kit.py", "replay-prove-kit.py"):
            for node in ast.walk(ast.parse(PACKER.with_name(script).read_text(encoding="utf-8"))):
                if not isinstance(node, ast.Call):
                    continue
                name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                words = [a.value for a in node.args + [k.value for k in node.keywords if k.arg == "mode"] if isinstance(a, ast.Constant)]
                writes = name == "write_text" or name in ("open", "fdopen") and any(
                    re.fullmatch(r"[wax]\+?t?|r\+t?", str(w)) for w in words)
                looked += writes
                if writes and not any(k.arg == "newline" for k in node.keywords):
                    found.append("%s:%d" % (script, node.lineno))
        self.assertEqual(found, [])
        self.assertTrue(looked, "no call was found, so this says nothing")

    def test_the_proof_that_prove_writes_for_a_program_beside_its_library_has_none(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {"src/main.rt": "fn main() {}\n"})})
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        read = [p for p in (pkg / "target/prove/in").rglob("*.antt")]
        self.assertTrue(read, "none was written, so this says nothing")
        self.assertEqual([p for p in read if b"\r" in p.read_bytes()], [])


class TemporaryFiles(ProveBase):
    """On Windows a run has a folder for the temporary files of its steps, where `verdict` keeps its tables."""

    def test_strength_and_the_lsp_worker_give_their_steps_a_folder_too(self):
        strength = object.__new__(cargo_rattle._Strength)
        strength.out = self.tmp / "work"
        worker = object.__new__(cargo_rattle._ProofInputs)
        worker.args = mock.Mock(editor_target=self.tmp / "editor")
        for job, folder in ((strength, strength.out), (worker, worker.args.editor_target)):
            with mock.patch.object(cargo_rattle, "IS_WINDOWS", True):
                self.assertEqual((job.env()["TEMP"], job.env()["TMP"]), (str(folder), str(folder)))
            with mock.patch.object(cargo_rattle, "IS_WINDOWS", False):
                self.assertEqual(job.env(), {"GLIBC_TUNABLES": cargo_rattle._PROVE_TUNING})

    tables_in_memory = staticmethod(cargo_rattle._tables_in_memory)

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(cargo_rattle, "_tables_in_memory", self.tables_in_memory)
        patcher.start()
        self.addCleanup(patcher.stop)

    def as_on_windows(self, *extra, kind="bin", free=1 << 40, sparse=True):
        """(status, stderr) of a proof, and the folder that each step got: it is there, and a step can make a file in it."""
        folders = []

        def look(_):
            env = self.exec.envs[-1]
            self.assertEqual(set(env), {"GLIBC_TUNABLES", "TEMP", "TMP"})
            self.assertEqual(env["TEMP"], env["TMP"])
            (Path(env["TEMP"]) / ("%d.tmp" % len(folders))).write_bytes(b"tables")
            folders.append(env["TEMP"])
        self.exec.after = look
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", True), \
                mock.patch.object(cargo_rattle, "_has_sparse_files", lambda folder: sparse), \
                mock.patch.object(cargo_rattle.shutil, "disk_usage", return_value=mock.Mock(free=free)):
            place = Path(tempfile.mkdtemp(dir=self.tmp))
            compiler = make_compiler(place / "windows")
            make_kit(compiler)
            package = self.package(place / "p", {"app": (kind, ["std"], {})})
            status, _, err = self.run_in(package, "prove", "--compiler", str(compiler), *extra)
        self.assertEqual(len(set(folders)), 1, err)
        return status, err, Path(folders[0])

    def test_the_steps_get_a_folder_of_their_own_that_goes_at_the_end(self):
        status, err, folder = self.as_on_windows()
        self.assertEqual(status, 0, err)
        self.assertEqual(folder.parent, Path(tempfile.gettempdir()))
        self.assertFalse(folder.exists())

    def test_it_goes_after_a_no_too(self):
        self.exec.fail_on = "theorem"
        status, err, folder = self.as_on_windows()
        self.assertEqual(status, 101, err)
        self.assertFalse(folder.exists())

    def test_a_later_run_removes_what_a_killed_one_left_and_nothing_else(self):
        def folder(name, age, *files):
            for file in files:
                write(self.tmp / name / file, "kept")
            (self.tmp / name).mkdir(exist_ok=True)
            os.utime(self.tmp / name, (time.time() - age,) * 2)
        folder("cargo-rattle-prove-killed__", 70)
        folder("cargo-rattle-prove-justnow_", 50)
        folder("cargo-rattle-prove-goes_on_", 70, "open")
        folder("cargo-rattle-prove-of-the-user", 70)
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", True), mock.patch.object(tempfile, "tempdir", str(self.tmp)), \
                cargo_rattle._temporary_folder() as mine:
            self.assertEqual(len(list(Path(mine).iterdir())), 1)
            left = sorted(p.name[19:] for p in self.tmp.glob("cargo-rattle-prove-*") if p != Path(mine))
        self.assertEqual(left, ["goes_on_", "justnow_", "of-the-user"])
        self.assertFalse(Path(mine).exists())

    def test_a_folder_that_can_not_be_removed_changes_no_answer(self):
        with mock.patch.object(shutil, "rmtree", side_effect=lambda path, ignore_errors=False: self.assertTrue(ignore_errors)), \
                mock.patch.object(cargo_rattle, "IS_WINDOWS", True), cargo_rattle._temporary_folder() as folder:
            pass
        os.rmdir(folder)

    @unittest.skipUnless(sys.platform == "win32", "only Windows removes the file of a process that is killed")
    def test_a_killed_run_leaves_an_empty_folder(self):
        code = ("import importlib.util as u, sys; from importlib.machinery import SourceFileLoader as L; l = L('c', sys.argv[1]); "
                "m = u.module_from_spec(u.spec_from_loader('c', l)); l.exec_module(m)\n"
                "with m._temporary_folder() as folder: print(folder, flush=True); sys.stdin.read()")
        run = subprocess.Popen([sys.executable, "-B", "-c", code, str(SCRIPT)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                               env=dict(os.environ, TMPDIR=str(self.tmp)))
        with run:
            folder = Path(run.stdout.readline().strip())
            self.assertEqual(len(list(folder.iterdir())), 1)
            run.kill()
        self.assertEqual(list(folder.iterdir()), [])

    def test_the_folder_lies_where_the_sentence_about_the_disk_says_that_it_can_be_put(self):
        other = self.tmp / "other"
        other.mkdir()
        with mock.patch.dict(os.environ, {"TMPDIR": str(other), "TEMP": str(self.tmp), "TMP": str(self.tmp)}), \
                mock.patch.object(tempfile, "tempdir", None):
            _, err, folder = self.as_on_windows(free=0)
        self.assertEqual(folder.parent, other)
        self.assertIn("the disk of %s has" % other, err)

    def test_little_room_for_a_program_is_said_before_it_starts(self):
        for kind, free, said in (("bin", (8 << 30) - 1, True), ("bin", 8 << 30, False), ("lib", 0, False)):
            for extra in ((), ("--message-format", "json")):
                with self.subTest(kind=kind, free=free, extra=extra):
                    status, err, _ = self.as_on_windows("--jobs", "3", *extra, kind=kind, free=free)
                    self.assertEqual(status, 0, err)
                    self.assertEqual("has less than 8.6 GB free, so the proof of a program can take 24 GB of memory" in err, said, err)
                    self.assertEqual("TMPDIR" in err, said, err)
                    if said and not extra:
                        self.assertLess(err.index("TMPDIR"), err.index("Proving"))

    def test_a_disk_without_sparse_files_and_a_long_path_are_said_too(self):
        self.assertIn("the disk of %s has no sparse files or is on another computer, so" % tempfile.gettempdir(), self.as_on_windows(sparse=False)[1])
        for folder, said in (("x" * 187, False), ("x" * 188, True), ("\U0001f40d" * 93 + "x", False), ("\U0001f40d" * 94, True)):  # a snake counts twice
            with self.subTest(folder), mock.patch.object(cargo_rattle, "IS_WINDOWS", True), \
                    mock.patch.object(cargo_rattle, "_has_sparse_files", lambda folder: True), \
                    mock.patch.object(cargo_rattle.shutil, "disk_usage", return_value=mock.Mock(free=1 << 40)), \
                    mock.patch.object(tempfile, "tempdir", folder):
                self.assertEqual("is too long for" in str(cargo_rattle._tables_in_memory(1)), said)
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), mock.patch.object(tempfile, "tempdir", "x" * 188):
            self.assertIsNone(cargo_rattle._tables_in_memory(1))  # on Linux the tables take no memory that nothing is written to

    @unittest.skipUnless(sys.platform == "win32", "asks Windows")
    def test_a_disk_is_judged_by_whether_a_file_on_it_can_be_sparse(self):
        file = self.tmp / "tables"
        file.write_bytes(b"")
        made = subprocess.run(["fsutil", "sparse", "setflag", str(file)], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
        self.assertEqual(cargo_rattle._has_sparse_files(str(self.tmp)), made.returncode == 0, made)
        self.assertFalse(cargo_rattle._has_sparse_files("\\\\localhost\\no such share\\folder"))
        import ctypes
        kernel = mock.Mock(wraps=ctypes.WinDLL("kernel32"))
        with mock.patch.object(ctypes, "WinDLL", return_value=kernel):
            for kind, fits in ((3, made.returncode == 0), (4, False)):  # a disk of this computer, and one of another
                kernel.GetDriveTypeW.side_effect = lambda root: kind
                self.assertEqual(cargo_rattle._has_sparse_files(str(self.tmp)), fits)

    def test_more_threads_than_workers_take_no_more_memory(self):
        self.assertIn("can take 64 GB of memory", self.as_on_windows("--jobs", "32", free=0)[1])

    def test_the_numbers_are_those_of_the_compiler(self):
        compiler = Path(SCRIPT).resolve().parents[2] / "rattle/compiler"
        for file, line in (("backend/codegen/optimizing/worker/src/zeroed.windows.rt", "const FREE_ON_DISK: u64 = 8 << 30;"),
                           ("limits/src/lib.rt", "pub const MAX_LIBRARY_WORKERS: usize = 8;")):
            self.assertIn("\n" + line + "\n", (compiler / file).read_text(encoding="utf-8"))
        self.assertEqual((cargo_rattle._FREE_FOR_TABLES, cargo_rattle._WORKERS_OF_A_VERDICT), (8 << 30, 8))

    @unittest.skipUnless(sys.platform == "win32", "asks Windows")
    def test_windows_names_that_folder_to_a_step(self):
        self.as_on_windows()
        ask = "import ctypes; b = ctypes.create_unicode_buffer(300); ctypes.windll.kernel32.GetTempPathW(300, b); print(b.value)"
        said = subprocess.run([sys.executable, "-c", ask], env=self.exec.envs[-1], stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(Path(said.stdout.strip()), Path(self.exec.envs[-1]["TEMP"]), said)


class LongCommands(unittest.TestCase):
    """Windows starts no command line of 32,767 characters, so such a step gets its words from a file."""

    def started(self, words, windows=True):
        """What stands for the command [`rattle.exe`, *WORDS], and the bytes of its file of words."""
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", windows):
            with cargo_rattle._startable(["rattle.exe"] + words, "proof of `app`") as command:
                if command[1:] == words:
                    return None
                self.assertEqual(command[0], "rattle.exe")
                self.assertEqual(len(command), 2)
                self.assertTrue(command[1].startswith("@"), command[1])
                file = Path(command[1][1:])
                text = file.read_bytes()
        self.assertFalse(file.exists())
        return text

    def test_only_a_command_that_is_too_long_gets_a_file(self):
        longest = 32766 - len("rattle.exe ")
        self.assertIsNone(self.started(["a" * longest]))
        self.assertEqual(self.started(["a" * (longest + 1)]), b"a" * (longest + 1) + b"\n")
        self.assertIsNone(self.started(["a" * 100000], windows=False))

    def test_a_character_outside_the_first_plane_counts_twice(self):
        self.assertIsNone(self.started(["\U0001f600" * 16000]))
        self.assertIsNotNone(self.started(["\U0001f600" * 16384]))

    def test_each_word_is_a_line_as_it_is(self):
        words = ["theorem", "--antt", "a b=c d.antt", "@x", '"', "\u00e4", "b" * 40000]
        self.assertEqual(self.started(words), "".join(w + "\n" for w in words).encode("utf-8"))

    def test_a_word_that_is_no_line_is_refused(self):
        for word in ("", "a\nb", "a\rb", "a\0b", "a\udc80"):
            with self.subTest(word=word), self.assertRaises(SystemExit) as stop:
                self.started([word, "b" * 40000])
            self.assertIn("cannot stand in a file of words", str(stop.exception.code))

    def test_a_compiler_that_knows_no_file_of_words_is_named(self):
        long = ["rattle.exe", "b" * 40000]
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", True), \
                mock.patch.object(cargo_rattle, "_prove_wait", lambda *_: (1, "", "usage: rattle STEP\n")):
            with self.assertRaises(SystemExit) as stop:
                cargo_rattle._prove_exec(long, ".", {}, "proof of `std`")
            self.assertIn("needs a newer compiler package", str(stop.exception.code))
            self.assertEqual(cargo_rattle._prove_exec(long[:1] + ["a"], ".", {}, "x")[0], 1)


class ConstantsOfDependencies(ProveBase):
    """A constant of a type that a crate below describes (`str`, `Option`) needs the codegen interface of
    that crate in every step that runs the crate's constants: the contracts and the theorems, as in the
    Bazel rules with `const_eval = True`. The steps that only check types and logic take none."""

    def interfaces(self, i):
        return [Path(w).name for w in self.exec.words(i, "--codegen-interface")]

    def test_the_theorems_and_the_contracts_get_the_codegen_interfaces_of_the_kit_and_of_the_package(self):
        pkg = self.package(self.work / "p", {
            "app_a": ("lib", ["std"], {}), "app_b": ("lib", ["std", "app_a"], {})})
        self.assertEqual(self.prove(pkg)[0], 0)
        wanted = ["%s.rtc" % n for n in ["core", "std", "alloc", "app_a"]]
        seen = 0
        for i, (command, _) in enumerate(self.exec.calls):
            step = command[1]
            if "app_b" not in command or step not in ("interface", "theorem", "contracts", "typing", "verdict"):
                continue
            if step in ("typing", "verdict"):
                self.assertEqual(self.interfaces(i), [], step)
                continue
            self.assertEqual(self.interfaces(i), wanted, step)
            interfaces = [Path(w).name for w in self.exec.words(i, "--interface")]
            self.assertEqual(interfaces, [n[:-1] + "i" for n in wanted], step)  # one for each --interface
            seen += 1
        self.assertEqual(seen, 4)  # interface, the tests' theorem, contracts, theorem

    def test_a_program_gets_them_in_both_of_its_theorems_and_in_its_bodies(self):
        pkg = self.package(self.work / "p", {"app": ("bin", ["std"], {})})
        self.assertEqual(self.prove(pkg)[0], 0)
        for i, (command, _) in enumerate(self.exec.calls):
            if command[1] in ("bodies", "theorem"):
                self.assertEqual(self.interfaces(i), ["core.rtc", "std.rtc"], command[1])

    def test_the_files_are_those_of_the_kit_whose_hashes_were_checked(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        self.assertEqual(self.prove(pkg)[0], 0)
        for path in self.exec.words(1, "--codegen-interface"):
            self.assertTrue(Path(path).is_relative_to(self.kit / "prebuilt" / "library"), path)

    def test_a_kit_without_the_codegen_interface_of_a_crate_is_refused(self):
        (self.kit / "prebuilt/library/core/core.rtc").unlink()
        got, out, err = self.prove(self.package(self.work / "p", {"sift": ("lib", ["std"], {})}))
        self.assertNotEqual(got, 0)
        self.assertNotIn("Proved", err)


class LibraryAndProgram(ProveBase):
    """A crate with src/lib.rt and src/main.rt, as in Cargo: the library is the crate, and the program is
    the crate `NAME_main` above it. The specs and proofs of the folder are the library's."""

    def both(self, files=None, extra=None):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], files or {
            "specs/Lib.antt": "-- the spec\n", "proofs/Lib.antt": "-- the proof\n"})})
        write(pkg / "crates/sift/src/main.rt", "fn main() {}\n")
        return pkg

    def test_both_are_proved_the_library_first(self):
        pkg = self.both()
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertIn("Proved `sift`, `sift_main`", err)
        self.assertRegex(err, r"Proved `sift`, `sift_main` .* for x86_64-linux")
        names = [Path(c[c.index("--output") + 1]).name for c, _ in self.exec.calls if c[1] == "interface"]
        self.assertEqual(names, ["sift.rti", "sift_main.rti"])
        self.assertTrue((pkg / "target/prove/bin/sift").is_file())

    def test_the_program_names_the_library_and_has_none_of_its_specs_and_proofs(self):
        pkg = self.both()
        self.assertEqual(self.prove(pkg)[0], 0)
        program = [i for i, (c, _) in enumerate(self.exec.calls) if "sift_main" in c and c[1] == "theorem"]
        self.assertTrue(program)
        for i in program:
            self.assertIn("sift.rtc", [Path(w).name for w in self.exec.words(i, "--codegen-interface")])
            self.assertEqual(self.exec.words(i, "--spec"), [])
            # only the default tactic: no file of the library's proofs/
            self.assertEqual([w.split("=")[0] for w in self.exec.words(i, "--antt")], ["Lib.antt"])
            file = [w for w in self.exec.words(i, "--antt")][0].partition("=")[2]
            self.assertEqual((self.work / "p" / file).read_text().strip() if not Path(file).is_absolute()
                             else Path(file).read_text().strip(), cargo_rattle._CORE_TACTIC)
        # the library keeps its own
        lib = [i for i, (c, _) in enumerate(self.exec.calls) if c[1] == "theorem" and "sift" in c and "sift_main" not in c]
        self.assertTrue(any(self.exec.words(i, "--spec") for i in lib))

    def test_the_program_does_not_need_the_library_to_name_its_folder_twice(self):
        # the verdict of the program reads the library's theorem and the program's own
        self.assertEqual(self.prove(self.both())[0], 0)
        verdict = [c for c, _ in self.exec.calls if c[1] == "verdict"][0]
        self.assertEqual([Path(w).name for w in verdict if w.endswith(".theorem") or w.endswith(".typing")][-2:],
                         ["sift.typing", "sift_main.theorem"])

    def test_a_program_that_fails_says_what_to_do_and_a_library_that_fails_does_not(self):
        pkg = self.both()
        real = self.exec.__call__

        def fail_program(command, cwd, env, what):
            if command[1] == "theorem" and "sift_main" in command:
                return 1, "", "error: `specs.in_array` has no name here\n"
            return real(command, cwd, env, what)
        with mock.patch.object(cargo_rattle, "_prove_exec", fail_program):
            got, out, err = self.prove(pkg)
        self.assertEqual(got, 101)
        self.assertIn("`sift_main` is the program of the package's library `sift`", err)
        self.assertIn("give the program a crate of its own in Rattle.json", err)
        self.assertNotIn("Proved", err)
        self.exec.fail_on = "contracts"
        got, out, err = self.prove(self.both())
        self.assertEqual(got, 101)
        self.assertNotIn("is the program of the package's library", err)

    def test_the_programs_copy_has_the_default_tactic_and_what_it_read_is_watched(self):
        # (found when a merge put the lines of `snapshot` in the wrong place: nothing failed but the file)
        pkg = self.both()
        self.assertEqual(self.prove(pkg)[0], 0)
        copy = pkg / "target/prove/in/sift_main"
        self.assertEqual((copy / "proofs/Lib.antt").read_text().strip(), cargo_rattle._CORE_TACTIC)
        self.assertEqual(sorted(p.relative_to(copy).as_posix() for p in copy.rglob("*") if p.is_file()),
                         ["proofs/Lib.antt", "src/lib.rt", "src/main.rt"])
        # the library's copy has its own proofs, and not the generated line
        self.assertEqual((pkg / "target/prove/in/sift/proofs/Lib.antt").read_text(), "-- the proof\n")

    def test_a_change_of_main_while_the_proof_runs_is_refused(self):
        pkg = self.both()
        main = pkg / "crates/sift/src/main.rt"
        self.exec.after = lambda number: main.write_text("fn main() { let _x = 1; }\n") if number == 1 else None
        got, out, err = self.prove(pkg)
        self.assertNotEqual(got, 0)
        self.assertIn("changed while the proof ran", err)
        self.assertNotIn("Proved", err)

    def test_a_crate_that_is_already_called_like_the_program_is_refused(self):
        pkg = self.both()
        data = json.loads((pkg / "Rattle.json").read_text())
        data["crates"]["sift_main"] = {"path": "crates/sift_main", "deps": ["std"]}
        write(pkg / "crates/sift_main/src/lib.rt", "pub fn f() {}\n")
        (pkg / "Rattle.json").write_text(json.dumps(data))
        got, out, err = self.prove(pkg)
        self.assertEqual(got, 1)
        self.assertIn("the crate `sift_main`, and a crate of that name exists", err)

    def test_the_settings_of_the_entry_belong_to_the_library_and_the_program_takes_only_the_time_ones(self):
        pkg = self.both()
        data = json.loads((pkg / "Rattle.json").read_text())
        data["crates"]["sift"].update(large=True, threads=2, sliced=True)
        (pkg / "Rattle.json").write_text(json.dumps(data))
        self.prove_refused = Refusals.prove_refused.__get__(self)
        got, out, err = self.prove(pkg)
        self.assertEqual(got, 1)  # `sliced` is refused for the library, and is not handed to the program
        self.assertIn("sets `sliced`", err)
        self.assertIn("`sift`", err.split("sets `sliced`")[0][-40:])


class TestDepsOfYourOwn(ProveBase):
    """The theorem of your crate's tests has the crates of its `test_deps`, as Bazel's NAME.tests; nothing else does."""

    def project(self, kind="lib", helper_settings=None):
        pkg = self.package(self.work / "own", {"helper": ("lib", ["std"], {}), "app": (kind, ["std"], {})})
        data = json.loads((pkg / "Rattle.json").read_text())
        data["crates"]["app"]["test_deps"] = ["helper"]
        data["crates"]["helper"].update(helper_settings or {})
        write(pkg / "Rattle.json", json.dumps(data))
        return pkg

    def steps(self, step, crate, tests):
        return [" ".join(map(str, c)) for c, _ in self.exec.calls if c[1] == step
                and c[c.index("--crate-name") + 1] == crate and ("--tests" in c) == tests]

    def test_the_theorem_of_the_tests_has_them_and_the_crate_does_not(self):
        for kind in ("lib", "bin"):
            with self.subTest(kind):
                self.exec.calls.clear()
                status, out, err = self.prove(self.project(kind))
                self.assertEqual(status, 0, err)
                self.assertIn("helper.rti", self.steps("theorem", "app", True)[0])
                self.assertIn("helper.contracts", self.steps("theorem", "app", True)[0])
                for words in self.steps("theorem", "app", False) + self.steps("interface", "app", False):
                    self.assertNotIn("helper.", words)
                self.assertTrue(self.steps("theorem", "helper", False))  # proved, and before the tests that see it
                for words in [" ".join(map(str, c)) for c, _ in self.exec.calls if c[1] == "verdict"]:
                    self.assertNotIn("helper", words)

    def test_the_record_has_them_so_that_status_notices_an_edit(self):
        pkg = self.project()
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        record = json.loads((pkg / "target/prove/record.json").read_text(encoding="utf-8"))
        self.assertIn("helper", record["libraries"]["app"]["crates"])

    def test_an_axiom_of_such_a_crate_has_to_be_named_by_yours(self):
        status, out, err = self.prove(self.project(helper_settings={"axioms": ["Prim.Axiom.lem"]}))
        self.assertEqual(status, 1, out + err)
        self.assertIn("Prim.Axiom.lem", err)
        self.assertEqual(self.exec.calls, [])


class TestsOfOtherPackages(ProveBase):
    """A `#[test]` of a dependency is proved only if `-p` names its package, and a skipped one is said."""

    def two(self, dependency="#[test]\nfn t() { assert!(false); }\n"):
        self.package(self.work / "dep", {"dep": ("lib", ["std"], {"src/lib.rt": dependency})}, name="dep")
        pkg = self.package(self.work / "p", {"app": ("lib", ["std", "dep"], {})})
        data = json.loads((pkg / "Rattle.json").read_text())
        data["packages"] = {"dep": {"version": "0.1.0", "path": "../dep"}}
        write(pkg / "Rattle.json", json.dumps(data))
        return pkg

    def with_test_deps(self):
        """`two`, where the crate of the dependency has `test_deps` for its test."""
        pkg = self.two()
        dep = self.work / "dep"
        write(dep / "crates/helper/src/lib.rt", "fn g() {}\n")
        data = json.loads((dep / "Rattle.json").read_text())
        data["crates"]["helper"] = {"path": "crates/helper", "deps": ["std"]}
        data["crates"]["dep"]["test_deps"] = ["helper"]
        write(dep / "Rattle.json", json.dumps(data))
        return pkg

    def test_its_test_deps_are_not_proved_as_its_tests_are_left_out(self):
        status, out, err = self.prove(self.with_test_deps())
        self.assertEqual(status, 0, err)
        self.assertEqual(self.proved_tests(), ["app"])
        self.assertIn("the tests of the package `dep` were not proved", err)
        self.assertNotIn("helper", [c[c.index("--crate-name") + 1] for c, _ in self.exec.calls])

    def test_named_with_p_its_test_deps_are_proved_and_its_tests_see_them(self):
        status, out, err = self.prove(self.with_test_deps(), "-p", "dep")
        self.assertEqual(status, 0, err)
        self.assertIn("dep", self.proved_tests())
        theorem = next(c for c, _ in self.exec.calls if c[1] == "theorem" and "--tests" in c
                       and c[c.index("--crate-name") + 1] == "dep")
        self.assertIn("helper.rti", " ".join(map(str, theorem)))

    def test_a_foreign_function_of_a_crate_that_is_not_in_the_proof_is_not_said_to_be_assumed(self):
        pkg = self.with_test_deps()
        write(self.work / "dep" / "crates/helper/src/lib.rt", 'extern "C" {\n    fn getpid() -> i32;\n}\n')
        status, out, err = self.prove(pkg)  # the tests of `dep` are left out, so `helper` is in no proof
        self.assertEqual(status, 0, err)
        self.assertNotIn("getpid", err)
        status, out, err = self.prove(pkg, "-p", "dep")
        self.assertEqual(status, 0, err)
        self.assertEqual(err.count("1 foreign function (helper::getpid) is taken on trust"), 1, err)

    def proved_tests(self):
        return sorted(c[c.index("--crate-name") + 1] for c, _ in self.exec.calls if "--tests" in c)

    def test_they_are_left_out_and_said(self):
        status, out, err = self.prove(self.two())
        self.assertEqual(status, 0, err)
        self.assertEqual(self.proved_tests(), ["app"])
        self.assertIn("the tests of the package `dep` were not proved (1 `#[test]` function)", err)
        self.assertIn("cargo rattle prove -p dep", err)
        # the rest of the dependency is proved as before
        self.assertIn("dep", [c[c.index("--crate-name") + 1] for c, _ in self.exec.calls if c[1] == "theorem"])

    def test_the_json_line_names_them(self):
        status, out, err = self.prove(self.two(), "--message-format", "json")
        self.assertEqual(status, 0, err)
        self.assertEqual(json.loads(out.splitlines()[-1])["tests_not_proved"], [{"package": "dep", "tests": 1}])

    def test_a_macro_call_is_said_without_a_count(self):
        status, out, err = self.prove(self.two("tests_of!(u8);\n"))
        self.assertEqual(status, 0, err)
        self.assertIn("the tests of the package `dep` were not proved (there may be some that a macro makes)", err)

    def test_a_test_under_another_spelling_is_said_too(self):
        status, out, err = self.prove(self.two("#[cfg_attr(test, test)]\nfn t() {}\n"
                                               "#[::core::prelude::v1::test]\nfn u() {}\n"
                                               "#[cfg_attr(test, allow(dead_code))]\nfn plain() {}\n"
                                               "#[cfg(test)]\nfn helper() {}\n"))
        self.assertEqual(status, 0, err)
        self.assertIn("the tests of the package `dep` were not proved (2 `#[test]` functions)", err)

    def test_a_named_package_has_its_tests_proved(self):
        status, out, err = self.prove(self.two(), "-p", "dep")
        self.assertEqual(status, 0, err)
        self.assertEqual(self.proved_tests(), ["app", "dep"])
        self.assertNotIn("were not proved", err)

    def test_a_name_that_is_not_in_the_proof_is_refused(self):
        status, out, err = self.prove(self.two(), "-p", "nope")
        self.assertEqual(status, 1, err)
        self.assertIn('no package "nope" in this proof; its packages are: app, dep', err)
        self.assertEqual(self.exec.calls, [])
        self.assertNotIn("Proved", err)


class TheWaitingLine(ProveBase):
    """A step that takes long says so on a terminal, and nowhere else."""

    def slow(self, *extra, terminal=True):
        """`prove`, where a step for which a line is to come ends only once the line stands there (at the latest after
        10 s): (stdout, stderr, the names of the threads that were started). No step waits for the clock."""
        real, start, started = self.exec, threading.Thread.start, []

        def step(*words):
            stream, end = cargo_rattle._unfiltered(sys.stderr), time.monotonic() + 10
            while (any(thread.name == "waiting-line" for thread in threading.enumerate()) and time.monotonic() < end
                   and not stream.getvalue().rsplit("\r", 1)[-1].lstrip().startswith("Waiting")):
                time.sleep(0.005)
            return real(*words)

        def begun(thread):
            started.append(thread.name)
            start(thread)
        with mock.patch.object(cargo_rattle, "_prove_exec", step), mock.patch.object(cargo_rattle, "_WAIT_AFTER", 0.02), \
                mock.patch.object(cargo_rattle, "_WAIT_EVERY", 0.02), mock.patch.object(threading.Thread, "start", begun), \
                mock.patch.object(cargo_rattle, "_terminal", lambda stream: terminal), \
                mock.patch.dict(os.environ, {"COLUMNS": "200"}):  # a narrow terminal cuts the line short
            pkg = self.package(self.work / "p", {"app": ("bin", ["std"], {})})
            status, out, err = self.prove(pkg, *extra)
        self.assertEqual(status, 0, err)
        return out, err, started

    def test_a_long_step_is_named_and_its_line_taken_away(self):
        _, err, started = self.slow()
        self.assertIn("waiting-line", started)
        self.assertRegex(err, r"\r     Waiting \d+ s for the verdict of `app`")
        self.assertRegex(err, r"\r +\r +Proved `app`")

    def test_two_steps_at_once_are_both_named(self):
        self.beside(True)
        _, err, _ = self.slow()
        self.assertIn("s for the proof of `app` with its tests and the proof of `app`", err)

    def test_nothing_where_no_one_waits_at_a_terminal(self):
        for extra, terminal in (((), False), (("-q",), True), (("--message-format", "json"), True), (("--verbose",), True)):
            with self.subTest(extra=extra, terminal=terminal):
                out, err, started = self.slow(*extra, terminal=terminal)
                self.assertNotIn("waiting-line", started)
                self.assertNotIn("Waiting", out + err)


class SmallMachine(ProveBase):
    """A step that the system ends for lack of memory, or that meets a full disk, says so, and what to do."""

    def failed(self, status, said):
        def step(command, cwd, env, what):
            if command[1] == "theorem":
                return status, "", said
            return self.exec(command, cwd, env, what)
        with mock.patch.object(cargo_rattle, "_prove_exec", step):
            code, _, err = self.prove(self.package(self.work / "p", {"app": ("bin", ["std"], {})}))
        self.assertNotIn("Proved `app`", err)
        return code, err

    def test_a_step_that_was_killed_says_how_much_memory_a_proof_needs(self):
        for status in (-9, 137):
            with self.subTest(status=status):
                code, err = self.failed(status, "")
                self.assertEqual(code, 102)
                self.assertIn("lack of memory", err)
                self.assertIn("about 1.2 GiB of free memory", err)

    def test_any_other_end_says_nothing_of_memory(self):
        for status in (1, -11):
            with self.subTest(status=status):
                _, err = self.failed(status, "error: `small` has goals that its tactic doesn't prove\n")
                self.assertNotIn("GiB", err)

    def test_a_full_disk_says_what_to_do(self):
        code = 112 if cargo_rattle.IS_WINDOWS else 28
        _, err = self.failed(1, "error: can't write x: No space left on device (os error %d)\n" % code)
        self.assertIn("free some space, then run the command again", err)

    def test_another_error_of_the_system_says_nothing_of_the_disk(self):
        _, err = self.failed(1, "error: can't write x: Permission denied (os error 13)\n")
        self.assertIn("Permission denied", err)
        self.assertNotIn("free some space", err)


class Refusals(ProveBase):
    def prove_refused(self, pkg, text, status=1):
        got, out, err = self.prove(pkg)
        self.assertEqual(got, status, err)
        self.assertIn(text, err)
        self.assertNotIn("Proved", err)
        return err

    def lib(self, **settings):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        if settings:
            data = json.loads((pkg / "Rattle.json").read_text())
            data["crates"]["sift"].update(settings)
            (pkg / "Rattle.json").write_text(json.dumps(data))
        return pkg

    def test_a_compiler_package_with_no_kit_cannot_prove(self):
        (self.kit / "KIT.json").unlink()
        self.prove_refused(self.lib(), "no proof kit")
        self.assertEqual(self.exec.calls, [])

    def test_the_message_for_a_missing_kit_names_the_package_that_brings_it(self):
        (self.kit / "KIT.json").unlink()
        text = self.prove_refused(self.lib(), "no proof kit")
        for words in ("`rattle-x86_64-linux.tar.xz`", "of a release", "`prove/`", "use the `cargo-rattle` and the `rattle` of that package"):
            self.assertIn(words, text)

    def test_a_file_that_differs_from_the_kit_is_refused(self):
        (self.kit / "prebuilt/library/core/core.contracts").write_bytes(b"changed")
        self.prove_refused(self.lib(), "core.contracts has another size")
        self.assertEqual(self.exec.calls, [])

    def test_a_file_with_the_same_size_and_other_bytes_is_refused(self):
        file = self.kit / "prebuilt/library/std/std.theorem"
        size = file.stat().st_size
        file.write_bytes(b"x" * size)
        self.prove_refused(self.lib(), "std.theorem differs from the proof kit's hash")
        self.assertEqual(self.exec.calls, [])

    def test_a_missing_file_is_refused(self):
        (self.kit / "prebuilt/library/heap/heap.typing").unlink()
        self.prove_refused(self.lib(), "heap.typing is missing")

    def test_a_file_that_the_kit_does_not_list_is_refused(self):
        write(self.kit / "source/antt/lib/src/Extra.antt", "-- planted\n")
        self.prove_refused(self.lib(), "does not list")

    def test_a_compiler_of_the_same_size_and_time_but_other_bytes_is_refused(self):
        exe = self.compiler / cargo_rattle.compiler_names()[0]
        was = exe.stat()
        text = exe.read_bytes()
        exe.write_bytes(bytes(reversed(text)) if text != bytes(reversed(text)) else b"x" * len(text))
        os.utime(exe, ns=(was.st_atime_ns, was.st_mtime_ns))
        self.assertEqual((exe.stat().st_size, exe.stat().st_mtime_ns), (was.st_size, was.st_mtime_ns))
        self.prove_refused(self.lib(), "for another compiler")

    def test_the_command_for_a_crlf_antt_file_turns_the_users_file_and_prove_goes_on(self):
        pkg = self.package(self.work / "it's a p", {"sift": ("lib", ["std"], {})})
        proof = pkg / "crates" / "sift" / "proofs" / "Lib.antt"
        write(proof, "-- the proof\n")
        proof.write_bytes(b"-- the proof\r\n")

        def compiler(number):  # it reads the copy, as the real one does, and names it as the real one does
            copy = self.exec.calls[-1][1] / "target/prove/in/sift/proofs/Lib.antt"
            self.exec.fail_at = number if b"\r" in copy.read_bytes() else None
            self.exec.fail_text = ("error: carriage return (U+000D): use LF line endings\n"
                                   " --> target/prove/in/sift/proofs/Lib.antt:1:13\n")

        self.exec.after = compiler
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 101, err)
        self.assertIn("help: AnTT reads a .antt file only with LF line ends", err)
        commands = [line.strip() for line in err.splitlines() if ' -c "import pathlib' in line]
        self.assertEqual(len(commands), 1, err)
        self.assertNotIn("target/prove", commands[0])
        # as it is printed, in a shell, from a folder that is not the package's; only the name of Python is ours
        command = '"%s" %s' % (sys.executable, commands[0].split(" ", 1)[1])
        subprocess.run(command, shell=True, cwd=self.work, check=True)
        self.assertEqual(proof.read_bytes(), b"-- the proof\n")
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)

    def test_a_kit_of_another_compiler_is_refused(self):
        (self.compiler / cargo_rattle.compiler_names()[0]).write_bytes(b"another compiler")
        self.prove_refused(self.lib(), "for another compiler")

    def test_a_failing_step_stops_the_proof_and_says_nothing_of_proved(self):
        self.exec.fail_on = "contracts"
        err = self.prove_refused(self.lib(), "nothing is proved", status=101)
        self.assertIn("has goals that its tactic doesn't prove", err)
        self.assertEqual(self.exec.steps(), ["interface", "theorem", "contracts"])

    def test_a_step_that_crashes_is_no_refusal_and_has_a_status_of_its_own(self):
        for status, word, code in ((-11, "crashed", 102), (132, "crashed", 102), (137, "crashed", 102),
                                   (3, "limits", 3), (4, "changed while it ran", 4)):
            self.exec.fail_status = status
            self.exec.fail_on = "contracts"
            err = self.prove_refused(self.lib(), word, status=code)
            self.assertNotIn("the contracts of `sift` failed", err)
            self.assertNotIn("Proved", err)

    def test_a_limit_that_the_compiler_only_words_has_the_status_of_a_limit(self):
        steps = ("error: in its elaboration: stopped at the step limit (1 steps a task, where the default is "
                 "50000000)\n --> src/lib.rt:4:1\n\nfound 1 error\n")
        rests = ("error: module `A`: rests on module `B`, which could not be checked, because a limit was met\n"
                 " --> proofs/Lib.antt:2:10\n\nfound 1 error\n")
        self.exec.fail_on = "contracts"
        for text in (steps, rests):
            self.exec.fail_text = text
            err = self.prove_refused(self.lib(), "limits", status=3)
            self.assertIn("`--step-limit` a larger number", err)
            self.assertNotIn("change the code", err)
        self.exec.fail_text = "error: `small` has goals that its tactic doesn't prove\n\n" + steps
        self.prove_refused(self.lib(), "nothing is proved", status=101)

    def test_the_theorem_of_the_tests_counts(self):
        self.exec.fail_at = 2
        self.prove_refused(self.lib(), "proof of `sift` with its tests failed", status=101)

    def test_a_step_with_status_0_and_no_output_is_not_a_yes(self):
        self.exec.silent_on = "typing"
        self.prove_refused(self.lib(), "made no sift.typing", status=101)

    def test_a_setting_that_prove_does_not_know_is_refused_before_any_step(self):
        for key, value in (("unproved", ["m"]), ("sliced", True),
                           ("unproved_tests", [])):
            with self.subTest(key):
                self.exec.calls.clear()
                self.prove_refused(self.lib(**{key: value}), "does not support yet")
                self.assertEqual(self.exec.calls, [])

    def test_const_eval_is_taken_as_a_boolean_and_nothing_else(self):
        for value in (True, False):
            with self.subTest(value):
                self.assertEqual(self.prove(self.lib(const_eval=value))[0], 0)
        for value in ("yes", 1, None):
            with self.subTest(value):
                self.prove_refused(self.lib(const_eval=value), "has to be a boolean")

    def test_a_constant_that_nothing_describes_says_what_to_do_in_the_words_of_cargo_rattle(self):
        self.exec.fail_on = "theorem"
        self.exec.say_on = None
        text = ("error: the codegen interfaces don't describe `core::str::RefStr`, so one is out of date, "
                "or a constant needs it and the crate's rule lacks `const_eval = True`\n")
        real = self.exec.__call__

        def say(command, cwd, env, what):
            if command[1] == "theorem":
                return 1, "", text
            return real(command, cwd, env, what)
        with mock.patch.object(cargo_rattle, "_prove_exec", say):
            err = self.prove_refused(self.lib(), "nothing is proved", status=101)
        self.assertIn("`core::str::RefStr` is in none of them", err)
        self.assertIn("`deps` of this crate in Rattle.json", err)

    def test_settings_that_change_only_time_are_allowed(self):
        self.assertEqual(self.prove(self.lib(large=True, threads=4, proof_megabytes=9000))[0], 0)

    def test_a_crate_that_needs_a_library_crate_the_kit_lacks_is_refused(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std", "arena"], {})})
        # `arena` is neither a crate of the package nor of the kit
        got, out, err = self.prove(pkg)
        self.assertNotEqual(got, 0)
        self.assertNotIn("Proved", err)

    def test_a_link_in_a_crate_is_refused(self):
        pkg = self.lib()
        link = pkg / "crates/sift/proofs"
        link.mkdir(parents=True)
        try:
            os.symlink(pkg / "Rattle.json", link / "Lib.antt")
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest("no symbolic links here")
        self.prove_refused(pkg, "symbolic link")

    def test_a_file_that_is_not_antt_in_proofs_is_left_out_and_said(self):
        # it was refused (`may have only .antt files`) until 28 Dec; test_prove_strays.py has the rest
        pkg = self.lib()
        write(pkg / "crates/sift/proofs/notes.txt", "x")
        got, out, err = self.prove(pkg)
        self.assertEqual(got, 0, err)
        self.assertIn('"crates/sift/proofs/notes.txt"', err)
        self.assertIn("nothing in it is checked", err)

    def test_a_source_that_is_no_proof_in_proofs_is_refused(self):
        pkg = self.lib()
        write(pkg / "crates/sift/proofs/helper.rt", "x")
        self.prove_refused(pkg, "may have only .antt files")

    def test_a_crate_that_is_not_built_for_the_target_is_not_proved(self):
        heads = ('#![targets("x86_64-windows")]', '#![targets("aarch64-macos", "x86_64-windows")]', "#![cfg(windows)]",
                 '#![cfg(target_os = "windows")]', '#![cfg(target_os = "macos")]', '#![cfg(target_family = "windows")]',
                 '#![cfg(not(unix))]', '#![cfg(not(target_os = "linux"))]', '#![cfg(all(windows, feature = "x"))]',
                 '#![cfg(all(feature = "a,b", all(unix, target_os = "macos")))]')
        for head in heads:
            for windows in (False, True):
                with self.subTest(head=head, windows=windows):
                    root = self.package(self.work / "p", {"app": ("bin", ["std"], {})})
                    main = root / "crates" / "app" / "src" / "main.rt"
                    main.write_text(head + "\n" + main.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
                    with mock.patch.object(cargo_rattle, "IS_WINDOWS", windows):
                        got, out, err = self.run_in(root, "prove", "--compiler", str(self.compiler))
                    self.assertNotEqual(got, 0)
                    if not windows:
                        self.assertIn("is not built for x86_64-linux", err)
                    self.assertNotIn("Proved", err)
        root = self.package(self.work / "p", {"app": ("bin", ["std"], {})})
        (root / "crates" / "app" / "src" / "main.rt").write_text(
            '// #![targets("x86_64-windows")]\n#![targets("x86_64-linux", "x86_64-windows")]\n'
            '#![cfg(target_os = "linux")]\n#![cfg(all(unix, not(windows)))]\nmod w {\n    #![cfg(windows)]\n}\nfn main() {}\n', encoding="utf-8", newline="\n")
        got, out, err = self.run_in(root, "prove", "--compiler", str(self.compiler))
        self.assertEqual(got, 0, err)

    def test_a_crate_that_a_feature_leaves_out_is_not_proved_and_the_feature_is_named(self):
        root = self.package(self.work / "p", {"app": ("lib", ["std"], {})})
        data = json.loads((root / "Rattle.json").read_text())
        data["features"] = {"x": []}
        write(root / "Rattle.json", json.dumps(data))
        lib = root / "crates" / "app" / "src" / "lib.rt"
        lib.write_text('//! c\n#![cfg(all(unix, /* , */ feature = "x"))]\n' + lib.read_text(encoding="utf-8"),
                       encoding="utf-8", newline="\n")
        got, out, err = self.run_in(root, "prove", "--compiler", str(self.compiler))
        self.assertNotEqual(got, 0)
        self.assertIn("is not built for x86_64-linux", err)
        self.assertIn("`--features x` builds it", err)
        self.assertNotIn("Proved", err)
        got, out, err = self.run_in(root, "prove", "--features", "x", "--compiler", str(self.compiler))
        self.assertEqual(got, 0, err)

    def test_a_crate_of_which_it_cannot_be_told_whether_it_is_built_is_not_proved(self):
        root = self.package(self.work / "p", {"app": ("lib", ["std"], {})})
        lib = root / "crates" / "app" / "src" / "lib.rt"
        lib.write_text('#![cfg(version("1.0"))]\n' + lib.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")
        got, out, err = self.run_in(root, "prove", "--compiler", str(self.compiler))
        self.assertNotEqual(got, 0)
        self.assertIn("nothing of the crate was looked at", err)
        self.assertNotIn("Proved", err)

    def test_a_dependency_that_is_not_built_for_the_target_is_left_out_of_what_is_proved(self):
        for head in ("#![cfg(windows)]", '#![targets("x86_64-windows")]'):
            with self.subTest(head=head):
                self.package(self.work / "dep", {"dep": ("lib", ["std"], {"src/lib.rt": head + "\n"})}, name="dep")
                pkg = self.package(self.work / "p", {"app": ("lib", ["std", "dep"], {})})
                data = json.loads((pkg / "Rattle.json").read_text())
                data["packages"] = {"dep": {"version": "0.1.0", "path": "../dep"}}
                write(pkg / "Rattle.json", json.dumps(data))
                got, out, err = self.run_in(pkg, "prove", "--compiler", str(self.compiler))
                self.assertEqual(got, 0, err)
                said = [line for line in err.splitlines() if line.strip().startswith("Proved")]
                self.assertEqual(len(said), 1, err)
                self.assertIn("`app`", said[0])
                self.assertNotIn("`dep`", said[0])
                self.assertIn("note: nothing of `dep` is built for x86_64-linux", err)

    def test_check_kit_alone_says_only_that_the_files_are_whole(self):
        got, out, err = self.run_in(self.work, "prove", "--check-kit", "--compiler", str(self.compiler))
        self.assertEqual(got, 0, err)
        self.assertIn("Checked", err)
        self.assertNotIn("Proved", err)


class CfgAtTheRoot(unittest.TestCase):
    """The `cfg` of a root file that keeps its crate off the target of the proof."""

    def test_it_is_off_only_where_the_compiler_leaves_the_crate_out(self):
        off = ('windows', 'windows,', 'not(unix)', 'any(windows, target_os = "macos")', 'target_arch = "aarch64"',
               'target_env = "msvc"', 'all(windows, feature = "x")', 'all(unix, target_arch = "aarch64")',
               'not(any(target_os = "linux", windows))', 'not(target_arch = "x86_64")', 'fuzzing', 'miri', 'false',
               'any()', 'not(debug_assertions)', 'overflow_checks', 'target_feature = "sse2"', 'feature = "x"',
               'all(unix, feature = "x")', 'any(windows, feature = "x")', 'any(windows, fuzzing)',
               'all(test, not(test))', 'all(test, windows)', 'not(feature = "on")')
        kept = ('unix', 'target_os = "linux"', 'target_arch = "x86_64"', 'target_env = ""', 'any(windows, unix)',
                'not(windows)', 'all(unix, not(windows))', 'test', 'not(test)', 'debug_assertions', 'true', 'all()',
                'not(fuzzing)', 'not(feature = "x")', 'feature = "on"', 'any(feature = "x", feature = "on")',
                'target_vendor = "unknown"')
        unknown = ('target_os = "li\\u{6e}ux"', 'version("1.0")', 'any(windows, feature = r"x")')
        for predicates, want in ((off, "off"), (kept, None), (unknown, "unknown")):
            for predicate in predicates:
                with self.subTest(predicate):
                    words = cargo_rattle._LEXEME.findall("cfg(%s)" % predicate)
                    self.assertEqual(cargo_rattle._attribute_state(words, ["on"]), want)

    def test_a_cfg_that_a_cfg_attr_puts_on_the_crate_counts(self):
        for attribute, want in (("cfg_attr(all(), cfg(windows))", "off"), ("cfg_attr(windows, cfg(windows))", None),
                                ('cfg_attr(docsrs, feature(doc_cfg))', None), ("cfg_attr(test, cfg(windows))", "unknown"),
                                ('cfg_attr(unix, cfg_attr(unix, cfg(feature = "x")))', "off")):
            with self.subTest(attribute):
                self.assertEqual(cargo_rattle._attribute_state(cargo_rattle._LEXEME.findall(attribute), []), want)


class Hardening(ProveBase):
    """What the Bazel rules refuse or isolate, and `prove` has to as well (found by an attack on it)."""

    prove_refused = Refusals.prove_refused
    lib = Refusals.lib

    def two_files(self):
        return self.package(self.work / "p", {"sift": ("lib", ["std"], {
            "specs/Lib.antt": "-- the spec\n", "proofs/Lib.antt": "-- the proof\n"})})

    def read_by_steps(self):
        """The text of every file that a step names, by its path, when that step runs."""
        seen = []

        def look(number):
            command = self.exec.calls[-1][0]
            names = [w.partition("=")[2] for w in command if w.partition("=")[2] and w[:1] != "-"
                     and w.partition("=")[0].endswith(".antt")]
            if command[1] in ("interface", "bodies") or command[-1].endswith(".rt"):
                names.append(command[-1])
            cwd = self.exec.calls[-1][1]
            seen.append([(n, (cwd / n).read_text() if (cwd / n).is_file() else None) for n in names])
        return seen, look

    def test_a_file_that_changes_while_the_steps_run_is_not_what_they_read_and_there_is_no_yes(self):
        pkg = self.two_files()
        crate = pkg / "crates" / "sift"
        seen, look = self.read_by_steps()

        def after(number):
            if number == 1:  # the interface has been made: now someone saves the files
                (crate / "src" / "lib.rt").write_text("fn f() { changed }\n")
                (crate / "proofs" / "Lib.antt").write_text("-- changed\n")
                (crate / "specs" / "Lib.antt").write_text("-- changed\n")
            look(number)
        self.exec.after = after
        status, _, err = self.prove(pkg)
        self.assertNotEqual(status, 0)
        self.assertIn("changed while the proof ran", err)
        self.assertNotIn("Proved", err)
        texts = {text for step in seen for _, text in step}
        self.assertNotIn("-- changed\n", texts)
        self.assertNotIn("fn f() { changed }\n", texts)
        self.assertIn("-- the proof\n", texts)
        # and the steps read copies, not the crate's own files
        for step in seen:
            for name, _ in step:
                self.assertIn("target/prove/in/sift/", name.replace(os.sep, "/"))

    def test_only_what_rattle_library_names_is_copied(self):
        pkg = self.two_files()
        write(pkg / "crates/sift/extra.rt", "fn g() {}\n")
        write(pkg / "crates/sift/notes.antt", "-- x\n")
        write(pkg / "crates/sift/src/data.txt", "text that a `crates.bzl` package would not have\n")
        self.assertEqual(self.prove(pkg)[0], 0)
        copied = {p.relative_to(pkg / "target/prove/in/sift").as_posix()
                  for p in (pkg / "target/prove/in/sift").rglob("*") if p.is_file()}
        self.assertEqual(copied, {"src/lib.rt", "specs/Lib.antt", "proofs/Lib.antt"})

    def test_a_file_for_bazel_is_refused(self):
        for name in ("src/BUILD.bazel", "src/build", "specs/MODULE.bazel", "proofs/x.bzl", "src/sub/WORKSPACE"):
            with self.subTest(name):
                pkg = self.two_files()
                write(pkg / "crates/sift" / name, "x\n")
                self.prove_refused(pkg, "is a file for Bazel")
                self.exec.calls.clear()

    def test_the_specs_and_lemmas_come_in_the_order_of_one_glob(self):
        pkg = self.two_files()
        write(pkg / "crates/sift/lemmas/Z.antt", "-- lemma\n")
        write(pkg / "crates/sift/specs/A.antt", "-- spec\n")
        self.assertEqual(self.prove(pkg)[0], 0)
        names = [w.split("=")[0] for w in self.exec.words(1, "--spec")]
        self.assertEqual(names, ["Lemmas/Z.antt", "A.antt", "Lib.antt"])  # lemmas/ sorts before specs/

    def test_a_folder_that_is_a_link_is_refused(self):
        pkg = self.two_files()
        real = pkg / "crates" / "sift" / "specs_real"
        (pkg / "crates/sift/specs").rename(real)
        try:
            os.symlink(real, pkg / "crates/sift/specs", target_is_directory=True)
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest("no symbolic links here")
        self.prove_refused(pkg, "symbolic link")
        self.assertEqual(self.exec.calls, [])

    def test_a_crate_folder_that_is_a_link_is_refused(self):
        pkg = self.two_files()
        (pkg / "crates/sift").rename(pkg / "real_sift")
        try:
            os.symlink(pkg / "real_sift", pkg / "crates/sift", target_is_directory=True)
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest("no symbolic links here")
        self.prove_refused(pkg, "symbolic link")

    def test_a_crate_with_the_name_of_a_library_crate_is_refused(self):
        for name in LIBRARY:
            with self.subTest(name):
                self.exec.calls.clear()
                pkg = self.package(self.work / ("p_" + name), {name: ("lib", [], {})})
                self.prove_refused(pkg, "has the name of a crate in Rattle's library")
                self.assertEqual(self.exec.calls, [])

    def test_a_crate_with_a_root_in_both_languages_is_refused(self):
        pkg = self.two_files()
        write(pkg / "crates/sift/src/lib.rs", "fn other() {}\n")
        self.prove_refused(pkg, "both src/lib.rt and src/lib.rs")
        self.assertEqual(self.exec.calls, [])

    def test_a_dependency_named_twice_is_refused(self):
        pkg = self.package(self.work / "p", {"a": ("lib", ["std"], {}), "b": ("lib", ["std", "a", "a"], {})})
        self.prove_refused(pkg, "names a crate twice")

    def test_a_setting_of_the_wrong_type_is_refused(self):
        for key, value in (("large", "yes"), ("large", 1), ("threads", "4"), ("threads", 0),
                           ("threads", True), ("proof_megabytes", 1 << 21), ("proof_megabytes", -1)):
            with self.subTest("%s %r" % (key, value)):
                self.exec.calls.clear()
                pkg = self.lib(**{key: value})
                self.prove_refused(pkg, "has to be a")
                self.assertEqual(self.exec.calls, [])

    def test_a_crate_name_with_a_newline_at_its_end_is_refused(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        data = json.loads((pkg / "Rattle.json").read_text())
        data["crates"]["sift\n"] = data["crates"].pop("sift")
        (pkg / "Rattle.json").write_text(json.dumps(data))
        self.prove_refused(pkg, "named with lowercase letters")
        self.assertEqual(self.exec.calls, [])

    def test_a_step_gets_the_environment_of_bazel_and_nothing_of_the_callers(self):
        pkg = self.two_files()
        with mock.patch.dict(os.environ, {"ANTT_CACHE_DIR": "/poisoned", "HOME": "/home/x", "PATH": "/x",
                                          "TMPDIR": "/t", "XDG_CACHE_HOME": "/c", "LANG": "C",
                                          "RATTLE_COMPILER": "/other", "PYTHONPATH": "/p"}):
            self.assertEqual(self.prove(pkg)[0], 0)
        self.assertTrue(self.exec.envs)
        for env in self.exec.envs:
            self.assertEqual(env, {"GLIBC_TUNABLES": cargo_rattle._PROVE_TUNING})

    def test_a_step_that_says_that_it_checks_no_proof_is_no_yes(self):
        pkg = self.two_files()
        self.exec.say_on = ("theorem", "note: this build checks no proof, so nothing in it is proved.\n")
        self.prove_refused(pkg, "said that it checks no proof", status=101)

    def test_a_second_command_in_the_same_target_folder_is_refused(self):
        pkg = self.two_files()
        with mock.patch.object(cargo_rattle, "_lock_now", side_effect=BlockingIOError("held")):
            self.prove_refused(pkg, "another `cargo rattle prove` is running")
        self.assertEqual(self.exec.calls, [])

    def test_the_yes_says_what_it_does_not_say(self):
        pkg = self.two_files()
        status, out, err = self.prove(pkg, "-q")
        self.assertEqual(status, 0, err)
        self.assertIn("Proved", err)  # -q hides the steps, never the yes or its note
        self.assertRegex(err, r"Proved .* for x86_64-linux")
        self.assertIn("not itself verified", err)
        self.assertIn("nothing about whether they say enough", err)
        self.assertIn("proved a library alone", err)

    def test_a_program_has_no_note_about_a_library_alone(self):
        pkg = self.package(self.work / "p", {"app": ("bin", ["std"], {})})
        status, out, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertNotIn("library alone", err)


class LibraryAlone(ProveBase):
    """A program's verdict says nothing of a library that is not below it, so the yes names each such library."""

    def alone(self, crates, *extra):
        pkg = self.package(self.work / "p", crates)
        status, out, err = self.prove(pkg, "--message-format", "json", *extra)
        self.assertEqual(status, 0, err)
        end = json.loads(out.splitlines()[-1])
        self.assertEqual((end["reason"], end["verdict"]), ("prove-finished", "proved"))
        self.assertRegex(err, r"Proved .* for x86_64-linux")
        return end.get("alone"), err

    def test_a_library_beside_a_program_is_named(self):
        crates = {"app": ("bin", ["sift"], {}), "sift": ("lib", ["std"], {}), "grep": ("lib", ["std"], {})}
        alone, err = self.alone(crates, "-q")
        self.assertEqual(alone, ["grep"])
        self.assertIn("uses the library `grep`, which was proved alone", err)  # and not `sift`, which is below it

    def test_two_libraries_beside_a_program_are_both_named(self):
        alone, err = self.alone({"app": ("bin", ["std"], {}), "sift": ("lib", ["std"], {}), "grep": ("lib", ["std"], {})})
        self.assertEqual(alone, ["grep", "sift"])
        self.assertIn("libraries `grep`, `sift`, which were proved alone", err)

    def test_libraries_below_a_program_or_below_a_library_below_it_have_no_note(self):
        for crates in ({"app": ("bin", ["sift", "grep"], {}), "sift": ("lib", ["std"], {}), "grep": ("lib", ["std"], {})},
                       {"app": ("bin", ["top"], {}), "top": ("lib", ["mid"], {}), "mid": ("lib", ["std"], {})},
                       {"app": ("bin", ["sift"], {}), "app2": ("bin", ["sift"], {}), "sift": ("lib", ["std"], {})}):
            with self.subTest(crates=sorted(crates)):
                alone, err = self.alone(crates)
                self.assertIsNone(alone)
                self.assertNotIn("proved alone", err)
                self.work_clean()

    def test_a_library_below_only_a_library_that_is_beside_the_program_is_named_too(self):
        crates = {"app": ("bin", ["std"], {}), "top": ("lib", ["low"], {}), "low": ("lib", ["std"], {})}
        alone, _ = self.alone(crates)
        self.assertEqual(alone, ["low", "top"])

    def test_with_only_libraries_every_one_is_alone(self):
        alone, err = self.alone({"top": ("lib", ["low"], {}), "low": ("lib", ["std"], {})}, "--lib")
        self.assertEqual(alone, ["low", "top"])
        self.assertIn("this proved a library alone", err)

    def work_clean(self):
        shutil.rmtree(self.work / "p")


PACKER = Path(__file__).resolve().parents[1] / "make-prove-kit.py"
KEPT = ("rti", "rtc", "rtb", "contracts", "contracts.below", "contracts.layouts", "contracts.records",
        "theorem", "typing")


def bazel_tree(root, leave_out=None):
    """What Bazel leaves for the packer: an execution root with sources, results, the compiler, and the
    aquery (jsonproto) of one interface step for each crate of the library and two logic steps."""
    root = Path(root)
    bin_dir = root / "bazel-out/k8-fastbuild/bin"
    write(bin_dir / "rattle", "the compiler that Bazel ran")
    fragments, artifacts, sets, actions, targets = {}, {}, {}, [], {}

    def path_id(path):
        parent = None
        for part in path.split("/"):
            key = (parent, part)
            if key not in fragments:
                fragments[key] = len(fragments) + 1
            parent = key
        return fragments[parent]

    def artifact(path):
        if path not in artifacts:
            artifacts[path] = len(artifacts) + 1
        return artifacts[path]

    rattle = "bazel-out/k8-fastbuild/bin/rattle"
    for number, name in enumerate(LIBRARY):
        if name == leave_out:
            continue
        source = "library/%s/src/lib.rt" % name
        write(root / source, "pub fn f() {}\n")
        for ext in KEPT:
            write(bin_dir / "library" / name / ("%s.%s" % (name, ext)), "%s %s" % (name, ext))
        targets[number + 1] = "//library/%s:%s" % (name, name)
        sets[number + 1] = {"id": number + 1, "directArtifactIds": [artifact(rattle), artifact(source)]}
        actions.append({"mnemonic": "RattleInterface", "targetId": number + 1,
                        "arguments": [rattle, "interface", "--crate-name", name],
                        "inputDepSetIds": [number + 1],
                        "outputIds": [artifact("bazel-out/k8-fastbuild/bin/library/%s/%s.rti" % (name, name))]})
    for number, name in enumerate(("checked_logic", "checked_linux_logic")):
        write(bin_dir / "bazel" / name / "libraries", "x")
        write(root / "antt/lib/src/Lib.antt", "-- logic\n")
        targets[100 + number] = "//bazel:" + name
        sets[100 + number] = {"id": 100 + number, "directArtifactIds": [artifact("antt/lib/src/Lib.antt")]}
        actions.append({"mnemonic": "RattleLogic", "targetId": 100 + number,
                        "arguments": ["bash", "-c", "set -e\nexec rattle \"$@\"", "-", "logic", "--logic",
                                      "std=antt/lib/src"],
                        "inputDepSetIds": [100 + number],
                        "outputIds": [artifact("bazel-out/k8-fastbuild/bin/bazel/" + name)]})
    for name in ("logic.hashes", "linux_logic.hashes"):
        write(bin_dir / "bazel" / name, "std x\n")
    # the path fragments, each with its parent
    frag_list = [{"id": i, "label": key[1], **({"parentId": fragments[key[0]]} if key[0] else {})}
                 for key, i in fragments.items()]
    data = {"pathFragments": frag_list,
            "artifacts": [{"id": i, "pathFragmentId": path_id(path)} for path, i in artifacts.items()],
            "depSetOfFiles": list(sets.values()),
            "targets": [{"id": i, "label": label} for i, label in targets.items()],
            "actions": actions}
    # path_id above may have added fragments after frag_list was made: write it again
    data["pathFragments"] = [{"id": i, "label": key[1], **({"parentId": fragments[key[0]]} if key[0] else {})}
                             for key, i in fragments.items()]
    query = root / "aquery.json"
    query.write_text(json.dumps(data))
    later = time.time() + 100  # every result is newer than every source, as after a build
    for base, dirs, names in os.walk(root / "bazel-out"):
        for n in dirs + names:
            os.utime(os.path.join(base, n), (later, later))
    return query


class ChangedAndPutBack(ProveBase):
    """A file in target/prove that holds another text for one step, and its old one again at the end."""

    def run_with(self, change):
        pkg = self.package(self.work / "p", {"app": ("bin", [], {})})
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.exec.calls.clear()

        def after(number):
            if number == 4:  # the theorem of the program
                time.sleep(0.05)  # the file system's clock is coarse, and these steps take no time
                change(pkg / "target" / "prove")

        self.exec.after = after
        status, _, err = self.prove(pkg)
        self.assertEqual(self.exec.steps()[3:], ["theorem", "verdict"])
        self.assertEqual(status, 4, err)
        self.assertIn("something else writes in the same folder", err)
        self.assertNotIn("Proved", err)
        self.assertFalse((pkg / "target" / "prove" / "bin" / "app").exists())

    def test_a_copy_of_a_source(self):
        def change(out):
            copy = out / "in" / "app" / "src" / "main.rt"
            text = copy.read_bytes()
            copy.write_bytes(b"fn g() {}\n")
            copy.write_bytes(text)

        self.run_with(change)

    def test_a_folder_of_the_copies(self):
        def change(out):
            src = out / "in" / "app" / "src"
            os.rename(src, out / "aside")
            os.rename(out / "aside", src)

        self.run_with(change)

    def test_what_an_earlier_step_made(self):
        def change(out):
            made = next((out / "crates").rglob("app.rtb"))
            data = made.read_bytes()
            made.write_bytes(b"other")
            made.write_bytes(data)

        self.run_with(change)

    @unittest.skipIf(os.name == "nt", "Windows keeps a folder's times when it is renamed")
    def test_the_folder_itself(self):
        def change(out):
            os.rename(out, out.parent / "aside")
            os.rename(out.parent / "aside", out)

        self.run_with(change)

    def test_the_folder_of_a_crate_s_output(self):
        def change(out):
            os.rename(out / "crates" / "app", out.parent / "aside")
            os.rename(out.parent / "aside", out / "crates" / "app")

        self.run_with(change)


class Packer(unittest.TestCase):
    """make-prove-kit.py: a kit whose results do not belong to its compiler or its texts is not made."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="prove-kit-")
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name).resolve()
        self.root = self.tmp / "execroot"

    def pack(self, *extra, compiler=None, leave_out=None, before=None, commit="1" * 40):
        query = bazel_tree(self.root, leave_out)
        if before:
            before()
        compiler = compiler or (self.root / "bazel-out/k8-fastbuild/bin/rattle")
        out = self.tmp / ("kit%d" % len(list(self.tmp.glob("kit*"))))
        done = subprocess.run([sys.executable, str(PACKER), "--execroot", str(self.root), "--aquery", str(query),
                               "--compiler", str(compiler), "--out", str(out)]
                              + ([] if commit is None else ["--commit", commit]) + list(extra),
                              capture_output=True, text=True)
        return done, out

    def test_a_kit_of_what_bazel_made_is_packed(self):
        done, out = self.pack()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((out / "KIT.json").is_file())
        data = json.loads((out / "KIT.json").read_text())
        self.assertEqual(data["compiler_sha256"], sha((self.root / "bazel-out/k8-fastbuild/bin/rattle").read_bytes()))

    def test_a_kit_names_the_commit_it_was_made_of(self):
        done, out = self.pack()
        self.assertEqual(json.loads((out / "KIT.json").read_text())["commit"], "1" * 40)
        for commit in (None, "", "main", "1" * 12, "1" * 40 + "-dirty", "1" * 40 + "\n"):
            with self.subTest(commit=commit):
                done, out = self.pack(commit=commit)
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertIn("--commit", done.stderr)
                self.assertFalse(out.exists())

    def test_a_compiler_that_bazel_did_not_run_is_refused(self):
        other = write(self.tmp / "other-rattle", "another compiler")
        done, out = self.pack(compiler=other)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("is not the compiler that Bazel ran", done.stderr)
        self.assertFalse((out / "KIT.json").exists())

    def test_a_result_older_than_its_source_is_refused(self):
        def old():  # the result is from long ago, and the source was edited since
            os.utime(self.root / "bazel-out/k8-fastbuild/bin/library/core/core.rti", (1, 1))
        done, out = self.pack(before=old)
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("is older than a file that its step read", done.stderr)
        self.assertFalse((out / "KIT.json").exists())
        done, out = self.pack("--allow-newer-sources", before=old)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_step_of_a_crate_that_is_not_proved_is_refused(self):
        for word in ("--lossy-casts", "--checks", "--unproved"):
            with self.subTest(word):
                def not_proved():
                    query = self.root / "aquery.json"
                    data = json.loads(query.read_text())
                    data["actions"][0]["arguments"].append(word)
                    query.write_text(json.dumps(data))
                done, out = self.pack(before=not_proved)
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn("holds only the results of proved crates", done.stderr)
                self.assertIn(word, done.stderr)

    def test_a_step_that_step_cache_runs_is_packed_as_the_compiler_s(self):
        def wrapped(command):
            query = self.root / "aquery.json"
            data = json.loads(query.read_text())
            action = data["actions"][0]
            action["arguments"] = ["/bin/bash", "-c", command, ""] + action["arguments"][1:]
            query.write_text(json.dumps(data))
        command = 'exec bash bazel/step_cache.sh bazel-out/k8-fastbuild/bin/rattle "$@"'
        done, out = self.pack(before=lambda: wrapped(command))
        self.assertEqual(done.returncode, 0, done.stderr)
        recipe = json.loads((out / "recipe.json").read_text())
        self.assertEqual({s["args"][0] for s in recipe}, {"interface", "logic"})
        for other in ('exec bash other.sh bazel-out/k8-fastbuild/bin/rattle "$@"', command + " --unproved"):
            with self.subTest(command=other):
                done, out = self.pack(before=lambda: wrapped(other))
                self.assertEqual(done.returncode, 1, done.stdout)
                self.assertIn("does not start with the compiler", done.stderr)

    def test_a_recipe_without_a_crate_of_the_library_is_refused(self):
        done, out = self.pack(leave_out="heap")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("the kit is for", done.stderr)


class Controls(ProveBase):
    """Each plants a fault in `prove` itself, and shows that the test above it would then fail."""

    def test_without_the_hash_check_a_changed_file_would_get_a_yes(self):
        (self.kit / "prebuilt/library/core/core.contracts").write_bytes(b"changed")
        with mock.patch.object(cargo_rattle.Kit, "verify", lambda self, say_to=None, facts=None: None):
            got, out, err = self.run_in(self.work, "prove", "--compiler", str(self.compiler))
        # no package here: the point is that verify() is what stands between the file and the steps
        self.assertTrue(got != 0 or "Proved" not in err)
        pkg = self.package(self.work / "q", {"sift": ("lib", ["std"], {})})
        with mock.patch.object(cargo_rattle.Kit, "verify", lambda self, say_to=None, facts=None: None), \
                mock.patch.object(cargo_rattle.Kit, "still_whole", lambda self: True):
            got, out, err = self.prove(pkg)
        self.assertEqual(got, 0)
        self.assertIn("Proved", err)  # the planted fault is a yes: so the real tests above need the check

    def test_without_the_output_check_a_silent_step_would_get_a_yes(self):
        self.exec.silent_on = "typing"
        pkg = self.package(self.work / "q", {"sift": ("lib", ["std"], {})})
        real = cargo_rattle.Prove.run_step

        def no_check(self, argv, cwd, what, outputs, lint_flags=None):
            return real(self, argv, cwd, what, [], lint_flags=lint_flags)

        with mock.patch.object(cargo_rattle.Prove, "run_step", no_check):
            got, out, err = self.prove(pkg)
        self.assertEqual(got, 0)
        self.assertIn("Proved", err)


class ConstantControls(ProveBase):
    def test_with_the_old_words_the_theorem_of_the_tests_would_have_no_codegen_interface(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        real = cargo_rattle.Prove.interface_words
        with mock.patch.object(cargo_rattle.Prove, "interface_words",
                               lambda self, item, codegen: real(self, item, False)):
            self.assertEqual(self.prove(pkg)[0], 0)
        self.assertEqual(self.exec.words(1, "--codegen-interface"), [])  # the planted fault: the test above fails


class HardeningControls(ProveBase):
    """Each plants the fault that a `Hardening` test is about, and shows that the test would then fail."""

    def test_without_the_copy_a_changed_file_is_what_the_steps_read(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {"proofs/Lib.antt": "-- the proof\n"})})
        crate = pkg / "crates" / "sift"
        read = []

        def after(number):
            if number == 1:
                (crate / "proofs" / "Lib.antt").write_text("-- changed\n")
            command, cwd = self.exec.calls[-1]
            for word in command:
                if word.startswith("Lib.antt="):
                    read.append((cwd / word.partition("=")[2]).read_text())
        self.exec.after = after
        with mock.patch.object(cargo_rattle.Prove, "snapshot", lambda self, crate: crate):
            self.assertEqual(self.prove(pkg)[0], 0)
        self.assertIn("-- changed\n", read)  # the planted fault: the test above would have caught this

    def test_with_the_callers_environment_a_variable_would_reach_the_step(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {})})
        with mock.patch.dict(os.environ, {"ANTT_CACHE_DIR": "/poisoned"}), \
                mock.patch.object(cargo_rattle.Prove, "env", lambda self: dict(os.environ)):
            self.assertEqual(self.prove(pkg)[0], 0)
        self.assertEqual(self.exec.envs[0].get("ANTT_CACHE_DIR"), "/poisoned")


# A compiler that runs as a program: `Exec` writes what a step writes, and the step that MODE names ends with status 1.
FAILING_COMPILER = """#!%(python)s
import os, sys
sys.path.insert(0, %(tests)r)
from test_prove import Exec
status, out, err = Exec()([sys.argv[0]] + sys.argv[1:], os.getcwd(), {}, "step")
sys.stdout.write(out)
sys.stderr.write(err)
mode = open(%(mode)r).read()
again = os.getcwd().endswith("recheck")
if (mode == "recheck" and again) or (mode == "theorem" and not again and sys.argv[1] == "theorem"):
    status = 1
sys.exit(status)
"""

# The command with a stand-in kit, whose recipe is not one that `check_replay` takes: that is not what is tested here.
STARTED_TOOL = """
import sys
sys.path.insert(0, sys.argv[1])
from test_cargo_rattle import cargo_rattle
cargo_rattle._memory_for_recheck = lambda: (1 << 40, None)
cargo_rattle.Kit.check_replay = lambda self: None
sys.argv = ["cargo-rattle"] + sys.argv[2:]
cargo_rattle.main()
"""


@unittest.skipIf(os.name == "nt", "the stand-in compiler is a script with a `#!` line, and Windows has no SIGCHLD")
@unittest.skipIf(cargo_rattle.IS_MAC, "`prove` does not run on a Mac: nothing models macOS")
class AStepThatEndsWithStatusOne(ProveBase):
    """A step that writes its outputs and ends with status 1 is refused, whatever the starting process set for SIGCHLD."""

    def started(self, mode, sigchld, *extra):
        folder = self.package(self.tmp / "app", {"small": ("lib", [], {})})
        exe = Path(self.compiler) / cargo_rattle.compiler_names()[0]
        write(exe, FAILING_COMPILER % {"python": sys.executable, "tests": str(Path(__file__).parent),
                                       "mode": str(Path(self.compiler) / "MODE")})
        exe.chmod(0o755)
        write(Path(self.compiler) / "MODE", mode)
        seal(self.compiler)
        return subprocess.run(
            [sys.executable, "-B", "-c", STARTED_TOOL, str(Path(__file__).parent), "prove", "--compiler",
             str(self.compiler), "--offline", *extra], cwd=folder, capture_output=True, text=True,
            env=dict(os.environ, HOME=str(self.tmp / "home")),
            preexec_fn=lambda: signal.signal(signal.SIGCHLD, sigchld))

    def refused(self, mode, *extra):
        for sigchld in (signal.SIG_DFL, signal.SIG_IGN):
            with self.subTest(sigchld=sigchld.name):
                passed = self.started("none", sigchld, *extra)  # the same run, where no step ends with 1
                self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
                done = self.started(mode, sigchld, *extra)
                said = done.stdout + done.stderr
                self.assertNotEqual(done.returncode, 0, said)
                self.assertIsNone(re.search(r"\bProved\b", said), said)

    def test_a_step_of_the_recheck(self):
        recipe_file = Path(self.compiler) / "prove" / "recipe.json"
        recipe = json.loads(recipe_file.read_text(encoding="utf-8"))
        for step in recipe:  # each step writes a result, as a real one does
            name = step["label"].rpartition(":")[2]
            made = ("bazel-out/k8-fastbuild/bin/library/%s/%s.rti" % (name, name)
                    if step["mnemonic"] == "RattleInterface" else "bazel-out/k8-fastbuild/bin/bazel/" + name)
            step["args"] += ["--output", made]
            step["writes"] = [made]
        write(recipe_file, json.dumps(recipe))
        self.refused("recheck", "--recheck")

    def test_the_theorem_step(self):
        self.refused("theorem", "--no-cache")


@unittest.skipUnless(os.environ.get("RATTLE_COMPILER") and
                     (Path(os.environ.get("RATTLE_COMPILER", ".")) / "prove" / "KIT.json").is_file(),
                     "needs $RATTLE_COMPILER, a compiler package with a prove/ folder")
class Real(unittest.TestCase):
    def test_the_proof_kit_of_the_package_is_whole(self):
        compiler = cargo_rattle._named_compiler(os.environ["RATTLE_COMPILER"], "$RATTLE_COMPILER")
        cargo_rattle.Kit.load(compiler)


REAL = unittest.skipUnless(os.environ.get("RATTLE_COMPILER") and
                           (Path(os.environ.get("RATTLE_COMPILER", ".")) / "prove" / "KIT.json").is_file(),
                           "needs $RATTLE_COMPILER, a compiler package with a prove/ folder")

# A constant of a struct with a `&'static str` and an `Option<&'static str>`, used by a contract.
CONSTANT = '#![targets("x86_64-linux")]\n#![total]\n\npub struct Spec {\n    pub name: &\'static str,\n    pub help: Option<&\'static str>,\n}\n\nconst S: Spec = Spec { name: "sub", help: None };\n\npub fn sub_len() -> usize\n    panics_only_if { ⊥ }\n    ensures { result ≡ 3 }\n{\n    let s: &Spec = &S;\n    s.name.len()\n}\n\n#[cfg(test)]\nmod tests {\n    use super::*;\n\n    #[test]\n    fn it_is_three()\n        panics_only_if { ⊥ }\n    {\n        assert!(sub_len() == 3);\n    }\n}\n'
TACTIC = "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic\n"


@REAL
class PlantedCheats(unittest.TestCase):
    """A refusal need not mean the contract caught a bug. Check the controls with a real kit."""

    def package(self, case):
        fixtures = Path(__file__).parent / "fixtures" / "planted-cheats"
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        for source in (fixtures / "base", fixtures / case):
            shutil.copytree(source, folder, dirs_exist_ok=True, ignore=shutil.ignore_patterns("rattle.toml", "CASE.txt"))
        write(folder / "Rattle.json", json.dumps({"name": "planted_base", "version": "0.1.0", "crates": {
            "planted_base": {"path": ".", "deps": ["std"]}}}))
        return folder

    def check(self, folder, verdict):
        with _cwd(folder):
            got, out, err = run_cargo_rattle("prove", "--compiler", os.environ["RATTLE_COMPILER"],
                                             "--offline", "--no-cache", "--no-unfold", "--message-format", "json")
        self.assertEqual(got, 0 if verdict == "proved" else 101, err)
        rows = [json.loads(line) for line in out.splitlines()]
        self.assertEqual(rows[-1]["reason"], "prove-finished")
        self.assertEqual(rows[-1]["verdict"], verdict, err)
        self.assertEqual(rows[-1]["goals"], 0, out)
        if verdict == "refused":
            error, = [row for row in rows if row.get("severity") == "error"]
            self.assertEqual(error["file"], "proofs/Lib.antt", out)
            return error

    def test_stale_import_hides_a_surviving_mutant(self):
        folder = self.package("11-stale-goal-import-mutant")
        error = self.check(folder, "refused")
        self.assertIn("bounded_add-overflow_add-result-goal", error["message"])
        write(folder / "proofs/Lib.antt", TACTIC)
        self.check(folder, "proved")

    def test_same_refusal_under_opposite_contracts(self):
        strict = self.package("12-same-refusal-contract-forbids")
        loose = self.package("13-same-refusal-contract-allows")
        for name in ("src/lib.rt", "proofs/Lib.antt"):
            self.assertEqual((strict / name).read_bytes(), (loose / name).read_bytes())
        first = self.check(strict, "refused")
        second = self.check(loose, "refused")
        self.assertEqual(first["message"], second["message"])
        proof = (loose / "proofs/Lib.antt").read_text(encoding="utf-8")
        self.assertIn("exit_status-returns-then-is_clean-clause-exits known =", proof.splitlines()[first["line"] - 1])

        # The strict contract needs the code fixed. The loose one needs only another proof.
        src = strict / "src/lib.rt"
        write(src, src.read_text(encoding="utf-8").replace("return 2;", "return 0;"))
        self.check(strict, "proved")
        write(loose / "proofs/Lib.antt", proof.replace("use inl", "use inr").replace(
            "inl (refl, known.if-is_clean.is)", "inr refl"))
        self.check(loose, "proved")


@REAL
class RealConstants(unittest.TestCase):
    """With the real compiler and its proof kit: a constant of a type from the standard library (`str`,
    `Option`) is proved on its value, and a contract that the value does not meet is refused."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.work = Path(self.dir.name)

    def package(self, text, name="mini"):
        folder = self.work / name
        write(folder / "Rattle.json", json.dumps({"name": name, "version": "0.1.0", "crates": {
            name: {"path": ".", "deps": ["std"]}}}))
        write(folder / "src/lib.rt", text)
        write(folder / "proofs/Lib.antt", TACTIC)
        return folder

    def prove(self, folder):
        with _cwd(folder):
            return run_cargo_rattle("prove", "--compiler", os.environ["RATTLE_COMPILER"])

    def test_a_constant_with_a_str_and_an_option_is_proved_on_its_value(self):
        got, out, err = self.prove(self.package(CONSTANT))
        self.assertEqual(got, 0, err)
        self.assertIn("Proved `mini`", err)

    def test_a_contract_that_the_value_does_not_meet_is_refused(self):
        got, out, err = self.prove(self.package(CONSTANT.replace("== 3", "== 4").replace("result \u2261 3", "result \u2261 4")))
        self.assertNotEqual(got, 0)
        self.assertNotIn("Proved", err)
        self.assertIn("has goals that its tactic doesn't prove", err)

    def test_the_constant_of_a_test_module_is_proved(self):
        text = (Path(__file__).parent / "fixtures" / "const-test.rt").read_text(encoding="utf-8")
        got, out, err = self.prove(self.package(text))
        self.assertEqual(got, 0, err)


LIB_SOURCE = """#![targets("x86_64-linux")]
#![total]

pub fn one() -> usize
    panics_only_if { \u22a5 }
    ensures { result \u2261 %d }
{
    1
}
"""
PROGRAM = """#![targets("x86_64-linux")]

use mini::one;

fn main() {
    let _n: usize = one();
}
"""


@REAL
class RealLibraryAndProgram(RealConstants):
    """A package with src/lib.rt and src/main.rt: both are proved, the program above the library."""

    def both(self, ensures):
        folder = self.package(LIB_SOURCE % ensures)
        write(folder / "src/main.rt", PROGRAM)
        return folder

    def test_the_library_and_the_program_are_proved(self):
        folder = self.both(1)
        got, out, err = self.prove(folder)
        self.assertEqual(got, 0, err)
        self.assertIn("Proved `mini`, `mini_main`", err)
        self.assertTrue((folder / "target/prove/bin/mini").is_file())

    def test_a_library_that_does_not_meet_its_contract_is_refused_with_its_program_there(self):
        got, out, err = self.prove(self.both(2))
        self.assertNotEqual(got, 0)
        self.assertNotIn("Proved", err)

    test_a_constant_with_a_str_and_an_option_is_proved_on_its_value = None
    test_a_contract_that_the_value_does_not_meet_is_refused = None
    test_the_constant_of_a_test_module_is_proved = None


if __name__ == "__main__":
    unittest.main()
