# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""A file in specs/, lemmas/ or proofs/ that is no .antt file (a README, the notes of a person or of a coding
agent, `Types.antt.later`) is left out by `prove`, and one line says so. It is never read, never copied, never
part of what `status` compares, and it never looks as if it had been checked. A name that is close to a module's
gets a hint. A link, a pipe, a file for Bazel, a source that is no proof, and two names that a disk which ignores
case would make one, are still refused.

Run: python3 -m unittest discover -s tests -v
"""

import json
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

import test_prove
from test_build import write
from test_cargo_rattle import cargo_rattle


def notes_lines(err):
    return [line for line in err.splitlines() if line.startswith("note: ") and ".antt file, so" in line]


class Strays(test_prove.ProveBase):
    def lib(self, files, name="sift"):
        return self.package(self.work / "p", {name: ("lib", ["std"], files)})

    def test_a_note_in_specs_and_proofs_is_left_out_and_said_once_with_its_name(self):
        pkg = self.lib({"specs/Lib.antt": "-- s\n", "proofs/Lib.antt": "-- p\n",
                        "specs/AGENTS.md": "# hello\n", "proofs/notes.txt": "x\n"})
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        lines = notes_lines(err)
        self.assertEqual(len(lines), 1, err)
        self.assertIn("2 files", lines[0])
        self.assertIn('"crates/sift/specs/AGENTS.md"', lines[0])
        self.assertIn('"crates/sift/proofs/notes.txt"', lines[0])
        self.assertIn("nothing in them is checked", lines[0])
        self.assertIn("Proved `sift`", err)
        # no step was given it, and no copy of it was made
        for command, _ in self.exec.calls:
            self.assertFalse([w for w in command if "AGENTS.md" in w or "notes.txt" in w], command)
        copies = [p.name for p in (pkg / "target" / "prove" / "in").rglob("*") if p.is_file()]
        self.assertNotIn("AGENTS.md", copies)
        self.assertNotIn("notes.txt", copies)

    def test_a_folder_with_no_note_has_no_line(self):
        pkg = self.lib({"specs/Lib.antt": "-- s\n"})
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertEqual(notes_lines(err), [])

    def test_a_name_that_is_close_to_a_module_has_a_hint_and_comes_first(self):
        pkg = self.lib({"proofs/Lib.antt": "-- p\n", "proofs/AAA.md": "x", "proofs/Types.antt.later": "x",
                        "proofs/Old.ANTT": "x", "proofs/Gone.antt~": "x"})
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        line = notes_lines(err)[0]
        for name in ("Types.antt.later", "Old.ANTT", "Gone.antt~"):
            self.assertRegex(line, re.escape(name) + r'" \(not read: a module\'s name ends in exactly \.antt\)')
        self.assertRegex(line, r'"crates/sift/proofs/AAA\.md"(?!\s*\()')
        self.assertLess(line.index("Types.antt.later"), line.index("AAA.md"))

    def test_at_most_five_names_then_and_n_more(self):
        pkg = self.lib({"proofs/Lib.antt": "-- p\n", **{"proofs/n%d.md" % i: "x" for i in range(8)}})
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        line = notes_lines(err)[0]
        self.assertIn("8 files", line)
        self.assertEqual(line.count("crates/sift/"), 5)
        self.assertTrue(line.endswith("and 3 more"), line)

    def test_two_crates_with_notes_give_one_line_for_the_run(self):
        pkg = self.package(self.work / "p", {
            "low": ("lib", ["std"], {"specs/README.md": "x"}),
            "app": ("bin", ["std", "low"], {"src/other.rt": "\n"})})
        write(pkg / "crates/app/specs/NOTES.md", "x")
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertEqual(len(notes_lines(err)), 1, err)
        self.assertIn("README.md", err)

    def test_a_name_with_control_characters_is_shown_as_text(self):
        names = ["x\x1b[2Jy.md", "a\nb.md", "z\u202eevil.md"]
        pkg = self.lib({"proofs/Lib.antt": "-- p\n"})
        made = []
        for name in names:
            try:
                write(pkg / "crates/sift/proofs" / name, "x")
                made.append(name)
            except (OSError, ValueError):
                pass
        self.assertTrue(made)
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertNotIn("\x1b", err)
        self.assertNotIn("\u202e", err)
        self.assertEqual(len(notes_lines(err)), 1, err)
        self.assertEqual(len([l for l in err.splitlines() if "evil" in l or "\\n" in l]), 1)

    def test_a_hidden_file_is_named_and_the_litter_of_a_file_manager_is_not(self):
        pkg = self.lib({"proofs/Lib.antt": "-- p\n", "proofs/.hidden": "x", "proofs/.DS_Store": "x",
                        "specs/Thumbs.db": "x"})
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        line = notes_lines(err)[0]
        self.assertIn("a file", line)
        self.assertIn(".hidden", line)
        self.assertNotIn("DS_Store", err)
        self.assertNotIn("Thumbs", err)

    def test_only_litter_gives_no_line(self):
        pkg = self.lib({"proofs/Lib.antt": "-- p\n", "proofs/.DS_Store": "x"})
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertEqual(notes_lines(err), [])

    def test_a_folder_that_is_named_like_a_module_is_said_not_to_be_one(self):
        pkg = self.lib({"proofs/Lib.antt": "-- p\n", "proofs/Types.antt/inner.antt": "-- p\n"})
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertIn('"crates/sift/proofs/Types.antt/" (a folder, not a module)', notes_lines(err)[0])

    def test_a_note_in_src_is_no_business_of_this_line(self):
        pkg = self.lib({"proofs/Lib.antt": "-- p\n", "src/NOTES.md": "x"})
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)
        self.assertEqual(notes_lines(err), [])

    def test_json_has_a_line_of_its_own_for_what_was_left_out(self):
        pkg = self.lib({"proofs/Lib.antt": "-- p\n", "proofs/AGENTS.md": "x", "proofs/Old.antt.later": "x", "specs/Types.antt/inner.antt": "x"})
        status, out, err = self.prove(pkg, "--message-format", "json")
        self.assertEqual(status, 0, err)
        self.assertEqual(len(notes_lines(err)), 1, err)  # the line for a person stays
        lines = [json.loads(line) for line in out.splitlines()]
        left = [l for l in lines if l["reason"] == "left-out"]
        self.assertEqual(len(left), 1, lines)
        self.assertEqual((left[0]["version"], left[0]["count"]), (1, 3))
        files = {f["file"]: (f["kind"], f["hint"]) for f in left[0]["files"]}
        self.assertEqual(files["crates/sift/proofs/AGENTS.md"], ("file", None))
        self.assertEqual(files["crates/sift/proofs/Old.antt.later"][0], "file")
        self.assertIn("not read", files["crates/sift/proofs/Old.antt.later"][1])
        self.assertEqual(files["crates/sift/specs/Types.antt"], ("folder", "a folder, not a module"))
        self.assertEqual(lines[-1]["reason"], "prove-finished")
        self.assertEqual(lines[-1]["left_out"], 3)
        self.assertLess(lines.index(left[0]), len(lines) - 1)

    def test_json_without_a_note_has_no_such_line_and_no_count(self):
        pkg = self.lib({"proofs/Lib.antt": "-- p\n"})
        status, out, err = self.prove(pkg, "--message-format", "json")
        self.assertEqual(status, 0, err)
        lines = [json.loads(line) for line in out.splitlines()]
        self.assertEqual([l["reason"] for l in lines], ["prove-finished"])
        self.assertNotIn("left_out", lines[0])

    def test_json_names_at_most_fifty_and_counts_all(self):
        pkg = self.lib({"proofs/Lib.antt": "-- p\n", **{"proofs/n%03d.md" % i: "x" for i in range(60)}})
        status, out, err = self.prove(pkg, "--message-format", "json")
        self.assertEqual(status, 0, err)
        left = next(json.loads(l) for l in out.splitlines() if '"left-out"' in l)
        self.assertEqual((left["count"], len(left["files"])), (60, 50))

    # --- what is still refused

    def test_a_source_that_is_no_proof_is_still_refused(self):
        for rel in ("proofs/helper.rt", "specs/helper.rs", "lemmas/x.rt"):
            self.setUp()
            pkg = self.lib({rel: "x"})
            status, _, err = self.prove(pkg)
            self.assertEqual(status, 1, rel)
            self.assertRegex(err, r"may have only \.antt files|is not an \.antt file")
            self.assertNotIn("Proved", err)

    def test_a_link_named_like_a_note_is_still_refused(self):
        pkg = self.lib({"proofs/Lib.antt": "-- p\n"})
        try:
            os.symlink(pkg / "Rattle.json", pkg / "crates/sift/proofs/notes.md")
        except (OSError, NotImplementedError, AttributeError):
            self.skipTest("no symbolic links here")
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 1, err)
        self.assertIn("symbolic link", err)
        self.assertNotIn("Proved", err)

    def test_a_file_for_bazel_is_still_refused_whatever_its_case(self):
        pkg = self.lib({"proofs/Lib.antt": "-- p\n", "proofs/Build.Bazel": "x"})
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 1, err)
        self.assertIn("file for Bazel", err)

    def test_names_that_differ_only_in_case_are_refused(self):
        pkg = self.lib({"proofs/Lib.antt": "-- p\n"})
        write(pkg / "crates/sift/proofs/LIB.ANTT", "-- other\n")
        names = sorted(p.name for p in (pkg / "crates/sift/proofs").iterdir())
        if len(names) < 2:
            self.skipTest("this disk ignores case: the two are one file here")
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 1, err)
        self.assertIn("differ only in upper and lower case", err)
        self.assertNotIn("Proved", err)

    def test_two_modules_that_differ_only_in_case_are_refused(self):
        pkg = self.lib({"proofs/Lib.antt": "-- p\n"})
        write(pkg / "crates/sift/proofs/lib.antt", "-- other\n")
        if len(list((pkg / "crates/sift/proofs").iterdir())) < 2:
            self.skipTest("this disk ignores case: the two are one file here")
        status, _, err = self.prove(pkg)
        self.assertEqual(status, 1, err)
        self.assertIn("differ only in upper and lower case", err)

    def test_a_file_that_the_compiler_finds_by_another_name_is_refused(self):
        """Windows opens `geo.rt` for `mod Geo;`, and Linux, for which the proof is, finds no file."""
        for asked, there in (("Geo.rt", "geo.rt"), ("sub/Deep.rt", "sub/deep.rt"), ("sub\\deep.rt", "sub/deep.rt"), ("geo.rt.", "geo.rt")):
            for windows, ignores in ((False, True), (True, False))[:2 if os.name == "nt" else 1]:
                with self.subTest(asked, windows=windows):
                    self.windows = windows
                    self.setUp()
                    self.exec.reads["sift"], self.exec.includes["sift"] = ["geo.rt"], ["geo.rt", asked]
                    if windows == ("sub" in asked):  # each kind of name in each kind of list
                        self.exec.reads, self.exec.includes = self.exec.includes, self.exec.reads
                    pkg = self.lib({"proofs/Lib.antt": "-- p\n", "src/geo.rt": "// x\n", "src/sub/deep.rt": "// x\n"})
                    with mock.patch.object(cargo_rattle, "_ignores_case", lambda folder: ignores):
                        status, _, err = self.prove(pkg)
                    self.assertEqual(status, 1, err)
                    self.assertIn("the crate `sift` asks for `src/%s`, and on the disk that is `src/" % asked, err)
                    if os.name == "nt":
                        self.assertIn("on the disk that is `src/%s`" % there, err)
                    self.assertNotIn("Proved", err)
                    self.assertNotIn("theorem", self.exec.steps())

    def test_a_file_that_only_the_tests_ask_for_is_looked_at_too(self):
        real = self.exec

        def run(command, cwd, env, what):
            real.reads["sift"] = ["Geo.rt"] if "--tests" in command else ["geo.rt"]
            return real(command, cwd, env, what)
        pkg = self.lib({"proofs/Lib.antt": "-- p\n", "src/geo.rt": "// x\n"})
        with mock.patch.object(cargo_rattle, "_ignores_case", lambda folder: True), mock.patch.object(cargo_rattle, "_prove_exec", run):
            status, _, err = self.prove(pkg)
        self.assertEqual(status, 1, err)
        self.assertIn("asks for `src/Geo.rt`", err)

    def test_a_disk_that_tells_the_letters_apart_leaves_the_names_to_the_compiler(self):
        self.exec.reads["sift"] = ["Geo.rt"]
        self.assertEqual(self.prove(self.lib({"proofs/Lib.antt": "-- p\n", "src/geo.rt": "// x\n"}))[0], 0)

    def test_files_by_their_own_names_are_taken(self):
        """What the text of the crate says is nothing to this: the compiler has read it."""
        self.exec.reads["sift"], self.exec.includes["sift"] = ["geo.rt", "sub/deep.rt"], ["geo.rt"]
        text = "mod geo;\n#[cfg(windows)]\nmod Geo;\nstruct Geo;\n// include_str!(\"Geo.rt\")\nconst PATH: &str = \"Main.rs\";\n"
        pkg = self.lib({"proofs/Lib.antt": "-- p\n", "src/lib.rt": text, "src/geo.rt": "// x\n", "src/sub/deep.rt": "// x\n"})
        with mock.patch.object(cargo_rattle, "_ignores_case", lambda folder: True):
            status, _, err = self.prove(pkg)
        self.assertEqual(status, 0, err)

    def test_the_names_are_compared_in_a_target_folder_elsewhere_too(self):
        for name, status in (("geo.rt", 0), ("Geo.rt", 1)):
            with self.subTest(name):
                self.setUp()
                self.exec.reads["sift"] = [name]
                pkg = self.lib({"proofs/Lib.antt": "-- p\n", "src/geo.rt": "// x\n"})
                with mock.patch.object(cargo_rattle, "_ignores_case", lambda folder: True):
                    ended, _, err = self.prove(pkg, "--target-dir", str(self.work / "elsewhere"))
                self.assertEqual(ended, status, err)
                self.assertEqual("asks for `src/Geo.rt`" in err, status == 1, err)

    def test_where_names_can_differ_there_is_no_proof_without_the_list_of_files(self):
        def cut(line, **new):
            return {key: value for key, value in {**line, **new}.items() if value != "gone"}
        changes = [lambda line: cut(line, files=None), lambda line: cut(line, files="gone"), lambda line: cut(line, files=[]), lambda line: cut(line, files=[{}]),
                   lambda line: cut(line, files=[None]), lambda line: cut(line, included_files=None), lambda line: cut(line, included_files="gone"),
                   lambda line: cut(line, included_files=""), lambda line: cut(line, included_files={}), lambda line: cut(line, included_files=[None])]
        for change in ["refused", "nothing", "cut", *changes]:
            with self.subTest(change):
                self.setUp()
                real = self.exec
                if isinstance(change, str):
                    real.list_ends = change

                def run(command, cwd, env, what):
                    done = real(command, cwd, env, what)
                    if command[1] == "contract-list" and not isinstance(change, str):
                        out = Path(command[command.index("--output") + 1])
                        first, *others = out.read_text(encoding="utf-8").splitlines(True)
                        out.write_text(json.dumps(change(json.loads(first))) + "\n" + "".join(others), encoding="utf-8")
                    return done
                pkg = self.lib({"proofs/Lib.antt": "-- p\n"})
                with mock.patch.object(cargo_rattle, "_ignores_case", lambda folder: True), mock.patch.object(cargo_rattle, "_prove_exec", run):
                    status, _, err = self.prove(pkg)
                self.assertEqual(status, 1, err)
                self.assertIn("gave no list of the files that it read for `sift`", err)
                self.assertNotIn("Proved", err)

    def renamed(self, was, now, pkg):
        """PKG with the file or folder WAS under the name NOW, which this disk has to find by the old name too."""
        os.rename(os.path.normpath(pkg / was), os.path.normpath(pkg / now))
        if not (pkg / was).exists():
            self.skipTest("this disk tells the letters apart")
        with mock.patch.object(cargo_rattle, "_ignores_case", lambda folder: True):
            return self.prove(pkg)

    def test_a_folder_of_a_crate_in_other_letters_is_refused(self):
        for was, now in (("proofs", "Proofs"), ("src", "SRC"), ("src/lib.rt", "src/Lib.rt"), ("../sift", "../Sift"), ("../../crates", "../../Crates"),
                         ("../../Rattle.json", "../../rattle.json")):
            with self.subTest(now):
                self.setUp()
                status, _, err = self.renamed("crates/sift/" + was, "crates/sift/" + now, self.lib({"proofs/Lib.antt": "-- p\n"}))
                self.assertEqual(status, 1, err)
                self.assertIn("does not get there by it", err)
                self.assertNotIn("Proved", err)

    def test_the_disk_of_the_sources_is_asked_and_not_that_of_the_target_folder(self):
        pkg = self.lib({"proofs/Lib.antt": "-- p\n"})
        for ignores, status in ((pkg, 1), (self.work / "elsewhere", 0)):
            with self.subTest(ignores), mock.patch.object(cargo_rattle, "_ignores_case", lambda path: ignores in (path, *path.parents)), \
                    mock.patch.object(cargo_rattle, "_under_another_name", lambda folder, written: written == "proofs"):
                ended, _, err = self.prove(pkg, "--target-dir", str(self.work / "elsewhere"))
            self.assertEqual(ended, status, err)
            self.assertEqual("does not get there by it" in err, status == 1, err)

    def with_a_package_at(self, path):
        """What `prove` says of a package that needs the one in the folder `dep` beside it, by PATH."""
        self.setUp()
        self.package(self.work / "dep", {"dep": ("lib", ["std"], {"proofs/Lib.antt": "-- p\n"})}, name="dep")
        pkg = self.package(self.work / "p", {"sift": ("lib", ["std", "dep"], {"proofs/Lib.antt": "-- p\n"})})
        manifest = json.loads((pkg / "Rattle.json").read_text(encoding="utf-8"))
        for word, meant in zip(("DRIVE", "WORK"), os.path.splitdrive(self.work)):
            path = path and path.replace(word, meant)
        write(pkg / "Rattle.json", json.dumps({**manifest, "packages": {"dep": {"version": "0.1.0", "path": path or (self.work / "dep").as_posix()}}}))
        with mock.patch.object(cargo_rattle, "_ignores_case", lambda folder: True):
            status, _, err = self.prove(pkg)
        return status, err

    def test_the_path_of_another_package_is_taken_as_linux_reads_it(self):
        for path in ("../dep", ".././dep", "..//dep", "../p/../dep", "../P/../dep", "../gone/../dep", None):  # None: the whole path from the root
            with self.subTest(path):
                status, err = self.with_a_package_at(path)
                self.assertEqual(status, 0, err)

    def test_the_disk_that_the_path_begins_on_is_asked_too(self):
        status, err = self.with_a_package_at("../dep")
        self.assertEqual(status, 0, err)
        with mock.patch.object(cargo_rattle, "_ignores_case", lambda path: self.work / "p" in path.parents), \
                mock.patch.object(cargo_rattle, "_under_another_name", lambda folder, written: written == "../dep"):
            status, _, err = self.prove(self.work / "p")
        self.assertEqual(status, 1, err)
        self.assertIn("`../dep` from", err)

    def test_a_path_is_followed_as_linux_does(self):
        base = self.work.resolve() / "places"
        for folder in ("app", "dep", "elsewhere/deep", "elsewhere/dep"):
            (base / folder).mkdir(parents=True)
        for path, found in (("", "app"), (".", "app"), ("..", ""), ("../dep", "dep"), (".//../dep/.", "dep"), ("../gone/../dep", "dep"), ("../gone/a/../../dep", "dep"),
                            ("../DEP/../dep", "dep"), ("../elsewhere/deep/../dep", "elsewhere/dep"), ("../DEP", None), ("../DEP/dep", None), ("../DEP/dep/..", None), ("../dep.", None), ("..\\dep", None), ("../gone", None),
                            ("../DEP/gone/..", None), ("..\\dep/../dep", None), ("../DEP/deep/..", None), ("../dep/../DEP/../dep/x", None), ("../" * 40 + "gone", None)):
            with self.subTest(path):
                self.assertEqual(cargo_rattle._as_linux_finds(base / "app", path), None if found is None else base / found)

    def test_what_a_symbolic_link_says_is_followed_as_linux_does(self):
        base = self.work.resolve() / "places"
        for folder in ("app", "dep/deep", "far/dep"):
            (base / folder).mkdir(parents=True)
        try:
            for name, target in (("good", "dep"), ("bad", "DEP"), ("on", "good"), ("down", os.path.join("dep", "deep")), ("round", "round"), ("whole", base / "far")):
                os.symlink(target, base / name, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("no symbolic links here")
        for path, found in (("../good", "dep"), ("../bad", None), ("../on", "dep"), ("../on/deep", "dep/deep"), ("../down/..", "dep"), ("../bad/../dep", "dep"),
                            ("../whole/dep", "far/dep"), ("../round", None)):
            with self.subTest(path):
                self.assertEqual(cargo_rattle._as_linux_finds(base / "app", path), None if found is None else base / found)

    def test_a_folder_that_may_not_be_listed_is_passed_by_name(self):
        base = self.work.resolve() / "places"
        for folder in ("app", "dep"):
            (base / folder).mkdir(parents=True)
        with mock.patch.object(os, "listdir", side_effect=PermissionError(13, "Permission denied")):
            self.assertEqual(cargo_rattle._as_linux_finds(base / "app", "../dep"), base / "dep")
            self.assertFalse(cargo_rattle._under_another_name(base / "app", "../dep"))
            if os.name == "nt" and (base / "DEP").exists():  # `realpath` gives the disk's own name without the list; for now not asked on a Mac, where it doesn't
                self.assertTrue(cargo_rattle._under_another_name(base / "app", "../DEP"))

    def test_on_windows_the_paths_are_looked_at_on_each_disk(self):
        """There `..\\dep` and `dep.` lead to `dep` also in a folder that tells the letters apart."""
        self.windows = True
        self.setUp()
        with mock.patch.object(cargo_rattle, "_under_another_name", lambda folder, written: written == "proofs"):
            status, _, err = self.prove(self.lib({"proofs/Lib.antt": "-- p\n"}))
        self.assertEqual(status, 1, err)
        self.assertIn("does not get there by it", err)

    def test_a_path_from_the_root_of_a_drive_is_a_whole_one(self):
        (self.work / "dep").mkdir()
        self.assertFalse(cargo_rattle._under_another_name(self.work, Path(os.path.splitdrive(self.work / "dep")[1]).as_posix()))

    def test_a_path_to_nothing_is_left_to_the_message_for_that(self):
        for path in ("gone", "../gone/dep", "gone.", "a\\b"):
            self.assertFalse(cargo_rattle._under_another_name(self.work, path), path)

    def test_a_link_is_followed_before_the_dots_behind_it(self):
        base = self.work.resolve() / "places"
        for folder in ("app", "elsewhere/deep", "elsewhere/dep"):
            (base / folder).mkdir(parents=True)
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(base / "elsewhere/deep"), str(base / "app/link"))
        else:
            os.symlink(base / "elsewhere/deep", base / "app/link", target_is_directory=True)
        self.assertEqual(cargo_rattle._as_linux_finds(base / "app", "link/../dep"), base / "elsewhere/dep")
        (base / "app/dep").mkdir()  # to which Windows gets by the same path
        self.assertEqual(cargo_rattle._under_another_name(base / "app", "link/../dep"), os.name == "nt")

    @unittest.skipUnless(os.name == "nt", "no other system takes these paths")
    def test_the_path_of_another_package_that_only_windows_reads_is_refused(self):
        for path in ("..\\dep", "../DEP", "../dep.", "../dep ", "../gone/../DEP", "../gone/more/../../dep.", "..\\dep/../dep", "../dep/src\\../../dep",
                     "DRIVE../dep", "WORK\\dep"):
            with self.subTest(path):
                status, err = self.with_a_package_at(path)
                self.assertEqual(status, 1, err)
                self.assertIn("does not get there by it", err)

    # --- what the others do with the same folder, and the hashes

    def test_a_note_changes_no_input_that_status_and_the_cache_compare(self):
        pkg = self.lib({"specs/Lib.antt": "-- s\n", "proofs/Lib.antt": "-- p\n", "proofs/notes.md": "one\n"})
        folder = pkg / "crates/sift"
        sums = lambda: {k: cargo_rattle.sha256_file(v) for k, v in cargo_rattle._proof_input_files("sift", folder).items()}
        before = sums()
        self.assertEqual(self.prove(pkg)[0], 0)
        first = self.run_in(pkg, "status", "--json", "--compiler", str(self.compiler))
        write(folder / "proofs/notes.md", "two, and much longer\n")
        write(folder / "proofs/Later.antt.later", "x")
        write(folder / "specs/AGENTS.md", "x")
        self.assertEqual(sums(), before)  # the files that a record keeps the sum of: no note is one
        self.assertEqual(sorted(before), ["sift:proofs/Lib.antt", "sift:specs/Lib.antt", "sift:src/lib.rt"])
        self.assertEqual(self.run_in(pkg, "status", "--json", "--compiler", str(self.compiler)), first)
        write(folder / "proofs/Lib.antt", "-- p changed\n")  # the control: a proof is one
        self.assertNotEqual(sums(), before)

    def test_check_build_and_fmt_do_not_read_a_note(self):
        pkg = self.lib({"proofs/Lib.antt": "-- p\n", "proofs/notes.md": "x", "specs/Later.antt.later": "x"})
        for command in ("check", "build"):
            status, _, err = self.run_in(pkg, command, "--compiler", str(self.compiler))
            self.assertNotIn("not an .antt", err)
            self.assertNotIn("may have only", err)
            self.assertNotIn("notes.md", err)
            self.assertNotIn("Later.antt.later", err)


if __name__ == "__main__":
    unittest.main()
