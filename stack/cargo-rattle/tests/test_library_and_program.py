# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""A package with src/lib.rt and src/main.rt, in the commands other than `prove`: the library is the crate
`NAME`, and the program is the crate `NAME_main` above it. `test_prove.LibraryAndProgram` has `prove`.

Run: python3 -m unittest test_library_and_program -v
"""

import json
import unittest
import zipfile
from pathlib import Path

import test_status
from test_build import Base, write
from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle


class Commands(Base):
    def both(self):
        folder = self.project("hello")
        write(folder / "src/lib.rt", "pub fn f() {}\n")
        return folder

    def test_check_and_build_make_both_and_the_program_is_named_after_its_package(self):
        folder = self.both()
        self.assertEqual(self.run_in(folder, "check", "--compiler", str(self.compiler))[0], 0)
        code, _, err = self.build(folder)
        self.assertEqual(code, 0, err)
        self.assertTrue((folder / "target/debug/hello").is_file())
        self.assertFalse((folder / "target/debug/hello_main").exists())

    def test_bin_takes_the_name_of_the_package_as_in_cargo_and_the_name_of_the_crate(self):
        folder = self.both()
        for name in ("hello", "hello_main"):
            code, _, err = self.build(folder, "--bin", name)
            self.assertEqual(code, 0, (name, err))
        code, _, err = self.build(folder, "--bin", "nope")
        self.assertEqual(code, 1)
        self.assertIn("the programs are: hello_main", err)

    def test_run_starts_the_program_and_lib_has_none_to_run(self):
        folder = self.both()
        code, _, err = self.run_in(folder, "run", "--compiler", str(self.compiler))
        self.assertIn("Running `target", err)
        self.assertNotIn("hello_main`", err)
        code, _, err = self.run_in(folder, "run", "--lib", "--compiler", str(self.compiler))
        self.assertEqual(code, 1)
        self.assertIn("--lib has no program to run", err)

    def test_a_library_only_build_makes_no_program(self):
        folder = self.both()
        code, _, err = self.build(folder, "--lib")
        self.assertEqual(code, 0, err)
        self.assertNotIn("build", self.fake.steps())

    def test_pack_takes_both_files_and_the_manifest_stays_as_written(self):
        folder = self.both()
        with _cwd(folder):
            code, out, err = run_cargo_rattle("pack")
        self.assertEqual(code, 0, err)
        names = zipfile.ZipFile(next(folder.glob("*.zip"))).namelist()
        self.assertIn("hello-0.1.0/src/lib.rt", names)
        self.assertIn("hello-0.1.0/src/main.rt", names)
        manifest = json.loads(zipfile.ZipFile(next(folder.glob("*.zip"))).read("hello-0.1.0/Rattle.json"))
        self.assertEqual(sorted(manifest["crates"]), ["hello"])  # `hello_main` is made when it is read

    def test_metadata_and_tree_name_the_crates_of_the_manifest_only(self):
        folder = self.both()
        code, out, _ = self.run_in(folder, "metadata")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["root"]["package"]["crates"], ["hello"])

    def test_a_package_that_has_both_is_a_dependency_by_its_library_and_its_program_is_not_built(self):
        folder = self.project("app", extra={"packages": {"extra": {"version": "1.2.3", "path": "../extra"}}})
        manifest = json.loads((folder / "Rattle.json").read_text())
        manifest["crates"]["app"]["deps"] = ["std", "extra"]
        write(folder / "Rattle.json", json.dumps(manifest))
        write(self.work / "extra/Rattle.json", json.dumps({"name": "extra", "version": "1.2.3", "crates": {
            "extra": {"path": ".", "deps": ["std"]}}}))
        write(self.work / "extra/src/lib.rt", "pub fn e() {}\n")
        write(self.work / "extra/src/main.rt", "fn main() {}\n")
        code, _, err = self.build(folder)
        self.assertEqual(code, 0, err)
        command, = self.fake.commands("build")
        members = [a.partition("=")[0] for a in command if a.startswith(("extra=", "extra_main=", "app="))]
        self.assertEqual(members, ["extra", "app"])  # not `extra_main`
        self.assertEqual(self.fake.steps().count("build"), 1)

    def test_the_program_of_a_package_cannot_be_named_by_a_crate_of_another(self):
        folder = self.project("app", extra={"packages": {"extra": {"version": "1.2.3", "path": "../extra"}}})
        manifest = json.loads((folder / "Rattle.json").read_text())
        manifest["crates"]["app"]["deps"] = ["std", "extra_main"]
        write(folder / "Rattle.json", json.dumps(manifest))
        write(self.work / "extra/Rattle.json", json.dumps({"name": "extra", "version": "1.2.3", "crates": {
            "extra": {"path": ".", "deps": ["std"]}}}))
        write(self.work / "extra/src/lib.rt", "pub fn e() {}\n")
        write(self.work / "extra/src/main.rt", "fn main() {}\n")
        code, _, err = self.build(folder)
        self.assertEqual(code, 1)
        self.assertIn("which is a program, not a library", err)


class Status(test_status.StatusTests):
    """A verdict of the program covers the library, and the program's own record does not fail on the files
    of the folder that are the library's (its proofs/ and specs/)."""

    def package(self):
        test_status.write_package(self.dir, {"app": {"path": ".", "deps": ["std"]}}, {
            "src/lib.rt": "pub fn lib_fn() {}\n", "src/main.rt": "fn main() {}\n",
            "proofs/Lib.antt": "-- p\n", "specs/Lib.antt": "-- s\n"})

    def test_before_a_proof_both_are_unproved_and_after_it_both_are_proved(self):
        self.package()
        states = {c["name"]: c["state"] for c in self.report()["crates"]}
        self.assertEqual(states, {"app": "unproved", "app_main": "unproved"})
        self.verdict()
        states = {c["name"]: c["state"] for c in self.report()["crates"]}
        self.assertEqual(states, {"app": "proved", "app_main": "proved"})

    def test_a_change_of_the_librarys_proof_or_of_main_is_seen(self):
        self.package()
        self.verdict()
        self.edit("proofs/Lib.antt", "-- changed\n", keep_time=False)
        self.assertEqual({c["name"]: c["state"] for c in self.report()["crates"]}["app"], "unproved")
        self.verdict()
        self.edit("src/main.rt", "fn main() { let _x = 1; }\n", keep_time=False)
        self.assertEqual({c["name"]: c["state"] for c in self.report()["crates"]}["app_main"], "unproved")


for _name in [n for n in dir(Status) if n.startswith("test_") and n not in (
        "test_before_a_proof_both_are_unproved_and_after_it_both_are_proved",
        "test_a_change_of_the_librarys_proof_or_of_main_is_seen")]:
    setattr(Status, _name, None)  # the base class's own tests run in test_status

if __name__ == "__main__":
    unittest.main()
