# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `prove --keep-proved DIR` and `prove --proved DIR`: the results of whole libraries, kept by one run and
taken by another in place of the steps.

The first layer uses a stand-in compiler whose outputs are made from the files that a step was given, so a result
that is taken for another text shows in the program. The second layer runs the real compiler, and only when
$RATTLE_COMPILER names a package that has a `prove/` folder: a program over taken results has the bytes of one that
was proved from nothing. `Controls` plants faults in the check itself and shows that a test then fails.

Run: python3 -m unittest test_prove_kept -v
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_build import write
from test_cargo_rattle import SCRIPT, cargo_rattle
from test_prove import Exec, ProveBase, seal

WRITTEN = ("--output", "--codegen-output", "--export-output")


class ReadingExec(Exec):
    """The stand-in, but what a step writes is a hash of its name and of each file and text that it was given."""

    in_tests = {}  # {crate: the foreign functions that only the list with its tests has}

    def __call__(self, command, cwd, env, what):
        plain = self.foreign
        if command[1] == "contract-list" and "--tests" in command:
            self.foreign = {c: plain.get(c, []) + self.in_tests.get(c, []) for c in {*plain, *self.in_tests}}
        try:
            done = super().__call__(command, cwd, env, what)
        finally:
            self.foreign = plain
        if command[1] == "contract-list" or done[0] != 0 or "--output" not in command:
            return done
        output = Path(command[command.index("--output") + 1])
        h = hashlib.sha256(command[1].encode())
        for flag, word in zip(command, command[1:]):
            path = Path(cwd, word.partition("=")[2] if flag in ("--antt", "--spec") else word)
            if flag == "--cfg":
                h.update(word.encode())
            elif flag not in WRITTEN and path.is_file():
                h.update(path.read_bytes())
        text = h.hexdigest().encode()
        for path in output.parent.glob("*"):
            if path.is_file() and path.read_bytes() == b"out":
                path.write_bytes(path.name.encode() + b" " + text)
        if command[1] == "theorem":
            exports = cargo_rattle._exports_of(output)
            exports.parent.mkdir(parents=True, exist_ok=True)
            exports.write_bytes(b'--@ interface {"exports": [{"spelling": "f"}]}\n')
        return done

    def proved(self):
        """The crates that a step other than `bodies` or `verdict` ran for."""
        return sorted({c[c.index("--crate-name") + 1] for c, _ in self.calls if c[1] not in ("bodies", "verdict")})


def as_in_a_package(case):
    """For the rest of CASE the tool runs as in a package: `__file__` is the starter, the program lies beside it.
    Returns what writes another program there, the starter as it was."""
    folder = case.tmp / "package"
    folder.mkdir()
    shutil.copyfile(SCRIPT.with_name("starter.py"), folder / "cargo-rattle")

    def write_program(text):
        (folder / "cargo_rattle.py").write_text(text, encoding="utf-8")
    write_program("one")
    patcher = mock.patch.object(cargo_rattle, "__file__", str(folder / "cargo-rattle"))
    patcher.start()
    case.addCleanup(patcher.stop)
    return write_program


class KeptBase(ProveBase):
    def setUp(self):
        super().setUp()
        self.exec = ReadingExec()
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", self.exec)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dir = self.tmp / "kept"

    def project(self, name="p", **files):
        """app (a program) over mid over low."""
        return self.package(self.work / name, {
            "low": ("lib", ["std"], files.get("low", {})), "mid": ("lib", ["std", "low"], files.get("mid", {})),
            "app": ("bin", ["std", "mid"], files.get("app", {}))})

    def run_prove(self, pkg, *extra, ok=True):
        self.exec.calls.clear()
        self.exec.lists.clear()
        status, out, err = self.prove(pkg, *extra)
        if ok:
            self.assertEqual(status, 0, err)
        return status, out, err

    def keep(self, pkg, *extra):
        return self.run_prove(pkg, "--no-cache", "--keep-proved", str(self.dir), *extra)

    def take(self, pkg, *extra, **more):
        return self.run_prove(pkg, "--proved", str(self.dir), *extra, **more)

    def entries(self):
        return {json.loads((e / "result.json").read_text())["result"]["crate"]: e for e in self.dir.iterdir()}

    def program(self, pkg):
        return (pkg / "target/prove/bin/app").read_bytes()

    def record(self, pkg):
        return json.loads((pkg / "target/prove/record.json").read_text(encoding="utf-8"))


class TestDepsAndKept(KeptBase):
    def test_an_edit_of_a_crate_of_test_deps_asks_for_a_new_proof(self):
        pkg = self.package(self.work / "t", {"helper": ("lib", ["std"], {}), "low": ("lib", ["std"], {})})
        data = json.loads((pkg / "Rattle.json").read_text())
        data["crates"]["low"]["test_deps"] = ["helper"]
        (pkg / "Rattle.json").write_text(json.dumps(data))
        self.keep(pkg)
        proved = lambda: {c[c.index("--crate-name") + 1] for c, _ in self.exec.calls if c[1] == "theorem"}
        self.take(pkg)
        self.assertEqual(proved(), set())
        (pkg / "crates/helper/src/lib.rt").write_text("pub fn g() {}\n")
        self.take(pkg)
        self.assertEqual(proved(), {"helper", "low"})


class Taking(KeptBase):
    def test_another_project_takes_the_libraries_and_makes_the_same_program(self):
        first = self.project("first")
        self.keep(first)
        self.assertEqual(sorted(self.entries()), ["low", "mid"])  # and not the program
        second = self.project("second")
        _, out, err = self.take(second, "--message-format", "json")
        self.assertEqual(self.exec.proved(), ["app"])
        self.assertEqual(self.exec.steps().count("verdict"), 1)
        self.assertNotIn("bodies", self.exec.steps()[2:-1])  # the bodies were kept too: only app's own step
        self.assertEqual(self.program(first), self.program(second))
        self.assertIn("2 crates (`low`, `mid`)", err)
        self.assertEqual(json.loads(out.splitlines()[-1])["taken"], ["low", "mid"])
        self.assertEqual(self.record(second)["taken"], ["low", "mid"])
        self.assertEqual(self.record(first)["programs"]["app"], self.record(second)["programs"]["app"])

    def test_a_refused_run_names_the_taken_crates_too(self):
        pkg = self.project()
        self.keep(pkg)
        self.exec.fail_on = "verdict"
        status, out, err = self.take(pkg, "--message-format", "json", ok=False)
        self.assertNotEqual(status, 0)
        end = json.loads(out.splitlines()[-1])
        self.assertEqual((end["verdict"], end["taken"]), ("refused", ["low", "mid"]))
        self.assertIn("2 crates (`low`, `mid`)", err)
        self.assertNotIn("Proved", err)

    def test_an_entry_that_lists_a_file_elsewhere_opens_nothing(self):
        pkg = self.project()
        self.keep(pkg)
        entry = self.entries()["low"]
        whole = json.loads((entry / "result.json").read_text())
        whole["result"]["files"]["../../x"] = "0" * 64
        whole["sha256"] = cargo_rattle._seal_of(entry.name, whole["result"])
        (entry / "result.json").write_text(json.dumps(whole))
        _, _, err = self.take(pkg)
        self.assertIn("it lists other files", err)
        self.assertEqual(self.exec.proved(), ["app", "low"])

    def test_without_the_flags_nothing_is_said_or_written(self):
        pkg = self.project()
        _, out, err = self.run_prove(pkg, "--message-format", "json")
        self.assertNotIn("taken", self.record(pkg))
        self.assertNotIn("taken", json.loads(out.splitlines()[-1]))
        self.assertNotIn("Taken", err)
        self.assertFalse(self.dir.exists())

    def test_status_names_the_taken_crates(self):
        pkg = self.project()
        self.keep(pkg)
        self.take(pkg)
        _, out, _ = self.run_in(pkg, "status", "--compiler", str(self.compiler), "--json")
        self.assertEqual(json.loads(out)["taken_crates"], ["low", "mid"])
        _, out, _ = self.run_in(pkg, "status", "--compiler", str(self.compiler))
        self.assertIn("took the results of 2 crates from a folder", out)

    def test_a_library_kept_with_no_program_above_has_its_bodies_made(self):
        self.keep(self.package(self.work / "lib", {"low": ("lib", ["std"], {})}))
        self.assertFalse((self.entries()["low"] / "low.rtb").exists())
        pkg = self.project()
        self.take(pkg)
        self.assertEqual(self.exec.proved(), ["app", "mid"])
        made = [c[c.index("--crate-name") + 1] for c, _ in self.exec.calls if c[1] == "bodies"]
        self.assertEqual(sorted(made), ["app", "low", "mid"])

    def test_foreign_functions_of_a_taken_crate_are_still_named(self):
        self.exec.foreign = {"low": ["low::getpid"]}
        pkg = self.project()
        self.keep(pkg)
        self.exec.foreign = {}
        _, out, err = self.take(pkg, "--message-format", "json")
        self.assertEqual(json.loads(out.splitlines()[-1])["assumed"], ["low::getpid"])
        self.assertIn("1 foreign function (low::getpid)", err)

    def test_a_crate_whose_foreign_functions_are_not_known_is_not_kept(self):
        self.exec.list_ends = "refused"
        _, _, err = self.keep(self.project())
        self.assertEqual(self.entries(), {})
        for crate in ("low", "mid"):
            self.assertIn("the result of `%s` was not kept: the compiler gave no whole list" % crate, err)


class NotTaken(KeptBase):
    def changed(self, expect, *extra, **files):
        self.keep(self.project("first"))
        pkg = self.project("second", **files)
        self.take(pkg, *extra)
        self.assertEqual(self.exec.proved(), expect)
        taken = self.program(pkg)
        self.run_prove(pkg, "--no-cache", *extra)
        self.assertEqual(taken, self.program(pkg))

    def test_a_changed_source_proves_the_crate_and_those_that_read_it(self):
        self.changed(["app", "low", "mid"], low={"src/lib.rt": "fn g() {}\n"})

    def test_a_changed_source_above_leaves_what_is_below(self):
        self.changed(["app", "mid"], mid={"src/lib.rt": "fn g() {}\n"})

    def test_a_changed_spec_or_a_new_proof(self):
        self.changed(["app", "low", "mid"], low={"specs/Lib.antt": "-- s\n"})
        shutil.rmtree(self.dir)
        shutil.rmtree(self.work / "second")
        self.changed(["app", "mid"], mid={"proofs/More.antt": "-- p\n"})

    def test_a_file_that_no_step_reads_changes_nothing(self):
        self.changed(["app"], low={"README.md": "x", "proofs/note.txt": "x"})

    def test_a_step_limit(self):
        self.changed(["app", "low", "mid"], "--step-limit", "80000000")

    def test_another_compiler_or_kit(self):
        self.keep(self.project())
        write(self.kit / "source/antt/lib/src/Lib.antt", "-- other logic\n")
        seal(self.compiler)
        self.take(self.project("second"))
        self.assertEqual(self.exec.proved(), ["app", "low", "mid"])

    def test_features(self):
        pkg = self.project()
        manifest = json.loads((pkg / "Rattle.json").read_text())
        manifest["features"] = {"fast": []}
        write(pkg / "Rattle.json", json.dumps(manifest))
        self.keep(pkg)
        self.take(pkg, "--features", "fast")
        self.assertEqual(self.exec.proved(), ["app", "low", "mid"])

    def test_a_crate_of_another_package_whose_tests_were_not_proved(self):
        """Kept as a dependency, where its tests are left out, it does not stand for a proof of the package itself."""
        dep = self.package(self.work / "dep", {"dep_low": ("lib", ["std"], {})}, name="dep")
        app = self.package(self.work / "p", {"app": ("bin", ["std", "dep_low"], {})})
        manifest = json.loads((app / "Rattle.json").read_text())
        manifest["packages"] = {"dep": {"version": "0.1.0", "path": "../dep"}}
        manifest["crates"]["app"]["deps"] = ["std", "dep_low"]
        write(app / "Rattle.json", json.dumps(manifest))
        self.run_prove(app, "--keep-proved", str(self.dir))
        self.take(dep)
        self.assertEqual(self.exec.proved(), ["dep_low"])
        self.take(app)
        self.assertEqual(self.exec.proved(), ["app"])

    def with_dep(self):
        dep = self.package(self.work / "dep", {"dep_low": ("lib", ["std"], {})}, name="dep")
        app = self.package(self.work / "p", {"app": ("bin", ["std", "dep_low"], {})})
        manifest = json.loads((app / "Rattle.json").read_text())
        manifest["packages"] = {"dep": {"version": "0.1.0", "path": "../dep"}}
        write(app / "Rattle.json", json.dumps(manifest))
        return dep, app

    def test_a_package_proved_on_its_own_is_taken_as_a_dependency(self):
        dep, app = self.with_dep()
        self.exec.foreign, self.exec.in_tests = {"dep_low": ["dep_low::getpid"]}, {"dep_low": ["dep_low::fork"]}
        assumed = lambda out: json.loads(out.splitlines()[-1])["assumed"]
        nothing = assumed(self.run_prove(app, "--no-cache", "--message-format", "json")[1])
        self.keep(dep)
        self.assertEqual(assumed(self.take(app, "--message-format", "json")[1]), nothing)
        self.assertEqual(self.exec.proved(), ["app"])
        self.assertEqual(nothing, ["dep_low::getpid"])
        self.assertIn("dep_low::fork", assumed(self.take(dep, "--message-format", "json")[1]))
        self.assertEqual(self.exec.proved(), [])

    def test_another_compiler_or_another_cargo_rattle_alone(self):
        """KIT.json names the compiler too, so the key is asked for each of the two by itself."""
        pkg = self.project()
        self.keep(pkg)
        real = cargo_rattle.KeptResults.key

        def key(kept, *args):
            with mock.patch.dict(kept.job.kit.data, compiler_sha256="0" * 64):
                return real(kept, *args)
        with mock.patch.object(cargo_rattle.KeptResults, "key", key):
            self.take(pkg)
        self.assertEqual(self.exec.proved(), ["app", "low", "mid"])
        script = self.tmp / "cargo-rattle"
        script.write_bytes(SCRIPT.read_bytes() + b"\n")
        with mock.patch.object(cargo_rattle, "__file__", str(script), create=True):
            self.take(pkg)
        self.assertEqual(self.exec.proved(), ["app", "low", "mid"])
        self.take(pkg)
        self.assertEqual(self.exec.proved(), ["app"])

    def test_a_damaged_list_of_exports_leaves_the_theorem_step_its_cache(self):
        pkg = self.project()
        self.keep(pkg)
        (self.entries()["low"] / "Rattle-low-crate-src.oantt").write_text("x")
        self.take(pkg)
        self.assertEqual(self.exec.proved(), ["app", "low"])
        seals = [json.loads(p.read_text()) for p in self.tmp.rglob("seal.json")]
        self.assertIn(("low", "theorem"), [(s.get("crate"), s.get("step")) for s in seals])

    def test_a_damaged_missing_linked_or_added_file(self):
        def flip(entry):
            data = (entry / "low.typing").read_bytes()
            (entry / "low.typing").write_bytes(data[:-1] + b"!")

        def link(entry):
            os.rename(entry / "low.rti", entry / "x")
            try:
                os.symlink("x", entry / "low.rti")
            except OSError as e:  # Windows without Developer Mode; the other harms still run
                self.skipTest("this computer makes no symlinks: %s" % e)

        def foreign(entry):
            whole = json.loads((entry / "result.json").read_text())
            whole["result"]["foreign"] = ["low::f"]
            (entry / "result.json").write_text(json.dumps(whole))

        def fewer(entry):
            whole = json.loads((entry / "result.json").read_text())
            del whole["result"]["files"]["low.typing"]
            whole["sha256"] = cargo_rattle._seal_of(entry.name, whole["result"])
            (entry / "result.json").write_text(json.dumps(whole))
        pkg = self.project()
        for harm in (flip, link, foreign, fewer, lambda e: (e / "low.rtc").unlink(),
                     lambda e: (e / "result.json").write_text("[" * 100000), lambda e: (e / "result.json").unlink()):
            with self.subTest(harm=harm):
                shutil.rmtree(self.dir, ignore_errors=True)
                self.keep(pkg)
                good = self.program(pkg)
                harm(self.entries()["low"])
                _, _, err = self.take(pkg)
                self.assertEqual(self.exec.proved(), ["app", "low"])  # its bytes are the same, so mid is taken
                self.assertIn("of `low` is not used", err)
                self.assertEqual(self.program(pkg), good)

    def test_an_entry_of_another_crate_under_this_key(self):
        pkg = self.project()
        self.keep(pkg)
        found = self.entries()
        shutil.rmtree(found["low"])
        shutil.copytree(found["mid"], found["low"])
        self.take(pkg)
        self.assertEqual(self.exec.proved(), ["app", "low"])


class TheProgram(KeptBase):
    """What was kept counts only for the program that made it, in a package too."""

    def test_an_entry_of_another_program_is_not_taken(self):
        write_program = as_in_a_package(self)
        pkg = self.project()
        self.keep(pkg)
        self.take(pkg)
        self.assertEqual(self.exec.proved(), ["app"])
        write_program("two")
        self.take(pkg)
        self.assertEqual(self.exec.proved(), ["app", "low", "mid"])

    def test_a_step_cache_of_another_program_is_not_used(self):
        write_program = as_in_a_package(self)
        pkg = self.project()
        self.run_prove(pkg)
        self.run_prove(pkg)
        self.assertIn("reused", self.record(pkg))
        write_program("two")
        self.run_prove(pkg)
        self.assertNotIn("reused", self.record(pkg))

    def test_a_program_that_cannot_be_read_takes_and_keeps_nothing(self):
        as_in_a_package(self)
        pkg = self.project()
        self.keep(pkg)
        program = self.tmp / "package" / "cargo_rattle.py"
        program.unlink()
        program.mkdir()  # there, and not to be read
        for flag in ("--proved", "--keep-proved"):
            status, _, err = self.run_prove(pkg, flag, str(self.dir), ok=False)
            self.assertNotEqual(status, 0)
            self.assertIn("so no kept result counts", err)
            self.assertEqual(self.exec.proved(), [])

    def test_a_seal_of_the_kit_of_another_program_does_not_count(self):
        write_program = as_in_a_package(self)
        seal_ = cargo_rattle._KitSeal(self.tmp / "seal.json")
        seal_.keep("{}", "rows", "rattle", [1], "0" * 64)
        if hasattr(os, "chmod"):
            os.chmod(seal_.path, 0o600)
        self.assertIsNotNone(seal_.load())
        write_program("two")
        self.assertIsNone(seal_.load())


class Keeping(KeptBase):
    def test_a_refused_proof_keeps_nothing(self):
        self.exec.fail_on = "verdict"
        status, _, _ = self.run_prove(self.project(), "--keep-proved", str(self.dir), ok=False)
        self.assertNotEqual(status, 0)
        self.assertEqual(list(self.dir.iterdir()), [])

    def test_an_entry_that_is_there_is_never_replaced(self):
        pkg = self.project()
        self.keep(pkg)
        mark = self.entries()["low"] / "mark"
        mark.write_text("first")
        self.keep(pkg)
        self.assertTrue(mark.is_file())

    def test_an_entry_that_this_run_found_damaged_is_replaced(self):
        pkg = self.project()
        self.keep(pkg)
        mark = self.entries()["mid"] / "mark"
        mark.write_text("sound")
        (self.entries()["low"] / "low.typing").write_text("x")
        self.take(pkg, "--keep-proved", str(self.dir))
        self.assertEqual(self.exec.proved(), ["app", "low"])
        self.take(pkg, "--keep-proved", str(self.dir))
        self.assertEqual(self.exec.proved(), ["app"])
        self.assertTrue(mark.is_file())
        self.assertEqual(len(list(self.dir.iterdir())), 2)  # and nothing is left beside them

    def test_a_damaged_entry_of_another_folder_replaces_nothing(self):
        pkg, other = self.project(), self.tmp / "other"
        self.keep(pkg)
        shutil.copytree(self.dir, other)
        mark = other / self.entries()["low"].name / "mark"
        mark.write_text("sound")
        (self.entries()["low"] / "low.typing").write_text("x")
        self.take(pkg, "--keep-proved", str(other))
        self.assertTrue(mark.is_file())

    def test_the_folder_of_another_run_is_left_alone(self):
        pkg = self.project()
        self.keep(pkg)
        names = [e.name for e in self.dir.iterdir()]
        shutil.rmtree(self.dir)
        theirs = [self.dir / (".new-%s-%d" % (name, os.getpid())) for name in names]
        for folder in theirs:
            write(folder / "file", "theirs")
        self.keep(pkg)
        self.assertTrue(all((folder / "file").is_file() for folder in theirs))
        self.assertTrue(all((self.dir / name / "result.json").is_file() for name in names))

    def test_what_is_kept_does_not_rest_on_the_proof_cache(self):
        pkg = self.project()
        self.run_prove(pkg)
        self.assertIn("Reused", self.run_prove(pkg)[2])
        _, _, err = self.run_prove(pkg, "--keep-proved", str(self.dir))
        self.assertNotIn("Reused", err)
        self.assertNotIn("reused", self.record(pkg))
        self.assertEqual(sorted(self.entries()), ["low", "mid"])

    def test_the_kit_is_read_whole_for_what_is_kept(self):
        pkg, load, sealed = self.project(), cargo_rattle.Kit.load, []

        def spy(*args, **more):
            sealed.append(more["sealed"])
            return load(*args, **more)
        with mock.patch.object(cargo_rattle.Kit, "load", spy):
            self.run_prove(pkg)
            self.run_prove(pkg, "--keep-proved", str(self.dir))
            self.take(pkg)
        self.assertEqual(sealed, [True, False, True])

    def test_what_was_taken_is_not_kept_again(self):
        pkg = self.project()
        self.keep(pkg)
        other = self.tmp / "other"
        self.take(pkg, "--keep-proved", str(other))
        self.assertEqual(list(other.iterdir()), [])

    def test_both_flags_with_one_new_folder(self):
        pkg = self.project()
        self.take(pkg, "--keep-proved", str(self.dir))
        self.take(pkg, "--keep-proved", str(self.dir))
        self.assertEqual(self.exec.proved(), ["app"])


class Refused(KeptBase):
    def test_flags_that_do_not_go_together(self):
        pkg = self.project()
        self.dir.mkdir()
        for flags, told in ((["--proved", str(self.dir), "--no-cache"], "--proved does not go with --no-cache"),
                            (["--proved", str(self.dir), "--recheck"], "--proved does not go with --recheck"),
                            (["--keep-proved", str(self.dir), "--recheck"], "--keep-proved does not go with --recheck"),
                            (["--proved", str(self.tmp / "none")], "is not a folder"),
                            (["--keep-proved", "target/prove/x"], "deletes")):
            with self.subTest(flags=flags):
                status, _, err = self.run_prove(pkg, *flags, ok=False)
                self.assertNotEqual(status, 0)
                self.assertIn(told, err)
                self.assertEqual(self.exec.calls, [])


class Controls(KeptBase):
    def fails(self, case, test):
        result = unittest.TestResult()
        case(test).run(result)
        self.assertTrue(result.failures or result.errors, "%s passes with the fault planted" % test)

    def test_a_key_without_the_texts_or_the_crates_below(self):
        real = json.dumps
        for part in ("texts", "below"):
            def dumps(data, part=part, **more):
                if type(data) is dict and "texts" in data and "below" in data:
                    data = {k: v for k, v in data.items() if k != part}
                return real(data, **more)
            with self.subTest(part=part), mock.patch.object(cargo_rattle.json, "dumps", dumps):
                self.fails(NotTaken, "test_a_changed_source_proves_the_crate_and_those_that_read_it")

    def test_a_take_that_does_not_name_foreign_functions(self):
        real = cargo_rattle.KeptResults.take_proved

        def take(kept, item):
            before = list(kept.job.compiler_foreign)
            done = real(kept, item)
            if done:
                kept.job.compiler_foreign[:] = before
            return done
        with mock.patch.object(cargo_rattle.KeptResults, "take_proved", take):
            self.fails(Taking, "test_foreign_functions_of_a_taken_crate_are_still_named")


REAL = os.environ.get("RATTLE_COMPILER")
LOW = """/// The smaller of the two.
#[total]
pub fn low(a: u32, b: u32) -> u32
    ensures left { result ≤ a }
    ensures right { result ≤ b }
{
    if a < b { a } else { b }
}
"""


@unittest.skipUnless(REAL and (Path(REAL) / "prove" / "KIT.json").is_file(),
                     "needs $RATTLE_COMPILER, a compiler package with a prove/ folder")
class Real(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="prove-kept-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        (self.root / "home").mkdir(mode=0o700)

    def lay(self, name, crates):
        folder = self.root / name
        for crate, (_, text) in crates.items():
            root = "main.rt" if "fn main" in text else "lib.rt"
            write(folder / crate / "src" / root, text)
            write(folder / crate / "proofs" / "Lib.antt", cargo_rattle.DEFAULT_TACTIC + "\n")
        write(folder / "Rattle.json", json.dumps({"name": name, "version": "0.1.0", "crates": {
            crate: {"path": crate, "deps": deps} for crate, (deps, _) in crates.items()}}))
        return folder

    def prove(self, folder, *extra, status=0):
        env = dict(os.environ, CARGO_RATTLE_HOME=str(self.root / "home"), CARGO_RATTLE_PROVE_CACHE="0")
        done = subprocess.run([sys.executable, str(SCRIPT), "rattle", "prove", *extra], cwd=str(folder), env=env,
                              capture_output=True, text=True, encoding="utf-8", timeout=1500)
        self.assertEqual(done.returncode, status, done.stderr[-3000:])
        return done.stderr

    def test_a_library_proved_alone_is_taken_below_a_program_with_the_bytes_of_a_run_from_nothing(self):
        low = {"low": (["std"], LOW)}
        whole = dict(low, mid=(["std", "low"], LOW.replace("fn low", "fn mid").replace(
            "if a < b { a } else { b }", "low::low(a, b)")),
            app=(["std", "mid"], "fn main() {\n    let _x = mid::mid(3, 4);\n}\n"))
        kept = self.root / "kept"
        self.prove(self.lay("alone", low), "--no-cache", "--keep-proved", str(kept))
        taken = self.lay("taken", whole)
        self.assertIn("1 crate (`low`)", self.prove(taken, "--proved", str(kept), "--keep-proved", str(kept)))
        again = self.lay("again", whole)
        self.assertIn("2 crates (`low`, `mid`)", self.prove(again, "--proved", str(kept)))
        # the library as a package of its own, whose tests this proof leaves out
        apart = self.lay("apart", {name: crate for name, crate in whole.items() if name != "low"})
        manifest = json.loads((apart / "Rattle.json").read_text(encoding="utf-8"))
        manifest["packages"] = {"alone": {"version": "0.1.0", "path": "../alone"}}
        write(apart / "Rattle.json", json.dumps(manifest))
        self.assertIn("2 crates (`low`, `mid`)", self.prove(apart, "--proved", str(kept)))
        nothing = self.lay("nothing", whole)
        self.prove(nothing, "--no-cache")
        bytes_of = [(p / "target/prove/bin/app").read_bytes() for p in (taken, again, apart, nothing)]
        self.assertEqual(bytes_of, [bytes_of[-1]] * 4)
        weaker = dict(whole, low=(["std"], LOW.replace("    ensures right { result ≤ b }\n", "")))
        self.assertNotIn("Proved", self.prove(self.lay("weaker", weaker), "--proved", str(kept), status=101))


if __name__ == "__main__":
    unittest.main()
