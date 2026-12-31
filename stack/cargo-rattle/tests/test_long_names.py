# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""A package name has 2 to 64 characters in the index (it was 32 until preview 3), and a name of 64
characters adds no length to any path that a user's machine writes. No test opens a connection.

Run: python3 -m unittest discover -s tests -v
"""

import json
import os
import tempfile
import unittest
import zipfile
import hashlib
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle
from test_update import FakeIndex, entry
from test_vendor import write_program

LONGEST = "r" + "a" * 63  # 64 characters, as one package of a partner's index has
TOO_LONG = LONGEST + "a"


class TheLimit(unittest.TestCase):
    def test_the_index_takes_3_to_64_characters(self):
        self.assertEqual((cargo_rattle.SHORTEST_NAME, cargo_rattle.LONGEST_NAME), (2, 64))
        self.assertEqual(len(LONGEST), 64)
        self.assertIsNone(cargo_rattle.check_new_name(LONGEST, [], []))
        with self.assertRaises(cargo_rattle.Refusal) as caught:
            cargo_rattle.check_new_name(TOO_LONG, [], [])
        self.assertEqual(caught.exception.code, "name-form")
        self.assertIn("2 to 64", caught.exception.detail)
        with self.assertRaises(cargo_rattle.Refusal):
            cargo_rattle.check_new_name("a", [], [])

    def test_the_validator_of_the_index_has_the_same_limit_in_the_same_words(self):
        validator = Path(__file__).resolve().parents[3] / ".github" / "scripts" / "crate_index.py"
        if not validator.is_file():
            self.skipTest("the validator is not in this tree")
        text = validator.read_text(encoding="utf-8")
        self.assertIn("SHORTEST_NAME, LONGEST_NAME = 2, 64", text)
        self.assertIn("a name is not 2 to 64 lowercase", text)

    def test_the_rfc_says_64(self):
        rfc = Path(__file__).resolve().parents[3] / "rfcs" / "0000-package-index.md"
        if not rfc.is_file():
            self.skipTest("the RFC is not in this tree")
        text = rfc.read_text(encoding="utf-8")
        self.assertNotIn("3 to 32", text)
        self.assertIn("2 to 64", text)

    def test_the_page_of_the_crates_says_64(self):
        page = Path(__file__).resolve().parents[2] / "README.md"
        if not page.is_file():
            self.skipTest("stack/README.md is not in this tree")
        self.assertIn("A name in the index has two to %d characters." % cargo_rattle.LONGEST_NAME, page.read_text(encoding="utf-8"))


class ByName(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name).resolve()
        self.prog = self.dir / "prog"
        self.prog.mkdir()
        self.index = FakeIndex(self.dir / "index")

    def run_cr(self, *argv, code=0):
        with _cwd(self.prog), mock.patch.object(cargo_rattle, "fetch", self.no_fetch):
            got, out, err = run_cargo_rattle(*argv, "--index", str(self.index.folder))
        self.assertEqual(got, code, out + err)
        return out, err

    @staticmethod
    def no_fetch(url, *_a, **_k):
        raise AssertionError("asked for %s" % url)

    def test_add_by_a_name_of_64_characters(self):
        self.index.add(LONGEST, {"0.1.0": {}})
        out, _ = self.run_cr("add", LONGEST)
        self.assertIn("added %s 0.1.0" % LONGEST, out)
        self.assertEqual(json.loads((self.prog / "Rattle.json").read_text())["packages"],
                         {LONGEST: entry(LONGEST, "0.1.0")})

    def test_search_finds_it_in_a_folder(self):
        self.index.add(LONGEST, {"0.1.0": {}})
        out, _ = self.run_cr("search", "aaaa")
        self.assertIn(LONGEST, out)

    def test_a_package_that_requires_a_name_of_64_characters(self):
        self.index.add(LONGEST, {"0.1.0": {}})
        self.index.add("tiny", {"0.1.0": {LONGEST: "0.1.0"}})
        out, _ = self.run_cr("add", "tiny")
        self.assertIn("added %s 0.1.0, which tiny needs" % LONGEST, out)


def archive_with(folder, name, version, rest_names):
    """NAME-VERSION.zip whose entries are `NAME-VERSION/` + each of `rest_names`."""
    top = "%s-%s" % (name, version)
    path = Path(folder) / (top + ".zip")
    manifest = {"name": name, "version": version, "crates": {name: {"path": "."}}}
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(top + "/Rattle.json", json.dumps(manifest))
        for rest in rest_names:
            z.writestr(top + "/" + rest, "pub fn f() {}\n")
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def deepest_entry(name, version, total=200):
    """The longest entry name that V5 lets through (200 bytes, parts of at most 64 bytes, at most
    16 folders) below `NAME-VERSION/`, as the part after that folder."""
    room = total - len("%s-%s/" % (name, version))
    parts = []
    while room >= 2 and len(parts) < 16:
        parts.append("d" * min(64, room - 1 if len(parts) else room))
        room -= len(parts[-1]) + 1
    parts[-1] = parts[-1][:-1] + "f"  # the file
    return "/".join(parts)


class OnDisk(unittest.TestCase):
    """The folders that `vendor` writes are `vendor/NAME/REST`, from the archive's own entries
    `NAME-VERSION/REST`. The 200 bytes of V5 count the whole entry name, name included, so a longer
    name leaves less for REST: the longest path below the project is `vendor/` + 199 bytes - len
    (VERSION) whatever the name, so the room that a Windows user's own folder has (260 minus that) is
    the same as it was with names of 32."""

    def archive(self, folder, name, version="0.1.0", room=200):
        """An archive whose deepest entry has at most `room` bytes: (path, sha256, REST)."""
        rest = deepest_entry(name, version, room)
        path, digest = archive_with(folder, name, version, [rest])
        return path, digest, rest

    def test_the_longest_entry_has_the_same_path_below_vendor_for_a_name_of_32_and_of_64(self):
        with tempfile.TemporaryDirectory() as tmp:
            longest = {}
            for name in (LONGEST, "r" + "a" * 31):
                path, _digest, rest = self.archive(tmp, name)
                longest[name] = len("vendor/%s/%s" % (name, rest))
                self.assertIn(len("%s-0.1.0/%s" % (name, rest)), range(196, 201))  # the deepest there is
            self.assertEqual(len(set(longest.values())), 1, longest)
            self.assertLessEqual(max(longest.values()), 206 - len("0.1.0"))
            # what a Windows user's folder may take: MAX_PATH of 260 counts the end of the string
            self.assertGreaterEqual(259 - max(longest.values()), 50)

    def test_a_package_with_a_name_of_64_characters_is_vendored_with_a_deep_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp).resolve()
            cache, prog = top / "cache", top / "p"
            cache.mkdir()
            prog.mkdir()
            # as deep as this machine lets a path be: 259 characters in all, and never above V5's 200
            fits = 259 - len(str(prog)) - len(os.sep + "vendor" + os.sep + LONGEST + os.sep)
            path, digest, rest = self.archive(cache, LONGEST, room=min(200, fits + len(LONGEST) + 7))
            self.assertGreater(len(rest), 40)
            write_program(prog, {LONGEST: {"version": "0.1.0", "url": path.as_uri(), "sha256": digest}})
            with _cwd(prog):
                got, out, err = run_cargo_rattle("vendor")
            self.assertEqual(got, 0, out + err)
            self.assertTrue((prog / "vendor" / LONGEST / rest).is_file())
            self.assertTrue((prog / "vendor" / LONGEST / "Rattle.json").is_file())


if __name__ == "__main__":
    unittest.main()
