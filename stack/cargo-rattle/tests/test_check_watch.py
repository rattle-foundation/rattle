# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle check --message-format json`, the last line of `check`, and `cargo rattle watch`.

The compiler is the stand-in of test_build: it fails a step when a source file holds the word BAD, and says
where. `watch` is driven by a `sleep` that edits files and ends the session by raising KeyboardInterrupt,
so nothing here waits for a clock. Nothing needs the real compiler.

Run: python3 -m unittest discover -s tests -v
"""

import argparse
import concurrent.futures
import errno
import contextlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from test_build import Base, Fake, write
from test_cargo_rattle import SCRIPT, _cwd, cargo_rattle

ERROR = ("error: expected `u32`, found `bool`\n  --> src/main.rt:3:5\n   |\n3  |     BAD\n   |     ^^^\n\n"
         "found 1 error\n")


class Typo(Fake):
    """Fails `bodies` when a source file of the project says BAD (as many errors as it says BADs, at most 9)."""

    def __call__(self, command, cwd):
        if command[1] == "bodies":
            found = sum(p.read_text(encoding="utf-8").count("BAD") for p in Path(cwd).glob("src/**/*.rt"))
            if found:
                self.calls.append((list(command), Path(cwd)))
                text = "".join(ERROR.replace("found 1 error\n", "") for _ in range(found)) + "found %d errors\n" % found
                return 1, "", text
        return super().__call__(command, cwd)


def warning(line, name="x", what="warning"):
    return ("%s: unused variable: `%s` [unused_variables]\n --> src/main.rt:%d:9\n  |\n%d |     let %s = 1;\n"
            "  |         ^\n\n" % (what, name, line, line, name))


def lint_inputs(command):
    """The inputs of a `lint` command: the words that are no option and no option's value. The first is the
    crate's own root; each `NAME=ROOT` after it is another crate whose source the step reads."""
    inputs, skip = [], False
    for word in command[2:]:
        if skip:
            skip = False
        elif word.startswith("--"):
            skip = True
        else:
            inputs.append(word)
    return inputs


class Lints(Typo):
    """Its `lint` finds a warning on each line that says UNUSED, and an error on each that says DENIED. Like the real
    step, it writes to its output what it prints, and nothing when it fails."""

    refuses = None  # what `lint` says when it cannot run
    ends_with = 1

    def __call__(self, command, cwd):
        if command[1] != "lint":
            return super().__call__(command, cwd)
        self.calls.append((list(command), Path(cwd)))
        if self.refuses is not None:
            return self.ends_with, "", self.refuses
        lines = (Path(cwd) / lint_inputs(command)[0]).read_text(encoding="utf-8").splitlines()
        said = "".join(warning(n, what="error" if "DENIED" in l else "warning")
                       for n, l in enumerate(lines, 1) if "UNUSED" in l or "DENIED" in l)
        if "DENIED" in "".join(lines):
            return 1, "", said + "found 1 error\n"
        said += "found %d warnings\n" % said.count("warning: ") if said else ""
        (Path(cwd) / command[command.index("--output") + 1]).write_bytes(said.encode("utf-8"))
        return 0, "", said


class Case(Base):
    def setUp(self):
        super().setUp()
        self.fake = Typo()
        mock.patch.object(cargo_rattle, "run_compiler", self.fake).start()
        self.folder = self.project()
        self.main = self.folder / "src/main.rt"

    def ns(self, **more):
        args = dict(manifest_path=None, compiler=str(self.compiler), features=[], all_features=False,
                    no_default_features=False, offline=False, locked=False, release=False, jobs=None, bin=None,
                    lib=False, target_dir=None, quiet=False, verbose=False, message_format="human", run=False,
                    test=False, prove=False, errors=3, color="auto", poll=50, prove_after=None)
        args.update(more)
        return argparse.Namespace(**args)

    def edit(self, text, path=None):
        (path or self.main).write_bytes(text.encode("utf-8"))

    def until(self, true):
        """Wait for a thread of the watch, 20 seconds at most."""
        end = time.monotonic() + 20
        while not true():
            self.assertLess(time.monotonic(), end, "a thread of the watch did not end")
            time.sleep(0.01)

    def watch(self, script, **more):
        """Run a session. `script` is a list of actions, one for each look at the files; the session ends after the
        last. Returns (Watch, text shown, the exit code)."""
        out = io.StringIO()
        actions = list(script)
        w = cargo_rattle.Watch(self.ns(**more), out)

        def sleep(seconds):
            if seconds == cargo_rattle._WATCH_SETTLE:
                return
            if not actions:
                raise KeyboardInterrupt
            action = actions.pop(0)
            if action:
                action()

        w.sleep = sleep
        with _cwd(self.folder):
            code = w.run()
        return w, out.getvalue(), code


class CheckTests(Case):
    def test_a_download_is_no_word_of_the_compiler(self):
        low = self.work / "low"
        write(low / "Rattle.json", json.dumps({"name": "low", "version": "0.1.0", "crates": {"low": {"path": "."}}}))
        write(low / "src/lib.rt", "pub fn low() {}\n")
        self.assertEqual(self.run_in(low, "pack")[0], 0)
        file, archive = self.folder / "Rattle.json", low / "low-0.1.0.zip"
        entry = {"version": "0.1.0", "url": archive.as_uri(), "sha256": cargo_rattle.sha256_file(archive)}
        write(file, json.dumps(dict(json.loads(file.read_text(encoding="utf-8")), packages={"low": entry})))
        with mock.patch.object(cargo_rattle, "run_compiler", lambda *a: (1, "", "rattle: no such library\n")):
            code, out, err = self.run_in(self.folder, "check", "--message-format", "json", "--compiler", str(self.compiler))
        self.assertIn(" Downloading low v0.1.0", err)
        self.assertEqual((code, json.loads(out)["message"]), (101, "the compiler failed and said: rattle: no such library"), err)

    def test_the_last_line_says_nothing_was_proved_and_which_command_proves(self):
        code, _, err = self.run_in(self.folder, "check", "--compiler", str(self.compiler))
        self.assertEqual(code, 0, err)
        last = err.strip().splitlines()[-1]
        self.assertIn("nothing was proved", last)
        self.assertIn("checked its types, not its contracts", last)
        self.assertIn("`cargo rattle prove`", last)

    def test_a_failed_check_ends_with_that_line_too_and_exits_101(self):
        self.edit("fn main() {\n    BAD\n}\n")
        code, _, err = self.run_in(self.folder, "check", "--compiler", str(self.compiler))
        self.assertEqual(code, 101)
        self.assertIn("expected `u32`", err)
        self.assertIn("`cargo rattle prove`", err.strip().splitlines()[-1])

    def test_a_check_does_not_scan_the_package_for_its_functions(self):
        _, _, err = self.run_in(self.folder, "check", "--compiler", str(self.compiler))
        self.assertNotIn("of 2 functions", err)

    def test_json_has_one_line_for_an_error_and_a_last_line_that_says_nothing_was_proved(self):
        self.edit("fn main() {\n    BAD\n}\n")
        code, out, _ = self.run_in(self.folder, "check", "--compiler", str(self.compiler), "--message-format", "json")
        self.assertEqual(code, 101)
        lines = [json.loads(l) for l in out.splitlines()]
        self.assertEqual([l["reason"] for l in lines], ["error", "check-finished"])
        error, end = lines
        self.assertEqual((error["file"], error["line"], error["column"], error["severity"]), ("src/main.rt", 3, 5, "error"))
        self.assertEqual(error["version"], 1)
        self.assertIn("expected `u32`", error["message"])
        self.assertEqual((end["verdict"], end["proved"], end["errors"], end["exit_status"]), ("refused", False, 1, 101))

    def test_json_of_a_good_package_is_only_the_end(self):
        code, out, err = self.run_in(self.folder, "check", "--compiler", str(self.compiler), "--message-format", "json")
        self.assertEqual(code, 0, err)
        (end,) = [json.loads(l) for l in out.splitlines()]
        self.assertEqual((end["verdict"], end["proved"], end["errors"]), ("checks", False, 0))
        self.assertIn("nothing was proved", err.strip().splitlines()[-1])

    def test_json_of_a_check_that_could_not_run_says_failed(self):
        (self.folder / "Rattle.json").write_text("{", encoding="utf-8")
        code, out, err = self.run_in(self.folder, "check", "--compiler", str(self.compiler), "--message-format", "json")
        self.assertNotEqual(code, 0)
        self.assertIn("Rattle.json is not valid JSON: ", err)

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() != 0, "root may read everything")
    def test_json_of_a_file_that_cannot_be_read_says_so_and_is_no_internal_error(self):
        file = self.folder / "src/main.rt"
        file.chmod(0)
        self.addCleanup(file.chmod, 0o644)
        code, out, err = self.run_in(self.folder, "check", "--compiler", str(self.compiler), "--message-format", "json")
        (end,) = [json.loads(l) for l in out.splitlines()]
        self.assertEqual((code, end["verdict"]), (1, "failed"))
        self.assertIn("cannot read %s: permission denied" % file, end["message"])
        self.assertNotIn("internal error", out + err)


class OwnWordsTests(Case):
    """What this command says itself beside the compiler: a key of Rattle.json that nothing reads, a help for an
    error. With JSON and in `watch` nobody saw it, and it was given out as the words of a compiler that failed."""

    UNUSED = 'cargo rattle: warning: unused key "license" in '
    HELP = "help: `alloc` is a crate of the standard library: name it in the `deps` of `hello` in Rattle.json"
    FAILS = "rattle: error while loading shared libraries: libfoo.so.1: cannot open shared object file\n"

    def setUp(self):
        super().setUp()
        manifest = json.loads((self.folder / "Rattle.json").read_text(encoding="utf-8"))
        write(self.folder / "Rattle.json", json.dumps(dict(manifest, license="MIT")))

    def compiler_says(self, text):
        mock.patch.object(cargo_rattle, "run_compiler", lambda *a: (1, "", text)).start()

    def json_of(self, command):
        code, out, err = self.run_in(self.folder, command, "--compiler", str(self.compiler), "--message-format", "json")
        return code, [json.loads(line) for line in out.splitlines()], err

    def test_json_tells_it_on_standard_error_once(self):
        code, lines, err = self.json_of("check")
        self.assertEqual((code, len(lines), err.count(self.UNUSED)), (0, 1, 1), err)

    def test_it_is_not_what_a_compiler_said_that_failed(self):
        self.compiler_says(self.FAILS)
        for command in ("check", "contracts"):
            with self.subTest(command):
                code, lines, err = self.json_of(command)
                self.assertEqual((code, lines[-1]["message"]), (101, "the compiler failed and said: " + self.FAILS.strip()))
                self.assertEqual(err.count(self.UNUSED), 1, err)

    def test_our_own_line_right_below_half_an_error_is_no_part_of_it(self):
        """The compiler can end within a message, and then no empty line parts the two: a crash was not told."""
        half = "error: half a thing\n --> src/main.rt:1:1\n"
        for ended, message in ((-11, "the compiler crashed (signal: 11, SIGSEGV)"), (1, "None")):
            with mock.patch.object(cargo_rattle, "run_compiler", lambda *a: (ended, "", half)):
                for command in ("check", "contracts"):
                    with self.subTest(command, ended=ended):
                        code, lines, err = self.json_of(command)
                        self.assertEqual((code, [line["rendered"] for line in lines[:-1]]), (101, [half]))
                        self.assertTrue(str(lines[-1]["message"]).startswith(message), lines[-1])
                        if command == "check":
                            self.assertEqual(lines[-1]["verdict"], "refused" if ended == 1 else "failed")
                            self.assertEqual("checked its types" in err, ended == 1)

    def test_a_full_disk_is_no_error_of_the_code(self):
        full = "can't write target/check/hello.rti: No space left on device (os error 28)"
        for said, message in ((full, full), ("no such name", None), ("can't write that\n --> src/main.rt:1:1", None),
                              ("can't read src/a.rt: No such file or directory (os error 2)", None)):  # a `mod` that has no file
            self.compiler_says("error: %s\n" % said)
            for command in ("check", "contracts"):
                with self.subTest(command, said=said):
                    code, lines, _ = self.json_of(command)
                    errors = 0 if message else 1
                    self.assertEqual((code, lines[-1]["message"], lines[-1]["errors"], len(lines)), (101, message, errors, errors + 1))
                    self.assertEqual(lines[-1].get("verdict"), None if command != "check" else "failed" if message else "refused")
            code, _, err = self.run_in(self.folder, "check", "--compiler", str(self.compiler))
            self.assertEqual(code, 101, err)
            if message:  # and nobody checked the types
                self.assertNotIn("checked its types", err)

    def test_the_help_for_an_error_is_told_too(self):
        self.compiler_says("error: nothing named `alloc` is in scope\n --> src/main.rt:2:5\n\nfound 1 error\n")
        for command in ("check", "contracts"):
            with self.subTest(command):
                code, lines, err = self.json_of(command)
                self.assertEqual((code, [line["reason"] for line in lines]), (101, ["error", command + "-finished"]))
                self.assertEqual(err.count(self.HELP), 1, err)

    def test_watch_rechecks_a_restored_error(self):
        self.folder = self.two_crates()
        main = write(self.folder / "src/main.rt", "fn main() { BAD }\n")
        saved = write(self.tmp / "saved", main.read_text())

        def saving(cmd, cwd):
            step, name = cmd[1], cmd[cmd.index("--crate-name") + 1]
            if (step, name) == ("interface", "app_a") and saved.exists():
                write(main, "fn main() {}\n")
            result = self.fake(cmd, cwd)
            if (step, name) == ("bodies", "app") and saved.exists():
                saved.replace(main)
            return result

        with mock.patch.object(cargo_rattle, "run_compiler", saving), \
                mock.patch.object(cargo_rattle, "check_once", wraps=cargo_rattle.check_once) as checks:
            w, shown, _ = self.watch([], warnings="allow")
        self.assertEqual(checks.call_count, 2)
        self.assertIn("check  1 error", shown)
        self.assertFalse(w.result.ok)

    def test_watch_shows_it_below_the_errors(self):
        self.compiler_says("error: nothing named `alloc` is in scope\n --> src/main.rt:2:5\n\nfound 1 error\n")
        shown = self.watch([])[1]
        self.assertLess(shown.index("nothing named `alloc`"), shown.index('unused key "license"'))
        self.assertIn("help: `alloc` is a crate of the standard library", shown)

    def test_watch_tells_it_once_in_json_and_again_when_it_changes(self):
        def unknown():
            self.compiler_says("error: nothing named `alloc` is in scope\n --> src/main.rt:2:5\n\nfound 1 error\n")
            self.edit("fn main() {\n    alloc::f()\n}\n")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            w = self.watch([lambda: self.edit("fn main() {\n}\n"), unknown], message_format="json")[0]
        self.assertEqual((w.cycles, err.getvalue().count(self.UNUSED), err.getvalue().count(self.HELP)), (3, 2, 1), err.getvalue())


class WarningTests(Case):
    def setUp(self):
        super().setUp()
        self.fake = Lints()
        mock.patch.object(cargo_rattle, "run_compiler", self.fake).start()
        self.edit("fn main() {\n    UNUSED\n    UNUSED\n}\n")

    def check(self, *more):
        return self.run_in(self.folder, "check", "--compiler", str(self.compiler), *more)

    def test_a_check_shows_the_warnings_of_lint_and_still_succeeds(self):
        code, _, err = self.check()
        self.assertEqual(code, 0, err)
        self.assertEqual(err.count("warning: unused variable: `x` [unused_variables]"), 2)
        self.assertIn(" --> src/main.rt:3:9", err)
        self.assertIn("found 2 warnings", err)
        self.assertLess(err.index("found 2 warnings"), err.index("Finished"))
        command, = self.fake.commands("lint")
        self.assertEqual(command[-1], "src/main.rt")
        self.assertEqual(command[command.index("--crate-name") + 1], "hello")

    def test_a_second_check_shows_them_again_and_runs_nothing(self):
        _, _, first = self.check()
        calls = len(self.fake.calls)
        code, _, err = self.check()
        self.assertEqual(code, 0)
        self.assertEqual(len(self.fake.calls), calls)
        self.assertEqual(err.count("unused variable"), 2)
        self.edit("fn main() {\n    UNUSED\n}\n")
        self.assertEqual(self.check()[2].count("unused variable"), 1)
        self.edit("fn main() {\n}\n")
        self.assertNotIn("warning", self.check()[2])

    def test_a_file_that_somebody_else_wrote_is_not_shown_as_the_warnings(self):
        self.check()
        (self.folder / "target/check/hello.lints").write_text("warning: not from here\n", encoding="utf-8")
        _, _, err = self.check()
        self.assertNotIn("not from here", err)
        self.assertEqual(err.count("unused variable"), 2)

    def test_allow_leaves_them_out_and_does_not_run_lint(self):
        code, _, err = self.check("--warnings", "allow")
        self.assertEqual(code, 0)
        self.assertNotIn("unused", err)
        self.assertEqual(self.fake.commands("lint"), [])

    def test_deny_fails_and_shows_them_the_second_time_too(self):
        for more in ([], ["-q"]):
            code, _, err = self.check("--warnings", "deny", *more)
            self.assertEqual(code, 101)
            self.assertEqual(err.count("unused variable"), 2)
            self.assertIn("error: there are 2 warnings, and `--warnings deny`", err)
        self.edit("fn main() {\n}\n")
        self.assertEqual(self.check("--warnings", "deny")[0], 0)

    def test_quiet_hides_a_warning_and_not_one_that_is_denied(self):
        code, _, err = self.check("-q")
        self.assertEqual(code, 0)
        self.assertNotIn("unused", err)
        self.edit("fn main() {\n    DENIED\n}\n")
        code, _, err = self.check("-q")
        self.assertEqual(code, 101)
        self.assertIn("error: unused variable", err)

    def test_a_denied_lint_fails_the_check_each_time(self):
        self.edit("fn main() {\n    UNUSED\n    DENIED\n}\n")
        for _ in range(2):
            code, _, err = self.check()
            self.assertEqual(code, 101)
            self.assertIn("warning: unused variable", err)
            self.assertIn("error: unused variable", err)
            self.assertIn("could not compile `hello`", err)

    def test_a_crate_with_an_error_gets_no_warnings(self):
        self.edit("fn main() {\n    UNUSED\n    BAD\n}\n")
        code, _, err = self.check()
        self.assertEqual(code, 101)
        self.assertNotIn("unused", err)

    def test_a_lint_step_that_cannot_run_is_a_note_and_the_check_succeeds(self):
        self.fake.refuses = "error: unknown step `lint`\n"
        code, _, err = self.check()
        self.assertEqual(code, 0, err)
        self.assertIn("note: `rattle lint` could not run on `hello`", err)
        self.assertIn("unknown step", err)
        self.fake.refuses = None  # and nothing was kept of it
        self.assertEqual(self.check()[2].count("unused variable"), 2)

    def test_deny_fails_when_nobody_could_look_for_warnings(self):
        """A CI job that asks for no warning ended with 0 where the compiler had crashed before it found any."""
        for status, said, words in ((-11, "", "it crashed (signal: 11"), (1, "error: unknown step `lint`\n", "unknown step")):
            self.fake.ends_with, self.fake.refuses = status, said
            for wanted, code, verdict in (("warn", 0, "checks"), ("deny", 101, "failed")):
                with self.subTest(status=status, wanted=wanted):
                    got, _, err = self.check("--warnings", wanted)
                    line = next(l for l in err.splitlines() if "`rattle lint` could not run on `hello`" in l)
                    self.assertEqual((got, line.partition(":")[0], words in line), (code, "error" if code else "note", True), err)
                    got, out, err = self.check("--warnings", wanted, "--message-format", "json")
                    end = json.loads(out.splitlines()[-1])
                    self.assertEqual((got, end["verdict"], end["exit_status"], end["errors"]), (code, verdict, code, 0))
                    self.assertEqual(words in (end["message"] or ""), code != 0)
                    self.assertIn(words, err)

    def test_a_check_after_a_crash_does_not_say_that_the_types_were_checked(self):
        with mock.patch.object(cargo_rattle, "run_compiler", lambda *a: (-9, "", "")):
            code, _, err = self.check()
        self.assertEqual((code, "checked its types" in err), (101, False), err)

    def test_a_package_in_a_folder_of_yours_is_looked_at_and_a_downloaded_one_is_not(self):
        source = self.work / "extra"
        write(source / "Rattle.json", json.dumps({"name": "extra", "version": "1.2.3", "crates": {
            "extra": {"path": ".", "deps": ["std"]}}}))
        write(source / "src/lib.rt", "UNUSED\n")
        with _cwd(self.tmp):
            archive = self.tmp / cargo_rattle.pack_folder(source)[0]
        near = {"version": "1.2.3", "path": "../extra"}
        far = {"version": "1.2.3", "url": "file:///" + archive.resolve().as_posix().lstrip("/"),
               "sha256": cargo_rattle.sha256_file(archive)}
        for entry, looked_at in ((near, ["extra", "hello"]), (far, ["hello"])):
            manifest = json.loads((self.folder / "Rattle.json").read_text(encoding="utf-8"))
            manifest["packages"] = {"extra": entry}
            manifest["crates"]["hello"]["deps"] = ["std", "extra"]
            write(self.folder / "Rattle.json", json.dumps(manifest))
            shutil.rmtree(self.folder / "target", ignore_errors=True)
            self.fake.calls.clear()
            code, _, err = self.check()
            self.assertEqual(code, 0, err)
            self.assertEqual([c[c.index("--crate-name") + 1] for c in self.fake.commands("lint")], looked_at)

    def with_extra(self):
        """A project whose crate `hello` uses the crate `extra` of a package beside it, with features of its own."""
        extra = self.work / "extra"
        write(extra / "Rattle.json", json.dumps({
            "name": "extra", "version": "1.2.3",
            "crates": {"extra": {"path": ".", "deps": ["std"]}},
            "features": {"default": ["fast"], "fast": []}}))
        write(extra / "src/lib.rt", "pub fn e() {}\n")
        manifest = json.loads((self.folder / "Rattle.json").read_text(encoding="utf-8"))
        manifest["packages"] = {"extra": {"version": "1.2.3", "path": "../extra"}}
        manifest["crates"]["hello"]["deps"] = ["std", "extra"]
        write(self.folder / "Rattle.json", json.dumps(manifest))
        return extra

    def test_a_dependency_crate_gets_its_root_after_the_own_and_its_features(self):
        extra = self.with_extra()
        code, _, err = self.check()
        self.assertEqual(code, 0, err)
        command, = [c for c in self.fake.commands("lint") if c[c.index("--crate-name") + 1] == "hello"]
        self.assertEqual(lint_inputs(command),
                         ["src/main.rt", "extra=" + str(extra / "src/lib.rt")])
        self.assertEqual([command[i + 1] for i, w in enumerate(command) if w == "--feature"],
                         ["extra/default", "extra/fast"])

    def test_a_change_in_a_dependency_runs_lint_again_and_nothing_changed_runs_no_lint(self):
        extra = self.with_extra()
        code, _, err = self.check()
        self.assertEqual(code, 0, err)
        ran = len(self.fake.commands("lint"))
        self.assertEqual(ran, 2)  # `extra` and `hello`
        self.check()  # nothing changed: both are fresh, and no lint runs
        self.assertEqual(len(self.fake.commands("lint")), ran)
        write(extra / "src/lib.rt", "pub fn e() { }\n")  # the dependency's source changes
        code, _, err = self.check()
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.fake.commands("lint")), ran + 2)  # both run again

    def test_json_has_a_line_for_each_with_the_name_of_the_lint(self):
        code, out, _ = self.check("--message-format", "json")
        self.assertEqual(code, 0)
        first, second, end = [json.loads(l) for l in out.splitlines()]
        self.assertEqual((first["reason"], first["severity"], first["code"], first["line"]),
                         ("error", "warning", "unused_variables", 2))
        self.assertEqual(second["line"], 3)
        self.assertEqual((end["verdict"], end["errors"], end["warnings"], end["exit_status"]), ("checks", 0, 2, 0))
        code, out, _ = self.check("--message-format", "json", "--warnings", "deny")
        end = json.loads(out.splitlines()[-1])
        self.assertEqual((code, end["verdict"], end["errors"], end["warnings"]), (101, "refused", 1, 2))

    def test_watch_shows_them_below_a_check_that_is_ok_and_counts_them(self):
        w, shown, _ = self.watch([lambda: self.edit("fn main() {\n}\n")])
        first, last = shown.split("cargo rattle watch")[1:3]
        self.assertIn("check  ok", first)
        self.assertIn("not a proof  2 warnings", first)
        self.assertIn(" --> src/main.rt:2:9", first)
        self.assertNotIn("warning", last)
        self.edit("fn main() {\n    UNUSED\n}\n")
        self.assertNotIn("warning", self.watch([], warnings="allow")[1])


class WatchTests(Case):
    def test_watch_rechecks_a_restored_error(self):
        self.folder = self.two_crates()
        main = write(self.folder / "src/main.rt", "fn main() { BAD }\n")
        saved = write(self.tmp / "saved", main.read_text())

        def saving(cmd, cwd):
            step, name = cmd[1], cmd[cmd.index("--crate-name") + 1]
            if (step, name) == ("interface", "app_a") and saved.exists():
                write(main, "fn main() {}\n")
            result = self.fake(cmd, cwd)
            if (step, name) == ("bodies", "app") and saved.exists():
                saved.replace(main)
            return result

        with mock.patch.object(cargo_rattle, "run_compiler", saving), \
                mock.patch.object(cargo_rattle, "check_once", wraps=cargo_rattle.check_once) as checks:
            w, shown, _ = self.watch([], warnings="allow")
        self.assertEqual(checks.call_count, 2)
        self.assertIn("check  1 error", shown)
        self.assertFalse(w.result.ok)

    def test_the_first_screen_says_check_and_never_says_proved(self):
        w, shown, code = self.watch([])
        self.assertEqual(code, 0)
        self.assertIn("check  ok", shown)
        self.assertIn("not a proof", shown)
        self.assertIn("proof  ", shown)
        # The state of the proofs is read in a thread: on a busy machine it is on the first screen, else on the next one.
        deadline = time.time() + 10
        while w.proof["state"] == "looking" and time.time() < deadline:
            time.sleep(0.02)
        self.assertNotIn("PROVED", "\n".join([shown] + w.screen()).replace("NOT PROVED", ""))
        self.assertIn("stopped", shown)

    def test_an_error_shows_where_and_then_a_fix_shows_ok(self):
        bad = lambda: self.edit("fn main() {\n    BAD\n}\n")
        good = lambda: self.edit("fn main() {\n}\n")
        w, shown, _ = self.watch([bad, None, good])
        self.assertEqual(w.cycles, 3)
        self.assertIn("check  1 error", shown)
        self.assertIn("--> src/main.rt:3:5", shown)
        last = shown.rsplit("cargo rattle watch", 1)[1]
        self.assertIn("check  ok", last)
        self.assertNotIn("error", last.replace("check  ok", ""))

    def test_only_the_first_errors_are_shown_and_the_rest_is_counted(self):
        w, shown, _ = self.watch([lambda: self.edit("BAD\nBAD\nBAD\nBAD\nBAD\n")], errors=2)
        last = shown.rsplit("cargo rattle watch", 1)[1]
        self.assertIn("check  5 errors", last)
        self.assertEqual(last.count("--> src/main.rt"), 2)
        self.assertIn("3 more not shown", last)

    def test_two_saves_between_two_looks_are_one_cycle_with_the_last_text(self):
        def twice():
            self.edit("fn main() {\n    BAD\n}\n")
            self.edit("fn main() {\n    // fine\n}\n")
        w, shown, _ = self.watch([twice])
        self.assertEqual(w.cycles, 2)
        self.assertNotIn("1 error", shown)

    def test_a_save_by_rename_is_seen(self):
        def renamed():
            tmp = self.main.with_name("main.rt.tmp")
            tmp.write_bytes(b"fn main() {\n    BAD\n}\n")

            def replaced():
                # Windows refuses it while the thread that lists the proof's files reads main.rt.
                try:
                    os.replace(tmp, self.main)
                except PermissionError:
                    return False
                return True
            self.until(replaced)
        w, shown, _ = self.watch([renamed])
        self.assertIn("check  1 error", shown)

    def test_a_save_with_the_same_size_in_the_same_second_is_seen(self):
        self.edit("fn main() {\n    AAA\n}\n")
        self.watch([])  # a first session, so that the file is the one that is watched
        times = os.stat(self.main).st_mtime_ns

        def same():
            self.edit("fn main() {\n    BAD\n}\n")
            os.utime(self.main, ns=(times, times))
        look = cargo_rattle._look_of  # and both fall into one tick of the system's clock, which nobody can set back
        with mock.patch.object(cargo_rattle, "_look_of", lambda path, info: look(path, info)[:4] + (0,)):
            w, shown, _ = self.watch([same])
        self.assertIn("check  1 error", shown)

    def test_a_new_file_and_a_deleted_file_each_start_a_check(self):
        extra = self.folder / "src/extra.rt"
        w, _, _ = self.watch([lambda: self.edit("BAD\n", extra), lambda: extra.unlink()])
        self.assertEqual(w.cycles, 3)
        self.assertTrue(w.result.ok)

    def test_a_broken_manifest_is_shown_and_the_session_goes_on(self):
        manifest = self.folder / "Rattle.json"
        good = manifest.read_text(encoding="utf-8")
        w, shown, _ = self.watch([lambda: manifest.write_text("{", encoding="utf-8"), None,
                                  lambda: manifest.write_text(good, encoding="utf-8")])
        middle = " ".join(shown.split("cargo rattle watch")[2].split())
        self.assertIn("could not run", middle)
        self.assertIn("is not valid JSON: ", middle)
        self.assertTrue(w.result.ok)

    def test_a_second_watch_in_the_same_package_is_refused_and_a_first_that_ended_leaves_no_lock(self):
        with _cwd(self.folder):
            first = cargo_rattle.watch_lock(self.ns())
            with self.assertRaises(SystemExit) as caught:
                cargo_rattle.watch_lock(self.ns())
            self.assertIn("another `cargo rattle watch` is running in this package", str(caught.exception))
            first.close()
            cargo_rattle.watch_lock(self.ns()).close()  # the lock went with the file; nothing was removed by hand

    @unittest.skipIf(os.name == "nt", "flock is not on Windows")
    def test_a_file_system_without_locks_is_not_said_to_have_another_watch(self):
        import fcntl
        with _cwd(self.folder), self.assertRaises(SystemExit) as caught, \
             mock.patch.object(fcntl, "flock", side_effect=OSError(errno.ENOLCK, os.strerror(errno.ENOLCK))):
            cargo_rattle.watch_lock(self.ns())
        self.assertIn("watch.lock cannot be locked: " + os.strerror(errno.ENOLCK), str(caught.exception))
        self.assertNotIn("is running", str(caught.exception))

    def test_a_link_or_a_pipe_in_the_place_of_the_lock_is_told(self):
        lock, elsewhere = self.folder / "target/watch.lock", self.tmp / "elsewhere"
        lock.parent.mkdir(exist_ok=True)
        makers = [lambda: os.symlink(elsewhere, lock)] + ([lambda: os.mkfifo(lock)] if hasattr(os, "mkfifo") else [])
        for make in makers:
            try:
                make()
            except OSError:
                self.skipTest("this system does not allow a link here")
            with _cwd(self.folder), self.assertRaises(SystemExit) as caught:
                cargo_rattle.watch_lock(self.ns())
            self.assertIn("watch.lock is ", str(caught.exception))
            lock.unlink()
        self.assertFalse(elsewhere.exists())

    def test_a_watch_in_another_target_folder_runs_beside_it(self):
        with _cwd(self.folder):
            first = cargo_rattle.watch_lock(self.ns())
            second = cargo_rattle.watch_lock(self.ns(target_dir=str(self.tmp / "other")))
            first.close()
            second.close()

    def test_a_save_while_the_check_runs_is_checked_at_once_and_only_the_last_state_is_shown(self):
        first = []

        def saving(command, cwd):
            done = self.fake(command, cwd)
            if command[1] == "bodies" and not first:
                first.append(1)
                self.edit("fn main() {\n    BAD\n}\n")  # saved by you while the compiler was running
            return done
        out = io.StringIO()
        w = cargo_rattle.Watch(self.ns(), out)
        w.sleep = lambda seconds: (_ for _ in ()).throw(KeyboardInterrupt)
        with mock.patch.object(cargo_rattle, "run_compiler", saving), _cwd(self.folder):
            w.run()
        self.assertEqual(len(self.fake.commands("bodies")), 2)
        self.assertIn("check  1 error", out.getvalue())
        self.assertEqual(out.getvalue().count("cargo rattle watch"), 1)

    def test_a_new_dependency_in_rattle_json_is_checked_and_then_watched(self):
        extra = self.work / "extra"
        write(extra / "Rattle.json", json_text({"name": "extra", "version": "1.2.3", "crates": {
            "extra": {"path": ".", "deps": ["std"]}}}))
        write(extra / "src/lib.rt", "pub fn e() {}\n")
        manifest = self.folder / "Rattle.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["packages"] = {"extra": {"version": "1.2.3", "path": "../extra"}}
        data["crates"]["hello"]["deps"] = ["std", "extra"]
        before = len(self.fake.calls)
        w, shown, _ = self.watch([lambda: manifest.write_text(json_text(data), encoding="utf-8"), None,
                                  lambda: write(extra / "src/lib.rt", "BAD\n")])
        self.assertIn("extra", " ".join(c[0][c[0].index("--crate-name") + 1] for c in self.fake.calls[before:]))
        self.assertEqual(w.cycles, 3)
        ran = [c[0][c[0].index("--crate-name") + 1] for c in self.fake.calls[before:] if c[0][1] == "interface"]
        self.assertEqual(ran.count("extra"), 2)  # once for the new dependency, once for the edit that was saved in it

    def test_ctrl_c_in_the_middle_of_a_check_ends_cleanly_and_leaves_no_thread(self):
        # A scan from a previous test can finish during the interrupt. A leaked
        # worker must still be detected even if the total thread count is unchanged.
        before = set(threading.enumerate())
        self.fake.fail_on = None
        original = self.fake.__call__

        def interrupt(command, cwd):
            raise KeyboardInterrupt
        out = io.StringIO()
        w = cargo_rattle.Watch(self.ns(), out)
        with mock.patch.object(cargo_rattle, "run_compiler", interrupt), _cwd(self.folder):
            code = w.run()
        self.assertEqual(code, 0)
        self.assertIn("stopped", out.getvalue())
        self.assertEqual(set(threading.enumerate()) - before, set())

    def test_without_a_terminal_there_are_no_colors_and_no_clearing(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("NO_COLOR", None)
            _, shown, _ = self.watch([lambda: self.edit("BAD\n")])
        self.assertNotIn("\x1b", shown)
        self.edit("fn main() {\n}\n")
        _, colored, _ = self.watch([], color="always")
        self.assertIn("\x1b[1;32m", colored)

    def test_a_dumb_terminal_gets_no_escape_sequences_even_if_it_is_a_terminal(self):
        out = mock.Mock(wraps=io.StringIO())
        out.isatty.return_value = True
        with mock.patch.dict(os.environ, {"TERM": "dumb"}):
            os.environ.pop("NO_COLOR", None)
            w = cargo_rattle.Watch(self.ns(), out)
        self.assertFalse(w.clear)
        self.assertFalse(w.color)

    def test_json_has_the_lines_of_a_check_for_each_cycle_and_a_last_line(self):
        out = io.StringIO()
        w, _, _ = self.watch([lambda: self.edit("BAD\n")], message_format="json")
        # the session wrote to its own stream; run again to read it
        out = io.StringIO()
        actions = [lambda: self.edit("BAD\n")]
        w = cargo_rattle.Watch(self.ns(message_format="json"), out)

        def sleep(seconds):
            if seconds == cargo_rattle._WATCH_SETTLE:
                return
            if not actions:
                raise KeyboardInterrupt
            actions.pop(0)()
        w.sleep = sleep
        self.edit("fn main() {\n}\n")
        with _cwd(self.folder):
            w.run()
        lines = [json.loads(l) for l in out.getvalue().splitlines()]
        finished = [l for l in lines if l["reason"] == "check-finished"]
        self.assertEqual([(l["cycle"], l["verdict"]) for l in finished], [(1, "checks"), (2, "refused")])
        self.assertTrue(all(l["proved"] is False for l in finished))
        self.assertEqual(lines[-1]["reason"], "watch-stopped")
        self.assertIn("error", [l["reason"] for l in lines])

    def test_json_tells_no_state_of_the_proof_for_code_that_does_not_check(self):
        """The files are read, all proved, and a save breaks the code before that is told."""
        report = {"summary": {"proved": 3, "proved-up-to": 0, "unproved": 0}, "crates": [], "assumptions": []}
        out = io.StringIO()
        w = cargo_rattle.Watch(self.ns(message_format="json"), out)

        def proved():
            self.until(lambda: w.proof["state"] == "proved")

        def broken_after():
            proved()
            self.assertTrue(w.dirty)  # nobody was told yet
            self.edit("BAD\n")
        steps = [broken_after, lambda: self.edit("fn main() {}\n// mended\n"), proved]

        def sleep(seconds):
            if seconds == cargo_rattle._WATCH_SETTLE:
                return
            if not steps:
                raise KeyboardInterrupt
            steps.pop(0)()
        w.sleep = sleep
        with mock.patch.object(cargo_rattle, "status_report", lambda *_, **__: report), \
                mock.patch.object(cargo_rattle, "_function_hashes", lambda *_: {}), _cwd(self.folder):
            w.run()
        lines = [json.loads(line) for line in out.getvalue().splitlines()]
        said = [(line["cycle"], line.get("verdict") or line["state"]) for line in lines if "state" in line or "verdict" in line]
        self.assertEqual([s for s in said if s[0] == 2], [(2, "refused")])
        self.assertEqual([s for s in said if s[0] == 3], [(3, "checks"), (3, "proved")])

    def test_the_proof_line_says_not_proved_for_a_package_that_was_never_proved(self):
        w, shown, _ = self.watch([])
        deadline = time.time() + 10
        while w.proof["state"] == "looking" and time.time() < deadline:
            time.sleep(0.02)
        w.show()
        self.assertEqual(w.proof["state"], "never")
        text = " ".join(w.screen()[-3:])
        self.assertIn("NOT PROVED", text)
        self.assertIn("`cargo rattle prove`", text)

    def test_a_function_that_changed_since_the_proof_is_named_and_one_without_a_contract_is_not(self):
        w, _, _ = self.watch([])
        deadline = time.time() + 10
        while w.proof["state"] == "looking" and time.time() < deadline:
            time.sleep(0.02)
        project = w.result.project
        report = cargo_rattle.status_report(project, cargo_rattle.target_dir(project, w.args))
        w.proved_hashes = cargo_rattle._function_hashes(project, report)
        text = self.main.read_text(encoding="utf-8")
        self.edit(text.replace("x + x\n}", "x + x + 0\n}").replace('println!("Hello', 'println!("Hi'))
        w._scan(w.scan_id, project)
        self.assertEqual(w.proof["state"], "stale")
        self.assertEqual(w.proof["changed"], ["hello::double"])
        self.assertIn("changed since the proof: hello::double", w._proof_line())

    def test_a_proof_line_never_calls_a_check_a_proof(self):
        w, _, _ = self.watch([])
        w.proof = {"state": "stale", "why": "x", "changed": [], "unproved": 1}
        self.assertNotIn("PROVED", w._proof_line().replace("NOT PROVED", ""))
        w.result.ok = False
        self.assertIn("not looked at", w._proof_line())

    def test_a_file_that_an_editor_puts_beside_a_proof_is_no_change(self):
        """`watch --prove` stopped the proof that ran, and began it again, when somebody opened a file of proofs/ to read it."""
        for folder in cargo_rattle._PROOF_FOLDERS:
            write(self.folder / folder / "deep/Lib.antt", "-- a\n")
        roots = cargo_rattle.watch_roots(self._project())

        def seen(change):
            before = cargo_rattle.watch_snapshot(roots)
            change()
            return cargo_rattle.snapshots_differ(before, cargo_rattle.watch_snapshot(roots))
        for folder in cargo_rattle._PROOF_FOLDERS:
            for name in (".Lib.antt.swp", "4913", "Lib.antt~", "#Lib.antt#"):
                self.assertFalse(seen(lambda: write(self.folder / folder / "deep" / name, "x")), (folder, name))
            self.assertTrue(seen(lambda: write(self.folder / folder / "deep/Lib.antt", "-- b\n")), folder)
            self.assertTrue(seen(lambda: write(self.folder / folder / "deep/New.antt", "-- a\n")), folder)
            self.assertTrue(seen((self.folder / folder / "deep/New.antt").unlink), folder)
        self.assertTrue(seen(lambda: write(self.folder / "src/table.csv", "1\n")))  # a source may include it

    def test_a_saved_test_starts_the_tests_again_and_a_file_that_a_test_writes_does_not(self):
        """`watch --test` kept "test   passed" after a save that made a test fail."""
        def seen(name, **more):
            with _cwd(self.folder):
                roots = cargo_rattle.check_once(self.ns(**more), "watch").roots
            before = cargo_rattle.watch_snapshot(roots)
            write(self.folder / "tests" / name, "// %d\n" % time.time_ns())
            return cargo_rattle.snapshots_differ(before, cargo_rattle.watch_snapshot(roots))
        for name in ("it.rt", "it.rt", "deep/main.rs"):  # a new one, the same again, one in a folder
            self.assertTrue(seen(name, test=True), name)
        for name in ("out.txt", "deep/it.log"):
            self.assertFalse(seen(name, test=True), name)
        self.assertFalse(seen("it.rt"))  # without --test nothing reads it, and a save stops the proof that runs

    @unittest.skipUnless(hasattr(os, "mkfifo") and hasattr(signal, "SIGALRM"), "pipes in a folder")
    def test_a_link_to_a_pipe_among_the_sources_does_not_stop_the_look(self):
        os.mkfifo(self.tmp / "pipe")
        os.symlink(self.tmp / "pipe", self.folder / "src/pipe.rt")
        roots = cargo_rattle.watch_roots(self._project())

        def stop(*_):
            raise AssertionError("the look opened the pipe, and waits for somebody to write into it")
        old = signal.signal(signal.SIGALRM, stop)
        signal.alarm(10)
        try:
            # now_ns=0: every file counts as just changed, so each is one that the look would hash
            snap = cargo_rattle.watch_snapshot(roots, now_ns=0)
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)
        self.assertIn(str(self.folder / "src/pipe.rt"), snap)
        self.assertIsNotNone(snap[str(self.main)][3])  # a plain file is hashed as before

    def test_looking_at_300_files_is_quick(self):
        for i in range(300):
            write(self.folder / ("src/m%d.rt" % i), "fn f() {}\n")
        roots = cargo_rattle.watch_roots(cargo_rattle.load_project(self.ns()) if False else self._project())
        start = time.perf_counter()
        for _ in range(10):
            cargo_rattle.watch_snapshot(roots)
        # A wall that only a real fault breaks: a busy runner takes about 0.1 s here, so the limit is ten times that
        self.assertLess((time.perf_counter() - start) / 10, 1.0)

    def _project(self):
        with _cwd(self.folder):
            return cargo_rattle.load_project(self.ns())


class SharedReadTests(unittest.TestCase):
    def test_a_file_that_the_state_of_the_proofs_reads_can_be_renamed_away(self):
        """An editor that saves by renaming the old file away, while `watch` has it open to look for proofs."""
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "main.rt"
            report = {"crates": [{"name": "p", "functions": [
                {"name": "f", "file": "main.rt", "line": 1, "contract": True}]}]}
            crate = argparse.Namespace(folder=Path(tmp), root=src)
            project = argparse.Namespace(folder=Path(tmp), crates={"p": crate})
            reads = {"read_regular": lambda: cargo_rattle.read_regular(src, 100),
                     "sha256_file": lambda: cargo_rattle.sha256_file(src),
                     "_hash_file": lambda: cargo_rattle._hash_file(src),  # what `status` hashes
                     "_function_hashes": lambda: cargo_rattle._function_hashes(project, report)}
            for name, read in reads.items():
                src.write_bytes(b"fn f() {}\n")
                moved = []

                def opened_and_renamed(path, *args, **kwargs):
                    # Linux renames an open file anyway, so there only the opener tells the two apart.
                    self.assertIs(kwargs.get("opener"), cargo_rattle._sharing_delete)
                    f = open(path, *args, **kwargs)
                    os.replace(path, str(path) + ".bak")  # refused on Windows for a file opened the usual way
                    moved.append(path)
                    return f

                with mock.patch.object(cargo_rattle, "open", opened_and_renamed, create=True):
                    self.assertTrue(read(), name)
                self.assertEqual(len(moved), 1, name)
                self.assertFalse(src.exists(), name)

    def test_a_file_that_cannot_be_opened_is_named_in_the_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "gone.rt"
            with self.assertRaises(FileNotFoundError) as raised:
                cargo_rattle.sha256_file(missing)
            self.assertEqual(raised.exception.filename, str(missing))
            self.assertIn("gone.rt", str(raised.exception))


class ScreenTests(Case):
    """What the screen is made of, for a window of any size."""

    def session(self, text, width, height):
        self.edit(text)
        w, _, _ = self.watch([])
        w.width, w.height = (lambda: width), (lambda: height)
        return w

    def test_the_screen_is_never_higher_than_the_terminal(self):
        w = self.session("BAD\nBAD\nBAD\nBAD\nBAD\n", 80, 12)
        w.result.rest = ["help: " + "a word " * 30] * 9  # what the command says itself takes the room that is left
        lines = w.screen()
        self.assertLessEqual(len(lines), 11)
        self.assertIn("check  5 errors", lines[1])
        self.assertTrue(lines[-1].startswith("proof"))
        self.assertIn("more not shown", "\n".join(lines))

    def test_the_first_error_is_always_there_even_in_a_very_small_window(self):
        lines = self.session("BAD\n", 80, 6).screen()
        self.assertIn("expected `u32`", "\n".join(lines))

    def test_a_narrow_window_keeps_the_words_and_the_mark_that_points_at_the_error(self):
        code = "pub fn a_function_with_a_name_that_goes_on_and_on_and_on(first: u32, second: u32) -> u32 { true }"
        at = code.index("true")
        block = ["error: expected `u32`, found `bool`", "  --> src/main.rt:17:%d" % (at + 1), "   |",
                 "17 | " + code, "   | " + " " * at + "^^^^"]
        for width in (40, 60, 80):
            lines = cargo_rattle._fit_block(block, width)
            for line in lines:
                self.assertLessEqual(cargo_rattle._cells(line), width, line)
            code_line, mark_line = lines[3], lines[4]
            self.assertEqual(code_line[mark_line.index("^"):][:4], "true", (code_line, mark_line))  # the mark is under the word

    def test_a_good_check_says_not_a_proof_in_a_window_of_40_columns(self):
        w = self.session("fn main() {\n}\n", 40, 20)
        self.assertIn("not a proof", w.screen()[1])
        self.assertLessEqual(max(cargo_rattle._cells(l) for l in w.screen()), 40)

    def test_wide_and_combining_characters_count_as_the_cells_they_take(self):
        self.assertEqual(cargo_rattle._cells("\u65e5\u672c"), 4)
        self.assertEqual(cargo_rattle._cells("gr\u00f6\u00dfe"), 5)
        self.assertEqual(cargo_rattle._cells("o\u0308"), 1)
        self.assertLessEqual(cargo_rattle._cells(cargo_rattle._fit("\u65e5" * 30, 21)), 21)

    def test_each_draw_goes_over_the_old_screen_and_never_blanks_it(self):
        out = mock.Mock(wraps=io.StringIO())
        out.isatty.return_value = True
        with mock.patch.dict(os.environ, {"TERM": "xterm"}), mock.patch.object(cargo_rattle, "_enable_vt", return_value=True):
            w = cargo_rattle.Watch(self.ns(), out)
        text = io.StringIO()
        w.out = text
        w.result = cargo_rattle.CheckResult()
        w.result.ok = True
        w.proof = {"state": "unknown"}
        w.show()
        drawn = text.getvalue()
        self.assertTrue(drawn.startswith("\x1b[H"))
        self.assertNotIn("\x1b[2J", drawn)
        self.assertTrue(drawn.endswith("\x1b[J"))


class PhaseTests(Case):
    def test_a_watch_without_prove_starts_no_proof(self):
        for prove, wanted in ((False, []), (True, ["prove"])):
            with self.subTest(prove=prove):
                started = []

                def phase(name, *_args):
                    started.append(name)
                    return mock.Mock(**{"start.return_value": mock.Mock(lines=[], **{"done.is_set.return_value": False})})

                with mock.patch.object(cargo_rattle, "_PROVE_AFTER", 0), mock.patch.object(cargo_rattle, "_Phase", phase):
                    self.watch([None, None], prove=prove)
                self.assertEqual(started, wanted)

    def test_a_command_beside_the_watch_is_ended_by_cancel_with_its_children(self):
        """Also with a child that does not end at SIGTERM, with one that the command has left behind (not on Windows), and
        with one that prints nothing here, as a test."""
        kinds = [dict(ignores=i, stays=s, quiet=q) for i, s, q in (
            ((0, 1, 0), (1, 1, 0)) if os.name == "nt" else ((0, 1, 0), (1, 1, 0), (0, 0, 0), (1, 0, 0), (1, 1, 1)))]
        phases = []
        for n, kind in enumerate(kinds):
            child = ("import signal, sys, time\n%s\nfor n in range(300):\n"
                     "    open(sys.argv[1], 'a').write('.')\n    time.sleep(0.1)\n"
                     % ("signal.signal(signal.SIGTERM, signal.SIG_IGN)" if kind["ignores"] else ""))
            code = "import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', %r, %r]%s)\ntime.sleep(%d)\n" % (
                child, str(self.tmp / ("alive%d" % n)), ", stdout=-3, stderr=-3" if kind["quiet"] else "", 30 * kind["stays"])
            phases.append(cargo_rattle._Phase("run", [sys.executable, "-c", code], self.folder).start())
        alive = [self.tmp / ("alive%d" % n) for n in range(len(kinds))]
        self.until(lambda: all(file.is_file() for file in alive))

        def cancel(phase):
            start = time.perf_counter()
            phase.cancel()
            return time.perf_counter() - start

        with concurrent.futures.ThreadPoolExecutor() as pool:
            took = list(pool.map(cancel, phases))
        time.sleep(0.05)
        sizes = [file.stat().st_size for file in alive]
        time.sleep(0.25)
        for kind, phase, seconds, file, size in zip(kinds, phases, took, alive, sizes):
            with self.subTest(**kind):
                self.assertLess(seconds, 4 if kind["ignores"] else 2)
                self.assertIsNotNone(phase.proc.poll())
                self.assertEqual(file.stat().st_size, size, "the child still runs")

    def test_a_command_that_runs_too_long_is_stopped_and_says_so(self):
        phase = cargo_rattle._Phase("run", [sys.executable, "-c", "import time;time.sleep(60)"], self.folder, 0.3).start()
        self.assertTrue(phase.done.wait(10))
        self.assertTrue(phase.timed_out)

    def test_run_shows_the_output_and_status_of_the_program_and_a_save_stops_it(self):
        out = io.StringIO()
        w = cargo_rattle.Watch(self.ns(run=True), out)
        script = "print('hello from the program');import time;time.sleep(0.2)"
        w._command = lambda *words, flags=True: [sys.executable, "-c", script]
        steps = [None]

        def sleep(seconds):
            if seconds == cargo_rattle._WATCH_SETTLE:
                return
            time.sleep(0.4)
            w.tick()
            if not steps:
                raise KeyboardInterrupt
            steps.pop()
        w.sleep = sleep
        with _cwd(self.folder):
            w.run()
        shown = out.getvalue()
        self.assertIn("run    ended with status 0", shown)
        self.assertIn("hello from the program", shown)

    def test_prove_starts_by_itself_after_the_quiet_seconds(self):
        """With the options as the command line gives them: nothing there says how many seconds."""
        given = []
        with mock.patch.object(cargo_rattle.Watch, "run", lambda watch: given.append(watch.args) or 0):
            code, _, err = self.run_in(self.folder, "watch", "--prove", "--color", "never", "--compiler", str(self.compiler))
        self.assertEqual(code, 0, err)
        now, started = [0.0], []
        w = cargo_rattle.Watch(given[0], io.StringIO(), clock=lambda: now[0])
        says = json.dumps({"reason": "prove-finished", "verdict": "proved"})
        w._command = lambda *words, flags=True: [sys.executable, "-c", "print(%r)" % says]
        steps = [cargo_rattle._PROVE_AFTER - 0.1, cargo_rattle._PROVE_AFTER, None]

        def sleep(seconds):
            if seconds == cargo_rattle._WATCH_SETTLE:
                return
            started.append("prove" in w.phases)
            if not steps:
                raise KeyboardInterrupt
            now[0] = steps.pop(0) or now[0]
            if "prove" in w.phases:
                self.assertTrue(w.phases["prove"].done.wait(20))

        w.sleep = sleep
        asked = []  # no proof kit here, so the files hold no proof: only that the watch asks them is looked at
        with _cwd(self.folder), mock.patch.object(w, "_scan", lambda scan_id, project, passed=None: asked.append(passed)):
            w.run()
            self.until(lambda: len(asked) > 1)
        self.assertEqual(started, [False, False, True, True])
        self.assertEqual([type(passed) for passed in asked], [type(None), float])  # after the check, and after the proof

    def after_a_proof(self, argv, limit=None):
        """The watch after its own `prove`, for which ARGV stands in."""
        w = cargo_rattle.Watch(self.ns(color="never"), io.StringIO())
        w.result = cargo_rattle.CheckResult()
        w.result.ok = True
        phase = cargo_rattle._Phase("prove", argv, self.folder, limit).start()
        self.assertTrue(phase.done.wait(20))
        w._prove_done(phase)
        return w

    @unittest.skipIf(os.name == "nt", "`watch` starts no proof on Windows")
    def test_a_proof_that_was_ended_says_by_what(self):
        """It has no last line then, and `0 goals, 0 errors; run it to read them` led to nothing."""
        python = [sys.executable, "-c"]
        for argv, limit, why in (
                (python + ["import os; os.kill(os.getpid(), 9)"], None, "before it had an answer (signal: 9, SIGKILL)"),
                (python + ["import time; time.sleep(60)"], 0.3, "took more than 0 seconds and was stopped"),
                (python + ["raise SystemExit('odd words')"], None, "before it had an answer (exit status: 1): odd words"),
                ([str(self.tmp / "nothing")], None, "could not start: ")):
            with self.subTest(why=why):
                w = self.after_a_proof(argv, limit)
                self.assertEqual((w.proof["state"], w.proof["verdict"]), ("refused", "failed"))
                self.assertIn(why, w.proof["why"])
                self.assertEqual(w._proof_line(), "proof  NOT PROVED  " + w.proof["why"])

    def test_the_counts_of_a_proof_are_those_of_its_last_line(self):
        """Of what it prints only the last lines are kept."""
        end = {"reason": "prove-finished", "verdict": "refused", "message": None, "goals": 7, "errors": 500}
        said = "print(%r * 500 + %r)" % ('{"reason": "error"}\n', json.dumps(end))
        w = self.after_a_proof([sys.executable, "-c", said])
        self.assertEqual((w.proof["goals"], w.proof["errors"]), (7, 500))
        self.assertIn("said refused (7 goals, 500 errors); run it to read them", w._proof_line())

    def test_the_commands_beside_the_watch_get_the_options_that_they_take(self):
        """`watch` with options, then each line that it starts, both read as the command line reads them."""
        write(self.folder / "Rattle.json", json.dumps(dict(json.loads((self.folder / "Rattle.json").read_bytes()),
                                                           features={"a": [], "b": []})))
        given = ["--release", "--unchecked", "--offline", "--features", "a,b", "--no-default-features", "--jobs", "2",
                 "--target-dir", str(self.tmp / "out"), "--compiler", str(self.compiler)]
        asked = []
        with mock.patch.object(cargo_rattle, "cmd_watch", asked.append):
            self.run_in(self.folder, "watch", "--run", "--test", "--prove", *given)
        now = [0.0]
        w = cargo_rattle.Watch(asked[0], io.StringIO(), clock=lambda: now[0])
        with mock.patch.object(cargo_rattle, "_Phase") as phase, _cwd(self.folder):
            w.cycle()
            now[0] = cargo_rattle._PROVE_AFTER
            w.tick()
        started = {call.args[0]: call.args[1] for call in phase.call_args_list}
        self.assertEqual(sorted(started), ["prove", "run", "test"], w.result.problem)
        same = ("offline", "features", "no_default_features", "jobs", "target_dir", "compiler")
        for name, options in (("run", same + ("release", "unchecked")), ("test", same + ("release", "unchecked")),
                              ("prove", same)):
            with self.subTest(command=name):
                asked = asked[:1]
                with mock.patch.object(cargo_rattle, "cmd_" + name, asked.append):
                    code, _, err = self.run_in(self.folder, *started[name][2:])
                self.assertEqual((code, len(asked)), (0, 2), err)
                for option in options:
                    self.assertEqual(getattr(asked[1], option), getattr(asked[0], option), option)
        self.assertFalse(asked[1].release, "`prove` refuses it")

    def test_a_relative_path_leads_each_command_to_the_same_place(self):
        """They start in the package's folder, and `watch` may have been started in `src/` or above the package: a proof
        went into another target folder, and `watch` never said PROVED."""
        here = self.folder / "src"
        compiler, out = os.path.relpath(self.compiler, here), os.path.relpath(self.tmp / "out", here)
        now = [0.0]
        w = cargo_rattle.Watch(self.ns(compiler=compiler, target_dir=out, run=True, test=True, prove=True), io.StringIO(),
                               clock=lambda: now[0])
        with mock.patch.object(cargo_rattle, "_Phase") as phase, _cwd(here):
            w.cycle()
            now[0] = cargo_rattle._PROVE_AFTER
            w.tick()
        started = {call.args[0]: call.args[1] for call in phase.call_args_list}
        self.assertEqual(sorted(started), ["prove", "run", "test"], w.result.problem)
        for name, words in started.items():
            with self.subTest(command=name):
                self.assertEqual((words[words.index("--compiler") + 1], words[words.index("--target-dir") + 1]),
                                 (str(self.compiler), str(self.tmp / "out")))
                self.assertEqual("--manifest-path" in words, name != "test")
        with mock.patch.dict(os.environ, RATTLE_COMPILER=compiler), _cwd(here):
            asked = cargo_rattle._Phase("run", [sys.executable, "-c", "import os; print(os.environ['RATTLE_COMPILER'])"],
                                        self.folder).start()
            self.assertTrue(asked.done.wait(20))
        self.assertEqual(asked.lines, [str(self.compiler)])

    def test_nothing_is_left_running_after_ctrl_c(self):
        out = io.StringIO()
        w = cargo_rattle.Watch(self.ns(run=True), out)
        w._command = lambda *words, flags=True: [sys.executable, "-c", "import time;time.sleep(60)"]

        def sleep(seconds):
            if seconds == cargo_rattle._WATCH_SETTLE:
                return
            raise KeyboardInterrupt
        w.sleep = sleep
        with _cwd(self.folder):
            w.run()
        self.assertEqual(w.phases, {})
        self.assertEqual([t for t in threading.enumerate() if t.name.startswith("Thread") and not t.daemon
                          and t is not threading.main_thread()], [])

    @unittest.skipUnless(hasattr(signal, "SIGHUP"), "POSIX")
    def test_kill_and_a_closed_terminal_end_all_that_the_watch_started(self):
        """Each command that `watch` starts has a session of its own, so no terminal ends it. Some take their time to end, and
        the second signal comes meanwhile: a closed terminal sends SIGHUP twice."""
        code = ("import argparse, signal, sys, time; sys.path.insert(0, %r)\n"
                "from test_cargo_rattle import cargo_rattle\n"
                "signal.signal(signal.SIGHUP, signal.SIG_DFL)\n"  # these tests may run under `nohup`
                "w = cargo_rattle.Watch(argparse.Namespace(message_format='json'))\n"
                "w.cycle, w.changed, w.result = lambda: print('looks', flush=True), lambda: False, cargo_rattle.CheckResult()\n"
                "w.stop_phases = lambda: (time.sleep(1), print('ended all', flush=True))\n"
                "sys.exit(w.run())\n" % str(Path(__file__).parent))
        watches = []
        for how in (signal.SIGTERM, signal.SIGHUP):
            watch = subprocess.Popen([sys.executable, "-B", "-c", code], cwd=self.folder, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True)
            self.addCleanup(watch.communicate)
            self.addCleanup(watch.kill)
            watches.append((how, watch))
        for _, watch in watches:
            self.assertEqual(watch.stdout.readline(), "looks\n")
        for _ in range(2):
            for how, watch in watches:
                watch.send_signal(how)
            time.sleep(0.3)
        for how, watch in watches:
            with self.subTest(how=how.name):
                said, wrong = watch.communicate(timeout=20)
                self.assertEqual((watch.returncode, said.splitlines()[:1], wrong), (0, ["ended all"], ""))
                self.assertEqual(json.loads(said.splitlines()[-1])["reason"], "watch-stopped")


class ForeignTextTests(Case):
    """What others wrote (a program's output, a compiler message, a file name) never reaches the terminal as a
    control sequence, and a cut never leaves a color open."""

    ESC = "\x1b"

    def shown(self, result=None, lines=None, color="never", width=60):
        w = cargo_rattle.Watch(self.ns(color=color), io.StringIO())
        res = result or cargo_rattle.CheckResult()
        if result is None:
            res.ok = True
        w.result, w.title = res, "hello v0.1.0"
        if lines is not None:
            phase = cargo_rattle._Phase("run", [], self.folder)
            phase.lines, phase.status, phase.seconds = lines, 0, 0.1
            phase.done.set()
            w.phases = {"run": phase}
        with mock.patch.object(cargo_rattle.shutil, "get_terminal_size", lambda *_: os.terminal_size((width + 1, 24))):
            return w.screen()

    def test_an_escape_sequence_in_the_output_of_the_program_is_dropped(self):
        lines = self.shown(lines=["ok \x1b]0;a title\x07\x1b[2J\x1b[31mred\r", "tab\there \x9b31m \x00"])
        text = "\n".join(lines)
        self.assertNotIn(self.ESC, text)
        for bad in ("\x07", "\r", "\x00", "\x9b"):
            self.assertNotIn(bad, text)
        self.assertIn("tab\there", text)  # a tab stays
        self.assertIn("red", text)

    def test_an_escape_sequence_in_a_file_name_or_a_message_is_dropped(self):
        res = cargo_rattle.CheckResult()
        res.problem = "no such file: x" + self.ESC + "[2Jy.rt"
        res.blocks = [{"severity": "error", "rendered": "error: in " + self.ESC + "]0;pwned\x07z.rt\n  | bad\x1b[H\n",
                       "message": "m", "file": "z.rt", "line": 1, "column": 1}]
        self.assertNotIn(self.ESC, "\n".join(self.shown(res)))
        self.assertIn("x[2Jy.rt", "\n".join(self.shown(res)))

    def test_a_package_name_with_an_escape_is_dropped_from_the_title(self):
        w = cargo_rattle.Watch(self.ns(color="never"), io.StringIO())
        w.result, w.title = cargo_rattle.CheckResult(), "evil" + self.ESC + "[2J v1"
        w.result.ok = True
        self.assertNotIn(self.ESC, "\n".join(w.screen()))

    def test_a_cut_never_falls_inside_a_color_and_leaves_none_open(self):
        long_line = "error: " + "w" * 200
        res = cargo_rattle.CheckResult()
        res.blocks = [{"severity": "error", "rendered": long_line + "\n", "message": "m", "file": "a.rt", "line": 1,
                       "column": 1}]
        for width in range(40, 70):
            lines = self.shown(res, color="always", width=width)
            for line in lines:
                bare = cargo_rattle._OUR_SGR.sub("", line)
                self.assertNotIn(self.ESC, bare, line)  # no sequence is cut, none is foreign
                self.assertLessEqual(len(bare), width, line)
                opens = len(cargo_rattle._OUR_SGR.findall(line)) - 2 * line.count(self.ESC + "[0m")
                self.assertLessEqual(opens, 0, line)  # every color that was opened is closed


class ProofWordsTests(Case):
    """`watch` says what `status` says: a function that is proved up to assumptions is not called proved."""

    SUMMARY = {"proved": 3, "proved-up-to": 2, "unproved": 0, "no-contract": 1, "foreign": 2, "not-compiled": 0,
               "tests": 0}

    def scanned(self, summary):
        w = cargo_rattle.Watch(self.ns(color="never"), io.StringIO())
        w.result = cargo_rattle.CheckResult()
        w.result.ok, w.title = True, "hello v0.1.0"
        report = {"summary": summary, "crates": [], "assumptions": []}
        with mock.patch.object(cargo_rattle, "status_report", lambda *a, **k: report), \
                mock.patch.object(cargo_rattle, "target_dir", lambda *a: self.folder / "target"), \
                mock.patch.object(cargo_rattle, "_function_hashes", lambda *a: {}):
            w._scan(w.scan_id, None)
        return w

    def test_a_count_that_has_functions_up_to_assumptions_says_so(self):
        w = self.scanned(self.SUMMARY)
        self.assertEqual((w.proof["functions"], w.proof["up_to"]), (5, 2))
        line = [l for l in w.screen() if l.startswith("proof")][0]
        self.assertIn("5 functions, 2 of them proved up to assumptions", line)

    def test_a_count_with_none_up_to_assumptions_says_nothing_of_them(self):
        w = self.scanned(dict(self.SUMMARY, **{"proved-up-to": 0}))
        line = [l for l in w.screen() if l.startswith("proof")][0]
        self.assertIn("3 functions", line)
        self.assertNotIn("assumptions", line)

    def test_after_the_proof_of_the_watch_itself_the_counts_come_from_the_files(self):
        w = self.after_its_own_proof([{"name": "one", "state": "proved", "why": ""}], self.SUMMARY)
        self.assertEqual((w.proof["functions"], w.proof["seconds"]), (5, 1.0))
        self.assertIn("proof  PROVED  5 functions", w._proof_line())

    def test_a_look_at_files_that_changed_since_tells_nothing(self):
        """The first look, at files that are all proved, ends only after a save, when the second one has answered."""
        saved, ended, calls, watches, states = threading.Event(), threading.Event(), [], [], []
        self.addCleanup(saved.set)
        look = cargo_rattle.Watch._scan

        def status_report(*_args, **_named):
            calls.append(threading.current_thread())
            if len(calls) > 1:
                return {"summary": dict(self.SUMMARY, proved=0, unproved=3), "assumptions": [],
                        "crates": [{"name": "hello", "state": "unproved", "why": "`src/main.rt` changed after the proof"}]}
            saved.wait(20)
            return {"summary": self.SUMMARY, "assumptions": [], "crates": [{"name": "hello", "state": "proved", "why": ""}]}

        def scan(w, *args):
            watches.append(w)
            look(w, *args)
            if threading.current_thread() is calls[0]:
                ended.set()

        def save():
            self.until(lambda: calls)
            self.edit("fn main() {}\n// saved\n")

        def end_the_first_look():
            self.until(lambda: watches[0].proof["state"] == "never")
            saved.set()
            self.assertTrue(ended.wait(20))
            states.append(watches[0].proof["state"])

        with mock.patch.object(cargo_rattle, "status_report", status_report), \
                mock.patch.object(cargo_rattle, "_function_hashes", lambda *a: {}), \
                mock.patch.object(cargo_rattle.Watch, "_scan", scan):
            w, _, _ = self.watch([save, end_the_first_look])
        self.assertEqual((w.cycles, states), (2, ["never"]))

    @unittest.skipIf(os.name == "nt", "`watch` starts no proof on Windows")
    def test_a_look_that_ends_after_the_proof_does_not_write_over_its_answer(self):
        """In a large package a look at the files can take longer than a proof that crashes."""
        looks, go_on = [], threading.Event()
        self.addCleanup(go_on.set)

        def status_report(*_args, **_named):
            looks.append(threading.current_thread())
            if len(looks) == 1:
                go_on.wait(20)
            return {"summary": dict(self.SUMMARY, unproved=1), "assumptions": [],
                    "crates": [{"name": "hello", "state": "unproved", "why": "not proved here"}]}

        end = {"reason": "prove-finished", "verdict": "failed", "message": "the typing of `hello` crashed"}
        w = cargo_rattle.Watch(self.ns(prove=True, prove_after=0, color="never"), io.StringIO())
        w._command = lambda *_: [sys.executable, "-c", "print(%r)" % json.dumps(end)]
        with mock.patch.object(cargo_rattle, "status_report", status_report), \
                mock.patch.object(cargo_rattle, "_function_hashes", lambda *_: {}), _cwd(self.folder):
            w.cycle()
            self.until(lambda: looks)
            w.tick()
            self.assertTrue(w.phases["prove"].done.wait(20))
            w.tick()
            go_on.set()
            looks[0].join(20)
            w.tick()
        self.assertEqual((w.proof["state"], w.proof.get("why")), ("refused", "the typing of `hello` crashed"))

    def test_each_line_on_a_proof_names_its_target_on_windows(self):
        """There `build` makes an `.exe`, and no proof is about that."""
        w = self.after_its_own_proof([{"name": "one", "state": "proved", "why": ""}], dict(self.SUMMARY, **{"proved": 5, "proved-up-to": 0}))
        open_ = self.scanned(dict(self.SUMMARY, unproved=1))
        for windows, proved, asks in ((True, "PROVED  5 functions for x86_64-linux, not for Windows", " for x86_64-linux"), (False, "PROVED  5 functions", "")):
            with self.subTest(windows=windows), mock.patch.object(cargo_rattle, "IS_WINDOWS", windows):
                self.assertRegex(w._proof_line(), re.escape(proved) + r"(  \d|$)")
                self.assertRegex(open_._proof_line(), r"`cargo rattle prove` proves (it|them)%s$" % asks)
                self.assertTrue(cargo_rattle.not_checked_note().endswith("`cargo rattle prove` proves them%s." % asks))

    def test_the_proof_of_one_program_of_two_is_not_called_the_proof_of_the_package(self):
        """`watch --prove --bin one`: `prove` found nothing open, and nothing vouches for `two`."""
        why = "the last proof made no verdict of this program"
        for unproved in (1, 0):  # `two` states a contract, or none
            w = self.after_its_own_proof([{"name": "one", "state": "proved", "why": ""},
                                          {"name": "two", "state": "unproved", "why": why}],
                                         dict(self.SUMMARY, unproved=unproved))
            self.open_since(w, "the proof found nothing open, but `two`: " + why)

    def test_the_proof_of_a_library_alone_is_no_verdict_and_the_line_says_both(self):
        why = "no verdict covers this library (a library alone is not enough)"
        w = self.after_its_own_proof([{"name": "tiny", "state": "unproved", "why": why}],
                                     dict(self.SUMMARY, proved=0, unproved=1, **{"proved-up-to": 0}))
        self.open_since(w, "the proof found nothing open, but " + why)

    def test_a_function_that_the_proof_does_not_name_is_no_change_of_the_files(self):
        """Every program has its verdict, and the proof does not name each function with a contract."""
        w = self.after_its_own_proof([{"name": "one", "state": "proved", "why": ""}], dict(self.SUMMARY, unproved=1))
        self.open_since(w, "the proof found nothing open, but 1 function with a contract is not in it: "
                           "`cargo rattle status` says which")

    def open_since(self, w, why):
        self.assertIn(w.proof["state"], ("never", "stale"))  # the line says NOT PROVED in both
        self.assertTrue(w._proof_line().endswith("PROVED  " + why), w._proof_line())

    def after_its_own_proof(self, crates, summary):
        """A watch whose own `prove` has just found nothing open, where `status` says CRATES and SUMMARY."""
        w = self.scanned(self.SUMMARY)
        report = {"summary": summary, "crates": crates, "assumptions": []}
        phase = mock.Mock(lines=[json.dumps({"reason": "prove-finished", "verdict": "proved"})], seconds=1.0, hashes={})
        held = threading.Event()

        def status_report(*_args, **_named):
            held.wait(20)
            return report

        with mock.patch.object(cargo_rattle, "status_report", status_report), \
                mock.patch.object(cargo_rattle, "target_dir", lambda *a: self.folder / "target"), \
                mock.patch.object(cargo_rattle, "_function_hashes", lambda *a: {}):
            w._prove_done(phase)
            before = w._proof_line()  # until the files have been read, nothing is called proved
            held.set()
            self.until(lambda: w.proof["state"] != "looking")
        self.assertEqual(before, "proof  looking at the files...")
        return w


class ClockTests(Case):
    def test_files_with_a_time_ahead_of_our_clock_do_not_make_twenty_checks(self):
        future = time.time() + 86400
        for path in self.folder.rglob("*.rt"):
            os.utime(path, (future, future))
        w, shown, _ = self.watch([None])
        self.assertEqual(len(self.fake.commands("bodies")), 1)

    def test_a_save_during_the_check_is_still_checked_again(self):
        first = []

        def saving(command, cwd):
            done = self.fake(command, cwd)
            if command[1] == "bodies" and not first:
                first.append(1)
                self.edit("fn main() {\n    BAD\n}\n")
                future = time.time() + 86400
                os.utime(self.main, (future, future))
            return done
        out = io.StringIO()
        w = cargo_rattle.Watch(self.ns(), out)
        w.sleep = lambda seconds: (_ for _ in ()).throw(KeyboardInterrupt)
        with mock.patch.object(cargo_rattle, "run_compiler", saving), _cwd(self.folder):
            w.run()
        self.assertEqual(len(self.fake.commands("bodies")), 2)


class DocsTests(unittest.TestCase):
    def test_the_readme_names_each_line_of_the_json_and_each_word_of_the_screen(self):
        readme = (Path(SCRIPT).parent / "README.md").read_text(encoding="utf-8")
        for word in ("check-finished", "proof-state", "run-finished", "test-finished", "watch-stopped", '"proved": false',
                     "cargo rattle watch", "NOT PROVED"):
            self.assertIn(word, readme)


def json_text(data):
    return json.dumps(data)


if __name__ == "__main__":
    unittest.main()
