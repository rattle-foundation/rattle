# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""A program can hold the text of a file that is no source: `include_str!`, `include_bytes!` and, in a `.rs` file,
a `#[path]` name one. `prove` has to take it as `build` does, the record has to cover it, so that no verdict stands
for a text that was never proved, and a build with Bazel has to see the same files. A file that no source names
(a note, what an editor leaves) is no part of the proof, and changes nothing.

Run: python3 -m unittest discover -s tests -v
"""

import argparse
import io
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import test_prove
import test_status
from test_build import write
from test_cargo_rattle import SCRIPT, cargo_rattle

REPOSITORY = Path(__file__).resolve().parents[3]
REAL = os.environ.get("RATTLE_COMPILER")
# What the compiler says when a file that `include_str!` names is not where it looks.
NEEDS = ("error: `include_str!` needs a UTF-8 file, and `include_bytes!` any file, inside the folder of the crate's root; "
         "neither can get its path from a macro\n --> %s:2:20\n")
MAIN = 'fn main() {\n    println!("{}", include_str!("notice.txt"));\n}\n'


class Reader(test_status.Writer):
    """The stand-in for the steps, which looks for an included file as the compiler does: beside the source that the
    step was given, which is a copy, and nowhere else."""

    def __call__(self, command, cwd, env, what):
        if command[1] == "interface":
            root = Path(cwd) / command[-1]
            for source in sorted(root.parent.rglob("*.r[st]")):
                for name in re.findall(r'include_str!\("([^"]*)"\)', source.read_text(encoding="utf-8")):
                    if not (source.parent / re.sub(r"\\x(..)", lambda e: chr(int(e[1], 16)), name)).is_file():
                        line = next(l for l in source.read_text(encoding="utf-8").splitlines() if name in l)
                        return 1, "", NEEDS % command[-1] + "  |\n2 | %s\n" % line
        return super().__call__(command, cwd, env, what)


class Included(test_prove.ProveBase):
    """The package is in self.dir, as in `StatusTests`: a verdict is made by `prove` itself."""

    status, report, verdict = (getattr(test_status.StatusTests, name) for name in ("status", "report", "verdict"))
    assert_unproved, watched = test_status.StatusTests.assert_unproved, test_status.StatusTests.watched

    def setUp(self):
        super().setUp()
        self.exec = Reader()
        patcher = mock.patch.object(cargo_rattle, "_prove_exec", self.exec)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.dir = self.work / "pkg"

    def program(self, files, crates=None):
        test_status.write_package(self.dir, crates or {"app": {"path": ".", "deps": ["std"]}}, files)

    def copied(self, crate="app"):
        """What the steps of the crate could read besides its specs and proofs."""
        copy = self.dir / "target/prove/in" / crate
        return {p.relative_to(copy).as_posix() for p in (copy / "src").rglob("*") if p.is_file()}

    def assert_proved(self):
        report = self.report()
        self.assertEqual({c["name"]: c["state"] for c in report["crates"]}["app"], "proved", report["crates"])

    def test_a_program_that_includes_a_text_is_proved(self):
        """The program of issue 701: `build` took it, and `prove` said that the file was not there."""
        self.program({"src/main.rt": MAIN, "src/notice.txt": "hello\n"})
        code, _, err = self.prove(self.dir)
        self.assertEqual(code, 0, err)
        self.assertEqual((self.dir / "target/prove/in/app/src/notice.txt").read_text(encoding="utf-8"), "hello\n")

    def test_every_way_to_name_a_file_is_seen(self):
        files = {"src/main.rs": '#[path = "imp.inc"]\nmod imp;\nmod below;\nfn main() {\n'
                                '    let a = include_str!(r"data/a.txt");\n'
                                '    let b = include_bytes! [ /* four */ "./data/../data/b.bin" ];\n'
                                '    let c = core::include_str!("two words.txt");\n'
                                '    let d = include_str!(r#".hidden"#);\n}\n',
                 "src/below/mod.rs": 'pub const E: &str = include_str!("../e.txt");\n',
                 "src/imp.inc": "pub fn f() {}\n", "src/data/a.txt": "a", "src/data/b.bin": "b", "src/two words.txt": "c",
                 "src/.hidden": "d", "src/e.txt": "e", "src/umlaut-\u00fc.txt": "f",
                 "src/below/more.rs": 'const F: &str = include_str!("../umlaut-\u00fc.txt");\n'}
        self.program(files)
        self.verdict()
        self.assertEqual(self.copied(), set(files))

    def test_included_data_is_copied_byte_for_byte_and_nothing_else_is(self):
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std"], {
            "src/lib.rt": 'const DATA: &str = include_str!("data.txt");\nconst ICON: &[u8] = include_bytes!("images/icon");\n',
            "specs/Lib.antt": "-- the spec\n", "proofs/Lib.antt": "-- the proof\n"})})
        write(pkg / "crates/sift/extra.rt", "fn g() {}\n")
        write(pkg / "crates/sift/notes.antt", "-- x\n")
        write(pkg / "crates/sift/src/data.txt", "hello\n")
        data = pkg / "crates/sift/src/images/icon"
        data.parent.mkdir()
        data.write_bytes(b"\x00\xff")
        self.assertEqual(self.prove(pkg)[0], 0)
        snapshot = pkg / "target/prove/in/sift"
        copied = {p.relative_to(snapshot).as_posix() for p in snapshot.rglob("*") if p.is_file()}
        self.assertEqual(copied, {"src/lib.rt", "src/data.txt", "src/images/icon", "specs/Lib.antt", "proofs/Lib.antt"})
        self.assertEqual((snapshot / "src/images/icon").read_bytes(), data.read_bytes())

    def test_a_file_that_no_source_names_is_no_part_of_the_proof(self):
        """An editor's file that comes and goes, or a note, takes no verdict away and stops no proof."""
        self.program({"src/main.rt": "// see notes.txt\n" + MAIN, "src/notice.txt": "hello\n", "src/notes.txt": "one\n",
                      "src/.main.rt.swp": "x"})

        def edit(number):
            write(self.dir / "src/notes.txt", "saved while step %d runs\n" % number)
        self.exec.after = edit
        self.verdict()
        self.assertEqual(self.copied(), {"src/main.rt", "src/notice.txt"})
        (self.dir / "src/.main.rt.swp").unlink()
        write(self.dir / "src/README.md", "new\n")
        self.assert_proved()

    def test_a_verdict_does_not_outlive_an_included_file(self):
        self.program({"src/main.rt": MAIN, "src/notice.txt": ""})
        notice = self.dir / "src/notice.txt"
        notice.write_bytes(b"hello\n")  # the same bytes on every system, here and below
        self.verdict()
        self.assert_proved()
        write(notice, "other\n")
        self.assert_unproved("`src/notice.txt` of the crate `app` changed after the proof")
        notice.write_bytes(b"hello\n")  # the control: it counts by its contents
        self.assert_proved()
        notice.unlink()
        self.assert_unproved("`src/notice.txt` of the crate `app` was removed after the proof")

    def test_a_file_that_a_source_names_and_that_comes_later_takes_the_verdict_away(self):
        """The call is under a `cfg` that is off, so the proof stands without the file. With it, nobody has asked."""
        self.program({"src/main.rt": '#[cfg(test)]\nconst A: &[u8] = include_bytes!("later.bin");\nfn main() {}\n'})
        self.verdict()
        self.assert_proved()
        write(self.dir / "src/later.bin", "x")
        self.assert_unproved("`src/later.bin` of the crate `app` was added after the proof")

    def test_a_file_of_a_crate_below_counts_too(self):
        """Also one of a package that is a folder: a verdict is about the whole program."""
        write(self.work / "dep/Rattle.json", '{"name": "dep", "version": "0.1.0", "crates": {"dep": {"path": ".", "deps": ["std"]}}}')
        write(self.work / "dep/src/lib.rt", 'pub const T: &str = include_str!("table.csv");\n')
        write(self.work / "dep/src/table.csv", "1,2\n")
        self.program({"src/main.rt": "fn main() {}\n"}, {"app": {"path": ".", "deps": ["std", "dep"]}})
        write(self.dir / "Rattle.json", '{"name": "app", "version": "0.1.0", "packages": {"dep": {"version": "0.1.0", '
              '"path": "../dep"}}, "crates": {"app": {"path": ".", "deps": ["std", "dep"]}}}')
        self.verdict()
        self.assertEqual(self.copied("dep"), {"src/lib.rt", "src/table.csv"})
        self.assert_proved()
        write(self.work / "dep/src/table.csv", "1,3\n")
        self.assert_unproved("`src/table.csv` of the crate `dep` changed after the proof")

    def test_a_file_that_is_saved_while_the_proof_runs_gives_no_verdict(self):
        self.program({"src/main.rt": MAIN, "src/notice.txt": "hello\n"})
        self.exec.after = lambda number: write(self.dir / "src/notice.txt", "other\n")
        code, _, err = self.prove(self.dir)
        self.assertEqual(code, cargo_rattle._EXIT_EDITED, err)
        self.assertIn("src/notice.txt changed while the proof ran", err)
        self.assertEqual((self.dir / "target/prove/in/app/src/notice.txt").read_text(encoding="utf-8"), "hello\n")

    def test_an_included_file_saved_between_steps_invalidates_the_verdict(self):
        pkg = self.package(self.work / "p", {"app": ("bin", ["std"], {"src/main.rt": MAIN, "src/notice.txt": "hello"})})
        notice = pkg / "crates/app/src/notice.txt"
        before = notice.stat()
        snapshot = pkg / "target/prove/in/app/src/notice.txt"

        def save(number):
            if number == 1:
                notice.write_bytes(b"world")
                os.utime(notice, ns=(before.st_atime_ns, before.st_mtime_ns))
            self.assertTrue(snapshot.is_file(), snapshot)
            self.assertEqual(snapshot.read_bytes(), b"hello")

        self.exec.after = save
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 4, err)
        self.assertIn("src/notice.txt changed while the proof ran", err)
        self.assertFalse((pkg / "target/prove/bin/app").exists())
        self.assertFalse((pkg / "target/prove/record.json").exists())

    def test_no_verdict_stands_for_a_text_that_came_while_the_proof_ran(self):
        """Whichever step runs when the file is saved. The last chance is right after the last look: `prove` has proved the
        earlier text then and says so, and the record holds what the steps read, so `status` does not take the new one for it."""
        self.program({"src/main.rt": MAIN, "src/notice.txt": "hello\n"})
        notice = self.dir / "src/notice.txt"
        self.verdict()
        for at in range(1, len(self.exec.calls) + 1):
            with self.subTest(step=at):
                write(notice, "hello\n")
                before = len(self.exec.calls)
                self.exec.after = lambda number: write(notice, "other\n") if number - before == at else None
                code, _, err = self.prove(self.dir)
                self.assertEqual((code, "src/notice.txt changed while the proof ran" in err), (cargo_rattle._EXIT_EDITED, True), err)
                self.assertEqual(self.report()["summary"]["proved"], 0)
        self.exec.after = None
        write(notice, "hello\n")
        look = cargo_rattle.Prove.check_unedited

        def last_look(job):
            look(job)
            write(notice, "other\n")
        with mock.patch.object(cargo_rattle.Prove, "check_unedited", last_look):
            self.verdict()
        self.assert_unproved("`src/notice.txt` of the crate `app` changed after the proof")
        write(notice, "hello\n")
        self.assert_proved()

    def test_watch_takes_the_word_back_when_an_included_file_changes(self):
        self.program({"src/main.rt": MAIN, "src/notice.txt": "hello\n"})
        self.verdict()
        before, after = self.watched(lambda: write(self.dir / "src/notice.txt", "other\n"))
        self.assertEqual((before["state"], after["state"]), ("proved", "stale"))
        self.assertEqual(after["why"], "`src/notice.txt` of the crate `app` changed after the proof")

    def test_an_included_file_counts_for_the_limit_of_a_crate(self):
        self.program({"src/main.rt": MAIN, "src/notice.txt": "x" * 5000})
        with mock.patch.object(cargo_rattle, "_PROVE_CRATE_BYTES", 4000):
            code, _, err = self.prove(self.dir)
        self.assertEqual((code, self.exec.calls), (1, []), err)
        self.assertIn("the crate `app` is not copied to be proved: with src/notice.txt it has more than", err)

    @unittest.skipIf(os.name == "nt", "links")
    def test_an_included_file_that_is_a_link_is_refused_by_name(self):
        self.program({"src/main.rt": MAIN, "elsewhere.txt": "hello\n"})
        os.symlink("../elsewhere.txt", self.dir / "src/notice.txt")
        code, _, err = self.prove(self.dir)
        self.assertEqual((code, self.exec.calls), (1, []), err)
        self.assertIn("src/notice.txt is a symbolic link, which a crate cannot have", err)

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() != 0, "root may read everything")
    def test_a_folder_that_cannot_be_read_is_not_taken_for_an_empty_one(self):
        """`prove` said "Proved" and `pack` made its archive with no word of it, and `status` saw no change."""
        self.program({"src/main.rt": MAIN, "src/notice.txt": "hello\n", "specs/Lib.antt": "-- s\n", "proofs/Lib.antt": "-- p\n"})
        for rel in ("src/private", "proofs/private", "specs"):
            self.verdict()
            self.assert_proved()
            folder = self.dir / rel
            folder.mkdir(exist_ok=True)
            folder.chmod(0)
            self.addCleanup(folder.chmod, 0o755)
            with self.subTest(rel):
                self.assert_unproved("%s cannot be read: Permission denied" % rel)
                for command in ("prove", "pack"):
                    code, out, err = self.run_in(self.dir, command, *(["--compiler", str(self.compiler)] if command == "prove" else []))
                    self.assertEqual(code, 1, out + err)
                    self.assertIn("cannot read %s: permission denied. Change its permissions" % folder, err)
                    self.assertNotIn("Proved", err)
                    self.assertEqual(list(self.dir.glob("*.zip")), [])
            folder.chmod(0o755)

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() != 0, "root may read everything")
    def test_a_folder_that_cannot_be_read_at_the_last_look_gives_no_verdict(self):
        """Whichever step runs when it comes. The last look ended with a yes, a program and a record, and with the folder
        open again `status` said that a file was added after the proof."""
        self.program({"src/main.rs": "fn main() {}\n", "proofs/Lib.antt": "-- p\n"})
        self.verdict()
        steps, folder = self.exec.steps(), self.dir / "src/private"
        self.assertIn("theorem", steps)
        for at in range(1, len(steps) + 1):
            with self.subTest(step=steps[at - 1], at=at):
                before = len(self.exec.calls)

                def close(number):
                    if number - before == at:
                        write(folder / "fragment.rs", "pub fn f() {}\n")
                        folder.chmod(0)
                self.exec.after = close
                try:
                    code, out, err = self.prove(self.dir, "--message-format", "json")
                finally:
                    folder.chmod(0o755)
                shutil.rmtree(folder)
                self.assertEqual(code, cargo_rattle._EXIT_EDITED, err)
                self.assertIn("src/private changed while the proof ran: it cannot be read now (Permission denied)", err)
                self.assertNotIn("Proved", err)
                last = json.loads(out.splitlines()[-1])
                self.assertEqual((last["reason"], last["exit_status"]), ("prove-finished", cargo_rattle._EXIT_EDITED))
                self.assertNotEqual(last["verdict"], "proved")
                self.assertFalse((self.dir / "target/prove/bin/app").exists())
                self.assertFalse((self.dir / "target/prove/record.json").exists())
                self.assertEqual(self.report()["crates"][0]["state"], "unproved")

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() != 0, "root may read everything")
    def test_a_file_in_a_folder_that_cannot_be_entered_is_not_passed_over(self):
        """The folder can be listed. With Python 3.14, `Path.is_file` says no of each file in it, and `status` saw no change."""
        self.program({"src/main.rt": MAIN, "src/notice.txt": "hello\n", "specs/Lib.antt": "-- s\n", "proofs/Lib.antt": "-- p\n"})
        for rel, name in (("src/below", "a.rt"), ("src/data", "notice.txt"), ("proofs/below", "A.antt"), ("specs", "Lib.antt")):
            self.verdict()
            self.assert_proved()
            folder = self.dir / rel
            write(folder / name, "-- s\n")
            folder.chmod(0o444)
            try:
                with self.subTest(rel):
                    self.assert_unproved("%s/%s cannot be read: Permission denied" % (rel, name))
                    code, out, err = self.prove(self.dir)
                    self.assertEqual((code, "Proved" in err), (1, False), out + err)
                    self.assertIn("cannot open %s: permission denied. Change the permissions of the folder %s so that you "
                                  "may enter it" % (folder / name, folder), err)
            finally:
                folder.chmod(0o755)

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() != 0, "root may read everything")
    def test_a_file_that_cannot_be_looked_at_stops_nothing_when_no_source_names_it(self):
        """A picture in a folder that may be listed and not entered: `check` and `status` said that it cannot be written."""
        self.program({"src/main.rt": MAIN, "src/notice.txt": "hello\n", "src/assets/x.png": "x"})
        self.verdict()
        (self.dir / "src/assets").chmod(0o444)
        self.addCleanup((self.dir / "src/assets").chmod, 0o755)
        self.assert_proved()
        for command in ("build", "check"):
            code, out, err = self.run_in(self.dir, command, "--compiler", str(self.compiler))
            self.assertEqual(code, 0, out + err)

    @unittest.skipUnless(hasattr(os, "geteuid") and os.geteuid() != 0, "root may read everything")
    def test_a_file_that_cannot_be_read_is_not_said_to_be_one_that_cannot_be_written(self):
        self.program({"src/main.rt": MAIN, "src/notice.txt": "hello\n"})
        for rel in ("src/main.rt", "src/notice.txt"):
            (self.dir / rel).chmod(0)
            for command in ("build", "check", "prove", "pack"):
                with self.subTest(rel, command=command):
                    code, _, err = self.run_in(self.dir, command, *(["--compiler", str(self.compiler)] if command != "pack" else []))
                    self.assertEqual((code, "cannot read %s: permission denied" % (self.dir / rel) in err, "cannot write" in err),
                                     (1, True, False), err)
            (self.dir / rel).chmod(0o644)

    def test_a_name_that_is_not_seen_is_told_with_its_file(self):
        """An escape in the name: the compiler reads it, the search for names doesn't. The answer is a no, and says why."""
        escaped = MAIN.replace("notice", "no\\x74ice")
        self.program({"src/main.rt": escaped, "src/notice.txt": "hello\n", "src/gr\u00fcn.txt": "x\n"})
        code, _, err = self.prove(self.dir)
        self.assertEqual(code, cargo_rattle.FAILED, err)
        self.assertIn("help: `prove` works on a copy of the sources and of each file of src/ whose name one of them has in a "
                      'string. It left out "src/gr\u00fcn.txt", "src/notice.txt". ', err)
        self.assertIn('or a comment, `// "x.txt"`', err)
        write(self.dir / "src/main.rt", escaped + '// "notice.txt"\n')  # what it says helps, whatever hides the name
        self.verdict()
        write(self.dir / "src/main.rt", escaped)
        self.assertEqual(self.prove(self.dir)[0], cargo_rattle.FAILED)
        self.exec.say_on = None
        job = cargo_rattle.Prove(argparse.Namespace(manifest_path=str(self.dir / "Rattle.json"), compiler=str(self.compiler)))
        self.assertEqual(job.left_in_src(), [])  # before any crate of the package: a step of the library, with --recheck
        (self.dir / "src/notice.txt").unlink()  # the control: where nothing was left out, nothing is said of it
        (self.dir / "src/gr\u00fcn.txt").unlink()
        self.assertNotIn("It left out", self.prove(self.dir)[2])

    def test_a_file_outside_src_is_named_with_the_way_out(self):
        """rustc reads it, Rattle does not: the answer is a no, and says which file and what to do."""
        self.program({"src/main.rt": MAIN.replace("notice", "../notice"), "notice.txt": "hello\n"})
        code, _, err = self.prove(self.dir)
        self.assertEqual(code, cargo_rattle.FAILED, err)
        self.assertIn('help: "../notice.txt" leads out of src/, the folder of the crate\'s root, and Rattle reads no file there '
                      "(rustc does). Put the file under src/, or, in a test, read it when the test runs, with `std::fs`", err)
        self.program({"src/main.rt": MAIN})  # the control: a file in src/ that is not there is another matter
        (self.dir / "notice.txt").unlink()
        self.assertNotIn("leads out of src/", self.prove(self.dir)[2])

    def test_strength_and_pack_take_it_too(self):
        self.program({"src/main.rt": MAIN, "src/notice.txt": ""})
        (self.dir / "src/notice.txt").write_bytes(b"hello\n")  # not as a text, which Windows writes with `\r\n`
        work = self.work / "strength"
        job = cargo_rattle._Strength(argparse.Namespace(manifest_path=str(self.dir / "Rattle.json"),
                                                        compiler=str(self.compiler)), work)
        job.prepare(job.project.crates["app"])
        self.assertEqual((work / "in/app/src/notice.txt").read_text(encoding="utf-8"), "hello\n")
        code, _, err = self.run_in(self.dir, "pack")
        self.assertEqual(code, 0, err)
        with zipfile.ZipFile(io.BytesIO((self.dir / "app-0.1.0.zip").read_bytes())) as archive:
            self.assertEqual(archive.read("app-0.1.0/src/notice.txt"), b"hello\n")


class Place:
    """The part of Bazel's `path` that crates.bzl uses, over a folder of this disk."""

    def __init__(self, at):
        self.at = Path(at)
        self.basename = self.at.name

    def __str__(self):
        return str(self.at)

    exists = property(lambda self: self.at.exists())
    is_dir = property(lambda self: self.at.is_dir())
    realpath = property(lambda self: Place(self.at.resolve()))

    def get_child(self, name):
        return Place(self.at / name)

    def readdir(self):
        return [Place(p) for p in self.at.iterdir()]


class Bazel(unittest.TestCase):
    """crates.bzl gives a crate of a package the files that `prove` takes. Starlark reads like Python, so its function
    runs here, where there is no Bazel; rattle/tests/packages/check.sh asks Bazel itself."""

    def setUp(self):
        self.folder = Path(cargo_rattle.tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.folder)
        source = (REPOSITORY / "rattle/bazel/crates.bzl").read_text(encoding="utf-8")

        def fail(message):
            raise ValueError(message)
        self.bzl = {"fail": fail, **{name: mock.MagicMock() for name in ("attr", "repository_rule", "module_extension", "tag_class")}}
        exec(compile(source, "crates.bzl", "exec"), self.bzl)
        self.context = mock.Mock(read=lambda file: Path(str(file)).read_bytes().decode("utf-8"))

    def both(self, files):
        crate = self.folder / "crate"
        shutil.rmtree(crate, ignore_errors=True)
        for name, text in files.items():
            write(crate / name, text)
        ours = {key[len("c:"):] for key in cargo_rattle._proof_input_files("c", crate)}
        self.assertEqual({name: str(file) for name, file in self.bzl["_sources"](self.context, Place(crate)).items()},
                         {name: str(crate / name) for name in ours})
        return ours

    def test_both_take_the_same_files(self):
        sources = {"src/lib.rt": 'const A: &str = include_str!("a.txt");\nmod deep;\n', "src/deep.rs": '#[path = "deep/x.inc"]\nmod x;\n',
                   "specs/Lib.antt": '-- "b.txt"\n', "proofs/Lib.antt": "-- p\n", "lemmas/One.antt": "-- l\n"}
        self.assertEqual(self.both(sources), set(sources))
        named = {"src/a.txt": "a", "src/deep/x.inc": "pub fn f() {}\n"}
        # `b.txt` stands in a spec, which includes nothing; and a file counts by its whole name
        others = {"src/b.txt": "b", "src/aa.txt": "x", "src/.lib.rt.swp": "x", "src/a.txt~": "x", "specs/a.txt": "x", "a.txt": "x"}
        self.assertEqual(self.both({**sources, **named, **others}), set(sources) | set(named))

    def test_a_package_without_other_files_has_none_of_its_sources_read(self):
        """Bazel makes a package again when a file changes that its rule has read."""
        self.context.read = None
        self.both({"src/lib.rt": 'const A: &str = "a.txt";\n', "proofs/Lib.antt": "-- p\n"})


@unittest.skipUnless(REAL, "set RATTLE_COMPILER to a package of the compiler")
class WithACompiler(unittest.TestCase):
    def test_what_prove_takes_is_all_that_the_compiler_reads(self):
        folder = Path(cargo_rattle.tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, folder)
        test_status.write_package(folder / "all", {"app": {"path": ".", "deps": ["std"]}}, {
            "src/main.rs": '#[path = "imp.inc"]\nmod imp;\nfn main() {\n    print!("{}", include_str!("notice.txt"));\n'
                           '    print!("{}", include_str! ( /* c */ r"data/../data/deep.txt" ));\n    print!("{}", include_str!(".hidden"));\n'
                           '    println!("{} {}", include_bytes!("raw.bin").len(), imp::seven());\n}\n',
            "src/imp.inc": "pub fn seven() -> u32 { 7 }\n", "src/notice.txt": "a\n", "src/data/deep.txt": "b\n", "src/.hidden": "c\n",
            "src/raw.bin": "xy", "src/notes.txt": "nobody reads this\n"})
        taken = cargo_rattle._proof_input_files("", folder / "all")
        self.assertNotIn(":src/notes.txt", taken)
        for key, path in taken.items():
            write(folder / "taken" / key[1:], path.read_text(encoding="utf-8"))
        shutil.copyfile(folder / "all/Rattle.json", folder / "taken/Rattle.json")
        said = [subprocess.run([sys.executable, "-B", str(SCRIPT), "run", "-q"], cwd=folder / name, capture_output=True, text=True,
                               timeout=300) for name in ("all", "taken")]
        self.assertEqual([(done.returncode, done.stdout) for done in said], [(0, "a\nb\nc\n2 7\n")] * 2, said[1].stderr)


@unittest.skipUnless(REAL and (Path(REAL) / "prove").is_dir(), "needs $RATTLE_COMPILER, a compiler package for Linux with a proof kit")
class WithAProofKit(unittest.TestCase):
    def test_the_program_of_issue_701_is_proved_on_the_text_that_it_prints(self):
        """Proved, and again after each change, with what the proof before it kept. The proved program prints the text that is
        there now, and between a change and its proof nothing counts as proved."""
        folder = Path(cargo_rattle.tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, folder)

        def cargo(*argv, at=folder / "hello"):
            done = subprocess.run([sys.executable, "-B", str(SCRIPT), *argv], cwd=at, capture_output=True, text=True, encoding="utf-8",
                                  timeout=1800, env=dict(os.environ, CARGO_RATTLE_HOME=str(folder / "home")))
            self.assertEqual(done.returncode, 0, done.stderr)
            return done.stdout
        cargo("new", "hello", at=folder)
        write(folder / "hello/src/main.rt", "#[unconfined]\n" + MAIN)  # it prints, which no contract speaks for
        for text in ("hello\n", "other\n", "hello\n"):
            with self.subTest(text):
                write(folder / "hello/src/notice.txt", text)
                self.assertNotEqual(json.loads(cargo("status", "--json"))["crates"][0]["state"], "proved")
                cargo("prove")
                self.assertEqual(json.loads(cargo("status", "--json"))["crates"][0]["state"], "proved")
                if os.name == "nt":  # what `prove` built is a program for Linux, on Windows too
                    continue
                ran = subprocess.run([str(folder / "hello/target/prove/bin/hello")], capture_output=True, text=True, timeout=60)
                self.assertEqual((ran.returncode, ran.stdout), (0, text + "\n"))


if __name__ == "__main__":
    unittest.main()
