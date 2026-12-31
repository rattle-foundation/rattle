# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""What somebody types in the first week with Cargo."""

import errno
import json
import os
import stat
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from test_build import Base, write
from test_cargo_rattle import cargo_rattle


class SaysWhatToTypeInstead(Base):
    def test_a_command_of_cargo_is_answered_with_one_of_ours(self):
        for word, answer in (("info", "cargo rattle search NAME"), ("login", "gh auth login"),
                             ("logout", "gh auth logout"), ("owner", "cargo rattle owners NAME"),
                             ("config", ".rattle/config.toml"), ("generate-lockfile", "cargo rattle lock"),
                             ("package", "cargo rattle pack"), ("fix", "cargo rattle check"),
                             ("rustc", "cargo rattle build -v"), ("pkgid", "cargo rattle metadata"),
                             ("read-manifest", "cargo rattle metadata"), ("verify-project", "cargo rattle metadata")):
            with self.subTest(word=word):
                code, _, err = self.run_in(self.tmp, word)
                self.assertEqual(code, 2, err)
                self.assertIn(answer, err.splitlines()[0])

    def test_a_flag_of_cargo_is_answered_with_what_to_type(self):
        for argv, answer in ((("build", "--all"), "`--workspace`"), (("fmt", "--all"), "`fmt DIR`"),
                             (("build", "--all-targets"), "test --no-run"), (("check", "--tests"), "test --no-run"),
                             (("new", "x", "--vcs", "none"), "git init"),
                             (("add", "x", "--git", "u"), "`--path DIR`"), (("add", "x", "--vers", "1"), "NAME@VERSION")):
            with self.subTest(argv=argv):
                code, _, err = self.run_in(self.tmp, *argv)
                self.assertEqual(code, 2, err)
                self.assertIn(answer, err.splitlines()[0])

    def test_a_flag_for_the_tests_goes_after_the_dashes(self):
        for word in ("--nocapture", "--exact", "--ignored"):
            code, _, err = self.run_in(self.tmp, "test", word)
            self.assertEqual(code, 2, err)
            self.assertIn("cargo rattle test -- " + word, err)

    def test_two_packages_for_add_are_answered(self):
        code, _, err = self.run_in(self.tmp, "add", "one", "two")
        self.assertEqual(code, 2, err)
        self.assertIn("one package at a time", err)


class AddWithFeatures(Base):
    def setUp(self):
        super().setUp()
        self.program = self.project()
        write(self.work / "mylib" / "Rattle.json", json.dumps(
            {"name": "mylib", "version": "0.1.0", "crates": {"mylib": {"root": "src/lib.rt"}},
             "features": {"fast": [], "small": []}}))
        write(self.work / "mylib" / "src" / "lib.rt", "")

    def entry(self):
        return json.loads((self.program / "Rattle.json").read_text(encoding="utf-8"))["packages"]["mylib"]

    def add(self, *flags):
        return self.run_in(self.program, "add", "--path", "../mylib", *flags)

    def test_the_features_are_written_and_join_those_there(self):
        code, out, err = self.add("--features", "fast")
        self.assertEqual(code, 0, err)
        self.assertIn("features of mylib: fast", out)
        code, _, err = self.add("-F", "small", "--no-default-features")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.entry()["features"], ["fast", "small"])
        self.assertIs(self.entry()["default_features"], False)
        code, _, err = self.add("--default-features")
        self.assertEqual(code, 0, err)
        self.assertNotIn("default_features", self.entry())
        self.assertEqual(self.entry()["features"], ["fast", "small"])

    def test_a_feature_that_the_folder_lacks_writes_nothing(self):
        before = (self.program / "Rattle.json").read_bytes()
        code, _, err = self.add("--features", "slow")
        self.assertEqual(code, 1, err)
        self.assertIn("has no feature slow (it has fast, small)", err)
        self.assertEqual((self.program / "Rattle.json").read_bytes(), before)

    def test_an_add_from_an_archive_takes_them_too(self):
        archive = self.work / "mylib.zip"
        with zipfile.ZipFile(archive, "w") as zipped:
            for name in ("Rattle.json", "src/lib.rt"):
                zipped.write(self.work / "mylib" / name, "mylib-0.1.0/" + name)
        code, _, err = self.run_in(self.program, "add", archive.as_uri(), "--features", "fast")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.entry()["features"], ["fast"])


class TreeInverted(Base):
    def setUp(self):
        super().setUp()
        self.program = self.project()
        for name, needs in (("low", []), ("middle", ["low"]), ("other", ["low"])):
            write(self.work / name / "Rattle.json", json.dumps(
                {"name": name, "version": "0.1.0", "crates": {name: {"root": "src/lib.rt"}},
                 "packages": {n: {"version": "0.1.0", "path": "../" + n} for n in needs},
                 "requires": {n: "0.1.0" for n in needs}}))
            write(self.work / name / "src" / "lib.rt", "")
        for name in ("middle", "other"):
            code, _, err = self.run_in(self.program, "add", "--path", "../" + name)
            self.assertEqual(code, 0, err)

    def test_it_lists_who_depends_on_the_package_up_to_the_program(self):
        code, out, err = self.run_in(self.program, "tree", "-i", "low", "--charset", "ascii")
        self.assertEqual(code, 0, err)
        lines = [line.split(" (")[0] for line in out.splitlines()]
        self.assertEqual(lines, ["low v0.1.0", "|-- hello v0.1.0", "|-- middle v0.1.0", "|   `-- hello v0.1.0",
                                 "`-- other v0.1.0", "    `-- hello v0.1.0"])

    def test_a_package_that_is_not_in_the_graph_is_refused(self):
        code, _, err = self.run_in(self.program, "tree", "--invert", "missing")
        self.assertEqual(code, 1, err)
        self.assertIn("no package \"missing\"", err)


class TreeInvertedInAWorkspace(Base):
    def test_the_chosen_members_stand_at_the_top(self):
        ws = self.work / "ws"
        write(ws / "Rattle.json", json.dumps({"workspace": {"members": ["app", "tool", "low"]}}))
        for name, needs in (("app", ["low"]), ("tool", ["low"]), ("low", [])):
            write(ws / name / "Rattle.json", json.dumps(
                {"name": name, "version": "0.1.0", "crates": {name: {"path": ".", "deps": ["std"]}},
                 "packages": {n: {"version": "0.1.0", "path": "../" + n} for n in needs},
                 "requires": {n: "0.1.0" for n in needs}}))
            write(ws / name / "src" / "lib.rt", "")
        for flags, above in (((), ["app", "tool"]), (("-p", "tool"), ["tool"])):
            code, out, err = self.run_in(ws, "tree", "-i", "low", "--charset", "ascii", *flags)
            self.assertEqual(code, 0, err)
            self.assertEqual([line.split()[1] for line in out.splitlines()[1:]], above, out)


class BeforeAnyCommand(Base):
    def test_c_works_as_if_started_in_that_folder(self):
        folder = self.project()
        code, out, err = self.run_in(self.tmp, "-C", str(folder), "locate-project", "--message-format", "plain")
        self.assertEqual(code, 0, err)
        self.assertEqual(Path(out.strip()), folder / "Rattle.json")

    def test_c_with_a_folder_that_is_not_there_is_refused(self):
        code, _, err = self.run_in(self.tmp, "-C", "nowhere", "tree")
        self.assertEqual(code, 1, err)
        self.assertIn("cargo rattle: -C nowhere: ", err)

    def test_capital_v_prints_the_version(self):
        code, out, err = self.run_in(self.tmp, "-V")
        self.assertEqual(code, 0, err)
        self.assertTrue(out.startswith("cargo rattle "), out)

    def test_list_names_each_command_with_its_line(self):
        code, out, err = self.run_in(self.tmp, "--list")
        self.assertEqual(code, 0, err)
        self.assertRegex(out, r"\n    build +\S")
        self.assertRegex(out, r"\n    prove +\S")


class WhereTheManifestIsWrong(Base):
    def said(self, text):
        folder = self.project()
        (folder / "Rattle.json").write_bytes(text.encode())
        code, _, err = self.build(folder)
        self.assertEqual(code, 1, err)
        return err

    def test_a_missing_comma_is_shown_behind_the_entry_that_lacks_it(self):
        err = self.said('{\n  "name": "hello"\n  "version": "0.1.0"\n}\n')
        self.assertIn("Rattle.json:2:18\n 2 |   \"name\": \"hello\"\n   |                  ^ add a `,` here", err)

    def test_an_end_that_is_missing_is_not_called_a_comma(self):
        self.assertIn("^ a `,`, `}` or `]` is missing here", self.said('{"name": "hello"'))

    def test_a_long_line_is_shown_around_the_place(self):
        err = self.said('{"name": "%s" "version": "1"}' % ("x" * 500))
        self.assertLess(max(map(len, err.splitlines()[1:])), 200, err)
        self.assertIn("add a `,` here", err)


class SlipsInTheManifest(Base):
    def built(self, change, code):
        folder = self.project()
        file = folder / "Rattle.json"
        manifest = json.loads(file.read_text(encoding="utf-8"))
        change(manifest)
        file.write_text(json.dumps(manifest), encoding="utf-8")
        got, _, err = self.build(folder)
        self.assertEqual(got, code, err)
        return err

    def test_a_key_that_is_nearly_right_is_named(self):
        err = self.built(lambda m: m["crates"]["hello"].update(dep=[]), 0)
        self.assertIn("did you mean `deps`?", err)

    def test_a_slip_in_crates_is_no_program_of_bazel(self):
        err = self.built(lambda m: m.update(crate=m.pop("crates")), 1)
        self.assertIn('has no `crates`, and has "crate": did you mean `crates`?', err)

    def test_the_wrong_one_of_name_and_version_is_named(self):
        self.assertIn("both text: `version` is 1", self.built(lambda m: m.update(version=1), 1))

    def test_a_missing_one_is_called_missing(self):
        self.assertIn("both text: `version` is missing", self.built(lambda m: m.pop("version"), 1))

    def test_a_version_of_two_numbers_is_warned_about(self):
        self.assertIn('`version` "1.0" in', self.built(lambda m: m.update(version="1.0"), 0))


class SlipsAtAdd(Base):
    def said(self, asked, folder=None):
        code, out, err = self.run_in(folder or self.project(), "add", *asked)
        return code, out + err

    def test_each_slip_names_what_to_type(self):
        folder = self.project()
        for asked, answer in (("serde@1", "serde@1.2.3"), ("serde@^1.0", "three numbers"),
                              ("serde@", "behind the `@` is missing"),
                              ("Serde", "cargo rattle add serde"), ("http://x/y.zip", "https://x/y.zip")):
            code, said = self.said([asked], folder)
            self.assertEqual(code, 1, said)
            self.assertIn(answer, said)

    def test_a_manifest_that_add_makes_is_named(self):
        write(self.work / "mylib" / "Rattle.json", json.dumps(
            {"name": "mylib", "version": "0.1.0", "crates": {"mylib": {"root": "src/lib.rt"}}}))
        write(self.work / "mylib" / "src" / "lib.rt", "")
        empty = self.work / "empty"
        empty.mkdir()
        code, said = self.said(["--path", "../mylib"], empty)
        self.assertEqual(code, 0, said)
        self.assertIn("there was no Rattle.json in this folder, so `add` made one", said)
        code, said = self.said(["--path", "../mylib"], empty)
        self.assertNotIn("made one", said)


class InAFolderOfThePackage(Base):
    def test_the_commands_say_where_the_manifest_is_and_make_no_second_one(self):
        folder = self.project()
        for argv in (("add", "--path", "../../x"), ("remove", "x"), ("tree",), ("metadata",), ("lock",)):
            code, _, err = self.run_in(folder / "src", *argv)
            self.assertEqual(code, 1, err)
            self.assertIn("the one of this package is in %s. Run the command there: cd " % folder, err)
        self.assertFalse((folder / "src" / "Rattle.json").exists())

    def test_outside_a_package_new_is_named(self):
        for argv in (("remove", "x"), ("tree",), ("metadata",)):
            code, _, err = self.run_in(self.work, *argv)
            self.assertEqual(code, 1, err)
            self.assertIn("`cargo rattle new NAME` starts a package", err)

    def test_a_folder_that_is_named_is_taken(self):
        folder = self.project()
        code, _, err = self.run_in(folder / "src", "tree", "..")
        self.assertEqual(code, 0, err)


class AReadOnlyProgram(Base):
    def test_it_is_called_read_only_and_not_running(self):
        folder = self.project()
        self.assertEqual(self.build(folder)[0], 0)
        program = next(p for p in (folder / "target" / "debug").iterdir() if p.stem == "hello" and p.is_file())
        os.chmod(program, stat.S_IREAD)
        self.addCleanup(os.chmod, program, stat.S_IREAD | stat.S_IWRITE)
        write(folder / "src" / "main.rt", "fn main() {}\n")
        with mock.patch("os.replace", side_effect=PermissionError(13, "denied")):
            code, _, err = self.build(folder)
        self.assertEqual(code, 1, err)
        self.assertIn("it is read-only. `cargo rattle clean` removes it", err)


class CleanThatCannot(Base):
    def test_it_says_which_folder_and_what_to_do(self):
        folder = self.project()
        self.assertEqual(self.build(folder)[0], 0)
        refused = OSError(errno.ENOTEMPTY, "Directory not empty", str(folder / "target" / "debug"))
        write(folder / "target" / "prove.lock", "")
        held, locks = [], cargo_rattle._locks_of_a_proof
        with mock.patch.object(cargo_rattle.shutil, "rmtree", side_effect=refused), mock.patch.object(
                cargo_rattle, "_locks_of_a_proof", side_effect=lambda *a: held.extend(locks(*a)) or held):
            code, _, err = self.clean(folder)
        self.assertEqual(code, 1, err)
        self.assertTrue(any(held) and all(file.closed for file in held if file), held)
        self.assertIn("cannot remove %s: Directory not empty." % (folder / "target" / "debug"), err)
        self.assertIn("then run `cargo rattle clean` again", err)


if __name__ == "__main__":
    unittest.main()
