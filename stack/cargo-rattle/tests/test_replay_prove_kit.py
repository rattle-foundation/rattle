# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""replay-prove-kit.py: the kit that it makes holds only what the given compiler made, from the texts of the other kit.

Run: python3 -m unittest discover -s tests -v
"""

import contextlib
import importlib.util
import io
import json
import re
import shutil
import subprocess
import unittest
from concurrent.futures import Future
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest import mock

from test_build import make_compiler, write
from test_cargo_rattle import SCRIPT, cargo_rattle
from test_prove import ProveBase, seal
from test_prove_recheck import replayed

COMMIT = "1" * 40


def program(name):
    loader = SourceFileLoader(re.sub(r"\W", "_", name), str(Path(SCRIPT).with_name(name)))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


tool = program("replay-prove-kit.py")


class Pool:
    """A pool that runs a step only when the tool waits for one, the last begun first. So what the tool begins too early is seen each
    time, and not only when the threads happen to run that way."""

    def __init__(self, test):
        self.test, self.begun, self.ended, self.most = test, [], set(), 0

    def __call__(self, jobs):
        self.jobs = jobs
        return contextlib.nullcontext(self)

    def submit(self, run, compiler, work, step):
        reads = {part for word in step["args"] + [step["copy_from"] or ""] for part in (word, word.partition("=")[2])} - set(step["writes"])
        early = [path for s in self.test.recipe for path in s["writes"] if path in reads - self.ended]
        self.test.assertEqual(early, [], "%s of %s began before these were made" % (step["mnemonic"], step["label"]))
        self.begun.append((Future(), step, lambda: run(compiler, work, step)))
        self.most = max(self.most, len(self.begun))
        return self.begun[-1][0]

    def wait(self, running, return_when):
        future, step, run = self.begun.pop()
        future.set_result(run())
        self.ended.update(step["writes"])
        return {future}, set(running) - {future}


class Replay(ProveBase):
    def setUp(self):
        super().setUp()
        self.recipe = replayed(json.loads((self.kit / "recipe.json").read_text()))
        for name in tool.packer.LIBRARY:
            write(self.kit / ("source/library/%s/src/lib.rt" % name), "fn f() {}\n")
        self.pack()
        self.other = make_compiler(self.tmp / "other")
        self.exe = self.other / cargo_rattle.compiler_names()[0]
        self.exe.write_bytes(b"another build")
        self.out = self.other / "prove"
        self.calls, self.answer = [], {}
        for patcher in (mock.patch.object(tool.cargo_rattle, "_prove_exec", self.step),
                        mock.patch.object(tool, "check_commit", lambda compiler, commit, unstamped: self.assertEqual(commit, COMMIT)),
                        mock.patch.object(tool.cargo_rattle, "IS_WINDOWS", False)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def pack(self):
        write(self.kit / "recipe.json", json.dumps(self.recipe))
        seal(self.compiler)
        listed = json.loads((self.kit / "KIT.json").read_text())
        write(self.kit / "KIT.json", json.dumps(dict(listed, commit=COMMIT)))

    def step(self, command, cwd, env, what):
        """The compiler: each result says who made it."""
        self.calls.append(what)
        self.assertEqual((command[0], list(env)), (str(self.exe), ["GLIBC_TUNABLES"]), "a step sees nothing else of the environment")
        step = next(s for s in self.recipe if s["args"] == command[1:])
        for path in step["writes"]:
            if command[1] == "logic":
                write(Path(cwd) / path / "libraries", "made here: " + path)
                write(Path(cwd) / (path + ".cache") / "big", "of antt")
            else:
                write(Path(cwd) / path, "made here: " + path)
        return self.answer.get(what, lambda cwd: (0, "", ""))(Path(cwd))

    def run_tool(self, *more):
        said = io.StringIO()
        with contextlib.redirect_stdout(said), contextlib.redirect_stderr(said):
            try:
                tool.main(["--kit", str(self.kit), "--compiler", str(self.exe), "--out", str(self.out), *more])
                status = 0
            except SystemExit as stop:
                status = stop.code
        return status, said.getvalue()

    def refused(self, why, calls=None):
        status, said = self.run_tool()
        self.assertNotEqual(status, 0, said)
        self.assertIn(why, said if isinstance(status, int) else str(status))
        self.assertEqual(sorted(p.name for p in self.other.iterdir()), [self.exe.name, "std"], "nothing is left of it")
        if calls is not None:
            self.assertEqual(len(self.calls), calls)

    def made(self, *more):
        """Runs the tool, and returns {file: text} of the kit that it made."""
        status, said = self.run_tool(*more)
        self.assertEqual(status, 0, said)
        self.assertEqual(len(self.calls), len(self.recipe))
        self.assertEqual(sorted(p.name for p in self.other.iterdir()), ["prove", self.exe.name, "std"])
        kit = cargo_rattle.Kit.load(cargo_rattle.Compiler(self.exe, self.other / "std"), sealed=False)
        self.assertEqual(kit.data["commit"], COMMIT)
        return {rel: (self.out / rel).read_text() for rel in kit.data["files"]}

    def test_the_kit_holds_what_this_compiler_made_from_the_texts_of_the_other(self):
        old = {rel: (self.kit / rel).read_text() for rel in json.loads((self.kit / "KIT.json").read_text())["files"]}
        new = self.made()
        self.assertEqual(set(new), set(old))
        for rel in old:
            if rel.startswith("prebuilt/"):
                self.assertTrue(new[rel].startswith("made here"), rel)
            else:
                self.assertEqual(new[rel], old[rel], rel)

    def test_a_step_begins_only_when_what_it_reads_is_made(self):
        for jobs in (1, 4):
            with self.subTest(jobs=jobs):
                self.calls.clear()
                pool = Pool(self)
                with mock.patch.object(tool, "ThreadPoolExecutor", pool), mock.patch.object(tool, "wait", pool.wait):
                    self.made("--jobs", str(jobs))
                self.assertEqual((pool.jobs, pool.most), (jobs, jobs))
                shutil.rmtree(self.out)

    def test_what_changes_in_the_other_kit_meanwhile_is_not_in_the_new_one(self):
        was = (self.kit / "source/library/core/src/lib.rt").read_text()

        def change(cwd):
            write(self.kit / "source/library/core/src/lib.rt", "fn g() {}\n")
            write(self.kit / "logic.hashes", "others")
            return 0, "", ""
        self.answer["interface of //library/core:core"] = change
        new = self.made()
        self.assertEqual(new["source/library/core/src/lib.rt"], was)
        self.assertNotEqual(new["logic.hashes"], "others")

    def test_a_result_among_the_texts_is_refused(self):
        for folder in (tool.BIN, "Bazel-Out/other"):
            with self.subTest(folder):
                planted = "source/%s/library/core/more.contracts" % folder
                write(self.kit / planted, "made elsewhere")
                self.pack()
                self.refused(planted, calls=0)
                shutil.rmtree(self.kit / "source" / folder.split("/")[0])

    def test_a_package_is_proved_with_it(self):
        self.assertEqual(self.run_tool()[0], 0)
        pkg = self.package(self.work / "p", {"app": ("bin", ["std"], {})})
        status, _, err = self.run_in(pkg, "prove", "--compiler", str(self.other))
        self.assertEqual(status, 0, err)
        self.assertIn("Proved `app`", err)

    def test_a_step_on_windows_gets_a_folder_for_temporary_files_that_goes_with_it(self):
        folders = []

        def look(command, cwd, env, what):
            self.assertEqual((set(env), env["TEMP"]), ({"GLIBC_TUNABLES", "TEMP", "TMP"}, env["TMP"]))
            write(Path(env["TEMP"]) / "tables", "of a worker")
            folders.append(Path(env["TEMP"]))
            return 0, "", ""
        step = {"mnemonic": "RattleTheorem", "label": "//library/core:core", "args": ["theorem"], "writes": [], "copy_from": None}
        with mock.patch.object(tool.cargo_rattle, "IS_WINDOWS", True), mock.patch.object(tool.cargo_rattle, "_prove_exec", look):
            tool.run_step(self.exe, self.tmp, step)
        self.assertEqual([folder.exists() for folder in folders], [False])

    def test_a_step_that_ends_badly_leaves_no_kit(self):
        self.answer["theorem of //library/alloc:alloc"] = lambda cwd: (1, "", "error: a goal of alloc\n")
        self.refused("error: a goal of alloc")

    def test_a_step_that_makes_no_result_leaves_no_kit(self):
        def lost(cwd):
            (cwd / tool.BIN / "library/os/os.contracts.records").unlink()
            return 0, "", ""
        self.answer["contracts of //library/os:os"] = lost
        self.refused("made no " + tool.BIN + "/library/os/os.contracts.records")

    def test_a_step_that_leaves_what_was_copied_for_it_leaves_no_kit(self):
        def nothing(cwd):
            (cwd / tool.BIN / "bazel/checked_linux_logic/libraries").write_bytes((cwd / tool.BIN / "bazel/checked_logic/libraries").read_bytes())
            return 0, "", ""
        self.answer["logic of //bazel:checked_linux_logic"] = nothing
        self.refused("left %s/bazel/checked_linux_logic as it was" % tool.BIN)

    def test_a_compiler_that_checks_no_proof_makes_no_kit(self):
        note = "note: this build checks no proof\n"
        for out, err in (("", note), ("3 goals", note), (note, "")):
            with self.subTest(out=out):
                self.answer["theorem of //library/core:core"] = lambda cwd: (0, out, err)
                self.refused("said that it checks no proof")

    def test_a_compiler_that_changes_meanwhile_makes_no_kit(self):
        def change(cwd):
            self.exe.write_bytes(b"a third build")
            return 0, "", ""
        self.answer["typing of //library/std:std"] = change
        self.refused("changed while it ran")

    def test_the_kit_names_the_compiler_that_ran_its_steps(self):
        seal, ran = tool.packer.seal, tool.packer.sha256_of(self.exe)

        def late(new, *rest):
            self.exe.write_bytes(b"a third build")
            seal(new, *rest)
        with mock.patch.object(tool.packer, "seal", late):
            self.assertEqual(self.run_tool()[0], 0)
        self.assertEqual(json.loads((self.out / "KIT.json").read_text())["compiler_sha256"], ran)

    def test_the_compiler_that_says_its_commit_is_the_one_that_runs(self):
        with mock.patch.object(tool, "check_commit", lambda *_: self.exe.write_bytes(b"a third build")):
            self.refused("changed while it ran")

    def test_a_text_or_a_result_that_changes_meanwhile_leaves_no_kit(self):
        for changed in ("library/core/src/lib.rt", "library/core/src/more.rt", tool.BIN + "/bazel/logic.hashes",
                        tool.BIN + "/library/core/core.rti", tool.BIN + "/bazel/checked_logic/libraries"):
            with self.subTest(changed):
                self.answer["typing of //library/std:std"] = lambda cwd: (write(cwd / changed, "made elsewhere"), (0, "", ""))[1]
                self.refused("changed while the steps ran")
        self.answer["typing of //library/std:std"] = lambda cwd: (write(cwd.parent / "kit/source/library/core/src/lib.rt", "x"), (0, "", ""))[1]
        self.refused("lib.rt has another size")

    def test_a_step_that_makes_an_empty_folder_leaves_no_kit(self):
        def empty(cwd):
            (cwd / tool.BIN / "bazel/checked_logic/libraries").unlink()
            return 0, "", ""
        self.answer["logic of //bazel:checked_logic"] = empty
        self.refused("made no " + tool.BIN + "/bazel/checked_logic")

    def test_a_step_that_takes_too_long_leaves_no_kit(self):
        def late(cwd):
            raise tool.cargo_rattle.StepTimedOut("the typing took more than 3600 seconds")
        self.answer["typing of //library/std:std"] = late
        self.refused("the typing took more than 3600 seconds")

    def test_a_compiler_that_is_not_there_is_named(self):
        self.exe.rename(self.tmp / "away")
        self.addCleanup((self.tmp / "away").rename, self.exe)
        status, said = self.run_tool()
        self.assertEqual((status, self.calls), (1, []), said)
        self.assertIn("%s is no file" % self.exe, said)

    def test_a_kit_that_is_not_whole_is_refused_before_the_first_step(self):
        write(self.kit / "source/library/core/src/lib.rt", "fn g() {}\n")
        self.refused("library/core/src/lib.rt", calls=0)

    def test_a_recipe_that_leaves_a_result_out_is_refused_before_the_first_step(self):
        self.recipe = [s for s in self.recipe if s["args"][0] != "theorem" or not s["label"].endswith(":heap")]
        self.pack()
        self.refused("the recipe of the proof kit", calls=0)

    def test_a_file_that_the_other_kit_does_not_list_is_left_out(self):
        for planted in ("source/%s/bazel/checked_logic/more.oantt" % tool.BIN, "source/library/core/src/more.rt"):
            write(self.kit / planted, "made elsewhere")
        self.assertEqual([rel for rel in self.made() if "more" in rel], [])

    def test_a_folder_that_is_no_kit_is_refused(self):
        (self.kit / "KIT.json").unlink()
        self.refused("it has no KIT.json", calls=0)
        for text in ("{", "[]", "{}", '{"format": 1}'):
            with self.subTest(text):
                write(self.kit / "KIT.json", text)
                self.refused("KIT.json can't be read", calls=0)

    def test_a_kit_of_another_format_or_library_is_refused(self):
        listed = json.loads((self.kit / "KIT.json").read_text())
        for other in ({"format": 2}, {"library": ["core"]}, {"files": []}):
            with self.subTest(other):
                write(self.kit / "KIT.json", json.dumps(dict(listed, **other)))
                self.refused("is no kit that this program reads", calls=0)

    def test_a_kit_that_lacks_a_text_is_refused_before_the_first_step(self):
        (self.kit / "source/library/core/src/lib.rt").unlink()
        self.refused("lists source/library/core/src/lib.rt, which is not there", calls=0)

    def test_a_kit_is_not_made_inside_the_other(self):
        self.out = self.kit / "new"
        self.refused("is inside the kit", calls=0)
        self.assertFalse(self.out.exists())

    def test_what_somebody_else_made_meanwhile_is_not_replaced(self):
        self.answer["typing of //library/std:std"] = lambda cwd: (self.out.mkdir(), (0, "", ""))[1]
        status, said = self.run_tool()
        self.assertEqual(status, 1, said)
        self.assertIn("was made by somebody else meanwhile", said)
        self.assertEqual(list(self.out.iterdir()), [])

    def test_what_is_there_is_not_replaced(self):
        write(self.out / "mine", "x")
        status, said = self.run_tool()
        self.assertEqual((status, self.calls), (1, []), said)
        self.assertIn("is there already", said)
        self.assertEqual((self.out / "mine").read_text(), "x")


class Commit(unittest.TestCase):
    def says(self, line, unstamped=False):
        """What the tool says of a compiler with this line for `--version`, or nothing if it takes it."""
        said = io.StringIO()
        with mock.patch.object(tool.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, stdout=line + "\n")), \
                contextlib.redirect_stderr(said):
            try:
                tool.check_commit(Path("rattle.exe"), COMMIT, unstamped)
            except SystemExit as stop:
                self.assertEqual(stop.code, 1)
                self.assertNotEqual(said.getvalue(), "")
        return said.getvalue()

    def test_a_compiler_of_another_commit_is_refused(self):
        line = "rattle 0.1.0 (commit %s, target x86_64-windows)"
        self.assertEqual(self.says(line % COMMIT), "")
        for other in (line % ("2" * 40), line % COMMIT[:-1], "rattle 0.1.0", ""):
            for unstamped in (False, True):
                with self.subTest(other, unstamped=unstamped):
                    self.assertIn("the kit's texts are of the commit " + COMMIT, self.says(other, unstamped))

    def test_a_file_that_is_no_program_is_named(self):
        with contextlib.redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit) as stop, \
                mock.patch.object(tool.subprocess, "run", side_effect=OSError(193, "no program")):
            tool.check_commit(Path("rattle.exe"), COMMIT, False)
        self.assertEqual(stop.exception.code, 1)
        self.assertIn("rattle.exe can't be started", said.getvalue())

    def test_a_compiler_that_says_no_commit_is_taken_only_with_unstamped(self):
        line = "rattle 0.1.0 (commit unknown, target x86_64-windows)"
        self.assertIn("If it was built from %s, add --unstamped" % COMMIT, self.says(line))
        self.assertEqual(self.says(line, unstamped=True), "")


if __name__ == "__main__":
    unittest.main()
