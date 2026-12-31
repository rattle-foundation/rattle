# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""`cargo rattle build` takes a package of `packages` whose crates have other names than the package.
It refuses the names of the library, `OTHER___MORE`, which says that it is OTHER's, and over 128 characters.

Run: python3 -m unittest discover -s tests -v
"""

import json
import unittest

import test_build
from test_build import write


class CrateNames(test_build.Base):
    def program(self, crate, name="hello"):
        write(self.work / "extra/Rattle.json", json.dumps({
            "name": "extra", "version": "1.2.3",
            "crates": {crate: {"path": ".", "deps": ["std"]}}}))
        write(self.work / "extra/src/lib.rt", "pub fn good() {}\n")
        return self.project(name, extra={
            "crates": {name: {"path": ".", "deps": ["std", crate]}},
            "packages": {"extra": {"version": "1.2.3", "path": "../extra"}}})

    def test_a_crate_with_another_name_builds(self):
        code, out, err = self.build(self.program("other"))
        self.assertEqual(code, 0, out + err)

    def test_a_crate_with_the_name_of_one_of_the_library_is_refused(self):
        for name in ("core", "os", "access", "heap", "global", "alloc", "std"):
            code, out, err = self.build(self.program(name, "with_" + name))
            self.assertEqual(code, 1, out + err)
            self.assertIn("the crate \"%s\" of " % name, err)
            self.assertIn("Rattle.json has the name of a crate in Rattle's library: give it another name", err)
            self.assertNotIn("later version", err)

    def test_a_crate_with_the_name_of_an_optional_one_of_the_library_builds(self):
        for name in ("arena", "bump", "gpu", "half"):
            code, out, err = self.build(self.program(name, "with_" + name))
            self.assertEqual(code, 0, out + err)

    def test_add_takes_a_package_named_after_an_optional_crate_of_the_library(self):
        write(self.work / "half/Rattle.json", json.dumps({
            "name": "half", "version": "1.0.0", "crates": {"half": {"path": ".", "deps": ["std"]}}}))
        write(self.work / "half/src/lib.rt", "pub fn good() {}\n")
        code, out, err = self.run_in(self.work, "pack", "half")
        self.assertEqual(code, 0, out + err)
        archive = (self.work / "half-1.0.0.zip").as_uri()
        project = self.project("hello")
        code, out, err = self.run_in(project, "add", archive)
        self.assertEqual(code, 0, out + err)
        code, out, err = self.build(project)
        self.assertEqual(code, 0, out + err)
        code, out, err = self.run_in(project, "remove", "half")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn('"half"', (project / "Rattle.json").read_text(encoding="utf-8"))

    def test_a_package_that_means_the_librarys_crate_is_refused_beside_another_packages_one(self):
        """`user` names `gpu` and requires no package that brings it, so it means the library's crate; the program
        also takes a package whose crate has that name."""
        for folder, name, crate, deps in (("user", "user", "user", ["std", "gpu"]), ("dev", "dev", "gpu", ["std"])):
            write(self.work / folder / "Rattle.json", json.dumps({
                "name": name, "version": "1.0.0", "crates": {crate: {"path": ".", "deps": deps}}}))
            write(self.work / folder / "src/lib.rt", "pub fn good() {}\n")
        project = self.project("hello", extra={
            "crates": {"hello": {"path": ".", "deps": ["std", "user"]}},
            "packages": {"user": {"version": "1.0.0", "path": "../user"},
                         "dev": {"version": "1.0.0", "path": "../dev"}}})
        code, out, err = self.build(project)
        self.assertEqual(code, 1, out + err)
        self.assertIn("the crate `user` of the package `user` needs `gpu`", err)
        self.assertIn("the package `dev` brings a crate of that name", err)

    def test_a_crate_with_the_name_of_a_device_of_windows_is_refused(self):
        for name in ("con", "nul", "com1"):
            code, out, err = self.build(self.program(name, "with_" + name))
            self.assertEqual(code, 1, out + err)
            self.assertIn("`%s` is the name of a device of Windows" % name, err)

    def test_three_underscores_say_whose_crate_it_is(self):
        code, out, err = self.build(self.program("extra___codec"))
        self.assertEqual(code, 0, out + err)
        code, out, err = self.build(self.program("http___codec", "second"))
        self.assertEqual(code, 1, out + err)
        self.assertIn("`extra` before `___`", err)

    def test_a_crate_of_more_than_128_characters_is_refused(self):
        code, out, err = self.build(self.program("extra_" + "a" * 123))
        self.assertEqual(code, 1, out + err)
        self.assertIn("at most 128 characters", err)

    def test_a_crate_named_after_its_package_and_more_builds(self):
        code, out, err = self.build(self.program("extra_more"))
        self.assertEqual(code, 0, out + err)


class TwoProjectsOfOneName(CrateNames.__base__):
    def test_two_requires_with_another_from_stop_the_build_and_name_both(self):
        for name, address in (("one", "github.com/someone/ascii"), ("two", "github.com/other/ascii")):
            write(self.work / name / "Rattle.json", json.dumps({
                "name": name, "version": "0.1.0", "crates": {name: {"path": ".", "deps": ["std"]}},
                "requires": {"ascii": {"version": "0.2.0", "from": address}}}))
            write(self.work / name / "src/lib.rt", "pub fn good() {}\n")
        write(self.work / "ascii/Rattle.json", json.dumps(
            {"name": "ascii", "version": "0.2.0", "crates": {"ascii": {"path": ".", "deps": ["std"]}}}))
        write(self.work / "ascii/src/lib.rt", "pub fn good() {}\n")
        project = self.project("hello", extra={
            "crates": {"hello": {"path": ".", "deps": ["std"]}},
            "packages": {name: {"version": version, "path": "../" + name}
                         for name, version in (("one", "0.1.0"), ("two", "0.1.0"), ("ascii", "0.2.0"))}})
        code, out, err = self.build(project)
        self.assertEqual(code, 1, out + err)
        self.assertIn('the package `one` requires ascii from "github.com/someone/ascii", while the package `two` '
                      'requires it from "github.com/other/ascii"', err)


class MissingPackage(CrateNames.__base__):
    def test_the_build_prints_the_line_to_add(self):
        write(self.work / "one/Rattle.json", json.dumps({
            "name": "one", "version": "0.1.0", "crates": {"one": {"path": ".", "deps": ["std"]}},
            "requires": {"ascii": {"version": "0.2.0", "from": "github.com/someone/ascii"}}}))
        write(self.work / "one/src/lib.rt", "pub fn good() {}\n")
        project = self.project("hello", extra={
            "crates": {"hello": {"path": ".", "deps": ["std", "one"]}},
            "packages": {"one": {"version": "0.1.0", "path": "../one"}}})
        code, out, err = self.build(project)
        self.assertEqual(code, 1, out + err)
        self.assertIn('"ascii": {"version": "0.2.0", "from": "github.com/someone/ascii"}', err)
        self.assertIn("cargo rattle add ascii@0.2.0", err)


class EditedVendorFolder(CrateNames.__base__):
    """A folder that `vendor` wrote is compared with its .cargo-checksum.json: an edit builds, with a warning."""

    def project_with_vendored(self):
        project = self.project("hello", extra={
            "crates": {"hello": {"path": ".", "deps": ["std", "extra"]}},
            "packages": {"extra": {"version": "1.2.3", "path": "vendor/extra"}}})
        folder = project / "vendor/extra"
        write(folder / "Rattle.json", json.dumps(
            {"name": "extra", "version": "1.2.3", "crates": {"extra": {"path": ".", "deps": ["std"]}}}))
        write(folder / "src/lib.rt", "pub fn good() {}\n")
        write(folder / "src/more.rt", "pub fn more() {}\n")
        test_build.cargo_rattle._write_checksum(folder, "0" * 64)
        return project, folder

    def test_an_untouched_folder_builds_without_a_word(self):
        project, _ = self.project_with_vendored()
        code, out, err = self.build(project)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("edited", out + err)

    def test_changed_added_and_removed_files_are_named(self):
        project, folder = self.project_with_vendored()
        write(folder / "src/lib.rt", "pub fn good() { }\n")
        (folder / "src/more.rt").unlink()
        write(folder / "src/new.rt", "")
        code, out, err = self.build(project)
        self.assertEqual(code, 0, out + err)
        self.assertIn("warning: the vendored package `extra` was edited", err)
        for words in ('"src/lib.rt" changed', '"src/more.rt" is gone', '"src/new.rt" was added'):
            self.assertIn(words, err)

    def test_a_checksum_file_that_cannot_be_read_is_said(self):
        project, folder = self.project_with_vendored()
        write(folder / ".cargo-checksum.json", "[1]")
        code, out, err = self.build(project)
        self.assertEqual(code, 0, out + err)
        self.assertIn(".cargo-checksum.json", err)


class DisabledOptionalPackage(CrateNames.__base__):
    """An optional package that no feature turns on leaves its crates out of `deps`, whatever their names are."""

    def optional(self, *deps):
        write(self.work / "extra/Rattle.json", json.dumps({
            "name": "extra", "version": "1.2.3", "crates": {"other": {"path": ".", "deps": ["std"]}}}))
        write(self.work / "extra/src/lib.rt", "pub fn good() {}\n")
        return self.project("hello", extra={
            "crates": {"hello": {"path": ".", "deps": ["std", *deps]}},
            "packages": {"extra": {"version": "1.2.3", "path": "../extra", "optional": True}}})

    def test_its_crate_of_another_name_is_left_out(self):
        code, out, err = self.build(self.optional("other"))
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("extra", out + err)

    def test_it_is_built_when_it_is_turned_on(self):
        code, out, err = self.build(self.optional("other"), "--all-features")
        self.assertEqual(code, 0, out + err)
        self.assertIn("Compiling extra v1.2.3", out + err)

    def test_a_name_that_no_package_brings_stays_refused(self):
        code, out, err = self.build(self.optional("other", "nobody"))
        self.assertEqual(code, 1, out + err)
        self.assertIn("needs `nobody`, which is neither", err)


if __name__ == "__main__":
    unittest.main()
