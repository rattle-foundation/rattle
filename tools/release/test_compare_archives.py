# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

import io
import lzma
from pathlib import Path
import stat
import tarfile
import tempfile
import unittest
from unittest.mock import patch
import warnings
import zipfile
import zlib

from compare_archives import compare, main


class ComparisonTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def tar_archive(self, filename, members, compression="gz"):
        """Build a tar archive from (TarInfo, data-or-None) pairs."""
        archive = self.folder / filename
        with tarfile.open(archive, f"w:{compression}") as package:
            for member, data in members:
                if data is None:
                    package.addfile(member)
                else:
                    member.size = len(data)
                    package.addfile(member, io.BytesIO(data))
        return archive

    def regular(self, name, data=b"first\x00last", mode=0o644, mtime=0, uid=0):
        member = tarfile.TarInfo(name)
        member.size = len(data)
        member.mode = mode
        member.mtime = mtime
        member.uid = uid
        return member, data

    def symlink(self, name, target, mtime=0):
        member = tarfile.TarInfo(name)
        member.type = tarfile.SYMTYPE
        member.linkname = target
        member.mtime = mtime
        return member, None

    def hardlink(self, name, target, mtime=0):
        member = tarfile.TarInfo(name)
        member.type = tarfile.LNKTYPE
        member.linkname = target
        member.mtime = mtime
        return member, None

    def directory(self, name, mtime=0):
        member = tarfile.TarInfo(name)
        member.type = tarfile.DIRTYPE
        member.mtime = mtime
        return member, None

    def zip_archive(self, filename, members):
        """Build a zip archive from (ZipInfo-or-name, data) pairs."""
        archive = self.folder / filename
        with zipfile.ZipFile(archive, "w") as package, warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="Duplicate name:", category=UserWarning)
            for member, data in members:
                package.writestr(member, data)
        return archive

    def zinfo(self, name, mode=0o644, kind=stat.S_IFREG, date_time=(2026, 1, 1, 0, 0, 0)):
        member = zipfile.ZipInfo(name, date_time)
        member.create_system = 3
        member.external_attr = (kind | mode) << 16
        return member

    def run_main(self, *archives):
        with patch("sys.argv", ["compare_archives.py", *map(str, archives)]), \
                patch("sys.stdout", new_callable=io.StringIO) as stdout, \
                patch("sys.stderr", new_callable=io.StringIO) as stderr:
            code = main()
        return code, stdout.getvalue(), stderr.getvalue()

    def test_same_despite_order_timestamps_and_owners(self):
        first = self.tar_archive("first.tar.gz", [
            self.regular("bin/rattle", mtime=0, uid=0),
            self.directory("licenses"),
            self.regular("licenses/text", mtime=0, uid=0),
        ])
        second = self.tar_archive("second.tar.xz", [
            self.regular("licenses/text", mtime=123456789, uid=1000),
            self.directory("licenses", mtime=987654321),
            self.regular("bin/rattle", mtime=42, uid=1000),
        ], compression="xz")
        self.assertIsNone(compare(first, second))

    def test_an_order_unlike_the_names_does_not_rewind_for_each_member(self):
        rewinds = []

        class Counted(lzma.LZMAFile):
            def seek(self, offset, whence=io.SEEK_SET):
                if whence == io.SEEK_SET and offset < self.tell():
                    rewinds.append(offset)
                return super().seek(offset, whence)

        names = [f"file-{number:02}" for number in range(40)]
        first = self.tar_archive("first.tar.xz", [self.regular(name) for name in reversed(names)], compression="xz")
        second = self.tar_archive("second.tar.xz", [
            self.regular(name, b"first\x00LAST" if name == names[20] else b"first\x00last")
            for name in reversed(names)
        ], compression="xz")
        with patch("lzma.LZMAFile", Counted):
            self.assertIsNone(compare(first, first))
            self.assertEqual(compare(first, second), "file-20 differs at byte 6 (zero based)")
        self.assertLessEqual(len(rewinds), 8)

    def test_first_differing_byte_and_its_offset(self):
        first = self.tar_archive("first.tar.gz", [self.regular("bin/rattle")])
        second = self.tar_archive("second.tar.gz", [self.regular("bin/rattle", b"first\x00LAST")])
        self.assertEqual(compare(first, second), "bin/rattle differs at byte 6 (zero based)")

    def test_missing_member_on_each_side(self):
        with_extra = self.tar_archive("with.tar.gz", [self.regular("a"), self.regular("extra")])
        without = self.tar_archive("without.tar.gz", [self.regular("a")])
        self.assertEqual(compare(with_extra, without), "extra: only in A")
        self.assertEqual(compare(without, with_extra), "extra: only in B")

    def test_shorter_file_names_a_and_b(self):
        longer = self.tar_archive("longer.tar.gz", [self.regular("bin/rattle", b"abcdefgh")])
        shorter = self.tar_archive("shorter.tar.gz", [self.regular("bin/rattle", b"abcde")])
        self.assertEqual(compare(longer, shorter),
                         "bin/rattle: B is shorter: it ends at byte 5 (zero based) and A has 3 more bytes")
        self.assertEqual(compare(shorter, longer),
                         "bin/rattle: A is shorter: it ends at byte 5 (zero based) and B has 3 more bytes")

    def test_executable_bit(self):
        executable = self.tar_archive("executable.tar.gz", [self.regular("bin/rattle", mode=0o755)])
        plain = self.tar_archive("plain.tar.gz", [self.regular("bin/rattle", mode=0o644)])
        self.assertEqual(compare(executable, plain),
                         "bin/rattle: executable bits differ: A has 0o111, B has 0o000")
        self.assertEqual(compare(plain, executable),
                         "bin/rattle: executable bits differ: A has 0o000, B has 0o111")

    def test_link_target(self):
        first = self.tar_archive("first.tar.gz", [
            self.regular("bin/rattle"),
            self.symlink("bin/rattle-link", "rattle"),
        ])
        second = self.tar_archive("second.tar.gz", [
            self.regular("bin/rattle"),
            self.symlink("bin/rattle-link", "other-rattle"),
        ])
        self.assertEqual(compare(first, second),
                         "bin/rattle-link: link target differs: A has 'rattle', B has 'other-rattle'")

        hard_a = self.tar_archive("hard-a.tar.gz", [
            self.regular("bin/rattle"),
            self.hardlink("bin/alias", "bin/rattle"),
        ])
        hard_b = self.tar_archive("hard-b.tar.gz", [
            self.regular("bin/rattle"),
            self.hardlink("bin/alias", "bin/other"),
        ])
        self.assertEqual(compare(hard_a, hard_b),
                         "bin/alias: link target differs: A has 'bin/rattle', B has 'bin/other'")

    def test_duplicate_name(self):
        duplicate = self.tar_archive("duplicate.tar.gz", [self.regular("a"), self.regular("a")])
        single = self.tar_archive("single.tar.gz", [self.regular("a")])
        with self.assertRaises(ValueError):
            compare(duplicate, single)
        with self.assertRaises(ValueError):
            compare(single, duplicate)

        duplicate_zip = self.zip_archive("duplicate.zip", [("a", b"x"), ("a", b"x")])
        single_zip = self.zip_archive("single.zip", [("a", b"x")])
        with self.assertRaises(ValueError):
            compare(duplicate_zip, single_zip)

    def test_truncated_archive(self):
        for compression, errors in (
            ("gz", (EOFError, OSError, tarfile.TarError, zlib.error)),
            ("xz", (EOFError, OSError, tarfile.TarError, lzma.LZMAError)),
        ):
            with self.subTest(compression=compression):
                archive = self.tar_archive(f"release.tar.{compression}", [self.regular("bin/rattle")],
                                           compression=compression)
                other = self.tar_archive(f"other.tar.{compression}", [self.regular("bin/rattle")],
                                         compression=compression)
                archive.write_bytes(archive.read_bytes()[:-4])
                with self.assertRaises(errors):
                    compare(archive, other)

    def test_unknown_suffix(self):
        archive = self.folder / "release.tar.bz2"
        archive.write_bytes(b"not an archive")
        other = self.tar_archive("other.tar.gz", [self.regular("a")])
        with self.assertRaises(ValueError):
            compare(archive, other)
        with self.assertRaises(ValueError):
            compare(other, archive)

    def test_mixed_tar_and_zip(self):
        tar = self.tar_archive("release.tar.gz", [self.regular("a")])
        package = self.zip_archive("release.zip", [("a", b"first\x00last")])
        with self.assertRaises(ValueError):
            compare(tar, package)
        with self.assertRaises(ValueError):
            compare(package, tar)

    def test_empty_archive(self):
        empty_tar = self.tar_archive("empty.tar.gz", [])
        some_tar = self.tar_archive("some.tar.gz", [self.regular("a")])
        with self.assertRaises(ValueError):
            compare(empty_tar, some_tar)

        empty_zip = self.zip_archive("empty.zip", [])
        some_zip = self.zip_archive("some.zip", [("a", b"x")])
        with self.assertRaises(ValueError):
            compare(empty_zip, some_zip)

    def test_zip_same_and_differing(self):
        first = self.zip_archive("first.zip", [
            (self.zinfo("bin/rattle.exe"), b"first\x00last"),
            (self.zinfo("docs/"), b""),
            (self.zinfo("notes.txt", date_time=(2020, 1, 1, 0, 0, 0)), b"notes"),
            (self.zinfo("link", mode=0o777, kind=stat.S_IFLNK), b"bin/rattle.exe"),
        ])
        second = self.zip_archive("second.zip", [
            (self.zinfo("link", mode=0o777, kind=stat.S_IFLNK), b"bin/rattle.exe"),
            (self.zinfo("notes.txt", date_time=(2026, 6, 1, 0, 0, 0)), b"notes"),
            (self.zinfo("docs/"), b""),
            (self.zinfo("bin/rattle.exe"), b"first\x00last"),
        ])
        self.assertIsNone(compare(first, second))

        differing = self.zip_archive("differing.zip", [
            (self.zinfo("bin/rattle.exe"), b"first\x00LAST"),
            (self.zinfo("docs/"), b""),
            (self.zinfo("notes.txt"), b"notes"),
            (self.zinfo("link", mode=0o777, kind=stat.S_IFLNK), b"bin/rattle.exe"),
        ])
        self.assertEqual(compare(first, differing), "bin/rattle.exe differs at byte 6 (zero based)")

        link_a = self.zip_archive("link-a.zip", [(self.zinfo("link", mode=0o777, kind=stat.S_IFLNK), b"target-a")])
        link_b = self.zip_archive("link-b.zip", [(self.zinfo("link", mode=0o777, kind=stat.S_IFLNK), b"target-b")])
        self.assertEqual(compare(link_a, link_b), "link: link target differs: A has 'target-a', B has 'target-b'")

    def test_main_exit_codes_and_output(self):
        first = self.tar_archive("first.tar.gz", [self.regular("bin/rattle")])
        same = self.tar_archive("same.tar.gz", [self.regular("bin/rattle")])
        code, out, err = self.run_main(first, same)
        self.assertEqual((code, out, err), (0, "same\n", ""))

        differing = self.tar_archive("differing.tar.gz", [self.regular("bin/rattle", b"first\x00LAST")])
        code, out, err = self.run_main(first, differing)
        self.assertEqual((code, out, err), (1, "bin/rattle differs at byte 6 (zero based)\n", ""))

        bad = self.folder / "release.tar.bz2"
        bad.write_bytes(b"x")
        code, out, err = self.run_main(first, bad)
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertTrue(err.startswith("compare-archives:"))
