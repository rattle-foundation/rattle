# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""What a generator of broken input, odd paths and two commands at once found: no Python traceback,
no status of Python's own, and no file of the user half taken over.

Run: python3 -m unittest discover -s tests -v
"""

import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

from test_build import POSIX, Base, write
from test_cargo_rattle import SCRIPT, cargo_rattle
from test_prove import ProveBase


class TheSummary(unittest.TestCase):
    """`refusal_summary` stands in front of the compiler's message, so it may never take its place."""

    def test_a_number_too_long_to_read_gives_no_summary(self):
        text = ("error: `f` has goals that its tactic doesn't prove\n --> src/lib.rt:2:1\n  |\n  | ^\n"
                "    goal x, line %s : y\n" % ("9" * 5000))
        try:
            said = cargo_rattle.refusal_summary(text)
        except ValueError as e:
            self.fail("the summary raised %s" % e)
        self.assertEqual(said, [])

    def test_a_long_blank_line_is_read_at_once(self):
        text = "error: `requires` is a keyword\n --> src/lib.rt:3:1\n%sx\n" % (" " * 100_000)
        start = time.monotonic()
        cargo_rattle.refusal_summary(text)
        self.assertLess(time.monotonic() - start, 5)


class AStream(Base):
    @unittest.skipUnless(os.path.exists("/dev/full"), "no /dev/full")
    def test_full_output_and_full_errors_end_with_1(self):
        folder = self.project()
        # Without buffers Python has nothing left to write as it ends, and ends with 1 whatever the tool does.
        env = {name: value for name, value in os.environ.items() if name != "PYTHONUNBUFFERED"}
        with open("/dev/full", "w") as full:
            done = subprocess.run([sys.executable, str(SCRIPT), "proof-status"], cwd=folder, stdout=full, stderr=full,
                                  env=env)
        self.assertEqual(done.returncode, 1)


@unittest.skipUnless(sys.platform == "linux", "needs a name that is not UTF-8")
class AFolderWhoseNameIsNotUtf8(Base):
    def odd(self):
        folder = self.project()
        moved = self.work / os.fsdecode(b"bad\xff")
        folder.rename(moved)
        records = self.tmp / "records"  # the folders must be there, or nothing is looked up by the project's name
        for leaf in ("proved", cargo_rattle.PROVE_CACHE_LEAF):
            (records / leaf).mkdir(mode=0o700, parents=True)
        records.chmod(0o700)
        os.environ["CARGO_RATTLE_HOME"] = str(records)
        return moved

    def test_status_reads_it(self):
        folder = self.odd()
        try:
            code, _, err = self.run_in(folder, "status", "--compiler", str(self.compiler))
        except UnicodeError as e:
            self.fail("status raised %s" % e)
        self.assertEqual(code, 0, err)

    def test_clean_reads_it(self):
        folder = self.odd()
        try:
            code, _, err = self.clean(folder)
        except UnicodeError as e:
            self.fail("clean raised %s" % e)
        self.assertEqual(code, 0, err)

    def test_build_says_which_folder_and_what_to_do(self):
        code, _, err = self.build(self.odd())
        self.assertEqual(code, 1, err)
        self.assertIn("is not UTF-8, which the compiler can't read: rename that folder", err)
        self.assertEqual(self.fake.calls, [])


@unittest.skipUnless(sys.platform == "linux", "needs a name that is not UTF-8")
class AProofInAFolderWhoseNameIsNotUtf8(ProveBase):
    def test_prove_says_which_folder_and_what_to_do(self):
        folder = self.package(self.work / os.fsdecode(b"bad\xff"), {"app": ("bin", ["std"], {})})
        try:
            code, _, err = self.prove(folder)
        except UnicodeError as e:
            self.fail("prove raised %s" % e)
        self.assertEqual(code, 1, err)
        self.assertIn("is not UTF-8, which the compiler can't read: rename that folder", err)


class AnIndex(unittest.TestCase):
    def test_an_owner_whose_login_is_no_text_is_refused(self):
        line = b'{"t":"owners","github":[{"id":1,"login":[1]}]}\n'
        with self.assertRaisesRegex(cargo_rattle.Refusal, "a text `login`"):
            cargo_rattle.PackageFile(line, "tiny")


def locked(folder):
    """Whether somebody holds the lock of FOLDER."""
    import fcntl
    handle = os.open(folder, os.O_RDONLY)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return False
    except BlockingIOError:
        return True
    finally:
        os.close(handle)


class TwoCommands(Base):
    def test_a_package_that_is_gone_from_the_manifest_is_passed_over(self):
        try:
            cargo_rattle._warn_crate_clashes({}, self.work, {"gone"}, None)
        except KeyError as e:
            self.fail("asked for %s, which is not there" % e)

    @unittest.skipUnless(POSIX, "Windows locks no folder")
    def test_a_program_is_made_while_its_folder_is_locked(self):
        folder = self.project()
        held = []

        def compiler(command, cwd):
            held.append(locked(folder / "target/debug"))
            return self.fake(command, cwd)

        with mock.patch.object(cargo_rattle, "run_compiler", compiler):
            code, _, err = self.build(folder)
        self.assertEqual((code, held), (0, [True]), err)


    @unittest.skipUnless(POSIX, "Windows locks no folder")
    def test_the_tests_are_built_while_their_folder_is_locked(self):
        folder = self.project()
        held = []

        def build_tests(job, target):
            held.append(locked(job.out))
            raise SystemExit(7)

        with mock.patch.object(cargo_rattle, "build_tests", build_tests):
            code, _, err = self.run_in(folder, "test", "--compiler", str(self.compiler))
        self.assertEqual((code, held), (7, [True]), err)

    @unittest.skipUnless(POSIX, "Windows locks no folder")
    def test_a_package_is_put_in_place_while_the_folder_of_packages_is_locked(self):
        held = []
        folder = self.work / "packages/tiny-0.1.0"
        entry = {"version": "0.1.0", "sha256": "0" * 64}
        with mock.patch.object(cargo_rattle, "_vendor_fetch", lambda *a, **k: (b"zip", None)), \
                mock.patch.object(cargo_rattle, "_vendor_unpack", lambda *a: None), \
                mock.patch.object(cargo_rattle.shutil, "move", lambda *a: held.append(locked(folder.parent))):
            cargo_rattle._unpacked_package("tiny", entry, folder, mock.Mock(quiet=True, offline=True))
        self.assertEqual(held, [True])


class AManifest(Base):
    def test_a_key_that_is_there_twice_is_refused_and_the_file_is_kept(self):
        folder = self.project()
        text = '{"name": "hello", "version": "0.1.0", "version": "0.2.0", "crates": {"hello": {"path": "."}}}\n'
        write(folder / "Rattle.json", text)
        write(folder / "other/Rattle.json", json.dumps({"name": "other", "version": "0.1.0",
                                                        "crates": {"other": {"path": "."}}}))
        write(folder / "other/src/lib.rt", "pub fn a() {}\n")
        code, _, err = self.run_in(folder, "add", "--path", "other")
        self.assertEqual(code, 1, err)
        self.assertIn('the key "version" is there twice', err)
        self.assertEqual((folder / "Rattle.json").read_text(), text)


class Strength(ProveBase):
    def test_braces_that_nest_too_deep_are_named_with_their_file(self):
        folder = self.package(self.work / "app", {"app": ("bin", ["std"], {
            "src/main.rt": "fn main() " + "{" * 5000 + "}" * 5000 + "\n"})})
        try:
            code, _, err = self.run_in(folder, "strength", "--list", "--compiler", str(self.compiler))
        except RecursionError:
            self.fail("`strength` recursed to the end")
        self.assertEqual(code, 1, err)
        self.assertIn("main.rt: its brackets nest too deeply", err)


class Threads(unittest.TestCase):
    def test_a_count_that_no_machine_has_is_cut_down(self):
        self.assertEqual(cargo_rattle._jobs("99999999999999999999"), 1024)
        self.assertEqual(cargo_rattle._jobs("8"), 8)
