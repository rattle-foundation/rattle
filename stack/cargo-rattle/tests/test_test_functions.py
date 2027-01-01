# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle test` in a package: the `#[test]` functions.

Three layers, as in test_doc_tests.py. Reading the compiler's list, the arguments after `--`, the
outcome of a test and the choice of the programs are pure and run everywhere. The running uses a
stand-in for the compiler, so it needs a POSIX shell: what it links is a script that ends with the
status that the test's id asks for. The last layer runs the real compiler, on Linux and Windows, and
runs only when $RATTLE_COMPILER names a compiler package (the folder with `rattle` and `std/`).

Run: python3 -m unittest discover -s tests -v
"""

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, interface_package, run_cargo_rattle

REAL = os.environ.get("RATTLE_COMPILER")
HARNESS = Path(__file__).resolve().parents[3] / "rattle" / "bazel" / "harness"
PANIC = 132  # one of the statuses that are a panic on every system (a shell's 128 + SIGILL)


def write(folder, files):
    for name, text in files.items():
        file = folder / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(textwrap.dedent(text), encoding="utf-8", newline="\n")


class TheList(unittest.TestCase):
    def test_names_lose_their_crate_and_come_sorted_as_cargo_lists_them(self):
        found = cargo_rattle.parse_test_list(
            "0b demo::tests::late\n0a demo::early ignored\n"
            "0c demo::tests::boom panics 626f6f6d\n0d demo::tests::any panics \n")
        self.assertEqual(found, [("0a", "early", "ignored", b""),
                                 ("0d", "tests::any", "panics", b""),
                                 ("0c", "tests::boom", "panics", b"boom"),
                                 ("0b", "tests::late", "returns", b"")])

    def test_the_harness_agrees_with_the_one_of_the_bazel_rules(self):
        protocol = (HARNESS / "protocol.rt").read_text(encoding="utf-8")
        said = {name: int(value) for name, value in
                re.findall(r"const (\w+): u8 = (\d+);", protocol)}
        self.assertEqual(said, {"PASSED": cargo_rattle._TEST_PASSED,
                                "RETURNED_AN_ERROR": cargo_rattle._TEST_RETURNED_AN_ERROR,
                                "NO_SUCH_TEST": cargo_rattle._NO_SUCH_TEST})
        for io, macro in ((False, "with_tests"), (True, "with_io_tests")):
            text = cargo_rattle._harness_text(io)
            self.assertIn("builtin # %s }" % macro, text)
            self.assertEqual("always io" in text, io)


    def test_the_harness_knows_each_test_by_name_for_one_that_starts_itself(self):
        tests = cargo_rattle.parse_test_list(
            "0b demo::tests::late\n0a demo::early ignored\n0c demo::tests::boom panics 626f6f6d\n")
        text = cargo_rattle._harness_text(False, tests)
        self.assertIn('    (0x0a, "early", 1),\n    (0x0c, "tests::boom", 2),\n    (0x0b, "tests::late", 0),\n', text)
        for argument in ("--exact", "--nocapture", "--ignored", "--include-ignored", "--list", "--test-threads"):
            self.assertIn('"%s"' % argument, text)


class Outcomes(unittest.TestCase):
    def outcome(self, status, kind="returns", expected=b"", output="", checks=True):
        return cargo_rattle.test_outcome(status, kind, expected, output, checks)

    def test_only_the_harness_status_for_a_return_passes(self):
        self.assertEqual(self.outcome(50), (True, ""))
        self.assertFalse(self.outcome(0)[0], "a test that ends the program has not passed")
        self.assertFalse(self.outcome(51)[0])
        self.assertFalse(self.outcome(PANIC)[0])
        for status in (0, 7, 101):  # `std::process::exit` in a test
            self.assertEqual(self.outcome(status), (False, "note: the program ended with status %d before the test "
                                                           "returned" % status))
        passed, note = self.outcome(-5)
        self.assertFalse(passed)
        self.assertIn("crashed", note)
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", True):
            self.assertIn("0xc0000005", self.outcome(0xC0000005)[1])

    def test_should_panic_needs_a_panic_with_the_expected_text(self):
        said = "note: boom is only said here\npanicked at src/lib.rt:2:5:\nindex out of bounds\n"
        self.assertTrue(self.outcome(PANIC, "panics", b"out of bounds", said)[0])
        self.assertTrue(self.outcome(PANIC, "panics", b"", "")[0])
        self.assertFalse(self.outcome(PANIC, "panics", b"boom", said)[0],
                         "text before the panic is not its message")
        passed, note = self.outcome(50, "panics")
        self.assertEqual((passed, note), (False, "note: test did not panic as expected"))
        self.assertFalse(self.outcome(-5, "panics")[0], "a crash is no panic")
        self.assertIn("prints no panic message",
                      self.outcome(PANIC, "panics", b"boom", "", checks=False)[1])


class Arguments(unittest.TestCase):
    def test_what_follows_the_dashes_is_for_the_tests(self):
        opts = cargo_rattle.parse_libtest_args(
            "a", ["b", "--exact", "--nocapture", "--skip", "c", "--skip=d", "--test-threads=3"])
        self.assertEqual((opts.filters, opts.skip, opts.exact, opts.nocapture, opts.threads),
                         (["a", "b"], ["c", "d"], True, True, 3))

    def test_the_default_follows_the_quota_and_what_is_asked_for_wins(self):
        def threads(*rest):
            return cargo_rattle.parse_libtest_args(None, list(rest)).threads

        with mock.patch.dict(os.environ), mock.patch.object(cargo_rattle, "_default_threads", lambda: 1234567):
            os.environ.pop("RUST_TEST_THREADS", None)
            self.assertEqual(threads(), 1234567)
            os.environ["RUST_TEST_THREADS"] = "7"
            self.assertEqual(threads(), 7)
            self.assertEqual(threads("--test-threads=9"), 9)

    def test_what_is_not_supported_is_refused_and_not_ignored(self):
        for words in (["--format=json"], ["--bench"], ["--test-threads", "0"], ["--skip"]):
            with self.assertRaises(SystemExit, msg=words):
                cargo_rattle.parse_libtest_args(None, words)

    def test_filters_skip_and_ignored_choose_as_libtest_does(self):
        tests = [("1", "tests::add", "returns", b""), ("2", "tests::adds_two", "ignored", b"")]

        def names(filter_, *rest):
            opts = cargo_rattle.parse_libtest_args(filter_, list(rest))
            return [t[1] for t in cargo_rattle.select_tests(tests, opts)]

        self.assertEqual(names("add"), ["tests::add", "tests::adds_two"])
        self.assertEqual(names("tests::add", "--exact"), ["tests::add"])
        self.assertEqual(names("add", "--exact"), [])
        self.assertEqual(names(None, "--skip", "two"), ["tests::add"])
        self.assertEqual(names(None, "--ignored"), ["tests::adds_two"])

    def test_an_ignored_test_still_says_whether_it_should_panic(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "a.rt"
            file.write_text('#[test]\n#[ignore = "slow"]\n// #[should_panic]\nfn a() {}\n\n'
                            '#[test]\n#[should_panic(expected = "a \\"b\\"")]\n#[ignore]\n'
                            "fn b() {}\n", encoding="utf-8")
            self.assertEqual(cargo_rattle._ignored_attributes(file, 4), (False, b"", "slow"))
            self.assertEqual(cargo_rattle._ignored_attributes(file, 9), (True, b'a "b"', None))

    def test_an_ignored_test_is_read_in_the_file_that_the_build_took(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            write(folder, {"src/lib.rt": "mod ffi;\n", "src/ffi.rt": "#[test]\n#[ignore = \"slow\"]\nfn a() {}\n",
                           "src/ffi.windows.rt": "#[test]\n#[ignore = \"no network\"]\nfn a() {}\n"})
            target = argparse.Namespace(crate=argparse.Namespace(name="tiny", root=folder / "src/lib.rt", folder=folder),
                                        tests=[("1", "ffi::a", "ignored", b"")])
            for windows, reason in ((True, "no network"), (False, "slow")):
                with self.subTest(windows=windows), mock.patch.object(cargo_rattle, "IS_WINDOWS", windows):
                    self.assertEqual(cargo_rattle._ignored_of(argparse.Namespace(folder=folder), target),
                                     {"ffi::a": (False, b"", reason)})


# A compiler that writes each file it is asked for. `test-list` answers with the file `list` beside the
# root, and `link` writes a script that ends with the status that the test's id ends in.
FAKE_COMPILER = """#!/bin/sh
step=$1
out= root= crate= prev=
for word in "$@"; do
    case $prev in --output|--codegen-output|--export-output) : > "$word"; [ $prev = --output ] && out=$word ;; esac
    [ "$prev" = --crate-name ] && crate=$word
    prev=$word
    root=$word
done
[ "$step" = interface ] && case "$*" in *"--checks x"*) exit 1 ;; esac
if [ "$step" = test-list ]; then
    list=$(dirname "$root")/$crate.list
    [ -f "$list" ] || { echo "error: \\`$crate\\` has no tests" >&2; exit 1; }
    cp "$list" "$out"
fi
if [ "$step" = link ]; then
    printf '#!/bin/sh\\necho "output of $1"\\nexit $(( 0x$1 %% 256 ))\\n' > "$out"
    chmod +x "$out"
fi
exit 0
"""
MANIFEST = json.dumps({"name": "tiny", "version": "0.1.0",
                       "crates": {"tiny": {"path": ".", "deps": ["std"]}}})
# the last byte of an id is the status: 0x32 = 50 passed, 0x84 = 132 panicked, 0x33 = 51 returned an error
LIST = ("132 tiny::tests::good\n" "233 tiny::tests::bad\n" "384 tiny::tests::boom panics \n"
        "432 tiny::tests::later ignored\n")


class LeftOut(unittest.TestCase):
    """The tests that only a build that unwinds has, found in the source."""

    def behind(self, files):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            write(root, files)
            crate = cargo_rattle.Crate("demo", root, root / "src" / "lib.rs", "lib", [], None, {})
            return sorted(cargo_rattle._tests_behind_unwind(crate, root))

    def test_those_behind_panic_unwind_are_found_in_items_modules_and_files(self):
        self.assertEqual(self.behind({"src/lib.rs": """\
            #[cfg(test)]
            mod tests;
            #[cfg(all(test, panic = "unwind"))]
            mod unwinding;
            """, "src/tests.rs": """\
            #[test]
            fn plain() {}
            #[cfg(panic = "unwind")]
            #[test]
            fn caught() {}
            #[cfg(panic = "unwind")]
            mod inner {
                #[test]
                fn nested() {}
                fn helper() {}
            }
            """, "src/unwinding.rs": """\
            #![cfg(test)]
            #[test]
            #[should_panic]
            fn in_a_file() {}
            """}), ["tests::caught", "tests::inner::nested", "unwinding::in_a_file"])

    def test_what_cargo_test_would_not_run_here_either_is_not_counted(self):
        self.assertEqual(self.behind({"src/lib.rs": """\
            #[cfg(all(panic = "unwind", target_os = "none"))]
            #[test]
            fn elsewhere() {}
            #[cfg(all(panic = "unwind", feature = "extra"))]
            #[test]
            fn behind_a_feature() {}
            #[cfg(panic = "abort")]
            #[test]
            fn aborting() {}
            #[cfg(any(panic = "unwind", panic = "abort"))]
            #[test]
            fn always() {}
            // #[cfg(panic = "unwind")] #[test] fn in_a_comment() {}
            """}), [])

    def test_the_note_counts_and_names_them_only_when_asked(self):
        target = cargo_rattle._TestTarget("lib", "demo", None)
        one = cargo_rattle._left_out_note([(target, "tests::a")], False)
        self.assertEqual(one, "note: at least 1 test was left out: built with panic=abort, and it is behind "
                              "`cfg(panic = \"unwind\")` (`-v` names it)")
        two = cargo_rattle._left_out_note([(target, "tests::a"), (target, "tests::b")], True)
        self.assertIn("at least 2 tests were left out", two)
        self.assertTrue(two.endswith(":\n    --lib: tests::a\n    --lib: tests::b"), two)

    def test_the_filters_choose_among_them(self):
        target = cargo_rattle._TestTarget("lib", "demo", mock.Mock())
        opts = cargo_rattle.parse_libtest_args(None, ["--skip", "b"])
        with mock.patch.multiple(cargo_rattle, _tests_behind_unwind=lambda crate, folder: {"a", "b"},
                                 _may_unwind=lambda root: True):
            found = cargo_rattle._left_out_tests(mock.Mock(), [target], opts)
        self.assertEqual([name for _, name in found], ["a"])

    def test_a_scan_that_cannot_be_made_leaves_the_run_as_it_is_without_a_note(self):
        for fault in (RecursionError("deep"), OSError("denied"), SystemExit("cargo rattle: a link"),
                      IndexError(), UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad")):
            with self.subTest(fault=fault):
                out, err = self.run_listing(mock.Mock(side_effect=fault))
                self.assertNotIn("left out", err)
                answer = json.loads(out.splitlines()[-1])
                self.assertTrue(answer["success"])
                self.assertNotIn("left_out", answer)

    def test_ctrl_c_during_the_scan_still_interrupts(self):
        with self.assertRaises(SystemExit) as ended:
            self.run_listing(mock.Mock(side_effect=KeyboardInterrupt))
        self.assertEqual(ended.exception.code, cargo_rattle._BUILD_INTERRUPTED)

    def test_sources_without_the_string_unwind_are_not_scanned(self):
        with mock.patch.object(cargo_rattle, "_scan_crate", mock.Mock(side_effect=AssertionError("scanned"))):
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder).resolve()
                write(root, {"src/lib.rs": "#[test]\nfn plain() {}\n", "src/target/old.rs": '"unwind"', "src/notes.rs": "// catch_unwind"})
                self.assertFalse(cargo_rattle._may_unwind(root / "src" / "lib.rs"))
                write(root, {"src/deeper/mod.rs": "#[cfg(panic = \"unwind\")]\n"})
                self.assertTrue(cargo_rattle._may_unwind(root / "src" / "lib.rs"))

    def test_one_behind_not_panic_abort_is_looked_for_and_found(self):
        files = {"src/lib.rs": "#[cfg(not(panic = \"abort\"))]\n#[test]\nfn caught() {}\n"}
        self.assertEqual(self.behind(files), ["caught"])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            write(root, files)
            self.assertTrue(cargo_rattle._may_unwind(root / "src" / "lib.rs"))

    def run_listing(self, behind):
        """What `test -- --list --json` prints where BEHIND stands for the scan of the sources."""
        target = cargo_rattle._TestTarget("lib", "demo", mock.Mock(root=Path("src", "lib.rs")))
        job = mock.Mock(started=0.0, quiet=False, release=False, unchecked=False)
        job.out.__truediv__ = mock.Mock()
        job.project.folder, job.project.crates = Path.cwd(), {}
        args = argparse.Namespace(filter=None, rest=["--list"], quiet=False, json=True, doc=False, target=None,
                                  workspace=False, exclude=None, package=None, lib=False, bin=[], bins=False, test=[],
                                  tests=False, no_run=False, no_doc=True, no_fail_fast=False, unchecked=False,
                                  verbose=True)
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.multiple(cargo_rattle, Build=mock.Mock(return_value=job), _refuse_test_circles=mock.Mock(),
                                 build_tests=mock.Mock(),
                                 test_targets=mock.Mock(return_value=[target]), _lacks_checks=mock.Mock(return_value=False),
                                 _one_at_a_time=mock.Mock(return_value=contextlib.nullcontext()),
                                 _may_unwind=mock.Mock(return_value=True), _tests_behind_unwind=behind), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cargo_rattle.run_package_tests(args)  # returns: the exit status is 0
        return out.getvalue(), err.getvalue()

    def test_a_run_says_them_after_its_result_and_in_its_json_and_does_not_fail(self):
        out, err = self.run_listing(mock.Mock(return_value={"tests::caught"}))
        self.assertIn("note: at least 1 test was left out: built with panic=abort", err)
        self.assertIn("    --lib: tests::caught", err)
        answer = json.loads(out.splitlines()[-1])
        self.assertTrue(answer["success"])
        self.assertEqual(answer["left_out"], {"reason": "panic=abort", "at_least": 1, "tests": [
            {"target": "demo", "kind": "lib", "name": "tests::caught"}]})


@unittest.skipIf(os.name == "nt", "the stand-in compiler is a shell script")
class Running(unittest.TestCase):
    def setUp(self):
        self.enterContext(interface_package(windows=cargo_rattle.IS_WINDOWS))
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        base = Path(self._dir.name).resolve()
        self.package = base / "tiny"
        compiler = base / "compiler"
        (compiler / "std").mkdir(parents=True)
        for lib in ("core", "std"):
            (compiler / "std" / (lib + ".rti")).write_text("")
        rattle = compiler / "rattle"
        rattle.write_text(FAKE_COMPILER)
        rattle.chmod(rattle.stat().st_mode | stat.S_IXUSR)
        self.compiler = compiler
        write(self.package, {"Rattle.json": MANIFEST, "src/lib.rt": "pub fn f() {}\n",
                             "src/tiny.list": LIST,
                             "src/later.rt": "#[test]\n#[ignore]\nfn later() {}\n"})

    def run_tests(self, *argv):
        with _cwd(self.package):
            return run_cargo_rattle("test", "--compiler", str(self.compiler), *argv)

    def test_it_reports_each_test_as_cargo_does_and_exits_101(self):
        code, out, err = self.run_tests()
        self.assertEqual(code, 101, out + err)
        self.assertIn("running 4 tests", out)
        self.assertIn("test tests::good ... ok", out)
        self.assertIn("test tests::bad ... FAILED", out)
        self.assertIn("test tests::boom - should panic ... ok", out)
        self.assertIn("test tests::later ... ignored", out)
        self.assertIn("---- tests::bad stdout ----\noutput of 233", out)
        self.assertNotIn("output of 132", out, "a test that passes keeps its output to itself")
        self.assertIn("test result: FAILED. 2 passed; 1 failed; 1 ignored; 0 measured; 0 filtered out", out)
        self.assertIn("error: test failed, to rerun pass `--lib`", err)
        self.assertIn("nothing was proved", err)

    def test_where_nothing_proves_the_note_does_not_send_the_reader_to_prove(self):
        """A Mac and Windows: `prove` refuses there."""
        for none, said in ((True, "`cargo rattle prove`, not on this system yet, proves"),
                           (False, "`cargo rattle prove` proves")):
            with self.subTest(no_proofs=none), mock.patch.object(cargo_rattle, "no_proofs", lambda: none):
                code, out, err = self.run_tests("good")
                self.assertEqual(code, 0, out + err)
                self.assertIn(said, err)

    def test_a_program_named_test_and_its_tests_have_room_for_each_other(self):
        where = self.package / "target" / "debug"
        self.assertIn("(target/debug/test/harness_lib_tiny)", self.run_tests("good")[2])
        dep = self.package.parent / "dep"  # the program `test` of another package is not built here
        write(dep, {"Rattle.json": json.dumps({"name": "dep", "version": "0.1.0", "crates": {
            "dep": {"path": ".", "deps": []}, "test": {"path": "t", "deps": []}}}),
            "src/lib.rt": "", "t/src/main.rt": "fn main() {}\n"})
        with_dep = json.loads(MANIFEST)
        with_dep["packages"] = {"dep": {"version": "0.1.0", "path": "../dep"}}
        write(self.package, {"Rattle.json": json.dumps(with_dep)})
        self.assertIn("(target/debug/test/harness_lib_tiny)", self.run_tests("good")[2])
        write(self.package, {"Rattle.json": MANIFEST.replace("tiny", "test"), "src/main.rt": "fn main() {}\n",
                             "src/test.list": "132 test::tests::good\n"})
        code, out, err = self.run_tests()  # with a library too, and then `build` calls the program `test_main`
        self.assertEqual(code, 0, out + err)
        self.assertIn("(target/debug/test.d/harness_lib_test)", err)
        (self.package / "src" / "lib.rt").unlink()
        for first in ("build", "test"):  # each of them came first once
            shutil.rmtree(self.package / "target")
            with self.subTest(first=first), _cwd(self.package):
                for command in (first, "test", "build", "test"):
                    code, out, err = run_cargo_rattle(command, "--compiler", str(self.compiler))
                    self.assertEqual(code, 0, out + err)
                self.assertTrue((where / "test").is_file())
                self.assertIn("(target/debug/test.d/harness_bin_test)", err)
                self.assertIn("test tests::good ... ok", out)

    def test_adding_or_removing_a_library_keeps_the_program_and_harness_apart(self):
        write(self.package, {"Rattle.json": MANIFEST.replace("tiny", "test"), "src/main.rt": "fn main() {}\n",
                             "src/test.list": "132 test::tests::good\n"})
        lib = self.package / "src/lib.rt"
        for first in (True, False):
            shutil.rmtree(self.package / "target", ignore_errors=True)
            with self.subTest(library_first=first), _cwd(self.package):
                for library in (first, not first):
                    if library:
                        lib.write_text("pub fn f() {}\n")
                    elif lib.exists():
                        lib.unlink()
                    for command in ("build", "test"):
                        code, out, err = run_cargo_rattle(command, "--compiler", str(self.compiler))
                        self.assertEqual(code, 0, out + err)
                    self.assertIn("test tests::good ... ok", out)

    def test_a_filter_that_leaves_passing_tests_exits_0_and_json_says_that_nothing_was_proved(self):
        code, out, err = self.run_tests("good", "--json")
        self.assertEqual(code, 0, out + err)
        self.assertIn("1 passed; 0 failed; 0 ignored; 0 measured; 3 filtered out", out)
        said = json.loads(out.strip().splitlines()[-1])
        self.assertEqual((said["proved"], said["success"]), (False, True))
        self.assertEqual([(t["name"], t["outcome"]) for t in said["tests"]], [("tests::good", "ok")])

    def test_a_change_of_unchecked_links_anew(self):
        self.run_tests("good")
        with mock.patch.object(cargo_rattle.Build, "run", autospec=True,
                               side_effect=cargo_rattle.Build.run) as ran:
            self.run_tests("good", "--unchecked")
        self.assertIn("link", [call.args[1][1] for call in ran.call_args_list])

    def test_a_run_without_checks_says_so(self):
        """A test may pass with a sum that did not fit."""
        for options, said in ((["good"], False), (["good", "--unchecked"], True), (["good", "--unchecked", "-q"], False)):
            with self.subTest(options):
                code, out, err = self.run_tests(*options)
                self.assertEqual((code, cargo_rattle.UNCHECKED_NOTE in err), (0, said), out + err)

    def test_nocapture_still_compares_the_expected_message(self):
        # "626f6f6d" is "boom"; the stand-in says "output of 132", so only that one is expected
        for expected, code, word in (("626f6f6d", 101, "FAILED"), (b"output of".hex(), 0, "ok")):
            write(self.package, {"src/tiny.list": "384 tiny::tests::boom panics %s\n" % expected})
            status, out, err = self.run_tests("--", "--nocapture")
            self.assertEqual(status, code, out + err)
            self.assertIn("test tests::boom - should panic ... %s" % word, out)
            self.assertEqual(out.splitlines().count("output of 384"), 1, "passed on as it comes, and only once")

    def test_an_ignored_test_of_a_module_with_a_raw_name_still_has_to_panic(self):
        write(self.package, {"src/lib.rt": "mod r#match;\n", "src/tiny.list": "384 tiny::r#match::boom ignored\n",
                             "src/match.rt": "#[test]\n#[ignore]\n#[should_panic]\nfn boom() {}\n"})
        code, out, err = self.run_tests("--", "--ignored")
        self.assertIn("test r#match::boom ... ok", out)
        self.assertEqual(code, 0, out + err)

    def test_no_fail_fast_goes_on_to_the_doc_tests(self):
        with mock.patch.object(cargo_rattle, "run_doc_command") as docs:
            self.assertEqual(self.run_tests()[0], 101)
            docs.assert_not_called()
            self.assertEqual(self.run_tests("--no-fail-fast")[0], 101)
            docs.assert_called_once()

    def test_manifest_path_names_the_package_of_the_doc_tests_too(self):
        with mock.patch.object(cargo_rattle, "run_doc_tests", return_value=(0, 0, 0)) as docs, \
                _cwd(self.package.parent):
            code, out, err = run_cargo_rattle("test", "good", "--compiler", str(self.compiler),
                                              "--manifest-path", str(self.package / "Rattle.json"))
        self.assertEqual(code, 0, out + err)
        self.assertEqual([call.args[0] for call in docs.call_args_list], [self.package])

    def test_a_run_of_no_test_does_not_say_that_it_runs_tests(self):
        for words, ran in ((["good"], True), (["--no-run"], False), (["--", "--list"], False), (["nosuch"], False),
                           (["later"], False), (["later", "--", "--ignored"], True), (["later", "--", "--include-ignored"], True)):
            with self.subTest(words):
                code, out, err = self.run_tests(*words)
                self.assertEqual(code, 0, out + err)
                self.assertIn("nothing was proved", err)
                self.assertEqual("this runs tests" in err, ran, err)

    def test_a_package_with_no_test_runs_none(self):
        (self.package / "src" / "tiny.list").unlink()
        code, out, err = self.run_tests()
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("this runs tests", err)
        self.assertIn("running 0 tests", out)

    def test_what_is_left_out_is_refused(self):
        for flag in ("--benches", "--examples", "--all-targets"):
            code, _, err = self.run_tests(flag)
            self.assertEqual(code, 1, flag)
            self.assertIn("not supported", err, flag)

    def test_a_program_of_tests_with_its_own_main_is_refused(self):
        write(self.package, {"tests/own.rt": "fn main() {}\n"})
        code, out, err = self.run_tests("--test", "own")
        self.assertEqual(code, 1, out + err)
        self.assertIn("harness = false", err)


@unittest.skipUnless(REAL, "set RATTLE_COMPILER to a compiler package (rattle and std/) to run these")
class WithTheRealCompiler(unittest.TestCase):
    """Real builds and runs, in a folder whose name has a space and an umlaut."""

    FILES = {
        "Rattle.json": MANIFEST,
        "src/lib.rt": """\
            pub fn add(a: u32, b: u32) -> u32 {
                a + b
            }

            pub fn at(xs: &[u32], i: usize) -> u32 {
                xs[i]
            }

            #[cfg(test)]
            mod tests {
                use super::*;

                #[test]
                fn private_and_fine() {
                    assert_eq!(add(1, 2), 3);
                }

                #[test]
                fn overflow() {
                    add(u32::MAX, 1);
                }

                #[test]
                fn index() {
                    at(&[1], 4);
                }

                #[test]
                #[should_panic(expected = "index out of bounds")]
                fn expected() {
                    at(&[1], 4);
                }

                #[test]
                #[should_panic(expected = "something else")]
                fn wrong_message() {
                    at(&[1], 4);
                }

                #[test]
                fn result() -> Result<(), String> {
                    Err(String::from("bad luck"))
                }

                #[test]
                fn deep() {
                    fn down(n: u64) -> u64 {
                        let a = [n; 512];
                        if n == 0 { 0 } else { down(n - 1) + a[(n % 512) as usize] }
                    }
                    down(100000000);
                }

                #[test]
                #[ignore = "slow"]
                #[should_panic]
                fn later() {
                    at(&[1], 4);
                }
            }
            """,
        "tests/api.rt": """\
            #[test]
            fn from_outside() {
                assert_eq!(tiny::add(2, 2), 4);
            }
            """,
    }

    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.package = Path(self._dir.name).resolve() / "a ü b" / "tiny"
        write(self.package, self.FILES)

    def run_tests(self, *argv):
        with _cwd(self.package):
            return run_cargo_rattle("test", "--compiler", REAL, *argv)

    def test_each_kind_of_failure_fails_one_test_and_the_others_run(self):
        code, out, err = self.run_tests("--no-fail-fast")
        self.assertEqual(code, 101, out + err)
        cases = [("tests::private_and_fine", "ok"), ("tests::result", "FAILED"), ("tests::deep", "FAILED"),
                 ("from_outside", "ok")]
        if "no run-time checks" not in err:  # an older compiler has neither the checks nor the messages
            cases += [("tests::overflow", "FAILED"), ("tests::index", "FAILED"),
                      ("tests::expected - should panic", "ok"),
                      ("tests::wrong_message - should panic", "FAILED")]
            self.assertRegex(out, r"src/lib\.rt:2:5:\nattempt to add with overflow")
            self.assertRegex(out, r"src/lib\.rt:6:5:\nindex out of bounds")
        for name, word in cases:
            self.assertIn("test %s ... %s" % (name, word), out)
        self.assertIn("later", out)
        self.assertIn('Error: "bad luck"', out)

    def test_nocapture_fails_a_should_panic_test_with_another_message(self):
        code, out, err = self.run_tests("wrong_message", "--lib", "--", "--nocapture")
        if "no run-time checks" not in err:
            self.assertEqual(code, 101, out + err)
            self.assertIn("test tests::wrong_message - should panic ... FAILED", out)
            self.assertIn("panic did not contain expected string", out)
            self.assertIn("index out of bounds", out.split("running 1 test")[1].split("test tests::")[0])

    def test_an_ignored_test_runs_when_asked(self):
        code, out, err = self.run_tests("later", "--lib", "--", "--ignored")
        if "no run-time checks" not in err:
            self.assertEqual(code, 0, out + err)
            self.assertIn("1 passed", out)

    def test_a_test_can_start_its_own_program_again(self):
        write(self.package, {"tests/again.rt": """\
            #[test]
            fn runs_itself() {
                if std::env::var_os("AGAIN").is_none() {
                    let program = std::env::current_exe().unwrap();
                    let out = std::process::Command::new(program)
                        .args(["--exact", "runs_itself", "--nocapture", "--test-threads", "1"])
                        .env("AGAIN", "1")
                        .output()
                        .unwrap();
                    assert!(out.status.success(), "{}", String::from_utf8_lossy(&out.stderr));
                    let said = String::from_utf8_lossy(&out.stdout);
                    assert!(said.contains("1 passed") && said.contains("1 filtered out"));
                }
            }

            #[test]
            fn not_named() {}
            """})
        code, out, err = self.run_tests("--test", "again")
        self.assertEqual(code, 0, out + err)
        self.assertIn("2 passed", out)

    def test_an_error_in_a_test_points_into_the_file(self):
        with (self.package / "tests" / "api.rt").open("a", encoding="utf-8") as file:
            file.write("\n#[test]\nfn typo() {\n    let x: u32 = true;\n}\n")
        code, out, err = self.run_tests("--test", "api")
        self.assertEqual(code, 101, out + err)
        self.assertIn("tests/api.rt:8:", out + err)

    def test_the_package_of_new_has_a_test_that_passes(self):
        folder = self.package.parent / "fresh"
        code, out, err = run_cargo_rattle("new", str(folder), "--no-agents")
        self.assertEqual(code, 0, out + err)
        with _cwd(folder):
            code, out, err = run_cargo_rattle("test", "--compiler", REAL)
        self.assertEqual(code, 0, out + err)
        self.assertIn("test tests::doubles ... ok", out)


if __name__ == "__main__":
    unittest.main()
