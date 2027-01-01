import contextlib
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle status`: each word for a function, and the ways to look proved
without being proved (a verdict that is old, a foreign function behind a dependency, a setting
that `prove` refuses, an attribute that only looks like a claim). No compiler is started.

Run: python3 -m unittest discover -s tests -v
"""

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from test_cargo_rattle import cargo_rattle, run_cargo_rattle
from test_build import Fake, make_compiler
from test_prove import Exec, ProveBase, make_kit, seal
from unittest import mock

# One function of each kind: it states a contract, it states none, it is foreign. A test, a
# comment and a string hold text that looks like functions and must not be listed.
APP = '''\
//! fn from_a_doc() {}
extern "C" {
    fn getpid() -> i32;
}

pub fn double(x: u8) -> u8
    requires { x < 128 }
    ensures { result ≡ x + x }
{
    // fn from_a_comment() {}
    let _text = "fn from_a_string() {}";
    x + x
}

pub fn plain() {}

#[total]
fn marked() {}

#[cfg(test)]
mod tests {
    #[test]
    fn it_runs() {}
}
'''


def write_package(folder, crates, files):
    """A package: CRATES is {name: entry}, FILES {path: text}."""
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "Rattle.json").write_text(json.dumps(
        {"name": "app", "version": "0.1.0", "crates": crates}), encoding="utf-8")
    for path, text in files.items():
        file = folder / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")


def exports_json(names):
    """What the theorem step writes into the module of a crate's source: an `interface` line that
    lists the spelling of each function (and, here as there, of things that are not functions)."""
    items = [{"fixity": None, "global": i, "pub": True, "spelling": n, "unfoldable": True}
             for i, n in enumerate(names)]
    return json.dumps({"derived": [], "exports": items, "globals": [], "modules": [], "takes": 1, "uses": []})


class Writer(Exec):
    """The stand-in for the steps, which also writes what the theorem step writes of a crate's source: the
    list of the functions that the compiler saw. `exports` is {crate: [spelling, ...]}, and a crate that it
    does not name gets what the scan finds (the compiler saw everything), unless it is None."""

    def __init__(self):
        super().__init__()
        self.exports = {}
        self.cache_for = lambda crate: True  # False: no list is written for this crate

    def __call__(self, command, cwd, env, what):
        result = super().__call__(command, cwd, env, what)
        if command[1] == "theorem" and "--tests" not in command and result[0] == 0:
            crate = command[command.index("--crate-name") + 1]
            output = Path(command[command.index("--output") + 1])
            names = self.exports.get(crate, "scan")
            if names == "scan":
                project = cargo_rattle.load_project(type("A", (), {"manifest_path": str(Path(cwd) / "Rattle.json")})())
                c = project.crates[crate]
                scan = cargo_rattle._scan_crate(c, c.folder if cargo_rattle._under(c.root, c.folder) else c.root.parent)
                names = [f.spelling for f in scan.functions if f.kind != "foreign"]
            if names is not None:
                cache = Path(str(output) + ".cache")
                cache.mkdir(exist_ok=True)
                (cache / ("Rattle-%s-crate-src.oantt" % crate)).write_bytes(
                    b"--@ module x\n--@ interface " + exports_json(names).encode() + b"\n--@ digest x\nbody\x00\xff")
        return result


class StatusTests(ProveBase):
    """The package is in self.dir. A verdict is made by `prove` itself (its steps are a stand-in), so
    the record that `status` reads is the one that `prove` writes."""

    def setUp(self):
        super().setUp()
        self.exec = Writer()
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", self.exec)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dir = self.work / "pkg"
        self.dir.mkdir()

    def stored(self):
        """The record that `status` believes: in the user's folder, sealed with the project's path."""
        folder, _ = cargo_rattle._record_folder(self.project_of(self.dir))
        return folder and folder / cargo_rattle._record_name(cargo_rattle._project_key(self.dir))

    def project_of(self, folder):
        return mock.Mock(folder=Path(folder))

    def stored_record(self):
        return json.loads(self.stored().read_text(encoding="utf-8"))["record"]

    @staticmethod
    def put(file, data):
        """Bytes into a kept record by hand, in the mode that `prove` gives it (a umask must not matter)."""
        Path(file).write_bytes(data)
        if hasattr(os, "chmod"):
            os.chmod(file, 0o600)

    def keep(self, record, folder=None):
        """Writes RECORD as a whole kept record of the project (so only its contents are in question)."""
        folder = folder or self.dir
        self.assertIsNone(cargo_rattle._keep_record(self.project_of(folder), record))

    def status(self, *argv):
        code, out, err = run_cargo_rattle("status", "--manifest-path", str(self.dir / "Rattle.json"),
                                          "--compiler", str(self.compiler), *argv)
        self.assertEqual(code, 0, err)
        return out

    def report(self):
        return json.loads(self.status("--json"))

    def states(self):
        return {f["name"]: f["state"] for c in self.report()["crates"] for f in c["functions"]}

    def verdict(self):
        code, _, err = self.prove(self.dir)
        self.assertEqual(code, 0, err)

    def edit(self, rel, text, keep_time=True):
        """Write text into a file of the package, and give it the time that it had (what `cp -p`,
        `tar x` and `git stash` do), or leave the new one."""
        path = self.dir / rel
        before = path.stat() if path.exists() else None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        if keep_time and before is not None:
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
        return path

    def proved_count(self):
        s = self.report()["summary"]
        return s["proved"] + s["proved-up-to"]

    def program(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/main.rt": APP})

    def test_each_kind_of_function_has_its_word_and_no_verdict_means_unproved(self):
        self.program()
        self.assertEqual(self.states(), {
            "app::getpid": "foreign", "app::double": "unproved", "app::plain": "no-contract",
            "app::marked": "unproved"})
        report = self.report()
        self.assertEqual(report["format"], 1)
        self.assertEqual(report["summary"], {"proved": 0, "proved-up-to": 0, "unproved": 2,
                                             "no-contract": 1, "foreign": 1, "not-compiled": 0,
                                             "tests": 1})
        self.assertEqual([a["name"] for a in report["assumptions"]], ["app::getpid"])
        self.assertEqual(report["assumptions"][0]["abi"], "C")

    def watch_line(self):
        """What `watch` says of the proof, for the files as they are now."""
        args = argparse.Namespace(manifest_path=str(self.dir / "Rattle.json"), compiler=str(self.compiler),
                                  color="never")
        w = cargo_rattle.Watch(args, io.StringIO())
        w.result = cargo_rattle.CheckResult()
        w.result.ok = True
        w._scan(w.scan_id, cargo_rattle.load_project(args))
        return w._proof_line()

    def test_watch_says_proved_only_while_each_crate_is(self):
        """A program that states no contract is proved too (it has no undefined behavior): one that changed since
        takes the word away, although no function with a contract changed."""
        write_package(self.dir, {"one": {"path": "one", "deps": ["std"]}, "two": {"path": "two", "deps": ["std"]}},
                      {"one/src/main.rt": "#[total]\nfn main() {}\n", "two/src/main.rt": "fn main() {}\n"})
        self.assertIn("NOT PROVED", self.watch_line())
        self.verdict()
        self.assertIn("proof  PROVED", self.watch_line())
        self.edit("two/src/main.rt", "fn main() { let a = 1; }\n")
        self.assertEqual({c["name"]: c["state"] for c in self.report()["crates"]}, {"one": "proved", "two": "unproved"})
        line = self.watch_line()
        self.assertIn("NOT PROVED", line)
        self.assertIn("src/main.rt", line)  # the reason that `status` gives

    def watched(self, change):
        """The last `proof-state` that a reader of one `watch` has: for the files as they are, and after CHANGE."""
        out, told, steps = io.StringIO(), [], []
        w = cargo_rattle.Watch(argparse.Namespace(
            manifest_path=str(self.dir / "Rattle.json"), compiler=str(self.compiler), message_format="json"), out)

        def known():
            end = time.monotonic() + 20
            while w.proof["state"] in ("unknown", "looking"):
                self.assertLess(time.monotonic(), end, "the files were not read")
                time.sleep(0.01)

        def last_word():
            lines = [json.loads(line) for line in out.getvalue().splitlines()]
            told.append([line for line in lines if line["reason"] == "proof-state"][-1])

        def stop():
            raise KeyboardInterrupt
        steps += [known, last_word, change, known, last_word, stop]
        w.sleep = lambda seconds: None if seconds == cargo_rattle._WATCH_SETTLE else steps.pop(0)()
        with mock.patch.object(cargo_rattle, "run_compiler", Fake()):
            w.run()
        return told

    def test_watch_takes_the_word_back_when_a_file_of_the_proof_changes(self):
        """Not only a source: `proved` is said of the files as they are, and a proof reads specs/, lemmas/ and proofs/ too."""
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}},
                      {"src/main.rt": "fn main() {}\n", "specs/Lib.antt": "-- a\n", "proofs/Lib.antt": "-- a\n"})
        self.verdict()
        for change, why in ((lambda: self.edit("specs/Lib.antt", "-- b\n"), "`specs/Lib.antt` of the crate `app` changed"),
                            (lambda: self.edit("proofs/Lib.antt", "-- b\n"), "`proofs/Lib.antt` of the crate `app` changed"),
                            (lambda: self.edit("lemmas/More.antt", "-- b\n"), "`lemmas/More.antt` of the crate `app` was added"),
                            ((self.dir / "proofs/Lib.antt").unlink, "`proofs/Lib.antt` of the crate `app` was removed")):
            with self.subTest(why):
                before, after = self.watched(change)
                self.assertEqual((before["state"], after["state"]), ("proved", "stale"))
                self.assertEqual(after["why"], why + " after the proof")
            shutil.rmtree(self.dir / "lemmas", ignore_errors=True)
            for rel in ("specs/Lib.antt", "proofs/Lib.antt"):
                self.edit(rel, "-- a\n")

    def test_watch_says_proved_of_a_program_that_states_no_contract(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/main.rt": "fn main() {}\n"})
        self.assertIn("run `cargo rattle prove`", self.watch_line())
        self.verdict()
        self.assertIn("proof  PROVED", self.watch_line())

    def test_watch_says_what_a_proof_takes_on_trust_where_no_function_states_a_contract(self):
        """The contract of a foreign function is an axiom, and a false one voids every guarantee: `prove` and `status` name it."""
        macro = "macro_rules! out { ($n:ident) => { unsafe extern \"C\" { fn $n() -> u32; } }; }\n"
        for text, names, may_lack, words in (
                ('unsafe extern "C" {\n    fn getpid() -> i32;\n}\n', ["app::getpid"], None,
                 "PROVED  the package, up to assumptions (foreign functions: `cargo rattle status`)"),
                (macro, None, True,
                 "PROVED  the package, up to assumptions (there may be foreign functions: `cargo rattle status`)"),
                ("", None, None, "PROVED  the package")):
            with self.subTest(words):
                write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/main.rt": text + "fn main() {}\n"})
                self.verdict()
                told = self.watched(lambda: None)[0]
                self.assertEqual((told["state"], told.get("assumed"), told.get("assumed_may_lack")), ("proved", names, may_lack))
                self.assertEqual(self.watch_line(), "proof  " + words)

    def test_watch_sends_nobody_to_prove_for_a_library_that_is_proved_alone(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/lib.rt": "#[total]\npub fn f() {}\n"})
        self.verdict()
        line = self.watch_line()
        self.assertIn("NOT PROVED", line)
        self.assertIn("a library alone is not enough", line)
        self.assertNotIn("proves it", line)

    def test_text_in_comments_strings_and_tests_is_not_a_function(self):
        self.program()
        text = self.status()
        for name in ("from_a_doc", "from_a_comment", "from_a_string", "it_runs"):
            self.assertNotIn(name, text)
        self.assertIn("\n1 function only for tests (`#[test]` or `#[cfg(test)]`) is not counted\n", text)

    def test_the_listing_never_says_a_function_was_only_tested(self):
        self.program()
        self.assertNotIn("tested", self.status().lower().replace("#[test]", ""))

    def test_a_quote_in_a_comment_of_a_clause_hides_no_function(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/main.rt": (
            "fn f() -> u8\n    ensures {\n        result \u2261 0 -- the delimiter is \".\n    }\n{ 0 }\n\nfn main() {}\n")})
        self.assertEqual(self.states(), {"app::f": "unproved", "app::main": "no-contract"})

    def test_a_double_minus_or_a_brace_and_a_minus_in_code_hides_no_foreign_function(self):
        """AnTT's comments, `--` and `{- -}`, are left out only to find doc tests: in code they are minus signs."""
        foreign = 'unsafe extern "C" {\n    fn getpid() -> i32;\n}\n'
        for before, after in (("fn a() -> i32 { 1 -- 2 }\n", "fn main() {}\n"),
                              ("fn a() -> i32 {- 1}\n", 'fn main() { let s = "-}"; }\n'),
                              ("fn a() -> i32 {- 1}\n", "// -}\nfn main() {}\n"),
                              ("fn a() -> i32 {- 1}\n", "fn b(x: i32) -> i32 {x-}\nfn main() {}\n")):
            write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/main.rt": before + foreign + after})
            with self.subTest(before + after):
                self.assertEqual([a["name"] for a in self.report()["assumptions"]], ["app::getpid"])

    def test_a_file_of_rust_is_read_without_the_comments_of_antt(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/main.rs": (
            "const A: i8 = 1 -- (b\"\n\"[0] as i8);\nfn main() {}\nconst B: &str = \"b\";\n")})
        self.assertEqual(self.states(), {"app::main": "no-contract"})

    def test_an_attribute_of_the_crate_counts_with_a_comment_in_it(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {
            "src/main.rs": "mod some;\nfn main() {}\n", "src/some.rs": "#!/* only for tests */[cfg(test)]\nfn helper() {}\n"})
        self.assertEqual(self.states(), {"app::main": "no-contract"})

    def test_a_quote_in_the_line_that_starts_a_script_hides_no_function(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/main.rs": '#!/usr/bin/env -S run "\nfn main() {}\n'})
        self.assertEqual(self.states(), {"app::main": "no-contract"})

    def test_a_fresh_verdict_proves_what_states_a_contract_up_to_the_foreign_contract(self):
        self.program()
        self.verdict()
        self.assertEqual(self.states(), {
            "app::getpid": "foreign", "app::double": "proved-up-to", "app::plain": "no-contract",
            "app::marked": "proved-up-to"})
        text = self.status()
        self.assertIn("up to app::getpid", text)
        self.assertIn("assumed, not proved:", text)
        self.assertIn("THREAT_MODEL.md", text)

    def test_with_nothing_foreign_a_fresh_verdict_gives_proved(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}},
                      {"src/main.rt": "#[total]\nfn main() {}\nfn quiet() {}\n"})
        self.verdict()
        self.assertEqual(self.states(), {"app::main": "proved", "app::quiet": "no-contract"})

    def test_status_names_unproved_target_files_even_with_a_fresh_verdict(self):
        os.environ[cargo_rattle.RECORD_HOME_ENV] = str(self.tmp / "records")  # else Windows has a place of its own
        files = ["src/io.aarch64-linux.rt", "src/io.arm64-macos.rt", "src/io.windows.rt",
                 "src/nested/extra.windows.rt"]
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}},
                      {"src/main.rt": "mod io;\n#[total]\nfn main() {}\n",
                       "src/io.rt": "#[total]\nfn read() {}\n"})
        for path in reversed(files):
            self.edit(path, "#[total]\nfn read() {}\n")
        self.edit("src/io.windows.rt.bak", "")
        self.assertEqual(self.report()["crates"][0]["unproved_files"], files)
        self.verdict()
        report, text = self.report(), self.status()
        self.assertEqual(report["proof_target"], "x86_64-linux")
        self.assertIn("proof target: x86_64-linux", text)
        self.assertEqual(report["crates"][0]["unproved_files"], files)
        for path in files:
            self.assertIn("unproved  " + path, text)
        self.assertEqual(self.states(), {"app::main": "proved", "app::io::read": "proved"})
        with self.on_windows():
            self.assertEqual(self.report(), report)

    def test_status_json_is_readable_on_a_console_that_lacks_a_letter_of_a_path(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/main.rt": "fn main() {}\n"})
        self.edit("src/caf\u00e9/io.windows.rt", "fn read() {}\n")
        # a child, with the console that Python gives it: cp1251 has no letter e with an accent
        child = subprocess.run(
            [sys.executable, cargo_rattle.__file__, "status", "--json", "--manifest-path",
             str(self.dir / "Rattle.json"), "--compiler", str(self.compiler)],
            env=dict(os.environ, PYTHONIOENCODING="cp1251", PYTHONUTF8="0"), capture_output=True, check=True)
        self.assertEqual(json.loads(child.stdout)["crates"][0]["unproved_files"], ["src/caf\u00e9/io.windows.rt"])

    def test_an_axiom_behind_a_dependency_makes_the_program_proved_only_up_to_it(self):
        write_package(self.dir, {
            "app": {"path": ".", "deps": ["std", "sys"]},
            "sys": {"path": "sys", "deps": ["std"]}}, {
            "src/main.rt": "#[total]\nfn main() {}\n",
            "sys/src/lib.rt": 'unsafe extern "C" {\n    pub fn getpid() -> i32;\n}\n'})
        self.verdict()
        report = self.report()
        self.assertEqual(report["crates"][-1]["functions"][0]["state"], "proved-up-to")
        self.assertEqual(report["crates"][-1]["functions"][0]["up_to"], ["sys::getpid"])
        self.assertEqual(report["assumptions"][0]["crate"], "sys")
        # the dependency's own functions are listed on request
        self.assertIn("sys::getpid", [f["name"] for c in json.loads(self.status("--json", "--all"))
                                      ["crates"] for f in c["functions"]])

    def test_a_setting_that_prove_refuses_keeps_a_fresh_verdict_from_counting(self):
        write_package(self.dir, {
            "app": {"path": ".", "deps": ["std", "lib"]},
            "lib": {"path": "lib", "deps": ["std"]}}, {
            "src/main.rt": "#[total]\nfn main() {}\n",
            "lib/src/lib.rt": "#[total]\npub fn f() {}\n"})
        self.verdict()
        self.assertEqual(self.report()["summary"]["proved"], 2)
        manifest = json.loads((self.dir / "Rattle.json").read_text(encoding="utf-8"))
        manifest["crates"]["lib"]["proved"] = False  # `prove` would now refuse: the verdict is of before
        (self.dir / "Rattle.json").write_text(json.dumps(manifest), encoding="utf-8")
        report = self.report()
        self.assertEqual(report["summary"]["proved"], 0)
        self.assertEqual(report["crates"][-1]["state"], "unproved")
        self.assertIn("sets `proved`", report["crates"][-1]["why"])

    def test_a_library_alone_is_not_proved_without_a_program_that_covers_it(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}},
                      {"src/lib.rt": "#[total]\npub fn f() {}\n"})
        self.assertEqual(self.states(), {"app::f": "unproved"})
        self.assertIn("a library alone is not enough", self.status())

    def test_an_attribute_that_looks_like_a_claim_changes_nothing_and_says_so(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {
            "src/main.rt": "#[trusted]\n#[verified]\npub fn sneaky() {}\n"})
        self.verdict()
        report = self.report()
        function = report["crates"][0]["functions"][0]
        self.assertEqual(function["state"], "no-contract")
        self.assertEqual(len(function["notes"]), 2)
        self.assertIn("proves nothing", function["notes"][0])

    def test_functions_of_modules_impls_and_a_second_file_are_found(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {
            "src/main.rt": "mod inner {\n    pub fn one() {}\n}\nmod other;\n"
                           "impl<T> Thing<T> {\n    fn method(&self) {}\n    fn bare(&self);\n}\n"
                           "fn generic<F: Fn(u8) -> u8>(f: F) where F: Copy {}\n",
            "src/other.rt": "pub fn two() {}\n"})
        self.assertEqual(sorted(self.states()), [
            "app::Thing::method", "app::generic", "app::inner::one", "app::other::two"])

    def test_a_crate_default_mark_is_a_contract_and_partial_cancels_total(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {
            "src/main.rt": "#![total]\nfn a() {}\n#[partial]\nfn b() {}\n"})
        self.assertEqual(self.states(), {"app::a": "unproved", "app::b": "no-contract"})

    def test_macros_are_counted_and_said_not_listed(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {
            "src/main.rt": "macro_rules! m { () => { fn made() {} } }\nm!();\nfn f() {}\n"})
        self.assertEqual(self.report()["crates"][0]["macros"], 2)
        self.assertIn("may write functions that are not listed", self.status())

    def files_of(self, files):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, files)
        return sorted((name, at[1]) for name, at in self.functions().items())

    def test_a_module_with_a_raw_name_is_read_from_the_file_without_the_mark(self):
        self.assertEqual(self.files_of({"src/main.rt": "mod r#match;\n", "src/match.rt": "pub fn f() {}\n"}),
                         [("app::r#match::f", "src/match.rt")])
        self.assertNotIn("no file for", self.status())

    def test_a_file_with_the_mark_in_its_name_is_not_the_module(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {
            "src/main.rt": "mod r#match;\n", "src/match.rt": 'extern "C" {\n    fn getpid() -> i32;\n}\n',
            "src/r#match.rt": "pub fn other() {}\n"})
        self.assertEqual([a["name"] for a in self.report()["assumptions"]], ["app::r#match::getpid"])
        self.assertNotIn("other", self.status())

    def test_a_block_with_a_raw_name_reads_its_files_from_the_folder_without_the_mark(self):
        self.assertEqual(self.files_of({"src/main.rt": "mod r#loop { mod r#in; }\n", "src/loop/in.rt": "pub fn f() {}\n",
                                        "src/r#loop/in.rt": "pub fn other() {}\n"}),
                         [("app::r#loop::r#in::f", "src/loop/in.rt")])

    BLOCK = 'unsafe extern "C" {\n    pub safe fn getpid() -> u32;\n}\n'

    def assumed(self, files):
        """(names, how many places may declare more) of a package with these files."""
        shutil.rmtree(self.dir, ignore_errors=True)
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {})
        for path, text in files.items():
            (self.dir / path).parent.mkdir(parents=True, exist_ok=True)
            (self.dir / path).write_bytes(text.encode("utf-8"))  # the line ends as they are here
        report = self.report()
        return [a["name"] for a in report["assumptions"]], report["assumptions_may_lack"]

    def test_text_that_the_compiler_reads_as_code_hides_no_foreign_function(self):
        for label, before in (("a byte order mark", "\ufeff"),
                              ("a raw byte string that ends in a backslash", 'const A: &[u8] = br"\\";\n'),
                              ("a raw C string that ends in a backslash", 'const A: &CStr = cr"a\\";\n'),
                              ("a raw byte string with a quote in it", 'const A: &[u8] = br#"a"b"#;\n'),
                              ("a quote after an escaped quote", "const A: (char, char) = ('\\'','\"');\n")):
            with self.subTest(label):
                self.assertEqual(self.assumed({"src/main.rt": before + self.BLOCK}), (["app::getpid"], 0))

    def test_a_rs_file_is_read_as_the_compiler_reads_it(self):
        for label, text in (("a lone carriage return ends no comment", "// a\r/*\n" + self.BLOCK + "// */\n"),
                            ("a `#!` line is skipped", "#!/usr/bin/env run\n" + self.BLOCK)):
            with self.subTest(label):
                self.assertEqual(self.assumed({"src/main.rt": "mod sys;\n", "src/sys.rs": text}),
                                 (["app::sys::getpid"], 0))

    def test_a_module_that_the_scan_cannot_follow_is_said(self):
        for label, text in (("cfg_attr with a path", '#[cfg_attr(all(), path = "other.rs")]\nmod sys;\n'),
                            ("a macro names it", "macro_rules! declare {\n    ($n:ident) => { mod $n; };\n}\n"
                                                 "declare!(sys);\n"),
                            ("a macro writes it", "macro_rules! declare {\n    () => { mod sys; };\n}\n"
                                                  "declare!();\n")):
            with self.subTest(label):
                names, may_lack = self.assumed({"src/main.rt": "mod m;\n", "src/m.rs": text,
                                                "src/m/sys.rs": "", "src/other.rs": self.BLOCK})
                self.assertEqual(names, [])
                self.assertGreater(may_lack, 0)
                self.assertIn("may be too short", self.status())

    def test_an_extern_block_that_the_scan_does_not_look_into_is_said(self):
        for label, text in (("in a body", "fn f() {\n" + self.BLOCK + "}\n"),
                            ("in a constant", "const _: () = {\n" + self.BLOCK + "};\n"),
                            ("a comment before the brace", "fn f() {\n    extern /* C */ {}\n}\n"),
                            ("a macro inside one", 'unsafe extern "C" {\n    declare!();\n}\n'),
                            ("after a result that reads as a clause", "fn f() -> always { 0 }\n" + self.BLOCK)):
            with self.subTest(label):
                names, may_lack = self.assumed({"src/main.rt": text})
                self.assertGreater(may_lack + len(names), 0)
                self.assertIn("not read: src/main.rt:", self.status())

    def test_ordinary_code_that_names_extern_or_mod_gets_no_note(self):
        text = ('//! An `extern "C" { .. }` block and `mod x;` are only named here.\n'
                "extern crate core;\n"
                'pub extern "C" fn f(g: extern "C" fn() -> u8) -> u8 {\n'
                '    let _a = "an extern block";  // a mod here\n'
                "    let _b = \"mod\";\n"
                "    g()\n}\n"
                "mod inline {}\n")
        self.assertEqual(self.assumed({"src/main.rt": text}), ([], 0))
        self.assertNotIn("may be too short", self.status())

    def test_a_rs_file_with_a_raw_module_is_read_the_same_way(self):
        self.assertEqual(self.files_of({"src/main.rs": "mod r#match;\n", "src/match.rs": "pub fn f() {}\n"}),
                         [("app::r#match::f", "src/match.rs")])

    def test_a_file_that_a_mod_names_and_is_missing_is_said(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}},
                      {"src/main.rt": "mod gone;\nfn f() {}\n"})
        self.assertIn("no file for `mod gone;`", self.status())

    def test_the_end_of_a_build_says_three_lines_and_no_function_is_called_proved(self):
        self.program()
        args = type("Args", (), {"manifest_path": str(self.dir / "Rattle.json"),
                                 "target_dir": None})()
        project = cargo_rattle.load_project(args)
        lines = cargo_rattle.status_lines(cargo_rattle.status_report(project, self.dir / "target"))
        self.assertEqual(len(lines), 3)
        self.assertIn("0 proved by `cargo rattle prove`, 2 with a contract that no proof covers, "
                      "1 with no contract, 1 foreign", lines[0])
        self.assertIn("1 foreign function (app::getpid)", lines[1])
        self.assertIn("THREAT_MODEL.md", lines[1])
        self.assertIn("cargo rattle status", lines[2])
        self.assertTrue(all("nothing was proved" not in line for line in lines))

    def test_on_windows_the_end_of_a_build_says_which_program_was_proved(self):
        report = {"summary": dict.fromkeys(("proved", "proved-up-to", "unproved", "no-contract", "foreign", "not-compiled"), 0),
                  "assumptions": [], "assumptions_may_lack": False, "rests_on": "", "proof_target": "x86_64-linux"}
        which = "`cargo rattle prove` (the program for x86_64-linux, not this one for Windows), "
        for windows, proved, said in ((True, 1, True), (True, 0, False), (False, 1, False)):
            with self.subTest(windows=windows, proved=proved), mock.patch.object(cargo_rattle, "IS_WINDOWS", windows):
                report["summary"]["proved"] = proved
                self.assertEqual(which in cargo_rattle.status_lines(report)[0], said)

    def test_it_is_quick_on_a_large_crate(self):
        body = "".join("pub fn f%d(x: u8) -> u8 requires { x < 9 } { x }\n" % i for i in range(3000))
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/main.rt": body})
        started = time.monotonic()
        self.assertEqual(len(self.states()), 3000)
        self.assertLess(time.monotonic() - started, 5.0)

    # --- a verdict counts by the contents of the files, never by their times

    @contextlib.contextmanager
    def on_windows(self):
        """As Windows does it, with the package and the records that are there."""
        shutil.copyfile(self.compiler / "rattle", self.compiler / "rattle.exe")
        with mock.patch.object(cargo_rattle, "IS_WINDOWS", True):
            yield

    def stand(self):
        """A program above a library, proved: what the record tests start from."""
        write_package(self.dir, {
            "app": {"path": ".", "deps": ["std", "base"]},
            "base": {"path": "base", "deps": ["std"]}}, {
            "src/main.rt": "#[total]\nfn main() {}\nfn quiet() {}\n",
            "specs/Lib.antt": "-- specs\n",
            "base/src/lib.rt": "#[total]\npub fn f() {}\n"})
        self.verdict()
        self.assertEqual(self.states()["app::main"], "proved")

    def assert_unproved(self, why):
        report = self.report()
        self.assertEqual(report["summary"]["proved"] + report["summary"]["proved-up-to"], 0, report)
        self.assertIn(why, "\n".join(c["why"] for c in report["crates"]))
        return report

    def test_on_windows_it_says_the_same_and_names_the_target(self):
        os.environ[cargo_rattle.RECORD_HOME_ENV] = str(self.tmp / "records")  # else each system has its own place
        self.stand()
        on_linux = self.report()
        with self.on_windows():
            self.assertEqual(self.report(), on_linux)
            self.assertIn("proof target: x86_64-linux", self.status())
        self.assertGreater(on_linux["summary"]["proved"], 0)

    def test_only_legacy_or_matching_proof_targets_count(self):
        self.stand()
        record = self.stored_record()
        self.assertEqual(record.pop("target"), "x86_64-linux")
        self.keep(record)
        self.assertGreater(self.proved_count(), 0)
        for target in ("arm64-macos", "x86_64-windows", None):
            self.keep(dict(record, target=target))
            self.assert_unproved("expected target x86_64-linux")

    def test_prove_records_the_sum_of_what_it_read_and_of_its_tools(self):
        self.stand()
        record = self.stored_record()
        self.assertEqual(record["target"], "x86_64-linux")
        self.assertEqual(json.loads((self.dir / "target/prove/record.json").read_text(encoding="utf-8")), record)
        entry = record["programs"]["app"]
        self.assertEqual(sorted(entry["files"]), ["app:specs/Lib.antt", "app:src/main.rt",
                                                  "base:src/lib.rt"])
        self.assertEqual(entry["files"]["app:src/main.rt"], hashlib.sha256(
            (self.dir / "src/main.rt").read_bytes()).hexdigest())
        self.assertEqual(entry["verdict"], hashlib.sha256(
            (self.dir / "target/prove/bin/app").read_bytes()).hexdigest())
        self.assertEqual(sorted(entry["crates"]), ["app", "base"])
        self.assertIn("manifest:Rattle.json", entry["manifests"])
        self.assertEqual(record["compiler_sha256"], hashlib.sha256(
            (self.compiler / cargo_rattle.compiler_names()[0]).read_bytes()).hexdigest())
        self.assertEqual(record["kit_sha256"], hashlib.sha256(
            (self.kit / "KIT.json").read_bytes()).hexdigest())

    def test_no_record_is_written_unless_every_verdict_exists(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/main.rt": "fn main() {}\n"})
        self.exec.fail_on = "verdict"
        code, _, _ = self.prove(self.dir)
        self.assertNotEqual(code, 0)
        self.assertFalse((self.dir / "target/prove/record.json").exists())
        self.assertFalse(self.stored() and self.stored().exists())
        seen = []
        self.exec.fail_on = None
        self.exec.after = lambda n: seen.append((self.dir / "target/prove/record.json").exists())
        self.verdict()
        self.assertEqual(seen, [False] * 5)
        self.assertTrue((self.dir / "target/prove/record.json").is_file())

    def test_a_source_edited_with_its_old_time_restored_is_unproved(self):
        self.stand()
        verdict_time = (self.dir / "target/prove/bin/app").stat().st_mtime_ns
        path = self.edit("src/main.rt", "#[total]\nfn main() { loop {} }\nfn quiet() {}\n")
        self.assertLess(path.stat().st_mtime_ns, verdict_time)
        self.assert_unproved("`src/main.rt` of the crate `app` changed after the proof")

    def test_an_edit_in_the_same_tick_as_the_verdict_is_unproved(self):
        self.stand()
        verdict = (self.dir / "target/prove/bin/app").stat()
        path = self.edit("src/main.rt", "#[total]\nfn main() { loop {} }\n", keep_time=False)
        os.utime(path, ns=(verdict.st_atime_ns, verdict.st_mtime_ns))
        self.assert_unproved("`src/main.rt` of the crate `app` changed")

    def test_a_dependency_edited_is_unproved_whatever_its_time(self):
        self.stand()
        self.edit("base/src/lib.rt", "#[total]\npub fn f() { loop {} }\n")
        report = self.assert_unproved("`src/lib.rt` of the crate `base` changed")
        self.assertIn("the program `app` over it", report["crates"][0]["why"])

    def test_a_file_added_is_unproved(self):
        self.stand()
        self.edit("proofs/Extra.antt", "-- a proof\n")
        self.assert_unproved("`proofs/Extra.antt` of the crate `app` was added")

    def test_a_file_removed_is_unproved(self):
        self.stand()
        (self.dir / "specs/Lib.antt").unlink()
        self.assert_unproved("`specs/Lib.antt` of the crate `app` was removed")

    def test_a_manifest_edited_is_unproved(self):
        self.stand()
        manifest = json.loads((self.dir / "Rattle.json").read_text(encoding="utf-8"))
        manifest["crates"]["app"]["large"] = True  # a setting that `prove` takes, but that it did not have
        before = (self.dir / "Rattle.json").stat()
        (self.dir / "Rattle.json").write_text(json.dumps(manifest), encoding="utf-8")
        os.utime(self.dir / "Rattle.json", ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assert_unproved("`Rattle.json` changed after the proof")

    def test_a_folder_that_linux_does_not_find_any_more_is_unproved(self):
        """A disk that ignores case still finds `proofs` once it is `Proofs`, and the same bytes in it."""
        self.stand()
        for folder, part in ((self.dir, "Rattle.json"), (self.dir, "src"), (self.dir / "base", "src")):
            with self.subTest(part), mock.patch.object(cargo_rattle, "_ignores_case", lambda path: True):
                with mock.patch.object(cargo_rattle, "_under_another_name", lambda here, written: (Path(here), written) == (folder, part)):
                    self.assert_unproved("`%s` from %s leads to" % (part, folder))
                self.assertGreater(self.proved_count(), 0)

    def test_a_folder_in_other_letters_is_unproved(self):
        for was, now in (("src", "Src"), ("specs", "SPECS"), ("base/src", "base/SRC"), ("base", "Base")):
            with self.subTest(now):
                shutil.rmtree(self.dir)
                self.dir.mkdir()
                self.stand()
                os.rename(self.dir / was, self.dir / now)
                if not (self.dir / was).exists():
                    self.skipTest("this disk tells the letters apart")
                with mock.patch.object(cargo_rattle, "_ignores_case", lambda path: True):
                    self.assert_unproved("does not get there by it")

    def test_an_edit_while_prove_runs_gives_no_verdict_and_stays_unproved(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/main.rt": "#[total]\nfn main() {}\n"})
        self.exec.after = lambda n: n == 2 and (self.dir / "src/main.rt").write_text(
            "#[total]\nfn main() { loop {} }\n", encoding="utf-8")
        code, _, err = self.prove(self.dir)  # the proof read a copy: it would speak of text that is gone
        self.assertEqual(code, 4, err)
        self.assertIn("src/main.rt changed while the proof ran", err)
        self.assertNotIn("proved", self.states().values())

    def test_touching_or_copying_with_other_times_changes_nothing(self):
        self.stand()
        future = time.time() + 3600
        for rel in ("src/main.rt", "specs/Lib.antt", "base/src/lib.rt", "Rattle.json"):
            os.utime(self.dir / rel, (future, future))
        self.assertEqual(self.states()["app::main"], "proved")

    def test_a_compiler_replaced_after_the_proof_is_unproved(self):
        self.stand()
        exe = self.compiler / cargo_rattle.compiler_names()[0]
        exe.write_bytes(b"another compiler")
        seal(self.compiler)  # a kit that is made for this one: whole, and still not the one that proved
        self.assert_unproved("is not the one that proved it")

    def test_a_compiler_of_the_same_size_and_time_but_other_bytes_is_unproved(self):
        self.stand()
        exe = self.compiler / cargo_rattle.compiler_names()[0]
        was = exe.stat()
        data = exe.read_bytes()
        self.assertNotEqual(data, bytes(reversed(data)))
        exe.write_bytes(bytes(reversed(data)))
        self.assertEqual(exe.stat().st_size, was.st_size)
        os.utime(exe, ns=(was.st_atime_ns, was.st_mtime_ns))
        seal(self.compiler)  # a kit that is made for this one: whole, and still not the one that proved
        os.utime(exe, ns=(was.st_atime_ns, was.st_mtime_ns))
        self.assertEqual(exe.stat().st_mtime_ns, was.st_mtime_ns)
        self.assert_unproved("is not the one that proved it")

    def test_a_proof_kit_replaced_after_the_proof_is_unproved(self):
        self.stand()
        (self.kit / "prebuilt/library/core/core.contracts").write_bytes(b"another contract")
        seal(self.compiler)
        self.assert_unproved("proof kit")

    def test_a_proof_kit_with_a_file_changed_is_not_taken_on_its_listing(self):
        self.stand()
        (self.kit / "prebuilt/library/core/core.contracts").write_bytes(b"another contract")
        self.assert_unproved("cannot be used")

    def test_no_compiler_to_check_against_means_unproved(self):
        self.stand()
        code, out, err = run_cargo_rattle("status", "--json", "--manifest-path", str(self.dir / "Rattle.json"))
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["summary"]["proved"], 0)
        self.assertIn("no compiler was found", report["crates"][-1]["why"])

    def test_a_record_cut_short_or_damaged_or_missing_is_unproved(self):
        self.stand()
        file = self.stored()
        whole = file.read_bytes()
        for broken in (whole[:len(whole) // 2], b"", b"[]", b"{}", whole.replace(b'"format": 1', b'"format": 2'),
                       whole.replace(b'"verdict"', b'"verdit"'), b"\xff\xfe"):
            self.put(file, broken)
            self.assert_unproved("damaged, cut short")
        file.unlink()
        self.assert_unproved("not proved here: run `cargo rattle prove`")
        self.put(file, whole)
        self.assertEqual(self.states()["app::main"], "proved")

    def test_a_record_with_a_sum_cut_short_is_damaged(self):
        self.stand()
        record = self.stored_record()
        record["programs"]["app"]["files"]["app:src/main.rt"] = record["programs"]["app"]["files"]["app:src/main.rt"][:30]
        self.keep(record)
        self.assert_unproved("damaged, cut short")

    # --- what `status` believes is kept in the user's folder, never in the project

    def forge_clone(self):
        """The attack: a proof of one text, then a copy of the project with its `target/` whose source says
        something else and whose record has the right sums of its own files. Returns the clone's folder."""
        self.stand()
        clone = self.work / "clone"
        shutil.copytree(self.dir, clone)
        text = "#[total]\nfn main() { loop {} }\nfn quiet() {}\n"
        (clone / "src/main.rt").write_bytes(text.encode())
        file = clone / "target/prove/record.json"
        record = json.loads(file.read_text(encoding="utf-8"))
        record["programs"]["app"]["files"]["app:src/main.rt"] = hashlib.sha256(text.encode()).hexdigest()
        file.write_text(json.dumps(record), encoding="utf-8")
        return clone

    def status_of(self, folder, *argv):
        code, out, err = run_cargo_rattle("status", "--json", "--manifest-path", str(Path(folder) / "Rattle.json"),
                                          "--compiler", str(self.compiler), *argv)
        self.assertEqual(code, 0, err)
        return json.loads(out)

    def says_not_proved_here(self, folder):
        report = self.status_of(folder)
        self.assertEqual(report["summary"]["proved"] + report["summary"]["proved-up-to"], 0, report)
        self.assertIn(cargo_rattle.NOT_PROVED_HERE, "\n".join(c["why"] for c in report["crates"]))

    def test_a_record_that_the_project_brings_never_counts(self):
        clone = self.forge_clone()
        self.says_not_proved_here(clone)

    def test_a_copy_of_the_project_with_its_record_is_not_proved_here(self):
        self.stand()
        clone = self.work / "copy"
        shutil.copytree(self.dir, clone)
        self.says_not_proved_here(clone)
        self.assertEqual(self.states()["app::main"], "proved")  # the original still stands

    def test_a_project_moved_to_another_path_is_not_proved_here(self):
        self.stand()
        moved = self.work / "moved"
        self.dir.rename(moved)
        self.says_not_proved_here(moved)

    def test_a_kept_record_copied_from_another_project_is_refused(self):
        self.stand()
        clone = self.work / "clone"
        shutil.copytree(self.dir, clone)
        folder, _ = cargo_rattle._record_folder(self.project_of(self.dir))
        theirs = folder / cargo_rattle._record_name(cargo_rattle._project_key(clone))
        self.put(theirs, self.stored().read_bytes())
        report = self.status_of(clone)
        self.assertEqual(report["summary"]["proved"], 0, report)
        self.assertIn("not this project's", "\n".join(c["why"] for c in report["crates"]))

    def test_a_kept_record_edited_by_hand_is_refused(self):
        self.stand()
        file = self.stored()
        data = json.loads(file.read_text(encoding="utf-8"))
        data["record"]["programs"]["app"]["files"]["app:src/main.rt"] = "0" * 64
        self.put(file, json.dumps(data).encode())
        self.assert_unproved("not this project's")

    def test_the_kept_record_is_private_to_the_user(self):
        self.stand()
        if hasattr(os, "geteuid"):
            self.assertEqual(self.stored().parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(self.stored().stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.stored().parent.name, "proved")

    def test_a_link_in_the_users_folder_is_refused(self):
        self.stand()
        file = self.stored()
        copy = file.with_name("elsewhere")
        self.put(copy, file.read_bytes())
        file.unlink()
        try:
            file.symlink_to(copy)
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        self.assert_unproved("is a link or not a plain file")
        file.unlink()
        copy.rename(file)
        self.assertEqual(self.states()["app::main"], "proved")
        folder = file.parent
        real = folder.with_name("real")
        folder.rename(real)
        folder.symlink_to(real, target_is_directory=True)
        self.assert_unproved("is a link or not a plain folder")

    @unittest.skipUnless(hasattr(os, "geteuid"), "owners and modes are those of POSIX")
    def test_a_record_of_another_user_or_open_to_writes_is_refused(self):
        self.stand()
        file = self.stored()
        with mock.patch.object(os, "geteuid", return_value=os.geteuid() + 1):
            self.assert_unproved("belongs to another user")
        os.chmod(file, 0o666)
        self.assert_unproved("can be written by others")
        os.chmod(file, 0o600)
        os.chmod(file.parent, 0o777)
        self.assert_unproved("can be written by others")
        os.chmod(file.parent, 0o700)
        self.assertEqual(self.states()["app::main"], "proved")

    def test_a_folder_of_records_that_leads_into_the_project_is_never_used(self):
        self.stand()
        inside = self.dir / "target" / "home"
        with mock.patch.dict(os.environ, {"CARGO_RATTLE_HOME": str(inside)}):
            code, _, err = self.prove(self.dir)
            self.assertEqual(code, 0, err)
            self.assertIn("leads into the project", err)
            self.assertFalse(inside.exists())
            self.assert_unproved("leads into the project")
        with mock.patch.dict(os.environ, {"CARGO_RATTLE_HOME": "relative/home"}):
            self.assert_unproved("not an absolute path")

    def test_a_named_folder_keeps_the_proof_across_jobs(self):
        home = self.tmp / "ci-home"
        with mock.patch.dict(os.environ, {"CARGO_RATTLE_HOME": str(home)}):
            self.stand()
            self.assertTrue((home / "proved").is_dir())
            self.assertEqual(self.states()["app::main"], "proved")
        self.assert_unproved(cargo_rattle.NOT_PROVED_HERE)  # the default folder holds no record of it

    def test_a_proof_that_stops_leaves_no_old_record_standing(self):
        self.stand()
        self.edit("src/main.rt", "#[total]\nfn main() {}\nfn quiet() {}\n// more\n", keep_time=False)
        self.exec.fail_on = "verdict"
        code, _, _ = self.prove(self.dir)
        self.assertNotEqual(code, 0)
        self.assertFalse(self.stored().exists())
        self.assert_unproved(cargo_rattle.NOT_PROVED_HERE)

    def test_the_folder_is_taken_from_the_system_and_windows_paths_are_one_key(self):
        import ntpath
        folder = self.tmp / "Proj"
        self.assertEqual(cargo_rattle._project_key(folder, ntpath.normcase),
                         cargo_rattle._project_key(Path(str(folder).upper()), ntpath.normcase))
        self.assertNotEqual(cargo_rattle._project_key(folder), cargo_rattle._project_key(self.tmp / "Proj2"))
        env = {"XDG_CACHE_HOME": str(self.tmp / "xdg"), "LOCALAPPDATA": str(self.tmp / "local")}
        project = self.project_of(self.work / "p")
        with mock.patch.dict(os.environ, env):
            with mock.patch.object(cargo_rattle, "IS_WINDOWS", True):
                self.assertIsNone(cargo_rattle._keep_record(project, {}))
                self.assertTrue((self.tmp / "local" / "cargo-rattle" / "proved").is_dir())
            with mock.patch.object(cargo_rattle, "IS_WINDOWS", False):
                self.assertIsNone(cargo_rattle._keep_record(project, {}))
                self.assertTrue((self.tmp / "xdg" / "cargo-rattle" / "proved").is_dir())
        self.assertEqual(cargo_rattle._record_folder(project), (None, cargo_rattle.NOT_PROVED_HERE))

    def test_a_compiler_that_the_project_names_is_not_taken_for_the_one_that_proved(self):
        self.stand()
        other = make_compiler(self.tmp / "other-compiler")
        exe = other / cargo_rattle.compiler_names()[0]
        exe.write_bytes(exe.read_bytes() + b"\n# another compiler\n")
        make_kit(other)
        with mock.patch.dict(os.environ, {"RATTLE_COMPILER": str(other)}):
            code, out, err = run_cargo_rattle("status", "--json", "--manifest-path", str(self.dir / "Rattle.json"))
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        self.assertEqual(report["summary"]["proved"], 0, report)
        self.assertIn("is not the one that proved it", "\n".join(c["why"] for c in report["crates"]))

    def test_a_source_saved_while_the_proof_runs_is_refused_and_nothing_is_recorded_as_proved(self):
        old = b"#[total]\nfn main() {}\n"
        for step in (1, 2, 4):  # from the first step to the last one
            with self.subTest(step=step):
                shutil.rmtree(self.dir, ignore_errors=True)
                self.dir.mkdir()
                self.exec.calls.clear()
                write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/main.rt": old.decode()})
                (self.dir / "src/main.rt").write_bytes(old)
                self.exec.after = lambda n: n == step and (self.dir / "src/main.rt").write_bytes(
                    b"#[total]\nfn main() { loop {} }\n")
                code, _, err = self.prove(self.dir)
                self.exec.after = None
                self.assertNotEqual((self.dir / "src/main.rt").read_bytes(), old)  # it was saved in the proof
                self.assertEqual(code, 4, err)  # the proof refuses: a file changed while it ran
                self.assertIn("changed while the proof ran", err)
                stored = self.stored()
                self.assertFalse(stored and stored.exists())  # nothing is kept as proved
                self.assert_unproved(cargo_rattle.NOT_PROVED_HERE)

    def test_a_manifest_saved_after_it_was_read_is_recorded_as_it_was_read(self):
        self.stand()
        manifest = self.dir / "Rattle.json"
        read = manifest.read_bytes()
        saved = []

        def save(project):  # the proof has read the manifest; now it is saved again, with another text
            manifest.write_bytes(read + b"\n\n")
            saved.append(True)

        with mock.patch.object(cargo_rattle, "_forget_record", save):
            self.verdict()
        self.assertTrue(saved)
        sums = self.stored_record()["programs"]["app"]["manifests"]
        self.assertEqual(sums["manifest:Rattle.json"], hashlib.sha256(read).hexdigest())
        self.assert_unproved("`Rattle.json` changed after the proof")

    def test_without_a_home_folder_the_proof_stands_and_status_says_why(self):
        with mock.patch.object(Path, "home", side_effect=RuntimeError("Could not determine home directory.")):
            write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/main.rt": "#[total]\nfn main() {}\n"})
            code, out, err = self.prove(self.dir)
            self.assertEqual(code, 0, err)
            self.assertNotIn("Traceback", err)
            self.assertIn("has no place to remember this proof", err)
            self.assertIn("CARGO_RATTLE_HOME", err)
            self.assertTrue((self.dir / "target/prove/bin/app").is_file())
            report = self.status_of(self.dir)
            self.assertEqual(report["summary"]["proved"], 0, report)
            why = "\n".join(c["why"] for c in report["crates"])
            self.assertIn("not proved here", why)
            self.assertIn("no home folder", why)
        with mock.patch.dict(os.environ, {"CARGO_RATTLE_HOME": str(self.tmp / "named")}):
            self.assertEqual(self.prove(self.dir)[0], 0)  # one folder named by the user is enough
            self.assertEqual(self.states()["app::main"], "proved")

    def test_a_record_without_features_stands_for_no_features_only(self):
        self.stand()
        file = self.dir / "target/prove/record.json"
        record = json.loads(file.read_text(encoding="utf-8"))
        del record["programs"]["app"]["features"]
        file.write_text(json.dumps(record), encoding="utf-8")
        self.assertEqual(self.states()["app::main"], "proved")
        manifest = self.dir / "Rattle.json"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["features"] = {"default": ["fast"], "fast": []}
        manifest.write_text(json.dumps(data), encoding="utf-8")
        # the manifest is one of the proved files, so write its new sum into the old record
        for key in list(record["programs"]["app"]["manifests"]):
            path = self.dir / "Rattle.json"
            if key.endswith("Rattle.json"):
                record["programs"]["app"]["manifests"][key] = cargo_rattle._hash_file(path)
        file.write_text(json.dumps(record), encoding="utf-8")
        self.assert_unproved("the features of `app` differ")

    def test_a_verdict_file_replaced_is_unproved(self):
        self.stand()
        (self.dir / "target/prove/bin/app").write_bytes(b"not the verdict")
        self.assert_unproved("is not the verdict that the proof made")

    def test_a_record_of_another_program_does_not_cover_this_one(self):
        self.stand()
        record = self.stored_record()
        record["programs"]["other"] = record["programs"].pop("app")
        self.keep(record)
        self.assert_unproved("made no verdict of this program")

    def test_the_build_summary_counts_what_the_record_vouches_for(self):
        self.stand()
        args = type("Args", (), {"manifest_path": str(self.dir / "Rattle.json"), "target_dir": None,
                                 "compiler": str(self.compiler)})()
        project = cargo_rattle.load_project(args)
        lines = cargo_rattle.status_lines(cargo_rattle.status_report(project, self.dir / "target",
                                                                     compiler=args.compiler))
        self.assertIn(": 2 proved by", lines[0])
        self.edit("src/main.rt", "#[total]\nfn main() { loop {} }\n")
        lines = cargo_rattle.status_lines(cargo_rattle.status_report(project, self.dir / "target",
                                                                     compiler=args.compiler))
        self.assertIn(": 0 proved by", lines[0])

    # --- `proved` comes only from what the proof names

    GOOD = "#[total]\nfn good() -> u8 ensures { result \u2261 1 } { 1 }\n"

    def trap(self, files, exports="scan"):
        """A program of src/main.rt with `good` and FILES, proved with a theorem step that names EXPORTS
        (a list as the real compiler wrote it, or None for no list). Returns {function: state}."""
        crate = {"app": {"path": ".", "deps": ["std"]}}
        write_package(self.dir, crate, dict({"src/main.rt": self.GOOD + "#[unconfined]\nfn main() {}\n"}, **files))
        if exports != "scan":
            self.exec.exports = {"app": exports}
        self.verdict()
        return self.states()

    def test_a_function_under_a_module_file_with_cfg_that_is_off_is_not_compiled(self):
        # real run: the proof named `good` and `main` only, and the false `total` of `ghostly` was never seen
        states = self.trap({"src/main.rt": self.GOOD + "mod m;\n#[unconfined]\nfn main() {}\n",
                            "src/m.rs": "#![cfg(any())]\n#[total]\npub fn ghostly() { loop {} }\n"},
                           ["good", "main", "main-string-0"])
        self.assertEqual(states, {"app::good": "proved", "app::main": "no-contract",
                                  "app::m::ghostly": "not-compiled"})
        self.assertIn("1 not compiled", self.status())

    def test_cfg_on_a_function_cfg_attr_and_twins_are_never_proved(self):
        states = self.trap({"src/main.rt": self.GOOD + "mod m;\n#[unconfined]\nfn main() {}\n",
                            "src/m.rs": "#[cfg(any())]\npub fn off() { loop {} }\n"
                                        "#[cfg_attr(any(), inline)]\npub fn attr() {}\n"
                                        "#[cfg(any())]\n#[total]\npub fn twin() { loop {} }\n"
                                        "#[cfg(not(any()))]\npub fn twin() {}\n"},
                           ["good", "main", "m-attr", "m-twin"])
        self.assertEqual(states["app::m::off"], "not-compiled")
        self.assertEqual(states["app::good"], "proved")
        report = self.report()
        notes = {f["name"]: f["notes"] for c in report["crates"] for f in c["functions"]}
        self.assertTrue(any("cfg_attr" in n for n in notes["app::m::attr"]), notes)
        twins = [f for c in report["crates"] for f in c["functions"] if f["name"] == "app::m::twin"]
        self.assertEqual(len(twins), 2)
        for twin in twins:  # which of the two the compiler read is not known
            self.assertNotEqual(twin["state"], "proved")
            self.assertTrue(any("spelled `m-twin` too" in n for n in twin["notes"]), twin)

    def test_a_function_that_the_proof_does_not_name_is_not_proved_whatever_the_scan_says(self):
        states = self.trap({"src/main.rt": self.GOOD + self.GOOD.replace("good", "unseen")
                            + "#[unconfined]\nfn main() {}\n"}, ["good", "main"])
        self.assertEqual(states["app::good"], "proved")
        self.assertEqual(states["app::unseen"], "unproved")
        self.assertIn("the proof names no function `unseen`", self.status())

    def test_with_no_list_from_the_compiler_no_function_is_reported_proved(self):
        states = self.trap({"src/main.rt": self.GOOD + "mod m;\n#[unconfined]\nfn main() {}\n",
                            "src/m.rs": "#[cfg(any())]\npub fn off() {}\n"
                                        "#[cfg(all())]\n#[total]\npub fn enabled() {}\n"}, None)
        self.assertEqual(states["app::good"], "unproved")
        self.assertEqual(states["app::m::off"], "no-contract")
        self.assertEqual(states["app::m::enabled"], "unproved")
        record = self.stored_record()
        self.assertIsNone(record["programs"]["app"]["named"])

    def test_legacy_null_names_are_not_function_proof_evidence(self):
        states = self.trap({"src/main.rt": self.GOOD + "mod m;\n#[unconfined]\nfn main() {}\n",
                            "src/m.rs": "#[cfg(all())]\n#[total]\npub fn enabled() {}\n"},
                           ["good", "main", "m-enabled"])
        self.assertEqual(states["app::good"], "proved")
        self.assertEqual(states["app::m::enabled"], "unproved")
        record = self.stored_record()
        record["programs"]["app"]["named"] = None
        self.keep(record)
        after = self.states()
        self.assertEqual(after["app::good"], "unproved")
        self.assertEqual(after["app::m::enabled"], "unproved")

    def test_split_root_names_reach_the_status_record(self):
        def split(command, cwd, env, what):
            result = self.exec(command, cwd, env, what)
            if command[1] == "theorem" and "--tests" not in command and result[0] == 0:
                crate = command[command.index("--crate-name") + 1]
                if crate == "app":
                    out = Path(command[command.index("--output") + 1])
                    root = cargo_rattle._exports_of(out)
                    own = root.stem + ".piece'4."
                    uses = [{"spelling": n, "pub": True, "of": own + n} for n in ("good", "main", "good")]
                    uses += [{"spelling": "unseen", "pub": True, "of": "Rattle-other-crate-src.piece'4.unseen"}]
                    root.write_bytes(b"--@ interface " + json.dumps({"exports": [], "uses": uses}).encode() + b"\n")
            return result

        with mock.patch.object(cargo_rattle, "_prove_exec", split):
            states = self.trap({"src/main.rt": self.GOOD + self.GOOD.replace("good", "unseen")
                                + "#[unconfined]\nfn main() {}\n"}, ["good", "main"])
        self.assertEqual(states["app::good"], "proved")
        self.assertEqual(states["app::unseen"], "unproved")
        self.assertEqual(self.stored_record()["programs"]["app"]["named"]["app"], ["good", "main"])

    def test_a_path_attribute_is_never_taken_even_when_the_name_is_listed(self):
        states = self.trap({"src/main.rt": self.GOOD + '#[path = "other.rt"]\nmod m;\n'
                            "#[unconfined]\nfn main() {}\n",
                            "src/m.rt": "#[total]\npub fn here() ensures { result \u2261 1 } { 1 }\n"},
                           ["good", "main", "m-here"])
        self.assertEqual(states["app::m::here"], "unproved")
        self.assertIn("path", self.status())

    def test_a_function_that_a_macro_writes_is_not_listed_and_the_crate_says_so(self):
        # real run: the compiler named `made` and `inner-zz`; the scan does not see them, so it says nothing of them
        states = self.trap({"src/main.rt": self.GOOD + "macro_rules! m { () => { fn made() {} } }\nm!();\n"
                            "#[unconfined]\nfn main() {}\n"}, ["good", "main", "made", "inner-zz"])
        self.assertEqual(sorted(states), ["app::good", "app::main"])
        self.assertEqual(self.report()["crates"][0]["macros"], 2)

    def test_a_file_no_mod_names_a_tests_folder_and_a_nested_function_are_not_listed(self):
        states = self.trap({"src/extra.rt": "#[total]\npub fn orphan() { loop {} }\n",
                            "tests/a.rt": "#[total]\nfn in_tests() { loop {} }\n",
                            "src/main.rt": self.GOOD + "fn outer() {\n    #[total]\n    fn nested() {}\n}\n"
                            "#[unconfined]\nfn main() {}\n"},
                           ["good", "main", "outer", "outer-block-1-nested"])
        self.assertEqual(sorted(states), ["app::good", "app::main", "app::outer"])

    def test_a_file_is_named_from_the_folder_of_the_manifest(self):
        files = {"crates/one/src/lib.rt": "mod m;\npub fn one() {}\n", "crates/one/src/m.rt": FOREIGN,
                 "crates/one/src/io.windows.rt": "pub fn f() {}\n", "crates/two/src/lib.rt": "mod gone;\npub fn two() {}\n",
                 "src/main.rt": "fn main() {}\n"}
        write_package(self.dir, {"app": {"path": ".", "deps": ["one", "two", "std"]}, "one": {"path": "crates/one"},
                                 "two": {"path": "crates/two"}}, files)
        report = self.report()
        self.assertEqual({f["name"]: f["file"] for c in report["crates"] for f in c["functions"]}, {
            "app::main": "src/main.rt", "one::one": "crates/one/src/lib.rt", "one::m::getpid": "crates/one/src/m.rt",
            "two::two": "crates/two/src/lib.rt"})
        crates = {c["name"]: c for c in report["crates"]}
        self.assertEqual(crates["one"]["unproved_files"], ["crates/one/src/io.windows.rt"])
        self.assertIn("crates/two/src/lib.rt:1: ", crates["two"]["problems"][0])
        self.assertEqual([a["file"] for a in report["assumptions"]], ["crates/one/src/m.rt"])
        text = self.status()
        for place in ("one::one  crates/one/src/lib.rt:2", "crates/one/src/io.windows.rt (file for",
                      "(crates/one/src/m.rt:2, extern", "not read: crates/two/src/lib.rt:1"):
            self.assertIn(place, text)

    def test_watch_finds_the_functions_of_a_crate_with_a_folder_of_its_own(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["one", "std"]}, "one": {"path": "crates/one"}},
                      {"crates/one/src/lib.rt": "pub fn one() {}\n", "src/main.rt": "fn main() {}\n"})
        project = cargo_rattle.load_project(argparse.Namespace(manifest_path=str(self.dir / "Rattle.json"), package=None))
        hashes = cargo_rattle._function_hashes(project, self.report())
        self.assertEqual(sorted(hashes), ["app::main", "one::one"])

    def test_a_file_of_a_package_elsewhere_has_its_whole_path(self):
        write_package(self.dir.parent / "dep", {"dep": {"path": "."}}, {"src/lib.rt": "pub fn f() {}\n"})
        write_package(self.dir, {"app": {"path": ".", "deps": ["dep", "std"]}}, {"src/main.rt": "fn main() {}\n"})
        for folder, change in ((self.dir.parent / "dep", {"name": "dep"}),
                               (self.dir, {"packages": {"dep": {"version": "0.1.0", "path": "../dep"}}})):
            data = json.loads((folder / "Rattle.json").read_text(encoding="utf-8"))
            (folder / "Rattle.json").write_text(json.dumps({**data, **change}), encoding="utf-8")
        report = json.loads(self.status("--json", "--all"))
        files = {f["name"]: f["file"] for c in report["crates"] for f in c["functions"]}
        self.assertEqual(files["app::main"], "src/main.rt")
        self.assertTrue(Path(files["dep::f"]).samefile(self.dir.parent / "dep" / "src" / "lib.rt"), files)

    def test_a_trait_method_with_and_without_an_override_an_unused_impl_and_an_uncalled_generic(self):
        # real run: all of these were named, and a wrong override or a false generic contract was refused
        text = (self.GOOD + "mod inner {\n    #[total]\n    pub fn one() -> u8 ensures { result \u2261 1 } { 1 }\n}\n"
                "trait Tr {\n    #[total]\n    fn dflt(&self) -> u8 ensures { result \u2261 1 } { 1 }\n"
                "    #[total]\n    fn over(&self) -> u8 ensures { result \u2261 1 } { 1 }\n}\n"
                "struct Used;\nstruct Never;\nimpl Tr for Used {\n    fn over(&self) -> u8 { 1 }\n}\n"
                "impl Never {\n    #[total]\n    fn lonely(&self) -> u8 ensures { result \u2261 3 } { 3 }\n}\n"
                "#[total]\nfn generic<T>(x: T) -> T ensures { result \u2261 x } { x }\n"
                "#[unconfined]\nfn main() {}\n")
        states = self.trap({"src/main.rt": text}, ["Tr-dflt", "Tr-over", "generic", "good", "impl-Never-lonely",
                                                    "impl-Tr-for-Used-over", "inner-one", "main"])
        self.assertEqual(states, {
            "app::good": "proved", "app::inner::one": "proved", "app::Tr::dflt": "proved",
            "app::Tr::over": "proved", "app::Used::over": "no-contract", "app::Never::lonely": "proved",
            "app::generic": "proved", "app::main": "no-contract"})
        notes = {f["name"]: f["notes"] for c in self.report()["crates"] for f in c["functions"]}
        self.assertIn("trait's impl", " ".join(notes["app::Used::over"]))

    def test_impl_spellings_match_compiler_for_lifetimes_generics_paths_levels_and_duplicates(self):
        # Matches `rattle/compiler/resolve/src/collect/impl_name.rt` and `fresh_path`:
        # lifetimes, generic/const params, trait paths, `as Name`, `where`/`logic` clauses,
        # `level` argument elision, polarity `!`, and repeated impl headers in one module.
        cases = [
            (["impl", "<", "'", "a", ">", "Parser", "<", "'", "a", ">"], "impl-Parser-a"),
            (["impl", "<", "T", ">", "Boxed", "<", "T", ">", "where", "T", ":", "Copy"], "impl-Boxed-T"),
            (["impl", "<", "T", ",", "const", "N", ":", "usize", ">", "Drop", "for", "[", "T", ";", "N", "]"],
             "impl-Drop-for-T-N"),
            (["impl", "crate", "::", "fmt", "::", "Debug", "for", "Declined"],
             "impl-crate-fmt-Debug-for-Declined"),
            (["impl", "Ord", "for", "Point", "as", "ByX", "where", "Point", ":", "Copy"],
             "impl-Ord-for-Point-as-ByX"),
            (["impl", "<", "level", "a", ",", "level", "b", ">", "Has", "for", "Two", "<", "a", ",", "b", ">",
              "where", "b", ">=", "a", "+", "1"], "impl-Has-for-Two"),
            (["impl", "<", "level", "l", ",", "T", ">", "Owns", "for", "Owner", "<", "T", ">", "logic", "l"],
             "impl-Owns-for-Owner-T"),
            (["impl", "<", "level", "r#type", ">", "Tr", "<", "r#type", ">", "for", "Cell"], "impl-Tr-for-Cell"),
            (["impl", "<", "T", ">", "Owns", "<", "T", ">", "logic", "r#type"], "impl-Owns-T"),
            (["impl", "<", "'", "a", ",", "level", "m", ",", "T", ">", "Drop", "<", "m", ">", "for",
              "MutSlice", "<", "'", "a", ",", "T", ">"], "impl-Drop-for-MutSlice-a-T"),
            (["impl", "!", "Send", "for", "Cell"], "impl-Send-for-Cell"),
            (["impl", "&", "'", "_", "Foo"], "impl-Foo"),
        ]
        for head, expected in cases:
            with self.subTest(head=head):
                self.assertEqual(cargo_rattle._impl_spelling(head), expected)

        text = (
            self.GOOD
            + "mod inner {\n"
            + "    pub struct Parser<'a> { pub bytes: &'a [u8] }\n"
            + "    impl<'a> Parser<'a> {\n"
            + "        #[total]\n"
            + "        pub fn len(&self) -> usize ensures { result \u2261 0 } { 0 }\n"
            + "    }\n"
            + "    pub struct Pair<T> { pub x: T }\n"
            + "    impl<T> Pair<T> where T: Copy {\n"
            + "        #[total]\n"
            + "        pub fn first(&self) -> T ensures { result \u2261 self.x } { self.x }\n"
            + "    }\n"
            + "    #[cfg(test)]\n"
            + "    impl<T> Pair<T> {\n"
            + "        fn test_only(&self) -> usize { 0 }\n"
            + "    }\n"
            + "    impl<T> Pair<T> {\n"
            + "        #[total]\n"
            + "        pub fn second(&self) -> T ensures { result \u2261 self.x } { self.x }\n"
            + "    }\n"
            + "    pub trait Tr { #[total] fn m(&self) -> u8 ensures { result \u2261 1 } { 1 } }\n"
            + "    impl inner::Tr for Pair<u8> as Custom where u8: Copy {\n"
            + "        fn m(&self) -> u8 { 1 }\n"
            + "    }\n"
            + "}\n"
            + "#[unconfined]\nfn main() {}\n"
        )
        states = self.trap(
            {"src/main.rt": text},
            [
                "good",
                "main",
                "inner-impl-Parser-a-len",
                "inner-impl-Pair-T-first",
                "inner-impl-Pair-T-2-second",
                "inner-Tr-m",
                "inner-impl-inner-Tr-for-Pair-u8-as-Custom-m",
            ],
        )
        self.assertEqual(
            states,
            {
                "app::good": "proved",
                "app::main": "no-contract",
                "app::inner::Parser::len": "proved",
                "app::inner::Pair::first": "proved",
                "app::inner::Pair::second": "proved",
                "app::inner::Tr::m": "proved",
                "app::inner::Pair::m": "no-contract",
            },
        )
        # Missing the `-a` suffix must NOT falsely claim `proved`.
        stale = self.trap(
            {"src/main.rt": text},
            ["good", "main", "inner-impl-Parser-len"],
        )
        self.assertEqual(stale["app::inner::Parser::len"], "unproved")

    def numbered(self, between, first, listed):
        """The states of the two `len`s of `impl Foo<u8>` and `impl Foo<(u8,)>`, with FIRST before them."""
        method = "{ #[total] pub fn len(&self) -> u8 ensures { result \u2261 0 } { 0 } }\n"
        text = (self.GOOD + "pub struct Foo<T> { x: T }\n" + between + first
                + "impl Foo<u8> " + method + "impl Foo<(u8,)> " + method + "#[unconfined]\nfn main() {}\n")
        self.trap({"src/main.rt": text}, ["good", "main"] + listed)
        return [f["state"] for c in self.report()["crates"] for f in c["functions"] if f["name"].endswith("::len")]

    def test_an_impl_under_a_cfg_leaves_the_numbers_of_its_spelling_open(self):
        states = self.numbered("", '#[cfg(feature = "wide")]\nimpl Foo<&u8> {}\n', ["impl-Foo-u8-2-len"])
        self.assertEqual(len(states), 2)
        self.assertNotIn("proved", states)
        both = ["impl-Foo-u8-len", "impl-Foo-u8-2-len"]
        states = self.numbered("", '#[cfg(feature = "wide")]\nimpl Foo<&u8> {}\n', both)
        self.assertNotIn("proved", states)

    def test_a_macro_call_leaves_the_numbers_of_a_repeated_spelling_open(self):
        states = self.numbered("macro_rules! make { () => {} }\n", "make!();\n",
                               ["impl-Foo-u8-len", "impl-Foo-u8-2-len"])
        self.assertEqual(len(states), 2)
        self.assertNotIn("proved", states)

    def test_the_number_of_an_impl_does_not_say_which_of_its_spelling_it_is(self):
        self.assertEqual(self.numbered("", "", ["impl-Foo-u8-len", "impl-Foo-u8-2-len"]), ["proved", "proved"])
        for one in (["impl-Foo-u8-len"], ["impl-Foo-u8-2-len"]):
            self.assertEqual(self.numbered("", "", one), ["unproved", "unproved"])

    def test_the_names_that_the_proof_gave_are_part_of_the_record_and_a_bad_list_is_damage(self):
        self.stand()
        record = self.stored_record()
        self.assertEqual(sorted(record["programs"]["app"]["named"]), ["app", "base"])
        for bad in ("x", {"app": "x"}, {"app": [1]}):
            record["programs"]["app"]["named"] = bad
            self.keep(record)
            self.assert_unproved("damaged, cut short")
        del record["programs"]["app"]["named"]
        self.keep(record)
        self.assert_unproved("damaged, cut short")

    def test_the_compiler_names_what_the_scan_cannot_so_a_listed_name_changes_nothing_else(self):
        # the proof names `ghost`; the scan has no such function: it is never listed as proved
        states = self.trap({}, ["good", "main", "ghost"])
        self.assertEqual(states, {"app::good": "proved", "app::main": "no-contract"})

    # --- the file of a module is the compiler's: children in the folder of the module's name

    FALSE_F = "#[total]\npub fn f() -> u8 ensures { result \u2261 9 } { 1 }\n"
    TRUE_F = "#[total]\npub fn f() -> u8 ensures { result \u2261 1 } { 1 }\n"

    def functions(self):
        return {f["name"]: (f["state"], f["file"]) for c in self.report()["crates"] for f in c["functions"]}

    def main_with(self, line):
        return self.GOOD + line + "\n#[unconfined]\nfn main() {}\n"

    def test_a_module_in_an_inline_module_is_read_from_the_folder_of_its_parent(self):
        # real run: the compiler read src/a/b.rt, and never src/b.rt, which has the false contract
        for names in ("scan", ["good", "main", "a-b-f"]):
            with self.subTest(list=names):
                found = self.trap({"src/main.rt": self.main_with("mod a { pub mod b; }"),
                                   "src/b.rt": self.FALSE_F, "src/a/b.rt": self.TRUE_F}, names)
                self.assertEqual(self.functions()["app::a::b::f"], ("proved", "src/a/b.rt"))

    def test_a_module_with_no_file_where_the_compiler_looks_is_not_read_from_elsewhere(self):
        self.trap({"src/main.rt": self.main_with("mod a { pub mod b; }"), "src/b.rt": self.FALSE_F},
                  ["good", "main"])
        self.assertNotIn("app::a::b::f", self.functions())
        self.assertIn("no file for `mod b;`", self.status())

    def test_there_is_no_mod_rt_and_a_mod_rs_is_read_alone(self):
        self.trap({"src/main.rt": self.main_with("mod m;"), "src/m/mod.rs": "pub fn f() {}\n",
                   "src/m/mod.rt": self.FALSE_F}, ["good", "main", "m-f"])
        self.assertEqual(self.functions()["app::m::f"], ("no-contract", "src/m/mod.rs"))

    def test_the_children_of_a_file_called_lib_are_in_its_own_folder_unless_it_is_the_root(self):
        # real run: src/m/lib/b.rt is read, and src/m/b.rt, with the false contract, is not
        for names in ("scan", ["good", "main", "m-lib-b-f"]):
            with self.subTest(list=names):
                self.trap({"src/main.rt": self.main_with("mod m;"), "src/m.rt": "pub mod lib;\n",
                           "src/m/lib.rt": "pub mod b;\n", "src/m/b.rt": self.FALSE_F,
                           "src/m/lib/b.rt": self.TRUE_F}, names)
                self.assertEqual(self.functions()["app::m::lib::b::f"], ("proved", "src/m/lib/b.rt"))

    def test_a_module_with_two_candidate_files_is_read_from_neither_and_both_are_named(self):
        # real run: the compiler refuses it; here a fixture list is enough
        self.trap({"src/main.rt": self.main_with("mod b;"), "src/b.rt": self.TRUE_F, "src/b/mod.rs": "pub fn g() {}\n"},
                  ["good", "main"])
        self.assertNotIn("app::b::f", self.functions())
        text = self.status()
        self.assertIn("`mod b;` has two files", text)
        self.assertIn("src/b.rt", text)
        self.assertIn("src/b/mod.rs", text)

    def test_a_file_name_of_other_case_is_not_the_modules_file(self):
        with mock.patch.object(cargo_rattle, "_ignores_case", lambda folder: False):  # else `prove` refuses it
            self.trap({"src/main.rt": self.main_with("mod b;"), "src/B.rt": self.FALSE_F}, ["good", "main"])
        self.assertNotIn("app::b::f", self.functions())
        self.assertIn("no file for `mod b;`", self.status())

    def test_a_link_is_not_read_as_the_modules_file(self):
        (self.dir).mkdir(exist_ok=True)
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}},
                      {"src/main.rt": self.main_with("mod b;"), "other.rt": self.FALSE_F})
        try:
            os.symlink(self.dir / "other.rt", self.dir / "src" / "b.rt")
        except (OSError, NotImplementedError):
            self.skipTest("no links here")
        self.assertNotIn("app::b::f", self.functions())

    def test_a_path_attribute_on_a_module_of_a_rs_file_is_not_followed(self):
        self.trap({"src/main.rt": self.main_with("mod m;"), "src/m.rs": '#[path = "x"]\nmod inner {\n    pub mod z;\n}\n',
                   "src/x/z.rs": "pub fn f() {}\n", "src/inner/z.rs": "pub fn f() {}\n"}, ["good", "main"])
        self.assertNotIn("app::m::inner::z::f", self.functions())
        self.assertIn("`mod z;` its folder is not known", self.status())

    def test_with_no_list_a_function_under_an_inner_cfg_test_is_a_test_and_never_proved(self):
        states = self.trap({"src/main.rt": self.main_with("mod b;"), "src/b.rt": "#![cfg(test)]\n" + self.FALSE_F},
                           None)
        self.assertNotIn("app::b::f", states)
        self.assertEqual(self.report()["summary"]["tests"], 1)

    def test_cfg_any_test_or_feature_on_mod_impl_trait_and_inner_is_not_counted_as_tests(self):
        # Regression test for #993: `cfg(any(test, feature = "x"))` can hold in a non-test build,
        # so functions inside must be listed (with doubt from the cfg) instead of counted as tests.
        src_m = (
            '#[cfg(any(test, feature = "x"))]\n'
            "mod checks {\n"
            "    pub fn no_contract(x: u32) -> u32 { x }\n"
            "}\n"
            "pub struct S;\n"
            '#[cfg(any(test, feature = "x"))]\n'
            "impl S {\n"
            "    pub fn helper() -> u32 { 1 }\n"
            "}\n"
            '#[cfg(any(test, feature = "x"))]\n'
            "trait T {\n"
            "    fn default_fn() -> u32 { 2 }\n"
            "}\n"
        )
        src_inner = '#![cfg(any(test, feature = "x"))]\npub fn inner_fn() -> u32 { 3 }\n'
        states = self.trap(
            {
                "src/main.rt": self.main_with("mod m;\nmod inner_mod;"),
                "src/m.rs": src_m,
                "src/inner_mod.rs": src_inner,
            },
            ["good", "main", "m-checks-no_contract", "m-impl-S-helper", "m-T-default_fn", "inner_mod-inner_fn"],
        )
        report = self.report()
        self.assertEqual(report["summary"]["tests"], 0, report)
        for name in (
            "app::m::checks::no_contract",
            "app::m::S::helper",
            "app::m::T::default_fn",
            "app::inner_mod::inner_fn",
        ):
            self.assertIn(name, states, states)
            self.assertEqual(states[name], "no-contract", states)
        notes = {f["name"]: f["notes"] for c in report["crates"] for f in c["functions"]}
        self.assertTrue(any("cfg(any(test," in n for n in notes["app::m::checks::no_contract"]), notes)
        self.assertTrue(any("cfg(any(test," in n for n in notes["app::inner_mod::inner_fn"]), notes)

    def test_a_function_under_a_cfg_test_of_its_own_is_only_for_tests(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/main.rt": (
            "fn main() {}\n"
            "#[cfg(test)]\nfn helper() {}\n"
            "#[cfg(test)]\n#[total]\npub(crate) fn with_a_contract() {}\n"
            "#[cfg(all(test, unix))]\nfn on_unix() {}\n"
            '#[cfg(test)]\nextern "C" fn callback() {}\n'
            "struct S;\nimpl S {\n    #[cfg(test)]\n    fn method() {}\n    fn kept() {}\n}\n"
            "#[cfg(test)]\n#[test]\nfn a_test() {}\n"
            "fn after() {}\n"
            '#[cfg(any(test, feature = "x"))]\nfn either() {}\n'
            "#[cfg(not(test))]\nfn never() {}\n"
            "// #[cfg(test)]\nfn after_a_comment() {}\n"
            "/* #[cfg(test)] */\nfn after_a_block() {}\n"
            'const A: &str = "#[cfg(test)]";\nfn after_a_string() {}\n'
            'const B: &str = r#"#[cfg(test)]"#;\nfn after_a_raw_string() {}\n')})
        listed = ["main", "S::kept", "after", "either", "never", "after_a_comment", "after_a_block", "after_a_string",
                  "after_a_raw_string"]
        self.assertEqual(self.states(), {"app::" + name: "no-contract" for name in listed})
        summary = self.report()["summary"]
        self.assertEqual((summary["tests"], summary["no-contract"], summary["unproved"]), (6, len(listed), 0))
        self.assertIn("\n6 functions only for tests (`#[test]` or `#[cfg(test)]`) are not counted\n", self.status())

    def test_a_trailing_comma_does_not_change_the_cfg_of_a_function(self):
        write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {"src/main.rs": (
            "fn main() {}\n"
            "#[cfg(test,)]\nfn helper() {}\n"
            "#[cfg(all(test, unix),)]\nfn on_unix() {}\n"
            "#[cfg(any(test, unix),)]\nfn either() {}\n"
            "#[cfg(not(test),)]\nfn normal() {}\n")})
        self.assertEqual(set(self.states()), {"app::main", "app::either", "app::normal"})
        self.assertEqual(self.report()["summary"]["tests"], 2)

    def test_a_proved_program_has_nothing_unproved_when_a_helper_of_its_tests_has_a_contract(self):
        # the proof of the program is made without its tests, so its list doesn't name the helper
        states = self.trap({"src/main.rt": self.main_with("#[cfg(test)]\n#[total]\nfn helper() {}")}, ["good", "main"])
        self.assertNotIn("app::helper", states)
        summary = self.report()["summary"]
        self.assertEqual((summary["unproved"], summary["tests"]), (0, 1), states)

    def test_cfg_is_test_only_boolean_combinations(self):
        # `cfg(all(test, ...))` and equivalent forms remain test-only; `any(test, ...)` and
        # non-test or unsatisfiable predicates do not.
        src_m = (
            "#[cfg(all(test, unix))]\n"
            "mod a { pub fn t1() {} }\n"
            "#[cfg(all(test, not(windows)))]\n"
            "mod b { pub fn t2() {} }\n"
            "#[cfg(any(test, all(test, unix)))]\n"
            "mod c { pub fn t3() {} }\n"
            "#[cfg(not(test))]\n"
            "mod d { pub fn non_test1() {} }\n"
            "#[cfg(all(test, not(test)))]\n"
            "mod e { pub fn non_test2() {} }\n"
            '#[cfg(test = "1")]\n'
            "mod f { pub fn non_test3() {} }\n"
            '#[cfg(all(test, feature = r#"x"#))]\n'
            "mod g { pub fn t4() {} }\n"
            '#[cfg(any(test, feature = "x"))]\n'
            "#[total]\n"
            "pub fn standalone_fn() { loop {} }\n"
        )
        states = self.trap(
            {"src/main.rt": self.main_with("mod m;"), "src/m.rs": src_m},
            ["good", "main", "m-standalone_fn"],
        )
        report = self.report()
        self.assertEqual(report["summary"]["tests"], 4, report)
        for test_name in ("app::m::a::t1", "app::m::b::t2", "app::m::c::t3", "app::m::g::t4"):
            self.assertNotIn(test_name, states, states)
        for non_test in ("app::m::d::non_test1", "app::m::e::non_test2", "app::m::f::non_test3"):
            self.assertIn(non_test, states, states)
        # Standalone fn under `cfg(any(test, feature = "x"))` keeps a doubt from `_doubt_of`
        # and is never silently marked proved.
        self.assertEqual(states["app::m::standalone_fn"], "unproved", states)
        notes = {f["name"]: f["notes"] for c in report["crates"] for f in c["functions"]}
        self.assertTrue(any("cfg(any(test," in n for n in notes["app::m::standalone_fn"]), notes)


FOREIGN = 'unsafe extern "C" {\n    safe fn getpid() -> u32;\n}\n'
# the macro's text has no `extern` in front of the block: the call passes it
BY_TOKEN = ('macro_rules! ffi {\n    ($e:tt) => {\n        unsafe $e "C" { safe fn getpid() -> u32; }\n'
            '    };\n}\n')
ANTT = 'ghost { from std.Bool use Bool };\nghost {\n  from std.Bool use true\n{-\n// -} }; '


class CompilerListTests(ProveBase):
    """`prove` asks the compiler what is foreign, and the scan of the source says when it cannot follow a line."""

    def setUp(self):
        super().setUp()
        self.exec = Writer()
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", self.exec)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dir = self.work / "pkg"

    def library(self, files, crates=None):
        write_package(self.dir, crates or {"app": {"path": ".", "deps": ["std"]}}, files)

    def proved(self, *argv):
        code, out, err = self.prove(self.dir, *argv)
        self.assertEqual(code, 0, err)
        return out, err

    def end(self):
        return json.loads(self.proved("--message-format", "json")[0].strip().split("\n")[-1])

    def status(self, *argv):
        code, out, err = run_cargo_rattle("status", "--manifest-path", str(self.dir / "Rattle.json"),
                                          "--compiler", str(self.compiler), *argv)
        self.assertEqual(code, 0, err)
        return out

    def test_a_function_that_only_the_compiler_names_is_taken_on_trust(self):
        self.library({"src/lib.rt": "pub fn f() {}\n"})
        self.exec.foreign = {"app": ["app::hidden"]}
        _, err = self.proved()
        self.assertIn("1 foreign function (app::hidden) is taken on trust", err)
        self.assertIn("`cargo rattle status` does not find all of them in the source", err)
        self.assertNotIn("may be too short", err)
        end = self.end()
        self.assertEqual(end["assumed"], ["app::hidden"])
        self.assertNotIn("assumed_may_lack", end)

    def test_one_that_both_find_is_named_once(self):
        self.library({"src/lib.rt": FOREIGN})
        self.exec.foreign = {"app": ["app::getpid"]}
        _, err = self.proved()
        self.assertIn("1 foreign function (app::getpid)", err)
        self.assertIn("`cargo rattle status` lists them", err)

    def test_one_that_only_the_scan_finds_stays(self):
        self.library({"src/lib.rt": FOREIGN})
        self.assertEqual(self.end()["assumed"], ["app::getpid"])

    def test_without_a_whole_list_the_proof_says_that_it_may_be_too_short(self):
        self.library({"src/lib.rt": "pub fn f() {}\n"})
        for how in ("refused", "nothing", "cut"):
            with self.subTest(how):
                self.exec.list_ends = how
                out, err = self.proved()
                self.assertIn("may be too short: the compiler could not list the foreign functions of `app`", err)
                self.assertTrue(self.end()["assumed_may_lack"])

    def test_the_compiler_is_asked_about_what_is_proved(self):
        self.library({"dep/src/lib.rt": "pub fn f() {}\n", "src/lib.rt": "pub fn g() {}\n"},
                     {"dep": {"path": "dep", "deps": ["std"]}, "app": {"path": ".", "deps": ["std", "dep"]}})
        self.exec.foreign = {"dep": ["dep::a"], "app": ["app::b"]}
        self.assertEqual(self.end()["assumed"], ["dep::a", "app::b"])
        for crate in ("dep", "app"):
            step = next(c for c, _ in self.exec.calls if c[1] == "interface" and c[c.index("--crate-name") + 1] == crate)
            asked = [c for c in self.exec.lists if c[c.index("--crate-name") + 1] == crate]
            self.assertEqual(["--tests" in c for c in asked], [False, True])
            for command in asked:
                self.assertEqual(command[-1], step[-1])  # the same copy of the source
                for flag in ("--interface", "--codegen-interface", "--feature"):
                    self.assertEqual([command[i + 1] for i, w in enumerate(command) if w == flag],
                                     [step[i + 1] for i, w in enumerate(step) if w == flag], flag)

    def test_status_says_that_it_reads_the_source(self):
        self.library({"src/lib.rt": "pub fn f() {}\n"})
        self.assertIn("by reading the source, which can miss some", self.status())
        self.assertEqual(json.loads(self.status("--json"))["assumptions_found_by"], "source scan")

    def names(self, files, crates=None):
        self.library(files, crates)
        report = json.loads(self.status("--json"))
        return [a["name"] for a in report["assumptions"]], report["assumptions_may_lack"]

    def test_the_root_file_that_is_a_module_too_is_read_for_both(self):
        self.assertEqual(self.names({"src/lib.rt": "mod lib;\nmod x;\n", "src/x.rt": "", "src/lib/lib.rt": "",
                                     "src/lib/x.rt": FOREIGN}), (["app::lib::x::getpid"], 0))

    def test_a_line_that_antt_ends_in_is_no_comment(self):
        names, may_lack = self.names({"src/lib.rt": ANTT + 'unsafe extern "C" { safe fn getpid() -> u32; }\n'})
        self.assertTrue(names or may_lack)

    def test_a_mod_on_such_a_line(self):
        names, may_lack = self.names({"src/lib.rt": ANTT + "mod hidden;\n", "src/hidden.rt": FOREIGN})
        self.assertTrue(names or may_lack)

    def test_a_keyword_that_is_passed_to_a_macro_by_a_path_or_in_a_body(self):
        for call in ("crate::ffi!(extern);\n", "dep::ffi!(extern);\n", "fn f() {\n    ffi!(extern);\n}\n",
                     'crate::ffi!(extern "C" x);\n', "crate::ffi!(extern, x);\n"):
            with self.subTest(call):
                self.assertTrue(self.names({"src/lib.rt": BY_TOKEN + call})[1])

    def test_a_mod_that_a_macro_is_given_in_pieces(self):
        for call in ("mk!(mod hidden);", "mk!(mod, hidden);", "mk![mod; hidden];"):
            with self.subTest(call):
                self.assertTrue(self.names({"src/lib.rt": "mod m;\n", "src/m.rs": call + "\n"})[1])

    def test_a_lifetime_and_a_string_are_no_raw_string(self):
        self.assertEqual(cargo_rattle._blank("m!('r\"\\\"\"); x"), "m!('r\"  \"); x")

    def test_the_twin_for_windows_is_read_where_the_compiler_takes_it(self):
        files = {"src/main.rt": "mod ffi;\n", "src/ffi.rt": "pub fn f() {}\n", "src/ffi.windows.rt": FOREIGN}
        for windows, names in ((True, ["app::ffi::getpid"]), (False, [])):
            with self.subTest(windows=windows):
                self.library(files)
                crate = self.project_of_dir()
                found = [f for f in cargo_rattle._scan_crate(crate, self.dir, windows).functions if f.kind == "foreign"]
                self.assertEqual(["::".join(f.path) for f in found], names)

    def project_of_dir(self):
        return type("Crate", (), {"name": "app", "root": self.dir / "src" / "main.rt", "folder": self.dir})()

    def test_ordinary_code_has_no_note(self):
        self.assertEqual(self.names({"src/lib.rt": (
            '// extern "C" { is a block\nuse std::x;\nextern crate core;\npub extern "C" fn f(g: extern "C" fn()) {}\n'
            'fn h() {\n    assert!(1 != (2));\n    println!("a mod b");\n}\n')})[1], 0)


if __name__ == "__main__":
    unittest.main()
