#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""What check_programs.py decides without a compiler."""
from pathlib import Path
import errno
import subprocess
import sys
import tempfile
from tempfile import TemporaryDirectory
from unittest import mock
import unittest
from unittest.mock import patch

import check_programs


class GeneratedRoots(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        patcher = patch.object(check_programs, "RATTLE", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.builder = check_programs.Builder(Path(__file__), self.root, 1)

    def files(self, outputs):
        folder = self.root / "compiler/source-hash"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "BUILD.bazel").write_text(
            f'genrule(name="source", outs={outputs!r}, cmd="exit 1")\n'
            'rattle_library(name="hash", srcs=["source"], root="source")\n')
        crate = self.builder.graph.crate("//compiler/source-hash:hash")
        return self.builder.files(crate, False, [])

    def test_a_generated_root_uses_the_output_of_the_rule(self):
        file = self.root / "build/compiler/source-hash/src/lib.rt"
        file.parent.mkdir(parents=True)
        file.write_text("first")
        found, key = self.files(["src/lib.rt"])
        self.assertEqual(found, file)
        file.write_text("second")
        crate = self.builder.graph.crate("//compiler/source-hash:hash")
        self.assertNotEqual(self.builder.files(crate, False, [])[1], key)

    def test_the_cache_key_names_the_selected_output(self):
        folder = self.root / "build/compiler/source-hash/src"
        folder.mkdir(parents=True)
        (folder / "lib.rt").write_text("first")
        (folder / "other.rt").write_text("second")
        _, key = self.files(["src/lib.rt"])
        self.builder = check_programs.Builder(Path(__file__), self.root, 1)
        self.assertNotEqual(self.files(["src/other.rt"])[1], key)

    def test_the_rule_does_not_supply_a_missing_file(self):
        with self.assertRaises(check_programs.Unsupported):
            self.files(["src/lib.rt"])

    def test_two_outputs_do_not_pick_a_root(self):
        file = self.root / "build/compiler/source-hash/src/lib.rt"
        file.parent.mkdir(parents=True)
        file.write_text("first")
        (file.parent.parent / "source").write_text("stale")
        with self.assertRaises(check_programs.Unsupported):
            self.files(["src/lib.rt", "src/other.rt"])


class Exceptions(unittest.TestCase):
    LARGE = ("//tests/arrays/large:large_test", "//tests/arrays/large:large.baseline_test")

    def test_the_large_image_is_excepted_before_macos_27_only(self):
        for name in self.LARGE:
            self.assertIn("0x180000000", check_programs.reason_against(name, "15.8.3"))
            self.assertIsNone(check_programs.reason_against(name, "27.0.1"))
            self.assertIsNone(check_programs.reason_against(name, ""))

    def test_a_plain_entry_holds_on_every_version(self):
        name = "//library/std/tests/system/dns:messages_test"
        for version in ("15.8.3", "27.0.1", ""):
            self.assertEqual(check_programs.reason_against(name, version), "the test names the loopback interface `lo`, and macOS calls it `lo0`")


class Verdicts(unittest.TestCase):
    def test_a_limit_that_an_option_sets_ends_with_3(self):
        limit = b"error: this needs more than `--max-macro-depth` allows\n"
        search = b"error: an associated type is too large for `--search-depth`\n"
        for message in (limit, search, b"error: x\n" + limit):
            self.assertEqual(check_programs.errors_status(message), 3)
        for message in (b"error: nothing named `x`\n", b"error: pass `--max-macro-depth`\n"):
            self.assertEqual(check_programs.errors_status(message), 1)

    def test_the_first_line_that_differs_is_named(self):
        self.assertEqual(check_programs.first_difference(b"a\nb\nc", b"a\nx\nc"), "line 2 is b'b', not b'x'")
        self.assertEqual(check_programs.first_difference(b"a", b"a\nb"), "line 2 is None, not b'b'")

    def test_a_file_for_the_mac_stands_in_for_the_expected_output(self):
        with TemporaryDirectory() as folder, mock.patch.object(check_programs, "RATTLE", Path(folder)):
            place = Path(folder) / "tests/a"
            place.mkdir(parents=True)
            (place / "x.stdout").write_bytes(b"36")
            given = {"output": "x.stdout"}
            self.assertEqual(check_programs.expected_output(given, "tests/a"), b"36")
            (place / "x.arm64-macos.stdout").write_bytes(b"63")
            self.assertEqual(check_programs.expected_output(given, "tests/a"), b"63")
            (place / "x.arm64-macos.stdout").write_bytes(b"36")
            with self.assertRaises(check_programs.Failure):
                check_programs.expected_output(given, "tests/a")
        self.assertEqual(check_programs.expected_output({}, "tests/a"), b"")


class Printing(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="printing test ")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.folder = self.root / "compiler/tests"
        self.folder.mkdir(parents=True)
        (self.folder / "stdout").write_bytes(b"ok\n")
        patcher = patch.object(check_programs, "RATTLE", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.scratch = self.root / "scratch"
        self.scratch.mkdir()
        self.program = self.root / "hello"
        self.program.write_bytes(b"stand-in")
        self.builder = unittest.mock.Mock()
        self.builder.program.return_value = self.program

    def check(self, in_source=False, returncode=0, stdout=b"ok\n"):
        (self.folder / "BUILD.bazel").write_text(
            f'printing_test(name="print_me", in_source={in_source!r}, arguments=["one argument"])\n')
        graph = check_programs.Graph()
        label = "//compiler/tests:print_me"
        self.assertTrue(graph.crate(label).is_binary)
        test = graph.tests[label]
        with patch.object(check_programs, "run_limited") as run:
            run.return_value = unittest.mock.Mock(returncode=returncode, stdout=stdout, stderr=b"")
            check_programs.checks_of(self.builder, test)[label](self.scratch)
        run.assert_called_once()
        command = run.call_args.args[0]
        sources = self.root if in_source else self.scratch / "runfiles"
        program = self.program if in_source else sources / "compiler/tests/print_me"
        self.assertEqual(command[0], "/usr/bin/sandbox-exec")
        self.assertIn("-f", command)
        profile = command.index("-f")
        self.assertEqual(command[1:profile:2], ["-D"] * 3)
        params = [f"PROGRAM={program}", f"SOURCES={sources}", f"SCRATCH={self.scratch}"]
        self.assertCountEqual(command[2:profile:2], params)
        self.assertEqual(command[profile + 1:profile + 3], [str(check_programs.MACOS / "printing.sb"), str(program)])
        return run.call_args

    @unittest.skipUnless(sys.platform == "darwin", "uses the macOS sandbox")
    def test_printing_can_write_only_in_scratch_and_cannot_bind_a_socket(self):
        source = Path(__file__).parent / "tests/printing_sandbox.c"
        probe = self.root / "probe"
        subprocess.run(["/usr/bin/cc", str(source), "-o", str(probe)], check=True, timeout=60)
        sibling = self.root / "scratch sibling"
        sibling.mkdir()
        folders = (self.scratch, self.folder, sibling)

        # Check all three locations and the loopback bind before applying the profile.
        control = [str(folder / "control") for folder in folders]
        self.assertEqual(subprocess.check_output([str(probe), *control], cwd=self.folder, timeout=10), b"0 0 0 0\n")

        markers = [folder / "marker" for folder in folders]
        output = check_programs.run_in_sandbox(probe, list(map(str, markers)), self.folder,
                                               self.folder.parent, self.scratch)
        inside, sources, outside, network = map(int, output.split())
        self.assertEqual(inside, 0)
        for operation, result in (("source", sources), ("sibling", outside), ("bind", network)):
            self.assertIn(result, (errno.EPERM, errno.EACCES), operation)
        self.assertEqual([p.exists() for p in markers], [True, False, False])

    def test_in_source_gets_the_package_and_the_writable_folder_first(self):
        call = self.check(in_source=True)
        self.assertEqual(call.kwargs["cwd"], self.folder)
        self.assertEqual(call.args[0][-2:], [str(self.scratch), "one argument"])

    def test_a_plain_test_gets_no_extra_argument(self):
        call = self.check()
        self.assertEqual(call.kwargs["cwd"], self.scratch / "runfiles")
        here = call.kwargs["cwd"]
        self.assertEqual(call.args[0][-2:], [str(here / "compiler/tests/print_me"), "one argument"])
        self.assertEqual((here / "compiler/tests/stdout").read_bytes(), b"ok\n")

    def test_compare_rejects_a_changed_byte_or_a_nonzero_status(self):
        for output in [b"ok", b"ok\r\n", b"ok\nmore", b"\xff\n"]:
            with self.subTest(output=output), self.assertRaises(check_programs.Failure):
                self.check(in_source=True, stdout=output)
        with self.assertRaises(check_programs.Failure):
            self.check(in_source=True, returncode=1)

    def test_a_program_with_more_executables_cannot_pass_on_stdout_alone(self):
        (self.folder / "runs").mkdir()
        (self.folder / "runs/another.stdout").touch()
        with self.assertRaisesRegex(check_programs.Unsupported, "x86-64 Linux executables"):
            self.check(in_source=True)
        self.builder.program.assert_not_called()

    def test_a_missing_printed_dependency_fails_instead_of_skipping_the_test(self):
        (self.folder / "BUILD.bazel").write_text(
            'printed_crate(name="tables", uses_core=False)\n'
            'printing_test(name="print_me", deps=[":tables"], uses_core=False)\n')
        builder = check_programs.Builder(Path(__file__), self.root, 1)
        builder.graph.read("compiler/tests")
        test = builder.graph.tests["//compiler/tests:print_me"]
        with self.assertRaisesRegex(check_programs.Failure, r"//compiler/tests:src/lib\.rt.*generate_sources\.py"):
            check_programs.check_printing(builder, test, self.scratch)
        # A different rule using the same builder can still leave this dependency to Bazel.
        with self.assertRaises(check_programs.Unsupported):
            builder.crate("//compiler/tests:tables")

    def test_missing_expected_output_is_a_failure(self):
        (self.folder / "stdout").unlink()
        with self.assertRaises(check_programs.Failure):
            self.check(in_source=True)


class CaseFiles(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.package = self.root / "compiler/typeck/tests"
        self.package.mkdir(parents=True)
        (self.package / "BUILD.bazel").write_text(
            'load("//bazel:runfiles.bzl", "runfile")\n'
            'load(":defs.bzl", "program_test")\n'
            'program_test(name="cases_test", program="//compiler/typeck/tests/run:run_cases",\n'
            '             args=["core=" + runfile("library/core/src"), "cases=" + runfile("compiler/typeck/tests/cases")],\n'
            '             data=["//library/core:core_files", "cases/one.rt"])\n')
        for name in ("library/core/BUILD.bazel", "library/core/src/lib.rt", "compiler/typeck/tests/cases/one.rt",
                     "compiler/typeck/tests/cases/two.rt"):
            file = self.root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(name)
        patcher = patch.object(check_programs, "RATTLE", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.builder = unittest.mock.Mock()
        self.builder.crate.return_value = object()
        self.label = "//compiler/typeck/tests:cases_test"
        graph = check_programs.Graph()
        graph.read("compiler/typeck/tests")
        self.checks = check_programs.checks_of(self.builder, graph.tests[self.label])

    def test_runs_the_declared_binary_with_its_arguments_and_data(self):
        for suffix, level in (("_test", []), (".baseline_test", ["--baseline"])):
            scratch = self.root / suffix
            scratch.mkdir()
            with patch.object(check_programs, "run_in_sandbox", return_value=b"") as run:
                self.checks[self.label + suffix](scratch)
            self.builder.crate.assert_called_with("//compiler/typeck/tests/run:run_cases")
            self.builder.program.assert_called_with(self.builder.crate.return_value, level)
            args = run.call_args.args
            self.assertEqual(args[1], ["core=library/core/src", "cases=compiler/typeck/tests/cases"])
            for name in ("library/core/src/lib.rt", "compiler/typeck/tests/cases/one.rt"):
                self.assertEqual((args[2] / name).read_text(), name)
            self.assertFalse((args[2] / "compiler/typeck/tests/cases/two.rt").exists())

    def test_a_missing_fixture_is_a_failure(self):
        (self.package / "cases/one.rt").unlink()
        with self.assertRaises(check_programs.Failure):
            self.checks[self.label + "_test"](self.root)

    def test_a_missing_library_filegroup_fails_before_launch(self):
        (self.root / "library/core/BUILD.bazel").unlink()
        with self.assertRaisesRegex(check_programs.Failure, "core_files"):
            self.checks[self.label + "_test"](self.root)
        self.builder.program.assert_not_called()

    def test_invalid_runfile_paths_are_not_staged(self):
        with self.assertRaises(check_programs.Failure):
            check_programs.case_files("//compiler/typeck/tests:../tests/cases/one.rt")

    def test_interpret_cannot_feed_the_program_its_runfiles(self):
        with self.assertRaises(check_programs.Unsupported):
            self.checks[self.label + "_interpreter_test"](self.root)


class GoesOn(unittest.TestCase):
    def test_a_check_that_breaks_is_one_failure_and_the_next_one_runs(self):
        def broken(scratch):
            raise OSError("no room")

        test = mock.Mock(kind="program_test", attributes={})
        ran = []
        checks = {"a": broken, "b": lambda scratch: ran.append("b")}
        with patch.object(check_programs, "Builder"), patch.object(check_programs, "labels_of", return_value=["t"]), \
                patch.object(check_programs, "checks_of", return_value=checks), \
                patch.object(check_programs, "reason_against", return_value=None), \
                patch.object(sys, "argv", ["check_programs.py", "--jobs", "1"]), patch("builtins.print") as said:
            check_programs.Builder.return_value.graph.tests = {"t": test}
            with self.assertRaises(SystemExit) as end:
                check_programs.main()
        self.assertEqual((end.exception.code, ran), (1, ["b"]))
        lines = [str(call.args[0]) for call in said.call_args_list]
        self.assertTrue(any(line.startswith("FAILED   a ") and line.endswith("OSError: no room") for line in lines), lines)
        self.assertEqual(lines[-1], "1 FAILED, 1 ok")


class Selection(unittest.TestCase):
    """Which tests a command line names, by the script itself. A stand-in for `rattle` is enough: `--kind` leaves no check to run."""

    def run_it(self, *arguments):
        return subprocess.run([sys.executable, "-B", check_programs.__file__, "--compiler", __file__, "--kind", "none", *arguments],
                              capture_output=True, text=True)

    def labels(self, *patterns):
        return check_programs.labels_of(check_programs.Graph(), patterns)

    def test_a_name_that_no_test_has_is_refused_beside_one_that_is_right(self):
        lints = "//tests/unproved:lints_test"
        explained = "//tests/unproved:explained_test"
        self.assertEqual(self.labels(lints, explained), [lints, explained])
        for wrong in ("//tests/unproved:lint_test", "//tests/unproved:ints_test", "//tests/unprovedd:lints_test", "tests/unprovedd/..."):
            with self.subTest(wrong=wrong):
                run = self.run_it(lints, wrong)
                self.assertEqual((run.returncode, run.stderr), (1, f"no test matches {wrong}\n"))
        run = self.run_it("//library/core", lints, "//tests/unproved:lint_test")  # a package without tests, and a name
        self.assertEqual((run.returncode, run.stderr), (1, "no test matches //library/core, //tests/unproved:lint_test\n"))

    def test_the_default_packages_all_have_tests(self):
        for pattern in check_programs.DEFAULT_PACKAGES:
            self.assertTrue(self.labels(pattern), pattern)

    def test_a_part_that_is_not_there_is_refused(self):
        self.assertEqual([check_programs.part_of(it) for it in ("0/1", "0/4", "3/4")], [(0, 1), (0, 4), (3, 4)])
        run = self.run_it("--shard=0/1", "//tests/unproved:lints_test")  # it gets as far as `--kind`
        self.assertEqual((run.returncode, run.stderr), (1, "there are no tests\n"))
        for wrong in ("4/4", "1/0", "0/0", "-1/4", "1", "1/", "0/4x", "a/b"):
            with self.subTest(wrong=wrong):
                run = self.run_it("--shard=" + wrong, "//tests/unproved:lints_test")
                self.assertEqual(run.returncode, 2)
                self.assertIn(f"{wrong!r} is no part. They count from 0", run.stderr)
                self.assertNotIn("Traceback", run.stderr)


if __name__ == "__main__":
    unittest.main()
