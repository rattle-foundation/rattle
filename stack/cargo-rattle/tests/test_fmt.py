# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle fmt`.

`rattle_format` is replaced by a stand-in that answers as the real one does (it rewrites the files that it
is given, in place; it prints `error: FILE: line N: syntax error (..)` for one that it refuses; and it gives
back LF, with a carriage return left in each comment line), through `run_compiler`, the one place where the
tools are started. The last class runs the real `rattle_format` when a folder with it is named by
$RATTLE_FORMAT_FOLDER (the `rattle_format` of a package, beside a `rattle`), and is skipped otherwise.

Run: python3 -m unittest discover -s tests -v
"""

import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_build import Base, make_compiler, write
from test_cargo_rattle import cargo_rattle

MESSY = "fn  double(x: u8) -> u8   \n{\n    x + x   \n}\n"
NEAT = "fn double(x: u8) -> u8\n{\n    x + x\n}\n"


class StandIn:
    """What `rattle_format FILE..` does, for the tests: it takes trailing blanks off each line and a second
    blank after `fn`, refuses a file with the word SYNTAX in it (naming the line), and keeps a carriage return
    on a comment line only, as the real one does."""

    def __init__(self):
        self.calls = []
        self.saw = []  # the bytes of each file, as the formatter was given it
        self.before = None  # called with (path) before a file is read: a place to change it under its feet
        self.crash = None  # (status, text): the run ends so, with no word about a file

    def __call__(self, command, cwd):
        if Path(command[0]).name not in ("rattle_format", "rattle_format.exe"):
            raise AssertionError("not the formatter: %s" % command)
        self.calls.append(list(command))
        if self.crash:
            return self.crash[0], "", self.crash[1]
        said, status = [], 0
        for name in command[1:]:
            path = Path(name)
            if self.before:
                self.before(path)
            data = path.read_bytes()
            self.saw.append(data)
            text = data.decode("utf-8")
            if "SYNTAX" in text:
                line = next(n for n, row in enumerate(text.split("\n"), 1) if "SYNTAX" in row)
                said.append("error: %s: line %d: syntax error (ExpectedPattern)" % (name, line))
                status = 1
                continue
            rows = []
            for row in text.split("\n"):
                body = row.rstrip(" \t\r")
                rows.append(body + ("\r" if row.lstrip().startswith("//") and row.endswith("\r") else ""))
            new = "\n".join(rows).replace("fn  ", "fn ")
            if new != text:
                path.write_bytes(new.encode("utf-8"))
        return status, "", "\n".join(said) + ("\n" if said else "")


class FmtBase(Base):
    def setUp(self):
        super().setUp()
        self.formatter = StandIn()
        patcher = mock.patch.object(cargo_rattle, "run_compiler", self.formatter)
        patcher.start()
        self.addCleanup(patcher.stop)
        (self.compiler / cargo_rattle.formatter_name()).write_bytes(b"not a formatter")

    def fmt(self, folder, *argv):
        return self.run_in(folder, "fmt", "--compiler", str(self.compiler), *argv)

    def package(self):
        folder = self.project()
        write(folder / "src/main.rt", MESSY)
        return folder

    @staticmethod
    def read(path):
        return Path(path).read_bytes()


class Files(FmtBase):
    def test_without_arguments_the_files_of_a_build_and_no_others(self):
        folder = self.package()
        for rel in ("src/a/mod.rt", "tests/t.rt", "examples/e.rs", "benches/b.rt"):
            write(folder / rel, MESSY)
        for rel in ("target/debug/gen.rt", "vendor/other/src/lib.rt", "docs/x.rt", "src/readme.md", "build.rt"):
            write(folder / rel, MESSY)
        code, out, err = self.fmt(folder)
        self.assertEqual(code, 0, err)
        for rel in ("src/main.rt", "src/a/mod.rt", "tests/t.rt", "examples/e.rs", "benches/b.rt"):
            self.assertEqual(self.read(folder / rel), NEAT.encode(), rel)
            self.assertIn(rel, err)
        for rel in ("target/debug/gen.rt", "vendor/other/src/lib.rt", "docs/x.rt", "src/readme.md", "build.rt"):
            self.assertEqual(self.read(folder / rel), MESSY.encode(), rel)

    def test_it_works_from_a_folder_below_the_package(self):
        folder = self.package()
        code, _, err = self.fmt(folder / "src")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(folder / "src/main.rt"), NEAT.encode())

    def test_every_crate_of_the_package_and_no_other_package(self):
        folder = self.two_crates()
        for rel in ("src/main.rt", "crates/app_a/src/lib.rt", "crates/app_b/src/lib.rt", "other/src/lib.rt"):
            write(folder / rel, MESSY)
        code, _, err = self.fmt(folder)
        self.assertEqual(code, 0, err)
        for rel in ("src/main.rt", "crates/app_a/src/lib.rt", "crates/app_b/src/lib.rt"):
            self.assertEqual(self.read(folder / rel), NEAT.encode(), rel)
        self.assertEqual(self.read(folder / "other/src/lib.rt"), MESSY.encode())

    def test_named_files_and_folders(self):
        folder = self.package()
        write(folder / "loose/one.rt", MESSY)
        write(folder / "loose/deep/two.rs", MESSY)
        write(folder / "loose/note.txt", MESSY)
        write(folder / "loose/target/skip.rt", MESSY)
        code, _, err = self.fmt(folder, "loose")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(folder / "loose/one.rt"), NEAT.encode())
        self.assertEqual(self.read(folder / "loose/deep/two.rs"), NEAT.encode())
        self.assertEqual(self.read(folder / "loose/note.txt"), MESSY.encode())
        self.assertEqual(self.read(folder / "loose/target/skip.rt"), MESSY.encode())
        self.assertEqual(self.read(folder / "src/main.rt"), MESSY.encode(), "a named path leaves the rest alone")
        code, _, err = self.fmt(folder, "loose/note.txt")  # a file that is named is formatted, whatever its name
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(folder / "loose/note.txt"), NEAT.encode())

    def test_named_files_need_no_package(self):
        write(self.work / "free.rt", MESSY)
        code, _, err = self.fmt(self.work, "free.rt")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(self.work / "free.rt"), NEAT.encode())

    def test_a_name_that_is_not_there_is_an_error_and_the_rest_goes_on(self):
        folder = self.package()
        code, _, err = self.fmt(folder, "nothing.rt", "src/main.rt")
        self.assertEqual(code, 1)
        self.assertIn("error: nothing.rt: no such file or folder", err)
        self.assertEqual(self.read(folder / "src/main.rt"), NEAT.encode())

    def test_more_files_than_one_run_takes(self):
        folder = self.package()
        for n in range(450):
            write(folder / ("src/m%03d.rt" % n), MESSY)
        code, _, err = self.fmt(folder)
        self.assertEqual(code, 0, err)
        self.assertGreater(len(self.formatter.calls), 1)
        for n in range(450):
            self.assertEqual(self.read(folder / ("src/m%03d.rt" % n)), NEAT.encode())

    def test_nothing_to_format_is_said(self):
        folder = self.project()
        shutil.rmtree(folder / "src")
        write(folder / "src/lib.rt", "")
        (folder / "src/lib.rt").unlink()
        write(folder / "src/readme.md", "x")
        code, _, err = self.fmt(folder)
        self.assertEqual(code, 0, err)
        self.assertIn("nothing to format", err)


@unittest.skipUnless(hasattr(os, "symlink"), "no links here")
class Links(FmtBase):
    def link(self, link, target, directory=False):
        try:
            os.symlink(target, link, target_is_directory=directory)
        except (OSError, NotImplementedError):
            self.skipTest("this system lets no one make a link")

    def test_a_link_that_leads_out_of_the_package_is_not_read_or_written(self):
        folder = self.package()
        outside = write(self.work / "secret.rt", MESSY)
        self.link(folder / "src/leak.rt", outside)
        code, _, err = self.fmt(folder)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(outside), MESSY.encode())
        self.assertIn("leak.rt is not formatted: it is a link that leads out of", err)
        self.assertEqual(self.read(folder / "src/main.rt"), NEAT.encode())
        self.assertTrue(all(b"secret" not in s for s in self.formatter.saw))

    def test_a_folder_link_that_leads_out_is_not_entered(self):
        folder = self.package()
        outside = self.work / "elsewhere"
        write(outside / "x.rt", MESSY)
        self.link(folder / "src/there", outside, True)
        code, _, err = self.fmt(folder)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.read(outside / "x.rt"), MESSY.encode())

    def test_a_link_inside_the_package_is_followed_and_stays_a_link(self):
        folder = self.package()
        write(folder / "crates/real.rt", MESSY)
        self.link(folder / "src/inside.rt", folder / "crates/real.rt")
        code, _, err = self.fmt(folder)
        self.assertEqual(code, 0, err)
        self.assertTrue((folder / "src/inside.rt").is_symlink())
        self.assertEqual(self.read(folder / "crates/real.rt"), NEAT.encode())

    def test_a_link_that_leads_nowhere_is_named(self):
        folder = self.package()
        self.link(folder / "src/gone.rt", folder / "src/not-there.rt")
        code, _, err = self.fmt(folder)
        self.assertEqual(code, 0, err)
        self.assertIn("gone.rt is not formatted: it is a link that leads nowhere", err)


class Check(FmtBase):
    def test_check_changes_nothing_lists_the_files_and_exits_with_1(self):
        folder = self.package()
        write(folder / "src/neat.rt", NEAT)
        code, out, err = self.fmt(folder, "--check")
        self.assertEqual(code, 1)
        self.assertEqual(out.split(), ["src/main.rt"])
        self.assertEqual(self.read(folder / "src/main.rt"), MESSY.encode())
        self.assertEqual(self.read(folder / "src/neat.rt"), NEAT.encode())
        self.assertIn("1 file(s) would change", err)

    def test_check_of_a_neat_package_is_silent_and_exits_with_0(self):
        folder = self.package()
        self.fmt(folder)
        code, out, err = self.fmt(folder, "--check")
        self.assertEqual((code, out, err), (0, "", ""))

    def test_check_on_named_files(self):
        folder = self.package()
        write(folder / "src/two.rt", MESSY)
        code, out, _ = self.fmt(folder, "--check", "src/two.rt")
        self.assertEqual((code, out.split()), (1, ["src/two.rt"]))

    def test_a_second_run_changes_nothing(self):
        folder = self.package()
        self.fmt(folder)
        before = {p: self.read(p) for p in (folder / "src").iterdir()}
        code, _, err = self.fmt(folder)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(before, {p: self.read(p) for p in (folder / "src").iterdir()})


class Stdin(FmtBase):
    def feed(self, folder, data, *argv):
        stream = io.TextIOWrapper(io.BytesIO(data), encoding="utf-8", newline="")
        with mock.patch.object(sys, "stdin", stream):
            return self.fmt(folder, "--stdin", *argv)

    def test_text_in_and_text_out(self):
        code, out, err = self.feed(self.work, MESSY.encode())
        self.assertEqual((code, out, err), (0, NEAT, ""))

    def test_crlf_text_comes_back_with_crlf(self):
        code, out, err = self.feed(self.work, MESSY.replace("\n", "\r\n").encode())
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, NEAT.replace("\n", "\r\n"))

    def test_it_needs_no_package_and_leaves_files_alone(self):
        folder = self.package()
        self.feed(folder, MESSY.encode())
        self.assertEqual(self.read(folder / "src/main.rt"), MESSY.encode())

    def test_a_syntax_error_prints_no_text_and_names_the_line(self):
        code, out, err = self.feed(self.work, b"fn a() {}\nSYNTAX\n")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("error: <stdin>: line 2: syntax error", err)

    def test_mixed_line_ends_print_no_text(self):
        code, out, err = self.feed(self.work, b"fn a() {}\r\nfn b() {}\n")
        self.assertEqual((code, out), (1, ""))
        self.assertIn("<stdin>", err)
        self.assertIn("mixed", err)

    def test_check_prints_no_text_and_says_it_by_the_status(self):
        self.assertEqual(self.feed(self.work, MESSY.encode(), "--check")[:2], (1, ""))
        self.assertEqual(self.feed(self.work, NEAT.encode(), "--check")[:2], (0, ""))

    def test_it_takes_no_file(self):
        code, _, err = self.feed(self.work, b"", "x.rt")
        self.assertEqual(code, 1)
        self.assertIn("takes no file", err)


class LineEnds(FmtBase):
    def test_a_crlf_file_stays_crlf_throughout_and_the_formatter_never_sees_a_carriage_return(self):
        folder = self.package()
        crlf = ("// note\n" + MESSY).replace("\n", "\r\n").encode()
        (folder / "src/main.rt").write_bytes(crlf)
        code, _, err = self.fmt(folder)
        self.assertEqual(code, 0, err)
        want = ("// note\n" + NEAT).replace("\n", "\r\n").encode()
        self.assertEqual(self.read(folder / "src/main.rt"), want)
        self.assertTrue(all(b"\r" not in s for s in self.formatter.saw))

    def test_a_crlf_file_that_is_neat_is_not_touched(self):
        folder = self.package()
        (folder / "src/main.rt").write_bytes(NEAT.replace("\n", "\r\n").encode())
        before = os.stat(folder / "src/main.rt").st_mtime_ns
        code, out, err = self.fmt(folder, "--check")
        self.assertEqual((code, out, err), (0, "", ""))
        self.assertEqual(os.stat(folder / "src/main.rt").st_mtime_ns, before)

    def test_a_file_with_mixed_line_ends_is_left_byte_for_byte_and_named(self):
        folder = self.package()
        mixed = b"fn  a() {}  \r\nfn b() {}  \nfn c() {}\r\n"
        (folder / "src/mixed.rt").write_bytes(mixed)
        code, _, err = self.fmt(folder)
        self.assertEqual(code, 1)
        self.assertEqual(self.read(folder / "src/mixed.rt"), mixed)
        self.assertIn("error: src/mixed.rt: its line ends are mixed (2 CRLF, 1 LF), so it is left as it is", err)
        self.assertEqual(self.read(folder / "src/main.rt"), NEAT.encode(), "the others are formatted")

    def test_a_carriage_return_that_is_no_line_end_makes_a_file_mixed(self):
        folder = self.package()
        (folder / "src/cr.rt").write_bytes(b"fn a() {}\rfn b() {}\n")
        code, _, err = self.fmt(folder, "--check")
        self.assertEqual(code, 1)
        self.assertIn("1 carriage return without a line feed", err)

    def test_line_ends_of_a_text_with_no_line_end(self):
        self.assertEqual(cargo_rattle.line_ends(b"fn a() {}")[0], "lf")
        self.assertEqual(cargo_rattle.line_ends(b"")[0], "lf")
        self.assertEqual(cargo_rattle.line_ends(b"a\r\nb\r\n")[0], "crlf")
        self.assertEqual(cargo_rattle.line_ends(b"a\r\nb")[0], "crlf")


class Refusals(FmtBase):
    def test_a_syntax_error_leaves_the_file_names_it_and_the_others_are_formatted(self):
        folder = self.package()
        broken = b"fn a() {}\n\nSYNTAX  \n"
        (folder / "src/broken.rt").write_bytes(broken)
        write(folder / "src/z.rt", MESSY)
        code, _, err = self.fmt(folder)
        self.assertEqual(code, 1)
        self.assertEqual(self.read(folder / "src/broken.rt"), broken)
        self.assertIn("error: src/broken.rt: line 3: syntax error", err)
        self.assertEqual(self.read(folder / "src/main.rt"), NEAT.encode())
        self.assertEqual(self.read(folder / "src/z.rt"), NEAT.encode())
        self.assertNotIn(str(self.tmp), err.replace(str(folder), ""), "no scratch name reaches a message")

    def test_a_syntax_error_in_check_is_an_error_too(self):
        folder = self.package()
        write(folder / "src/broken.rt", "SYNTAX\n")
        code, out, err = self.fmt(folder, "--check")
        self.assertEqual(code, 1)
        self.assertEqual(out.split(), ["src/main.rt"])
        self.assertIn("src/broken.rt: line 1", err)

    def test_a_formatter_that_ends_with_no_word_about_a_file_changes_no_file(self):
        folder = self.package()
        self.formatter.crash = (101, "thread panicked\n")
        code, _, err = self.fmt(folder)
        self.assertEqual(code, 1)
        self.assertIn("rattle_format failed: thread panicked", err)
        self.assertEqual(self.read(folder / "src/main.rt"), MESSY.encode())
        code, out, _ = self.fmt(folder, "--check")
        self.assertEqual((code, out), (1, ""), "it must not read as a neat package")

    def test_a_file_that_changes_while_it_is_formatted_is_left_to_whoever_changed_it(self):
        folder = self.package()
        mine = folder / "src/main.rt"

        def edit(path):
            mine.write_bytes(b"fn edited() {}  \n")
        self.formatter.before = edit
        code, _, err = self.fmt(folder)
        self.assertEqual(code, 1)
        self.assertEqual(self.read(mine), b"fn edited() {}  \n")
        self.assertIn("changed while it was formatted", err)

    def test_a_file_is_the_old_one_or_the_new_one_never_half(self):
        folder = self.package()
        real_replace = os.replace

        def fail(src, dst):
            raise OSError(28, "No space left on device")
        with mock.patch.object(cargo_rattle.os, "replace", fail):
            code, _, err = self.fmt(folder)
        self.assertEqual(code, 1)
        self.assertIn("src/main.rt: not written, and left as it is: No space left on device", err)
        self.assertEqual(self.read(folder / "src/main.rt"), MESSY.encode())
        self.assertEqual(sorted(p.name for p in (folder / "src").iterdir()), ["main.rt"], "no scratch file is left")
        self.assertTrue(real_replace)

    def test_the_new_text_is_written_beside_the_file_before_it_is_moved_into_place(self):
        folder = self.package()
        seen = []
        real_replace = os.replace

        def spy(src, dst):
            seen.append((Path(src).parent, Path(src).read_bytes(), Path(dst).read_bytes()))
            real_replace(src, dst)
        with mock.patch.object(cargo_rattle.os, "replace", spy):
            self.assertEqual(self.fmt(folder)[0], 0)
        self.assertEqual(seen, [(folder / "src", NEAT.encode(), MESSY.encode())])

    @unittest.skipIf(os.name == "nt", "no mode bits to keep")
    def test_the_mode_of_a_file_is_kept(self):
        folder = self.package()
        os.chmod(folder / "src/main.rt", 0o640)
        self.fmt(folder)
        self.assertEqual(os.stat(folder / "src/main.rt").st_mode & 0o777, 0o640)

    def test_the_file_is_not_given_to_the_formatter_itself(self):
        folder = self.package()
        self.fmt(folder)
        for command in self.formatter.calls:
            for name in command[1:]:
                self.assertFalse(str(name).startswith(str(folder)), name)


class WhereTheFormatterIs(Base):
    """Beside the compiler; in a checkout where the build puts it; else a sentence."""

    def setUp(self):
        super().setUp()
        self.formatter = StandIn()
        patcher = mock.patch.object(cargo_rattle, "run_compiler", self.formatter)
        patcher.start()
        self.addCleanup(patcher.stop)
        write(self.work / "free.rt", MESSY)

    def fmt(self, *argv):
        return self.run_in(self.work, "fmt", "free.rt", *argv)

    def test_beside_the_compiler(self):
        (self.compiler / cargo_rattle.formatter_name()).write_bytes(b"x")
        code, _, err = self.fmt("--compiler", str(self.compiler))
        self.assertEqual(code, 0, err)
        self.assertEqual(Path(self.formatter.calls[0][0]), self.compiler / cargo_rattle.formatter_name())

    def test_a_package_without_it_says_which_packages_have_it(self):
        code, _, err = self.fmt("--compiler", str(self.compiler))
        self.assertEqual(code, 1)
        self.assertIn("has no `%s`" % cargo_rattle.formatter_name(), err)
        self.assertIn("packages from preview 2 on", err)
        self.assertIn("preview 1 does not have it", err)
        self.assertEqual(self.formatter.calls, [])
        self.assertEqual((self.work / "free.rt").read_bytes(), MESSY.encode())

    def test_no_compiler_at_all_says_where_to_get_one(self):
        code, _, err = self.fmt()
        self.assertEqual(code, 1)
        self.assertIn("no Rattle compiler found", err)

    def test_in_a_checkout_where_the_build_puts_it(self):
        checkout = self.tmp / "checkout"
        built = checkout / "rattle" / "bazel-bin" / "tools" / "format" / "cli" / cargo_rattle.formatter_name()
        write(built, "x")
        script = checkout / "stack" / "cargo-rattle" / "cargo-rattle"
        write(script, "")
        with mock.patch.object(cargo_rattle, "__file__", str(script)):
            code, _, err = self.fmt()  # no compiler at all
            self.assertEqual(code, 0, err)
            self.assertEqual(Path(self.formatter.calls[0][0]), built)
            code, _, err = self.fmt("--compiler", str(self.compiler))  # a package without it
            self.assertEqual(code, 0, err)

    def test_the_package_beats_the_checkout(self):
        checkout = self.tmp / "checkout"
        built = checkout / "rattle" / "bazel-bin" / "tools" / "format" / "cli" / cargo_rattle.formatter_name()
        write(built, "x")
        script = checkout / "stack" / "cargo-rattle" / "cargo-rattle"
        write(script, "")
        (self.compiler / cargo_rattle.formatter_name()).write_bytes(b"x")
        with mock.patch.object(cargo_rattle, "__file__", str(script)):
            self.fmt("--compiler", str(self.compiler))
        self.assertEqual(Path(self.formatter.calls[0][0]), self.compiler / cargo_rattle.formatter_name())


class WindowsNames(FmtBase):
    windows = True

    def test_the_program_of_a_windows_package_is_an_exe(self):
        self.assertEqual(cargo_rattle.formatter_name(), "rattle_format.exe")
        folder = self.package()
        code, _, err = self.fmt(folder)
        self.assertEqual(code, 0, err)
        self.assertTrue(self.formatter.calls[0][0].endswith("rattle_format.exe"))


class Usage(Base):
    def test_fmt_is_a_command_and_its_help_names_the_options(self):
        code, out, err = self.run_in(self.work, "fmt", "--help")
        self.assertEqual(code, 0, err)
        for word in ("--check", "--stdin", "PATH", "--compiler", "--manifest-path"):
            self.assertIn(word, out)


FOLDER = os.environ.get("RATTLE_FORMAT_FOLDER")


@unittest.skipUnless(FOLDER and (Path(FOLDER) / cargo_rattle.formatter_name()).is_file(),
                     "$RATTLE_FORMAT_FOLDER names no folder with rattle_format")
class RealFormatter(unittest.TestCase):
    """The real `rattle_format`, started by the real command."""

    def cargo(self, folder, *argv, data=None):
        return subprocess.run([sys.executable, str(cargo_rattle_path()), "fmt", "--compiler", FOLDER, *argv],
                              cwd=folder, input=data, capture_output=True)

    def test_messy_neat_crlf_and_broken(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            messy = b"fn  main( ){\n  let x  = 1 ;\n}\n"
            (tmp / "a.rt").write_bytes(messy)
            (tmp / "crlf.rt").write_bytes(messy.replace(b"\n", b"\r\n"))
            (tmp / "broken.rt").write_bytes(b"fn main( {\n  let x = ;\n}\n")
            (tmp / "mixed.rt").write_bytes(b"fn  a() {}\r\nfn b() {}\n")
            done = self.cargo(tmp, "--check", "a.rt")
            self.assertEqual((done.returncode, done.stdout.split()), (1, [b"a.rt"]), done.stderr)
            self.assertEqual((tmp / "a.rt").read_bytes(), messy)
            done = self.cargo(tmp, "a.rt", "crlf.rt", "broken.rt", "mixed.rt")
            self.assertEqual(done.returncode, 1)
            neat = (tmp / "a.rt").read_bytes()
            self.assertNotEqual(neat, messy)
            self.assertNotIn(b"\r", neat)
            self.assertEqual((tmp / "crlf.rt").read_bytes(), neat.replace(b"\n", b"\r\n"))
            self.assertEqual((tmp / "broken.rt").read_bytes(), b"fn main( {\n  let x = ;\n}\n")
            self.assertEqual((tmp / "mixed.rt").read_bytes(), b"fn  a() {}\r\nfn b() {}\n")
            self.assertIn(b"error: broken.rt: line 1: syntax error", done.stderr)
            self.assertIn(b"error: mixed.rt: its line ends are mixed", done.stderr)
            again = self.cargo(tmp, "--check", "a.rt", "crlf.rt")
            self.assertEqual((again.returncode, again.stdout, again.stderr), (0, b"", b""))
            piped = self.cargo(tmp, "--stdin", data=messy)
            self.assertEqual((piped.returncode, piped.stdout), (0, neat), piped.stderr)


def cargo_rattle_path():
    from test_cargo_rattle import SCRIPT
    return SCRIPT


if __name__ == "__main__":
    unittest.main()
