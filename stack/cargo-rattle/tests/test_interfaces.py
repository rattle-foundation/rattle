# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""What scripts and editors read of `cargo rattle`: the exit statuses, the version, keys and words of each JSON
output, and what the files of a project may hold. A change here breaks somebody's script, so it has to be meant.

A key may be added: each test asks that the keys of today are there (`has`), that the page which lists them names
each one that is printed (`named`, `listed`), and that a word or a status is the one of today. Nothing needs the real
compiler.

Run: python3 -m unittest discover -s tests -p test_interfaces.py -v
"""

import io
import json
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

import test_broken_by
import test_contracts
import test_fuzz
import test_prove_json
import test_strength
import test_test_functions
import test_try
import test_workspace
from test_build import POSIX, Base, make_compiler, write
from test_cargo_rattle import SCRIPT, _cwd, cargo_rattle
from test_check_watch import Case
from test_prove import Exec, ProveBase


class Keys:
    def has(self, line, *keys):
        """LINE is an object with at least KEYS: a later version may add one, and may not drop or rename one."""
        self.assertIs(type(line), dict)
        self.assertEqual([k for k in keys if k not in line], [], sorted(line))

    def named(self, command, *objects):
        """The row of COMMAND in the README, "JSON for tools", names each key of OBJECTS; the number of the format is
        named below the table."""
        page = Path(cargo_rattle.__file__).with_name("README.md").read_text(encoding="utf-8")
        (row,) = [line for line in page.splitlines() if line.startswith("| `%s` |" % command)]
        keys = {key for one in objects for key in one} - {"version", "format", "schema_version"}
        self.assertEqual([key for key in sorted(keys) if "`%s`" % key not in row], [])

    def listed(self, sections, objects, page=None):
        """Each key of OBJECTS, and of what is in them, is named in SECTIONS of the README, or on PAGE, a file of this
        repository: a key that is new needs its words there first."""
        readme = SCRIPT.with_name("README.md").read_text(encoding="utf-8")
        text = "".join(re.search(r"(?ms)^## %s\n(.*?)^## " % re.escape(title), readme).group(1) for title in sections)
        text += (SCRIPT.parents[2] / page).read_text(encoding="utf-8") if page else ""
        # `key`, `key.inner`, or a key in an example
        named = {word for code, key in re.findall(r'`([\w.]+)`|"(\w+)"\s*[:,]', text) for word in (code or key).split(".")}
        self.assertEqual(sorted({path.rpartition(".")[2] for path in keys_of(objects)} - named), [])


def keys_of(value, at=""):
    """Each key in VALUE with those above it, as `packages.name`. What is under `requires` and `values` is named by the user."""
    for key, more in value.items() if isinstance(value, dict) else ():
        yield at + key
        yield from () if key in ("requires", "values") else keys_of(more, at + key + ".")
    for more in value if isinstance(value, list) else ():
        yield from keys_of(more, at)


def interrupted(*_, **__):
    raise KeyboardInterrupt


def crashed(*_, **__):
    """A compiler that the system ends, in place of `run_compiler`."""
    return -11, "", ""


class CheckAndWatch(Keys, Case):
    END = ("reason", "version", "verdict", "proved", "exit_status", "errors", "warnings", "seconds", "message")

    def end_of(self, *argv):
        code, out, err = self.run_in(self.folder, "check", "--message-format", "json", *argv)
        lines = [json.loads(line) for line in out.splitlines()]
        self.assertEqual([line["reason"] for line in lines].count("check-finished"), 1, err)
        self.listed(["Check and watch"], lines, "stack/cargo-rattle/PROVE-JSON.md")
        self.assertEqual(lines[-1]["reason"], "check-finished")
        self.has(lines[-1], *self.END)
        self.assertEqual(lines[-1]["exit_status"], code)
        return code, lines[-1]

    def test_the_last_line_of_check_in_its_three_ends(self):
        named = ("--compiler", str(self.compiler))
        code, end = self.end_of(*named)
        self.assertEqual((code, end["verdict"], end["message"]), (0, "checks", None))
        self.edit("fn main() {\n    BAD\n}\n")
        code, end = self.end_of(*named)
        self.assertEqual((code, end["verdict"], end["message"]), (101, "refused", None))
        code, end = self.end_of()  # no compiler anywhere
        self.assertEqual((code, end["verdict"]), (1, "failed"))
        self.assertIn("no Rattle compiler found", end["message"])

    def test_a_crash_of_the_compiler_is_no_refusal(self):
        with mock.patch.object(cargo_rattle, "run_compiler", crashed):
            code, end = self.end_of("--compiler", str(self.compiler))
        self.assertEqual((code, end["verdict"], end["errors"]), (101, "failed", 0))
        self.assertIn("the compiler crashed (signal: 11, SIGSEGV)", end["message"])

    def test_a_compiler_that_fails_and_names_no_error_is_101_in_text_and_in_json(self):
        for said, words in (("something odd\n", "something odd"), ("", "nothing")):
            odd = mock.Mock(return_value=(1, said, ""))
            with self.subTest(said), mock.patch.object(cargo_rattle, "run_compiler", odd):
                code, _, err = self.run_in(self.folder, "check", "--compiler", str(self.compiler))
                self.assertEqual(code, 101, err)
                code, end = self.end_of("--compiler", str(self.compiler))
                self.assertEqual((code, end["verdict"], end["errors"]), (101, "failed", 0))
                self.assertEqual(end["message"], "the compiler failed and said: " + words)

    def test_a_check_that_could_not_run_is_1_in_watch_too(self):
        out = io.StringIO()
        with _cwd(self.folder), self.assertRaises(SystemExit) as stop:
            cargo_rattle.Watch(self.ns(message_format="json", compiler=None), out).run()
        end = json.loads(out.getvalue().splitlines()[0])
        self.assertIn("no Rattle compiler", str(stop.exception.code))
        self.assertEqual((end["reason"], end["verdict"], end["exit_status"]), ("check-finished", "failed", 1))

    def test_ctrl_c_is_130_in_every_command_and_in_the_last_line(self):
        for argv in (("check",), ("contracts",), ("build",), ("test",), ("try", str(self.cargo_project())),
                     ("check", "--message-format", "json"), ("contracts", "--message-format", "json")):
            with self.subTest(argv), mock.patch.object(cargo_rattle, "run_compiler", interrupted):
                try:
                    code, out, err = self.run_in(self.folder, *argv, "--compiler", str(self.compiler))
                except KeyboardInterrupt:  # what a person sees as a Python error, and a script as signal 2
                    self.fail("`%s` ended with KeyboardInterrupt" % argv[0])
                self.assertEqual((code, "interrupted" in err), (130, True), err)
                if "json" in argv:
                    end = json.loads(out.splitlines()[-1])
                    self.assertEqual((end["exit_status"], end["message"]), (130, "interrupted"))

    def cargo_project(self):
        write(self.work / "rust/Cargo.toml", '[package]\nname = "r"\nversion = "0.1.0"\nedition = "2021"\n')
        write(self.work / "rust/src/lib.rs", "pub fn one() -> u8 { 1 }\n")
        return self.work / "rust"

    def lines_of_watch(self, *ticks, **more):
        out = io.StringIO()
        w = cargo_rattle.Watch(self.ns(message_format="json", **more), out)
        w._command = lambda *words, **more: [sys.executable, "-c", "print('hello from the program')"]
        steps = list(ticks)

        def sleep(seconds):
            if seconds == cargo_rattle._WATCH_SETTLE:
                return
            if not steps:
                raise KeyboardInterrupt
            steps.pop(0)(w)
        w.sleep = sleep
        with _cwd(self.folder):
            code = w.run()
        lines = [json.loads(line) for line in out.getvalue().splitlines()]
        self.listed(["Check and watch"], lines, "stack/cargo-rattle/PROVE-JSON.md")
        return code, lines

    def test_the_lines_of_watch(self):
        def ended(w):
            for phase in w.phases.values():
                self.assertTrue(phase.done.wait(20))
            w.tick()
        code, lines = self.lines_of_watch(ended, lambda w: self.edit("BAD\n"), run=True, test=True)
        self.assertEqual(code, 0)
        for line in lines:
            self.has(line, "reason", "version", "cycle")
        by = {}
        for line in lines:
            by.setdefault(line["reason"], []).append(line)
        for end in by["check-finished"]:
            self.has(end, *self.END)
        self.assertEqual([(e["verdict"], e["exit_status"]) for e in by["check-finished"]], [("checks", 0), ("refused", 101)])
        for reason in ("run-finished", "test-finished"):
            (line,) = by[reason]
            self.has(line, "exit_status", "timed_out", "seconds", "output")
            self.assertEqual((line["exit_status"], line["timed_out"], line["output"]), (0, False, ["hello from the program"]))
        self.has(by["proof-state"][0], "state")
        (end,) = by["watch-stopped"]
        self.assertEqual((end["cycles"], end["exit_status"], end["message"]), (2, 0, None))

    def test_the_states_of_the_proof_line(self):
        out, read = io.StringIO(), [0]
        w = cargo_rattle.Watch(self.ns(message_format="json"), out)
        self.addCleanup(w.stop_phases)
        w.result = cargo_rattle.CheckResult()
        w.result.ok = True

        def line(*keys):
            """The state in the one line that was printed since the last look; the line has KEYS."""
            (said,) = [json.loads(text) for text in out.getvalue()[read[0]:].splitlines()]
            read[0] = len(out.getvalue())
            self.has(said, "reason", "version", "cycle", "state", *keys)
            self.listed(["Check and watch"], said)
            self.assertEqual((said["reason"], said["version"]), ("proof-state", 1))
            return said["state"]

        def scan(unproved=0, broken=None):
            """What is read from the files: UNPROVED functions, or files that cannot be read."""
            summary = {"proved": 3, "proved-up-to": 2, "unproved": unproved}
            report = mock.Mock(side_effect=broken, return_value={"summary": summary, "crates": [], "assumptions": []})
            with mock.patch.object(cargo_rattle, "status_report", report), \
                    mock.patch.object(cargo_rattle, "target_dir", lambda *_: self.folder), \
                    mock.patch.object(cargo_rattle, "_function_hashes", lambda *_: {}):
                w._scan(w.scan_id, None)
            w.show_state()

        def proof(verdict, message=None):
            """What our own `prove` ended with, before the files are read again."""
            lines = ['{"reason":"goal"}', json.dumps({"reason": "prove-finished", "verdict": verdict, "message": message})]
            with mock.patch.object(w, "_scan", lambda *_: None):
                w._prove_done(mock.Mock(lines=lines, seconds=1.0, hashes={}))
            w.show_state()

        scan(unproved=1)
        self.assertEqual(line("why", "changed", "unproved"), "never")
        scan()
        self.assertEqual(line("functions", "up_to"), "proved")
        scan(unproved=1)
        self.assertEqual(line("why", "changed", "unproved"), "stale")
        scan(broken=OSError("cannot be read"))
        self.assertEqual(line("why"), "unknown")
        proof("refused")
        self.assertEqual((line("goals", "errors", "verdict", "why"), w.proof["verdict"]), ("refused", "refused"))
        proof("failed", "the typing of `mid` crashed, so nothing is proved")  # what is said, and no `0 goals`
        self.assertEqual((line("goals", "errors", "verdict", "why"), w.proof["verdict"]), ("refused", "failed"))
        self.assertEqual(w._proof_line(), "proof  NOT PROVED  the typing of `mid` crashed, so nothing is proved")
        proof("proved")
        self.assertEqual(line(), "looking")  # `proved` is said only when the files agree
        if not cargo_rattle.IS_WINDOWS:
            w._command = lambda *words, **more: [sys.executable, "-c", "import time; time.sleep(60)"]
            w.folder, w.prove_at = self.folder, 0
            with mock.patch.object(w, "_hashes_for_proof", lambda *_: None):
                w.tick()
            self.assertEqual(line(), "proving")


class Ends(Exec):
    """The stand-in of `prove`'s steps, whose `theorem` step ends with a status of ours."""

    def __init__(self, status, text):
        super().__init__()
        self.ends, self.text, self.fail_on = status, text, "theorem"

    def __call__(self, command, cwd, env, what):
        status, out, err = super().__call__(command, cwd, env, what)
        return (status, out, err) if status == 0 else (self.ends, "", self.text)


class ProveEnds(Keys, ProveBase):
    def test_ctrl_c_is_130_and_the_last_line_says_so(self):
        folder = self.package(self.work / "p", {"mid": ("bin", ["std"], {})})
        with mock.patch.object(cargo_rattle, "_prove_exec", interrupted):
            code, out, _ = self.prove(folder, "--message-format", "json")
        end = json.loads(out.splitlines()[-1])
        self.assertEqual((code, end["reason"], end["verdict"], end["exit_status"], end["message"]),
                         (130, "prove-finished", "failed", 130, "interrupted"))

    def test_check_kit_prints_no_line_and_the_page_says_so_where_it_promises_one(self):
        argv = ("prove", "--check-kit", "--message-format", "json", "--compiler", str(self.compiler))
        self.assertEqual(self.run_in(self.work, *argv)[:2], (0, ""))
        with open(self.compiler / "rattle", "a", encoding="utf-8") as file:  # a file of the kit is other than its list says
            file.write("# edited\n")
        self.assertEqual(self.run_in(self.work, *argv)[:2], (1, ""))
        rows = (SCRIPT.parent / "PROVE-JSON.md").read_text(encoding="utf-8").splitlines()
        self.assertIn("but for a wrong command line (status 2) and for `--check-kit`, which print nothing here",
                      next(row for row in rows if row.startswith("| `prove-finished` ")))

    def test_a_wrong_value_of_an_option_has_a_last_line_too_and_a_message_has_no_name_before_it(self):
        folder = self.package(self.work / "p", {"mid": ("bin", ["std"], {})})
        for argv in (("--step-limit", "0"), ("--unfold-seconds", "nan"), ("--fill",), ("--fill-seconds", "0"),
                     ("--compiler", str(self.work / "none"))):
            with self.subTest(argv):
                code, out, err = self.prove(folder, "--message-format", "json", *argv)
                (line,) = out.splitlines()
                end = json.loads(line)
                self.assertEqual((code, end["reason"], end["verdict"], end["exit_status"]), (1, "prove-finished", "failed", 1))
                self.assertIn("cargo rattle: " + end["message"], err)  # as the last lines of `check` and `contracts` have it

    def test_a_step_that_names_no_error_of_the_code_is_no_refusal(self):
        """The compiler failed and said nothing, or the disk is full: that was "refused" with no reason, and the advice
        was to change the code."""
        folder = self.package(self.work / "p", {"mid": ("bin", ["std"], {})})
        full = "can't write target/prove/mid.rti: No space left on device (os error 28)"
        for text, refused, words in (("", False, "failed and said: nothing"), ("odd\n", False, "failed and said: odd"),
                                     ("error: %s\n" % full, False, "failed and said: " + full),
                                     ("error: %s\nerror: something\n  --> src/main.rt:1:1\n" % full, True, None),
                                     # a `mod two;` with no file: the code is what has to change
                                     ("error: can't read src/two.rt: No such file or directory (os error 2)\n", True, None)):
            with self.subTest(text), mock.patch.object(cargo_rattle, "_prove_exec", Ends(1, text)):
                code, out, _ = self.prove(folder, "--message-format", "json")
                end = json.loads(out.splitlines()[-1])
                self.assertEqual((code, end["verdict"], end["exit_status"]), (101, "refused" if refused else "failed", 101))
                self.assertIn(words, end["message"]) if words else self.assertIsNone(end["message"])
                code, _, err = self.prove(folder)
                self.assertEqual((code, "change the code" in err), (101, refused), err)

    def test_a_step_that_got_no_memory_says_so(self):
        folder = self.package(self.work / "p", {"mid": ("bin", ["std"], {})})
        for said, words in (("memory allocation of 464 bytes failed\n", "it ran out of memory"),
                            ("thread 'main' panicked at src/a.rt\n", "a fault of the compiler")):
            with self.subTest(said), mock.patch.object(cargo_rattle, "_prove_exec", Ends(0xC0000409 if os.name == "nt" else -6, said)):
                code, _, err = self.prove(folder)
                self.assertEqual(code, 102, err)
                self.assertIn(words, err)
                self.assertIn("no refusal of your code", err)

    def test_the_last_line_has_the_status_of_the_command_and_calls_only_101_a_refusal(self):
        folder = self.package(self.work / "p", {"mid": ("bin", ["std"], {})})
        for ends, text, status, why in ((1, "error: something\n", 101, None), (3, "error: reached the limit\n", 3, "limits"),
                                        (4, "error: src/main.rt changed\n", 4, "changed while it ran"),
                                        (-11, "", 102, "crashed (signal: 11, SIGSEGV)")):
            with self.subTest(ends), mock.patch.object(cargo_rattle, "_prove_exec", Ends(ends, text)):
                code, out, err = self.prove(folder, "--message-format", "json")
                end = json.loads(out.splitlines()[-1])
                self.has(end, "reason", "version", "verdict", "exit_status", "goals", "errors", "message")
                self.assertEqual((code, end["exit_status"]), (status, status))
                self.assertEqual(end["verdict"], "refused" if status == 101 else "failed")
                if why is None:
                    self.assertIsNone(end["message"])
                else:
                    self.assertIn(why, end["message"])
                    self.assertIn("error: " + end["message"], err)


class LastLine(Keys, ProveBase):
    """The five commands of `--message-format json`: one last line, whatever stops them. Without it a reader takes the
    output for one that was cut off."""
    COMMANDS = {"check": "check-finished", "watch": "watch-stopped", "contracts": "contracts-finished",
                "prove": "prove-finished", "strength": "strength-finished"}

    def setUp(self):
        super().setUp()
        self.folder = self.package(self.work / "p", {"mid": ("bin", ["std"], {})})

    def last(self, command, *argv, plus=(), folder=None):
        """(status, message, standard error) of a run that prints one last line."""
        code, out, err = self.run_in(folder or self.folder, *plus, command, "--message-format", "json", *argv)
        lines = [json.loads(text) for text in out.splitlines()]
        self.assertEqual([line["reason"] for line in lines].count(self.COMMANDS[command]), 1, err)
        self.assertEqual((lines[-1]["reason"], lines[-1]["version"]), (self.COMMANDS[command], 1))
        self.assertEqual((lines[-1]["exit_status"], "Traceback" in err), (code, False), err)
        if command == "watch":
            self.listed(["Check and watch"], lines, "stack/cargo-rattle/PROVE-JSON.md")
            self.assertEqual(lines[-1]["cycle"], lines[-1]["cycles"])
        return code, lines[-1]["message"], err

    def test_where_there_is_no_manifest_or_a_broken_one(self):
        broken = self.work / "broken"
        write(broken / "Rattle.json", '{"name": "x", ')
        for command in self.COMMANDS:
            for folder, words in ((self.work, "could not find `Rattle.json`"), (broken, "Rattle.json")):
                with self.subTest(command, folder=folder.name):
                    code, message, err = self.last(command, folder=folder)
                    self.assertEqual((code, words in message, message in err), (1, True, True), err)

    def test_with_two_compilers_named(self):
        for command in self.COMMANDS:
            with self.subTest(command):
                self.assertEqual(self.last(command, "--compiler", str(self.compiler), plus=["+x"])[:2],
                                 (1, "+x and --compiler both name a compiler; give one"))

    def test_beside_another_watch(self):
        with _cwd(self.folder), cargo_rattle.watch_lock(mock.Mock(manifest_path=None, target_dir=None)):
            code, message, err = self.last("watch", "--compiler", str(self.compiler))
        self.assertEqual(code, 1)
        self.assertIn("another `cargo rattle watch` is running", message)
        self.assertIn("cargo rattle: " + message, err)

    def test_strength_with_a_list(self):
        self.assertEqual(self.last("strength", "--list", "--compiler", str(self.compiler))[:2],
                         (1, "--list does not go with --message-format json"))

    @unittest.skipIf(not POSIX or os.geteuid() == 0, "root writes everywhere")
    def test_in_a_folder_that_cannot_be_written(self):
        self.folder.chmod(0o555)
        self.addCleanup(self.folder.chmod, 0o755)
        for command in ("check", "watch", "contracts", "prove"):  # `strength` writes nothing there
            with self.subTest(command):
                code, message, err = self.last(command, "--compiler", str(self.compiler))
                self.assertEqual((code, message in err), (1, True), err)
                self.assertIn("target: permission denied. The folder or file is read-only", message)

    def test_where_target_is_a_file(self):
        write(self.folder / "target", "of mine")
        for command in ("check", "watch", "contracts", "prove"):
            with self.subTest(command):
                code, message, err = self.last(command, "--compiler", str(self.compiler))
                self.assertEqual((code, message in err), (1, True), err)
                self.assertIn("target is not a folder, and this command needs one there", message)

    def test_without_a_folder_for_temporary_files(self):
        with mock.patch.object(cargo_rattle.tempfile, "mkdtemp", side_effect=PermissionError(13, "no", "/tmp/x")):
            code, message, err = self.last("strength", "--compiler", str(self.compiler))
        self.assertEqual((code, message in err), (1, True), err)
        self.assertIn("%s: permission denied" % os.path.abspath("/tmp/x"), message)

    def test_after_ctrl_c_while_prove_says_what_it_proved(self):
        """The steps are done, and the notes on tests and on what is taken on trust read each source."""
        with mock.patch.object(cargo_rattle, "_tests_not_run", interrupted):
            code, message, err = self.last("prove", "--compiler", str(self.compiler))
        self.assertEqual((code, message, "Proved" in err, "interrupted" in err), (130, "interrupted", True, True), err)


@unittest.skipUnless(POSIX, "the stand-in compiler is a shell script")
class Tests(Keys, unittest.TestCase):
    setUp = test_test_functions.Running.setUp
    run_tests = test_test_functions.Running.run_tests

    def test_a_failed_doc_test_and_a_package_that_does_not_compile_are_101(self):
        with mock.patch.object(cargo_rattle, "run_doc_command", side_effect=SystemExit(101)):
            self.assertEqual(self.run_tests("good")[0], 101)
        with mock.patch.object(cargo_rattle.Build, "steps", return_value=False):
            self.assertEqual(self.run_tests("good")[0], 101)

    def test_the_json_of_test(self):
        code, out, err = self.run_tests("--json")
        self.assertEqual(code, 101, out + err)
        said = json.loads(out.strip().splitlines()[-1])
        self.has(said, "version", "format", "proved", "success", "tests")
        self.assertEqual((said["version"], said["format"], said["proved"], said["success"]), (1, 1, False, False))
        self.named("test --json", said, *said["tests"])
        for test in said["tests"]:
            self.has(test, "target", "kind", "name", "outcome", "output", "note")
            self.assertEqual((test["target"], test["kind"]), ("tiny", "lib"))
        self.assertEqual({t["name"]: t["outcome"] for t in said["tests"]}, {
            "tests::good": "ok", "tests::bad": "failed", "tests::boom": "ok", "tests::later": "ignored"})

    def test_the_three_kinds_of_a_test(self):
        for file in ("src/tiny_main.list", "tests/api.list"):
            write(self.package / file, "132 %s::good\n" % Path(file).stem)
        write(self.package / "src/main.rt", "fn main() {}\n")
        write(self.package / "tests/api.rt", "")
        _, out, err = self.run_tests("good", "--json")
        self.assertEqual({(t["target"], t["kind"]) for t in json.loads(out.strip().splitlines()[-1])["tests"]},
                         {("tiny", "lib"), ("tiny", "bin"), ("api", "test")}, err)

    def test_the_doc_tests_have_no_json_and_say_so(self):
        code, out, err = self.run_tests("--doc", "--json")
        self.assertEqual((code, out, "--doc takes no --json" in err), (1, "", True), err)

    def test_ctrl_c_is_130(self):
        with mock.patch.object(cargo_rattle._TestRun, "run", interrupted):
            code, _, err = self.run_tests()
        self.assertEqual(code, 130, err)
        self.assertIn("interrupted", err)


@unittest.skipIf(sys.platform == "win32", "the stand-in for the compiler is a shell script")
class Fuzz(unittest.TestCase):
    setUp = test_fuzz.Running.setUp
    targets = test_fuzz.Running.targets
    fuzz = test_fuzz.Running.fuzz

    def test_ctrl_c_is_130(self):
        self.targets(magic=test_fuzz.PANICS_ON_FF)
        with mock.patch.object(cargo_rattle, "fuzz_loop", interrupted):
            code, out, err = self.fuzz("run", "magic", "--seed", "1")
        self.assertEqual(code, 130, out + err)


class Strength(Keys, ProveBase):
    LAX = "#[total]\npub fn f(a: u32) -> u32\n    ensures { a ≤ result }\n{\n    a\n}\n"
    KEYS = ("reason", "version", "crate", "function", "place", "verdict", "why", "witness", "on_purpose", "total", "seconds")
    END = ("reason", "version", "fixed", "loose", "on_purpose", "open", "not_looked_at", "seconds", "exit_status", "message")

    def strength(self, source, checker, *argv):
        folder = self.package(self.work / "p", {"mid": ("lib", ["std"], {"src/lib.rt": source})})
        with mock.patch.object(cargo_rattle._Strength, "check_crate", checker):
            return self.run_in(folder, "strength", "--compiler", str(self.compiler), *argv)

    def lines(self, source, checker, *argv):
        """(the lines for the functions, the last line, stderr) of a run with JSON."""
        code, out, err = self.strength(source, checker, "--message-format", "json", *argv)
        lines = [json.loads(text) for text in out.splitlines()]
        self.assertEqual([(line["reason"], line["version"]) for line in lines],
                         [("function", 1)] * (len(lines) - 1) + [("strength-finished", 1)], err)
        self.listed(["How much a contract says"], lines)
        self.has(lines[-1], *self.END)
        self.assertEqual(lines[-1]["exit_status"], code)
        return lines[:-1], lines[-1], err

    def test_the_json_of_strength_and_the_status_of_deny_loose(self):
        loose = ("strength_canary_det", "_det", "_no")
        (line,), end, err = self.lines(self.LAX, test_strength.fake_checker(refused=loose))
        self.has(line, *self.KEYS)
        self.assertEqual([end[key] for key in ("fixed", "loose", "on_purpose", "open", "exit_status", "message")],
                         [0, 1, 0, 0, 0, None], err)
        self.assertEqual((line["crate"], line["function"], line["place"], line["verdict"], line["on_purpose"], line["total"]),
                         ("mid", "f", "src/lib.rt:2", "loose", None, True))
        self.has(line["witness"], "inputs", "first", "second")
        self.assertEqual(self.strength(self.LAX, test_strength.fake_checker(refused=loose), "--deny-loose")[0], 101)
        end = self.lines(self.LAX, test_strength.fake_checker(refused=loose), "--deny-loose")[1]
        self.assertEqual((end["exit_status"], end["message"]), (101, None))
        meant = "// strength: loose: a bound is enough\n" + self.LAX
        (line,), end, err = self.lines(meant, test_strength.fake_checker(refused=loose), "--deny-loose")
        self.assertEqual((line["on_purpose"], end["loose"], end["on_purpose"], end["exit_status"]),
                         ("a bound is enough", 1, 1, 0), err)

    def test_a_stray_file_that_is_not_utf_8_is_passed_over(self):
        """The compiler reads only what a `mod` names, and names such a file itself."""
        old = self.work / "p/crates/mid/src/old.rs"
        old.parent.mkdir(parents=True)
        old.write_bytes("// caf\xe9\n".encode("latin-1"))
        (line,), end, err = self.lines(self.LAX, test_strength.fake_checker(refused=("strength_canary_det", "_det", "_no")))
        self.assertEqual((line["verdict"], end["exit_status"]), ("loose", 0), err)

    def test_the_last_line_says_why_no_function_was_asked_about(self):
        for source, argv, words in ((self.LAX, ("--function", "ff"), "has a name that --function gave. `cargo rattle strength --list` lists them."),
                                    ("fn f() {}\n", (), "`strength` asks each `pub fn` of the package. Put `pub` on a function")):
            with self.subTest(argv):
                functions, end, err = self.lines(source, test_strength.fake_checker(), *argv)
                self.assertEqual((functions, end["exit_status"]), ([], 0), err)
                self.assertIn("No function was asked about: ", str(end["message"]))
                self.assertIn(words, end["message"])
                self.assertIn(end["message"], self.strength(source, test_strength.fake_checker(), *argv)[1])

    def test_a_package_that_the_compiler_refuses_is_101(self):
        def refused(self, name, theorem, only=()):
            raise cargo_rattle.Refused("the contracts of `mid` failed")
        code, _, err = self.strength(self.LAX, refused)
        self.assertEqual(code, 101, err)

    def test_a_crash_and_a_step_that_ran_too_long_are_no_refusal(self):
        for step, code, words in (
                (mock.Mock(return_value=(-11, "", "")), 101, "the interface of `mid` crashed (signal: 11, SIGSEGV): "),
                (mock.Mock(return_value=(1, "", "error: no\n")), 101, "the interface of `mid` failed:\nerror: no\n"),
                (mock.Mock(side_effect=cargo_rattle.StepTimedOut("the `interface` step took more than 3600 seconds")), 1,
                 "the `interface` step took more than 3600 seconds")):
            with self.subTest(words), mock.patch.object(cargo_rattle, "_prove_exec", step):
                got, _, err = self.strength(self.LAX, test_strength.fake_checker())
                self.assertEqual((got, words in err), (code, True), err)
                self.assertEqual(step.call_args[0][3], "`interface` step")
                functions, end, _ = self.lines(self.LAX, test_strength.fake_checker())
                self.assertEqual((functions, end["exit_status"], words.strip() in end["message"]), ([], code, True))

    def test_the_last_line_when_it_cannot_start_and_after_ctrl_c(self):
        with mock.patch.object(cargo_rattle, "_prove_exec", interrupted):
            _, end, err = self.lines(self.LAX, test_strength.fake_checker())
            self.assertEqual((end["exit_status"], end["message"], "interrupted" in err), (130, "interrupted", True), err)
        _, end, err = self.lines(self.LAX, test_strength.fake_checker(), "--bin", "nobody")
        self.assertEqual((end["exit_status"], end["message"] in err), (1, True), err)
        self.assertEqual(end["message"], "no program named `nobody` (this package has none)")


class Status(Keys, Base):
    SOURCE = 'extern "C" {\n    fn getpid() -> i32;\n}\n\n#[total]\npub fn one() -> u8 { 1 }\n'

    def test_the_json_of_status(self):
        folder = self.project()
        write(folder / "src/main.rt", self.SOURCE + "mod gr\u00f6\u00dfe;\n")
        write(folder / "src/gr\u00f6\u00dfe.rt", "pub fn two() -> u8 { 2 }\n")
        code, out, err = self.run_in(folder, "status", "--json")
        self.assertEqual((code, out.isascii()), (0, True), out + err)  # JSON on a stream that has no such letter too
        report = json.loads(out)
        self.assertEqual((report["version"], report["format"]), (1, 1))
        self.has(report, "package", "summary", "assumptions", "rests_on", "assumptions_may_lack", "crates")
        self.has(report["package"], "name", "version")
        self.has(report["summary"], "proved", "proved-up-to", "unproved", "no-contract", "foreign", "not-compiled", "tests")
        (crate,) = report["crates"]
        self.has(crate, "name", "package", "kind", "state", "why", "files", "macros", "problems", "functions")
        self.assertEqual(crate["kind"], "bin")
        by = {f["name"]: f for f in crate["functions"]}
        for function in by.values():
            self.has(function, "name", "file", "line", "state", "contract", "notes")
        self.assertEqual((by["hello::getpid"]["state"], by["hello::getpid"]["abi"]), ("foreign", "C"))
        self.assertEqual(by["hello::one"]["state"], "unproved")
        self.assertIn("hello::gr\u00f6\u00dfe::two", by)
        (foreign,) = report["assumptions"]
        self.named("status --json", report, report["package"], crate, foreign, *by.values())
        self.assertEqual({k: foreign[k] for k in ("kind", "crate", "name", "file", "line", "abi")}, {
            "kind": "foreign", "crate": "hello", "name": "hello::getpid", "file": "src/main.rt", "line": 2, "abi": "C"})
        crates = json.loads(self.run_in(self.two_crates(), "status", "--json")[1])["crates"]
        self.assertEqual({crate["name"]: crate["kind"] for crate in crates}, {"app": "bin", "app_a": "lib", "app_b": "lib"})


class Metadata(Keys, test_workspace.Case):
    def test_the_members_of_a_workspace(self):
        self.root(["libs/*"])
        self.write("libs/core", {"name": "core", "version": "0.1.0", "crates": {}})
        self.write("libs/web", {"name": "web", "version": "0.2.0", "crates": {}, "requires": {"core": "0.1.0"},
                                "packages": {"core": {"version": "0.1.0", "path": "../core"}}})
        graph = json.loads(self.run_in(self.ws, "metadata")[0])
        self.assertEqual((graph["version"], graph["format_version"]), (1, 1))
        self.listed(["Metadata", "Workspaces"], graph)
        members = graph["workspace"]["members"]
        web = {member["name"]: member for member in members}["web"]
        self.has(web, "path", "name", "package", "manifest_path", "dependencies")
        self.has(web["package"], "name", "version", "crates", "rattle", "requires")
        (edge,) = web["dependencies"]
        self.assertEqual((edge["name"], edge["req"], edge["found"], edge["compatible"]), ("core", "0.1.0", True, True))
        graph = json.loads(self.run_in(self.ws / "libs/web", "metadata")[0])
        self.assertEqual((graph["version"], graph["format_version"]), (1, 1))
        self.assertEqual(graph["root"]["package"]["requires"], {"core": "0.1.0"})

    def test_a_package_that_cannot_be_read_and_one_that_is_not_here(self):
        self.write("app", {"packages": {"gone": {"version": "0.1.0", "path": "../gone"},
                                        "http": {"version": "0.1.0", "url": "https://example.org/http-0.1.0.zip", "sha256": "0" * 64}}})
        for sections in (["Metadata"], ["Metadata", "Workspaces"]):  # a package alone, and then a member
            graph = json.loads(self.run_in(self.ws / "app", "metadata")[0])
            self.assertEqual("workspace" in graph, len(sections) == 2)
            self.assertEqual([package["status"] for package in graph["packages"]], ["unreadable", "not-fetched"])
            self.has(graph["problems"][0], "package", "message")
            self.listed(sections, graph)
            self.root(["app"])


class Goals(Keys, test_broken_by.Setup):
    goals = test_broken_by.Json.goals

    def test_what_a_run_on_the_values_gave(self):
        self.probe("4294967295\n")
        ran = self.goals("c03-distance")[1]["broken_by"]["ran"]
        self.has(ran, "call", "outcome", "returned", "after", "clause", "holds", "expected", "numbers")
        self.assertEqual((ran["outcome"], ran["after"]), ("returned", []))

    def test_what_the_text_to_paste_is_for(self):
        found = set()
        for source, text in ((test_prove_json.LOOP_SOURCE, test_prove_json.LOOP), (test_prove_json.DOUBLE, test_prove_json.OPEN)):
            self.source(source)
            self.says(text)
            for line in test_prove_json.lines_of(self.json()[1]):
                found |= {text["purpose"] for text in line.get("paste", ())}
        self.assertEqual(found, {"answer", "default_tactic", "invariants"})


class Others(Keys, test_contracts.Case):
    def test_the_last_line_of_contracts_has_the_keys_of_a_list_of_one_crate(self):
        folder = self.project()
        self.fake.lists["hello"] = test_contracts.LINES  # what the real compiler said, with a line of each kind
        _, lines, _ = self.json(folder)
        self.has(lines[-1], "reason", "version", "crate", "crates", "types", "functions", "clauses", "errors",
                 "exit_status", "message")
        self.assertEqual({line["reason"] for line in lines}, {"crate", "type", "function", "contracts-finished"})
        self.listed([], lines, "rattle/docs/CONTRACTS-JSON.md")

    def test_a_crash_of_the_compiler_is_no_error_of_the_code(self):
        folder = self.project()
        with mock.patch.object(cargo_rattle, "run_compiler", crashed):
            code, lines, _ = self.json(folder)
        self.assertEqual((code, len(lines), lines[-1]["errors"], lines[-1]["exit_status"]), (101, 1, 0, 101))
        self.assertIn("the compiler crashed (signal: 11, SIGSEGV)", lines[-1]["message"])

    def test_contracts_says_why_there_is_no_list_when_the_compiler_names_no_error(self):
        folder = self.project()
        for said, words in (("something odd\n", "something odd"), ("", "nothing")):
            odd = mock.Mock(return_value=(1, said, ""))
            with self.subTest(said), mock.patch.object(cargo_rattle, "run_compiler", odd):
                code, lines, _ = self.json(folder)
                self.assertEqual((code, len(lines), lines[-1]["errors"], lines[-1]["exit_status"]), (101, 1, 0, 101))
                self.assertEqual(lines[-1]["message"], "the compiler failed and said: " + words)

    def test_a_warning_is_no_error_in_the_last_line_of_contracts(self):
        """`check` counts the errors alone too, and a compiler that fails with a warning alone has said no reason."""
        folder, warning = self.project(), "warning: unused variable: `x`\n --> src/main.rt:1:4\n  |\n"
        for fails in (False, True):
            def warns(command, *rest):
                status, out, err = self.fake(command, *rest)
                return (1, "", warning) if fails else (status, out, err + warning)
            with self.subTest(fails=fails), mock.patch.object(cargo_rattle, "run_compiler", warns):
                code, lines, err = self.json(folder)
                (line,) = [line for line in lines if line["reason"] == "error"]
                self.assertEqual((line["severity"], lines[-1]["errors"]), ("warning", 0))
                self.assertEqual((code, lines[-1]["message"]), (101, "the compiler failed and said: nothing") if fails else (0, None), err)

    def test_contracts_says_which_crate_is_a_library(self):
        _, lines, _ = self.json(self.two_crates())
        self.assertEqual({line["crate"]: line["kind"] for line in lines if line["reason"] == "crate"},
                         {"app": "bin", "app_a": "lib", "app_b": "lib"})

    def test_vendor_prints_what_goes_into_rattle_json_and_nothing_else(self):
        folder = self.project()
        code, out, err = self.run_in(folder, "vendor")
        self.assertEqual((code, json.loads(out)), (0, {"packages": {}}), err)

    def test_the_list_of_proof_status(self):
        write(self.work / "rattle.toml", '[package]\nname = "old"\nproved = true\n[proof]\nchecked = 2026-12-01\n')
        code, out, err = self.run_in(self.work, "proof-status", "--json")
        self.assertEqual((code, json.loads(out)), (0, [{"package": "old", "proved": True, "proof": {"checked": "2026-12-01"}}]), err)
        self.listed(["JSON for tools"], [dict(row, proof=None) for row in json.loads(out)])

    def test_the_words_of_doctor(self):
        results = [(word, word, "", "mend it") for word in ("ok", "warning", "error", "skip")]
        with mock.patch.object(cargo_rattle, "_run_doctor_checks", lambda quick=False: results):
            code, out, _ = self.run_in(self.work, "doctor", "--json")
        report = json.loads(out)
        self.assertEqual((report["version"], report["schema_version"]), (1, 1))
        self.assertEqual((code, report["errors"], report["ok"]), (101, 1, False))
        self.assertEqual([check["status"] for check in report["checks"]], ["ok", "warning", "error", "skip"])
        self.named("doctor --json", report, *report["checks"])


class Try(Keys, test_try.Base):
    CARGO = test_try.CARGO + '[features]\nunion = []\n[dependencies]\nserde = "1"\nthiserror = "1"\n'
    FILES = {"src/main.rs": "fn main() { demo::ok(); }\n", "tests/a.rs": "fn t() {}\n", "examples/e.rs": "fn main() {}\n",
             "src/more.rs": "pub fn h() -> u32 { std::sync::NOSUCH }\npub fn i() -> u32 { needs_vec() }\n",
             "src/lib.rs": """\
use serde::Serialize;
use thiserror::Error;
pub union U { a: u32 }
pub fn f() -> u32 { nosuch_fn() }
pub fn g() -> u32 { nosuch_fn() }
pub fn ok() -> u32 { 1 }
#[cfg(feature = "union")]
union Bits { a: u32 }
#[cfg(windows)]
pub fn w() -> u32 { 3 }
/// It doubles.
pub fn double(x: u32) -> u32 { x + x }
mod more;
mod gone;
"""}
    KEYS = """
        causes; causes.compiler_says; causes.errors; causes.example; causes.example.file; causes.example.line;
        causes.example.text; causes.functions; causes.key; causes.kind; causes.knock_on_places; causes.more;
        causes.more.file; causes.more.line; causes.more.text; causes.places; causes.title; causes.what_to_do;
        compiler; compiler_runs; copy; files; files.read; files.unchanged; files_unchanged; files_unknown; folder; functions;
        functions.built; functions.left_out_by_cfg; functions.looked_at; functions.set_aside; functions.unknown;
        nearest; nearest.file; nearest.first; nearest.first.cause; nearest.first.line; nearest.first.text;
        nearest.knock_on_places; nearest.places; notes; packages; packages.built; packages.dependencies; packages.dependencies.built;
        packages.dependencies.from; packages.dependencies.name; packages.dependencies.why; packages.dependency; packages.edition; packages.features;
        packages.folder; packages.functions; packages.functions.built; packages.functions.left_out_by_cfg;
        packages.functions.left out; packages.functions.set aside;
        packages.functions.set_aside; packages.functions.unknown; packages.left_out_by_cfg; packages.name;
        packages.not_read; packages.not_read.examples; packages.not_read.tests; packages.skipped;
        packages.targets; packages.targets.compiler_step; packages.targets.files; packages.targets.files.read;
        packages.targets.files.unchanged; packages.targets.kind; packages.targets.name;
        packages.targets.refused_but_left_out_by_cfg; packages.targets.refused_but_left_out_by_cfg.file;
        packages.targets.refused_but_left_out_by_cfg.line; packages.targets.refused_but_left_out_by_cfg.message;
        packages.targets.refused_but_left_out_by_cfg.text; packages.targets.root; packages.targets.rounds;
        packages.targets.set_aside; packages.targets.set_aside_items; packages.targets.set_aside_items.cause;
        packages.targets.set_aside_items.file; packages.targets.set_aside_items.follows_from_another;
        packages.targets.set_aside_items.line; packages.targets.set_aside_items.name;
        packages.targets.set_aside_items.round; packages.targets.set_aside_items.what; packages.targets.status;
        packages.targets.unplaced; packages.targets.why; packages.version; prove_first; prove_first.file;
        prove_first.function; prove_first.line; prove_first.signature; version; walls"""

    def test_the_keys_and_words_of_the_json(self):
        """The project shows each: what the compiler refuses, what a `cfg` leaves out, crates that are not here."""
        code, said, err = self.try_(self.project(self.FILES, self.CARGO), json_out=True)
        self.assertEqual((code, said["version"]), (0, 1), err)
        self.named("try --json", said)
        self.assertEqual(set(" ".join(self.KEYS.split()).split("; ")), set(keys_of(said)))
        (package,), total = said["packages"], said["functions"]
        counts = {key: n for key, n in package["functions"].items() if " " not in key}
        self.assertEqual({key: total[key] for key in counts}, counts)  # one spelling of each
        self.assertEqual([package["functions"].get(key) for key in ("set aside", "left out")],  # their names in preview 3
                         [counts["set_aside"], counts["left_out_by_cfg"]])
        self.assertEqual({cause["kind"] for cause in said["causes"]},
                         {"name", "dependency", "library", "no-file", "unsupported", "other"})

    def test_where_a_dependency_is_from_and_the_last_step_that_passed(self):
        write(self.tmp / "demo/near/Cargo.toml", test_try.CARGO.replace('"demo"', '"near"'))
        write(self.tmp / "demo/near/src/lib.rs", "pub fn n() -> u32 { 1 }\n")
        cargo = test_try.CARGO + ('[dependencies]\nserde = "1"\nrand = { git = "https://example.test/rand" }\n'
                                  'near = { path = "near" }\nfar = { path = "../far" }\n')
        source = "use serde::S;\nuse rand::R;\npub fn a() -> u32 { near::n() + far::m() }\n"
        code, said, err = self.try_(self.project({"src/lib.rs": source}, cargo), json_out=True)
        (package,) = [one for one in said["packages"] if one["name"] == "demo"]
        self.assertEqual({one["name"]: one["from"] for one in package["dependencies"]}, {
            "serde": "crates.io", "rand": "a git repository", "near": "a folder (built here)", "far": "a folder"}, err)
        self.assertEqual({one["name"]: one["built"] for one in package["dependencies"]},
                         {"serde": "not read", "rand": "not read", "near": "built whole", "far": "not read"})
        self.assertEqual(package["targets"][0]["status"], "builds after items were set aside")
        code, said, err = self.try_(self.project({"src/lib.rs": "pub fn a() -> u32 { nosuch_fn() }\n"}), "--rounds", "1", json_out=True)
        self.assertEqual(said["packages"][0]["targets"][0]["compiler_step"], "interface", err)


class Files(Base):
    """Rattle.json, Rattle.lock.json and rattle-toolchain.toml."""

    def with_entry(self, **more):
        write(self.work / "tiny/Rattle.json", json.dumps(
            {"name": "tiny", "version": "0.1.0", "crates": {"tiny": {"path": ".", "deps": []}}}))
        write(self.work / "tiny/src/lib.rt", "pub fn t() {}\n")
        return self.project(extra=dict({"packages": {"tiny": {"version": "0.1.0", "path": "../tiny"}}}, **more))

    def rewrite(self, folder, **more):
        file = folder / "Rattle.json"
        write(file, json.dumps(dict(json.loads(file.read_text(encoding="utf-8")), **more)))

    def test_a_key_of_a_later_version_in_an_entry_of_packages_stops_no_build(self):
        folder = self.with_entry(packages={"tiny": {"version": "0.1.0", "path": "../tiny", "later": 1}})
        code, _, err = self.build(folder)
        self.assertEqual(code, 0, err)

    def test_deps_is_a_list(self):
        folder = self.project(extra={"crates": {"hello": {"path": ".", "deps": "std"}}})
        code, _, err = self.build(folder)
        self.assertEqual(code, 1)
        self.assertIn("has to be a list of crate names", err)

    def test_requires_with_options_is_read_alike_by_every_command(self):
        """`build` takes `{"version": .., "optional": true}` in `requires` as it takes a version text."""
        folder = self.with_entry(requires={"tiny": {"version": "0.1.0", "optional": True, "features": []}})
        for argv in (("build", "--compiler", str(self.compiler)), ("lock",), ("lock", "--locked"), ("metadata",), ("tree",),
                     ("build", "--locked", "--compiler", str(self.compiler))):
            with self.subTest(argv):
                code, _, err = self.run_in(folder, *argv)
                self.assertEqual(code, 0, err)
        root = json.loads(self.run_in(folder, "metadata")[1])["root"]
        self.assertEqual((root["package"]["requires"], root["dependencies"]), (
            {"tiny": "0.1.0"}, [{"name": "tiny", "req": "0.1.0", "found": True, "compatible": True}]))
        lock = json.loads((folder / "Rattle.lock.json").read_text(encoding="utf-8"))
        self.assertEqual(lock["requires"], {"tiny": "0.1.0"})

    def test_an_optional_requirement_that_is_not_listed_is_no_problem_and_another_is(self):
        folder = self.with_entry()
        for optional, code in ((True, 0), (False, 1)):
            self.rewrite(folder, requires={"extra": {"version": "0.1.0", "optional": optional}}, packages={})
            for argv in (("lock",), ("lock", "--locked")):
                with self.subTest(argv, optional=optional):
                    got, _, err = self.run_in(folder, *argv)
                    self.assertEqual((got, "requires extra 0.1.0" in err), (code, not optional), err)

    def test_a_requirement_with_no_version_or_a_wrong_one(self):
        folder = self.with_entry()
        for requires, code, words in (
                ({"tiny": {"optional": True}}, 0, ""), ({"tiny": {"version": 1}}, 1, "`version` of `requires.tiny` of "),
                ({"tiny": 1}, 1, "has to be a version text or an object"), ([], 1, "has to be an object")):
            self.rewrite(folder, requires=requires)
            for argv in (("build", "--compiler", str(self.compiler)), ("lock",), ("metadata",)):
                with self.subTest(argv, requires=requires):
                    got, _, err = self.run_in(folder, *argv)
                    self.assertEqual((got, words in err), (code, True), err)

    def test_the_lock_leaves_out_what_a_package_requires_with_no_version(self):
        folder = self.with_entry()
        write(self.work / "low/Rattle.json", json.dumps({"name": "low", "version": "0.1.0", "crates": {"low": {"path": "."}}}))
        write(self.work / "tiny/Rattle.json", json.dumps({
            "name": "tiny", "version": "0.1.0", "crates": {"tiny": {"path": "."}},
            "requires": {"low": {}, "more": {"version": "0.1.0", "optional": True}}}))
        self.rewrite(folder, packages={name: {"version": "0.1.0", "path": "../" + name} for name in ("low", "tiny")})
        self.assertEqual(self.run_in(folder, "lock")[0], 0)
        lock = json.loads((folder / "Rattle.lock.json").read_text(encoding="utf-8"))
        self.assertEqual({p["name"]: p["requires"] for p in lock["packages"]}, {"low": {}, "tiny": {}})  # no `null`

    def test_a_requirement_that_is_not_listed_is_a_problem_without_a_version_too(self):
        """A lock file has no place for a requirement with no version: `lock` and `lock --locked` left it out and
        said yes, and every build stopped. A build also counts the own `packages` of a package."""
        folder = self.with_entry()
        tiny = json.loads((self.work / "tiny" / "Rattle.json").read_text(encoding="utf-8"))
        self.rewrite(folder, requires={"tiny": "0.1.0"})
        self.assertEqual(self.run_in(folder, "lock")[0], 0)
        for who, own, theirs in (("the program", {"more": {}}, {}),
                                 ("tiny", {}, {"requires": {"more": {"optional": False}}}),
                                 ("tiny", {}, {"packages": {"more": {"version": "0.1.0", "path": "../more"}}})):
            write(self.work / "tiny" / "Rattle.json", json.dumps(dict(tiny, **theirs)))
            self.rewrite(folder, requires=dict(own, tiny="0.1.0"))
            self.assertEqual(self.run_in(folder, "build", "--compiler", str(self.compiler))[0], 1)
            for argv in (("lock", "--locked"), ("lock",)):
                with self.subTest(argv, who=who, theirs=theirs):
                    code, _, err = self.run_in(folder, *argv)
                    self.assertEqual(code, 1, err)
                    self.assertIn("%s requires more, and `packages` has no more" % who, err)

    def test_a_package_that_no_build_can_read_is_no_package_to_lock(self):
        folder = self.with_entry()
        tiny = json.loads((self.work / "tiny" / "Rattle.json").read_text(encoding="utf-8"))
        for requires, words in (({"x": {"optional": "yes"}}, "`optional` of `requires.x` of Rattle.json has to be a boolean"),
                                ({"x": 1}, "`requires.x` of Rattle.json has to be a version text or an object"),
                                ([], "`requires` of Rattle.json has to be an object")):
            with self.subTest(requires):
                write(self.work / "tiny" / "Rattle.json", json.dumps(dict(tiny, requires=requires)))
                self.assertEqual(self.run_in(folder, "build", "--compiler", str(self.compiler))[0], 1)
                code, _, err = self.run_in(folder, "lock")
                self.assertEqual((code, "tiny: " + words in err), (1, True), err)

    def test_a_feature_that_no_build_can_read_stops_lock_too(self):
        folder = self.with_entry()
        tiny = json.loads((self.work / "tiny" / "Rattle.json").read_text(encoding="utf-8"))
        for asked, features, words in ((["x"], {}, "the package `tiny` has no feature `x`"), ([], [], "`tiny` has to be an object"),
                                       (["x"], {"x": ["y"]}, "feature `x` of package `tiny` names `y`, which is not a feature")):
            with self.subTest(asked=asked, features=features):
                write(self.work / "tiny" / "Rattle.json", json.dumps(dict(tiny, features=features)))
                self.rewrite(folder, requires={"tiny": {"version": "0.1.0", "features": asked}})
                self.assertEqual(self.run_in(folder, "build", "--compiler", str(self.compiler))[0], 1)
                code, _, err = self.run_in(folder, "lock")
                self.assertEqual((code, words in err), (1, True), err)

    def test_a_wrong_option_is_refused_by_every_command(self):
        """`pack` made a package of it that nobody can build, and `lock` a lock file that no build reads."""
        folder = self.with_entry()
        plain = {"requires": {"tiny": {"version": "0.1.0"}}, "packages": {"tiny": {"version": "0.1.0", "path": "../tiny"}}}
        names = "a list of feature names"
        wrong = [(option, value, want, key) for key in plain for option, value, want in (
            ("optional", "yes", "a boolean"), ("default_features", 0, "a boolean"), ("features", 3, names), ("features", ["a b"], names))]
        for place, root in (("alone", folder), ("a member of a workspace", self.work)):
            if root != folder:
                write(root / "Rattle.json", json.dumps({"workspace": {"members": [folder.name]}}))
            self.rewrite(folder, **plain)
            self.assertEqual([self.run_in(folder, *argv)[0] for argv in (("lock",), ("lock", "--locked"))], [0, 0])
            lock = (root / "Rattle.lock.json").read_bytes()
            for option, value, want, key in wrong:
                self.rewrite(folder, **dict(plain, **{key: {"tiny": dict(plain[key]["tiny"], **{option: value})}}))
                for argv in (("build", "--compiler", str(self.compiler)), ("pack",), ("lock",), ("lock", "--locked"),
                             ("metadata",), ("tree",), ("update",)):
                    with self.subTest(argv, option=option, key=key, place=place):
                        code, _, err = self.run_in(folder, *argv)
                        self.assertEqual(code, 1, err)
                        self.assertIn("`%s` of `%s.tiny` of " % (option, key), err)
                        self.assertIn("has to be " + want, err)
            self.assertEqual(((root / "Rattle.lock.json").read_bytes(), list(folder.glob("*.zip"))), (lock, []))

    def test_a_lock_of_a_later_format_is_refused_and_kept_and_a_key_more_is_not_refused(self):
        folder = self.with_entry()
        self.assertEqual(self.run_in(folder, "lock")[0], 0)
        lock = json.loads((folder / "Rattle.lock.json").read_text(encoding="utf-8"))
        write(folder / "Rattle.lock.json", json.dumps(dict(lock, later={"a": 1})))
        for argv in (("lock", "--locked"), ("build", "--locked", "--compiler", str(self.compiler))):
            code, out, err = self.run_in(folder, *argv)
            self.assertEqual(code, 0, out + err)
        later = json.dumps(dict(lock, format_version=2))
        for argv in (("lock", "--locked"), ("build", "--locked", "--compiler", str(self.compiler)),
                     ("lock", "--offline"), ("remove", "tiny"), ("lock",)):
            with self.subTest(argv):
                write(folder / "Rattle.lock.json", later)
                code, out, err = self.run_in(folder, *argv)
                self.assertEqual(code, 1, out + err)
                self.assertIn("format_version", err)
                self.assertIn("a later version of `cargo rattle` wrote it", err)
                self.assertEqual((folder / "Rattle.lock.json").read_text(encoding="utf-8"), later)

    def test_what_is_no_lock_file_is_written_again(self):
        folder = self.with_entry()
        self.assertEqual(self.run_in(folder, "lock")[0], 0)
        file = folder / "Rattle.lock.json"
        good = file.read_text(encoding="utf-8")
        for raw in (b"{", b"[]", b"{}", b'{"format_version": 0}', b'{"format_version": "2"}', b'{"format_version": true}',
                    good.encode("utf-16")):  # which `>` of Windows PowerShell 5.1 writes
            with self.subTest(raw[:40]):
                file.write_bytes(raw)
                code, _, err = self.run_in(folder, "lock", "--locked")
                self.assertEqual((code, "run `cargo rattle lock` to write it again" in err), (1, True), err)
                self.assertEqual(self.run_in(folder, "lock")[0], 0)
                self.assertEqual(file.read_text(encoding="utf-8"), good)

    def test_the_file_of_the_toolchain_holds_one_table(self):
        folder = self.project()
        write(folder / "rattle-toolchain.toml", '[toolchain]\nchannel = "a"\n\n[other]\nx = 1\n')
        code, _, err = self.run_in(folder, "build")
        self.assertEqual(code, 1)
        self.assertIn("has to hold one table, [toolchain]", err)

    @unittest.skipUnless(POSIX, "a toolchain is linked with a symbolic link")
    def test_the_order_of_the_compilers_in_a_build(self):
        home = mock.patch.object(cargo_rattle, "_toolchains_home", lambda: self.tmp / "home" / ".rattle")
        home.start()
        self.addCleanup(home.stop)
        for name in ("on_path", "pinned", "default", "named"):
            (make_compiler(self.tmp / name) / "rattle").chmod(0o755)
        for name in ("pinned", "default"):
            self.assertEqual(self.run_in(self.work, "toolchain", "link", name, str(self.tmp / name))[0], 0)
        self.assertEqual(self.run_in(self.work, "toolchain", "default", "default")[0], 0)
        folder = self.project()

        def used():
            self.assertEqual(self.run_in(folder, "build", "-v")[0], 0)
            return Path(self.fake.calls[-1][0][0]).resolve().parent.name
        with mock.patch.dict(os.environ, {"PATH": str(self.tmp / "on_path")}):
            self.assertEqual(used(), "default")
            write(folder / "rattle-toolchain.toml", '[toolchain]\nchannel = "pinned"\n')
            write(folder / "src/main.rt", "fn main() {}\n// another text, so that it is built again\n")
            self.assertEqual(used(), "pinned")
            write(folder / "src/main.rt", "fn main() {}\n// and another\n")
            with mock.patch.dict(os.environ, {"RATTLE_COMPILER": str(self.tmp / "named")}):
                self.assertEqual(used(), "named")


if __name__ == "__main__":
    unittest.main()
