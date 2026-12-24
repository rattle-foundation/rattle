# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for how an archive is read: the names that are checked are the names that are written,
and an entry gives no more bytes than it says.

Run: python3 -m unittest discover -s tests -v
"""

import hashlib
import io
import json
import struct
import tempfile
import unittest
import unittest.mock
import warnings
import zipfile
import zlib
from pathlib import Path

from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle

TOP = "tiny-0.1.0"
MANIFEST = json.dumps({"name": "tiny", "version": "0.1.0", "crates": {"tiny": {"path": "."}}})


def unicode_path(raw, other):
    """The extra field that gives the entry `raw` the second name `other`."""
    body = struct.pack("<BL", 1, zlib.crc32(raw.encode())) + other.encode()
    return struct.pack("<HH", 0x7075, len(body)) + body


def archive(entries=(), manifest_extra=b""):
    """An archive of `tiny` with ENTRIES, each (name, extra field, data)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as z:
        for name, extra, data in [(TOP + "/Rattle.json", manifest_extra, MANIFEST),
                                  (TOP + "/src/lib.rt", b"", "pub fn f() {}\n"), *entries]:
            info = zipfile.ZipInfo(name)
            info.extra, info.compress_type = extra, zipfile.ZIP_DEFLATED
            z.writestr(info, data)
    return buffer.getvalue()


class ArchiveReadingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.prog, self.away = self.dir / "prog", self.dir / "away"
        self.prog.mkdir()
        self.away.mkdir()

    def refused(self, data, code):
        with self.assertRaises(cargo_rattle.Refusal) as caught:
            cargo_rattle.read_archive(data)
        self.assertEqual(caught.exception.code, code)

    def commands(self, data):
        """`vendor` and `check` of a program that depends on the archive: both refuse it."""
        file = self.dir / "a.zip"
        file.write_bytes(data)
        (self.prog / "src").mkdir(exist_ok=True)
        (self.prog / "src/lib.rt").write_text("pub fn g() {}\n")
        (self.prog / "Rattle.json").write_text(json.dumps({
            "name": "app", "version": "0.1.0", "crates": {"app": {"path": "."}},
            "packages": {"tiny": {"version": "0.1.0", "url": file.as_uri(),
                                  "sha256": hashlib.sha256(data).hexdigest()}}}))
        for command in ("vendor", "check"):
            with _cwd(self.prog):
                code, _, err = run_cargo_rattle(command)
            self.assertEqual(list(self.away.iterdir()), [], command)
            self.assertNotEqual(code, 0)
            self.assertIn("refused", str(err) + str(code))

    def test_an_entry_with_a_second_name_writes_nothing_anywhere(self):
        raw = TOP + "/aaa"
        for other in (TOP + "/" + str(self.away / "x"), TOP + "/../../../away/x",
                      TOP + "/src/other.rt", raw):
            data = archive([(raw, unicode_path(raw, other), "marker")])
            self.commands(data)
            self.assertEqual(list(self.away.iterdir()), [])
            self.refused(data, "zip-feature")

    def test_a_git_folder_in_an_archive_is_refused(self):
        for name in (".git/config", ".GIT/config", "src/.git/config", ".gitmodules", "GIT~1/config"):
            self.refused(archive([(TOP + "/" + name, b"", "[core]\n")]), "zip-name-git")
        cargo_rattle.read_archive(archive([(TOP + "/.gitignore", b"", "target\n")]))

    def test_a_bare_repository_in_an_archive_is_refused(self):
        bare = [(TOP + "/vendor/x/" + n, b"", "x") for n in ("HEAD", "objects/k", "refs/k", "config")]
        self.refused(archive(bare), "zip-name-git")
        for name in ("HEAD", "objects/k"):  # a file called HEAD, or a folder called objects, is no repository
            cargo_rattle.read_archive(archive([(TOP + "/docs/" + name, b"", "x")]))

    def test_a_local_archive_is_read_by_the_names_that_every_reader_takes(self):
        raw = TOP + "/Rattle.json"
        data = archive(manifest_extra=unicode_path(raw, TOP + "/other.json"))
        file = self.dir / "b.zip"
        file.write_bytes(data)
        self.assertEqual(cargo_rattle._archive_manifest(file, hashlib.sha256(data).hexdigest())[1], "unreadable")
        good = archive()
        file.write_bytes(good)
        self.assertEqual(cargo_rattle._archive_manifest(file, hashlib.sha256(good).hexdigest())[1], "archive")

    def test_every_entry_has_the_name_of_the_directory_in_its_own_header(self):
        data = archive([(TOP + "/src/more.rt", b"", "pub fn g() {}\n")])
        local = data.replace(TOP.encode() + b"/src/more.rt", TOP.encode() + b"/src/more.rx", 1)
        self.assertNotEqual(local, data)
        self.refused(local, "zip-feature")

    def test_the_manifest_has_no_second_name_either(self):
        raw = TOP + "/Rattle.json"
        self.refused(archive(manifest_extra=unicode_path(raw, TOP + "/other.json")), "zip-feature")

    def test_the_unpacker_does_not_rely_on_the_checks(self):
        data = archive()
        manifest, files = cargo_rattle.read_archive(data)
        for rel in ("../away/x", str(self.away / "x"), "a/../../away/x"):
            stage = self.dir / "stage"
            stage.mkdir(exist_ok=True)
            with unittest.mock.patch.object(cargo_rattle, "read_archive",
                                            lambda _: (manifest, [(rel, files[0][1])])):
                why = cargo_rattle._vendor_unpack(data, "tiny", "0.1.0", stage)
            self.assertTrue(why is not None or list(self.away.iterdir()) == [], rel)
            self.assertEqual(list(self.away.iterdir()), [])

    def test_a_directory_that_cannot_be_read_one_way_is_refused(self):
        data = archive()
        # Bytes before the archive: Python moves every offset, another reader does not.
        self.refused(b"#!/bin/sh\n" + data, "zip-structure")

    def test_an_entry_that_holds_more_than_it_says_is_refused_without_reading_it_all(self):
        data = bytearray(archive([(TOP + "/big", b"", b"\0" * (64 << 20))]))
        at = data.rfind(b"PK\x01\x02")
        struct.pack_into("<I", data, at + 24, 10)
        _, files = cargo_rattle.read_archive(bytes(data))
        import tracemalloc
        tracemalloc.start()
        why = cargo_rattle._vendor_unpack(bytes(data), "tiny", "0.1.0", self.dir / "stage")
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        self.assertIsNotNone(why)
        self.assertLess(peak, 8 << 20)

    def test_an_encrypted_or_oddly_packed_entry_is_refused_in_words(self):
        data = bytearray(archive([(TOP + "/x", b"", "x")]))
        at = data.rfind(b"PK\x01\x02")
        encrypted = bytearray(data)
        struct.pack_into("<H", encrypted, at + 8, 1)
        self.refused(bytes(encrypted), "zip-feature")
        struct.pack_into("<H", data, at + 10, 14)
        self.refused(bytes(data), "zip-feature")

    def test_an_entry_that_python_cannot_open_is_refused_in_words(self):
        entry = (TOP + "/aaa", b"", "x")
        at = archive([entry]).rfind(b"PK\x01\x02")
        patch, name = bytearray(archive([entry])), bytearray(archive([entry]))
        patch[at + 8] |= 0x20  # "compressed patched data"
        self.refused(bytes(patch), "zip-feature")
        name[at + 9] |= 0x08  # "the name is UTF-8", and it is not
        name[at + 46 + len(TOP) + 1] = 0xFF
        self.refused(bytes(name), "zip-bad")

    def test_a_plain_archive_is_read_as_before(self):
        manifest, files = cargo_rattle.read_archive(archive([(TOP + "/specs/", b"", "")]))
        self.assertEqual(manifest["name"], "tiny")
        self.assertEqual([rel for rel, _ in files], ["Rattle.json", "src/lib.rt"])


if __name__ == "__main__":
    warnings.simplefilter("ignore")
    unittest.main()
