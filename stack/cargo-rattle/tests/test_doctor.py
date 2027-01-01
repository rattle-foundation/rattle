# Copyright 2026 Rattle Foundation
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle doctor`.

Each check is tested in isolation with mocks, then the full command is run
through ``run_cargo_rattle`` for text output, JSON output, the error exit
code, and the success path.

Run: python3 -m unittest discover -s tests -p 'test_doctor.py' -v
"""

import contextlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from test_cargo_rattle import cargo_rattle, interface_package, run_cargo_rattle


def _links_work():
    """Windows refuses a symlink to a normal user without developer mode, and os.symlink is there
    either way, so asking for the attribute is not enough: make one and see."""
    with tempfile.TemporaryDirectory() as tmp:
        try:
            os.symlink(os.path.join(tmp, "nowhere"), os.path.join(tmp, "link"))
        except (OSError, NotImplementedError, AttributeError):
            return False
    return True

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _fake_compiler(tmp, *, with_std=True, crates=("core", "alloc", "std"),
                   with_prove_kit=False):
    """Create a fake compiler tree under *tmp* and return a Compiler."""
    exe = Path(tmp) / ("rattle.exe" if cargo_rattle.IS_WINDOWS else "rattle")
    exe.write_bytes(b"#!/bin/sh\nexit 0\n")
    exe.chmod(0o755)
    std = Path(tmp) / "std"
    std.mkdir(exist_ok=True)
    if with_std:
        for name in crates:
            (std / (name + ".rti")).write_text("", encoding="utf-8")
    if with_prove_kit:
        prove = Path(tmp) / "prove"
        prove.mkdir(exist_ok=True)
        (prove / "KIT.json").write_text("{}", encoding="utf-8")
    return cargo_rattle.Compiler(exe, std)


def _doctor_results(**overrides):
    """Return a list of 15 (status, label, detail, remedy) tuples that look
    like an all-ok run, with any *overrides* patched in by label name.

    Use ``_doctor_results(Python=("error", "Python", "3.9", "install 3.11+"))``
    to override a single check.
    """
    defaults = [
        ("ok", "Python", "3.12.0", None),
        ("ok", "macOS", "15.2", None),
        ("ok", "Architecture", "x86_64", None),
        ("ok", "Compiler", "/usr/local/bin/rattle", None),
        ("ok", "Compiler runs", "exit 0", None),
        ("ok", "Standard library", "3 crates in /usr/local/std", None),
        ("ok", "Proof kit", "/usr/local/prove", None),
        ("ok", "Memory", "5.0GiB free of 8.0GiB", None),
        ("skip", "AVX2", "not Linux", None),
        ("ok", "C compiler", "clang 16.0", None),
        ("ok", "AnTT", "/usr/local/bin/antt", None),
        ("ok", "Toolchain", "stable (default)", None),
        ("ok", "Home directory", "/Users/x/.rattle", None),
        ("ok", "Trial build", "a new package built and ran", None),
        ("ok", "Trial proof", "a new package was proved in 12 s", None),
    ]
    result = []
    for status, label, detail, remedy in defaults:
        if label in overrides:
            result.append(overrides[label])
        else:
            result.append((status, label, detail, remedy))
    return result


def _can_chmod_restrict():
    """Return False if chmod 0o444 would not actually restrict writes
    (running as root, or on Windows where POSIX bits don't apply)."""
    if os.name == "nt":
        return False
    return os.getuid() != 0


# ---------------------------------------------------------------------------
# Individual check tests
# ---------------------------------------------------------------------------

class DoctorCheckPythonTests(unittest.TestCase):
    """_doctor_check_python: always ok (old Python never reaches doctor)."""

    def test_current_python_is_ok(self):
        status, label, detail, remedy = cargo_rattle._doctor_check_python()
        self.assertEqual(status, "ok")
        self.assertEqual(label, "Python")
        self.assertIn(str(sys.version_info.major), detail)
        self.assertIsNone(remedy)


class DoctorCheckOsTests(unittest.TestCase):
    """_doctor_check_os: reports the platform."""

    def test_darwin(self):
        with mock.patch.object(cargo_rattle._platform, "system", return_value="Darwin"):
            with mock.patch.object(cargo_rattle._platform, "mac_ver",
                                   return_value=("15.2", ("", "", ""), "")):
                status, label, detail, _ = cargo_rattle._doctor_check_os()
        self.assertEqual(status, "ok")
        self.assertEqual(label, "macOS")
        self.assertIn("15.2", detail)

    def test_linux(self):
        with mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"):
            with mock.patch.object(cargo_rattle._platform, "freedesktop_os_release",
                                   return_value={"NAME": "Ubuntu", "VERSION_ID": "24.04"}):
                status, label, detail, _ = cargo_rattle._doctor_check_os()
        self.assertEqual(status, "ok")
        self.assertEqual(label, "Linux")
        self.assertIn("Ubuntu", detail)

    def test_linux_no_os_release(self):
        with mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"), \
             mock.patch.object(cargo_rattle._platform, "freedesktop_os_release",
                               side_effect=OSError("not available")), \
             mock.patch.object(cargo_rattle._platform, "release", return_value="6.8.0-50-generic"):
            status, label, detail, _ = cargo_rattle._doctor_check_os()
        self.assertEqual(status, "ok")
        self.assertEqual(label, "Linux")
        self.assertIn("6.8.0", detail)

    def test_windows(self):
        with mock.patch.object(cargo_rattle._platform, "system", return_value="Windows"):
            with mock.patch.object(cargo_rattle._platform, "version", return_value="10.0.22631"):
                status, label, detail, _ = cargo_rattle._doctor_check_os()
        self.assertEqual(status, "ok")
        self.assertEqual(label, "Windows")
        self.assertIn("10.0", detail)

    def test_unknown_os(self):
        with mock.patch.object(cargo_rattle._platform, "system", return_value="FreeBSD"):
            status, label, detail, _ = cargo_rattle._doctor_check_os()
        self.assertEqual(status, "warning")
        self.assertIn("untested", detail)


class DoctorCheckArchTests(unittest.TestCase):
    """_doctor_check_arch: normalises the CPU name."""

    def test_x86_64(self):
        with mock.patch.object(cargo_rattle._platform, "machine", return_value="x86_64"), \
             mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"):
            status, _, detail, remedy = cargo_rattle._doctor_check_arch()
        self.assertEqual(status, "ok")
        self.assertEqual(detail, "x86_64")
        self.assertIsNone(remedy)

    def test_amd64_normalised(self):
        with mock.patch.object(cargo_rattle._platform, "machine", return_value="AMD64"), \
             mock.patch.object(cargo_rattle._platform, "system", return_value="Windows"):
            status, _, detail, _ = cargo_rattle._doctor_check_arch()
        self.assertEqual(status, "ok")
        self.assertEqual(detail, "x86_64")

    def test_arm64_macos(self):
        with mock.patch.object(cargo_rattle._platform, "machine", return_value="arm64"), \
             mock.patch.object(cargo_rattle._platform, "system", return_value="Darwin"):
            status, _, detail, remedy = cargo_rattle._doctor_check_arch()
        self.assertEqual(status, "ok")
        self.assertEqual(detail, "arm64")
        self.assertIsNone(remedy)

    def test_arm64_linux_warns(self):
        """arm64 Linux has no compiler package — this should be a warning."""
        with mock.patch.object(cargo_rattle._platform, "machine", return_value="aarch64"), \
             mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"):
            status, _, detail, remedy = cargo_rattle._doctor_check_arch()
        self.assertEqual(status, "warning")
        self.assertEqual(detail, "arm64")
        self.assertIn("#31", remedy)

    def test_aarch64_normalised(self):
        with mock.patch.object(cargo_rattle._platform, "machine", return_value="aarch64"), \
             mock.patch.object(cargo_rattle._platform, "system", return_value="Darwin"):
            status, _, detail, _ = cargo_rattle._doctor_check_arch()
        self.assertEqual(status, "ok")
        self.assertEqual(detail, "arm64")

    def test_unknown_arch(self):
        with mock.patch.object(cargo_rattle._platform, "machine", return_value="riscv64"):
            status, _, detail, _ = cargo_rattle._doctor_check_arch()
        self.assertEqual(status, "warning")
        self.assertIn("untested", detail)


class DoctorCheckCompilerTests(unittest.TestCase):
    """_doctor_check_compiler: reports a Compiler or its absence."""

    def test_compiler_found(self):
        fake = cargo_rattle.Compiler(Path("/usr/local/bin/rattle"), Path("/usr/local/std"))
        status, _, detail, remedy = cargo_rattle._doctor_check_compiler(fake)
        self.assertEqual(status, "ok")
        self.assertIn("rattle", detail)
        self.assertIsNone(remedy)

    def test_compiler_not_found(self):
        with mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"), \
             mock.patch.object(cargo_rattle._platform, "machine", return_value="x86_64"):
            status, _, detail, remedy = cargo_rattle._doctor_check_compiler(None)
        self.assertEqual(status, "error")
        self.assertIn("not found", detail)
        self.assertIn(cargo_rattle._INSTALL_URL, remedy)

    def test_compiler_not_found_on_mac(self):
        with mock.patch.object(cargo_rattle._platform, "system", return_value="Darwin"):
            status, _, detail, remedy = cargo_rattle._doctor_check_compiler(None)
        self.assertEqual(status, "error")
        self.assertIn("rattle-aarch64-macos.tar.gz", remedy)
        self.assertIn(cargo_rattle._INSTALL_URL, remedy)

    def test_compiler_not_found_on_arm64_linux(self):
        """arm64 Linux gets a specific message, not 'download the compiler'."""
        with mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"), \
             mock.patch.object(cargo_rattle._platform, "machine", return_value="aarch64"):
            status, _, detail, remedy = cargo_rattle._doctor_check_compiler(None)
        self.assertEqual(status, "error")
        self.assertIn("#31", remedy)
        self.assertNotIn("download the compiler", remedy)

    def test_compiler_error_from_die(self):
        """When locate_compiler die()s, the message is shown."""
        msg = "cargo rattle: the toolchain nightly is not installed"
        status, _, detail, remedy = cargo_rattle._doctor_check_compiler(None, msg)
        self.assertEqual(status, "error")
        self.assertEqual(detail, "configuration error")
        self.assertEqual(remedy, msg)


# The answer to --help is not also the answer to xattr (tested in test_macos_check.py).
@mock.patch.object(cargo_rattle, "_quarantined", lambda path: False)
class DoctorCheckCompilerRunsTests(unittest.TestCase):
    """_doctor_check_compiler_runs: runs --help on the compiler."""

    def test_no_compiler_skips(self):
        status, _, detail, _ = cargo_rattle._doctor_check_compiler_runs(None)
        self.assertEqual(status, "skip")

    def test_compiler_works(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp)
            done = subprocess.CompletedProcess([], 0, stdout="usage: rattle STEP\n", stderr="")
            with mock.patch.object(cargo_rattle.subprocess, "run", return_value=done):
                status, _, detail, remedy = cargo_rattle._doctor_check_compiler_runs(compiler)
        self.assertEqual(status, "ok")
        self.assertIn("exit 0", detail)
        self.assertIsNone(remedy)

    def test_compiler_bad_exit(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp)
            done = subprocess.CompletedProcess([], 42, stdout="", stderr="")
            with mock.patch.object(cargo_rattle.subprocess, "run", return_value=done):
                status, _, detail, _ = cargo_rattle._doctor_check_compiler_runs(compiler)
        self.assertEqual(status, "error")
        self.assertIn("42", detail)

    def test_a_compiler_that_a_signal_ends_is_worded_and_the_lack_of_avx2_named(self):
        for avx2, says in (("error", "AVX2"), ("ok", "unpack the compiler package again")):
            with self.subTest(avx2=avx2), tempfile.TemporaryDirectory() as tmp:
                compiler = _fake_compiler(tmp)
                done = subprocess.CompletedProcess([], -4, stdout="", stderr="")
                with mock.patch.object(cargo_rattle.subprocess, "run", return_value=done), \
                        mock.patch.object(cargo_rattle, "_doctor_check_avx2", return_value=(avx2, "AVX2", "", None)):
                    status, _, detail, remedy = cargo_rattle._doctor_check_compiler_runs(compiler)
            self.assertEqual((status, detail), ("error", "signal: 4, SIGILL"))
            self.assertIn(says, remedy)
            self.assertEqual("AVX2" in remedy, avx2 == "error")

    def test_compiler_timeout(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp)
            with mock.patch.object(cargo_rattle.subprocess, "run",
                                   side_effect=subprocess.TimeoutExpired("rattle", 10)):
                status, _, detail, _ = cargo_rattle._doctor_check_compiler_runs(compiler)
        self.assertEqual(status, "error")


@interface_package()
class DoctorCheckStdlibTests(unittest.TestCase):
    """_doctor_check_stdlib: looks for core.rti, alloc.rti, std.rti."""

    def test_no_compiler_skips(self):
        status, _, _, _ = cargo_rattle._doctor_check_stdlib(None)
        self.assertEqual(status, "skip")

    def test_full_stdlib(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, with_std=True)
            status, _, detail, _ = cargo_rattle._doctor_check_stdlib(compiler)
        self.assertEqual(status, "ok")
        self.assertIn("3 crates", detail)

    def test_missing_crate(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, with_std=True, crates=("core",))
            status, _, detail, _ = cargo_rattle._doctor_check_stdlib(compiler)
        self.assertEqual(status, "error")
        self.assertIn("alloc", detail)
        self.assertIn("std", detail)

    def test_no_stdlib_at_all(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, with_std=False)
            status, _, detail, _ = cargo_rattle._doctor_check_stdlib(compiler)
        self.assertEqual(status, "error")
        self.assertIn("core", detail)

    def test_stdlib_permission_denied_returns_error_not_crash(self):
        """On Python 3.13 and before, a folder that cannot be searched makes Path.is_file() raise PermissionError."""
        _real = Path.is_file

        def locked(self):
            if "std" in self.parts[-2:]:
                raise PermissionError(13, "Permission denied", str(self))
            return _real(self)
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, with_std=True)
            with mock.patch.object(Path, "is_file", locked):
                status, _, detail, remedy = cargo_rattle._doctor_check_stdlib(compiler)
        self.assertEqual(status, "error")
        self.assertIn("Permission denied", detail)
        self.assertIsNotNone(remedy)

    def test_stdlib_listdir_oserror_uses_fallback_count(self):
        """When os.listdir raises OSError, the crate count falls back to 3."""
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, with_std=True)
            with mock.patch("os.listdir", side_effect=OSError("Permission denied")):
                status, _, detail, _ = cargo_rattle._doctor_check_stdlib(compiler)
        self.assertEqual(status, "ok")
        self.assertIn("3 crates", detail)


class DoctorTrialTests(unittest.TestCase):
    @unittest.skipIf(cargo_rattle.IS_MAC, "doctor tries no proof on a Mac: `prove` does not run there")
    def test_a_proof_names_its_target_on_windows(self):
        """There the package was built as an `.exe`, and no proof is about that."""
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, with_prove_kit=True)
            for windows, said in ((True, "a new package was proved for x86_64-linux, not for Windows in 3 s"), (False, "a new package was proved in 3 s")):
                with self.subTest(windows=windows), mock.patch.object(cargo_rattle, "IS_WINDOWS", windows), \
                        mock.patch.object(cargo_rattle, "_tables_in_memory", return_value=None), \
                        mock.patch.object(cargo_rattle, "_doctor_step", return_value=(0, "", "42", 3)):
                    self.assertEqual(cargo_rattle._doctor_trial(compiler)[1], ("ok", "Trial proof", said, None))

    @unittest.skipIf(cargo_rattle.IS_MAC, "doctor tries no proof on a Mac: `prove` does not run there")
    def test_a_folder_that_can_not_hold_the_tables_of_a_proof_is_a_warning(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, with_prove_kit=True)
            with mock.patch.object(cargo_rattle, "_doctor_step", return_value=(0, "", "42", 3)), \
                    mock.patch.object(cargo_rattle, "_tables_in_memory", return_value="too little room"):
                got, label, _, remedy = cargo_rattle._doctor_trial(compiler)[1]
            self.assertEqual((got, label, remedy), ("warning", "Trial proof", "too little room"))
            with mock.patch.object(cargo_rattle, "_doctor_step", side_effect=lambda args, *_: (int(args == ["prove"]), "it ended", "42", 3)), \
                    mock.patch.object(cargo_rattle, "_tables_in_memory", return_value="too little room"):
                got, label, _, remedy = cargo_rattle._doctor_trial(compiler)[1]
            self.assertEqual((got, label), ("error", "Trial proof"))
            self.assertTrue(remedy.startswith("too little room. If that isn't it, run `cargo rattle new hello`"), remedy)


class DoctorCheckProveKitTests(unittest.TestCase):
    """_doctor_check_prove_kit: prove/KIT.json beside the compiler."""

    def test_no_compiler_skips(self):
        status, _, _, _ = cargo_rattle._doctor_check_prove_kit(None)
        self.assertEqual(status, "skip")

    def test_kit_present(self):
        """A kit that Kit.load accepts (its own tests are in test_prove.py)."""
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, with_prove_kit=True)
            kit = mock.Mock(data={"files": {"a": 1, "b": 2}}, folder=Path(tmp) / "prove")
            with interface_package(), \
                 mock.patch.object(cargo_rattle.Kit, "load", return_value=kit):
                status, _, detail, _ = cargo_rattle._doctor_check_prove_kit(compiler)
        self.assertEqual(status, "ok")
        self.assertIn("prove", detail)

    def test_kit_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, with_prove_kit=False)
            with interface_package():
                status, _, detail, remedy = cargo_rattle._doctor_check_prove_kit(compiler)
        self.assertEqual(status, "error")  # a machine that cannot prove has not passed
        self.assertIn("no proof kit", detail)
        self.assertIsNotNone(remedy)

    def test_a_windows_package_without_a_kit_skips(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp)
            with interface_package(windows=True):
                status, _, detail, remedy = cargo_rattle._doctor_check_prove_kit(compiler)
        self.assertEqual(status, "skip")  # it can build and run, as it was made to
        self.assertIn("proves nothing", detail)
        self.assertIn("Download rattle-x86_64-windows-prove.zip (604 MB, 3.3 GB unpacked) from ", remedy)

    def test_a_windows_package_whose_kit_is_a_link_that_leads_nowhere_is_broken(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp)
            try:
                os.symlink(Path(tmp) / "gone", compiler.exe.parent / "prove", target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("no links here")
            with interface_package(windows=True):
                self.assertEqual(cargo_rattle._doctor_check_prove_kit(compiler)[0], "error")

    def test_kit_permission_denied_returns_error_not_crash(self):
        _real = Path.is_file

        def locked(self):
            if "prove" in self.parts:
                raise PermissionError(13, "Permission denied", str(self))
            return _real(self)
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, with_prove_kit=True)
            with interface_package(), mock.patch.object(Path, "is_file", locked):
                status, _, detail, remedy = cargo_rattle._doctor_check_prove_kit(compiler)
        self.assertEqual(status, "error")
        self.assertIn("Permission denied", detail)
        self.assertIsNotNone(remedy)


@mock.patch.object(cargo_rattle._platform, "machine", lambda: "x86_64")
class DoctorCheckAvx2Tests(unittest.TestCase):
    """_doctor_check_avx2: AVX2 on Linux."""

    def test_not_linux_skips(self):
        with mock.patch.object(cargo_rattle._platform, "system", return_value="Darwin"):
            status, _, _, _ = cargo_rattle._doctor_check_avx2()
        self.assertEqual(status, "skip")

    def test_avx2_present(self):
        with mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"):
            with mock.patch.object(Path, "read_text",
                                   return_value="flags : fpu vme de avx avx2 bmi1\n"):
                status, _, detail, _ = cargo_rattle._doctor_check_avx2()
        self.assertEqual(status, "ok")
        self.assertIn("supported", detail)

    def test_avx2_missing(self):
        with mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"):
            with mock.patch.object(Path, "read_text",
                                   return_value="flags : fpu vme de sse sse2\n"):
                status, _, detail, remedy = cargo_rattle._doctor_check_avx2()
        self.assertEqual(status, "error")
        self.assertIn("not found", detail)
        self.assertIsNotNone(remedy)

    def test_cpuinfo_unreadable(self):
        with mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"):
            with mock.patch.object(Path, "read_text", side_effect=OSError("gone")):
                status, _, _, _ = cargo_rattle._doctor_check_avx2()
        self.assertEqual(status, "skip")


class DoctorCheckCCompilerTests(unittest.TestCase):
    # The two paths the mocks hand back, held once. The remedies print whatever Path prints, and on
    # Windows that is backslashes, so a test that writes the path out by hand passes here and fails
    # there. Review found three such assertions; these are what they read instead.
    CC = Path("/usr/bin/cc")
    CC_SPACED = Path("/opt/my tools/cc")

    """_doctor_check_c_compiler: finds cc/gcc/clang."""

    def test_cc_found(self):
        done = subprocess.CompletedProcess([], 0, stdout="Apple clang 16.0\n")
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle, "find_c_compiler",
                               return_value=Path("/usr/bin/cc")), \
             mock.patch.object(cargo_rattle.subprocess, "run", return_value=done):
            status, _, detail, _ = cargo_rattle._doctor_check_c_compiler()
        self.assertEqual(status, "ok")
        self.assertIn("clang", detail)

    def test_cc_not_found_darwin(self):
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle, "find_c_compiler", return_value=None), \
             mock.patch.object(cargo_rattle._platform, "system", return_value="Darwin"):
            status, _, _, remedy = cargo_rattle._doctor_check_c_compiler()
        self.assertEqual(status, "warning")
        self.assertIn("xcode-select", remedy)

    def test_a_mac_whose_cc_fails_is_told_about_xcode_select(self):
        """The arm below never fires on a Mac: /usr/bin/cc is on every install, so find_c_compiler
        returns it and only `cc --version` shows that the command line tools are missing. Measured
        on an M1 Pro: without them `cc` is a stub that exits non-zero. `check that /usr/bin/cc works`
        is no help to somebody who has nothing to check it with."""
        done = subprocess.CompletedProcess([], 1, stdout="")
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle, "IS_MAC", True), \
             mock.patch.object(cargo_rattle, "find_c_compiler", return_value=self.CC), \
             mock.patch.object(cargo_rattle.subprocess, "run", return_value=done):
            status, _, detail, remedy = cargo_rattle._doctor_check_c_compiler()
        self.assertEqual(status, "warning")
        self.assertIn("exits 1", detail)
        # The command comes first, to be pasted, and in backticks: a comma follows it, and copying
        # the line took the comma along. The older sentence stays behind it because the tools being
        # absent is not the only way cc fails: review raised an Xcode whose licence has not been
        # accepted, which installing again does not mend.
        self.assertTrue(remedy.startswith("`%s`" % cargo_rattle._XCODE_FIX), remedy)
        # The path is rendered from the same Path the mock returns, because on Windows it prints
        # with backslashes and this read `/usr/bin/cc` either way. Only the path is derived; the
        # sentence around it is written out, so a change of wording still turns this red.
        self.assertIn("check that %s works" % self.CC, remedy)

    def test_a_mac_whose_cc_cannot_start_is_told_the_same(self):
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle, "IS_MAC", True), \
             mock.patch.object(cargo_rattle, "find_c_compiler", return_value=self.CC), \
             mock.patch.object(cargo_rattle.subprocess, "run",
                               side_effect=OSError("no such file")):
            status, _, _, remedy = cargo_rattle._doctor_check_c_compiler()
        self.assertEqual(status, "warning")
        self.assertTrue(remedy.startswith("`%s`" % cargo_rattle._XCODE_FIX), remedy)
        self.assertIn("check that %s works" % self.CC, remedy)

    def test_elsewhere_a_failing_cc_still_says_to_check_it(self):
        """The control for the two above: off a Mac the old sentence stands, word for word. It is
        prose rather than a command, so the path in it stays bare, like the two AnTT remedies."""
        done = subprocess.CompletedProcess([], 1, stdout="")
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle, "IS_MAC", False), \
             mock.patch.object(cargo_rattle, "find_c_compiler", return_value=self.CC_SPACED), \
             mock.patch.object(cargo_rattle.subprocess, "run", return_value=done):
            _, _, _, remedy = cargo_rattle._doctor_check_c_compiler()
        self.assertNotIn("xcode", remedy)
        self.assertEqual(remedy, "check that %s works" % self.CC_SPACED)

    def test_the_command_in_the_mac_remedy_can_be_pasted_as_it_stands(self):
        """A comma follows the command in that sentence, and review found that copying the line
        took the comma with it: `xcode-select --install,` is an error. The backticks mark where the
        command ends. Written out here, not read from the constant, so narrowing the span or
        letting the comma back inside turns this red."""
        done = subprocess.CompletedProcess([], 1, stdout="")
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle, "IS_MAC", True), \
             mock.patch.object(cargo_rattle, "find_c_compiler", return_value=self.CC), \
             mock.patch.object(cargo_rattle.subprocess, "run", return_value=done):
            _, _, _, remedy = cargo_rattle._doctor_check_c_compiler()
        self.assertEqual(remedy.split("`")[1], "xcode-select --install")
        self.assertTrue(remedy.startswith("`"), remedy)

    def test_cc_not_found_linux(self):
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle, "find_c_compiler", return_value=None), \
             mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"):
            status, _, _, remedy = cargo_rattle._doctor_check_c_compiler()
        self.assertEqual(status, "warning")
        self.assertIn("gcc", remedy)

    def test_cc_skips_on_windows(self):
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", True):
            status, _, detail, _ = cargo_rattle._doctor_check_c_compiler()
        self.assertEqual(status, "skip")
        self.assertIn("Windows", detail)

    def test_cc_version_timeout(self):
        """A C compiler that times out is a warning, not ok."""
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle, "find_c_compiler",
                               return_value=Path("/usr/bin/cc")), \
             mock.patch.object(cargo_rattle.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("cc", 5)):
            status, _, detail, remedy = cargo_rattle._doctor_check_c_compiler()
        self.assertEqual(status, "warning")
        self.assertIn("cannot run", detail)
        self.assertIsNotNone(remedy)

    def test_cc_oserror_warns(self):
        """A C compiler that cannot be started is a warning."""
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle, "find_c_compiler",
                               return_value=Path("/usr/bin/cc")), \
             mock.patch.object(cargo_rattle.subprocess, "run",
                               side_effect=OSError("permission denied")):
            status, _, detail, remedy = cargo_rattle._doctor_check_c_compiler()
        self.assertEqual(status, "warning")
        self.assertIn("cannot run", detail)
        self.assertIsNotNone(remedy)

    def test_cc_bad_exit_warns(self):
        """A failed --version is a warning, not ok."""
        done = subprocess.CompletedProcess([], 1, stdout="", stderr="error\n")
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle, "find_c_compiler",
                               return_value=Path("/usr/bin/cc")), \
             mock.patch.object(cargo_rattle.subprocess, "run", return_value=done):
            status, _, detail, remedy = cargo_rattle._doctor_check_c_compiler()
        self.assertEqual(status, "warning")
        self.assertIn("exits 1", detail)
        self.assertIsNotNone(remedy)


class DoctorCheckAnttTests(unittest.TestCase):
    """_doctor_check_antt: optional proof checker, looks beside compiler first."""

    def test_antt_on_path(self):
        done = subprocess.CompletedProcess([], 0, stdout="antt 0.5.0\n")
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle, "which_on_path",
                               return_value=Path("/usr/local/bin/antt")), \
             mock.patch.object(cargo_rattle.subprocess, "run", return_value=done):
            status, _, detail, _ = cargo_rattle._doctor_check_antt(None)
        self.assertEqual(status, "ok")
        self.assertIn("0.5.0", detail)

    def test_antt_beside_compiler(self):
        done = subprocess.CompletedProcess([], 0, stdout="antt 0.5.0\n")
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp)
            antt_exe = Path(tmp) / ("antt.exe" if cargo_rattle.IS_WINDOWS else "antt")
            antt_exe.write_bytes(b"#!/bin/sh\nexit 0\n")
            antt_exe.chmod(0o755)
            with mock.patch.object(cargo_rattle.subprocess, "run", return_value=done):
                status, _, detail, _ = cargo_rattle._doctor_check_antt(compiler)
        self.assertEqual(status, "ok")
        self.assertIn("0.5.0", detail)

    def test_antt_not_found(self):
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle, "which_on_path", return_value=None):
            status, _, detail, remedy = cargo_rattle._doctor_check_antt(None)
        self.assertEqual(status, "skip")
        self.assertIn("optional", detail)
        self.assertIsNone(remedy)

    def test_antt_version_fails_oserror(self):
        """AnTT that cannot be started is a warning."""
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle, "which_on_path",
                               return_value=Path("/usr/local/bin/antt")), \
             mock.patch.object(cargo_rattle.subprocess, "run",
                               side_effect=OSError("permission denied")):
            status, _, detail, remedy = cargo_rattle._doctor_check_antt(None)
        self.assertEqual(status, "warning")
        self.assertIn("cannot run", detail)
        self.assertIsNotNone(remedy)

    def test_antt_bad_exit_warns(self):
        """A failed --version is a warning, not ok."""
        done = subprocess.CompletedProcess([], 1, stdout="", stderr="error\n")
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle, "which_on_path",
                               return_value=Path("/usr/local/bin/antt")), \
             mock.patch.object(cargo_rattle.subprocess, "run", return_value=done):
            status, _, detail, remedy = cargo_rattle._doctor_check_antt(None)
        self.assertEqual(status, "warning")
        self.assertIn("exits 1", detail)
        self.assertIsNotNone(remedy)

    def test_antt_timeout_warns(self):
        """AnTT that times out is a warning."""
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle, "which_on_path",
                               return_value=Path("/usr/local/bin/antt")), \
             mock.patch.object(cargo_rattle.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("antt", 5)):
            status, _, detail, _ = cargo_rattle._doctor_check_antt(None)
        self.assertEqual(status, "warning")
        self.assertIn("cannot run", detail)


class DoctorAnttGlibcTests(unittest.TestCase):
    """Where `antt` cannot run for lack of glibc, the fix says so, and that proofs do not need it."""

    def check(self, **run):
        with tempfile.TemporaryDirectory() as tmp:
            antt = Path(tmp) / "antt"
            antt.write_bytes(b"x")
            with mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
                 mock.patch.object(cargo_rattle, "which_on_path", return_value=antt), \
                 mock.patch.object(cargo_rattle.subprocess, "run", **run):
                return cargo_rattle._doctor_check_antt(None)[3]

    def test_an_old_glibc_is_named(self):
        said = "antt: /lib64/libc.so.6: version `GLIBC_2.34' not found"
        fix = self.check(return_value=subprocess.CompletedProcess([], 1, stdout="", stderr=said))
        self.assertIn("glibc 2.34", fix)
        self.assertIn("prove` does not use it", fix)

    def test_a_missing_loader_is_named(self):
        self.assertIn("glibc 2.34", self.check(side_effect=FileNotFoundError(2, "No such file or directory")))


class DoctorCheckToolchainTests(unittest.TestCase):
    """_doctor_check_toolchain: active toolchain from rattle-toolchain.toml."""

    def test_toolchain_active(self):
        with mock.patch.object(cargo_rattle, "active_toolchain",
                               return_value=("stable", Path("/x"), "default")):
            status, _, detail, _ = cargo_rattle._doctor_check_toolchain(None)
        self.assertEqual(status, "ok")
        self.assertIn("stable", detail)
        self.assertIn("default", detail)

    def test_no_toolchain(self):
        with mock.patch.object(cargo_rattle, "active_toolchain", return_value=None):
            status, _, detail, _ = cargo_rattle._doctor_check_toolchain(None)
        self.assertEqual(status, "skip")
        self.assertIn("none", detail)

    def test_active_toolchain_raises_shows_error(self):
        """SystemExit from die() is shown as an error, not skip."""
        with mock.patch.object(cargo_rattle, "active_toolchain",
                               side_effect=SystemExit("the toolchain nightly is not installed")):
            status, _, detail, remedy = cargo_rattle._doctor_check_toolchain(None)
        self.assertEqual(status, "error")
        self.assertEqual(detail, "configuration error")
        self.assertIn("nightly", remedy)

    def test_rattle_compiler_env_shows_path(self):
        """$RATTLE_COMPILER shows the path, not 'None'."""
        with mock.patch.object(cargo_rattle, "active_toolchain",
                               return_value=(None, Path("/opt/rattle"), "$RATTLE_COMPILER")):
            status, _, detail, _ = cargo_rattle._doctor_check_toolchain(None)
        self.assertEqual(status, "ok")
        self.assertIn(str(Path("/opt/rattle")), detail)
        self.assertIn("$RATTLE_COMPILER", detail)
        self.assertNotIn("None", detail)

    def test_compiler_error_skips_toolchain(self):
        """When compiler_error is set, the Compiler line has the error."""
        status, _, detail, _ = cargo_rattle._doctor_check_toolchain("some error")
        self.assertEqual(status, "skip")
        self.assertIn("Compiler", detail)


class DoctorCheckHomeDirTests(unittest.TestCase):
    """_doctor_check_home_dir: ~/.rattle writable."""

    def test_home_dir_exists_and_writable(self):
        with tempfile.TemporaryDirectory() as tmp:
            rattle_dir = Path(tmp) / ".rattle"
            rattle_dir.mkdir()
            with mock.patch.object(cargo_rattle, "_home", return_value=Path(tmp)):
                status, _, detail, _ = cargo_rattle._doctor_check_home_dir()
        self.assertEqual(status, "ok")
        self.assertIn(".rattle", detail)

    def test_home_dir_will_be_created(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(cargo_rattle, "_home", return_value=Path(tmp)):
                status, _, detail, _ = cargo_rattle._doctor_check_home_dir()
        self.assertEqual(status, "ok")
        self.assertIn("will be created", detail)

    def test_home_unknown(self):
        with mock.patch.object(cargo_rattle, "_home", return_value=None):
            status, _, detail, _ = cargo_rattle._doctor_check_home_dir()
        self.assertEqual(status, "warning")
        self.assertIn("cannot determine", detail)

    @unittest.skipUnless(_can_chmod_restrict(), "chmod 0o444 does not restrict on this system")
    def test_home_dir_not_writable(self):
        with tempfile.TemporaryDirectory() as tmp:
            rattle_dir = Path(tmp) / ".rattle"
            rattle_dir.mkdir()
            rattle_dir.chmod(0o444)
            try:
                with mock.patch.object(cargo_rattle, "_home", return_value=Path(tmp)):
                    status, _, detail, remedy = cargo_rattle._doctor_check_home_dir()
            finally:
                rattle_dir.chmod(0o755)
            self.assertEqual(status, "error")
            self.assertIn("not writable", detail)
            self.assertIn("chmod", remedy)

    @unittest.skipUnless(_can_chmod_restrict(), "chmod 0o444 does not restrict on this system")
    def test_home_parent_not_writable(self):
        """A parent with 0o444 must not raise PermissionError."""
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp) / "locked"
            parent.mkdir()
            parent.chmod(0o444)
            try:
                with mock.patch.object(cargo_rattle, "_home", return_value=parent):
                    status, _, detail, _ = cargo_rattle._doctor_check_home_dir()
            finally:
                parent.chmod(0o755)
            self.assertEqual(status, "warning")
            self.assertIn("not writable", detail)

    def test_a_file_where_the_folder_belongs_is_an_error(self):
        """`ok ... (will be created)` is a promise this check cannot keep when something is already
        there. The mkdir in the test is the proof: it answers EEXIST, so the old `ok` was wrong and
        not merely terse."""
        with tempfile.TemporaryDirectory() as tmp:
            sitting_there = Path(tmp) / ".rattle"
            sitting_there.write_text("not a folder\n", encoding="utf-8")
            with mock.patch.object(cargo_rattle, "_home", return_value=Path(tmp)):
                status, _, detail, remedy = cargo_rattle._doctor_check_home_dir()
            with self.assertRaises(FileExistsError):
                sitting_there.mkdir()
        self.assertEqual(status, "error")
        self.assertIn("is a file, not a folder", detail)
        self.assertNotIn("will be created", detail)
        self.assertIn("move or delete", remedy)

    @unittest.skipUnless(_links_work(), "links cannot be made here")
    def test_a_link_to_nothing_where_the_folder_belongs_is_an_error(self):
        """A broken link is why this asks lexists and not exists: exists reads through it and says
        no, which is how it used to come out as `(will be created)`."""
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / ".rattle"
            link.symlink_to(Path(tmp) / "nowhere")
            # the setup really produced a broken link, not something else
            self.assertTrue(os.path.lexists(link))
            self.assertFalse(os.path.exists(link))
            with mock.patch.object(cargo_rattle, "_home", return_value=Path(tmp)):
                status, _, detail, remedy = cargo_rattle._doctor_check_home_dir()
            with self.assertRaises(FileExistsError):
                link.mkdir()
        self.assertEqual(status, "error")
        self.assertIn("is a link to nothing", detail)
        self.assertNotIn("will be created", detail)
        self.assertIn("move or delete", remedy)

    def test_a_real_folder_is_still_plain_ok(self):
        """The control for the two above: a folder that is there says `ok` and nothing else, so the
        new error cannot be passing for the wrong reason."""
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".rattle").mkdir()
            with mock.patch.object(cargo_rattle, "_home", return_value=Path(tmp)):
                status, _, detail, remedy = cargo_rattle._doctor_check_home_dir()
        self.assertEqual(status, "ok")
        self.assertNotIn("will be created", detail)
        self.assertIsNone(remedy)

    @unittest.skipUnless(_can_chmod_restrict(), "chmod 0o444 does not restrict on this system")
    def test_the_chmod_remedy_survives_a_space_in_the_path(self):
        """The remedy is meant to be pasted into a shell, so the path has to come back as one word.
        Splitting it the shell's own way is the assertion; a bare %s gives three words here."""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "Mon Dossier"
            rattle_dir = home / ".rattle"
            rattle_dir.mkdir(parents=True)
            rattle_dir.chmod(0o444)
            try:
                with mock.patch.object(cargo_rattle, "_home", return_value=home):
                    status, _, _, remedy = cargo_rattle._doctor_check_home_dir()
            finally:
                rattle_dir.chmod(0o755)
        self.assertEqual(status, "error")
        self.assertEqual(shlex.split(remedy), ["chmod", "u+w", str(rattle_dir)])

    @unittest.skipUnless(_can_chmod_restrict(), "chmod 0o444 does not restrict on this system")
    def test_the_parent_remedy_survives_a_space_in_the_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp) / "Mon Dossier"
            parent.mkdir()
            parent.chmod(0o444)
            try:
                with mock.patch.object(cargo_rattle, "_home", return_value=parent):
                    status, _, _, remedy = cargo_rattle._doctor_check_home_dir()
            finally:
                parent.chmod(0o755)
        self.assertEqual(status, "warning")
        # the command sits in backticks because prose follows it; the comma after the closing
        # backtick would otherwise glue itself to the path and undo the quoting
        command = remedy.split("`")[1]
        self.assertEqual(shlex.split(command), ["chmod", "u+w", str(parent)])


class DoctorCheckMacPackageTests(unittest.TestCase):
    """_doctor_check_mac_package: the library beside the compiler, and no quarantine mark."""

    def _package(self, tmp):
        compiler = _fake_compiler(tmp)
        (Path(tmp) / "libantt_facade.dylib").write_bytes(b"\xcf\xfa\xed\xfe")
        return compiler

    def test_a_quarantined_package_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = self._package(tmp)
            with mock.patch.object(cargo_rattle._platform, "system", return_value="Darwin"), \
                 mock.patch.object(cargo_rattle, "_quarantined", lambda path: True):
                status, _, detail, remedy = cargo_rattle._doctor_check_mac_package(compiler)
        self.assertEqual(status, "error")
        self.assertIn("downloaded from the internet", detail)
        self.assertIn("xattr -dr com.apple.quarantine", remedy)

    def test_the_quarantine_remedy_survives_a_space_in_the_path(self):
        """Reported by @ethaenall: in a folder called `Download Ω` the printed command splits the
        folder into two arguments and does nothing. Splitting it the shell's own way is the
        assertion -- with a bare %s this comes back as four words, not three."""
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "Download Omega one"
            folder.mkdir()
            compiler = self._package(folder)
            with mock.patch.object(cargo_rattle._platform, "system", return_value="Darwin"), \
                 mock.patch.object(cargo_rattle, "_quarantined", lambda path: True):
                _, _, _, remedy = cargo_rattle._doctor_check_mac_package(compiler)
        command = remedy.split("`")[1]
        self.assertEqual(shlex.split(command),
                         ["xattr", "-dr", "com.apple.quarantine", str(folder)])

    def test_a_clean_package_is_ok(self):
        """The control: with no mark the check says ok, so the error above is not the only answer
        this function can give."""
        with tempfile.TemporaryDirectory() as tmp:
            compiler = self._package(tmp)
            with mock.patch.object(cargo_rattle._platform, "system", return_value="Darwin"), \
                 mock.patch.object(cargo_rattle, "_quarantined", lambda path: False):
                status, _, _, remedy = cargo_rattle._doctor_check_mac_package(compiler)
        self.assertEqual(status, "ok")
        self.assertIsNone(remedy)

    def test_off_a_mac_there_is_no_line_at_all(self):
        with tempfile.TemporaryDirectory() as tmp:
            compiler = self._package(tmp)
            with mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"):
                self.assertIsNone(cargo_rattle._doctor_check_mac_package(compiler))


class ProofPeakFigureTests(unittest.TestCase):
    """One figure for the memory the proof needs, said once."""

    def test_every_sentence_uses_the_same_figure_as_the_floor(self):
        """Before this, the floor read 1.5 GiB, the comment beside it 1.15 GiB and the sentence
        1.2 GiB: three numbers for one fact, and nothing tied them together. The figure is read
        from the constant, not written here, so changing the constant cannot leave this behind."""
        said = "%.2f GiB" % cargo_rattle._PROOF_PEAK_GIB
        # The figure written out once, on purpose. Deriving the expectation from the constant and
        # nothing else makes this test say nothing: a drifting constant moves the expectation with
        # it and the assertion stays green. The negative control caught exactly that, by setting
        # the constant to 1.20 and watching no test go red.
        self.assertEqual(said, "1.15 GiB")
        self.assertIn(said, cargo_rattle._LOW_MEMORY)
        self.assertIn(said, cargo_rattle._KILLED_ON_MAC)
        # The Memory warning is the third sentence, and the one the first round of this left
        # behind. It needs /proc/meminfo, so it is checked where that harness lives:
        # test_doctor_real.MemoryTests.test_less_than_the_smallest_proof_needs.

    def test_the_floor_leaves_room_above_the_peak(self):
        peak = cargo_rattle._PROOF_PEAK_GIB * (1 << 30)
        self.assertGreater(cargo_rattle._MIN_FREE_MEMORY, peak)


# ---------------------------------------------------------------------------
# Formatter tests
# ---------------------------------------------------------------------------

class DoctorTextOutputTests(unittest.TestCase):
    """_doctor_text: human-readable table."""

    def test_all_ok(self):
        results = _doctor_results()
        text = cargo_rattle._doctor_text(results)
        self.assertIn("All checks passed", text)
        for _, label, _, _ in results:
            self.assertIn(label, text)

    def test_a_quick_run_says_that_the_trial_was_left_out(self):
        results = _doctor_results(
            **{"Trial build": ("skip", "Trial build", "left out by --quick", None),
               "Trial proof": ("skip", "Trial proof", "left out by --quick", None)})
        text = cargo_rattle._doctor_text(results)
        self.assertIn("All checks passed", text)
        self.assertIn("The trial was left out", text)
        self.assertNotIn("The trial was left out", cargo_rattle._doctor_text(_doctor_results()))

    def test_one_error_shows_remedy(self):
        results = _doctor_results(
            Compiler=("error", "Compiler", "not found", "download the compiler"))
        text = cargo_rattle._doctor_text(results)
        self.assertIn("1 error found", text)
        self.assertIn("fix: download the compiler", text)

    def test_ok_remedy_not_shown(self):
        """Remedies for ok checks must not appear in the output."""
        results = [("ok", "Python", "3.12.0", "needs 3.11+")]
        text = cargo_rattle._doctor_text(results)
        self.assertNotIn("fix:", text)
        self.assertNotIn("needs 3.11+", text)

    def test_warnings_no_errors(self):
        results = _doctor_results(
            Architecture=("warning", "Architecture", "riscv64 (untested)", None))
        text = cargo_rattle._doctor_text(results)
        self.assertIn("1 warning", text)
        self.assertIn("no errors", text)

    def test_skip_shows_dash(self):
        results = _doctor_results(
            AnTT=("skip", "AnTT", "not found (optional)", None))
        text = cargo_rattle._doctor_text(results)
        # The dash must appear as the status tag for the AnTT line, not just
        # anywhere in the output (paths contain dashes too).
        self.assertRegex(text, r"AnTT\s+-\s+")

    def test_multiple_errors_plural(self):
        results = _doctor_results(
            Compiler=("error", "Compiler", "not found", "download"),
            AVX2=("error", "AVX2", "not found", "need avx2"))
        text = cargo_rattle._doctor_text(results)
        self.assertIn("2 errors found", text)

    def test_warning_remedy_shown(self):
        results = _doctor_results(
            **{"C compiler": ("warning", "C compiler", "not found", "install gcc")})
        text = cargo_rattle._doctor_text(results)
        self.assertIn("fix: install gcc", text)


class DoctorJsonOutputTests(unittest.TestCase):
    """_doctor_json: machine-readable output."""

    def test_all_ok_json(self):
        results = _doctor_results()
        data = cargo_rattle._doctor_json(results)
        self.assertEqual(data["schema_version"], 1)
        self.assertTrue(data["ok"])
        self.assertEqual(data["errors"], 0)
        self.assertEqual(len(data["checks"]), 15)
        for check in data["checks"]:
            self.assertIn("name", check)
            self.assertIn("status", check)
            self.assertIn("detail", check)

    def test_error_json(self):
        results = _doctor_results(
            Compiler=("error", "Compiler", "not found", "download from releases"))
        data = cargo_rattle._doctor_json(results)
        self.assertFalse(data["ok"])
        self.assertEqual(data["errors"], 1)
        compiler_check = [c for c in data["checks"] if c["name"] == "Compiler"][0]
        self.assertEqual(compiler_check["status"], "error")
        self.assertEqual(compiler_check["remedy"], "download from releases")

    def test_no_remedy_key_for_ok(self):
        """An ok check has no 'remedy' key in JSON, even if the internal tuple has one;
        a skip keeps its note (`Proof kit` says how to get one)."""
        results = [("ok", "Python", "3.12.0", "needs 3.11+"),
                   ("skip", "Proof kit", "this package has none", "get one")]
        data = cargo_rattle._doctor_json(results)
        self.assertNotIn("remedy", data["checks"][0])
        self.assertEqual(data["checks"][1]["remedy"], "get one")

    def test_warning_has_remedy_key(self):
        results = [("warning", "C compiler", "not found", "install gcc")]
        data = cargo_rattle._doctor_json(results)
        self.assertEqual(data["checks"][0]["remedy"], "install gcc")


# ---------------------------------------------------------------------------
# Full command tests via run_cargo_rattle
# ---------------------------------------------------------------------------

class DoctorCommandTests(unittest.TestCase):
    """cargo rattle doctor: end-to-end through argparse and cmd_doctor."""

    @contextlib.contextmanager
    def _mock_all_ok(self):
        """A context manager that patches all external calls so every check passes."""
        with tempfile.TemporaryDirectory() as tmp:
            compiler = _fake_compiler(tmp, with_prove_kit=True)
            patches = contextlib.ExitStack()
            patches.enter_context(
                mock.patch.object(cargo_rattle, "locate_compiler", return_value=compiler))
            patches.enter_context(
                mock.patch.object(cargo_rattle, "find_c_compiler",
                                  return_value=Path("/usr/bin/cc")))
            patches.enter_context(
                mock.patch.object(cargo_rattle, "which_on_path",
                                  return_value=Path("/usr/local/bin/antt")))
            patches.enter_context(
                mock.patch.object(cargo_rattle, "active_toolchain",
                                  return_value=("stable", Path("/x"), "default")))
            patches.enter_context(
                mock.patch.object(cargo_rattle, "_home", return_value=Path(tmp)))
            # Mock architecture to x86_64 and system to Linux so arch is ok (not warning).
            patches.enter_context(
                mock.patch.object(cargo_rattle._platform, "machine", return_value="x86_64"))
            patches.enter_context(
                mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"))
            # Mock AVX2 on Linux.
            patches.enter_context(
                mock.patch.object(Path, "read_text",
                                  return_value="flags : avx2\n"))
            patches.enter_context(interface_package())
            kit = mock.Mock(data={"files": {}}, folder=Path(tmp) / "prove")
            patches.enter_context(mock.patch.object(cargo_rattle.Kit, "load", return_value=kit))
            patches.enter_context(  # the trial runs this script again: test_doctor_real.py does that
                mock.patch.object(cargo_rattle, "_doctor_trial", return_value=[
                    ("ok", "Trial build", "a new package built and ran", None),
                    ("ok", "Trial proof", "a new package was proved in 1 s", None)]))
            done = subprocess.CompletedProcess([], 0, stdout="ok\n", stderr="")
            patches.enter_context(
                mock.patch.object(cargo_rattle.subprocess, "run", return_value=done))
            (Path(tmp) / ".rattle").mkdir(exist_ok=True)
            with patches:
                yield

    def test_doctor_text_exit_zero(self):
        with self._mock_all_ok():
            code, out, err = run_cargo_rattle("doctor")
        self.assertEqual(code, 0, out + err)
        self.assertIn("All checks passed", out)

    def test_doctor_json_exit_zero(self):
        with self._mock_all_ok():
            code, out, err = run_cargo_rattle("doctor", "--json")
        self.assertEqual(code, 0, out + err)
        data = json.loads(out)
        self.assertEqual(data["schema_version"], 1)
        self.assertTrue(data["ok"])
        self.assertEqual(data["errors"], 0)
        self.assertEqual(len(data["checks"]), 15)

    def test_doctor_no_fix_line_when_all_ok(self):
        """When all checks pass, no 'fix:' line must appear."""
        with self._mock_all_ok():
            code, out, _ = run_cargo_rattle("doctor")
        self.assertEqual(code, 0)
        self.assertNotIn("fix:", out)

    def test_doctor_exits_101_on_error(self):
        with mock.patch.object(cargo_rattle, "locate_compiler", return_value=None), \
             mock.patch.object(cargo_rattle, "find_c_compiler",
                               return_value=Path("/usr/bin/cc")), \
             mock.patch.object(cargo_rattle, "which_on_path", return_value=None), \
             mock.patch.object(cargo_rattle, "active_toolchain", return_value=None), \
             mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle._platform, "machine", return_value="x86_64"), \
             mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"), \
             mock.patch.object(Path, "read_text", return_value="flags : avx2\n"), \
             mock.patch.object(cargo_rattle.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 0, stdout="ok\n")):
            code, out, err = run_cargo_rattle("doctor")
        self.assertEqual(code, cargo_rattle.FAILED)
        self.assertIn("ERROR", out)

    def test_doctor_json_on_error(self):
        with mock.patch.object(cargo_rattle, "locate_compiler", return_value=None), \
             mock.patch.object(cargo_rattle, "find_c_compiler", return_value=None), \
             mock.patch.object(cargo_rattle, "which_on_path", return_value=None), \
             mock.patch.object(cargo_rattle, "active_toolchain", return_value=None), \
             mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle._platform, "machine", return_value="x86_64"), \
             mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"), \
             mock.patch.object(Path, "read_text", return_value="flags : avx2\n"), \
             mock.patch.object(cargo_rattle.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 0, stdout="ok\n")):
            code, out, err = run_cargo_rattle("doctor", "--json")
        self.assertEqual(code, cargo_rattle.FAILED)
        data = json.loads(out)
        self.assertFalse(data["ok"])
        self.assertGreater(data["errors"], 0)

    def test_doctor_by_hand(self):
        """Running as `cargo-rattle doctor` (without the `rattle` word) works too."""
        with self._mock_all_ok():
            code, out, _ = run_cargo_rattle("doctor", by_cargo=False)
        self.assertEqual(code, 0, out)
        self.assertIn("All checks passed", out)

    def test_doctor_locate_compiler_dies(self):
        """End-to-end: locate_compiler raises SystemExit, doctor shows the reason."""
        with mock.patch.object(cargo_rattle, "locate_compiler",
                               side_effect=SystemExit("the toolchain nightly is not installed")), \
             mock.patch.object(cargo_rattle, "find_c_compiler",
                               return_value=Path("/usr/bin/cc")), \
             mock.patch.object(cargo_rattle, "which_on_path", return_value=None), \
             mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle._platform, "machine", return_value="x86_64"), \
             mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"), \
             mock.patch.object(Path, "read_text", return_value="flags : avx2\n"), \
             mock.patch.object(cargo_rattle.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 0, stdout="ok\n")):
            code, out, err = run_cargo_rattle("doctor")
        self.assertEqual(code, cargo_rattle.FAILED)
        self.assertIn("configuration error", out)
        self.assertIn("nightly", out)
        # Toolchain line should say "see Compiler above", not repeat the error.
        self.assertIn("see Compiler above", out)

    def test_doctor_locate_compiler_oserror(self):
        """End-to-end: locate_compiler raises OSError (e.g. PermissionError on
        a locked ~/.rattle on Python 3.13+). Doctor must not crash."""
        with mock.patch.object(cargo_rattle, "locate_compiler",
                               side_effect=OSError("Permission denied: '/home/x/.rattle'")), \
             mock.patch.object(cargo_rattle, "find_c_compiler",
                               return_value=Path("/usr/bin/cc")), \
             mock.patch.object(cargo_rattle, "which_on_path", return_value=None), \
             mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle._platform, "machine", return_value="x86_64"), \
             mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"), \
             mock.patch.object(Path, "read_text", return_value="flags : avx2\n"), \
             mock.patch.object(cargo_rattle.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 0, stdout="ok\n")):
            code, out, err = run_cargo_rattle("doctor")
        self.assertEqual(code, cargo_rattle.FAILED)
        self.assertIn("configuration error", out)
        self.assertIn("Permission denied", out)

    def test_doctor_locate_compiler_oserror_json(self):
        """OSError from locate_compiler appears in JSON output too."""
        with mock.patch.object(cargo_rattle, "locate_compiler",
                               side_effect=PermissionError("[Errno 13] Permission denied")), \
             mock.patch.object(cargo_rattle, "find_c_compiler",
                               return_value=Path("/usr/bin/cc")), \
             mock.patch.object(cargo_rattle, "which_on_path", return_value=None), \
             mock.patch.object(cargo_rattle, "IS_WINDOWS", False), \
             mock.patch.object(cargo_rattle._platform, "machine", return_value="x86_64"), \
             mock.patch.object(cargo_rattle._platform, "system", return_value="Linux"), \
             mock.patch.object(Path, "read_text", return_value="flags : avx2\n"), \
             mock.patch.object(cargo_rattle.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 0, stdout="ok\n")):
            code, out, err = run_cargo_rattle("doctor", "--json")
        self.assertEqual(code, cargo_rattle.FAILED)
        data = json.loads(out)
        self.assertFalse(data["ok"])
        compiler_check = [c for c in data["checks"] if c["name"] == "Compiler"][0]
        self.assertEqual(compiler_check["status"], "error")
        self.assertIn("Permission denied", compiler_check["remedy"])


if __name__ == "__main__":
    unittest.main()
