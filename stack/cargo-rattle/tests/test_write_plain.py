# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for how a command writes over a file that a person wrote: Rattle.json (`add`, `remove`, `update`) and
.gitignore (`init`). When the write fails the file is as it was, and when it works only what the command means to
change has changed: not the owner, not the rights, and not the letters.

Run: python3 -m unittest discover -s tests -v
"""

import errno
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, make_package, run_cargo_rattle
from test_update import FakeIndex, entry
from test_vendor import make_archive

try:
    import resource
except ImportError:  # Windows
    resource = None

SCRIPT = Path(__file__).resolve().parent.parent / "cargo-rattle"
POSIX = os.name == "posix"
ORDINARY_USER = POSIX and os.geteuid() != 0  # rights do not bind root


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.prog = self.dir / "prog"
        self.prog.mkdir()
        self.file = self.prog / "Rattle.json"
        make_package(self.dir / "small", name="small")
        self.index = FakeIndex(self.dir / "index")
        self.index.add("tiny", {"0.1.0": {}, "0.1.1": {}})
        make_archive(self.dir, "tiny", "0.1.1")

    def commands(self):
        """Each command that writes Rattle.json again, from a program that lists `tiny` 0.1.0."""
        index = ["--index", str(self.index.folder)]
        return (["add", "--path", "../small"], ["add", (self.dir / "tiny-0.1.1.zip").as_uri()],
                ["add", "tiny@0.1.1", *index], ["remove", "tiny"], ["update", *index])

    def names(self):
        return sorted(p.name for p in self.prog.iterdir())


class WhenTheWriteFails(Folder):
    @unittest.skipIf(resource is None, "needs a limit on the size of a file")
    def test_a_file_that_cannot_be_written_whole_stays_as_it_was(self):
        """The limit on the size of a file stands for a full disk: every write ends with an error."""
        old = (json.dumps({"packages": {"tiny": entry("tiny", "0.1.0")}}, indent=2) + "\n").encode()
        for argv in self.commands():
            with self.subTest(argv=argv):
                self.file.write_bytes(old)
                self.assertIn(str(self.file), self.fails(0, *argv))
                self.assertEqual(self.file.read_bytes(), old)
                self.assertEqual(self.names(), ["Rattle.json"])  # and no copy is left beside it
        self.file.unlink()
        ignore = self.prog / ".gitignore"
        old = b"".join(b"/mine-%d\n" % n for n in range(2000))
        ignore.write_bytes(old)
        self.assertIn(str(ignore), self.fails(len(old), "init", "--name", "prog"))
        self.assertEqual(ignore.read_bytes(), old)
        self.assertEqual([name for name in self.names() if "gitignore" in name], [".gitignore"])

    def fails(self, most, *argv):
        """The words of the tool as a program, where no file can grow beyond MOST bytes."""
        done = subprocess.run([sys.executable, "-B", str(SCRIPT), *argv], cwd=self.prog, capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, timeout=60,
                              env=dict(os.environ, CARGO_RATTLE_HOME=str(self.dir)),
                              preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (most, most)))
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stderr

    @unittest.skipIf(resource is None, "needs a limit on the size of a file")
    def test_a_new_file_that_cannot_be_written_whole_is_not_left(self):
        self.file.write_text('{"name": "prog", "version": "0.1.0", "packages": {"small": '
                             '{"version": "0.1.0", "path": "../small"}}}')
        self.assertIn(str(self.prog / "Rattle.lock.json"), self.fails(100, "lock"))
        self.assertEqual(self.names(), ["Rattle.json"])

    @unittest.skipIf(resource is None, "needs a limit on the size of a file")
    def test_pack_on_a_full_disk_keeps_the_archive_that_was_there(self):
        package = self.dir / "small"
        self.prog = package
        self.fails(100, "pack")
        self.assertEqual([p.name for p in package.glob("*.zip")], [])
        old = package / "small-0.1.0.zip"
        old.write_bytes(b"the old archive")
        self.assertIn(old.name, self.fails(100, "pack"))
        self.assertEqual(old.read_bytes(), b"the old archive")

    def test_a_full_disk_while_vendoring_is_told_and_leaves_no_half_folder(self):
        archive = make_archive(self.dir, "tiny", "0.1.1")
        self.file.write_text(json.dumps({"packages": {"tiny": dict(entry("tiny", "0.1.1"), url=archive[0].as_uri(),
                                                                  sha256=archive[1])}}))
        def full(source, target, **_):
            Path(target).mkdir(parents=True)
            raise shutil.Error([(str(source), str(Path(target) / "x"), "[Errno 28] No space left on device")])

        with _cwd(self.prog), mock.patch.object(cargo_rattle.shutil, "copytree", full):
            code, _, err = run_cargo_rattle("vendor")
        self.assertEqual(code, 1, err)
        self.assertIn("the disk is full", err)
        self.assertEqual([p.name for p in (self.prog / "vendor").iterdir()], [])

    def test_a_full_disk_is_told_with_the_name_of_the_file(self):
        self.file.write_text('{"packages": {"tiny": {"version": "0.1.0", "path": "../tiny"}}}')
        old = self.file.read_bytes()
        full = OSError(errno.ENOSPC, "No space left on device")
        with _cwd(self.prog), mock.patch.object(os, "fsync", side_effect=full):
            code, _, err = run_cargo_rattle("remove", "tiny")
        self.assertEqual(code, 1, err)
        self.assertIn("cannot write %s: the disk is full" % self.file, err)
        self.assertEqual(self.file.read_bytes(), old)
        self.assertEqual(self.names(), ["Rattle.json"])


class WhereAFileCannotBeReplaced(Folder):
    """A new file in the place of the old one asks for less, and does more, than writing into the old one."""

    def setUp(self):
        super().setUp()
        self.file.write_bytes(b"old and longer")

    def written(self):
        """Write the file and say whether it is still the same one."""
        before = os.stat(self.file).st_ino
        cargo_rattle.write_plain(self.file, "new\n")
        self.assertEqual(self.file.read_bytes(), b"new\n")
        self.assertEqual(self.names(), ["Rattle.json"])
        return os.stat(self.file).st_ino == before

    def test_the_rights_stay(self):
        for mode in (0o600, 0o640, 0o755) if POSIX else ():
            os.chmod(self.file, mode)
            self.written()
            self.assertEqual(os.stat(self.file).st_mode & 0o777, mode)

    @unittest.skipIf(POSIX and not ORDINARY_USER, "root may write everything")
    def test_a_file_that_may_not_be_written_is_not_replaced(self):
        os.chmod(self.file, 0o444)
        self.addCleanup(os.chmod, self.file, 0o644)
        with self.assertRaises(PermissionError) as caught:
            cargo_rattle.write_plain(self.file, "new\n")
        self.assertEqual(str(caught.exception.filename), str(self.file))
        self.assertEqual(self.file.read_bytes(), b"old and longer")

    @unittest.skipUnless(ORDINARY_USER, "needs an ordinary POSIX user")
    def test_a_folder_that_takes_no_new_file(self):
        os.chmod(self.prog, 0o555)
        self.addCleanup(os.chmod, self.prog, 0o755)
        self.assertTrue(self.written())

    def test_a_file_that_is_mounted_on_its_own_or_held_open(self):
        """The first gives EBUSY on Linux, the second, for a file that another program reads, EACCES on Windows."""
        with mock.patch.object(os, "replace", side_effect=OSError(errno.EBUSY, "Device or resource busy")):
            self.assertTrue(self.written())
        with open(self.file, "rb"):
            self.written()

    @unittest.skipUnless(POSIX, "owners are those of POSIX")
    def test_the_owner_stays(self):
        was = os.stat(self.file)
        with mock.patch.object(os, "geteuid", return_value=was.st_uid + 1):  # somebody else's file, that we may write
            self.assertTrue(self.written())
        for uid in (was.st_uid, 0):  # our own; and root, as in a container, who can give the new file back
            with mock.patch.object(os, "geteuid", return_value=uid), mock.patch.object(os, "chown") as chown:
                self.assertFalse(self.written())
            self.assertEqual([call.args[1:] for call in chown.call_args_list], [(was.st_uid, was.st_gid)])


class Letters(Folder):
    def test_letters_stay_letters(self):
        text = ['"authors": ["Zoë 中 🦀"]', '"description": "Größe, a\u200cb \\u202e \\u2028 \\u0085 \\u007f \\n"']
        for argv in self.commands():
            with self.subTest(argv=argv):
                self.file.write_text('{%s, "packages": %s}' % (", ".join(text), json.dumps({
                    "tiny": entry("tiny", "0.1.0")})), encoding="utf-8")
                before = json.loads(self.file.read_text(encoding="utf-8"))
                self.runs(*argv)
                after = self.file.read_text(encoding="utf-8")
                self.assertIn('"Zoë 中 🦀"\n', after)
                self.assertIn("\n  %s" % text[1], after)  # and a number, which nobody would see as a letter
                before.pop("packages")
                self.assertLessEqual(before.items(), json.loads(after).items())

    def test_a_file_of_ascii_stays_one(self):
        """With what a command adds, too: here a folder that has a letter in its name."""
        (self.dir / "small").rename(self.dir / "größe")
        self.file.write_text(json.dumps({"description": "Größe 🦀"}))
        self.runs("add", "--path", "../größe")
        text = self.file.read_bytes().decode("ascii")
        self.assertIn('"Gr\\u00f6\\u00dfe \\ud83e\\udd80"', text)
        self.assertEqual(json.loads(text)["packages"]["small"]["path"], "../größe")

    def runs(self, *argv):
        with _cwd(self.prog):
            code, out, err = run_cargo_rattle(*argv)
        self.assertEqual(code, 0, out + err)


if __name__ == "__main__":
    unittest.main()
