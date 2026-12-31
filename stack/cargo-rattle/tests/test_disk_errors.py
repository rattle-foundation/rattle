# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""What may not be read is named as that, and doesn't go missing from an archive; a read-only disk is named too.

Run: python3 -m unittest discover -s tests -v
"""

import errno
import os
import subprocess
import sys
import unittest
from unittest import mock

from test_build import Base, cargo_rattle, write
from test_cargo_rattle import SCRIPT


class DiskErrors(Base):
    def test_a_read_only_disk_is_named_and_what_to_do(self):
        path = os.path.join(os.path.abspath(os.sep), "foo")
        words = cargo_rattle.explain_os_error(OSError(errno.EROFS, "Read-only file system", path))
        self.assertIn("cannot write %s: that disk is read-only" % path, words)
        self.assertIn("--target-dir", words)


@unittest.skipUnless(os.name == "posix" and os.geteuid(), "needs permissions that hold for this user")
class Unreadable(Base):
    def setUp(self):
        super().setUp()
        self.folder = self.project("parser")
        write(self.folder / "src/deep/a.rt", "// a\n")
        write(self.folder / "build/a.txt", "a")  # a folder of this name is packed
        write(self.folder / "target/x/a", "a")
        write(self.folder / "src/target/a.rt", "// a\n")  # not the one of a build
        write(self.folder / ".git/x/a", "a")

    def pack(self, shut=None, mode=0):
        """The status and the messages of `pack` with SHUT, a path in the package, in MODE."""
        archive = self.work / "parser-0.1.0.zip"
        path = self.folder / shut if shut else None
        if path:
            before = path.stat().st_mode & 0o777
            path.chmod(mode)
        try:
            done = subprocess.run([sys.executable, str(SCRIPT), "pack", str(self.folder)], cwd=self.work,
                                  capture_output=True, text=True)
        finally:
            if path:
                path.chmod(before)
        self.assertEqual(archive.exists(), done.returncode == 0)
        return done.returncode, done.stderr

    def test_pack_stops_at_what_it_may_not_read_and_names_it(self):
        for shut, mode in (("src/deep", 0), ("src/deep", 0o444), ("build", 0), ("src/target", 0),
                           (".", 0), (".", 0o311), (".", 0o444), ("src/deep/a.rt", 0)):
            with self.subTest(shut=shut, mode=oct(mode)):
                status, err = self.pack(shut, mode)
                self.assertEqual(status, 1, err)
                self.assertIn("cannot read %s: permission denied" % os.path.abspath(self.folder / shut), err)

    def test_an_earlier_archive_stays_when_a_file_may_not_be_read(self):
        self.assertEqual(self.pack()[0], 0)
        archive = self.work / "parser-0.1.0.zip"
        before = archive.read_bytes()
        shut = self.folder / "src/deep/a.rt"
        shut.chmod(0)
        self.addCleanup(shut.chmod, 0o644)
        self.assertEqual(self.run_in(self.work, "pack", str(self.folder))[0], 1)
        self.assertEqual(archive.read_bytes(), before)

    def test_a_folder_that_is_not_packed_stops_nothing(self):
        for shut in ("target", "target/x", ".git", ".git/x"):
            with self.subTest(shut=shut):
                status, err = self.pack(shut)
                self.assertEqual(status, 0, err)
                (self.work / "parser-0.1.0.zip").unlink()
        os.symlink("../target/x", self.folder / "src/link")  # nor what a link to a folder leads to
        self.assertEqual(self.pack("target/x")[0], 0)

    def test_a_folder_that_may_be_read_and_not_written_is_still_said_to_be_that(self):
        shut = self.folder / "src/deep"
        shut.chmod(0o555)
        self.addCleanup(shut.chmod, 0o755)
        plain = write(self.folder / "plain", "")
        plain.chmod(0o444)
        for path in (shut, plain, shut / "new"):
            words = cargo_rattle.explain_os_error(PermissionError(errno.EACCES, "Permission denied", str(path)))
            self.assertIn("cannot write %s: permission denied" % path, words)

    def test_a_file_that_may_be_neither_is_not_said_to_be_one_or_the_other(self):
        self.assertEqual(self.pack()[0], 0)
        (self.work / "parser-0.1.0.zip").chmod(0)
        status, _, err = self.run_in(self.work, "pack", str(self.folder))
        self.assertEqual(status, 1)
        self.assertIn("cannot read %s: permission denied" % os.path.abspath(self.work / "parser-0.1.0.zip"), err)
        shut = self.folder / "src/deep"
        shut.chmod(0o444)  # its names can be read, and nothing in it
        self.addCleanup(shut.chmod, 0o755)
        words = cargo_rattle.explain_os_error(PermissionError(errno.EACCES, "Permission denied", str(shut)))
        self.assertIn("cannot open %s: permission denied" % shut, words)

    def test_a_folder_that_refuses_whatever_its_mode_says_is_named(self):
        """A Mac's privacy settings and Windows's lists of access do that."""
        shut, scan = str(self.folder / "src/deep"), os.scandir

        def refuses(path="."):
            if os.path.abspath(os.fspath(path)) == os.path.abspath(shut):
                raise PermissionError(errno.EACCES, "Permission denied", shut)
            return scan(path)
        with mock.patch.object(os, "scandir", refuses):
            status, _, err = self.run_in(self.work, "pack", str(self.folder))
        self.assertEqual(status, 1, err)
        self.assertIn("cannot read %s: permission denied" % os.path.abspath(shut), err)


if __name__ == "__main__":
    unittest.main()
