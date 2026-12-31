# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Two commands in one project: the second waits for the first, and nothing is lost. A `requires` that names another
`from` than the `packages` entry stops the build and `lock`.

Run: python3 -m unittest discover -s tests -v
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path

from test_cargo_rattle import _cwd, cargo_rattle, make_package, run_cargo_rattle

SCRIPT = Path(__file__).resolve().parent.parent / "cargo-rattle"
WAITING = "cargo rattle: waiting for another cargo rattle in this folder"
ONE_SECOND_LATER = """
import importlib.machinery, importlib.util, pathlib, sys
loader = importlib.machinery.SourceFileLoader("cr", sys.argv[1])
cr = importlib.util.module_from_spec(importlib.util.spec_from_loader("cr", loader))
loader.exec_module(cr)
with cr._one_at_a_time(sys.argv[2]):
    print("held", flush=True)
    sys.stdin.readline()
"""


class Project(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        os.environ_before = os.environ.get("CARGO_RATTLE_HOME")
        os.environ["CARGO_RATTLE_HOME"] = str(self.dir / "home")
        self.addCleanup(lambda: os.environ.pop("CARGO_RATTLE_HOME", None) if os.environ_before is None
                        else os.environ.__setitem__("CARGO_RATTLE_HOME", os.environ_before))
        for name in ("one", "two"):
            make_package(self.dir / name, name=name)
        self.prog = self.dir / "prog"
        self.prog.mkdir()
        (self.prog / "Rattle.json").write_text("{}")


class OneAtATime(Project):
    def holder(self, target):
        """Another process that holds the lock of TARGET until it is told to end."""
        other = subprocess.Popen([sys.executable, "-B", "-c", ONE_SECOND_LATER, str(SCRIPT), str(target)],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.addCleanup(other.communicate)
        self.addCleanup(other.kill)
        self.assertEqual(other.stdout.readline(), "held\n")
        return other

    def taken_in(self, seconds, target):
        done = threading.Event()
        said = []

        def take():
            with contextlib.redirect_stderr(said_to), cargo_rattle._one_at_a_time(target):
                done.set()

        class Said:
            def write(self, text):
                said.append(text)

            def flush(self):
                pass

        said_to = Said()
        thread = threading.Thread(target=take)
        thread.start()
        return done.wait(seconds), thread, said

    def test_the_second_waits_and_says_so_and_a_killed_first_holds_nothing(self):
        target = self.dir / "target"
        target.mkdir()
        other = self.holder(target)
        got, thread, said = self.taken_in(1.5, target)
        self.assertFalse(got, "the lock was taken while another process held it")
        self.assertEqual("".join(said), WAITING + "\n")
        other.kill()
        thread.join(20)
        self.assertFalse(thread.is_alive())

    def test_one_process_takes_its_own_lock_again(self):
        with cargo_rattle._one_at_a_time(self.dir):
            got, thread, _ = self.taken_in(5, self.dir)
            self.assertTrue(got)
            thread.join()

    @unittest.skipUnless(os.name == "nt", "elsewhere the folder itself is locked, and there is no file")
    def test_a_link_in_the_place_of_the_lock_is_not_followed(self):
        try:
            (self.dir / ".cargo-rattle-lock").symlink_to(self.dir / "elsewhere")
        except OSError:
            self.skipTest("this user may make no link")
        with cargo_rattle._one_at_a_time(self.dir):
            pass
        self.assertFalse((self.dir / "elsewhere").exists())

    def test_every_step_that_writes_into_target_takes_the_lock(self):
        for step in (cargo_rattle.Build.steps, cargo_rattle.Build.build_shared, cargo_rattle.Build.lint):
            self.assertEqual(step.__code__.co_qualname, "_in_turn.<locals>.held", step)

    def test_two_adds_at_once_keep_both_entries(self):
        """Each `add` waits in the middle of its change until the other has had time to read the same file."""
        wrap = ("import importlib.machinery, importlib.util, sys, time\n"
                "loader = importlib.machinery.SourceFileLoader('cr', sys.argv.pop(1))\n"
                "cr = importlib.util.module_from_spec(importlib.util.spec_from_loader('cr', loader))\n"
                "loader.exec_module(cr)\n"
                "write = cr.write_manifest\n"
                "cr.write_manifest = lambda *a: (time.sleep(1), write(*a))\n"
                "cr.main()\n")
        runs = [subprocess.Popen([sys.executable, "-B", "-c", wrap, str(SCRIPT), "add", "--path", "../" + name],
                                 cwd=self.prog, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                for name in ("one", "two")]
        said = [run.communicate(timeout=60)[1] for run in runs]
        self.assertEqual([run.returncode for run in runs], [0, 0], said)
        self.assertEqual(sorted(json.loads((self.prog / "Rattle.json").read_text())["packages"]), ["one", "two"])
        self.assertEqual(sorted(p.name for p in self.prog.iterdir()), ["Rattle.json"])

    def test_add_does_not_judge_the_workspace_to_find_the_lock(self):
        """`add` in a member works while another listed member is not there yet, and so it does beside the members."""
        (self.dir / "Rattle.json").write_text(json.dumps({"workspace": {"members": ["prog", "later"]}}))
        stray = self.dir / "stray"
        stray.mkdir()
        (stray / "Rattle.json").write_text("{}")
        for folder in (self.prog, stray):
            with _cwd(folder):
                code, _, err = run_cargo_rattle("add", "--path", "../one")
            self.assertEqual(code, 0, err)

    def test_a_lock_file_that_a_killed_command_left_is_not_packed(self):
        (self.dir / "one" / ".cargo-rattle-lock").write_bytes(b"")
        with _cwd(self.dir):
            code, _, err = run_cargo_rattle("pack", "one")
        self.assertEqual(code, 0, err)
        with zipfile.ZipFile(self.dir / "one-0.1.0.zip") as made:
            self.assertEqual([name for name in made.namelist() if "lock" in name], [])

    def test_every_command_that_changes_the_manifest_takes_the_lock(self):
        for command in (cargo_rattle.cmd_add_any, cargo_rattle.cmd_remove, cargo_rattle.cmd_update,
                        cargo_rattle.cmd_lock):
            self.assertEqual(command.__code__.co_qualname, "_one_change_at_a_time.<locals>.wrap.<locals>.held", command)


class AnotherFrom(Project):
    def project(self, listed_from):
        base = self.dir / "one"
        top = self.dir / "two"
        (top / "Rattle.json").write_text(json.dumps(
            {"name": "two", "version": "0.1.0", "requires": {"one": {"version": "0.1.0", "from": "a.test/x/one"}},
             "crates": {"two": {"path": ".", "deps": ["one"]}}}))
        entry = {"version": "0.1.0", "path": str(base)}
        if listed_from:
            entry["from"] = listed_from
        (self.prog / "Rattle.json").write_text(json.dumps(
            {"name": "prog", "version": "0.1.0", "crates": {"prog": {"path": ".", "deps": ["two"]}},
             "packages": {"one": entry, "two": {"version": "0.1.0", "path": str(top)}}}))
        (self.prog / "src").mkdir(exist_ok=True)
        (self.prog / "src" / "main.rt").write_text("fn main() {}\n")

    def both_ways(self):
        """What `lock` says, and what reading the project for a build says (None where it is taken)."""
        with _cwd(self.prog):
            code, _, err = run_cargo_rattle("lock")
            locked = err if code else None
            args = type("Args", (), {"manifest_path": None, "features": [], "all_features": False,
                                     "no_default_features": False})()
            warned = io.StringIO()
            try:
                with contextlib.redirect_stderr(warned):
                    cargo_rattle.load_project(args)
                built = None
            except SystemExit as stop:
                built = str(stop.code)
            self.assertNotIn("unused key", warned.getvalue() + err)
        return locked, built

    def test_the_same_from_or_none_is_taken(self):
        for listed in ("a.test/x/one", None):
            self.project(listed)
            self.assertEqual(self.both_ways(), (None, None), listed)

    def test_another_from_stops_the_build_and_lock_and_names_both(self):
        self.project("a.test/mallory/one")
        for said in self.both_ways():
            self.assertIn("a.test/x/one", said or "")
            self.assertIn("a.test/mallory/one", said or "")

    def test_lock_locked_stops_too(self):
        self.project("a.test/x/one")
        with _cwd(self.prog):
            self.assertEqual(run_cargo_rattle("lock")[0], 0)
            self.project("a.test/mallory/one")
            code, _, err = run_cargo_rattle("lock", "--locked")
        self.assertEqual(code, 1, err)
        self.assertIn("a.test/mallory/one", err)


if __name__ == "__main__":
    unittest.main()
