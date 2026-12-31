# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for the messages that a newcomer meets in the first hour, and that each need one more sentence:
a program without `fn main()` (explained after the compiler's refusal), a compiler that the system ends, a
command in a folder of no package, a key of Rattle.json that nothing reads or whose `path` leads nowhere, a
network that is not there, a build with `--unchecked`, a mark that is no proof, a package name with letters
that are not ASCII, `new` in a package, a command that does not exist, arguments for the program with no `--`
before them, a page that only the repository has, and the refusal of a program that starts another program.

Run: python3 -m unittest discover -s tests -v
"""

import argparse
import ast
import errno
import io
import json
import os
import re
import socket
import ssl
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import test_bench
import test_fuzz
import test_try
from test_build import Base, write
from test_cargo_rattle import SCRIPT, _cwd, cargo_rattle, run_cargo_rattle
from test_prove import ProveBase
from test_update import FakeIndex

REPOSITORY = Path(__file__).resolve().parents[3]
NO_MAIN = "#[total]\nfn double(x: u8) -> u8\n    ensures { result \u2261 x + x }\n{\n    x + x\n}\n"


class NoMain(ProveBase):
    """The compiler decides whether a program has a `main`; when it refuses one for lacking it, two lines
    below its sentence say what to do. cargo-rattle refuses nothing itself."""

    BUILD_SAYS = ("error: `hello::main` must be defined in the crate's root, with no parameters and no "
                  "`async`\n")
    PROVE_SAYS = ("error: in `Program`: `Rattle.hello.contracts` doesn't export `main-claim`\n\n"
                  "found 1 error\n")
    IS = "error: `hello` is a program (src/main.rt) but has no `fn main()`"
    HELP = ("help: add `fn main() { ... }` to src/main.rt, or make it a library: "
            "rename src/main.rt to src/lib.rt")

    def program(self, text=NO_MAIN, name="hello", root="main.rt"):
        folder = self.work / name
        code, _, err = self.run_in(self.work, "new", name)
        self.assertEqual(code, 0, err)
        if root != "main.rt":
            (folder / "src" / "main.rt").rename(folder / "src" / root)
        write(folder / "src" / root, text)
        return folder

    def ask(self, command, folder, refused=True, says=None):
        """Run `command` with a compiler that says what the real one says about a missing `main`
        (or, with `refused` false, accepts everything)."""
        says = says or (self.PROVE_SAYS if command == "prove" else self.BUILD_SAYS)

        def compiler(cmd, cwd, *rest):
            if refused and cmd[1] in ("bodies", "build", "interface"):
                return 1, "", says
            return self.fake(cmd, cwd, *rest)

        def proof(cmd, cwd, env, what):
            if refused and cmd[1] == "verdict":
                return 1, "", says
            return self.exec(cmd, cwd, env, what)

        with mock.patch.object(cargo_rattle, "run_compiler", compiler), \
                mock.patch.object(cargo_rattle, "_prove_exec", proof):
            return self.run_in(folder, command, "--compiler", str(self.compiler))

    def test_build_run_and_prove_say_it_is_missing_and_what_to_do(self):
        folder = self.program()
        for command in ("build", "run", "prove"):
            with self.subTest(command=command):
                code, _, err = self.ask(command, folder)
                self.assertEqual(code, 101, err)
                self.assertIn(self.IS, err)
                self.assertIn(" --> src/main.rt:1:1\n" + self.HELP, err)
                said = self.PROVE_SAYS if command == "prove" else self.BUILD_SAYS
                self.assertIn(said.splitlines()[0], err)
                # below the compiler's own sentence, not instead of it
                self.assertGreater(err.index(self.IS), err.index(said.splitlines()[0]))

    def test_a_main_with_parameters_or_async_is_shown_where_it_is(self):
        for number, main in enumerate(("fn main(x: u8) {}\n", "async fn main() {}\n", "pub fn main(\n    x: u8,\n) {}\n")):
            with self.subTest(main=main):
                folder = self.program("// a comment\n" + main, name="other%d" % number)
                code, _, err = self.ask("build", folder)
                self.assertEqual(code, 101, err)
                self.assertIn(" --> src/main.rt:2:1\nhelp: `fn main` takes no parameters and isn't `async`", err)
                self.assertNotIn("has no `fn main()`", err)

    def test_nothing_is_refused_before_the_compiler_has_spoken(self):
        folder = self.program()
        for command in ("build", "prove"):
            with self.subTest(command=command):
                code, _, err = self.ask(command, folder, refused=False)
                self.assertEqual(code, 0, err)
                self.assertNotIn("has no `fn main()`", err)

    def test_a_main_that_the_text_does_not_show_is_left_to_the_compiler(self):
        for text in ("app::entry!(run);\n", 'include!("main_impl.rs");\n', "use inner::main;\n",
                     'const U: &str = "http://x"; fn main() {}\n'):
            with self.subTest(text=text):
                folder = self.program(text, name="again")
                for command in ("build", "prove"):
                    code, _, err = self.ask(command, folder, refused=False)
                    self.assertEqual(code, 0, err)
                cargo_rattle.shutil.rmtree(folder)

    def test_a_refusal_for_another_reason_gets_no_such_line(self):
        folder = self.program()
        code, _, err = self.ask("build", folder, says="error: expected `u8`, found `&str`\n")
        self.assertEqual(code, 101)
        self.assertNotIn("has no `fn main()`", err)

    def test_a_program_with_a_main_that_the_compiler_refuses_gets_no_such_line(self):
        folder = self.program("mod inner { pub fn main() {} }\nuse inner::main;\n")
        for command in ("build", "prove"):
            with self.subTest(command=command):
                code, _, err = self.ask(command, folder)
                self.assertEqual(code, 101)
                self.assertNotIn("has no `fn main()`", err)

    def test_a_dialect_program_names_its_own_file(self):
        folder = self.program(NO_MAIN, root="main.rs")
        _, _, err = self.ask("build", folder)
        self.assertIn("is a program (src/main.rs) but has no `fn main()`", err)
        self.assertIn("rename src/main.rs to src/lib.rs", err)

    def test_prove_json_output_is_not_changed(self):
        folder = self.program()

        def proof(cmd, cwd, env, what):
            return (1, "", self.PROVE_SAYS) if cmd[1] == "verdict" else self.exec(cmd, cwd, env, what)
        with mock.patch.object(cargo_rattle, "_prove_exec", proof):
            _, out, err = self.run_in(folder, "prove", "--compiler", str(self.compiler),
                                      "--message-format", "json")
        self.assertNotIn("has no `fn main()`", out + err)

    def test_a_library_needs_no_main(self):
        code, _, err = self.run_in(self.work, "new", "tiny", "--lib")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.ask("build", self.work / "tiny", refused=False)[0], 0)


class SaidTwice(ProveBase):
    """The compiler says some errors of a contract twice, word for word (`<=`, `ensures { true }`, a name that
    specs/ does not define): `prove` says each once."""

    ERROR = "error: `<=` is not in scope\n --> src/main.rt:4:18\n  |\n4 |     requires { a <= b }\n  |\n\n"
    OTHER = "error: `<=` is not in scope\n --> src/main.rt:9:18\n  |\n9 |     requires { c <= d }\n  |\n\n"

    def ask(self, says, *extra):
        folder = self.work / "hello"
        if not folder.exists():
            self.assertEqual(self.run_in(self.work, "new", "hello")[0], 0)

        def proof(cmd, cwd, env, what):
            return (1, "", says) if cmd[1] == "theorem" else self.exec(cmd, cwd, env, what)
        with mock.patch.object(cargo_rattle, "_prove_exec", proof):
            return self.run_in(folder, "prove", "--compiler", str(self.compiler), *extra)

    def test_the_same_error_twice_in_a_row_is_said_and_counted_once(self):
        code, _, err = self.ask(self.ERROR * 2 + "found 2 errors\n")
        self.assertEqual(code, 101, err)
        self.assertEqual(err.count("error: `<=` is not in scope"), 1, err)
        self.assertIn("found 1 error\n", err)

    def test_two_errors_that_differ_both_stay(self):
        _, _, err = self.ask(self.ERROR + self.OTHER * 2 + "found 3 errors\n")
        self.assertEqual(err.count("error: `<=` is not in scope"), 2, err)
        self.assertIn("found 2 errors\n", err)

    def test_json_has_one_line_for_it_and_counts_one(self):
        _, out, err = self.ask(self.ERROR * 2 + "found 2 errors\n", "--message-format", "json")
        lines = [json.loads(line) for line in out.splitlines()]
        self.assertEqual([x["reason"] for x in lines], ["error", "prove-finished"], out + err)
        self.assertEqual(lines[-1]["errors"], 1)
        self.assertNotIn("errors_found", lines[-1])


class OutsideAPackage(Base):
    """A command that needs a package and is run in no package says which file is missing, where, and what makes
    a package: `test` too, which reads a Bazel module where there is one."""

    COMMANDS = (("run",), ("build",), ("check",), ("prove",), ("test",), ("test", "--doc"), ("bench",),
                ("fuzz", "list"), ("status",))

    def folder(self, name, **files):
        folder = self.work / name
        folder.mkdir()
        for file, text in files.items():
            write(folder / file.replace("_", "."), text)
        return folder

    def test_an_empty_folder_is_sent_to_new(self):
        folder = self.folder("plain")
        for command in self.COMMANDS:
            with self.subTest(command=" ".join(command)):
                code, _, err = self.run_in(folder, *command)
                self.assertEqual(code, 1)
                self.assertRegex(err, "^cargo rattle: (no|could not find) `?Rattle.json`? ")
                self.assertIn(" in %s or " % folder.resolve(), err)
                self.assertIn("`cargo rattle new NAME` starts a package", err)
                self.assertNotIn("stack/", err)

    def test_a_folder_of_cargo_is_sent_to_init(self):
        folder = self.folder("app", Cargo_toml='[package]\nname = "app"\n')
        for command in self.COMMANDS:
            with self.subTest(command=" ".join(command)):
                code, _, err = self.run_in(folder, *command)
                self.assertEqual(code, 1)
                self.assertIn("This folder has a Cargo.toml: run `cargo rattle init`", err)

    def test_test_says_that_it_also_runs_the_tests_of_a_bazel_module(self):
        _, _, err = self.run_in(self.folder("plain"), "test")
        self.assertIn("no MODULE.bazel in", err)
        self.assertIn("`rattle_test`", err)

    def test_a_list_of_packages_without_crates_is_still_told_of_the_module(self):
        """A program's Rattle.json, which `add` writes: there is a file, so it is not called missing."""
        code, _, err = self.run_in(self.folder("program", Rattle_json='{"packages": {}}\n'), "test")
        self.assertEqual(code, 1)
        self.assertIn("no MODULE.bazel in", err)
        self.assertNotIn("could not find", err)

    def test_the_root_of_a_workspace_is_called_one(self):
        folder = self.folder("all", Rattle_json='{"workspace": {"members": ["one"]}}\n')
        write(folder / "one/Rattle.json", '{"name": "one", "version": "0.1.0", "crates": {}}\n')
        root = "cargo rattle: %s is a workspace root: go into a member" % (folder.resolve() / "Rattle.json")
        for command, more in ((("build",), True), (("test",), True), (("test", "--doc"), True), (("bench",), False),
                              (("fuzz", "list"), False), (("fuzz", "run", "f"), False)):
            with self.subTest(command):
                code, out, err = self.run_in(folder, *command)
                self.assertEqual((code, out, err), (1, "", root + ", or name one with --manifest-path" * more + "\n"))

    def test_the_folder_is_named_and_not_a_dot(self):
        folder = self.folder("plain")
        for command in ("tree", "metadata", "pack"):
            with self.subTest(command=command):
                code, _, err = self.run_in(folder, command)
                self.assertEqual(code, 1)
                if command == "pack":
                    self.assertIn("no Rattle.json and no rattle.toml in %s" % folder.resolve(), err)
                else:  # these look in the folders above too, and say what to type
                    self.assertIn("could not find `Rattle.json` in %s or any parent folder. " % folder.resolve(), err)
                    self.assertIn("`cargo rattle new NAME` starts a package", err)


class UnusedKeys(Base):
    """A key of Rattle.json that nothing reads gets a warning, as in Cargo, and one that Cargo's users expect
    gets the words for what does the same here. The build goes on, and its output stays as it was."""

    def manifest(self, folder, change):
        file = folder / "Rattle.json"
        data = json.loads(file.read_text(encoding="utf-8"))
        change(data)
        write(file, json.dumps(data))
        return file

    def test_a_key_of_cargo_is_named_and_what_does_it_here(self):
        folder = self.project()
        file = self.manifest(folder, lambda m: m.update(dependencies={"tiny": "0.1.0"}))
        for command in ("build", "check"):
            with self.subTest(command=command):
                code, _, err = self.run_in(folder, command, "--compiler", str(self.compiler))
                self.assertEqual(code, 0, err)
                self.assertEqual(err.count('warning: unused key "dependencies" in %s' % file.resolve()), 1, err)
                self.assertIn("`cargo rattle add`", err)

    def test_a_key_in_a_crate_is_named_with_the_crate(self):
        folder = self.project()
        self.manifest(folder, lambda m: m["crates"]["hello"].update(dep=["std"]))
        code, _, err = self.build(folder)
        self.assertEqual(code, 0, err)
        self.assertIn('warning: unused key "crates.hello.dep" in ', err)
        self.assertNotIn("cargo rattle add", err)

    def test_a_key_in_an_entry_of_packages_or_requires_is_named_with_the_package(self):
        """A misspelled `optional` leaves a feature out, and beside a `path` nothing reads a `url`."""
        folder = self.project()
        write(self.work / "tiny/Rattle.json", json.dumps(
            {"name": "tiny", "version": "0.1.0", "crates": {"tiny": {"path": ".", "deps": []}}}))
        write(self.work / "tiny/src/lib.rt", "pub fn t() {}\n")
        entry = {"version": "0.1.0", "path": "../tiny", "optional": False, "features": [], "default_features": True}
        self.manifest(folder, lambda m: m.update(packages={"tiny": entry}, requires={"tiny": {"version": "0.1.0"}}))
        self.assertNotIn("unused key", self.build(folder)[2])
        self.manifest(folder, lambda m: m.update(
            packages={"tiny": dict(entry, optionall=True, url="https://example.org/tiny-0.1.0.zip")},
            requires={"tiny": {"version": "0.1.0", "feature": []}}))
        code, _, err = self.build(folder)
        self.assertEqual(code, 0, err)
        self.assertEqual(re.findall(r'warning: unused key "([^"]*)"', err),
                         ["packages.tiny.optionall", "packages.tiny.url", "requires.tiny.feature"])

    def test_pack_and_publish_say_it_before_a_version_is_out(self):
        """Bazel refuses a package with such a key, and nobody can change a version that the index has."""
        folder = self.project()
        self.manifest(folder, lambda m: m["crates"]["hello"].update(dep=["std"]))
        publish = ("publish", "--index", str(Path(__file__).resolve().parent / "fixtures/index"), "--license", "MIT",
                   "--owner", "1=me", "--url", "https://github.com/me/hello/releases/download/v0.1.0/hello-0.1.0.zip")
        for argv, where in ((("pack",), "Rattle.json"), (publish, "the archive's Rattle.json")):
            with self.subTest(argv[0]):
                code, _, err = self.run_in(folder, *argv)
                self.assertEqual(code, 0, err)
                self.assertEqual(err.count('warning: unused key "crates.hello.dep" in %s; did you mean `deps`?\n' % where),
                                 1, err)
        data = write(self.work / "data/Rattle.json", '{"name": "data", "version": "0.1.0", "licence": "MIT"}').parent
        code, _, err = self.run_in(data, "pack")  # a manifest with no `crates`, as one that Bazel reads can be
        self.assertEqual((code, err.count('unused key "licence"')), (0, 1), err)

    def test_it_comes_before_the_refusal_that_it_explains(self):
        folder = self.project()

        def change(data):
            data["dependencies"] = {"tiny": "0.1.0"}
            data["crates"]["hello"]["deps"].append("tiny")

        self.manifest(folder, change)
        code, _, err = self.build(folder)
        self.assertEqual(code, 1)
        self.assertLess(err.index('unused key "dependencies"'), err.index("needs `tiny`"))

    def test_the_output_for_tools_stays_json(self):
        folder = self.project()
        self.manifest(folder, lambda m: m.update(dependencies={}))
        code, out, err = self.run_in(folder, "status", "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(type(json.loads(out)), dict)
        self.assertIn('unused key "dependencies"', err)

    def test_it_is_said_once_by_test_too_and_not_with_quiet(self):
        write(self.work / "tiny/Rattle.json", json.dumps(
            {"name": "tiny", "version": "0.1.0", "crates": {"tiny": {"path": ".", "deps": []}}}))
        write(self.work / "tiny/src/lib.rt", "pub fn t() {}\n")
        folder = self.project(extra={"license": "MIT", "packages": {"tiny": {"version": "0.1.0", "path": "../tiny"}}})
        for argv, times in ((("test",), 1), (("test", "--doc"), 1), (("test", "-q"), 1), (("build",), 1), (("build", "-q"), 0),
                            (("check", "-q"), 0)):
            with self.subTest(argv):
                code, _, err = self.run_in(folder, *argv, "--compiler", str(self.compiler))
                self.assertEqual((code, err.count("unused key")), (0, times), err)

    def test_no_key_that_the_format_has_is_called_unused(self):
        folder = self.project()

        def change(data):
            data.update(rattle="0" * 40, packages={}, requires={}, features={})
            data["crates"]["hello"].update(
                axioms=[], const_eval=True, large=True, proof_megabytes=1, sliced=False, test_deps=[], threads=1,
                unproved=[], unproved_tests=[])

        self.manifest(folder, change)
        code, _, err = self.build(folder)
        self.assertEqual(code, 0, err)
        self.assertNotIn("unused key", err)

    def test_the_keys_are_those_that_bazel_reads(self):
        """crates.bzl reads the same manifest: what it takes is known here too."""
        source = (REPOSITORY / "rattle/bazel/crates.bzl").read_text(encoding="utf-8")
        table = source[source.index("_SETTINGS = {"):]
        settings = re.findall(r'^    "([a-z_]+)": "', table[:table.index("}")], re.M)
        self.assertGreater(len(settings), 5)
        self.assertLessEqual(set(settings) | {"path"}, set(cargo_rattle.CRATE_KEYS))
        self.assertLessEqual({"name", "version", "crates", "rattle", "packages", "requires"},
                             set(cargo_rattle.MANIFEST_KEYS))


class BrokenManifest(Base):
    """A comment or a comma too many in Rattle.json. `build` called the file "not readable", and `fmt` ended with
    Python's traceback."""

    COMMANDS = [["build"], ["run"], ["check"], ["test"], ["prove"], ["strength"], ["status"], ["contracts"], ["fmt"], ["lock"],
                ["tree"], ["metadata"], ["vendor"], ["pack"], ["publish", "--url", "https://github.com/a/b/releases/x.zip"],
                ["remove", "tiny"], ["add", "--path", "../tiny"]]

    def said(self, text, command):
        folder = self.work / "app"
        write(self.work / "tiny/Rattle.json", '{"name": "tiny", "version": "0.1.0", "crates": {"tiny": {"path": "."}}}')
        write(folder / "src/main.rt", "fn main() {}\n")
        write(folder / "Rattle.json", text)
        write(self.compiler / cargo_rattle.formatter_name(), "")  # `fmt` looks for it before it reads
        more = ["--compiler", str(self.compiler)] if command[0] in ("build", "run", "check", "test", "contracts", "fmt") else []
        code, _, err = self.run_in(folder, *command, *more)
        self.assertEqual(code, 1, err)
        self.assertNotIn("Traceback", err)
        return err

    TEXT = '{"name": "app", "version": "0.1.0",\n %s"crates": {"app": {"path": ".", "deps": [%s]}%s}}\n'

    def test_each_command_names_the_place_and_what_is_wrong_there(self):
        for command in self.COMMANDS:
            with self.subTest(command=command[0]):
                self.assertRegex(self.said(self.TEXT % ("// mine\n ", '"std"', ""), command),
                                 r"Rattle\.json is not valid JSON: [^\n]*line 2 column 2 \(char \d+\); JSON has no comments\n")

    def test_the_other_habits_of_a_person_who_writes_it(self):
        for text, words in ((self.TEXT % ("", "'std'", ""), "JSON puts a text in double quotes"),
                            (self.TEXT % ("", "std", ""), "JSON puts a text in double quotes"),
                            (self.TEXT % ("", '"std",', ""), "JSON has no comma after the last entry|Illegal trailing comma"),
                            (self.TEXT % ("", '"std"', ","), "JSON has no comma after the last entry|Illegal trailing comma"),
                            (self.TEXT % ("# mine\n", '"std"', ""), "JSON has no comments"),
                            (self.TEXT % ('"a": True, ', '"std"', ""), "JSON writes true$"),
                            (self.TEXT % ('"a": False, ', '"std"', ""), "JSON writes false$"),
                            (self.TEXT % ('"a": None, ', '"std"', ""), "JSON writes null$"),
                            (self.TEXT % ("", '"std" "core"', ""), "Expecting ',' delimiter: line 2 column \\d+")):
            with self.subTest(text=text):
                self.assertRegex(self.said(text, ["build"]), "(?m)is not valid JSON: [^\n]*(%s)" % words)

    def test_a_file_that_cannot_be_opened_is_not_called_bad_json(self):
        with mock.patch.object(cargo_rattle, "manifest_bytes", side_effect=PermissionError(13, "Permission denied")):
            for command in (["build"], ["lock"], ["fmt"]):
                with self.subTest(command=command[0]):
                    self.assertIn("Rattle.json is not readable: permission denied. Another program holds it", self.said("{}", command))


class NoNetwork(Base):
    """A command that has to read from the network and gets no answer asks whether there is one, and names the
    setting for a proxy. An answer that is an error, or a certificate that does not check, is something else."""

    URL = "https://github.com/someone/tiny/releases/download/v0.1.0/tiny-0.1.0.zip"
    NONE = (urllib.error.URLError(socket.gaierror(-3, "Temporary failure in name resolution")),
            urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")),
            urllib.error.URLError(OSError(errno.ENETUNREACH, "Network is unreachable")),
            TimeoutError("timed out"))
    proxies = {}

    def setUp(self):
        super().setUp()
        for name, value in (("getproxies", lambda: self.proxies), ("getproxies_environment", lambda: self.proxies),
                            ("proxy_bypass", lambda host: host == "localhost")):
            patch = mock.patch.object(urllib.request, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def said(self, error, *argv, folder=None):
        def ask(request, url):
            raise error

        with mock.patch.object(cargo_rattle, "_ask", ask):
            code, _, err = self.run_in(folder or self.work, *argv)
        self.assertEqual(code, 1, err)
        return err

    def commands(self):
        folder = self.project("net", extra={"packages": {
            "tiny": {"version": "0.1.0", "url": self.URL, "sha256": "a" * 64}}})
        build = ("build", "--compiler", str(self.compiler))
        return ((self.work, ("add", self.URL)), (folder, build), (folder, ("vendor",)),
                (self.work, ("search", "tiny", "--index", "https://example.org/index")),
                (self.work, ("toolchain", "install", "0.1.0")))

    def test_each_command_asks_once_whether_there_is_a_network(self):
        for folder, argv in self.commands():
            for error in self.NONE:
                with self.subTest(command=argv[0], error=str(error)):
                    err = self.said(error, *argv, folder=folder)
                    self.assertIn("could not be read: ", err)
                    self.assertEqual(err.count("Are you online? Behind a proxy, set `https_proxy`"), 1, err)

    def test_a_proxy_that_was_asked_is_named_and_never_its_password(self):
        """With `https_proxy` set, "Behind a proxy, set `https_proxy`" was the advice, also when the proxy had answered."""
        for proxy in ("http://me:secret@proxy.example:3128", "me:sec/ret@proxy.example:3128", "http://proxy.example:3128/"):
            self.proxies = {"https": proxy}
            for error, words in ((self.NONE[1], "Connection refused. Are you online? It was asked through"),
                                 (urllib.error.URLError(OSError("Tunnel connection failed: 407 Proxy Authentication Required")),
                                  "407 Proxy Authentication Required. This is the answer of")):
                with self.subTest(proxy=proxy, error=str(error)):
                    err = self.said(error, "add", self.URL)
                    self.assertIn(words + " the proxy proxy.example:3128 (`https_proxy`)\n", err)
                    self.assertNotIn("sec", err)
        with mock.patch.object(urllib.request, "getproxies_environment", dict):
            self.assertIn("(from the settings of this system)", self.said(self.NONE[1], "add", self.URL))
        err = self.said(self.NONE[1], "add", "https://localhost/tiny-0.1.0.zip")  # `no_proxy`
        self.assertIn("Are you online? Behind a proxy, set `https_proxy`", err)

    def test_a_proxy_that_is_no_address_is_told_without_its_password(self):
        """One slash too few, no host, or a space: Python quotes a part of the setting then, before it opens a connection."""
        for proxy in ("http:/me:secret@127.0.0.1:1", "http://me:secret", "me:secret", "http://me@host:secret", "http://a secret", "http://"):
            self.proxies = {"https": proxy}
            for argv in (("add", self.URL), ("toolchain", "install", "0.1.0")):
                with self.subTest(proxy=proxy, command=argv[0]):
                    code, _, err = self.run_in(self.work, *argv)
                    self.assertEqual((code, "secret" in err), (1, False), err)
                    self.assertIn("the setting for the proxy is no address. Write `https_proxy` as http://HOST:PORT", err)

    def test_an_address_that_cannot_be_asked_for_is_told_with_what_is_wrong_in_it(self):
        self.proxies = {"https": "http://127.0.0.1:1"}
        err = self.run_in(self.work, "add", "https://localhost:abc/tiny-0.1.0.zip")[2]
        self.assertIn("could not be read: nonnumeric port: 'abc'\n", err)

    def test_an_answer_that_never_comes_asks_too(self):
        """Behind a wall that drops everything, a name with several addresses takes longer than the limit for all of it."""
        over = threading.Event()
        self.addCleanup(over.set)
        opener = mock.Mock(open=lambda *a, **k: over.wait(20))
        with mock.patch.object(urllib.request, "build_opener", lambda *a: opener), \
                mock.patch.object(cargo_rattle, "_ANSWER_SECONDS", 0.05):
            code, _, err = self.run_in(self.work, "add", self.URL)
        self.assertEqual(code, 1)
        self.assertIn("gave no answer in 0 seconds. Are you online? Behind a proxy, set `https_proxy`\n", err)

    def test_an_answer_is_no_missing_network(self):
        untrusted = ssl.SSLCertVerificationError(1, "certificate verify failed")
        for error, says in ((urllib.error.HTTPError(self.URL, 404, "Not Found", {}, io.BytesIO()), "answered 404"),
                            (urllib.error.URLError(untrusted), "certificate verify failed")):
            for argv in (("add", self.URL), ("toolchain", "install", "0.1.0")):
                with self.subTest(command=argv[0], says=says):
                    err = self.said(error, *argv)
                    self.assertIn(says, err)
                    self.assertNotIn("online", err)


class WrongPath(Base):
    """A `path` that leads to nothing: the message names the folder that is not there, says where a `path`
    starts, and shows no error number."""

    def refused(self, change, *argv):
        folder = self.project("app") if not (self.work / "app").exists() else self.work / "app"
        manifest = {"name": "app", "version": "0.1.0", "crates": {"app": {"path": ".", "deps": ["std"]}}}
        change(manifest)
        write(folder / "Rattle.json", json.dumps(manifest))
        code, _, err = self.run_in(folder, *(argv or ("check", "--compiler", str(self.compiler))))
        self.assertEqual(code, 1, err)
        self.assertNotIn("Errno", err)
        return err

    def library(self, name, version="0.1.0"):
        write(self.work / name / "src/lib.rt", "pub fn a() {}\n")
        write(self.work / name / "Rattle.json", json.dumps(
            {"name": name, "version": version, "crates": {name: {"path": ".", "deps": ["std"]}}}))

    def test_a_crate_in_a_folder_that_is_not_there(self):
        for path in ("aap", "src/main.rt"):
            with self.subTest(path=path):
                err = self.refused(lambda m: m["crates"]["app"].update(path=path))
                self.assertIn('has the `path` "%s", but %s is no folder' % (path, (self.work / "app").resolve() / path), err)
                self.assertIn("starts at the folder of Rattle.json", err)
                self.assertIn("`src/`", err)

    def test_a_folder_without_a_crate_keeps_the_old_sentence(self):
        err = self.refused(lambda m: m["crates"]["app"].update(path="src"))
        self.assertIn("has no src/main.rt and no src/lib.rt in %s" % ((self.work / "app").resolve() / "src"), err)

    def test_a_crate_of_another_folder_is_sent_to_add(self):
        self.library("tiny")
        err = self.refused(lambda m: m["crates"].update(tiny={"path": "../tiny"}))
        self.assertIn("needs a `path` inside its package", err)
        self.assertIn("`cargo rattle add --path DIR`", err)

    def test_a_package_in_a_folder_that_is_not_there(self):
        err = self.refused(lambda m: m.update(packages={"tiny": {"version": "0.1.0", "path": "../tni"}}))
        self.assertIn('the package `tiny` has the `path` "../tni", but %s is no folder' % (self.work.resolve() / "tni"), err)
        self.assertIn("starts at the folder of ", err)

    def test_a_path_that_no_folder_can_have(self):
        """With a NUL in the text these ended in a traceback, and in a workspace the folder was "on another drive"."""
        for argv in (("check", "--compiler", str(self.compiler)), ("status",), ("vendor",)):
            with self.subTest(command=argv[0]):
                err = self.refused(lambda m: m.update(packages={"tiny": {"version": "0.1.0", "path": "../a\0b"}}), *argv)
                self.assertIn('the `path` of tiny in `packages` is "../a\\u0000b", and no folder can have that name: ', err)
        write(self.work / "Rattle.json", '{"workspace": {"members": ["app"]}}')
        self.assertIn("no folder can have that name", self.refused(
            lambda m: m.update(packages={"tiny": {"version": "0.1.0", "path": "../a\0b"}}), "lock"))

    @unittest.skipIf(os.name == "nt", "a link needs a right that an account may not have")
    def test_a_path_whose_links_lead_in_a_circle(self):
        """Python before 3.13 raises an error of its own for one, and all of these ended in a traceback."""
        folder = self.project("app", extra={"packages": {"tiny": {"version": "0.1.0", "path": "../circle"}}})
        os.symlink("circle", self.work / "circle")
        for argv, status in ((("check", "--compiler", str(self.compiler)), 1), (("status",), 1), (("vendor",), 0), (("lock",), 1),
                             (("tree",), 0), (("metadata",), 0)):
            with self.subTest(command=argv[0]):
                code, out, err = self.run_in(folder, *argv)
                self.assertEqual((code, "tiny" in out + err), (status, True), out + err)

    def test_a_package_in_a_folder_without_a_manifest(self):
        err = self.refused(lambda m: m.update(packages={"tiny": {"version": "0.1.0", "path": "src"}}))
        self.assertIn("has no Rattle.json", err)

    def test_a_package_of_another_version_is_named_with_the_one_that_is_there(self):
        self.library("tiny", "0.1.0")
        err = self.refused(lambda m: m.update(packages={"tiny": {"version": "0.2.0", "path": "../tiny"}}))
        self.assertIn("its manifest says tiny 0.1.0, but the entry names tiny 0.2.0", err)
        self.assertIn("`cargo rattle add --path FOLDER`", err)

    def test_add_of_a_folder_that_is_not_there(self):
        err = self.refused(lambda m: None, "add", "--path", "../nope")
        self.assertIn("%s is no folder" % (self.work.resolve() / "nope"), err)


class CompilerEnded(ProveBase):
    """A compiler that the system ends says nothing itself: on a processor without AVX2 it stops at its first such
    instruction. `could not compile` alone would leave a newcomer with no reason and nothing to do."""

    LACKS, HAS = ("error", "AVX2", "not found", "x"), ("ok", "AVX2", "supported", None)
    UNKNOWN = ("skip", "AVX2", "not Linux", None)
    RUN, PROVE_RUN = staticmethod(cargo_rattle.run_compiler), staticmethod(cargo_rattle._prove_exec)  # the real ones

    def ended(self, status, command="build", avx2=HAS, said="", package=None):
        """COMMAND, with a compiler that ends by STATUS on a system where the look for AVX2 gives AVX2."""
        folder = self.work / "hello"
        if not folder.exists():
            self.project()
        with mock.patch.object(cargo_rattle, "run_compiler", lambda *_: (status, "", said)), \
                mock.patch.object(cargo_rattle, "_prove_exec", lambda *_: (status, "", said)), \
                mock.patch.object(cargo_rattle, "_doctor_check_avx2", lambda: avx2):
            return self.run_in(folder, command, "--compiler", str(self.compiler))

    def test_no_avx2_is_named_with_what_to_do(self):
        for command in ("build", "run", "check", "test", "prove"):
            with self.subTest(command=command):
                code, _, err = self.ended(-4, command, avx2=self.LACKS)
                self.assertEqual(code, 102 if command == "prove" else 101, err)
                self.assertIn("(signal: 4, SIGILL)", err)
                self.assertIn("this processor has no AVX2, which the compiler and the programs that it makes need", err)
                self.assertIn("`cargo rattle doctor`", err)
                self.assertNotIn("a fault of the compiler", err)  # nobody is to report the lack of AVX2

    def test_the_reason_stands_above_could_not_compile(self):
        _, _, err = self.ended(-4, avx2=self.LACKS)
        self.assertLess(err.index("no AVX2"), err.index("error: could not compile `hello`"))

    def test_avx2_is_not_blamed_where_it_is_there(self):
        for command in ("build", "prove"):
            with self.subTest(command=command):
                _, _, err = self.ended(-4, command, avx2=self.HAS)
                self.assertIn("crashed (signal: 4, SIGILL)", err)
                self.assertIn("a fault of the compiler", err)
                self.assertNotIn("AVX2", err)

    def test_where_it_cannot_be_told_avx2_is_named_as_what_is_needed(self):
        _, _, err = self.ended(-4, avx2=self.UNKNOWN)
        self.assertIn("a fault of the compiler", err)
        self.assertIn("needs a processor with AVX2", err)
        self.assertNotIn("this processor has no AVX2", err)

    def test_a_compiler_that_was_killed_speaks_of_memory(self):
        for status in (-9, 137):
            with self.subTest(status=status):
                code, _, err = self.ended(status)
                self.assertEqual(code, 101)
                self.assertIn("lack of memory", err)

    @unittest.skipIf(os.name == "nt", "a POSIX limit")
    def test_a_compiler_that_was_killed_speaks_of_a_limit_on_time_where_there_is_one(self):
        """`ulimit -t 60` sets both limits, and the system kills a program at the hard one with SIGKILL."""
        import resource
        for hard, there in ((60, True), (resource.RLIM_INFINITY, False)):
            with self.subTest(hard=hard), mock.patch.object(resource, "getrlimit", return_value=(60, hard)):
                _, _, err = self.ended(-9)
                self.assertIn("lack of memory", err)
                self.assertEqual("`ulimit -t`: 60 seconds" in err, there, err)
                self.assertEqual("Raise the limit" in err, there, err)

    def test_any_other_crash_is_no_refusal_of_the_code(self):
        code, _, err = self.ended(-11)
        self.assertEqual(code, 101)
        self.assertIn("crashed (signal: 11, SIGSEGV)", err)
        self.assertIn("no refusal of your code", err)

    def test_a_compiler_that_somebody_stopped_has_no_fault(self):
        """A time limit, a logout, `kill`: nothing is to be reported, and the same command may well work again."""
        for status in (-15, 143, -1, 129, -2, 130, -3, 131, 0xC000013A):
            self.has_no_fault(status, " by a person or by the system", "Run the command again")

    def test_a_compiler_that_met_a_limit_of_the_shell_has_no_fault(self):
        """Another run would meet it again."""
        for status, limit in ((-24, "`ulimit -t`"), (152, "`ulimit -t`"), (-25, "`ulimit -f`"), (153, "`ulimit -f`")):
            self.has_no_fault(status, " by a limit of this shell or system on ", limit, "Raise it, then run the command again")

    def has_no_fault(self, status, by, *words):
        for command in ("build", "prove"):
            with self.subTest(status=status, command=command):
                code, _, err = self.ended(status, command)
                self.assertEqual(code, 102 if command == "prove" else 101, err)
                self.assertIn(" was ended (%s)%s" % (cargo_rattle.exit_text(status), by), err)
                for text in words + ("no refusal of your code. ",):
                    self.assertIn(text, err)
                self.assertNotIn("fault of the compiler", err)
                self.assertNotIn("eport it", err)

    def test_a_reader_of_json_gets_it_as_no_error_of_the_code_either(self):
        self.project()
        for command in ("check", "contracts"):
            with self.subTest(command), mock.patch.object(cargo_rattle, "run_compiler", lambda *_: (-15, "", "")):
                code, out, err = self.run_in(self.work / "hello", command, "--message-format", "json",
                                             "--compiler", str(self.compiler))
                lines = [json.loads(line) for line in out.splitlines()]
                self.assertEqual((code, [line["reason"] for line in lines], lines[-1]["errors"]),
                                 (101, [command + "-finished"], 0), out + err)
                self.assertIn("the compiler was ended (signal: 15, SIGTERM) by a person", lines[-1]["message"])

    def test_what_to_do_after_a_crash_does_not_run_into_the_verdict(self):
        """"Report it with the crate that does it, so nothing is proved" is no sentence."""
        for status, last in ((-11, "Report it with the crate that does it"), (-15, "Run the command again"),
                             (-9, "use a machine with more memory")):
            with self.subTest(status):
                _, _, err = self.ended(status, "prove")
                self.assertIn(last + ". Nothing is proved\n", err)

    def test_a_refusal_gets_no_such_line(self):
        _, _, err = self.ended(1, said="error: expected `u8`, found `&str`\n", avx2=self.LACKS)
        self.assertNotIn("AVX2", err)
        self.assertNotIn("crashed", err)

    def not_started(self, error, command="build"):
        """COMMAND, where the system refuses to start the compiler with ERROR."""
        folder = self.work / "hello"
        if not folder.exists():
            self.project()
        real = cargo_rattle.subprocess.Popen

        def popen(argv, *rest, **options):
            if str(argv[0]).startswith(str(self.compiler)):
                raise error
            return real(argv, *rest, **options)
        with mock.patch.object(cargo_rattle, "run_compiler", self.RUN), \
                mock.patch.object(cargo_rattle, "_prove_exec", self.PROVE_RUN), \
                mock.patch.object(cargo_rattle.subprocess, "Popen", popen):
            return self.run_in(folder, command, "--compiler", str(self.compiler))

    def test_a_package_for_another_processor_is_named_as_that(self):
        for command in ("build", "prove"):
            with self.subTest(command=command):
                code, _, err = self.not_started(OSError(errno.ENOEXEC, "Exec format error"), command)
                self.assertEqual(code, 1)
                self.assertIn("could not start the compiler", err)
                self.assertIn("a program for another processor or system than this one", err)
                self.assertIn("https://rattlefoundation.org/install/", err)
                self.assertNotIn("Errno", err)

    def test_a_compiler_that_may_not_run_gets_the_command_that_mends_it(self):
        code, _, err = self.not_started(PermissionError(errno.EACCES, "Permission denied"))
        self.assertEqual(code, 1)
        self.assertIn("chmod +x %s" % (self.compiler / cargo_rattle.compiler_names()[0]), err)
        self.assertIn("noexec", err)

    def test_an_editor_gets_the_reason_too(self):
        folder = self.project()
        with mock.patch.object(cargo_rattle, "run_compiler", lambda *_: (-4, "", "")), \
                mock.patch.object(cargo_rattle, "_doctor_check_avx2", lambda: self.LACKS):
            code, out, _ = self.run_in(folder, "check", "--compiler", str(self.compiler), "--message-format", "json")
        self.assertEqual(code, 101)
        self.assertIn("this processor has no AVX2", out)


class DoctorWithoutAKit(Base):
    """`doctor` said of a package without a proof kit that two things are wrong, with the same sentence twice, and
    sent its reader to run `prove` by hand "to read the whole message"."""

    def checked(self, kit):
        started = []

        def step(args, cwd, compiler):
            started.append(args[0])
            return 0, "", "42\n", 1.0
        with mock.patch.multiple(cargo_rattle, _doctor_step=step, IS_WINDOWS=False, _doctor_check_prove_kit=lambda *_: kit,
                                 _doctor_check_compiler_runs=lambda *_: ("ok", "Compiler runs", "exit 0", None),
                                 _doctor_check_stdlib=lambda *_: ("ok", "Standard library", "7 crates", None)), \
                mock.patch.dict(os.environ, RATTLE_COMPILER=str(self.compiler)):
            results = cargo_rattle._run_doctor_checks()
        return [r for r in results if r[1] in ("Proof kit", "Trial build", "Trial proof")], started

    def test_one_thing_that_is_wrong_is_said_once(self):
        kit = ("error", "Proof kit", "this compiler package has no proof kit", "use the Linux package")
        results, started = self.checked(kit)
        self.assertEqual(results, [kit, ("ok", "Trial build", "a new package built and ran", None),
                                   ("skip", "Trial proof", "no working proof kit (see Proof kit)", None)])
        self.assertEqual(started, ["new", "build", "run"])

    def test_with_a_kit_a_proof_is_tried(self):
        for status in ("ok", "warning"):
            results, started = self.checked((status, "Proof kit", "12 files", None))
            self.assertEqual(results[-1][:2], ("ok", "Trial proof"))
            self.assertEqual(started, ["new", "build", "run", "prove"])


class CompilerEndedInTry(test_try.Base):
    """`try` names a crash of the compiler too, and claims nothing of a file that it did not get through."""

    def test_a_crash_of_the_compiler_is_named_and_no_file_counts_as_one_that_builds(self):
        def crash(command, cwd, seconds=None):
            return self.fake(command, cwd, seconds) if command[1] in ("--print", "interface") else (-11, "", "")
        folder = self.project({"src/lib.rs": "mod parts;\n" + test_try.CLEAN, "src/parts.rs": "pub fn one() -> u32 { 1 }\n"})
        with mock.patch.object(cargo_rattle, "run_compiler", crash):
            code, data, err = self.try_(folder, json_out=True)
            text = " ".join(self.try_(folder)[1].split())
        self.assertEqual(code, 0, err)
        target = data["packages"][0]["targets"][0]
        self.assertEqual((target["status"], target["compiler_step"], target["rounds"]), ("did not end", "interface", 1))
        self.assertIn("the compiler crashed (signal: 11, SIGSEGV)", target["why"])
        self.assertEqual((target["files"], data["files"]), ({"read": 2, "unchanged": 0},) * 2)
        self.assertEqual((data["files_unchanged"], data["files_unknown"]), ([], ["src/lib.rs", "src/parts.rs"]))
        self.assertIn("`demo` (demo): the compiler crashed (signal: 11, SIGSEGV)", text)
        self.assertIn("Build as they are: none that is known, of 2. 2 were not decided.", text)


@unittest.skipUnless(os.name == "posix", "the stand-in for the compiler is a shell script")
class CompilerEndedInBench(unittest.TestCase):
    """`bench` and `fuzz run` start the compiler themselves, and name its crash as the other commands do."""

    setUp, benches, bench = test_bench.Running.setUp, test_bench.Running.benches, test_bench.Running.bench
    targets, fuzz = test_fuzz.Running.targets, test_fuzz.Running.fuzz

    def test_a_crash_of_the_compiler_is_named_and_is_no_refusal(self):
        self.benches(fib="fn main() {}\n")
        self.targets(magic="fn main() {}\n")
        for ends, crash in (("kill -SEGV $$", True), ("echo 'error: no such name'; exit 1", False)):
            (self.compiler / "rattle").write_text("#!/bin/sh\n%s\n" % ends)
            for name, run in (("benchmark", self.bench), ("fuzz target", lambda: self.fuzz("run", "magic", "--runs", "1"))):
                with self.subTest(name=name, crash=crash):
                    code, out, err = run()
                    self.assertEqual(code, 101, out + err)
                    self.assertEqual("the compiler crashed (signal: 11, SIGSEGV): " in out, crash, out)
                    self.assertEqual("the %s did not compile:\nerror: no such name" % name in out, not crash, out)

    def test_a_compiler_that_says_nothing_is_told_as_that(self):
        """`did not compile:` with nothing after it reads as if the reason were cut off."""
        self.benches(fib="fn main() {}\n")
        self.targets(magic="fn main() {}\n")
        (self.compiler / "rattle").write_text("#!/bin/sh\nexit 1\n")
        for name, run in (("benchmark", self.bench), ("fuzz target", lambda: self.fuzz("run", "magic", "--runs", "1"))):
            with self.subTest(name=name):
                code, out, err = run()
                self.assertEqual(code, 101, out + err)
                self.assertIn("the %s did not compile:\nthe compiler ended with status 1 and said nothing\n" % name, out)

    def test_a_compiler_that_does_not_start_is_named_as_that(self):
        """The first one is a file of the package that lost its mode, the second is damaged."""
        self.benches(fib="fn main() {}\n")
        self.targets(magic="fn main() {}\n")
        write(self.package / "src/lib.rt", "/// ```\n/// assert!(true);\n/// ```\npub fn f() {}\n")
        rattle = self.compiler / "rattle"
        for text, mode, words in (("#!/bin/sh\nexit 0\n", 0o644, "chmod +x %s" % rattle),
                                  ("\x7fELF nothing", 0o755, "for another processor or system than this one")):
            rattle.write_text(text)
            rattle.chmod(mode)
            for argv in (("bench",), ("fuzz", "run", "magic", "--runs", "1"), ("test", "--doc")):
                with self.subTest(argv, mode=oct(mode)), _cwd(self.package):
                    code, out, err = run_cargo_rattle(*argv, "--compiler", str(self.compiler))
                    self.assertEqual(code, 1, out + err)
                    self.assertIn("could not start the compiler", err)
                    self.assertIn(words, err)
                    self.assertNotIn("cannot write", err)


class AfterAdd(Base):
    """`add` writes the entry of a package. The code can use its crate only when the `deps` of a crate of yours
    name it too, which `cargo add` never asks for: so `add` says it, by whichever way the package came."""

    def setUp(self):
        super().setUp()
        self.program = self.project("app")
        self.low = self.work / "low"
        write(self.low / "Rattle.json", json.dumps({"name": "low", "version": "0.1.0",
                                                    "crates": {"low": {"path": ".", "deps": ["std"]}}}))
        write(self.low / "src/lib.rt", "pub fn f() {}\n")

    def deps(self):
        return json.loads((self.program / "Rattle.json").read_text())["crates"]["app"]["deps"]

    def archive(self):
        code, _, err = self.run_in(self.low, "pack")
        self.assertEqual(code, 0, err)
        return (self.low / "low-0.1.0.zip").as_uri()

    def index(self):
        index = FakeIndex(self.tmp / "an index")
        index.add("low", {"0.1.0": {"other": "0.1.0"}})
        index.add("other", {"0.1.0": {}})
        return str(index.folder)

    NAMED = "cargo rattle: named low in the `deps` of the crate app\n"

    def add(self, *argv, folder=None):
        code, out, err = self.run_in(folder or self.program, "add", *argv)
        self.assertEqual(code, 0, err)
        return out

    def test_each_way_to_add_names_the_crate_and_says_so(self):
        before = (self.program / "Rattle.json").read_bytes()
        for argv in (["--path", str(self.low)], [self.archive()], ["low", "--index", self.index()]):
            with self.subTest(argv=argv):
                (self.program / "Rattle.json").write_bytes(before)
                out = self.add(*argv)
                self.assertIn(self.NAMED, out)
                self.assertNotIn("to use it", out)
                self.assertIn("low", self.deps())

    def test_it_is_not_said_where_the_crate_is_named_already(self):
        manifest = json.loads((self.program / "Rattle.json").read_text())
        manifest["crates"]["app"]["deps"].append("low")
        write(self.program / "Rattle.json", json.dumps(manifest))
        self.assertNotIn("to use it", self.add("--path", str(self.low)))

    def test_nor_for_a_manifest_that_only_bazel_reads(self):
        """Without `crates` there is no `deps` here: a BUILD file names the crate."""
        bazel = self.work / "bazel"
        bazel.mkdir()
        self.assertNotIn("to use it", self.add("--path", str(self.low), folder=bazel))

    def test_where_add_cannot_tell_which_crate_it_says_so_once(self):
        manifest = json.loads((self.program / "Rattle.json").read_text())
        manifest["crates"] = {"one": manifest["crates"]["app"], "two": {"path": "two", "deps": ["std"]}}
        for argv in (["--path", str(self.low)], [self.archive()], ["low", "--index", self.index()]):
            with self.subTest(argv=argv):
                write(self.program / "Rattle.json", json.dumps(manifest))
                out = self.add(*argv)
                self.assertIn("cargo rattle: name low in the `deps` of each crate that uses it\n", out)
                self.assertNotIn("to use it", out)

    def test_a_package_of_several_crates_names_them_all(self):
        manifest = json.loads((self.low / "Rattle.json").read_text())
        manifest["crates"]["low_more"] = {"path": "more", "deps": []}
        write(self.low / "Rattle.json", json.dumps(manifest))
        write(self.low / "more/src/lib.rs", "pub fn f() {}\n")
        self.assertIn(self.NAMED, self.add("--path", str(self.low)))  # the one that has the package's name
        self.assertEqual(self.deps()[-1], "low")
        self.assertNotIn("low_more", self.deps())

    def test_a_package_from_the_index_names_the_crates_of_its_record(self):
        """None may have the name of the package: no crate `low` that nothing has is named."""
        index = FakeIndex(self.tmp / "an index")
        index.add("low", {"0.1.0": {}})
        file = index.folder / "packages/lo/low.json"
        file.write_text(file.read_text(encoding="utf-8").replace('"crates":["low"]', '"crates":["low_a","low_b"]'), encoding="utf-8", newline="\n")
        self.assertIn("cargo rattle: named low_a, low_b in the `deps` of the crate app\n",
                      self.add("low", "--index", str(index.folder)))
        self.assertEqual(self.deps()[-2:], ["low_a", "low_b"])
        self.assertNotIn("low", self.deps())

    def test_a_package_that_is_only_a_program_is_said_to_be_one(self):
        """What `cargo rattle new` makes. The line sent to a step that the next build refused."""
        (self.low / "src/lib.rt").rename(self.low / "src/main.rt")
        for argv in (["--path", str(self.low)], [self.archive()]):
            with self.subTest(argv=argv):
                deps = self.deps()
                out = self.add(*argv)
                self.assertEqual(self.deps(), deps)  # a build would refuse a program in `deps`
                self.assertNotIn("to use it", out)
                self.assertTrue(out.endswith("  no crate can use it yet: it is only a program, and what others use has to be in a "
                                             "library (src/lib.rt)\n"), out)

    def test_the_crate_can_be_used_when_deps_names_it_and_not_without(self):
        self.add("--path", str(self.low))
        manifest = json.loads((self.program / "Rattle.json").read_text())
        manifest["crates"]["app"]["deps"].remove("low")
        write(self.program / "Rattle.json", json.dumps(manifest))
        self.build(self.program)
        self.assertNotIn("low", [c.partition("=")[0] for call in self.fake.calls for c in call[0]])
        manifest = json.loads((self.program / "Rattle.json").read_text())
        manifest["crates"]["app"]["deps"].append("low")
        write(self.program / "Rattle.json", json.dumps(manifest))
        code, _, err = self.build(self.program)
        self.assertEqual(code, 0, err)
        self.assertIn("low", [c.partition("=")[0] for call in self.fake.calls for c in call[0]])

    def test_the_sha256_of_a_download_is_not_called_a_check_of_it(self):
        out = self.add(self.archive())
        self.assertIn("wrote the entry into Rattle.json; from now on each build checks the archive against this sha256\n", out)
        self.assertNotIn("believed", out)

    def test_a_requirement_names_the_index_that_you_named(self):
        write(self.low / "Rattle.json", json.dumps({"name": "low", "version": "0.1.0", "requires": {"other": "0.1.0"},
                                                    "crates": {"low": {"path": ".", "deps": ["std"]}}}))
        index = self.index()
        self.assertIn("it requires other, which `packages` lacks: `cargo rattle update --index '%s'` adds them from "
                      "the index\n" % index, self.add(self.archive(), "--index", index))


class PackagesOfOthers(Base):
    """What `add` takes, and what can be built today of a package that uses another one."""

    def test_add_names_its_three_ways(self):
        folder = self.project()
        for words in ((), ("file:///x.zip", "--path", "../tiny"), ("./tiny",)):
            with self.subTest(words):
                code, _, err = self.run_in(folder, "add", *words)
                self.assertEqual(code, 1)
                for way in ("https:// or file:///", "a package name from the index", "--path DIR for a folder"):
                    self.assertIn(way, err)

    def test_publish_takes_a_package_that_uses_another_one(self):
        """Bazel builds it too, so `publish` takes the `deps` that names a crate of a required package."""
        manifest = {"requires": {"tiny": "0.1.0"}, "crates": {"low": {"path": ".", "deps": ["tiny"]}}}
        cargo_rattle.refuse_unlisted_deps(manifest, frozenset())

    def test_a_missing_folder_is_not_called_the_index_of_this_project(self):
        with self.assertRaises(cargo_rattle.Refusal) as refused:
            cargo_rattle.IndexSource(str(self.work / "nowhere"))
        self.assertIn("an index is a folder with its files", refused.exception.detail)
        self.assertNotIn(cargo_rattle.INDEX_REPO, refused.exception.detail)


class DamagedLockFile(Base):
    """A lock file that somebody edited, or that a merge broke: the words say which file it is and how to mend it."""

    def test_a_requirement_that_is_no_text_is_a_damaged_file_and_no_python_error(self):
        write(self.work / "tiny/Rattle.json", json.dumps({"name": "tiny", "version": "0.1.0", "crates": {}}))
        folder = self.project(extra={"requires": {"tiny": "0.1.0", "far": "0.1.0"}, "packages": {
            "tiny": {"version": "0.1.0", "path": "../tiny"},
            "far": {"version": "0.1.0", "url": "https://example.org/far-0.1.0.zip", "sha256": "0" * 64}}})
        lock = {"format_version": 1, "requires": {"far": "0.1.0", "tiny": "0.1.0"}, "packages": [
            {"name": "far", "version": "0.1.0", "requires": {"tiny": "0.1.0"},
             "source": {"kind": "url", "url": "https://example.org/far-0.1.0.zip", "sha256": "0" * 64}},
            {"name": "tiny", "version": "0.1.0", "requires": {}, "source": {"kind": "path", "path": "../tiny"}}]}
        commands = (["lock", "--locked"], ["lock", "--offline"], ["metadata", "--locked"], ["tree", "--locked"],
                    ["build", "--locked", "--compiler", str(self.compiler)])
        write(folder / "Rattle.lock.json", json.dumps(lock))
        self.assertEqual(self.run_in(folder, *commands[2])[0], 0, "the file is right as long as nobody edits it")
        for requires in ({"tiny": 1}, {"tiny": None}, ["tiny"]):
            lock["packages"][0]["requires"] = requires
            for argv in commands:
                with self.subTest(requires=requires, argv=argv[:2]):
                    write(folder / "Rattle.lock.json", json.dumps(lock))
                    code, _, err = self.run_in(folder, *argv)
                    self.assertEqual(code, 1, err)
                    self.assertIn("Rattle.lock.json is not a lock file that this command wrote; run `cargo rattle lock` to write it again",
                                  " ".join(err.split()))


class RequirementOfCargo(Base):
    """`requires` takes a version. Cargo's `^0.1.0` or `0.1` was said to be "required", and `packages` to list 0.1.0,
    which reads as met."""

    def refused(self, want, command, *argv, version="0.1.0"):
        folder = self.work / "app"
        write(self.work / "tiny/Rattle.json", json.dumps({"name": "tiny", "version": version, "crates": {}}))
        write(folder / "Rattle.json", json.dumps({"name": "app", "version": "0.1.0", "crates": {}, "requires": {"tiny": want},
                                                  "packages": {"tiny": {"version": version, "path": "../tiny"}}}))
        code, _, err = self.run_in(folder, command, *argv)
        self.assertEqual(code, 1, err)
        self.assertFalse((folder / "Rattle.lock.json").exists())
        return err

    def test_the_form_of_a_requirement_is_said(self):
        index = FakeIndex(self.tmp / "an index")
        for want in ("^0.1.0", "0.1", "~0.1.0", ">=0.1.0", "*", "", {"version": "=0.1.0"}):
            for argv in (("lock",), ("update", "--index", str(index.folder))):
                with self.subTest(want=want, command=argv[0]):
                    err = self.refused(want, *argv)
                    self.assertIn("the program requires tiny %s" % (want if type(want) is str else want["version"]), err)
                    self.assertIn("; `requires` takes the least version that will do, as three numbers such as 0.1.0", err)

    def test_a_version_that_is_too_new_or_of_another_line_is_said_as_before(self):
        for want, version in (("0.1.1", "0.1.0"), ("0.1.0", "0.2.0"), ("1.0.0", "2.0.0")):
            with self.subTest(want=want, version=version):
                err = self.refused(want, "lock", version=version)
                self.assertIn("the program requires tiny %s, and `packages` lists %s\n" % (want, version), err)


class CrateNotInDeps(Base):
    """The compiler knows only the crates that `deps` names. For one that the project has and `deps` lacks, two
    words of the compiler ("not in scope") are no help to somebody who has just run `add`."""

    def said(self, folder, name, command="build", source=None):
        shown = "" if source is None else "  |\n2 | %s\n  |     ^^^^\n" % source
        text = "error: nothing named `%s` is in scope\n --> src/main.rt:2:5\n%s\nfound 1 error\n" % (name, shown)
        with mock.patch.object(cargo_rattle, "run_compiler", lambda cmd, *a: (1, "", text)):
            code, _, err = self.run_in(folder, command, "--compiler", str(self.compiler))
        self.assertEqual(code, 101, err)
        return err

    def program(self, *deps, **more):
        folder = self.project("app")
        manifest = json.loads((folder / "Rattle.json").read_text())
        manifest["crates"]["app"]["deps"] = ["std", *deps]
        write(folder / "Rattle.json", json.dumps({**manifest, **more}))
        return folder

    def test_a_crate_of_an_added_package(self):
        write(self.work / "low/Rattle.json", json.dumps({"name": "low", "version": "0.1.0", "crates": {"low": {"path": "."}}}))
        write(self.work / "low/src/lib.rt", "pub fn f() {}\n")
        folder = self.program(packages={"low": {"version": "0.1.0", "path": "../low"}})
        for command in ("build", "check", "run"):
            err = self.said(folder, "low", command)
            self.assertIn("help: `low` is a crate of the package `low`: name it in the `deps` of `app` in Rattle.json\n", err)
            self.assertGreater(err.index("help: `low`"), err.index("could not compile `app`"))

    def test_another_crate_of_this_package_and_one_of_the_standard_library(self):
        folder = self.program()
        manifest = json.loads((folder / "Rattle.json").read_text())
        manifest["crates"]["app_a"] = {"path": "a", "deps": []}
        write(folder / "Rattle.json", json.dumps(manifest))
        write(folder / "a/src/lib.rt", "pub fn f() {}\n")
        self.assertIn("help: `app_a` is a crate of this package: name it in the `deps` of `app` in Rattle.json\n",
                      self.said(folder, "app_a"))
        self.assertIn("help: `alloc` is a crate of the standard library: name it in the `deps` of `app` in Rattle.json\n",
                      self.said(folder, "alloc"))

    def test_a_crate_that_only_test_deps_names(self):
        folder = self.program()
        manifest = json.loads((folder / "Rattle.json").read_text())
        manifest["crates"]["app"]["test_deps"] = ["app_a"]
        manifest["crates"]["app_a"] = {"path": "a", "deps": []}
        write(folder / "Rattle.json", json.dumps(manifest))
        write(folder / "a/src/lib.rt", "pub fn f() {}\n")
        self.assertIn("help: `app_a` is in the `test_deps` of `app`, which only its tests see: if other code needs it, "
                      "name it in the `deps` too, in Rattle.json\n", self.said(folder, "app_a"))

    def test_any_other_name_gets_no_such_line(self):
        folder = self.program()
        for name in ("low", "app", "std", "x"):  # not there, the crate itself, one that it sees already, a variable
            self.assertNotIn("in the `deps` of", self.said(folder, name), name)

    def test_a_variable_that_is_not_there_is_no_crate(self):
        """The compiler shows the line. `heap`, `os`, `access` and others are crates of the standard library too."""
        folder = self.program()
        for source, helps in (("    println!(\"{}\", heap);", False), ("    let x = heap + 1;", False), ("    heap::f();", True),
                              ("use heap::f;", True), ("pub use heap;", True), ("use {std::vec, heap};", True)):
            with self.subTest(source=source):
                self.assertEqual("in the `deps` of" in self.said(folder, "heap", source=source), helps)

    def test_a_program_and_a_crate_that_needs_this_one_are_not_named_for_the_deps(self):
        """Each was a step that the next build refused: "which is a program", "need each other in a circle"."""
        folder = self.program("above")
        manifest = json.loads((folder / "Rattle.json").read_text())
        manifest["crates"].update({"tool": {"path": "tool", "deps": []}, "below": {"path": "below", "deps": []},
                                   "above": {"path": "above", "deps": ["below"]}})
        write(folder / "Rattle.json", json.dumps(manifest))
        write(folder / "tool/src/main.rt", "fn main() {}\n")
        write(folder / "above/src/lib.rt", "pub fn f() {}\n")
        write(folder / "below/src/lib.rt", "pub fn f() {}\n")
        err = self.said(folder, "tool")
        self.assertNotIn("in the `deps` of", err)
        self.assertIn("help: `tool` is a program, and what other crates use has to be in a library: put it into src/lib.rt of "
                      "`tool`\n", err)

        def compiler(command, *rest):
            if command[1] == "interface" and command[-1].startswith("below/"):
                return 1, "", "error: nothing named `above` is in scope\n"
            return self.fake(command, *rest)
        with mock.patch.object(cargo_rattle, "run_compiler", compiler):
            err = self.build(folder)[2]
        self.assertIn("could not compile `below`", err)
        self.assertNotIn("in the `deps` of", err)

    def test_a_file_of_tests_sends_to_a_crate_that_the_manifest_has(self):
        folder = self.program()
        (folder / "src/main.rt").rename(folder / "src/lib.rt")
        write(folder / "tests/basic.rt", "#[test]\nfn it() { heap::f(); }\n")

        def compiler(command, *rest):
            if command[-1].endswith("basic.rt"):
                return 1, "", "error: nothing named `heap` is in scope\n"
            return self.fake(command, *rest)
        with mock.patch.object(cargo_rattle, "run_compiler", compiler):
            code, _, err = self.run_in(folder, "test", "--compiler", str(self.compiler))
        self.assertEqual(code, 101, err)
        self.assertIn("could not compile `basic`", err)
        self.assertIn("help: `heap` is a crate of the standard library: name it in the `deps` of `app` in Rattle.json\n", err)

    def test_the_program_beside_a_library_is_named_as_the_manifest_does(self):
        folder = self.program()
        write(folder / "src/lib.rt", "pub fn f() {}\n")

        def compiler(command, *rest):
            if command[1] == "build":  # the program; the library compiles
                return 1, "", "error: nothing named `alloc` is in scope\n"
            return self.fake(command, *rest)
        with mock.patch.object(cargo_rattle, "run_compiler", compiler):
            code, _, err = self.build(folder)
        self.assertEqual(code, 101, err)
        self.assertIn("could not compile `app_main`", err)
        self.assertIn("name it in the `deps` of `app` in Rattle.json", err)


class OlderEdition(Base):
    """The compiler's note on a `.rs` file names an option of `rattle build`, which `cargo rattle` does not have."""

    SAYS = ("note: `hello` gets the rules of Rust 2024; if it was written for an older edition, name that with "
            "`--edition hello/2021`, or its locks may be released at another time\n"
            "note: this build checks no proof, so no theorem covers it\n")

    def test_the_note_names_no_option_that_is_not_there(self):
        source = (REPOSITORY / "rattle/compiler/cli/rattle/src/build.rt").read_text(encoding="utf-8")
        self.assertIn(self.SAYS.splitlines()[0][6:].replace("hello", "{name}"), source)  # what the compiler says today
        folder = self.project()
        with mock.patch.object(cargo_rattle, "run_compiler", lambda *a: (self.fake(*a)[0], "", self.SAYS)):
            code, _, err = self.build(folder)
        self.assertEqual(code, 0, err)
        self.assertIn("note: `hello` gets the rules of Rust 2024; if it was written for an older edition, its locks may be "
                      "released at another time (`cargo rattle` can't name the edition yet)\n", err)
        self.assertNotIn("--edition", err)


class EditionOnce(Base):
    """A build of several `.rs` crates says the compiler's note once, not once for each."""

    def test_the_note_is_not_said_once_for_every_crate(self):
        folder = self.project()
        many = OlderEdition.SAYS * 5
        with mock.patch.object(cargo_rattle, "run_compiler", lambda *a: (self.fake(*a)[0], "", many)):
            code, _, err = self.build(folder)
        self.assertEqual(code, 0, err)
        self.assertEqual(err.count("gets the rules of Rust 2024"), 1, err)
        self.assertEqual(err.count("the same holds for the other crates"), 1, err)


class Unchecked(Base):
    """`--unchecked` leaves more out than the checks, and less than the compiler's own note says: `panic!` prints
    nothing, a sum that does not fit need not wrap, and a file in the Rust dialect keeps everything."""

    COMPILER = ("note: `--unchecked` leaves out the checks of each index, sum, division and shift, so an overflow wraps "
                "and an index past the end reads other memory")

    def said(self, folder, *more):
        self.fake.say_err = self.COMPILER + "\nnote: the compiler said something else\n"
        code, _, err = self.build(folder, *more)
        self.assertEqual(code, 0, err)
        return err

    def test_the_note_says_what_is_left_out_and_for_which_code(self):
        err = self.said(self.project(), "--unchecked")
        note = next(line for line in err.splitlines() if line.startswith("note: `--unchecked`"))
        self.assertIn("a wrong number", note)
        self.assertNotIn("wraps", err)
        self.assertIn("`panic!` and `assert!` print no message", note)
        self.assertIn("Rust dialect keeps its checks", note)
        self.assertIn("the compiler said something else", err)

    def test_a_package_in_the_rust_dialect_is_told_that_it_keeps_them(self):
        folder = self.project()
        write(folder / "src/main.rt", "#![dialect(Rust)]\nfn main() {}\n")
        self.assertIn(cargo_rattle.UNCHECKED_NOTE, self.said(folder, "--unchecked"))
        self.assertNotIn("--unchecked", self.said(folder, "--release"))

    def test_quiet_leaves_the_note_out(self):
        self.assertNotIn("--unchecked", self.said(self.project(), "--unchecked", "-q"))

    def test_the_library_is_not_called_unchecked(self):
        """`[200u8, 100].iter().sum()` panics in every build: the library checks much by itself."""
        self.assertIn("No check is added to the standard library's own code", cargo_rattle.PLAIN_DIALECT_NOTE)
        self.assertNotIn("never checked", SCRIPT.read_text(encoding="utf-8"))

    def test_a_test_that_expects_a_message_names_the_option_that_leaves_it_out(self):
        passed, note = cargo_rattle.test_outcome(132, "panics", b"boom", "", checks=False)
        self.assertEqual((passed, "`--unchecked`" in note), (False, True), note)

    def test_the_help_of_each_command_says_the_same(self):
        for command in ("build", "run", "test"):
            with self.subTest(command):
                code, out, err = self.run_in(self.work, command, "--help")
                text = " ".join(out.split())
                self.assertEqual(code, 0, err)
                self.assertIn("in plain Rattle, leave out the run-time checks of index, sum, division and shift", text)
                self.assertIn("a file in the Rust dialect keeps its checks", text)


class ATestThatEndsItsProgram(unittest.TestCase):
    """`std::process::exit` in a test, or in what it calls, is told with its status, whatever that is. Python has a
    signal as a number below zero and Windows an exception as one from 0x80000000 on, so 200 is no crash."""

    def test_an_exit_with_a_high_status_is_no_crash(self):
        for status in (0, 1, 127, 128, 139, 200, 255):
            with self.subTest(status):
                self.assertEqual(cargo_rattle.test_outcome(status, "returns", b"", ""),
                                 (False, "note: the program ended with status %d before the test returned" % status))

    def test_a_signal_and_an_exception_are_one(self):
        for status in (-6, -9, -11, 0x80000003, 0xC0000005, 0xC00000FD):
            with self.subTest(status):
                passed, note = cargo_rattle.test_outcome(status, "returns", b"", "")
                self.assertEqual((passed, "note: the test crashed (" in note), (False, True), note)


class WhatProves(Base):
    """Only `cargo rattle prove` (and Bazel) proves. No other command, file or help may read as if it did."""

    def test_the_first_file_names_the_command_that_proves(self):
        for name, more, root in (("hello", (), "main.rt"), ("tiny", ("--lib",), "lib.rt")):
            with self.subTest(root):
                self.assertEqual(self.run_in(self.work, "new", name, *more)[0], 0)
                first = (self.work / name / "src" / root).read_text(encoding="utf-8").splitlines()[:2]
                self.assertIn("`cargo rattle prove` proves it", first[0])
                self.assertIn("`cargo rattle build` proves nothing", first[1])
                self.assertLessEqual(max(map(len, first)), 100)

    def test_the_mark_of_rattle_toml_is_called_a_statement(self):
        """Anybody can write `proved = true` there."""
        write(self.work / "rattle.toml", '[package]\nname = "x"\nversion = "0.1.0"\nproved = true\n')
        code, out, err = self.run_in(self.work, "proof-status")
        self.assertEqual((code, out.split()[0]), (0, "x"))
        self.assertIn("nothing was checked", err)
        self.assertNotIn("`cargo rattle status`", err)  # it refuses a folder with no Rattle.json
        folder = self.project()
        write(folder / "rattle.toml", (self.work / "rattle.toml").read_text(encoding="utf-8"))
        self.assertIn("nothing was checked: `cargo rattle status`", self.run_in(folder, "proof-status")[2])
        code, out, err = self.run_in(self.work, "proof-status", "--json")
        self.assertEqual((code, json.loads(out)[0]["proved"], err), (0, True, ""))

    def test_no_help_says_that_the_package_has_no_proofs_or_that_a_mark_is_one(self):
        code, out, err = self.run_in(self.work, "build", "--help")
        self.assertIn("Nothing is proved, and the build says so: `prove` proves.", " ".join(out.split()))
        code, out, err = self.run_in(self.work, "--help")
        said = " ".join(out.split())
        self.assertIn("print the `proved` mark that rattle.toml declares; it checks nothing (`status` does)", said)
        self.assertNotIn("what proved what", said)


class Help(Base):
    """The help of a command offers what the command reads, and calls each thing by the word that its output uses."""

    def of(self, command):
        with mock.patch.dict(os.environ, COLUMNS="999"):  # a narrow window breaks `no-contract` in two
            code, out, err = self.run_in(self.work, command, "--help")
        self.assertEqual(code, 0, err)
        return " ".join(out.split())

    def test_an_option_that_is_refused_or_changes_nothing_is_not_offered(self):
        for command in ("prove", "strength", "contracts"):
            self.assertNotRegex(self.of(command), "--release|--unchecked|-O3")
            self.assertIn("-q, --quiet leave out the lines on the progress", self.of(command))
        self.assertNotIn("-r, --release", self.of("check"))  # it optimizes nothing, and --unchecked takes checks out there
        self.assertRegex(self.of("watch"), "--release.*--unchecked")  # with --run and --test it builds
        self.assertNotIn("--lib", self.of("run"))
        self.assertIn("--lib", self.of("build"))
        folder = self.project()
        self.assertEqual(self.run_in(folder, "check", "--release", "--compiler", str(self.compiler))[0], 0)  # taken still
        for words, says in ((("prove", "--release"), "makes no difference to a proof"), (("run", "--lib"), "no program to run")):
            code, _, err = self.run_in(folder, *words, "--compiler", str(self.compiler))
            self.assertEqual((code, says in err), (1, True), err)

    def test_the_choice_of_a_compiler_names_the_command_that_takes_no_option_for_it(self):
        self.assertNotIn("--compiler", self.of("doctor"))
        self.assertIn("takes --compiler (`doctor` does not), else +NAME", self.of("toolchain"))
        said = " ".join((REPOSITORY / "stack/cargo-rattle/README.md").read_text(encoding="utf-8").split())
        self.assertIn("`doctor` takes no `--compiler`", said)

    def test_status_explains_each_word_that_it_prints(self):
        report = cargo_rattle.status_report(cargo_rattle.load_project(argparse.Namespace(
            manifest_path=str(self.project() / "Rattle.json"))), self.work / "target")
        for word in set(report["summary"]) - {"tests"}:
            self.assertRegex(self.of("status"), r"\(%s\)" % word)

    def test_prove_and_doctor_say_when_the_kit_is_read_whole(self):
        self.assertIn("later runs compare their sizes and times (--check-kit reads them all again)", self.of("prove"))
        self.assertIn("do not read the files of the proof kit again", self.of("doctor"))
        for word in ("free memory", "C compiler"):  # as the lines of `doctor` call them
            self.assertIn(word, self.of("doctor"))

    def test_the_pages_name_each_command(self):
        """The list at the top of README.md and the table of GUIDE.md are complete, and the help says the first steps."""
        said = self.run_in(self.work, "--help")[1]
        commands = re.search(r"\{([a-z,-]+)\}", said).group(1).split(",")
        self.assertGreater(len(commands), 30)
        folder = Path(cargo_rattle.__file__).parent
        top = (folder / "README.md").read_text(encoding="utf-8").split("\n## ")[0]
        table = (folder / "GUIDE.md").read_text(encoding="utf-8").split("\n## What exists today\n")[1].split("\n## ")[0]
        listed = set(re.findall(r"^\$ cargo rattle ([a-z-]+)", top, re.M)) | set(re.findall(r"`([a-z-]+)`", top))
        self.assertEqual([c for c in commands if c not in listed], [])
        self.assertEqual([c for c in commands if not re.search(r"`%s[ `]" % c, table)], [])
        for step in ("new hello", "run", "prove", "doctor"):
            self.assertRegex(said.split("first steps:")[1], "cargo rattle %s  " % step)

    def test_no_text_shows_a_doubled_percent_sign(self):
        for command in ("bench", "test", "prove", "install"):
            self.assertNotIn("%%", self.of(command))

    def test_an_option_that_only_a_bazel_module_reads_says_so(self):
        said = self.of("test")
        self.assertEqual(self.run_in(self.project(), "test", "--workspace")[0], 1)
        for words in ("in a workspace, all of its members", "in a workspace, this member", "with --workspace, leave"):
            self.assertIn("Bazel module: " + words, said)


class NameHint(Base):
    def test_a_name_with_other_letters_gets_one_that_keeps_them(self):
        for given, hint in (("mein Pr\u00fcfstand", "mein-prufstand"), ("Caf\u00e9", "cafe"),
                            ("gro\u00dfe-zahl", "grosse-zahl"), ("\u00c5ngstr\u00f6m", "angstrom")):
            with self.subTest(given=given):
                code, _, err = self.run_in(self.work, "new", given)
                self.assertEqual(code, 1)
                self.assertIn("try `%s`" % hint, err)
                self.assertFalse((self.work / given).exists())

    def test_the_hint_is_a_name_that_new_takes(self):
        code, _, err = self.run_in(self.work, "new", "mein Pr\u00fcfstand", "--name", "mein-prufstand")
        self.assertEqual(code, 0, err)

    def test_the_help_of_new_names_the_letters_that_it_takes_and_the_files_that_it_writes(self):
        for name in ("my-app", "my_app2"):
            self.assertEqual(self.run_in(self.work, "new", name)[0], 0, name)
        said = " ".join(self.run_in(self.work, "new", "--help")[1].split())
        self.assertIn("lowercase letters, digits, - and _, starting with a letter", said)
        for file in ("Rattle.json", "src/main.rt", "proofs/Lib.antt", ".gitignore"):
            self.assertTrue((self.work / "my-app" / file).is_file())
            self.assertIn(file, said)

    def test_a_name_with_nothing_left_has_no_hint(self):
        code, _, err = self.run_in(self.work, "new", "\u65e5\u672c")
        self.assertEqual(code, 1)
        self.assertNotIn("try `", err)


class NewInAPackage(Base):
    def test_a_folder_that_is_a_package_says_so_and_does_not_send_to_init(self):
        self.run_in(self.work, "new", "hello")
        code, _, err = self.run_in(self.work, "new", "hello")
        self.assertEqual(code, 1)
        self.assertIn("`hello` is a package already (it has a Rattle.json)", err)
        self.assertNotIn("cargo rattle init", err)
        self.assertIn("another name", err)

    def test_the_folder_you_are_in_is_that_package_too(self):
        self.run_in(self.work, "new", "hello")
        code, _, err = self.run_in(self.work / "hello", "new", ".")
        self.assertEqual(code, 1)
        self.assertIn("is a package already", err)
        self.assertNotIn("cargo rattle init", err)

    def test_a_folder_without_a_package_still_gets_init(self):
        (self.work / "plain").mkdir()
        code, _, err = self.run_in(self.work, "new", "plain")
        self.assertEqual(code, 1)
        self.assertIn("use `cargo rattle init` to make a package in it", err)

    def test_a_file_of_that_name_is_called_a_file(self):
        write(self.work / "thing", "x")
        code, _, err = self.run_in(self.work, "new", "thing")
        self.assertEqual(code, 1)
        self.assertIn("is a file", err)
        self.assertNotIn("cargo rattle init", err)


class NoCommand(Base):
    """`cargo rattle` alone, which is what somebody types first, ended in "the following arguments are required: cmd"."""

    def test_the_help_is_printed(self):
        for words, lines in (((), ("first steps:", "  cargo rattle new hello ", "    doctor ")),
                             (("toolchain",), ("    install ", "    default ")), (("fuzz",), ("    list ", "    tmin "))):
            with self.subTest(words):
                code, out, err = self.run_in(self.work, *words)
                self.assertEqual((code, out), (2, ""))
                self.assertNotIn("required", err)
                for line in lines:
                    self.assertIn("\n" + line, err)

    def test_a_command_that_lacks_a_name_still_says_which(self):
        for command, name in (("remove", "NAME"), ("new", "path"), ("yank", "name, version")):
            code, _, err = self.run_in(self.work, command)
            self.assertEqual(code, 2)
            self.assertIn("the following arguments are required: %s\n" % name, err)


class UnknownCommand(Base):
    def test_the_nearest_command_is_named_before_the_list(self):
        for given, near in (("prov", "prove"), ("biuld", "build"), ("statsu", "status"), ("ruin", "run")):
            with self.subTest(given=given):
                code, _, err = self.run_in(self.work, given)
                self.assertEqual(code, 2)
                first = err.index("did you mean `%s`?" % near)
                self.assertEqual(err.count("did you mean"), 1)
                self.assertNotIn("maybe you meant", err)
                self.assertLess(first, err.index("usage:"))
                self.assertLess(first, err.index("choose from"))
                self.assertIn("`%s`" % given, err.splitlines()[0])

    def test_what_somebody_types_who_knows_cargo_leads_somewhere(self):
        """`doc` was answered with `doctor`, `fetch` with `watch`, and `clippy` with a list only. `help`, `b`, `c`, `d`, `r`,
        `t` and `rm` are no unknown words: they do what they do in Cargo (test_cargo_habits.py)."""
        for given, words in (("version", "`cargo rattle --version`"), ("verify", "did you mean `prove`?"),
                             ("clippy", "`cargo rattle check`"), ("lint", "`cargo rattle check`"),
                             ("docs", "`cargo rattle doc`"), ("rustdoc", "`cargo rattle doc`"),
                             ("fetch", "`cargo rattle vendor`")):
            with self.subTest(given=given):
                code, _, err = self.run_in(self.work, given)
                first = err.splitlines()[0]
                self.assertEqual((code, first.partition("; ")[0]), (2, "cargo rattle: no command `%s`" % given))
                self.assertIn(words, first)
                for named in re.findall(r"(?:`cargo rattle |you mean `)([a-z]+)", first):  # and what it names is there
                    self.assertRegex(err, "[{,]%s[,}]" % named)

    def test_a_word_that_is_near_nothing_names_nothing(self):
        code, _, err = self.run_in(self.work, "zzzzzz")
        self.assertEqual(code, 2)
        self.assertNotIn("did you mean", err)
        self.assertIn("invalid choice", err)

    def test_a_command_that_exists_is_not_touched(self):
        code, out, err = self.run_in(self.work, "--version")
        self.assertEqual(code, 0)
        self.assertNotIn("did you mean", err)


class WholeOptions(Base):
    """`--target TRIPLE`, which Cargo has, was taken for `--target-dir`: a build "for Windows" ended with status 0 and a
    program for Linux, in a folder of that name. And Cargo's old `--all` turned on every feature."""

    def said(self, *argv):
        code, out, err = self.run_in(self.folder, *argv)
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual([p.name for p in self.folder.iterdir() if p.name not in self.before], [])
        self.assertLess(err.index("no option"), err.index("usage:"))
        return err

    def setUp(self):
        super().setUp()
        self.folder = self.project("app")
        self.before = [p.name for p in self.folder.iterdir()]

    def test_target_is_not_the_folder_of_the_output(self):
        for command in ("build", "run", "check", "bench", "prove", "clean"):  # (`test` has one: a target of Bazel)
            for words in (["--target", "x86_64-pc-windows-msvc"], ["--target=x86_64-pc-windows-msvc"]):
                with self.subTest(command=command, words=words):
                    self.assertIn("no option `--target`: a program is built for the system that builds it", self.said(command, *words))
        self.assertEqual(self.fake.calls, [])

    def test_jobs_takes_no_negative_number(self):
        """Cargo's `--jobs -1` leaves one processor free. Here the compiler refused it: "could not compile `app`", 101."""
        for command in ("build", "run", "check", "watch", "test", "prove", "strength", "contracts"):
            for given in ("-1", "half"):
                with self.subTest(command=command, given=given):
                    code, _, err = self.run_in(self.folder, command, "--jobs", given)
                    self.assertEqual(code, 2, err)
                    self.assertIn('argument -j/--jobs: "%s" is no number of threads, such as 4\n' % given, err)
        self.assertEqual(self.fake.calls, [])

    def test_the_start_of_a_name_is_no_option_and_names_those_that_begin_so(self):
        for words, near in ((["build", "--all"], "`--all-features`"), (["build", "--rel"], "`--release`"),
                            (["build", "--relase"], "`--release`"), (["prove", "--fil"], "`--fill` or `--fill-seconds`"),
                            (["toolchain", "install", "a", "a.zip", "--sha", "00"], "`--sha256`")):
            with self.subTest(words=words):
                self.assertIn("did you mean %s?\n" % near, self.said(*words))

    def test_an_option_that_the_command_has_is_told_its_place(self):
        """The line said "no option `--offline`; did you mean `--offline`?"."""
        for words, right in ((["--release", "run"], "run --release"),
                             (["build", "--", "--release"], "build --release"),
                             (["build", "--", "--target-dir=x"], "build --target-dir=x"),
                             (["toolchain", "--offline", "update"], "toolchain update --offline")):
            with self.subTest(words=words):
                code, _, err = self.run_in(self.folder, *words)
                self.assertEqual((code, "no option" in err), (2, False), err)
                self.assertIn("cargo rattle: `%s` goes right after the command: cargo rattle %s\n"
                              % (right.split()[-1].partition("=")[0], right), err)

    def test_a_whole_name_works_and_a_word_near_nothing_gets_no_hint(self):
        self.assertEqual(self.build(self.folder, "--target-dir", "elsewhere", "--features=")[0], 0)
        for words in (["build", "--zzzz"], ["tree", "--al"], ["build", "--"]):
            code, _, err = self.run_in(self.folder, *words)
            self.assertEqual(code, 2)
            self.assertNotIn("no option", err)
            self.assertIn("unrecognized arguments: %s\n" % words[1], err)


class ProgramArguments(Base):
    """`cargo run a b` gives `a b` to the program; here they need a `--` before them."""

    def said(self, *argv):
        code, _, err = self.run_in(self.work, *argv)
        self.assertEqual(code, 2, err)
        return err

    def test_run_says_where_the_arguments_of_the_program_go(self):
        err = self.said("run", "--release", "a", "it's b")
        words = ' -- a "it\'s b"\n' if cargo_rattle.IS_WINDOWS else " -- a 'it'\\''s b'\n"
        self.assertIn("arguments for the program go after `--`: cargo rattle run --release" + words, err)
        self.assertLess(err.index("go after `--`"), err.index("usage:"))
        self.assertIn("unrecognized arguments: a it's b", err)

    def test_what_stood_after_the_dashes_already_stays_there(self):
        self.assertIn("go after `--`: cargo rattle run -- a b --flag\n", self.said("run", "a", "--", "b", "--flag"))

    def test_a_wrong_option_and_another_command_get_no_such_line(self):
        for argv in (["run", "--relase"], ["run", "--relase", "a"], ["build", "a"]):
            self.assertNotIn("go after", self.said(*argv), argv)


class Pages(Base):
    """Somebody who has the downloaded package has none of the repository's files. So a message, a help text or a
    line of JSON names a page of the repository by its address, and the page is there."""

    PATH = re.compile(r"(?<![\w/.-])(?:\.\./)*(?:antt|docs|rattle|rfcs|skills|stack|tools)/[\w./-]*\w\.(?:md|yaml|sh|py|bzl)\b")

    def constants(self):
        """(line, text, whether it is what `page` gets) of each string of the script that is no docstring."""
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        docs, given = set(), set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) and isinstance(node.body[0], ast.Expr):
                docs.add(node.body[0].value)
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "page":
                given.add(node.args[0])
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and type(node.value) is str and node not in docs:
                yield node.lineno, node.value, node in given

    def test_no_text_names_a_file_that_only_the_repository_has(self):
        self.assertEqual([(line, self.PATH.findall(text)) for line, text, given in self.constants()
                          if not given and self.PATH.search(text)], [])

    def test_each_page_is_there_and_so_is_its_section(self):
        pages = [text for _, text, given in self.constants() if given]
        self.assertGreater(len(pages), 4)
        for path, _, section in (text.partition("#") for text in pages):
            text = (REPOSITORY / path).read_text(encoding="utf-8")
            headings = [re.sub(r"[^\w -]", "", line.lstrip("# ").lower()).replace(" ", "-")
                        for line in text.splitlines() if line.startswith("#")]
            self.assertTrue(not section or section in headings, (path, section))

    def test_the_address_is_said(self):
        folder, address = self.project("app"), "https://github.com/rattle-foundation/rattle/blob/main/"
        self.assertIn(address + "rattle/docs/THREAT_MODEL.md", self.run_in(folder, "status")[1])
        self.assertIn(address + "rfcs/0000-package-index.md", self.run_in(folder, "add", "low")[2])
        self.assertIn(address + "rattle/docs/CONTRACTS-JSON.md", "".join(self.run_in(folder, "contracts", "--help")[1].split()))


class OneLineToo(Base):
    """Messages that said something else than what was so."""

    def test_a_library_that_was_proved_alone_is_told_what_is_missing(self):
        """`prove` has just said "Proved `lib`". A count of 0 without a reason would contradict it."""
        self.assertEqual(self.run_in(self.work, "new", "--lib", "alone")[0], 0)
        self.assertIn(" with a contract that no proof of a program covers (a library alone is not enough), ",
                      self.build(self.work / "alone")[2])
        self.assertIn(" with a contract that no proof covers, ", self.build(self.project("app"))[2])

    def test_who_has_no_compiler_gets_the_same_advice_from_each_command(self):
        folder = self.project()
        write(folder / "src/lib.rt", "/// ```\n/// 1;\n/// ```\npub fn f() {}\n")
        write(folder / "benches/b.rt", "fn main() {}\n")
        write(folder / "fuzz/fuzz_targets/f.rt", "fn main() {}\n")
        advice = self.run_in(folder, "build")[2].partition("no Rattle compiler found: ")[2]
        self.assertIn("--compiler or $RATTLE_COMPILER", advice)
        for argv in (("test", "--doc"), ("bench",), ("fuzz", "run", "f")):
            with self.subTest(argv):
                code, _, err = self.run_in(folder, *argv)
                self.assertEqual((code, advice in err), (1, True), err)
        self.assertNotIn("`cargo rattle toolchain`", SCRIPT.read_text(encoding="utf-8"))  # alone it is a usage error

    def test_doctor_does_not_use_a_compiler_that_is_not_there(self):
        rows = {r[1]: r for r in cargo_rattle._run_doctor_checks(quick=True)}
        self.assertEqual((rows["Compiler"][0], rows["Toolchain"][2].split(" (")[0]), ("error", "none chosen"))

    def test_doctor_does_not_send_to_a_command_that_is_a_usage_error(self):
        with mock.patch.object(cargo_rattle, "active_toolchain", return_value=None):
            detail = cargo_rattle._doctor_check_toolchain(None)[2]
        self.assertEqual(detail, "none chosen, so the compiler above is used (`cargo rattle toolchain list` shows those "
                                 "that are installed)")
        self.assertEqual(self.run_in(self.work, "toolchain", "list")[0], 0)

    def test_a_list_that_cannot_be_read_was_not_to_install_anything(self):
        for argv, more in ((["list", "--available"], ""), (["install", "latest"], ", so nothing was installed")):
            code, _, err = self.run_in(self.work, "toolchain", *argv, "--offline")
            self.assertEqual(code, 1)
            self.assertIn("the list of published releases cannot be read%s: " % more, err)


class StartsAnotherProgram(ProveBase):
    LINES = ("error: the program needs `std::process::launch::impl-Command::output`, which is foreign "
             "or which its crate's theorem leaves out\n"
             "    `Command` starts another program, which no proof covers yet, so only `rattle build "
             "--unproved` can build a program that does it (issue 91)\n")

    def lib(self):
        return self.package(self.work / "p", {"sift": ("lib", ["std"], {})})

    def refused(self, text):
        def fail(command, cwd, env, what):
            if command[1] == "theorem":
                return 1, "", text
            self.exec(command, cwd, env, what)
            return 0, "", ""
        with mock.patch.object(cargo_rattle, "_prove_exec", fail):
            return self.prove(self.lib())

    def test_prove_adds_what_works_below_the_compilers_own_lines(self):
        code, _, err = self.refused(self.LINES)
        self.assertEqual(code, 101, err)
        self.assertIn("`Command` starts another program", err)
        self.assertIn("help: `cargo-rattle run` and `cargo-rattle build` work; `prove` can't cover it yet", err)
        self.assertGreater(err.index("help: `cargo-rattle run`"), err.index("`Command` starts another program"))

    def test_another_refusal_gets_no_such_line(self):
        code, _, err = self.refused("error: `small` has goals that its tactic doesn't prove\n")
        self.assertEqual(code, 101)
        self.assertNotIn("`cargo-rattle run` and `cargo-rattle build` work", err)

    def test_json_output_is_not_changed(self):
        code, out, err = self.refused_json()
        self.assertNotIn("`cargo-rattle run` and `cargo-rattle build` work", out + err)

    def refused_json(self):
        def fail(command, cwd, env, what):
            return (1, "", self.LINES) if command[1] == "theorem" else (self.exec(command, cwd, env, what) or (0, "", ""))
        with mock.patch.object(cargo_rattle, "_prove_exec", fail):
            return self.prove(self.lib(), "--message-format", "json")


class TooLongAPath(unittest.TestCase):
    def test_a_folder_that_windows_cannot_start_in_is_named_as_the_likely_reason(self):
        error = OSError(22, "The directory name is invalid")
        error.winerror = 267
        said = cargo_rattle.cannot_start(Path("rattle.exe"), error)
        self.assertIn("could not start the compiler rattle.exe: The directory name is invalid", said)
        self.assertIn("too long a path", said)
        self.assertNotIn("too long a path", cargo_rattle.cannot_start(Path("rattle.exe"), OSError(2, "gone")))


class FirstDay(Base):
    """What a newcomer is refused on the first day says the next step, and the step is one that works."""

    def said(self, folder, *argv):
        code, _, err = self.run_in(folder, *argv)
        self.assertNotEqual(code, 0, err)
        return err

    def test_the_cd_after_new_is_named(self):
        self.project("hello")
        for command in ("build", "run", "prove", "test"):
            with self.subTest(command=command):
                self.assertIn("Go into a package that is in this folder first: `cd hello`\n", self.said(self.work, command))

    def test_sources_without_a_manifest_are_sent_to_init(self):
        folder = self.work / "sources"
        write(folder / "src/main.rt", "fn main() {}\n")
        self.assertIn("This folder has src/main.rt: run `cargo rattle init`", self.said(folder, "build"))
        self.assertEqual(self.run_in(folder, "init")[0], 0)

    def test_the_compiler_flag_before_the_command_is_told_its_place(self):
        for argv, line in ((["--compiler", "/x", "prove"], "prove --compiler /x"),
                           (["--compiler=/x", "build", "--release"], "build --compiler /x --release"),
                           (["--compiler", "/x", "new", "a"], "build --compiler /x"),
                           (["--compiler", "/x", "--locked", "prove"], "prove --compiler /x --locked")):
            with self.subTest(argv=argv):
                self.assertEqual(self.said(self.work, *argv),
                                 "cargo rattle: `--compiler` goes after the command: cargo rattle %s\n" % line)

    def test_publish_has_no_dry_run_and_says_why_none_is_needed(self):
        folder = self.project("app")
        self.assertIn("no option `--dry-run`: nothing is sent without `--submit`, so leave it out\n",
                      self.said(folder, "publish", "--dry-run"))

    def test_publish_without_a_license_does_not_ask_to_upload_the_archive(self):
        code, out, err = self.run_in(self.project("app"), "publish")
        self.assertEqual(code, 1)
        self.assertIn("needs a license", err)
        self.assertNotIn("upload", out + err)
        _, out, err = self.run_in(self.work / "app", "publish", "--license", "Apache-2.0", "--url",
                                  "https://example.com/app.zip", "--index", str(self.work), "--owner", "1=someone")
        self.assertIn("upload exactly this file", out, err)

    def test_a_library_that_is_run_is_sent_to_its_tests(self):
        folder = self.work / "lib"
        self.assertEqual(self.run_in(self.work, "new", "lib", "--lib")[0], 0)
        self.assertIn("`cargo rattle test` runs the tests of its library", self.said(folder, "run", "--compiler", str(self.compiler)))

    def test_a_toolchain_that_is_not_there_names_the_next_command(self):
        for argv, words in ((["default", "four"], "`cargo rattle toolchain list` shows those that are"),
                            (["install"], "`cargo rattle toolchain install latest`"),
                            (["show"], "`cargo rattle doctor` names it")):
            with self.subTest(argv=argv):
                with mock.patch.dict(os.environ, {"HOME": str(self.tmp), "USERPROFILE": str(self.tmp)}):
                    os.environ.pop("RATTLE_COMPILER", None)
                    self.assertIn(words, self.said(self.work, "toolchain", *argv))


class FirstHour(ProveBase):
    """Two dead ends of the first hour: a print under a mark that rules out a panic, and a goal about what a call
    returned. The fixes that the lines name were proved."""

    PRINT = ("error: the function around this uses `std::fmt::printing::output::impl-Arguments::begin`, which may "
             "do any IO\n --> src/lib.rt:3:5\n  |\n3 |     println!(\"x\");\n  |     ^^^\n"
             "    mark the function `#[unconfined]`\n\nfound 1 error\n")
    CALL = ("error: `twice` has goals that its tactic doesn't prove\n --> src/lib.rt:1:1\n  |\n"
            "1 | fn inc(x: u32) -> u32 { x }\n  | ^\n"
            "    goal inc-2-requires, line 2 : \u27e6x < 100\u27e7 where x = inc.result\n"
            "    goal returns, line 2 : \u27e6result \u2261 x + 2\u27e7 where x = args.x, result = inc-2.result\n"
            "\nfound 1 error\n")

    def refused(self, source, said):
        folder = self.package(self.work / "p", {"app": ("lib", ["std"], {})})
        write(folder / "crates" / "app" / "src" / "lib.rt", source)

        def proof(cmd, cwd, env, what):
            if cmd[1] == "theorem":
                return 1, "", said
            return self.exec(cmd, cwd, env, what)

        with mock.patch.object(cargo_rattle, "_prove_exec", proof):
            code, _, err = self.prove(folder, "--no-unfold")
        self.assertNotEqual(code, 0, err)
        return err

    def test_a_print_in_a_total_function_is_moved_out(self):
        err = self.refused('#[total]\nfn double(x: u8) {\n    println!("x");\n}\n', self.PRINT)
        self.assertIn("help: src/lib.rt:3: `double` is `#[total]`, and `#[unconfined]` alone does not let it print", err)

    def test_a_print_in_a_total_main_has_no_caller_to_go_to(self):
        err = self.refused('#[total]\nfn main() {\n    println!("x");\n}\n', self.PRINT)
        self.assertIn("panic. Remove `#[total]`", err)
        self.assertNotIn("Move the print", err)

    def test_a_goal_that_32_bits_break_names_the_targets_line(self):
        said = ("error: `next` has goals that its tactic doesn't prove\n --> src/lib.rt:1:1\n  |\n"
                "1 | fn next(x: usize) -> usize { x + 1 }\n  | ^\n"
                "    goal overflow_add-result, line 1 : (args.x + 1) < (address_space target)\n"
                "      -- all that is known holds, and the goal fails, at x = 4294967295, usize::BITS = 32\n"
                "\nfound 1 error\n")
        source = "fn next(x: usize) -> usize { x + 1 }\n"
        self.assertIn('`#![targets("x86_64-linux")]` at the top of', self.refused(source, said))
        self.assertNotIn("32 bits here", self.refused('#![targets("x86_64-linux")]\n' + source, said))

    def test_the_mark_is_read_past_comments_and_other_attributes(self):
        lines = ["#[never_panics]  // why", "// more", "#[inline]", "pub fn f() {", "    let n = 1;",
                 "    println!(\"{n}\");", "}"]
        said = self.PRINT.replace("src/lib.rt:3:5", "src/lib.rt:6:5")
        self.assertEqual([x.split(", and")[0] for x in cargo_rattle.print_mark_hint([said], lambda path: lines)],
                         ["help: src/lib.rt:6: `f` is `#[never_panics]`"])
        inline = ["#[total] fn g(x: u8) {", "", "    println!(\"x\");", "}"]
        self.assertTrue(cargo_rattle.print_mark_hint([self.PRINT], lambda path: inline))
        # the mark of the function before is not this one's
        other = ["#[total]", "fn a() {}", "fn b() {", "    println!(\"x\");", "}"]
        self.assertEqual(cargo_rattle.print_mark_hint(
            [self.PRINT.replace("src/lib.rt:3:5", "src/lib.rt:4:5")], lambda path: other), [])

    def test_a_print_goal_is_not_taken_for_an_iterator(self):
        said = ("error: `double` has goals that its tactic doesn't prove\n --> src/lib.rt:2:1\n  |\n"
                "2 | fn double() {}\n  | ^\n    goal println!begin-ends, line 3 : a \u2192 b\n\nfound 1 error\n")
        lines = " ".join(cargo_rattle.refusal_summary(said))
        self.assertIn("that `println!` returns without a panic", lines)
        self.assertIn("nothing says that printing does", lines)
        self.assertNotIn("iterator", lines)

    def test_a_goal_about_a_call_names_the_callees_ensures(self):
        err = self.refused("fn inc(x: u32) -> u32 { x }\nfn twice(x: u32) -> u32 { inc(inc(x)) }\n", self.CALL)
        line = ("help: `inc.result` in a goal is what a call of `inc` returned. After a call, only its type and the "
                "`ensures` of `inc` say what that is")
        self.assertEqual(err.count(line), 1, err)

    def test_a_call_of_the_library_is_not_named(self):
        goals = [("f", {"text": "0 < len.result"}, "")]
        self.assertEqual(cargo_rattle.call_result_hint(goals, "fn f(xs: &[u8]) { xs.len(); }"), [])


class NextStep(unittest.TestCase):
    """The compiler's message of a first mistake is followed by what to write. Each suggestion here was pasted and
    built; the messages are as the compiler printed them."""

    def helped(self, message, source, line, column=1, note="", file="src/main.rt"):
        said = "error%s\n --> %s:%d:%d\n  |\n%d | %s\n  | ^\n%s\nfound 1 error\n" % (
            message if message.startswith("[") else ": " + message, file, line, column, line,
            source.split("\n")[line - 1], note)
        return cargo_rattle.first_day_hints([said], lambda path: source.split("\n"))

    def test_a_module_without_a_file_names_its_line_and_the_files(self):
        files = {"src/main.rt": "fn main() {}\npub mod shapes;\n", "src/shapes.rt": "mod round;\n"}
        for missing, expected in (
                ("src/shapes/round", "help: src/shapes.rt:1:1: `mod round;` has no file: create `src/shapes/round.rt` "
                                     "or `src/shapes/round.rs`, or `src/shapes/round/mod.rs`"),
                ("src/shapes", "help: src/main.rt:2:5: `mod shapes;` has no file: create `src/shapes.rt` or "
                               "`src/shapes.rs`, or `src/shapes/mod.rs`")):
            said = "error: can't read %s.rt: No such file or directory (os error 2)\n" % missing
            self.assertEqual(cargo_rattle.first_day_hints([said], lambda path: files[path].split("\n")
                                                          if path in files else None), [expected])

    def test_an_empty_drop_that_prove_refuses_is_derived_instead(self):
        source = "struct App {\n    keys: Keys,\n}\n\nimpl Drop for App {\n    fn drop(&mut self) {}\n}\n"
        message = "the function around this uses `session::signed::Keys::impl-Drop::drop`, which may do any IO"
        said = self.helped(message, source, 6, column=5)
        self.assertIn("help: src/main.rt:6: in place of this `impl Drop`, whose `drop` is empty, write "
                      "`#[derive(Drop)]` above the declaration of `App` if the value may be thrown away: the derived one drops the fields and needs "
                      "no mark", said)
        # a `drop` with code of its own is not for the derive
        full = source.replace("{}\n}\n", "{ print(); }\n}\n")
        self.assertNotIn("derive", " ".join(self.helped(message, full, 6, column=5)))
        other = "the function around this uses `server::handle`, which may do any IO"
        self.assertNotIn("derive", " ".join(self.helped(other, source, 6, column=5)))

    def test_a_missing_import_is_written_out(self):
        self.assertEqual(self.helped("nothing named `HashMap` is in scope", "fn f() { HashMap::new(); }", 1,
                                     note="note: you may mean `std::collections::HashMap`\n"),
                         ["help: write `use std::collections::HashMap;` at the top of src/main.rt"])
        self.assertEqual(self.helped("nothing named `y` is in scope", "fn f() { y; }", 1), [])

    def test_a_crate_from_outside_is_said_to_be_none(self):
        said = self.helped("nothing named `rand` is in scope", "use rand::Rng;", 1, 5)
        self.assertEqual(len(said), 1, said)
        self.assertIn("help: src/main.rt:1: `rand` is no crate that this one can use", said[0])
        self.assertIn("`mod rand;` and then `use crate::rand::..`", said[0])
        for line in ("use std::nothing::Here;", "    rand::random();", "use crate::Rng;"):
            with self.subTest(line=line):
                name = "std" if "std" in line else "rand" if "rand" in line else "Rng"
                self.assertNotIn("no crate that", " ".join(self.helped("nothing named `%s` is in scope" % name, line, 1)))

    def test_max_and_min_are_written_as_antt_has_them(self):
        said = ["`==` is not in scope; an equation as a type is a path type"]
        for ty, expected in (("u32", "ensures { result \u2261 max a b }"), ("i32", None)):
            line = "    ensures { result == a.max(b) }"
            source = "fn larger(a: %s, b: %s) -> %s\n%s\n{ a }\n" % (ty, ty, ty, line)
            text = "error: %s\n --> src/main.rt:2:22\n  |\n2 | %s\n  | ^\n\nfound 1 error\n" % (said[0], line)
            lines = " ".join(cargo_rattle.clause_hints([text], lambda path: source.split("\n")))
            with self.subTest(ty=ty):
                if expected:
                    self.assertIn("try `%s` in place" % expected, lines)
                else:
                    self.assertNotIn("try `", lines)
                    self.assertIn("a contract cannot call a Rust method", lines)

    def test_a_second_assignment_asks_for_mut(self):
        for line in ("    x = 2;", "    x += 1;", "    x <<= 1;"):
            with self.subTest(line=line):
                self.assertEqual(self.helped("[assigned-twice]: a variable that isn't `mut` is assigned twice", line, 1),
                                 ["help: src/main.rt:1: write `let mut x` where `x` is declared"])

    def test_a_moved_value_is_lent_or_copied_where_it_moved(self):
        self.assertEqual(self.helped("[moved-value]: this value may have been moved", "take(v);\ntake(v);", 2,
                                     note="note: the move is at src/main.rt:1:1\n"),
                         ["help: src/main.rt:1: the value moves here: lend it with `&` where a reference is enough, or "
                          "give a copy with `.clone()`"])

    def test_another_integer_type_is_converted(self):
        self.assertEqual(self.helped("expected `usize`, found `u32`", "    let x = v[i];", 1, 15),
                         ["help: src/main.rt:1: write `i as usize` (`as` cuts off a value that does not fit)"])
        self.assertEqual(self.helped("expected `u32`, found `u64`", "    let c = a + p.b;", 1, 17),
                         ["help: src/main.rt:1: write `.. as u32` (`as` cuts off a value that does not fit)"])

    def test_an_operator_says_it_for_both_sides(self):
        said = "help: src/main.rt:1: "
        self.assertEqual(self.helped("expected `u64`, found `u32`", "    let c: u64 = a * b + c;", 1, 18),
                         [said + "`as` converts one name, not the whole `a * b + c`: write `as u64` after each of `a`, "
                          "`b` and `c` that is not a `u64` already"])
        for wanted, given, line, column, shown in (
                ("u32", "u64", "    if a < b {}", 12, "`<` need one type: write `(a as u64)`, which keeps every value"),
                ("u64", "u32", "    let c = a + b;", 17, "`+` need one type: write `(b as u64)`, which keeps every value"),
                ("u32", "i64", "    let c = a + b;", 17, "`+` need one type: convert one of `a` and `b` with `as`")):
            with self.subTest(line=line, wanted=wanted):
                self.assertEqual(self.helped("expected `%s`, found `%s`" % (wanted, given), line, 1, column),
                                 [said + "the two sides of " + shown])
        self.assertEqual(self.helped("expected `u32`, found `bool`", "    let c = a;", 1, 13), [])

    def test_a_result_that_is_not_handled_says_how(self):
        self.assertEqual(self.helped("expected `u32`, found `Result<_, _>`", 'let n: u32 = "5".parse();', 1),
                         ["help: src/main.rt:1: `.unwrap()` takes the value and stops the program on an error; `match` "
                          "handles both"])
        self.assertIn("in place of `?`",
                      self.helped("expected `()`, found `Result<_, _>`", 'let n: u32 = "5".parse()?;', 1)[0])
        self.assertEqual(self.helped("expected `Result<u32, E>`, found `Result<_, _>`", "g()", 1), [])

    def test_a_derive_that_is_missing_names_only_the_trait(self):
        drop = ". Add `Drop` there too if the value may be thrown away"
        for trait, shown in (("PartialEq", "help: write `#[derive(PartialEq)]` above `struct P`" + drop),
                             ("Debug", "help: write `#[derive(Debug)]` above `struct P`" + drop),
                             ("Display", "help: `{}` needs `Display`: write `#[derive(Debug)]` above `struct P` "
                                         "and print it with `{:?}`" + drop)):
            with self.subTest(trait=trait):
                self.assertEqual(self.helped("`P` doesn't implement `%s`" % trait, "struct P { x: u32 }\np", 2), [shown])
        self.assertEqual(self.helped("`P` doesn't implement `Debug`", "#[derive(Drop)]\nstruct P;\np", 3),
                         ["help: add `Debug` to the `#[derive(..)]` above `struct P`"])

    def test_a_contract_written_as_elsewhere_is_shown_its_place(self):
        attribute = "`ensures` is a keyword in a `.rt` file, so it can't be a name"
        self.assertIn("not an attribute", self.helped(attribute, "#[ensures(ret == a)]", 1)[0])
        bars = "fn f(a: u32) -> u32 ensures |r| le(r, a) { a }"
        self.assertIn("without `|r|`", self.helped("expected `{`", bars, 1)[0])
        self.assertEqual(self.helped("expected `{`", bars, 1, file="src/main.rs"), [])

    def test_an_invariant_in_the_loop_is_taken_out(self):
        self.assertIn("leave it out", self.helped("expected `{`", "while i < 10 invariant i <= 10 {", 1)[0])


class WhatMainIsWrappedIn(unittest.TestCase):
    """Every command runs under `main`'s two decorators: an error of the system ends it with words, and on Windows each
    look at a path is judged first."""

    def test_an_error_of_the_system_in_a_command_ends_with_its_words(self):
        error = PermissionError(errno.EACCES, "Permission denied", "/somewhere/locked")
        with mock.patch.object(cargo_rattle, "cmd_status", side_effect=error):
            code, out, err = run_cargo_rattle("status")
        self.assertEqual(code, 1, out + err)
        self.assertIn(cargo_rattle.explain_os_error(error), err)
        self.assertNotIn("Traceback", err)

    def test_a_command_runs_with_the_looks_judged(self):
        plain, during = os.stat, []
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", True), \
                mock.patch.object(cargo_rattle, "cmd_status", lambda args: during.append(os.stat)):
            code, out, err = run_cargo_rattle("status")
        self.assertEqual(code, 0, out + err)
        self.assertIsNot(during[0], plain)
        self.assertIs(os.stat, plain)


if __name__ == "__main__":
    unittest.main()
