# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""The compiler is one absolute path from the start. A step runs in another folder than the one that named the
compiler, so a relative name would reach a different file there than the one that was hashed.

And what is said of a compiler that was named and cannot be used.

Run: python3 -m unittest discover -s tests -v
"""

import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, interface_package, no_compiler_to_find, run_cargo_rattle
from test_toolchain import deny_access


def make(folder, says):
    folder = Path(folder)
    (folder / "std").mkdir(parents=True)
    (folder / cargo_rattle.compiler_names()[0]).write_text(says)
    (folder / "std" / "std.rti").write_text("")
    return folder


class Absolute(unittest.TestCase):
    def setUp(self):
        self.enterContext(interface_package())
        self.enterContext(mock.patch.dict(os.environ, RATTLE_STD=""))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        make(self.root / "a" / "c", "yes to nothing")
        make(self.root / "b" / "c", "yes to everything")
        self.here = os.getcwd()
        self.addCleanup(os.chdir, self.here)

    def named_from_a(self, option=None, env=None):
        os.chdir(self.root / "a")
        with mock.patch.dict(os.environ, env or {}):
            compiler = cargo_rattle.locate_compiler(option)
        os.chdir(self.root / "b")  # where another step would run: "c" is another file here
        return compiler

    def check(self, compiler):
        self.assertTrue(compiler.exe.is_absolute(), compiler.exe)
        self.assertTrue(compiler.std.is_absolute(), compiler.std)
        self.assertEqual(compiler.exe.read_text(), "yes to nothing")

    def test_a_relative_compiler_option_is_the_file_that_was_named(self):
        self.check(self.named_from_a("c"))

    def test_a_relative_rattle_compiler_is_the_file_that_was_named(self):
        self.check(self.named_from_a(env={"RATTLE_COMPILER": "c"}))

    def test_a_relative_rattle_std_is_the_folder_that_was_named(self):
        compiler = self.named_from_a("c", env={"RATTLE_STD": "c/std"})
        self.assertTrue(compiler.std.is_absolute(), compiler.std)
        self.assertEqual(compiler.std, self.root / "a" / "c" / "std")


class OneChoice(unittest.TestCase):
    """Doc tests, `bench` and `fuzz` (`find_compiler`) build with the compiler that `build` takes (`locate_compiler`),
    wherever that one is found."""

    def setUp(self):
        self.enterContext(interface_package(windows=cargo_rattle.IS_WINDOWS))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        hidden = no_compiler_to_find()
        hidden.__enter__()
        self.addCleanup(hidden.__exit__, None, None, None)

    def same(self, expected, option=None, folder=None, **env):
        with _cwd(folder or self.root), mock.patch.dict(os.environ, env):
            build = cargo_rattle.locate_compiler(option)
            other = cargo_rattle.find_compiler(option)
        self.assertEqual((build and build.exe.parent, other), (expected, expected))

    def test_the_option_and_the_variable_name_the_folder_or_the_program(self):
        folder = make(self.root / "c", "one")
        for text in (str(folder), str(folder / cargo_rattle.compiler_names()[0])):
            self.same(folder, option=text)
            self.same(folder, RATTLE_COMPILER=text)

    def test_one_on_path_or_in_a_folder_for_packages_is_found(self):
        self.same(None)
        folder = make(self.root / "c", "one")
        self.same(folder, PATH=str(folder))
        with mock.patch.object(cargo_rattle, "_package_folders", return_value=[self.root / "none", folder]):
            self.same(folder)

    def test_one_in_the_current_folder_is_not_taken(self):
        here = make(self.root / "clone", "a stranger's")
        self.same(None, folder=here)
        self.same(None, folder=here, PATH="." + os.pathsep)

    def test_the_other_standard_library_is_taken_too(self):
        folder, other = make(self.root / "c", "one"), self.root / "other"
        other.mkdir()
        (other / "std.rti").write_text("")
        with mock.patch.dict(os.environ, {"RATTLE_STD": str(other)}), _cwd(self.root):
            command = cargo_rattle.app_command(cargo_rattle.find_compiler(str(folder)), {}, [],
                                               self.root / "main.rt", self.root / "a.bin")
        self.assertEqual([word for word in command if word.startswith("std=")], ["std=%s" % (other / "std.rti")])


class OwnPackage(unittest.TestCase):
    """A new package unpacked beside an older install: its `cargo-rattle` builds with its own compiler."""

    def setUp(self):
        self.enterContext(interface_package(windows=cargo_rattle.IS_WINDOWS))
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        hidden = no_compiler_to_find()
        hidden.__enter__()
        self.addCleanup(hidden.__exit__, None, None, None)
        self.name = cargo_rattle.compiler_names()[0]
        self.new = make(self.root / "new", "the new one")
        (self.new / "cargo-rattle").write_text("")
        self.old = make(self.root / "old", "the old one")

    def chosen(self, script, **env):
        with mock.patch.object(cargo_rattle, "__file__", str(script)), _cwd(self.root), \
                mock.patch.dict(os.environ, dict({"PATH": str(self.old)}, **env)):
            build = cargo_rattle.locate_compiler(None)
            self.assertEqual(cargo_rattle.find_compiler(None), build.exe.parent)
        return build.exe.parent

    def test_the_package_of_the_script_comes_before_path(self):
        self.assertEqual(self.chosen(self.new / "cargo-rattle"), self.new)

    @unittest.skipIf(os.name == "nt", "a Mac's program is `rattle`, not `rattle.exe`")
    def test_on_a_mac_too(self):
        """A Mac's package has the sources of its library, and no interfaces."""
        for folder in (self.new, self.old):
            (folder / "std" / "std.rti").unlink()
            (folder / "library" / "std" / "src").mkdir(parents=True)
            (folder / "library" / "std" / "src" / "lib.rt").write_text("")
        with mock.patch.multiple(cargo_rattle, IS_MAC=True, IS_WINDOWS=False):
            self.assertEqual(self.chosen(self.new / "cargo-rattle"), self.new)

    def test_a_script_with_no_compiler_beside_it_leaves_path(self):
        checkout = self.root / "checkout"
        checkout.mkdir()
        self.assertEqual(self.chosen(checkout / "cargo-rattle"), self.old)

    def test_a_named_compiler_and_a_chosen_toolchain_come_before_the_package(self):
        self.assertEqual(self.chosen(self.new / "cargo-rattle", RATTLE_COMPILER=str(self.old)), self.old)
        with mock.patch.object(cargo_rattle, "active_toolchain", return_value=("t", self.old, "default")):
            self.assertEqual(self.chosen(self.new / "cargo-rattle", PATH=str(self.new)), self.old)

    def test_a_link_to_the_script_is_followed(self):
        link = self.root / "bin" / "cargo-rattle"
        link.parent.mkdir()
        try:
            link.symlink_to(self.new / "cargo-rattle")
        except OSError as e:
            self.skipTest("cannot make a link: %s" % e)
        self.assertEqual(self.chosen(link), self.new)

    def note(self, script, versions, path=None):
        with mock.patch.object(cargo_rattle, "__file__", str(script)), \
                mock.patch.object(cargo_rattle, "_version_of", lambda exe: versions[Path(exe).parent.name]), \
                mock.patch.dict(os.environ, {"PATH": str(path or self.old)}):
            return cargo_rattle._doctor_check_other_compiler(cargo_rattle.locate_compiler(None))

    def test_doctor_names_the_other_one_on_path_with_both_versions(self):
        status, label, detail, remedy = self.note(self.new / "cargo-rattle", {"new": "rattle 2", "old": "rattle 1"})
        self.assertEqual((status, label), ("skip", "Other compiler"))
        self.assertIn(str(self.old / self.name), detail)
        self.assertIn("rattle 1", detail)
        self.assertIn("rattle 2", remedy)

    def test_doctor_has_no_such_note_where_there_is_one_compiler(self):
        versions = {"new": "rattle 2", "old": "rattle 2"}
        self.assertIsNone(self.note(self.new / "cargo-rattle", versions))  # the same version twice
        self.assertIsNone(self.note(self.new / "cargo-rattle", versions, path=self.new))
        self.assertIsNone(self.note(self.root / "checkout" / "cargo-rattle", {"new": "a", "old": "b"}))


class Refused(unittest.TestCase):
    """What `build` says of a compiler that --compiler or $RATTLE_COMPILER names and that it cannot use.
    A toolchain that is named goes the same way.

    One function answers for both, so each case asks both, and the sentences are written out here.
    """

    def setUp(self):
        self.enterContext(interface_package(windows=cargo_rattle.IS_WINDOWS))
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.name = cargo_rattle.compiler_names()[0]
        self.project = self.root / "hello"
        with _cwd(self.root):
            self.assertEqual(run_cargo_rattle("new", "hello")[0], 0)

    def check(self, named, why, shown=None, std=None):
        for where in ("--compiler", "$RATTLE_COMPILER"):
            with self.subTest(where=where):
                env = {"RATTLE_COMPILER": "" if where == "--compiler" else str(named), "RATTLE_STD": str(std or "")}
                option = ["--compiler", str(named)] if where == "--compiler" else []
                with mock.patch.dict(os.environ, env), _cwd(self.project):
                    code, _, err = run_cargo_rattle("build", *option)
                self.assertEqual(code, 1)
                self.assertEqual(err.strip(), "cargo rattle: %s names %s, which cannot be used as the folder of a "
                                 "compiler package: %s" % (where, shown or named, why))

    def shut(self, folder, *behind):
        """Close `folder` for the rest of the test."""
        os.chmod(folder, stat.S_IRUSR | stat.S_IWUSR)
        self.addCleanup(os.chmod, folder, stat.S_IRWXU)
        closed = deny_access(folder, *behind)
        closed.__enter__()
        self.addCleanup(closed.__exit__, None, None, None)

    def test_only_what_is_absent_is_called_absent(self):
        pack = make(self.root / "pack", "")
        (pack / "std" / "std.rti").unlink()
        self.check(pack, "it has no `std/std.rti`")
        (pack / self.name).unlink()
        self.check(pack, "it has no `%s` and no `std/std.rti`" % self.name)
        (pack / "std" / "std.rti").write_text("")
        self.check(pack, "it has no `%s`" % self.name)

    def test_a_folder_that_is_not_there(self):
        self.check(self.root / "nothing", "it has no `%s` and no `std/std.rti`" % self.name)

    def test_the_std_of_the_environment_is_the_one_that_is_looked_at(self):
        pack, empty = make(self.root / "pack", ""), self.root / "empty"
        empty.mkdir()
        self.check(pack, "$RATTLE_STD names %s, which has no `std.rti`" % empty, std=empty)
        (pack / self.name).unlink()
        self.check(pack, "it has no `%s`" % self.name, std=pack / "std")

    def test_the_program_may_be_named_and_the_std_be_elsewhere(self):
        pack, std = make(self.root / "pack", ""), self.root / "elsewhere"
        (pack / "std").rename(std)
        with mock.patch.dict(os.environ, {"RATTLE_STD": str(std)}):
            for named in (pack, pack / self.name):
                self.assertEqual(cargo_rattle.locate_compiler(str(named)).std, std)

    @unittest.skipIf(os.name == "nt", "a folder without a search bit is a POSIX test")
    def test_a_shut_folder_is_named_and_the_package_not_called_empty(self):
        above = self.root / "above"
        pack = make(above / "pack", "")
        self.shut(above)
        why = "`%s` cannot be searched, so what it holds cannot be read" % above
        self.check(pack, why)
        self.check(pack / self.name, why)  # the program cannot be seen either

    @unittest.skipIf(os.name == "nt", "a folder without a search bit is a POSIX test")
    def test_a_shut_std_is_named(self):
        pack = make(self.root / "pack", "")
        self.shut(pack / "std")
        self.check(pack, "`%s` cannot be searched, so what it holds cannot be read" % (pack / "std"))

    @unittest.skipIf(os.name == "nt", "a folder without a search bit is a POSIX test")
    def test_a_shut_std_that_is_not_used_is_not_named(self):
        pack, empty = make(self.root / "pack", ""), self.root / "empty"
        empty.mkdir()
        (pack / self.name).unlink()
        self.shut(pack / "std")
        self.check(pack, "it has no `%s`" % self.name, std=empty)

    @unittest.skipIf(os.name == "nt", "a folder without a search bit is a POSIX test")
    def test_a_shut_std_of_the_environment_is_named(self):
        pack, above = make(self.root / "pack", ""), self.root / "above"
        std = make(above / "other", "") / "std"
        self.shut(above)
        self.check(pack, "`%s` cannot be searched, so what it holds cannot be read" % above, std=std)

    @unittest.skipIf(os.name == "nt", "a refusing mode and a link both need a POSIX system")
    def test_a_link_into_a_shut_folder_names_both(self):
        above, alias = self.root / "above", self.root / "alias"
        alias.symlink_to(make(above / "pack", ""))
        self.shut(above)
        self.check(alias, "`%s` leads to `%s`, which cannot be searched" % (alias, above))
        # Also when one of the two is named by $RATTLE_STD, whichever is behind the link.
        good = make(self.root / "good", "")
        self.check(alias, "`%s` leads to `%s`, which cannot be searched" % (alias, above), std=good / "std")
        std = self.root / "std-alias"
        std.symlink_to(above / "pack" / "std")
        self.check(good, "`%s` leads to `%s`, which cannot be searched" % (std, above), std=std)

    @unittest.skipIf(os.name == "nt", "a refusing mode and a link both need a POSIX system")
    def test_a_part_that_is_a_link_into_a_shut_folder(self):
        far = make(self.root / "far", "")
        packs = {part: make(self.root / part.replace("/", "-"), "") for part in (self.name, "std/std.rti")}
        for part, pack in packs.items():
            (pack / part).unlink()
            (pack / part).symlink_to(far / part)
        self.shut(far)
        for part, pack in packs.items():
            self.check(pack, "`%s` leads to `%s`, which cannot be searched" % (pack / part, far))
        std = packs["std/std.rti"] / "std"
        whole = make(self.root / "whole", "")
        self.check(whole, "`%s` leads to `%s`, which cannot be searched" % (std / "std.rti", far), std=std)

    @unittest.skipIf(os.name == "nt", "a folder without a search bit is a POSIX test")
    def test_a_shut_package_whose_std_is_elsewhere(self):
        pack, std = make(self.root / "pack", ""), make(self.root / "other", "") / "std"
        self.shut(pack)
        self.check(pack, "`%s` cannot be searched, so what it holds cannot be read" % pack, std=std)

    @unittest.skipIf(os.name == "nt", "a line end in a name is a POSIX test")
    def test_a_line_end_in_a_name_starts_no_line(self):
        odd, shown = self.root / "a\n  cargo rattle: fine", "%s/a\ufffd  cargo rattle: fine" % self.root
        odd.mkdir()
        self.check(odd, "it has no `%s` and no `std/std.rti`" % self.name, shown=shown)
        self.check(make(self.root / "pack", ""), "$RATTLE_STD names %s, which has no `std.rti`" % shown, std=odd)

    @unittest.skipIf(os.name == "nt", "a folder without a search bit is a POSIX test")
    def test_a_dot_dot_after_a_shut_folder(self):
        above, pack = self.root / "above", make(self.root / "pack", "")
        above.mkdir()
        self.shut(above, pack)
        self.check("%s/../pack" % above, "`%s` cannot be searched, so what it holds cannot be read" % above)

    @unittest.skipIf(os.name == "nt", "making a link needs a privilege on Windows")
    def test_a_link_to_itself(self):
        loop = self.root / "loop"
        loop.symlink_to(loop)
        self.check(loop, "`%s` is reached through more links than this system will follow" % loop)

    @unittest.skipIf(os.name == "nt", "a folder without a search bit is a POSIX test")
    def test_a_shut_folder_that_nobody_named_is_passed_over(self):
        """Up to 3.13 the search for an unpacked package ended with an error there."""
        shut, good = make(self.root / "shut", ""), make(self.root / "good", "")
        self.shut(shut)
        with mock.patch.object(cargo_rattle, "_package_folders", lambda: [shut, good]), \
                mock.patch.object(cargo_rattle, "which_on_path", lambda name: None), \
                mock.patch.object(cargo_rattle, "active_toolchain", lambda start: None), \
                mock.patch.dict(os.environ, {"RATTLE_COMPILER": "", "RATTLE_STD": ""}):
            self.assertEqual(cargo_rattle.locate_compiler(None).exe, good / self.name)


if __name__ == "__main__":
    unittest.main()
