#!/usr/bin/env python3
# Copyright 2026 Anthropic PBC
# SPDX-License-Identifier: Apache-2.0

"""python3 tools/test_files.py: the tools stay inside the folders they were given (antt_files.py and its users).
Linux and macOS: the cases make symbolic links."""

import collections
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TRUE = shutil.which("true", path=os.defpath) or "/bin/true"
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import antt_files  # noqa: E402


def tool(path):
    """The script at 'path' below tools/, as a module."""
    at = os.path.join(HERE, path)
    sys.path.insert(1, os.path.dirname(at))
    name = "under_test_" + os.path.basename(path)[:-3]
    spec = importlib.util.spec_from_file_location(name, at)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@unittest.skipIf(os.name != "posix", "the cases make symbolic links")
class Files(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.d = os.path.realpath(folder.name)

    def at(self, name):
        return os.path.join(self.d, name)

    def put(self, name, text="mine\n"):
        os.makedirs(os.path.dirname(self.at(name)), exist_ok=True)
        with open(self.at(name), "w", encoding="utf-8") as f:
            f.write(text)
        return self.at(name)

    def got(self, name):
        with open(self.at(name), encoding="utf-8") as f:
            return f.read()

    def link(self, to, name):
        os.makedirs(os.path.dirname(self.at(name)), exist_ok=True)
        os.symlink(self.at(to), self.at(name))

    def test_write_replaces_a_link_and_leaves_what_it_leads_to(self):
        self.put("outside")
        self.link("outside", "in/file")
        antt_files.write(self.at("in/file"), "theirs\n")
        self.assertEqual(self.got("outside"), "mine\n")
        self.assertEqual(self.got("in/file"), "theirs\n")
        self.assertFalse(os.path.islink(self.at("in/file")))

    def test_a_folder_that_became_a_link_is_refused(self):
        self.put("outside/file")
        self.link("outside", "in")
        with self.assertRaises(OSError):
            antt_files.write(self.at("in/file"), "theirs\n")
        with self.assertRaises(OSError):
            antt_files.read_text(self.at("in/file"))
        self.assertEqual(self.got("outside/file"), "mine\n")
        self.assertEqual(os.listdir(self.at("outside")), ["file"])

    def test_read_text_takes_regular_files_only(self):
        os.mkfifo(self.at("pipe"))
        with self.assertRaises(OSError):
            antt_files.read_text(self.at("pipe"))

    def test_private_dir(self):
        antt_files.private_dir(self.at("p"))
        antt_files.private_dir(self.at("p"))
        os.chmod(self.at("p"), 0o777)
        self.assertRaises(OSError, antt_files.private_dir, self.at("p"))

    def test_clear_takes_a_link_and_not_what_is_behind_it(self):
        self.put("outside/file")
        self.link("outside", "in")
        antt_files.clear(self.at("in"))
        self.assertFalse(os.path.lexists(self.at("in")))
        self.assertEqual(self.got("outside/file"), "mine\n")

    def a_set(self, label, folder="f1"):
        """A set for match-laws' plant.py: three families in one folder, all of them admitted."""
        lines = ["  %s%d-%s x = zero" % (k, f, label) for k, f in (("g", 1), ("i", 1), ("g", 2))]
        lines.append("  w3-%s = k" % label)
        part = {"label": label, "sub": "abct"}
        meta = [
            {"fid": f, "folder": folder, "form": "c", "decl": "d = zero", "parts": [part, part]}
            for f in (1, 2, 3)
        ]
        self.put("src/meta.json", json.dumps(meta))
        self.put("src/fam-L.tsv", "".join("%d\tx\ty\tadmitted\t-\t-\n" % f for f in (1, 2, 3)))
        for k in "ve":
            self.put("src/%s/way-L.txt" % k, "a\nb\nc\n")
            for name in ("antt-project.json", "L.json", "L.err"):
                self.put("src/%s/f1/%s" % (k, name), "{}\n")
            self.put("src/%s/f1/Lib.antt" % k, "\n".join(lines) + "\n")

    def run_script(self, path, *args):
        return subprocess.run(
            [sys.executable, "-B", os.path.join(HERE, path), *args],
            capture_output=True,
            text=True,
            timeout=60,
        )

    def plant(self):
        return self.run_script("match-laws/law2/plant.py", self.at("src"), "L", self.at("dst"))

    def test_plant_reads_a_label_as_text_not_as_a_pattern(self):
        self.a_set("a(+)b")
        said = self.plant()
        self.assertEqual(said.returncode, 0, said.stderr)

    def test_plant_makes_nothing_outside_for_a_folder_name_with_a_path(self):
        self.a_set("a", folder="../../escaped")
        self.assertNotEqual(self.plant().returncode, 0)
        self.assertFalse(os.path.lexists(self.at("escaped")))

    def test_match_laws_refuses_a_workspace_with_a_link(self):
        self.put("outside")
        self.link("outside", "root/s/way-run.json")
        said = self.run_script("match-laws/law1/run.py", self.at("root"), "s", "L", "/no/such")
        self.assertIn("is a symbolic link", said.stderr)
        self.assertEqual(self.got("outside"), "mine\n")

    def test_a_label_of_mathlib_s_check_is_one_file_name(self):
        name = tool("../mathlib/tools/check.py").file_name("a/../../b")
        self.assertEqual(os.path.basename(name), name)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root removes what it may not")
    def test_reach_writes_through_no_link_that_it_could_not_remove(self):
        library = os.path.join(HERE, "..", "mathlib")
        os.makedirs(self.at("out"))
        os.symlink(os.path.join(library, "antt-project.json"), self.at("out/antt-project.json"))
        self.put("in/x.antt", "open import mathlib.Aesop.BuiltinRules\n")
        self.put("victim")
        self.link("victim", "out/src/Aesop/BuiltinRules.antt")
        os.chmod(self.at("out/src/Aesop"), 0o500)
        self.addCleanup(os.chmod, self.at("out/src/Aesop"), 0o700)
        said = self.run_script("../mathlib/tools/reach.py", self.at("out"), self.at("in"))
        self.assertNotEqual(said.returncode, 0, said.stdout)
        self.assertEqual(self.got("victim"), "mine\n")

    def library_paths(self, *dirs, check=False):
        said = []
        tool_ = tool("own-library-paths/own_library_paths.py")
        status = tool_.run(list(dirs), [], [], [], check, False, say=said.append)
        return tool_, status, said

    def project(self, text="use B.{b}\n"):
        self.put("p/antt-project.json", '{"name": "l", "src": "src"}')
        self.put("p/src/Lib.antt", "mod A\nmod B\n")
        self.put("p/src/A.antt", text)

    def test_own_library_paths_reads_no_header_outside_the_folders(self):
        self.project()
        self.put("outside.antt", "mod B\n")
        os.unlink(self.at("p/src/Lib.antt"))
        self.link("outside.antt", "p/src/Lib.antt")
        with self.assertRaises(SystemExit):
            self.library_paths(self.at("p"))
        self.assertEqual(self.got("p/src/A.antt"), "use B.{b}\n")

    def test_own_library_paths_writes_through_no_folder_that_became_a_link(self):
        tool_ = tool("own-library-paths/own_library_paths.py")
        self.put("outside/A.antt")
        self.link("outside", "src")
        self.assertRaises(OSError, tool_.replace, self.at("src/A.antt"), "theirs\n")
        self.assertEqual(self.got("outside/A.antt"), "mine\n")

    def test_own_library_paths_is_not_quadratic_in_the_header(self):
        self.project("".join(f"use B.{{b{i}}}\n" for i in range(30000)))
        began = time.process_time()
        _, status, _ = self.library_paths(self.at("p"))
        self.assertEqual(status, 0)
        self.assertLess(time.process_time() - began, 8)
        self.assertTrue(self.got("p/src/A.antt").startswith("use l.B.{b0}\n"))

    def test_own_library_paths_keeps_a_file_name_on_one_line(self):
        self.project()
        self.put("p/src/x\nforged: 1 line.antt", "use B.{b}\n")
        _, _, said = self.library_paths(self.at("p"), check=True)
        self.assertTrue([line for line in said if "forged" in line], said)
        self.assertFalse([line for line in said if "\n" in line], said)

    def run_tool(self, path, *words):
        run = [sys.executable, os.path.join(HERE, path), *words]
        return subprocess.run(run, capture_output=True, text=True, cwd=self.d)

    def test_match_faults_removes_no_tree_under_the_work_folder(self):
        self.put("w/texts/tree/keep")
        said = self.run_tool("match-faults/run.py", "--tree", self.at("w/texts/tree"), "--work", self.at("w"), "--antt", TRUE)
        self.assertIn("--tree lies inside", said.stdout)
        self.assertEqual(self.got("w/texts/tree/keep"), "mine\n")

    def test_match_faults_writes_no_line_after_it_refused(self):
        self.put("t/w/out/line.txt")
        said = self.run_tool("match-faults/run.py", "--tree", self.at("t"), "--work", self.at("t/w"))
        self.assertIn("--work lies inside", said.stdout)
        self.assertEqual(self.got("t/w/out/line.txt"), "mine\n")

    def test_match_faults_copy_leaves_a_link_s_target_alone(self):
        self.put("outside")
        self.put("built", "program")
        self.link("outside", "antt-with-faults")
        antt_files.copy(self.at("built"), self.at("antt-with-faults"))
        self.assertEqual(self.got("outside"), "mine\n")
        self.assertEqual(self.got("antt-with-faults"), "program")

    def test_statement_faults_reports_nowhere_after_a_failed_cleanup(self):
        self.put("tree/keep")
        self.put("victim")
        self.link("victim", "w/out/line.txt.part")
        self.put("w/texts/stuck")
        os.chmod(self.at("w/texts"), 0o500)
        self.addCleanup(os.chmod, self.at("w/texts"), 0o700)
        if os.getuid() == 0:
            self.skipTest("root removes what nobody else can")
        said = self.run_tool("statement-faults/run.py", "--tree", self.at("tree"), "--work", self.at("w"), "--antt", TRUE)
        self.assertNotEqual(said.returncode, 0, said.stdout)
        self.assertEqual(self.got("victim"), "mine\n")

    def test_sketch_sweep_empties_the_folder_that_it_looked_at(self):
        self.put("tree/sketches/keep")
        self.put("tree/t.antt", "data N : Type where\n  z : N\n  s : N \u2192 N\n\nf : N \u2192 N\nf z = z\nf (s n) = f n\n")
        os.makedirs(self.at("other/sub"))
        self.link("other/sub", "tree/link")
        # the system reads this as 'other'; dropping 'link/..' from the text would give 'tree'
        work = self.at("tree/link") + "/.."
        self.run_tool("sketch-sweep/sweep.py", "--tree", self.at("tree"), "--work", work, "--base", TRUE, "--head", TRUE, "--only", "*", "--text", "t.antt")
        self.assertEqual(self.got("tree/sketches/keep"), "mine\n")

    def test_sketch_sweep_reads_texts_that_are_regular_files_only(self):
        sweep = tool("sketch-sweep/sweep.py")
        os.makedirs(self.at("tree"))
        os.symlink("/dev/zero", self.at("tree/t.antt"))
        with self.assertRaises(sweep.CouldNotRun):
            sweep.sketches_of(self.at("tree"), ["t.antt"])
        self.put("short", "abc")
        with self.assertRaises(OSError):
            antt_files.read_source(self.at("short"), most=2)
        self.assertEqual(antt_files.read_source(self.at("short")), "abc")

    def test_second_reading_writes_its_control_project_through_no_link(self):
        self.put("victim/Lib.antt")
        self.link("victim", "out/empty")
        tool("second-reading/run.py").controls(pathlib.Path(TRUE), pathlib.Path(self.at("out")))
        self.assertEqual(self.got("victim/Lib.antt"), "mine\n")
        self.assertEqual(os.listdir(self.at("victim")), ["Lib.antt"])

    def test_migrate_edits_nothing_that_a_link_leads_to(self):
        text = "p : N\np = z\n"
        self.put("outside.antt", text)
        self.link("outside.antt", "root/A.antt")
        refusal = "A.antt:1:1: `p` is private and `w` is `abbrev pub`, so other modules would meet a name: mark `p` `pub`\n"
        said = tool("shown-private/migrate.py").migrate(self.at("root"), refusal, "pub", False)
        self.assertIn(": left: ", said[0])
        self.assertEqual(self.got("outside.antt"), text)

    def test_write_needs_no_right_to_list_the_folders_on_the_way(self):
        if not hasattr(os, "O_PATH") or os.getuid() == 0:
            self.skipTest("Linux, and not as root")
        self.put("closed/in/file")
        os.chmod(self.at("closed"), 0o100)
        self.addCleanup(os.chmod, self.at("closed"), 0o700)
        antt_files.write(self.at("closed/in/file"), "theirs\n")
        self.assertEqual(antt_files.read_text(self.at("closed/in/file")), "theirs\n")

    def test_no_earlier_verdict_outlives_a_run_that_was_refused(self):
        for tool_, tag, words in (
            ("match-faults/run.py", "MATCH-FAULTS ", ()),
            ("statement-faults/run.py", "STATEMENT-FAULTS ", ()),
        ):
            work = "w-" + tool_[:5]
            self.put(work + "/out/line.txt", tag + "GREEN\n")
            self.put(work + "/texts/stuck")
            os.chmod(self.at(work + "/texts"), 0o500)
            self.addCleanup(os.chmod, self.at(work + "/texts"), 0o700)
            if os.getuid() == 0:
                self.skipTest("root removes what nobody else can")
            self.put("tree/keep")
            said = self.run_tool(tool_, "--tree", self.at("tree"), "--work", self.at(work), "--antt", TRUE, *words)
            self.assertNotEqual(said.returncode, 0, said.stdout)
            self.assertTrue(self.got(work + "/out/line.txt").startswith(tag + "COULD NOT RUN"), said.stdout + said.stderr)

    def test_statement_faults_keeps_the_program_it_was_given_by_another_way(self):
        self.put("tree/keep")
        self.put("w/antt-with-faults", "#!/bin/sh\nexit 0\n")
        os.chmod(self.at("w/antt-with-faults"), 0o755)
        self.link("w", "way")
        self.run_tool("statement-faults/run.py", "--tree", self.at("tree"), "--work", self.at("way"), "--antt", self.at("way/antt-with-faults"))
        self.assertTrue(os.path.isfile(self.at("w/antt-with-faults")))

    def test_sketch_sweep_writes_its_line_through_no_link(self):
        self.put("tree/t.antt", "")
        self.put("victim")
        self.link("victim", "w/out/line.txt.part")
        said = self.run_tool("sketch-sweep/sweep.py", "--tree", self.at("tree"), "--work", self.at("w"), "--base", "/no/such", "--head", "/no/such")
        self.assertNotEqual(said.returncode, 0, said.stdout)
        self.assertEqual(self.got("victim"), "mine\n")

    def test_migrate_trusts_no_line_while_a_file_s_name_can_forge_one(self):
        text = "p : N\np = z\n"
        self.put("root/A.antt", text)
        refusal = "A.antt:1:1: `p` is private and `w` is `abbrev pub`, so other modules would meet a name: mark `p` `pub`\n"
        migrate = tool("shown-private/migrate.py").migrate
        for name in ("A.antt:1:1: `p` is private.antt", "x\ny.antt"):
            self.put("root/src/" + name, "")
            said = migrate(self.at("root"), refusal, "pub", False)
            self.assertIn(": left: ", said[0])
            self.assertEqual(self.got("root/A.antt"), text)
            os.unlink(self.at("root/src/" + name))
        self.assertIn(": done: ", migrate(self.at("root"), refusal, "pub", False)[0])

    def test_over_hands_each_name_to_the_dump_as_one_argument(self):
        # stand-ins for everything that over.sh runs; the dump writes down the arguments that it was given
        port = os.path.join(HERE, "..", "mathlib", "tools", "port", "over.sh")
        self.put("top/tools/port/tables.sh", "mkdir -p tables/seal; : > tables/env; : > tables/seal/list\n")
        self.put("top/tools/port/seal.sh", "mkdir -p seal; : > seal/list\n")
        self.put("top/tools/port/link.py", "")
        self.put("work/.mathlib-antt", "")
        for name, body in (
            ("work/lean/dump", 'printf "%s\\0" "$@" > argv'),
            ("work/target-port/release/tr", ":"),
            ("bin/cargo", ":"),
        ):
            os.chmod(self.put(name, "#!/bin/sh\n" + body + "\n"), 0o700)
        names = ["a -l " + self.at("evil"), "«b c»", "*"]
        env = dict(os.environ, PATH=self.at("bin") + os.pathsep + os.environ["PATH"])
        said = subprocess.run(
            ["bash", port, self.at("top"), self.at("work"), *names],
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )
        self.assertEqual(said.returncode, 0, said.stderr)
        given = self.got("work/argv").split("\0")[:-1]
        after = given[given.index("tables/roots.txt") + 1 :]
        self.assertEqual(after, [it for name in names for it in ("-r", name)])

    def mutual_blocks(self, size):
        """mkconv's answer for two mutual blocks of 'size' definitions, of which the first two are one group."""
        lines = []
        for block in "ab":
            lines.append("mutual")
            for k in range(size):
                lines += ["  %s%d : ℕ → ℕ" % (block, k), "  %s%d n = n" % (block, k)]
        self.put("in/Lib.antt", "\n".join(lines) + "\n")
        self.put("in/antt-project.json", "{}\n")
        mkconv = tool("match-laws/law1/mkconv.py")
        stat = collections.Counter()
        mkconv.one_folder(self.at("in"), self.at("out"), {"g": ["a0", "b0"]}, {}, stat)
        return json.loads(self.got("out/law-index.json")), self.got("out/Lib.antt")

    def test_match_laws_copies_no_mutual_block_that_is_long(self):
        asked, _ = self.mutual_blocks(32)
        self.assertEqual((len(asked["pairs"]), asked["notasked"]), (1, []))
        asked, text = self.mutual_blocks(33)
        self.assertEqual(asked["pairs"], [])
        self.assertIn("a mutual block of more than 32 definitions", asked["notasked"][0]["why"])
        # no copy of a block was written
        self.assertNotIn("lawh", text)


if __name__ == "__main__":
    unittest.main()
