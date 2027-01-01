# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""`cargo rattle check`, `watch`, `test` and `doctor` for a Mac, on any system. The Mac is the module's own globals, set
for the test, and the compiler is a stand-in that writes a file: what only a Mac can show (that the real compiler
builds, that macOS lets the program start, that `xattr` says what these tests suppose) is
checked by the workflow rattle-macos-ci on a Mac, not here.

Run: python3 -m unittest discover -s tests -p 'test_macos_check.py' -v
"""

import argparse
import io
import json
import os
import shlex
import subprocess
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from test_cargo_rattle import _cwd, cargo_rattle as m, run_cargo_rattle
from test_macos import _compiler, on_a_mac

NAMES = ("rattle", "rattle-aarch64-macos", "arm64-macos")


def fake_build(seen):
    def run(job, command, *rest, **keywords):
        seen.append(command)
        out = command[command.index("--output") + 1]
        Path(out if Path(out).is_absolute() else Path.cwd() / out).write_bytes(b"x")
        return 0, "", "note: this build checks no proof\n"
    return run


class Project(unittest.TestCase):
    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, RATTLE_STD=""))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.package = self.tmp / "package"
        self.package.mkdir()
        _compiler(self.package)
        for patch in (on_a_mac(), mock.patch.object(m, "compiler_names", lambda: NAMES)):
            patch.start()
            self.addCleanup(patch.stop)
        with _cwd(self.tmp):
            code, out, err = run_cargo_rattle("new", "hello")
        self.assertEqual(code, 0, out + err)
        self.folder = self.tmp / "hello"

    def namespace(self, **more):
        args = dict(manifest_path=None, compiler=str(self.package), features=[], all_features=False,
                    no_default_features=False, offline=False, locked=False, release=False, jobs=None, bin=None,
                    lib=False, target_dir=None, quiet=False, verbose=False, message_format="human", run=False,
                    test=False, prove=False, errors=3, color="never", poll=50, prove_after=None)
        args.update(more)
        return argparse.Namespace(**args)


class CheckTests(Project):
    def test_check_on_a_mac_is_one_build_of_the_program_that_says_nothing_was_proved(self):
        seen = []
        with mock.patch.object(m.Build, "run", fake_build(seen)), _cwd(self.folder):
            code, out, err = run_cargo_rattle("check", "--compiler", str(self.package))
        self.assertEqual(code, 0, out + err)
        builds = [c for c in seen if c[1] == "build"]
        self.assertEqual(len(builds), 1)
        # the warnings, as on Linux, about the files and the `cfg` that the program is built from
        self.assertEqual([c[1] for c in seen if c[1] != "build"], ["lint"])
        self.assertEqual(seen[-1][seen[-1].index("--target") + 1], "arm64-macos")
        command = builds[0]
        self.assertEqual(command[1:3], ["build", "--unproved"])
        self.assertEqual(command[command.index("--target") + 1], "arm64-macos")
        self.assertNotIn(self.folder.joinpath("target", "debug").as_posix(), command[command.index("--output") + 1])
        self.assertTrue((self.folder / "target" / "check").is_dir())
        self.assertNotIn("only Linux", out + err)

    def test_a_module_with_a_file_for_a_mac_alone_is_linted_for_the_mac_and_again_after_an_edit(self):
        main, own = (self.folder / "src" / name for name in ("main.rt", "own.arm64-macos.rt"))
        main.write_text("mod own;\n" + main.read_text(encoding="utf-8"), encoding="utf-8")
        for value, wanted in ((1, 1), (1, 0), (2, 1)):
            own.write_text("pub const VALUE: u8 = %d;\n" % value, encoding="utf-8")
            seen = []
            with mock.patch.object(m.Build, "run", fake_build(seen)), _cwd(self.folder):
                code, out, err = run_cargo_rattle("check", "--compiler", str(self.package))
            self.assertEqual(code, 0, out + err)
            lints = [c for c in seen if c[1] == "lint"]
            self.assertEqual(len(lints), wanted, value)
            for command in lints:
                self.assertEqual(command[command.index("--target") + 1], "arm64-macos")

    def test_a_result_kept_under_a_key_without_the_target_is_not_used_again(self):
        with mock.patch.object(m.Build, "run", fake_build([])), _cwd(self.folder):
            code, out, err = run_cargo_rattle("check", "--compiler", str(self.package))
            self.assertEqual(code, 0, out + err)
            # as an earlier script left it: it gave a Mac's `lint` no `--target`, and its key named none
            job = m.Build(self.namespace(), "check")
            file = job.out / "hello.lints"
            job.remember(file.name, job.key(["hello"], ["lint"]), [file], ["hello"])
        seen = []

        def run(job, command, *rest, **keywords):
            seen.append(command)
            said = "warning: unused variable: `x` [unused_variables]\n"
            Path.cwd().joinpath(command[command.index("--output") + 1]).write_text(said, encoding="utf-8")
            return 0, "", said
        with mock.patch.object(m.Build, "run", run), _cwd(self.folder):
            code, out, err = run_cargo_rattle("check", "--compiler", str(self.package), "--warnings", "deny")
        self.assertEqual([c[1] for c in seen], ["lint"])
        self.assertEqual(code, 101, out + err)

    def test_warnings_deny_fails_if_an_older_compiler_does_not_lint_for_the_mac(self):
        build = fake_build([])

        def run(job, command, *rest, **keywords):
            if command[1] == "lint" and "--target" in command:
                return 1, "", "error: only `build`, `arm64-link` and `verdict` take an ARM64 `--target`\n"
            return build(job, command, *rest, **keywords)
        for more, wanted in ((), 0), (("--warnings", "deny"), 101):
            with mock.patch.object(m.Build, "run", run), _cwd(self.folder):
                code, out, err = run_cargo_rattle("check", "--compiler", str(self.package), *more)
            self.assertEqual(code, wanted, out + err)
            self.assertIn("`rattle lint` could not run on `hello`", err)

    def test_check_names_the_error_that_the_compiler_found_and_fails(self):
        def run(job, command, *rest, **keywords):
            return 1, "", "error: cannot find value `x` in this scope\n --> src/main.rt:2:5\n"
        with mock.patch.object(m.Build, "run", run), _cwd(self.folder):
            code, out, err = run_cargo_rattle("check", "--compiler", str(self.package))
        self.assertNotEqual(code, 0)
        self.assertIn("cannot find value", out + err)

    def new_library(self, name="tools"):
        with _cwd(self.tmp):
            code, out, err = run_cargo_rattle("new", "--lib", name)
        self.assertEqual(code, 0, out + err)
        return self.tmp / name

    def test_check_of_a_library_alone_builds_then_discards_an_empty_program(self):
        folder = self.new_library("rattle_check")  # the generated crate must get a different name
        seen = []

        def run(job, command, *rest, **keywords):
            if command[1] == "build":
                root = command[command.index("--crate-name") + 1]
                self.assertNotEqual(root, "rattle_check")
                entry, = [word for word in command if word.startswith(root + "=")]
                source, *needs = entry.split("=", 1)[1].split(",")
                self.assertIn("rattle_check", needs)
                self.assertEqual(Path(source).read_text(encoding="utf-8"), "fn main() {}\n")
            return fake_build(seen)(job, command, *rest, **keywords)

        with mock.patch.object(m.Build, "run", run), _cwd(folder):
            code, out, err = run_cargo_rattle("check", "--lib", "--compiler", str(self.package), "-j2", "--release")
        self.assertEqual(code, 0, out + err)
        self.assertEqual([c[1] for c in seen], ["build", "lint"])
        self.assertEqual(seen[0][2:9], ["--unproved", "-O3", "--whole-program", "--target", "arm64-macos",
                                         "--threads", "2"])
        self.assertNotIn("--unchecked", seen[0])
        self.assertIn("rattle_check=src/lib.rt,core,alloc,std", seen[0])
        self.assertFalse((folder / seen[0][seen[0].index("--output") + 1]).parent.exists())
        self.assertIn("nothing was proved", err)

    def test_library_check_names_the_failed_crate_and_explains_a_cargo_dependency(self):
        folder = self.new_library()
        (folder / "Cargo.toml").write_text('[dependencies]\nextra-tools = "1"\n', encoding="utf-8")
        failure = "error: nothing named `extra_tools` is in scope\n --> src/lib.rt:1:22\n"
        with mock.patch.object(m.Build, "run", return_value=(1, "", failure)), _cwd(folder):
            code, out, err = run_cargo_rattle("check", "--lib", "--compiler", str(self.package))
        self.assertEqual(code, 101, out + err)
        self.assertIn(failure, err)
        self.assertIn("error: could not compile `tools`", err)
        self.assertIn("help: `extra_tools` is listed in Cargo.toml", err)
        self.assertNotIn("rattle_check", err)

    def test_watch_reports_a_library_error_and_cleans_up_after_failure(self):
        folder = self.new_library()
        seen = []

        def fail(job, command, *rest, **keywords):
            seen.append(command)
            return 1, "", "error: expected `u8`, found `bool`\n --> src/lib.rt:2:5\n"

        with mock.patch.object(m.Build, "run", fail), _cwd(folder):
            watch = m.Watch(self.namespace(), io.StringIO())
            watch.cycle()
        self.assertEqual([c[1] for c in seen], ["build"])
        self.assertEqual(watch.result.verdict, "refused")
        self.assertEqual(len(watch.result.errors), 1)
        self.assertEqual(watch.result.errors[0]["place"], ("src/lib.rt", 2, 5))
        self.assertFalse((folder / seen[0][seen[0].index("--output") + 1]).parent.exists())

    def test_a_success_status_without_the_program_is_not_a_library_check(self):
        folder = self.new_library()
        for kind in ("absent", "empty", "directory"):
            def incomplete(job, command):
                output = Path(command[command.index("--output") + 1])
                if kind == "empty":
                    output.touch()
                if kind == "directory":
                    output.mkdir()
                return 0, "", ""

            with self.subTest(kind), mock.patch.object(m.Build, "run", incomplete), _cwd(folder):
                code, out, err = run_cargo_rattle("check", "--compiler", str(self.package))
                self.assertNotEqual(code, 0)
                self.assertIn("made no program", out + err)

    def test_library_check_preserves_features_and_a_program_already_covers_its_dependencies(self):
        folder = self.new_library()
        manifest = folder / "Rattle.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["features"] = {"default": ["a"], "a": [], "b": []}
        data["crates"]["sample"] = {"path": "sample", "deps": ["std", "tools"]}
        manifest.write_text(json.dumps(data), encoding="utf-8")
        (folder / "sample/src").mkdir(parents=True)
        (folder / "sample/src/main.rt").write_text("fn main() {}\n", encoding="utf-8")
        seen = []
        args = ["--compiler", str(self.package), "--no-default-features", "-F", "b"]
        with mock.patch.object(m.Build, "run", fake_build(seen)), _cwd(folder):
            code, out, err = run_cargo_rattle("check", *args)
            self.assertEqual(code, 0, out + err)
            build, = [c for c in seen if c[1] == "build"]
            self.assertIn("sample", build)
            self.assertIn("tools/b", build)
            seen.clear()
            code, out, err = run_cargo_rattle("check", *args, "--lib", "--warnings", "allow")
        self.assertEqual(code, 0, out + err)
        build, = seen
        self.assertIn("tools/b", build)
        self.assertNotIn("tools/default", build)
        self.assertNotIn("sample/b", build)
        self.assertNotIn("--unchecked", build)

    def test_a_library_check_validates_sources_before_compiling_even_without_lints(self):
        folder = self.new_library()
        seen = []
        with mock.patch.object(m.Build, "run", fake_build(seen)), _cwd(folder), \
                mock.patch.object(m, "plain_sources", side_effect=SystemExit("invalid source")) as guard:
            code, out, err = run_cargo_rattle("check", "--lib", "--warnings", "allow", "--compiler", str(self.package))
        self.assertNotEqual(code, 0)
        self.assertIn("invalid source", err)
        self.assertEqual(guard.call_count, 1)
        self.assertEqual(seen, [])

    def mixed_project(self, separate):
        manifest = self.folder / "Rattle.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if separate:
            for name in ("used", "unused"):
                data["crates"][name] = {"path": name, "deps": ["std"]}
                (self.folder / name / "src").mkdir(parents=True)
            data["crates"]["hello"]["deps"].append("used")
            (self.folder / "used/src/lib.rt").write_text("pub fn n() -> u8 { 42 }\n", encoding="utf-8")
            (self.folder / "src/main.rt").write_text("fn main() -> u8 { used::n() }\n", encoding="utf-8")
            manifest.write_text(json.dumps(data), encoding="utf-8")
        source = "unused/src/lib.rt" if separate else "src/lib.rt"
        (self.folder / source).write_text("pub fn bug() -> u8 { false }\n", encoding="utf-8")

        def run(job, command, *rest, **keywords):
            if command[1] == "build" and any("=" + source + "," in word for word in command):
                return 1, "", "error: expected `u8`, found `bool`\n --> %s:1:22\n" % source
            return fake_build([])(job, command, *rest, **keywords)

        return run

    def test_check_finds_a_broken_second_library_that_the_program_does_not_use(self):
        with mock.patch.object(m.Build, "run", self.mixed_project(True)), _cwd(self.folder):
            for flags in ((), ("--lib",)):
                code, out, err = run_cargo_rattle("check", *flags, "--compiler", str(self.package))
                self.assertEqual(code, 101, out + err)
                self.assertIn("unused/src/lib.rt", err)
                # The temporary program checks one crate, or the entire package with --lib.
                name = "hello" if flags else "unused"
                self.assertIn("error: could not compile `%s`" % name, err)
            for command in ("check", "build"):
                code, out, err = run_cargo_rattle(command, "--bin", "hello", "--compiler", str(self.package))
                self.assertEqual(code, 0, out + err)
            code, out, err = run_cargo_rattle("build", "--compiler", str(self.package))
            self.assertEqual(code, 101, out + err)
            self.assertIn("unused/src/lib.rt", err)

    def test_build_makes_the_program_of_a_package_that_has_a_library_too(self):
        self.mixed_project(True)
        (self.folder / "unused/src/lib.rt").write_text("pub fn fine() -> u8 { 1 }\n", encoding="utf-8")
        seen = []
        with mock.patch.object(m.Build, "run", fake_build(seen)), _cwd(self.folder):
            code, out, err = run_cargo_rattle("build", "--compiler", str(self.package))
            self.assertEqual(code, 0, out + err)
            self.assertEqual(err.count("a library gets no file of its own on a Mac"), 1)
            self.assertNotIn("not there on a Mac yet", err)
            # One build of the program with the library that it uses, and one that checks the other library.
            builds = [" ".join(c) for c in seen if c[1] == "build"]
            self.assertEqual(len(builds), 2)
            self.assertIn("used=", builds[0])
            self.assertIn("unused=", builds[1])
            self.assertIn("rattle_check", builds[1])
            self.assertIn("note: `unused`: compiled with a temporary program", err)

    def test_a_good_main_does_not_hide_a_broken_lib_in_the_same_crate(self):
        with mock.patch.object(m.Build, "run", self.mixed_project(False)), _cwd(self.folder):
            for command in ("check", "build"):
                code, out, err = run_cargo_rattle(command, "--compiler", str(self.package))
                self.assertEqual(code, 101, out + err)
                self.assertIn("src/lib.rt", err)

    def test_build_compiles_a_package_that_is_only_a_library_and_says_that_it_wrote_no_file(self):
        folder = self.new_library()
        for flags in ((), ("--lib",), ("--release",)):
            seen = []
            with self.subTest(flags), mock.patch.object(m.Build, "run", fake_build(seen)), _cwd(folder):
                code, out, err = run_cargo_rattle("build", *flags, "--compiler", str(self.package))
                self.assertEqual(code, 0, out + err)
                build, = [c for c in seen if c[1] == "build"]
                self.assertIn("rattle_check", build)
                self.assertEqual("-O3" in build, flags == ("--release",))
                self.assertIn("note: `tools`: compiled with a temporary program that was then thrown away. Nothing "
                              "linked against it was written, and nothing is proved on a Mac", err)
                self.assertNotIn("its code is in the programs that use it", err)
                self.assertNotIn("not there on a Mac yet", err)
        left = sorted(p.name for p in (folder / "target").rglob("*") if p.is_file() and p.name.startswith(".library-"))
        self.assertEqual(left, [])

    def test_build_of_a_library_that_does_not_compile_fails_on_a_mac(self):
        folder = self.new_library()

        def run(job, command, *rest, **keywords):
            if command[1] == "build":
                return 1, "", "error: expected `u8`, found `bool`\n"
            return fake_build([])(job, command, *rest, **keywords)

        with mock.patch.object(m.Build, "run", run), _cwd(folder):
            code, out, err = run_cargo_rattle("build", "--compiler", str(self.package))
        self.assertEqual(code, 101, out + err)
        self.assertNotIn("thrown away", err)

    def test_test_release_is_refused_on_a_mac_and_says_what_to_do_instead(self):
        seen = []
        with mock.patch.object(m.Build, "run", fake_build(seen)), mock.patch.object(m, "_lacks_checks", lambda job: False), \
                _cwd(self.new_library()):
            code, out, err = run_cargo_rattle("test", "--release", "--compiler", str(self.package))
        self.assertNotEqual(code, 0)
        self.assertIn("leave out --release. The tests then run with the same checks, but without the optimizer",
                      out + err)
        self.assertEqual(seen, [])

    def test_a_shared_object_is_still_refused_on_a_mac_in_words(self):
        folder = self.new_library()
        seen = []
        with mock.patch.object(m.Build, "run", fake_build(seen)), _cwd(folder):
            code, out, err = run_cargo_rattle("build", "--shared", "--compiler", str(self.package))
        self.assertNotEqual(code, 0)
        self.assertIn("a shared object of a library (`--shared`) is not there on a Mac yet", out + err)
        self.assertEqual(seen, [])

    def test_watch_checks_as_check_does_and_says_nothing_is_proved(self):
        seen = []
        shown = io.StringIO()
        with mock.patch.object(m.Build, "run", fake_build(seen)), _cwd(self.folder):
            watch = m.Watch(self.namespace(), shown)
            watch.cycle()
        builds = [c for c in seen if c[1] == "build"]
        self.assertEqual(len(builds), 1)
        self.assertEqual(builds[0][1:3], ["build", "--unproved"])
        self.assertTrue(watch.result.ok, watch.result.problem)
        self.assertIsNone(watch.result.problem)
        self.assertNotIn("proved by", shown.getvalue())

    def test_the_note_after_a_check_says_where_proofs_are(self):
        self.assertIn("on x86-64 Linux", m.not_checked_note())


class OneStepCommandTests(Project):
    def test_contracts_and_try_say_that_they_are_not_on_a_mac_yet_and_run_no_compiler(self):
        (self.folder / "Cargo.toml").write_text('[package]\nname = "hello"\nversion = "0.1.0"\n', encoding="utf-8")
        for name in ("contracts", "try"):
            seen = []
            with self.subTest(name), mock.patch.object(m.Build, "run", fake_build(seen)), _cwd(self.folder):
                code, out, err = run_cargo_rattle(name, "--compiler", str(self.package))
                self.assertNotEqual(code, 0)
                self.assertIn("`cargo rattle %s` is not there on a Mac yet" % name, out + err)
                self.assertNotIn("`cargo rattle check`", out + err)
                self.assertNotIn("`watch`", out + err)
                self.assertEqual(seen, [])


class DocTestCommand(unittest.TestCase):
    def test_a_doc_test_on_a_mac_is_built_from_the_library_sources_for_arm64_macos(self):
        with tempfile.TemporaryDirectory() as tmp, on_a_mac(), mock.patch.object(m, "compiler_names", lambda: NAMES):
            compiler = Path(tmp) / "package"
            compiler.mkdir()
            _compiler(compiler)
            crates = {"tools": ("src/lib.rt", [])}
            command = m.build_command(compiler, crates, mock.Mock(crate="tools"), Path("example.rt"), Path("out"))
        self.assertEqual(command[1:6], ["build", "--unproved", "--target", "arm64-macos", "--crate-name"])
        self.assertNotIn("--baseline", command)
        std = [w for w in command if w.startswith("std=")][0]
        self.assertIn("library", std)
        self.assertEqual(std.count(","), 6)
        self.assertFalse(any(".rti" in w for w in command))

    def test_bench_on_a_mac_builds_the_program_and_not_a_linux_one(self):
        with tempfile.TemporaryDirectory() as tmp, on_a_mac(), mock.patch.object(m, "compiler_names", lambda: NAMES):
            package = Path(tmp)
            (package / "package" / "library" / "std" / "src").mkdir(parents=True)
            (package / "package" / "library" / "std" / "src" / "lib.rt").write_text("", encoding="utf-8")
            (package / "Rattle.json").write_text('{"name": "x", "version": "0.1.0", "crates": {}}', encoding="utf-8")
            args = mock.Mock(locked=False, sample_size=100, warm_up_time=0, bench=[], filter=None, no_run=True,
                             compiler=None, features=[], all_features=False, no_default_features=False)
            ran = []
            with mock.patch.object(m, "package_root", lambda _: package), \
                    mock.patch.object(m, "bench_targets", lambda _: [("sort", package / "benches" / "sort.rt")]), \
                    mock.patch.object(m, "doc_crates", lambda _: []), \
                    mock.patch.object(m, "find_compiler", lambda _: package / "package"), \
                    mock.patch.object(m, "_compiled",
                                      lambda command, processes=None:
                                      ran.append(command) or mock.Mock(returncode=0, stdout="")), \
                    mock.patch("builtins.print"):
                m.cmd_bench(args)
        self.assertEqual(ran[0][1:5], ["build", "--unproved", "--target", "arm64-macos"])

    def test_fuzz_still_says_no_on_a_mac(self):
        with on_a_mac(), self.assertRaises(SystemExit):
            m.app_command(Path("x"), {}, [], Path("e.rt"), Path("o"))


class DoctorTests(unittest.TestCase):
    def test_macos_14_is_an_error_that_names_macos_15(self):
        with mock.patch.object(m._platform, "system", return_value="Darwin"), \
                mock.patch.object(m._platform, "mac_ver", return_value=("14.6.1", ("", "", ""), "arm64")):
            status, label, detail, fix = m._doctor_check_os()
        self.assertEqual((status, label, detail), ("error", "macOS", "14.6.1"))
        self.assertIn("macOS 15", fix)

    def test_macos_15_and_27_are_fine(self):
        for version in ("15.0", "26.2", "27.0.1"):
            with mock.patch.object(m._platform, "system", return_value="Darwin"), \
                    mock.patch.object(m._platform, "mac_ver", return_value=(version, ("", "", ""), "arm64")):
                self.assertEqual(m._doctor_check_os()[0], "ok", version)

    def test_a_python_that_says_10_16_is_asked_again_and_is_not_blamed(self):
        done = subprocess.CompletedProcess([], 0, stdout="15.4\n", stderr="")
        with mock.patch.object(m._platform, "system", return_value="Darwin"), \
                mock.patch.object(m._platform, "mac_ver", return_value=("10.16", ("", "", ""), "arm64")), \
                mock.patch.object(m.subprocess, "run", return_value=done):
            self.assertEqual(m._doctor_check_os()[:3], ("ok", "macOS", "15.4"))
        with mock.patch.object(m._platform, "system", return_value="Darwin"), \
                mock.patch.object(m._platform, "mac_ver", return_value=("10.16", ("", "", ""), "arm64")), \
                mock.patch.object(m.subprocess, "run", side_effect=OSError("no sw_vers")):
            self.assertEqual(m._doctor_check_os()[0], "warning")

    def test_an_intel_mac_is_an_error_and_a_python_under_rosetta_is_told_apart(self):
        for translated, words in (("0", "Intel Mac"), ("1", "Rosetta")):
            done = subprocess.CompletedProcess([], 0, stdout=translated + "\n", stderr="")
            with mock.patch.object(m._platform, "machine", return_value="x86_64"), \
                    mock.patch.object(m._platform, "system", return_value="Darwin"), \
                    mock.patch.object(m.subprocess, "run", return_value=done):
                status, label, detail, fix = m._doctor_check_arch()
            self.assertEqual(status, "error")
            self.assertIn(words, detail + fix)

    def test_the_other_systems_are_unchanged(self):
        with mock.patch.object(m._platform, "machine", return_value="x86_64"), \
                mock.patch.object(m._platform, "system", return_value="Linux"):
            self.assertEqual(m._doctor_check_arch()[0], "ok")
        with mock.patch.object(m._platform, "system", return_value="Linux"):
            self.assertIsNone(m._doctor_check_mac_package(mock.Mock()))
            self.assertFalse(m._quarantined("/x"))

    def _mac_package(self, tmp, dylib=True):
        compiler = _compiler(tmp)
        if dylib:
            (Path(tmp) / "libantt_facade.dylib").write_bytes(b"x")
        return compiler

    def test_a_quarantined_compiler_is_an_error_with_the_one_line_that_mends_it(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(m._platform, "system", return_value="Darwin"):
            compiler = self._mac_package(tmp)
            marked = subprocess.CompletedProcess([], 0, stdout=b"0083;x;Safari;", stderr=b"")
            with mock.patch.object(m.subprocess, "run", return_value=marked) as run:
                status, label, detail, fix = m._doctor_check_mac_package(compiler)
                self.assertEqual(m._doctor_check_compiler_runs(compiler)[0], "skip")
            self.assertEqual(run.call_args[0][0][:3], ["/usr/bin/xattr", "-p", "com.apple.quarantine"])
            self.assertEqual((status, label), ("error", "Mac package"))
            # shlex.quote, so that a path with a space is pasteable: on Windows the backslashes
            # make it quote the path, and this used to expect it bare.
            self.assertIn("xattr -dr com.apple.quarantine %s" % shlex.quote(tmp), fix)

    def test_a_mark_on_the_library_alone_is_an_error_too(self):
        """The mark goes from the compiler alone with `xattr -d` and no `-r`."""
        def run(command, **_):
            return subprocess.CompletedProcess(command, 0 if Path(command[-1]).name in self.marked else 1, b"", b"")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(m._platform, "system", return_value="Darwin"), \
                mock.patch.object(m.subprocess, "run", run):
            compiler = self._mac_package(tmp)
            for self.marked, says in ((("libantt_facade.dylib",), "marked libantt_facade.dylib as"),
                                      (("rattle",), "marked the compiler as"),
                                      (("rattle", "libantt_facade.dylib"), "marked the compiler as")):
                status, _, detail, fix = m._doctor_check_mac_package(compiler)
                self.assertEqual(status, "error", detail)
                self.assertIn(says, detail)
                self.assertIn("xattr -dr com.apple.quarantine %s" % shlex.quote(tmp), fix)
                held = says.removeprefix("marked ").removesuffix(" as")
                self.assertEqual(m._doctor_check_compiler_runs(compiler)[::2],
                                 ("skip", "not tried: macOS holds %s back (see Mac package)" % held))

    def test_a_clean_package_is_ok_and_a_missing_library_is_an_error(self):
        clean = subprocess.CompletedProcess([], 1, stdout=b"", stderr=b"No such xattr")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(m._platform, "system", return_value="Darwin"), \
                mock.patch.object(m.subprocess, "run", return_value=clean):
            compiler = self._mac_package(tmp)
            self.assertEqual(m._doctor_check_mac_package(compiler)[0], "ok")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(m._platform, "system", return_value="Darwin"), \
                mock.patch.object(m.subprocess, "run", return_value=clean):
            compiler = self._mac_package(tmp, dylib=False)
            status, label, detail, fix = m._doctor_check_mac_package(compiler)
            self.assertEqual(status, "error")
            self.assertIn("libantt_facade.dylib", detail)


if __name__ == "__main__":
    unittest.main()
