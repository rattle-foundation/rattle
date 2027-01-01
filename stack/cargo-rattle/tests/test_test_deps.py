# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""`cargo rattle test` builds and links the crates of `test_deps` for the tests' program, and no other command does."""

import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, interface_package, run_cargo_rattle
from test_macos import on_a_mac
from test_test_functions import FAKE_COMPILER, write

CRATES = {"app": {"path": "app", "deps": ["std"], "test_deps": ["helper"]}, "helper": {"path": "helper"}}


@unittest.skipIf(os.name == "nt", "the stand-in compiler is a shell script")
class TestDeps(unittest.TestCase):
    def setUp(self):
        self.enterContext(interface_package(windows=cargo_rattle.IS_WINDOWS))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.package, self.compiler = base / "tiny", base / "compiler"
        (self.compiler / "std").mkdir(parents=True)
        for lib in ("core", "std"):
            (self.compiler / "std" / (lib + ".rti")).write_text("")
        rattle = self.compiler / "rattle"
        rattle.write_text(FAKE_COMPILER)
        rattle.chmod(rattle.stat().st_mode | stat.S_IXUSR)
        write(self.package, {"app/src/lib.rt": "pub fn f() {}\n", "app/src/app.list": "132 app::tests::good\n",
                             "helper/src/lib.rt": "pub fn g() {}\n"})
        self.manifest(CRATES)

    def manifest(self, crates):
        write(self.package, {"Rattle.json": json.dumps({"name": "tiny", "version": "0.1.0", "crates": crates})})

    def run_it(self, command):
        """(status, what was said, the words of each step of the compiler)"""
        with mock.patch.object(cargo_rattle.Build, "run", autospec=True, side_effect=cargo_rattle.Build.run) as ran, \
                _cwd(self.package):
            code, out, err = run_cargo_rattle(command, "--compiler", str(self.compiler))
        return code, out + err, [call.args[1][1:] for call in ran.call_args_list]

    def step(self, steps, name, crate):
        found = [s for s in steps if s[0] == name and "--crate-name" in s and s[s.index("--crate-name") + 1] == crate]
        return " ".join(found[0]) if found else None

    def test_the_tests_program_names_and_links_the_crate(self):
        code, said, steps = self.run_it("test")
        self.assertIn("running 1 test", said)
        self.assertIn("helper.rti", self.step(steps, "interface", "app"))
        self.assertIn("helper.rto", self.step(steps, "link", "harness_lib_app"))

    def test_build_and_check_do_not_read_it(self):
        for command in ("build", "check"):
            code, said, steps = self.run_it(command)
            self.assertEqual(code, 0, said)
            self.assertNotIn("helper.rti", self.step(steps, "interface", "app") or "")

    def test_a_crate_in_both_lists_is_taken_once(self):
        self.manifest({**CRATES, "app": {"path": "app", "deps": ["std", "helper"], "test_deps": ["helper", "std"]}})
        code, said, steps = self.run_it("test")
        self.assertEqual(self.step(steps, "interface", "app").count("helper.rti"), 1, said)

    def test_an_edit_of_such_a_crate_builds_the_tests_again(self):
        self.run_it("test")
        self.assertIsNone(self.step(self.run_it("test")[2], "link", "harness_lib_app"))
        write(self.package, {"helper/src/lib.rt": "pub fn g() {}\npub fn h() {}\n"})
        steps = self.run_it("test")[2]
        self.assertIsNotNone(self.step(steps, "interface", "app"))
        self.assertIsNotNone(self.step(steps, "link", "harness_lib_app"))

    def test_crates_that_lead_back_to_each_other_are_refused_in_the_words_of_bazel(self):
        self.manifest({**CRATES, "helper": {"path": "helper", "deps": ["app"]}})
        code, said, steps = self.run_it("test")
        self.assertEqual(code, 1, said)
        self.assertIn("the crate `app` of the package `tiny` names `helper` of the package `tiny` in `test_deps`, and they "
                      "lead back to each other, which Bazel can't build", said)
        self.assertEqual(steps, [])

    def test_a_name_that_is_no_crate_is_said_as_one_in_deps(self):
        self.manifest({**CRATES, "app": {"path": "app", "deps": ["std"], "test_deps": ["nothing"]}})
        code, said, _ = self.run_it("test")
        self.assertIn("the crate `app` needs `nothing`, which is neither a crate of this project", said)


class DocAndBench(unittest.TestCase):
    """What doc tests and benchmarks are built with. The compiler's run is replaced: its words are what counts."""

    def setUp(self):
        self.enterContext(interface_package(windows=cargo_rattle.IS_WINDOWS))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.package, self.compiler = base / "tiny", base / "compiler"
        write(self.compiler, {"std/core.rti": "", "std/std.rti": ""})
        self.commands = []

    def built(self, *command):
        self.commands.append(command[0])
        return mock.Mock(returncode=1, stdout="no", stderr="")

    def run_it(self, crates, files, *words):
        write(self.package, {"Rattle.json": json.dumps({"name": "tiny", "version": "0.1.0", "crates": crates}), **files})
        with mock.patch.object(cargo_rattle, "_compiled", self.built), \
                mock.patch.object(cargo_rattle, "find_compiler", lambda option: self.compiler), _cwd(self.package):
            code, out, err = run_cargo_rattle(*words)
        self.assertTrue(self.commands, out + err)
        return out + err, self.commands[0]

    def named(self, command):
        """(the name of the program, the crates that are compiled with it)"""
        words = [str(w) for w in command]
        return words[words.index("--crate-name") + 1], " ".join(words)

    def test_a_doc_test_sees_the_test_deps_of_its_crate(self):
        _, command = self.run_it(CRATES, {"app/src/lib.rt": "/// ```\n/// helper::g();\n/// ```\npub fn f() {}\n",
                                          "helper/src/lib.rt": "pub fn g() {}\n"}, "test", "--doc")
        self.assertIn("helper", self.named(command)[1])

    def test_the_program_of_an_example_has_a_name_that_no_library_has(self):
        _, command = self.run_it({"app": {"path": "."}}, {"src/lib.rt": "/// ```\n/// app::f();\n/// ```\npub fn f() {}\n"},
                                 "test", "--doc")
        self.assertEqual(self.named(command)[0], "app_program")

    def test_a_benchmark_is_built_with_the_packages_of_deps_and_test_deps(self):
        for name in ("low", "helper"):
            write(self.package.parent / name, {"Rattle.json": json.dumps(
                {"name": name, "version": "0.1.0", "crates": {name: {"path": "."}}}), "src/lib.rt": "pub fn g() {}\n"})
        write(self.package, {"Rattle.json": json.dumps({
            "name": "tiny", "version": "0.1.0",
            "crates": {"app": {"path": ".", "deps": ["low"], "test_deps": ["helper"]}},
            "packages": {name: {"version": "0.1.0", "path": "../" + name} for name in ("low", "helper")}}),
            "src/lib.rt": "pub fn f() {}\n", "benches/b.rt": "fn main() { helper::g(); }\n"})
        with mock.patch.object(cargo_rattle, "_compiled", self.built), \
                mock.patch.object(cargo_rattle, "find_compiler", lambda option: self.compiler), _cwd(self.package):
            code, out, err = run_cargo_rattle("bench", "--no-run")
        self.assertTrue(self.commands, out + err)
        words = " ".join(map(str, self.commands[0]))
        self.assertIn("helper", words)
        self.assertIn("low", words)
        self.assertIn("app", words)


class AddDev(unittest.TestCase):
    """`add --dev` writes the entry as `add` does, and the crate into `test_deps`."""

    def test_the_crate_goes_into_test_deps(self):
        for words, key, other in ((["--dev"], "test_deps", "deps"), ([], "deps", "test_deps")):
            with self.subTest(key), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                write(root, {"low/Rattle.json": json.dumps({"name": "low", "version": "0.1.0",
                                                            "crates": {"low": {"path": "."}}}),
                             "low/src/lib.rt": "pub fn f() {}\n",
                             "app/Rattle.json": json.dumps({"name": "app", "version": "0.1.0",
                                                            "crates": {"app": {"path": "."}}}),
                             "app/src/lib.rt": "pub fn g() {}\n"})
                with _cwd(root / "app"):
                    code, out, err = run_cargo_rattle("add", "--path", "../low", *words)
                self.assertEqual(code, 0, out + err)
                manifest = json.loads((root / "app/Rattle.json").read_text(encoding="utf-8"))
                self.assertEqual(manifest["crates"]["app"][key], ["low"])
                self.assertNotIn(other, manifest["crates"]["app"])
                self.assertIn("low", manifest["packages"])
                self.assertIn("named low in the `%s` of the crate app" % key, out)



@unittest.skipIf(os.name == "nt", "the stand-in compiler is a shell script")
class TestDepsOnAMac(unittest.TestCase):
    """A Mac asks for the steps one by one, from the sources of the libraries: there, too, the tests' program sees the
    crates of `test_deps`."""

    def test_the_tests_program_names_and_links_the_crate(self):
        unix = TestDeps("run_it")
        unix.setUp()
        self.addCleanup(unix.doCleanups)
        for lib in ("core", "std"):
            write(unix.compiler, {"library/%s/src/lib.rt" % lib: ""})
        names = ("rattle", "rattle-aarch64-macos", "arm64-macos")
        with on_a_mac(), mock.patch.object(cargo_rattle, "compiler_names", lambda: names):
            _, said, steps = unix.run_it("test")
        self.assertIn("helper.rti", unix.step(steps, "interface", "app") or said)
        self.assertIn("helper.mir", unix.step(steps, "arm64-link", "harness_lib_app") or said)
        self.assertIn("helper.rti", unix.step(steps, "test-list", "app") or said)

if __name__ == "__main__":
    unittest.main()
