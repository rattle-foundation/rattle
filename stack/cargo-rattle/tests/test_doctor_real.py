# Copyright 2026 Rattle Foundation
# SPDX-License-Identifier: Apache-2.0

"""More tests for `cargo rattle doctor`: each is a way that the first twelve checks said something false
or stopped with a traceback, found by running the command on real machines (no compiler, a compiler that
hangs or prints nothing, a folder that is gone, a console that is not UTF-8, a machine with little memory).

The trial package (a new package that is built, run and proved) starts this script again; the tests here
replace `_doctor_step` with a scripted answer, except the ones that run the real step with a stand-in
compiler.

Run: python3 -m unittest discover -s tests -p 'test_doctor_real.py' -v
"""

import argparse
import importlib.util
import io
import json
import os
import shlex
import sys
import tempfile
import time
import unittest
import unittest.mock as mock
from importlib.machinery import SourceFileLoader
from pathlib import Path

from test_cargo_rattle import cargo_rattle, interface_package
from test_doctor import _fake_compiler

POSIX = os.name != "nt"


class Machine:
    """Patches that make `_platform` and /proc/... say what a machine would."""

    @staticmethod
    def linux(machine="x86_64"):
        return (mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"),
                mock.patch.object(cargo_rattle._platform, "machine", return_value=machine))


class Avx2Tests(unittest.TestCase):
    def check(self, machine, cpuinfo):
        a, b = Machine.linux(machine)
        with a, b, mock.patch.object(Path, "read_text", return_value=cpuinfo):
            return cargo_rattle._doctor_check_avx2()

    def test_an_arm_processor_is_not_asked(self):
        """aarch64 has no avx2 flag, and no compiler package either: it is not an AVX2 error."""
        status, _, detail, _ = self.check("aarch64", "Features : fp asimd evtstrm\n")
        self.assertEqual(status, "skip")

    def test_only_the_flags_line_counts(self):
        """`avx2` in the name of the model is no flag."""
        status, _, _, remedy = self.check("x86_64", "model name : Foo avx2 Edition\nflags : fpu sse4_2 avx\n")
        self.assertEqual(status, "error")
        self.assertTrue(remedy)

    def test_a_flag_is_a_whole_word(self):
        status, _, _, _ = self.check("x86_64", "flags : fpu avx2_emulated\n")
        self.assertEqual(status, "error")
        status, _, _, _ = self.check("x86_64", "flags\t\t: fpu sse avx2 bmi\n")
        self.assertEqual(status, "ok")


class JsonTests(unittest.TestCase):
    def test_json_is_valid_on_a_console_that_cannot_show_a_letter(self):
        """A home folder with an umlaut, and an ASCII console: `backslashreplace` writes \\xfc, which is
        no JSON escape. The output has to stay JSON."""
        results = [("ok", "Home directory", "/home/j\u00fcrgen/.rattle", None)]
        raw = io.BytesIO()
        console = io.TextIOWrapper(raw, encoding="ascii", write_through=True)
        with mock.patch.object(cargo_rattle, "_run_doctor_checks", return_value=results), \
             mock.patch.object(sys, "stdout", console):
            cargo_rattle.cmd_doctor(argparse.Namespace(json=True, quick=True))
        data = json.loads(raw.getvalue().decode("ascii"))
        self.assertEqual(data["checks"][0]["detail"], "/home/j\u00fcrgen/.rattle")


class NoTracebackTests(unittest.TestCase):
    def run_checks(self, **patches):
        with mock.patch.object(cargo_rattle, "active_toolchain", return_value=None), \
             mock.patch.object(cargo_rattle, "_home", return_value=None):
            with mock.patch.object(cargo_rattle, "locate_compiler", **patches):
                return cargo_rattle._run_doctor_checks(quick=True)

    def test_a_folder_that_is_gone(self):
        """locate_compiler reads the current folder: when it was removed, that is an error line."""
        results = self.run_checks(side_effect=FileNotFoundError(2, "No such file or directory"))
        compiler = [r for r in results if r[1] == "Compiler"][0]
        self.assertEqual(compiler[0], "error")
        self.assertIn("No such file", compiler[3])
        self.assertIn("folder that exists", compiler[3])

    def test_a_folder_that_cannot_be_read(self):
        results = self.run_checks(side_effect=PermissionError(13, "Permission denied"))
        self.assertEqual([r for r in results if r[1] == "Compiler"][0][0], "error")

    def test_no_home_folder(self):
        """Path.home() raises RuntimeError when the system cannot say where home is."""
        results = self.run_checks(side_effect=RuntimeError("Could not determine home directory."))
        self.assertIn("home", [r for r in results if r[1] == "Compiler"][0][3])

    def test_the_toolchain_line_when_the_folder_is_gone(self):
        with mock.patch.object(cargo_rattle, "active_toolchain", side_effect=FileNotFoundError(2, "gone")):
            status, _, detail, remedy = cargo_rattle._doctor_check_toolchain(None)
        self.assertEqual(status, "error")
        self.assertIn("folder that exists", remedy)

    @unittest.skipUnless(POSIX, "Windows does not remove the folder that a program is in")
    def test_the_real_folder_removed_under_it(self):
        here = os.getcwd()
        base = tempfile.mkdtemp()
        gone = os.path.join(base, "gone")
        os.mkdir(gone)
        os.chdir(gone)
        try:
            os.rmdir(gone)
            with mock.patch.object(cargo_rattle, "_home", return_value=Path(base)), \
                 mock.patch.dict(os.environ, {"RATTLE_COMPILER": "", "PATH": ""}):
                results = cargo_rattle._run_doctor_checks(quick=True)
        finally:
            os.chdir(here)
            os.rmdir(base)
        self.assertEqual(len(results), 15)

    @interface_package()
    def test_the_standard_library_cannot_be_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp)
            with mock.patch.object(Path, "iterdir", side_effect=PermissionError(13, "Permission denied")):
                status, _, detail, remedy = cargo_rattle._doctor_check_stdlib(compiler)
        self.assertEqual(status, "error")
        self.assertIn("Permission denied", detail)
        self.assertTrue(remedy)


@mock.patch.object(cargo_rattle, "_quarantined", lambda path: False)
class CompilerAnswersTests(unittest.TestCase):
    def check(self, **run):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp)
            with mock.patch.object(cargo_rattle.subprocess, "run", **run):
                return cargo_rattle._doctor_check_compiler_runs(compiler)

    def test_a_compiler_that_prints_nothing(self):
        import subprocess
        status, _, detail, remedy = self.check(
            return_value=subprocess.CompletedProcess([], 0, stdout="", stderr=" \n"))
        self.assertEqual(status, "error")
        self.assertIn("nothing", detail)
        self.assertTrue(remedy)

    def test_a_compiler_that_cannot_start(self):
        status, _, detail, remedy = self.check(side_effect=OSError(8, "Exec format error"))
        self.assertEqual(status, "error")
        self.assertIn("Exec format error", detail)
        self.assertIn("rattle", remedy)


class EveryProblemHasAFixTests(unittest.TestCase):
    """The rule of the command: a line that is an error or a warning says the one thing to do."""

    @interface_package()
    @mock.patch.object(cargo_rattle, "_quarantined", lambda path: False)
    def problems(self):
        import subprocess
        out = []
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, crates=("core",))
            for fake in (subprocess.CompletedProcess([], 3, stdout="", stderr=""),
                         subprocess.CompletedProcess([], 0, stdout="", stderr="")):
                with mock.patch.object(cargo_rattle.subprocess, "run", return_value=fake):
                    out.append(cargo_rattle._doctor_check_compiler_runs(compiler))
            with mock.patch.object(cargo_rattle.subprocess, "run", side_effect=OSError("no")):
                out.append(cargo_rattle._doctor_check_compiler_runs(compiler))
            out.append(cargo_rattle._doctor_check_stdlib(compiler))
            with mock.patch.object(cargo_rattle, "IS_WINDOWS", False):
                out.append(cargo_rattle._doctor_check_prove_kit(compiler))
            with mock.patch.object(cargo_rattle._platform, "system", return_value="Plan9"):
                out.append(cargo_rattle._doctor_check_os())
            with mock.patch.object(cargo_rattle._platform, "machine", return_value="riscv64"):
                out.append(cargo_rattle._doctor_check_arch())
            with mock.patch.object(cargo_rattle, "_home", return_value=Path(tmp)), \
                 mock.patch.object(cargo_rattle.os, "access", return_value=False):
                out.append(cargo_rattle._doctor_check_home_dir())
            with mock.patch.object(cargo_rattle, "find_c_compiler", return_value=None), \
                 mock.patch.object(cargo_rattle, "IS_WINDOWS", False):
                out.append(cargo_rattle._doctor_check_c_compiler())
        a, b = Machine.linux()
        with a, b, mock.patch.object(Path, "read_text", return_value="flags : fpu\n"):
            out.append(cargo_rattle._doctor_check_avx2())
        return out

    def test_each_error_and_warning_has_a_remedy(self):
        found = [r for r in self.problems() if r[0] in ("error", "warning")]
        self.assertGreaterEqual(len(found), 9)
        for status, label, detail, remedy in found:
            self.assertTrue(remedy, "%s (%s) has no remedy" % (label, detail))

    def test_a_skip_with_a_note_shows_it_as_a_note(self):
        text = cargo_rattle._doctor_text([("skip", "Proof kit", "proofs need Linux", "use WSL")])
        self.assertIn("note: use WSL", text)
        self.assertNotIn("fix:", text)
        self.assertIn("All checks passed", text)


class ProofKitTests(unittest.TestCase):
    def test_a_kit_made_for_another_compiler_is_an_error(self):
        """Kit.load is what `prove` uses: a kit that only has a KIT.json file is not a kit."""
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, with_prove_kit=True)
            (Path(tmp) / "prove" / "KIT.json").write_text(
                json.dumps({"format": cargo_rattle.KIT_FORMAT, "files": {}, "compiler_sha256": "0" * 64}),
                encoding="utf-8")
            with interface_package():
                status, _, detail, remedy = cargo_rattle._doctor_check_prove_kit(compiler)
        self.assertEqual(status, "error")
        self.assertIn("another compiler", detail)
        self.assertTrue(remedy)

    def test_a_kit_with_garbage_in_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, with_prove_kit=True)
            for windows in (False, True):
                with self.subTest(windows=windows), interface_package(windows=windows):
                    status, _, detail, _ = cargo_rattle._doctor_check_prove_kit(compiler)
                    self.assertEqual(status, "error")  # the file is `{}`


class MemoryTests(unittest.TestCase):
    def check(self, meminfo, cgroup=None):
        def read(path, *a, **k):
            if str(path).replace("\\", "/") == "/proc/meminfo":
                return meminfo
            if cgroup is not None and str(path).replace("\\", "/") == "/sys/fs/cgroup/memory.max":
                return cgroup[0]
            if cgroup is not None and str(path).replace("\\", "/") == "/sys/fs/cgroup/memory.current":
                return cgroup[1]
            raise FileNotFoundError(str(path))
        a, b = Machine.linux()
        with a, b, mock.patch.object(Path, "read_text", autospec=True, side_effect=read):
            return cargo_rattle._doctor_check_memory()

    GIB = 1 << 20  # in kB

    def info(self, total, free):
        return "MemTotal: %d kB\nMemAvailable: %d kB\n" % (total * self.GIB, free * self.GIB)

    def test_four_gib_is_enough(self):
        status, _, detail, remedy = self.check(self.info(4, 3))
        self.assertEqual(status, "ok")
        self.assertIn("3.0GiB free of 4.0GiB: enough to prove a new program, not one that serves", detail)

    def test_less_than_the_smallest_proof_needs(self):
        """The figure comes from _PROOF_PEAK_GIB, not from a number written here: this sentence
        said 1.2 GiB while a killed trial said 1.15, which is what review found."""
        status, _, _, remedy = self.check(self.info(4, 1))
        self.assertEqual(status, "warning")
        self.assertIn("%.2f GiB" % cargo_rattle._PROOF_PEAK_GIB, remedy)
        self.assertNotIn("1.2 GiB", remedy)

    def test_a_limit_of_the_container_counts(self):
        status, _, detail, _ = self.check(self.info(64, 60), cgroup=(str(512 << 20), str(100 << 20)))
        self.assertEqual(status, "warning")
        self.assertIn("412.0MiB free of 512.0MiB", detail)

    def test_the_file_cache_of_a_container_is_not_used_memory(self):
        """memory.current counts the cache of files that were read, which a program can take back."""
        def read(path, *a, **k):
            name = str(path).replace("\\", "/")
            return {"/proc/meminfo": self.info(64, 60), "/sys/fs/cgroup/memory.max": str(4 << 30),
                    "/sys/fs/cgroup/memory.current": str(3 << 30),
                    "/sys/fs/cgroup/memory.stat": "anon %d\ninactive_file %d\nactive_file %d\n"
                    % (1 << 29, 2 << 30, 1 << 29)}[name]
        a, b = Machine.linux()
        with a, b, mock.patch.object(Path, "read_text", autospec=True, side_effect=read):
            status, _, detail, _ = cargo_rattle._doctor_check_memory()
        self.assertEqual(status, "ok")
        self.assertIn("3.5GiB free of 4.0GiB", detail)

    def test_no_limit_is_written_max(self):
        status, _, detail, _ = self.check(self.info(8, 6), cgroup=("max\n", "0\n"))
        self.assertEqual(status, "ok")
        self.assertIn("and one that serves with `server` (about 6 GiB)", detail)

    def test_not_linux_is_not_measured(self):
        with mock.patch.object(cargo_rattle._platform, "system", return_value="Darwin"):
            self.assertEqual(cargo_rattle._doctor_check_memory()[0], "skip")


class StepEnvironmentTests(unittest.TestCase):
    def test_the_trial_keeps_no_proof_cache_of_its_temporary_folder(self):
        seen = {}

        class Started:
            pid, returncode = 1, 0

            def communicate(self, timeout=None):
                return b"", b""

        def popen(command, **how):
            seen.update(how["env"])
            return Started()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(cargo_rattle, "_start_in_job", popen):
            cargo_rattle._doctor_step(["prove"], Path(tmp), _fake_compiler(tmp))
        self.assertEqual(seen.get("CARGO_RATTLE_PROVE_CACHE"), "0")

    def test_the_trial_keeps_no_record_of_its_proof_in_the_users_folder(self):
        """`prove` keeps a record for `status` of every proof, and nothing would remove the trial's."""
        seen = {}

        class Started:
            pid, returncode = 1, 0

            def communicate(self, timeout=None):
                return b"", b""

        def popen(command, **how):
            home = how["env"][cargo_rattle.RECORD_HOME_ENV]
            seen.update(home=home, existed=os.path.isdir(home))
            return Started()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {cargo_rattle.RECORD_HOME_ENV: "/users/own"}), \
                mock.patch.object(cargo_rattle, "_start_in_job", popen):
            cargo_rattle._doctor_step(["prove"], Path(tmp), _fake_compiler(tmp))
        self.assertNotEqual(seen["home"], "/users/own")
        self.assertTrue(seen["existed"] and os.path.isabs(seen["home"]))
        self.assertFalse(os.path.exists(seen["home"]))  # and it is gone when the step is


class TrialTests(unittest.TestCase):
    """_doctor_trial with the steps answered by a script: (status, line, output, seconds)."""

    def trial(self, answers, windows=False, kit=False):
        steps = []

        def step(args, cwd, compiler):
            steps.append(args[0])
            return answers.get(args[0], (0, "", "", 1.0))
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, with_prove_kit=kit)
            with mock.patch.object(cargo_rattle, "_doctor_step", side_effect=step), \
                 mock.patch.object(cargo_rattle, "_tables_in_memory", return_value=None), \
                 interface_package(windows=windows):
                return cargo_rattle._doctor_trial(compiler), steps

    RUN = (0, "", "Hello, Rattle! Twice 21 is 42.\n", 0.2)

    def test_it_builds_runs_and_proves_in_that_order(self):
        results, steps = self.trial({"run": self.RUN})
        self.assertEqual(steps, ["new", "build", "run", "prove"])
        self.assertEqual([r[0] for r in results], ["ok", "ok"])

    def test_a_program_that_prints_garbage_is_no_pass(self):
        results, steps = self.trial({"run": (0, "", "@@@\n", 0.2)})
        self.assertEqual(results[0][0], "error")
        self.assertIn("@@@", results[0][2])
        self.assertNotIn("prove", steps)

    def test_a_failed_build_stops_the_trial(self):
        results, steps = self.trial({"build": (1, "error: expected `u8`", "", 0.2)})
        self.assertEqual(steps, ["new", "build"])
        self.assertEqual(results[0][0], "error")
        self.assertIn("build failed: error: expected `u8`", results[0][2])
        self.assertIn("noexec", results[0][3])
        self.assertEqual(results[1][0], "skip")

    def test_a_hang_has_no_status(self):
        results, _ = self.trial({"build": (None, "it took more than 180 seconds", "", 180.0)})
        self.assertEqual(results[0][0], "error")
        self.assertIn("it took more than 180 seconds", results[0][2])
        self.assertNotIn("failed", results[0][2])

    def test_a_killed_proof_is_a_lack_of_memory(self):
        said = "error: the theorem of `hello` crashed (signal: 9, SIGKILL)"
        results, _ = self.trial({"run": self.RUN, "prove": (102, said, "", 14.0)})
        self.assertEqual(results[0][0], "ok")
        self.assertEqual(results[1][0], "error")
        self.assertIn("lack of memory", results[1][3])

    def mac_trial(self, answers):
        """The same as `trial`, but with the Mac flag set, which is what `interface_package` turns
        off so that the rest of these tests model Linux on whatever host they run on."""
        steps = []

        def step(args, cwd, compiler):
            steps.append(args[0])
            return answers.get(args[0], (0, "", "", 1.0))
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp)
            with mock.patch.object(cargo_rattle, "_doctor_step", side_effect=step), \
                 mock.patch.multiple(cargo_rattle, IS_MAC=True, IS_WINDOWS=False):
                return cargo_rattle._doctor_trial(compiler), steps

    def test_a_killed_step_on_a_mac_names_the_signature_beside_the_memory(self):
        """macOS answers a binary whose signature does not match its pages with the same signal 9 as
        the out-of-memory killer, so this check cannot tell them apart and must not pick one.
        Measured on an M1 Pro: with the signature removed the compiler is killed at once with
        returncode -9; the memory was not the reason."""
        said = "error: `hello` crashed (signal: 9, SIGKILL)"
        (results, _) = self.mac_trial({"build": (137, said, "", 2.0)})
        self.assertEqual(results[0][0], "error")
        remedy = results[0][3]
        self.assertIn("signature", remedy)
        self.assertIn("memory", remedy)
        self.assertIn("codesign -v", remedy)

    def test_the_signature_advice_does_not_name_one_codesign_answer(self):
        """`codesign -v` has two ways of saying the signature is wrong, and this check can produce
        either. Measured on an M1 Pro: a signature removed gives "code object is not signed at all"
        (exit 1), one altered after signing gives "invalid signature". The sentence used to name
        only the second, which sent the first -- the case the description measured -- to the memory
        advice instead. Both answers are written out here, not read from the code."""
        said = cargo_rattle._KILLED_ON_MAC
        self.assertIn("if it reports any problem", said)
        self.assertNotIn("invalid signature", said)
        self.assertNotIn("not signed at all", said)

    def test_the_mac_remedy_quotes_the_compiler_path(self):
        """`codesign -v <path>` is meant to be pasted, so a space must not split it."""
        steps = []

        def step(args, cwd, compiler):
            steps.append(args[0])
            return {"build": (137, "signal: 9, SIGKILL", "", 2.0)}.get(args[0], (0, "", "", 1.0))
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "My Tools"
            folder.mkdir()
            compiler = _fake_compiler(folder)
            with mock.patch.object(cargo_rattle, "_doctor_step", side_effect=step), \
                 mock.patch.multiple(cargo_rattle, IS_MAC=True, IS_WINDOWS=False):
                results = cargo_rattle._doctor_trial(compiler)
        command = results[0][3].split("`")[1]
        # The library is signed on its own, so codesign on the program alone is quiet when the
        # library is the damaged file. Review found that, and both are named now.
        self.assertEqual(shlex.split(command),
                         ["codesign", "-v", str(compiler.exe),
                          str(compiler.exe.parent / "libantt_facade.dylib")])

    def test_off_a_mac_a_killed_step_still_speaks_only_of_memory(self):
        """The control: the second cause is a Mac one, and naming it on Linux would be noise."""
        said = "error: `hello` crashed (signal: 9, SIGKILL)"
        results, _ = self.trial({"build": (137, said, "", 2.0)})
        self.assertEqual(results[0][0], "error")
        self.assertIn("lack of memory", results[0][3])
        self.assertNotIn("signature", results[0][3])

    def test_a_failed_proof(self):
        results, _ = self.trial({"run": self.RUN, "prove": (1, "error: no proof", "", 3.0)})
        self.assertEqual(results[1][0], "error")
        self.assertIn("cargo rattle prove", results[1][3])

    def test_a_full_temporary_folder_is_named(self):
        said = "error: can't write /tmp/x/hello.theorem: No space left on device (os error 28)"
        results, _ = self.trial({"run": self.RUN, "prove": (101, said, "", 3.0)})
        self.assertIn("TMPDIR", results[1][3])

    def test_no_home_names_what_to_set(self):
        # test_cargo_rattle puts a folder of its own in place of `_toolchains_home`, so the program is read anew.
        loader = SourceFileLoader("cargo_rattle_anew", str(Path(__file__).resolve().parent.parent / "cargo-rattle"))
        anew = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(anew)
        with mock.patch.object(anew.Path, "home", side_effect=RuntimeError("Could not determine it.")), \
             mock.patch.object(anew, "die", side_effect=SystemExit) as die, self.assertRaises(SystemExit):
            anew._toolchains_home()
        self.assertIn("Set HOME", die.call_args[0][0])

    def test_on_windows_the_proof_is_left_out_only_where_there_is_no_kit(self):
        results, steps = self.trial({"run": self.RUN}, windows=True)
        self.assertEqual(steps, ["new", "build", "run"])
        self.assertEqual([r[0] for r in results], ["ok", "skip"])
        self.assertIn("no proof kit", results[1][2])  # where to get one is said once, under `Proof kit`
        results, steps = self.trial({"run": self.RUN}, windows=True, kit=True)
        self.assertEqual(steps, ["new", "build", "run", "prove"])
        self.assertEqual([r[0] for r in results], ["ok", "ok"])

    def test_no_temporary_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp)
            with mock.patch.object(cargo_rattle.tempfile, "TemporaryDirectory",
                                   side_effect=FileNotFoundError("No usable temporary directory found")):
                results = cargo_rattle._doctor_trial(compiler)
        self.assertEqual(results[0][0], "error")
        self.assertIn("TMPDIR", results[0][3])

    def test_quick_and_a_missing_compiler_run_no_trial(self):
        with mock.patch.object(cargo_rattle, "_doctor_trial") as trial, \
             mock.patch.object(cargo_rattle, "locate_compiler", return_value=None), \
             mock.patch.object(cargo_rattle, "active_toolchain", return_value=None):
            for quick in (True, False):
                results = cargo_rattle._run_doctor_checks(quick=quick)
                self.assertEqual([r[0] for r in results[-2:]], ["skip", "skip"])
        trial.assert_not_called()

    def test_a_broken_compiler_gets_no_trial(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, crates=("core",))
            with mock.patch.object(cargo_rattle, "_doctor_trial") as trial, \
                 mock.patch.object(cargo_rattle, "locate_compiler", return_value=compiler), \
                 mock.patch.object(cargo_rattle, "active_toolchain", return_value=None):
                cargo_rattle._run_doctor_checks()
        trial.assert_not_called()


@unittest.skipUnless(POSIX, "the stand-in compiler is a shell script")
class RealStepTests(unittest.TestCase):
    """_doctor_step starts this script for real, with a stand-in for the compiler."""

    def setUp(self):
        self.enterContext(mock.patch.dict(os.environ, RATTLE_STD=""))
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp, ignore_errors=True))

    def compiler(self, body):
        folder = self.tmp / "pkg"
        # _doctor_step starts another Python, which reads the host's actual package layout.
        marker = folder / ("library/std/src/lib.rt" if sys.platform == "darwin" else "std/std.rti")
        marker.parent.mkdir(parents=True)
        marker.write_text("", encoding="utf-8")
        exe = folder / "rattle"
        exe.write_text('#!/bin/sh\nif [ "$1" = --version ]; then exit 0; fi\n' + body, encoding="utf-8")
        exe.chmod(0o755)
        return cargo_rattle.Compiler(exe, folder / cargo_rattle._std_name())

    def test_new_makes_the_package(self):
        compiler = self.compiler("exit 0\n")
        status, _, _, _ = cargo_rattle._doctor_step(["new", "hello"], self.tmp, compiler)
        self.assertEqual(status, 0)
        self.assertTrue((self.tmp / "hello" / "Rattle.json").is_file())

    def test_a_compiler_that_hangs_is_stopped_with_what_it_started(self):
        marker = self.tmp / "started"
        compiler = self.compiler("echo $$ > %s\nsleep 60\n" % shlex.quote(str(marker)))
        cargo_rattle._doctor_step(["new", "hello"], self.tmp, compiler)
        # The step's limit also counts the start of this script, which on a busy machine alone takes over
        # 3 seconds: the step was then stopped before there was any compiler. So the limit starts here
        # when the compiler has said who it is.
        communicate = cargo_rattle.subprocess.Popen.communicate

        def once_the_compiler_runs(proc, input=None, timeout=None):
            end = time.monotonic() + 60  # no compiler by then: the asserts below say so
            while (timeout is not None and proc.poll() is None and time.monotonic() < end
                   and not (marker.is_file() and marker.read_text().endswith("\n"))):
                time.sleep(0.05)
            return communicate(proc, input, timeout)

        with mock.patch.object(cargo_rattle, "_DOCTOR_SECONDS", 3), mock.patch.object(
                cargo_rattle.subprocess.Popen, "communicate", once_the_compiler_runs):
            status, said, _, seconds = cargo_rattle._doctor_step(["build"], self.tmp / "hello", compiler)
        self.assertIsNone(status)
        self.assertLess(seconds, 30)
        pid = int(marker.read_text().strip())
        gone = False
        for _ in range(50):
            try:
                os.kill(pid, 0)
            except OSError:
                gone = True
                break
            time.sleep(0.1)
        self.assertTrue(gone, "the compiler that hangs is still running")

    def test_a_compiler_that_fails_says_why(self):
        compiler = self.compiler("echo 'error: planted' >&2\nexit 3\n")
        cargo_rattle._doctor_step(["new", "hello"], self.tmp, compiler)
        status, said, _, _ = cargo_rattle._doctor_step(["build"], self.tmp / "hello", compiler)
        self.assertNotEqual(status, 0)
        self.assertIn("could not compile `hello`", said)


if __name__ == "__main__":
    unittest.main()
