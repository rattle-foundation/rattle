#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""What rattle-macos does with its options and with a step that fails. It needs no compiler: the steps are noted, not run."""

import contextlib
import importlib.machinery
import importlib.util
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().with_name("rattle-macos")
_spec = importlib.util.spec_from_loader("rattle_macos", importlib.machinery.SourceFileLoader("rattle_macos", str(SCRIPT)))
tool = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(tool)


class Wrapper(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name).resolve()
        self.compiler = self.folder / "rattle"
        self.antt = self.folder / "antt"
        self.antt.touch()

    def run_it(self, *words, step=None):
        """(the commands it would run, its exit status or its last words)."""
        commands = []

        def run(command, **_):
            commands.append(command)
            if step:
                raise step

        with mock.patch.object(tool, "RATTLE_BIN", self.compiler), mock.patch.object(tool, "CACHE_DIR", self.folder / "cache"), \
                mock.patch.object(tool, "ANTT", self.antt), mock.patch.object(tool, "REPO_DIR", Path("/a b")), \
                mock.patch.object(tool, "ANTT_CORE", self.folder / "antt-core"), \
                mock.patch.object(tool.subprocess, "run", run), mock.patch.object(sys, "argv", ["rattle-macos", *words]), \
                contextlib.redirect_stderr(io.StringIO()) as self.said:
            try:
                tool.main()
            except SystemExit as stop:
                return commands, stop.code
        return commands, 0

    def build(self, *words, source="min.rt", **more):
        return self.run_it("build", str(self.folder / source), "-o", str(self.folder / "out"), "--profile", "minimal", *words, **more)

    def test_stage_0_refuses_the_options_that_it_would_drop(self):
        options = (("--target", "x86_64-linux"), ("--cpu", "armv8.0-a"), ("--image", "a.dylib"),
                   ("--dynamic-linker", "/lib/ld.so"), ("--crate-name", "foo"))
        # `min.rt` with no build/rattle, `min.rt` with --stage0, and a manifest.
        for present, more, source in ((False, (), "min.rt"), (True, ("--stage0",), "min.rt"), (True, (), "crates.manifest")):
            self.compiler.unlink(missing_ok=True)
            if present:
                self.compiler.touch()
            commands, status = self.build(*more, source=source)
            self.assertEqual((len(commands), status), (1, 0))
            self.assertIn("compile.py", commands[0][1])
            for option in options:
                with self.subTest(option=option, present=present, more=more, source=source):
                    commands, said = self.build(*more, *option, source=source)
                    self.assertEqual(commands, [])
                    self.assertIn(" ".join(option) if option[0] == "--target" else option[0], said)

    def test_a_refusal_says_why_stage_0_builds(self):
        self.assertIn(f"since there is no {self.compiler}", self.build("--crate-name", "foo")[1])
        self.compiler.touch()
        self.assertIn("since --stage0 asks for it", self.build("--stage0", "--crate-name", "foo")[1])
        self.assertIn("since crates.manifest is a manifest", self.build("--crate-name", "foo", source="crates.manifest")[1])

    def test_the_compiler_gets_every_option_and_work_is_refused(self):
        self.compiler.touch()
        commands, status = self.build("--target", "aarch64-linux", "--cpu", "armv8.0-a", "--crate-name", "foo",
                                      "--dynamic-linker", "/lib/ld.so", "--image", str(self.folder / "a.dylib"))
        self.assertEqual(status, 0)
        for word in ("aarch64-linux", "armv8.0-a", "foo", "/lib/ld.so", str(self.folder / "a.dylib")):
            self.assertIn(word, commands[0])
        commands, said = self.build("--work", "folder")
        self.assertEqual(commands, [])
        self.assertIn("--work", said)
        commands, status = self.build("--stage0", "--work", str(self.folder))
        self.assertEqual(status, 0)
        self.assertEqual(commands[0][commands[0].index("--work") + 1], str(self.folder))

    def test_a_step_that_fails_gives_its_status_and_no_traceback(self):
        self.compiler.touch()
        self.assertEqual(self.build(step=subprocess.CalledProcessError(3, ["/x/rattle", "build"]))[1], 3)
        self.assertEqual(self.said.getvalue(), "rattle-macos: rattle ended with status 3\n")
        for script in ("compile.py", "rattle-macos"):
            for options in ([], ["-B"]):
                self.build(step=subprocess.CalledProcessError(1, [sys.executable, *options, "/x/" + script, "a.py"]))
                self.assertEqual(self.said.getvalue(), f"rattle-macos: {script} ended with status 1\n")
        self.assertEqual(self.build(step=subprocess.CalledProcessError(-9, ["/x/rattle", "build"]))[1],
                         "rattle-macos: rattle was ended by signal 9")

    def test_without_antt_it_says_how_to_build_it(self):
        for file in (self.antt, self.folder / "antt-core"):
            said = self.run_it("verify", "A.b", "folder", step=FileNotFoundError(2, "No such file or directory", str(file)))[1]
            self.assertEqual(said, f"rattle-macos: there is no {file}. To build it: cd '/a b/antt' && cargo build --release -p antt -p antt-core")
        self.antt.unlink()  # Stage 0 needs it, and compile.py would end in a traceback
        commands, said = self.build("--stage0")
        self.assertEqual(commands, [])
        self.assertIn(f"there is no {self.antt}.", said)
        with self.assertRaises(FileNotFoundError):
            self.run_it("check", "a.antt", step=FileNotFoundError(2, "No such file or directory", "other"))


if __name__ == "__main__":
    unittest.main()
