# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle` on a Mac: the compiler package is `rattle-aarch64-macos`, a build is told
`--target arm64-macos`, nothing is proved there and `prove` and `doctor` say so, and a build never fails for want of a
proof. They run on any system: the Mac is the module's own globals, set for the test.

Run: python3 -m unittest discover -s tests -p 'test_macos.py' -v
"""

import argparse
import json
import os
import subprocess
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from test_cargo_rattle import _cwd, cargo_rattle as m, run_cargo_rattle


def _compiler(tmp, target="arm64-macos"):
    exe = Path(tmp) / "rattle"
    exe.write_bytes(b"#!/bin/sh\nexit 0\n")
    exe.chmod(0o755)
    std = Path(tmp) / "library"
    for name in ("core", "alloc", "std", "os", "access", "heap", "global"):
        (std / name / "src").mkdir(parents=True)
        (std / name / "src" / "lib.rt").write_text("", encoding="utf-8")
    with mock.patch.object(m, "compiler_names", lambda: ("rattle", "rattle-aarch64-macos", target)):
        return m.Compiler(exe, std)


def on_a_mac():
    return mock.patch.multiple(m, IS_MAC=True, IS_WINDOWS=False)


@mock.patch.dict(os.environ, RATTLE_STD="")
class MacTests(unittest.TestCase):
    def test_a_change_below_the_mac_library_root_rebuilds_the_program(self):
        built = []

        def run(job, command, *rest, **keywords):
            built.append(module.read_bytes())
            Path(command[command.index("--output") + 1]).write_bytes(built[-1])
            return 0, "", ""

        with tempfile.TemporaryDirectory() as tmp, on_a_mac(), _cwd(Path(tmp)):
            package = Path(tmp) / "package"
            package.mkdir()
            compiler = _compiler(package)
            root = compiler.std / "std" / "src"
            (root / "lib.rt").write_text("pub mod env;\n", encoding="utf-8")
            module = root / "env.rt"
            old, new = b"pub const K: u8 = 1;\n", b"pub const K: u8 = 2;\n"
            module.write_bytes(old)
            code, out, err = run_cargo_rattle("new", "hello")
            self.assertEqual(code, 0, out + err)
            with _cwd(Path(tmp) / "hello"), mock.patch.object(m.Build, "run", run):
                def build_twice():
                    for _ in range(2):
                        code, out, err = run_cargo_rattle("build", "--compiler", str(package))
                        self.assertEqual(code, 0, out + err)

                build_twice()
                self.assertEqual(built, [old])
                was = module.stat()
                module.write_bytes(new)
                os.utime(module, ns=(was.st_atime_ns, was.st_mtime_ns))
                build_twice()
                self.assertEqual(built, [old, new])

    def test_no_note_sends_a_system_without_proofs_to_a_proof(self):
        left_out = [("skip", "Trial build", "left out (--quick)", None)]
        for mac, windows in ((True, False), (False, True), (False, False)):
            with self.subTest(mac=mac, windows=windows), mock.patch.multiple(m, IS_MAC=mac, IS_WINDOWS=windows):
                linux = not mac  # Windows proves, with its proof kit
                self.assertIn("run `cargo rattle prove`;" if linux else "run `cargo rattle prove`, not on this system yet;", m._plain_dialect_note())
                self.assertIn("`cargo rattle prove` asks" if linux else "`cargo rattle prove`, not on this system yet, asks", m.exit_hint(-8))
                says = "a new package builds, runs and is proved." if linux else "a new package builds and runs."
                self.assertTrue(m._doctor_text(left_out).endswith(says), m._doctor_text(left_out))
        self.assertEqual(m.PLAIN_DIALECT_NOTE, m._plain_dialect_note())
        self.assertIn("and proves it where `prove` runs.", " ".join(run_cargo_rattle("doctor", "--help")[1].split()))

    def test_the_package_names_a_mac_and_the_target_is_arm64_macos(self):
        with on_a_mac():
            self.assertEqual(m.compiler_names(), ("rattle", "rattle-aarch64-macos", "arm64-macos"))
        self.assertEqual(m.MACOS_PACKAGE, "rattle-aarch64-macos.tar.gz")

    def test_a_changed_source_below_the_library_folder_changes_its_sum(self):
        with tempfile.TemporaryDirectory() as tmp:
            std = _compiler(tmp).std
            with on_a_mac():
                before = m._std_sum(std)
                (std / "core" / "src" / "lib.rt").write_text("// changed", encoding="utf-8")
                self.assertNotEqual(before, "")
                self.assertNotEqual(m._std_sum(std), before)

    def test_a_module_of_a_mac_is_read_from_its_own_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "os.rt").write_text("", encoding="utf-8")
            (folder / "os.arm64-macos.rt").write_text("", encoding="utf-8")
            with on_a_mac():
                self.assertEqual(m._module_file(folder, "os", False), (folder / "os.arm64-macos.rt", None))

    def test_a_text_names_the_folders_that_the_package_of_this_system_has(self):
        """The Mac package has `library/`, the library's sources, and no `std/`."""
        asks = [("build",), ("try",), ("test",), ("bench",), ("install",), ("status",), ("fuzz", "run"), ("fuzz", "tmin"),
                ("toolchain", "install"), ("toolchain", "link")]
        for mac, folder, other in ((True, "library", "std"), (False, "std", "library")):
            for words in asks:
                with self.subTest(mac=mac, words=words), mock.patch.multiple(m, IS_MAC=mac, IS_WINDOWS=False):
                    code, out, err = run_cargo_rattle(*words, "--help")
                    self.assertEqual(code, 0, out + err)
                    text = " ".join(out.split())
                    self.assertIn("`rattle` and `%s/`" % folder, text)
                    self.assertNotIn("`%s/`" % other, text)

    def test_a_refusal_for_want_of_a_compiler_names_the_package_and_no_folder_that_it_lacks(self):
        with tempfile.TemporaryDirectory() as tmp, _cwd(Path(tmp)):
            code, out, err = run_cargo_rattle("new", "--lib", "hello")
            self.assertEqual(code, 0, out + err)
            package = Path(tmp) / "hello"
            (package / "src" / "lib.rt").write_text("/// ```\n/// assert!(true);\n/// ```\npub fn one() -> u8 { 1 }\n",
                                                    encoding="utf-8")
            (package / "benches").mkdir()
            (package / "benches" / "speed.rt").write_text("fn main() {}\n", encoding="utf-8")
            with _cwd(package):
                for mac, name, other in ((True, m.MACOS_PACKAGE, "std"), (False, m.LINUX_PACKAGE, "library")):
                    for words, says in ((("test", "--doc"), "no compiler to run them"), (("bench",), "no compiler to build them")):
                        with self.subTest(mac=mac, words=words), mock.patch.multiple(
                                m, IS_MAC=mac, IS_WINDOWS=False, find_compiler=lambda chosen: None):
                            code, out, err = run_cargo_rattle(*words)
                            self.assertNotEqual(code, 0, out + err)
                            self.assertIn(says, err)
                            self.assertIn(name, err)
                            self.assertNotIn("`%s/`" % other, err)

    def test_a_compiler_for_the_mac_is_foreign_and_not_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _compiler(tmp)
            self.assertTrue(compiler.foreign)
            self.assertFalse(compiler.windows)
            self.assertEqual(compiler.system, "macOS")
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(_compiler(tmp, "x86_64-linux").foreign)

    def test_the_target_is_passed_for_a_mac_and_not_for_linux(self):
        for target, flags in (("arm64-macos", ["--target", "arm64-macos"]), ("x86_64-linux", [])):
            with tempfile.TemporaryDirectory() as tmp:
                job = mock.Mock()
                job.compiler = _compiler(tmp, target)
                owner = next(c for c in vars(m).values() if isinstance(c, type) and "target_flags" in vars(c))
                self.assertEqual(owner.target_flags(job), flags)

    def test_the_library_of_a_mac_is_its_sources(self):
        with tempfile.TemporaryDirectory() as tmp, on_a_mac():
            compiler = _compiler(tmp)
            self.assertEqual(compiler.libraries(), list(m._DOC_LIBRARIES))
            words = m._library_words(compiler.std, compiler.libraries(), Path(tmp))
            self.assertEqual([w.split("=")[0] for w in words], ["core", "os", "global", "access", "alloc", "heap", "std"])
            self.assertTrue(words[0].endswith("library/core/src/lib.rt") or words[0].endswith("library\\core\\src\\lib.rt"))
            self.assertEqual(words[-1].split(",")[1:], ["core", "os", "access", "heap", "global", "alloc"])
            self.assertEqual(m._std_name(), "library")

    def test_a_package_for_the_mac_is_found_by_its_library_folder(self):
        with tempfile.TemporaryDirectory() as tmp, on_a_mac():
            _compiler(tmp)
            self.assertIsNotNone(m._compiler_in(Path(tmp)))
            self.assertIsNone(m._compiler_problem(Path(tmp)))
            self.assertIsNone(m._compiler_in(Path(tmp) / "nowhere"))

    def test_what_needs_the_steps_one_by_one_says_so_on_a_mac(self):
        with tempfile.TemporaryDirectory() as tmp, on_a_mac():
            compiler = _compiler(tmp)
            with self.assertRaises(SystemExit):
                m.refuse_on_mac(compiler, "`cargo rattle check`")
        with tempfile.TemporaryDirectory() as tmp:
            m.refuse_on_mac(_compiler(tmp, "x86_64-linux"), "`cargo rattle check`")

    def test_a_build_on_a_mac_is_one_command_for_the_whole_program_and_says_not_proved(self):
        seen = []

        def run(job, command, *rest, **keywords):
            seen.append(command)
            out = command[command.index("--output") + 1]
            Path(out if Path(out).is_absolute() else Path.cwd() / out).write_bytes(b"x")
            return 0, "", "note: this build checks no proof\n"

        with tempfile.TemporaryDirectory() as tmp, on_a_mac():
            package = Path(tmp) / "package"
            package.mkdir()
            _compiler(package)
            with mock.patch.object(m, "compiler_names", lambda: ("rattle", "rattle-aarch64-macos", "arm64-macos")), \
                    mock.patch.object(m.Build, "run", run), _cwd(Path(tmp)):
                code, out, err = run_cargo_rattle("new", "hello")
                self.assertEqual(code, 0, out + err)
                with _cwd(Path(tmp) / "hello"):
                    code, out, err = run_cargo_rattle("build", "--compiler", str(package))
            self.assertEqual(code, 0, out + err)
        self.assertEqual(len(seen), 1)
        command = seen[0]
        self.assertEqual(command[1:3], ["build", "--unproved"])
        self.assertEqual(command[command.index("--target") + 1], "arm64-macos")
        self.assertNotIn("--baseline", command)
        self.assertEqual([w for w in command if w.startswith("std=")][0].count(","), 6)
        self.assertFalse(any(w.endswith(".rti") for w in command))
        self.assertIn("nothing was proved", err + out)

    def test_a_mac_has_no_proofs_and_prove_says_where(self):
        with on_a_mac(), self.assertRaises(SystemExit) as raised:
            m.Prove(mock.Mock())
        self.assertIn("x86-64 Linux", str(raised.exception))
        self.assertIn("macOS", str(raised.exception))

    def test_doctor_has_no_kit_and_says_that_nothing_on_a_mac_is_proved(self):
        with on_a_mac():
            status, label, detail, fix = m._doctor_check_prove_kit(None)
        self.assertEqual((status, label), ("skip", "Proof kit"))
        self.assertIn("nothing", fix)
        self.assertNotIn("wsl", fix)

    def test_doctor_names_the_mac_package_when_there_is_no_compiler(self):
        with mock.patch.object(m._platform, "system", lambda: "Darwin"):
            status, label, detail, fix = m._doctor_check_compiler(None)
        self.assertEqual(status, "error")
        self.assertIn("rattle-aarch64-macos.tar.gz", fix)

    def test_the_note_says_that_proofs_are_linux_only_on_a_mac(self):
        with on_a_mac():
            self.assertIn("on x86-64 Linux", m.not_checked_note())


class BenchOnAMac(unittest.TestCase):
    def test_bench_builds_for_a_mac_with_the_features_and_only_what_the_package_names(self):
        with tempfile.TemporaryDirectory() as tmp, on_a_mac():
            root = Path(tmp).resolve()

            def package(name, deps, also=(), **more):
                folder = root / name
                (folder / "src").mkdir(parents=True)
                (folder / "src" / "lib.rt").write_text("", encoding="utf-8")
                manifest = {"name": name, "version": "0.1.0", "crates": {name: {"path": ".", "deps": ["std", *deps]}}}
                manifest["packages"] = {d: {"version": "0.1.0", "path": "../" + d} for d in [*deps, *also]}
                (folder / "Rattle.json").write_text(json.dumps({**manifest, **more}), encoding="utf-8")
                return folder

            package("pb", [])
            package("pa", ["pb"])
            app = package("app", ["pa"], also=["pb"], features={"loud": []})
            (app / "benches").mkdir()
            (app / "benches" / "b.rt").write_text("fn main() {}\n", encoding="utf-8")
            compiler = root / "compiler"
            compiler.mkdir()
            _compiler(compiler)
            commands = []

            def compiled(command, processes=None):
                commands.append(command)
                return subprocess.CompletedProcess(command, 0, "")

            with _cwd(app), mock.patch.object(m, "_compiled", compiled):
                code, out, err = run_cargo_rattle("bench", "--no-run", "--features", "loud", "--compiler", str(compiler))
            self.assertEqual(code, 0, out + err)
            (command,) = commands
            self.assertEqual(command[command.index("--target") + 1], "arm64-macos")
            self.assertEqual(command[command.index("--feature") + 1], "app/loud")
            direct = command[-1].split(",")[1:]
            self.assertIn("pa", direct)
            self.assertNotIn("pb", direct)


class LibrariesOnAMac(unittest.TestCase):
    """A Mac's library has a folder of sources for each crate, and one of them may refuse to be searched."""

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0 if hasattr(os, "geteuid") else True,
                     "needs a folder that refuses")
    def test_a_crate_that_cannot_be_searched_is_left_out_without_a_traceback(self):
        with tempfile.TemporaryDirectory() as tmp:
            std = Path(tmp) / "library"
            for lib in ("core", "std"):
                (std / lib / "src").mkdir(parents=True)
                (std / lib / "src" / "lib.rt").write_text("")
            os.chmod(std / "core", 0)
            try:
                with mock.patch.multiple(m, IS_MAC=True, IS_WINDOWS=False):
                    self.assertEqual(m.Compiler(Path(tmp) / "rattle", std).libraries(), ["std"])
            finally:
                os.chmod(std / "core", 0o700)

if __name__ == "__main__":
    unittest.main()
