#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests of how build_rattle.py builds libantt_facade.dylib and the optimized compiler, and of its errors. They need no Rattle compiler."""

import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
import unittest
from io import StringIO
from pathlib import Path
from unittest import mock

import build_rattle as build

ANTT = build.REPO_DIR / "antt"  # Cargo runs here, where the toolchain is pinned.
SHIM = '#[unsafe(no_mangle)]\npub extern "C" fn rattle_shim_test(x: usize) {\n    println!("{:?}", vec![0; x]);\n}\n'


def workspace(ws):
    ws.mkdir(parents=True)
    shims = ws.parent / "test.shims"
    shims.write_text(SHIM, encoding="utf-8")
    build.write_facade_workspace(ws, shims)


def cargo_environment():
    """For the pinned toolchain, or else for the stable one. RUSTC_BOOTSTRAP lets any of them read `trim-paths`. It installs none."""
    env = {**os.environ, "RUSTUP_AUTO_INSTALL": "0", "RUSTC_BOOTSTRAP": "1"}
    for more in ({}, {"RUSTUP_TOOLCHAIN": "stable"}):
        try:
            if subprocess.run(["cargo", "--version"], cwd=ANTT, env={**env, **more}, capture_output=True).returncode == 0:
                return {**env, **more}
        except FileNotFoundError:
            break
    raise unittest.SkipTest("neither the toolchain that antt pins nor the stable one is installed (rustup.rs)")


class Facade(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "the workspace is made of symbolic links")
    def test_cargo_loads_the_workspace_and_no_path_leads_out_of_it(self):
        env = cargo_environment()
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp).resolve() / "ws"
            workspace(ws)
            run = subprocess.run(["cargo", "metadata", "--offline", "--no-deps", "--format-version=1", "--manifest-path", str(ws / "Cargo.toml")],
                                 cwd=ANTT, env=env, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            packages = json.loads(run.stdout)["packages"]
            self.assertEqual({p["name"] for p in packages}, {"antt-facade", "antt-facade-dylib"})
            # Cargo hashes the whole path of a crate outside the workspace into its symbols.
            paths = [d["path"] for p in packages for d in p["dependencies"]]
            self.assertIn(str(ws / "antt/crates/antt-elab"), paths)
            self.assertEqual([p for p in paths if not Path(p).is_relative_to(ws)], [])

    def test_the_environment_names_no_local_folder(self):
        # antt-elab's build script hashes the flags into the library.
        with mock.patch.dict(os.environ, {"RUSTFLAGS": "", "CARGO_HOME": "/home/of/cargo", "MACOSX_DEPLOYMENT_TARGET": "13.0"}):
            env = build.facade_environment()
        for folder in (str(build.REPO_DIR), "/home/of/cargo"):
            self.assertNotIn(folder, env["RUSTFLAGS"])
        self.assertIsNone(env.get("MACOSX_DEPLOYMENT_TARGET"))

    @unittest.skipUnless(sys.platform == "darwin", "it links with Apple's linker")
    def test_two_folders_give_the_same_bytes(self):
        # The real profile, flags and signature, with a facade that is empty: antt itself takes minutes.
        with mock.patch.dict(os.environ, cargo_environment()), tempfile.TemporaryDirectory() as temp:
            made = []
            for folder in ("a", "a folder with a longer name"):
                ws = Path(temp).resolve() / folder / "ws"
                workspace(ws)
                manifest = ws / "facade-pkg/Cargo.toml"
                manifest.write_text(manifest.read_text(encoding="utf-8").partition("[dependencies]")[0], encoding="utf-8")
                (ws / "facade-pkg/src").unlink()
                (ws / "facade-pkg/src").mkdir()
                (ws / "facade-pkg/src/lib.rs").touch()
                out = ws.parent / "out/libantt_facade.dylib"
                build.compile_facade(ws, ws.parent / "target", out)
                made.append(out.read_bytes())
            self.assertFalse(os.fsencode(temp) in made[0], "the library names its folder")
            self.assertTrue(made[0] == made[1], "two folders gave two libraries: compare `otool -l` and `strings -a` of them")


class Dependencies(unittest.TestCase):
    def test_the_facade_of_the_mac_has_the_crates_that_bazel_gives_it(self):
        """A crate that only BUILD.bazel names shows as a build error on a Mac, and there only."""
        text = (build.RATTLE_DIR / "compiler" / "antt-facade" / "BUILD.bazel").read_text(encoding="utf-8")
        library = text[text.index("rust_library("):text.index("rust_test(")]
        of_bazel = {name.replace("_", "-") for name in re.findall(r'"@antt_src//:(\w+)"', library)}
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            with mock.patch.object(Path, "symlink_to"):  # not allowed to every account on Windows, and not read here
                workspace(ws / "ws")
            manifest = tomllib.loads((ws / "ws" / "facade-pkg" / "Cargo.toml").read_text(encoding="utf-8"))
        self.assertEqual(set(manifest["dependencies"]), of_bazel)


class Reuse(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.out = Path(temp.name)

    def compile(self, target, *, skip=True, fail=False):
        calls = []

        def step(compiler, folder, crate, kind, args, deps):
            calls.append(kind)
            data = args[1] if args[0] == "--target" else "legacy"
            (folder / f"core.{kind}").write_bytes(data.encode())
            if kind == "interface":
                (folder / "core.rtc").write_bytes(data.encode())
            elif fail:
                raise RuntimeError("interrupted")

        with mock.patch.object(build, "run_step", step):
            build.compile_graph(Path("compiler"), "library/core", self.out, jobs=1, skip_existing=skip, target=target)
        return calls

    def test_switch_in_both_directions_and_resume(self):
        self.compile(None, skip=False)
        for target in (build.TARGET, None):
            self.assertEqual(self.compile(target), ["interface", "mir"])
            self.assertEqual(self.compile(target), [])

    def test_unmarked_and_replaced_files(self):
        for suffix in ("interface", "rtc", "mir"):
            (self.out / f"core.{suffix}").write_bytes(b"legacy")
        self.assertEqual(self.compile(build.TARGET), ["interface", "mir"])
        (self.out / "core.rtc").write_bytes(b"legacy")
        self.assertEqual(self.compile(build.TARGET), ["interface"])
        (self.out / "core.mir").write_bytes(b"legacy")
        self.assertEqual(self.compile(build.TARGET), ["mir"])

    def test_interrupted_rebuild_cannot_leave_an_old_stamp(self):
        self.compile(None)
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            self.compile(None, skip=False, fail=True)
        self.assertEqual(self.compile(None), ["mir"])


class GivenFacade(unittest.TestCase):
    def stage(self, folder, *arguments):
        """`build-rattle` with its steps left out: what it took as the library, and whether it built one."""
        calls = []

        def write(out):
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"built")
            return out

        step = lambda compiler, stage_dir, *rest: write(stage_dir / "antt.shims")
        words = ["build_rattle.py", "build-rattle", str(folder / "rattle"), str(folder / "stage"), *arguments]
        with mock.patch.multiple(build, compile_graph=lambda *a, **k: calls.append("compile"), run_step=step, link_stage=lambda *a, **k: None,
                                 build_facade_dylib=lambda shims, out: write(out)), mock.patch.object(sys, "argv", words):
            try:
                build.main()
            except SystemExit as stop:
                return calls, stop.code
        return calls, (folder / "stage/libantt_facade.dylib").read_bytes()

    def test_a_given_library_is_taken_and_one_that_is_missing_is_refused_before_any_work(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp).resolve()
            (folder / "given.dylib").write_bytes(b"given")
            self.assertEqual(self.stage(folder, "--dylib", str(folder / "given.dylib")), (["compile"], b"given"))
            self.assertEqual(self.stage(folder), (["compile"], b"built"))
            for wrong in (folder / "givne.dylib", folder):  # a folder is no library either
                with self.subTest(wrong=wrong):
                    calls, said = self.stage(folder, "--dylib", str(wrong))
                    self.assertEqual((calls, said), ([], f"there is no file {wrong} to take as libantt_facade.dylib"))


class SelfHost(unittest.TestCase):
    def test_it_names_the_library_only_if_there_is_one(self):
        script = Path(build.__file__).with_name("rattle-macos")
        tool = importlib.util.module_from_spec(importlib.util.spec_from_loader(
            "rattle_macos", importlib.machinery.SourceFileLoader("rattle_macos", str(script))))
        tool.__spec__.loader.exec_module(tool)
        with tempfile.TemporaryDirectory() as temp:
            library = Path(temp).resolve() / "build/libantt_facade.dylib"
            library.parent.mkdir()
            for present in (False, True):
                if present:
                    library.touch()
                with self.subTest(present=present), mock.patch.object(tool, "REPO_DIR", library.parents[1]), \
                        mock.patch.object(tool.subprocess, "run") as run, contextlib.redirect_stdout(io.StringIO()):
                    tool.cmd_selfhost(argparse.Namespace(jobs=8))
                stages = [call.args[0] for call in run.call_args_list if "build-rattle" in call.args[0]]
                self.assertEqual(len(stages), 2)
                for stage in stages:
                    self.assertEqual([stage[i + 1] for i, word in enumerate(stage) if word == "--dylib"], [str(library)] if present else [])


class OlderCompiler(unittest.TestCase):
    @unittest.skipIf(sys.platform == "win32", "the compiler is a shell script")
    def test_a_compiler_that_takes_no_target_is_named_with_the_flag_that_helps(self):
        with tempfile.TemporaryDirectory() as temp:
            compiler = Path(temp) / "rattle"
            compiler.write_text("#!/bin/sh\necho 'error: only `build` and `verdict` take an ARM64 `--target`' >&2\nexit 1\n", encoding="utf-8")
            compiler.chmod(0o755)
            command = [sys.executable, "-B", build.__file__, "check-crate", str(compiler), "library/core", str(Path(temp) / "out")]
            run = subprocess.run(command, capture_output=True, text=True)
            self.assertEqual(run.returncode, 1)
            self.assertIn("--older-compiler", run.stderr)
            self.assertNotIn("Traceback", run.stderr)
            run = subprocess.run([*command, "--older-compiler"], capture_output=True, text=True)
            self.assertIn("interface failed for library/core", run.stderr)


@unittest.skipIf(sys.platform == "win32", "the compiler is a shell script")
class Optimized(unittest.TestCase):
    """`build-optimized` with a stand-in for the compiler, which notes its words and writes its output."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.compiler, self.out = self.temp / "given/a-compiler", self.temp / "optimized"
        self.compiler.parent.mkdir()
        self.compiler_that("exit 0")
        self.facade = self.compiler.parent / "libantt_facade.dylib"
        self.facade.write_bytes(b"library")
        # The computed crates may not be there: any file does for the root of a crate.
        for patch in (mock.patch.object(build.gs, "crate_root", lambda crate: build.RATTLE_DIR / "roots" / crate.replace(":", "/")), mock.patch("builtins.print")):
            patch.start()
            self.addCleanup(patch.stop)

    def compiler_that(self, ends):
        self.compiler.write_text(f"""#!/bin/sh
pwd > '{self.temp}/words'
for word; do echo "$word" >> '{self.temp}/words'; [ "$last" != --output ] || echo made > "$word"; last=$word; done
{ends}
""", encoding="utf-8")
        self.compiler.chmod(0o755)

    def run_main(self, *words):
        with mock.patch.object(sys, "argv", ["build_rattle.py", "build-optimized", str(self.compiler), str(self.out), *words]):
            build.main()
        return (self.temp / "words").read_text(encoding="utf-8").splitlines()

    def test_the_compiler_is_given_these_words_and_every_crate(self):
        folder, *words = self.run_main("-j", "3")
        self.assertEqual(Path(folder), build.RATTLE_DIR)
        crates = build.gs.all_crates("compiler/cli/rattle")
        options, listed = words[:-len(crates)], words[-len(crates):]
        self.assertEqual(options, ["build", "--unproved", "--unchecked", "--target", "arm64-macos", "-O3", "--no-fallback", "--threads", "3",
                                   "--library-crates", "core,os,access,heap,global,alloc,std", "--crate-name", "rattle",
                                   "--image", "@loader_path/libantt_facade.dylib", "--env", "cli/RATTLE_HOST_TARGET=arm64-macos",
                                   "--output", str(self.out / "rattle")])
        self.assertIn("compiler/backend/arm64", {crate.partition(":")[0].removesuffix("/stub") for crate in crates})
        known = set()
        for crate, word in zip(crates, listed):
            given, *below = word.split(",")
            self.assertEqual(given, f"{build.crate_name(crate)}=roots/{crate.replace(':', '/')}")
            self.assertEqual(below, [build.crate_name(it) for it in build.gs.deps_of(crate)])
            self.assertLessEqual(set(below), known)
            known.add(given.partition("=")[0])
        self.assertEqual(len(known), len(crates))

    def test_version_and_commit_reach_the_compiler(self):
        build.build_optimized(self.compiler, self.out, 1, ["RATTLE_VERSION=1.2.3", "RATTLE_COMMIT=abc"])
        words = (self.temp / "words").read_text(encoding="utf-8").splitlines()
        self.assertEqual([words[i + 1] for i, word in enumerate(words) if word == "--env"],
                         ["cli/RATTLE_HOST_TARGET=arm64-macos", "cli/RATTLE_VERSION=1.2.3", "cli/RATTLE_COMMIT=abc"])

    def test_the_result_lies_beside_its_library(self):
        self.run_main()
        self.assertEqual((self.out / "rattle").read_text(encoding="utf-8"), "made\n")
        self.assertEqual((self.out / "libantt_facade.dylib").read_bytes(), b"library")

    def test_a_directory_cannot_take_the_place_of_the_library(self):
        destination = self.out / self.facade.name
        destination.mkdir(parents=True)
        with self.assertRaisesRegex(IsADirectoryError, self.facade.name):
            self.run_main()
        self.assertEqual(list(destination.iterdir()), [])
        self.assertFalse((self.out / "rattle").exists())

    def test_warnings_reach_the_caller_even_when_the_build_succeeds(self):
        self.compiler_that("echo 'warning: --unproved --unchecked' >&2")
        with mock.patch.object(sys, "stderr", new_callable=StringIO) as errors:
            self.run_main()
        self.assertIn("warning: --unproved --unchecked", errors.getvalue())

    def test_a_failure_leaves_no_compiler_not_even_an_older_one(self):
        self.run_main()
        self.compiler_that("echo no memory >&2; exit 1")
        with self.assertRaisesRegex(RuntimeError, "no memory"):
            self.run_main()
        self.assertFalse((self.out / "rattle").exists())
        self.compiler_that(f"rm '{self.facade}'")
        with self.assertRaises(FileNotFoundError):
            self.run_main()
        self.assertFalse((self.out / "rattle").exists())

    def test_an_older_result_goes_before_anything_can_fail(self):
        self.run_main()
        self.compiler.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        with self.assertRaises(FileNotFoundError):
            self.run_main()
        self.assertFalse((self.out / "rattle").exists())
        self.compiler_that("exit 0")
        self.run_main()
        self.facade.unlink()
        with self.assertRaisesRegex(RuntimeError, "libantt_facade.dylib is missing"):
            self.run_main()
        self.assertFalse((self.out / "rattle").exists())

    def test_it_never_writes_into_the_folder_of_the_given_compiler(self):
        self.out.symlink_to(self.compiler.parent)
        (self.out / "rattle").write_text("another compiler", encoding="utf-8")
        with self.assertRaisesRegex(RuntimeError, "name another folder"):
            build.build_optimized(self.compiler, self.out, 1)
        self.assertEqual((self.out / "rattle").read_text(encoding="utf-8"), "another compiler")


if __name__ == "__main__":
    unittest.main()
