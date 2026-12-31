# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""A package in a folder that has got another version since `add --path`: each command says so, and says what to do.

Run: python3 -m unittest discover -s tests -v
"""

import json
import unittest

from test_build import Base, cargo_rattle, write
from test_vendor import make_archive

NOW = "its manifest says util 0.2.0, but the entry names util 0.1.0"
ADVICE = "; `cargo rattle add --path FOLDER`, with that folder again, takes the version that is there now"


class PathVersion(Base):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.run_in(self.work, "new", "--lib", "util")[0], 0)
        self.app = self.project("app")
        self.assertEqual(self.run_in(self.app, "add", "--path", "../util")[0], 0)
        write(self.work / "index" / "packages" / "none", "")
        self.update = ("update", "--index", str(self.work / "index"))

    def util(self, **keys):
        file = self.work / "util" / "Rattle.json"
        write(file, json.dumps(dict(json.loads(file.read_text(encoding="utf-8")), **keys)))

    def test_each_command_that_reads_the_folder_says_it_and_what_to_do(self):
        self.assertEqual(self.run_in(self.app, "lock")[0], 0)
        lock = (self.app / "Rattle.lock.json").read_bytes()
        self.util(version="0.2.0")
        for argv in (("build", "--compiler", str(self.compiler)), ("status",), ("lock",), ("lock", "--locked"),
                     self.update, self.update + ("util",), self.update + ("--dry-run",)):
            with self.subTest(argv=argv):
                code, out, err = self.run_in(self.app, *argv)
                self.assertEqual(code, 1, out + err)
                self.assertIn(NOW + ADVICE, err)
                self.assertNotIn("nothing to update", out)
        self.assertEqual((self.app / "Rattle.lock.json").read_bytes(), lock)
        code, out, _ = self.run_in(self.app, "tree")
        self.assertEqual(code, 0)
        self.assertIn("util v0.1.0 (manifest not available: %s%s)" % (NOW, ADVICE), out)

    def test_vendor_says_it_too_and_writes_nothing(self):
        file = self.app / "Rattle.json"
        manifest = json.loads(file.read_text(encoding="utf-8"))
        archive, digest = make_archive(self.work, "tiny", "0.1.0")
        manifest["packages"]["tiny"] = {"version": "0.1.0", "url": archive.as_uri(), "sha256": digest}
        write(file, json.dumps(manifest))
        other = "its manifest says other 0.1.0, but the entry names util 0.1.0"
        for keys, words in (({"version": "0.2.0"}, NOW + ADVICE), ({"version": "0.1.0", "name": "other"}, other)):
            self.util(**keys)
            code, out, err = self.run_in(self.app, "vendor")
            self.assertEqual((code, out), (1, ""), err)
            self.assertIn("nothing was vendored; 1 of 2 package(s) could not be:\n  util: %s\n" % words, err)
            self.assertFalse((self.app / "vendor").exists())
        # From a workspace's root the path is another one.
        write(self.work / "Rattle.json", '{"workspace": {"members": ["app"]}}')
        self.assertIn(other, self.run_in(self.work, "vendor")[2])
        (self.work / "Rattle.json").unlink()
        # What a build takes, it takes. And a folder that is not checked out says nothing.
        self.util(name="util")
        for _ in range(2):
            code, out, err = self.run_in(self.app, "vendor")
            self.assertEqual(code, 0, err)
            self.assertEqual(json.loads(out)["packages"], {"util": {"version": "0.1.0", "path": "../util"},
                                                           "tiny": {"version": "0.1.0", "path": "vendor/tiny"}})
            self.assertTrue((self.app / "vendor" / "tiny" / "src" / "lib.rt").is_file())
            (self.work / "util" / "Rattle.json").unlink(missing_ok=True)

    def test_each_of_two_packages_has_its_own_words(self):
        self.assertEqual(self.run_in(self.work, "new", "--lib", "aside")[0], 0)
        self.assertEqual(self.run_in(self.app, "add", "--path", "../aside")[0], 0)
        self.util(version="0.2.0")
        write(self.work / "aside" / "Rattle.json", "[]")
        code, _, err = self.run_in(self.app, *self.update)
        self.assertEqual(code, 1, err)
        self.assertIn("aside: ", err)
        self.assertNotIn("util", err)

    def test_the_advice_is_right(self):
        self.util(version="0.2.0")
        self.assertEqual(self.run_in(self.app, "add", "--path", "../util")[0], 0)
        for argv in (("lock",), self.update, ("build", "--compiler", str(self.compiler))):
            code, out, err = self.run_in(self.app, *argv)
            self.assertEqual(code, 0, out + err)

    def test_the_advice_keeps_what_the_entry_says_of_features(self):
        file, kept = self.app / "Rattle.json", {"optional": True, "features": ["fast"], "default_features": False}
        manifest = json.loads(file.read_text(encoding="utf-8"))
        manifest["packages"]["util"].update(kept)
        write(file, json.dumps(manifest))
        self.util(version="0.2.0", features={"fast": []})
        self.assertEqual(self.run_in(self.app, "add", "--path", "../util")[0], 0)
        self.assertEqual(json.loads(file.read_text(encoding="utf-8"))["packages"]["util"],
                         dict(kept, version="0.2.0", path="../util"))

    def test_a_folder_that_is_not_checked_out_leaves_the_word_of_the_old_lock(self):
        self.assertEqual(self.run_in(self.app, "lock")[0], 0)
        lock, manifest = (self.app / "Rattle.lock.json").read_bytes(), self.work / "util" / "Rattle.json"
        manifest.unlink()  # as a git submodule that nobody asked for: the folder is there, and empty
        code, out, err = self.run_in(self.app, *self.update)
        self.assertEqual((code, "nothing to update" in out), (0, True), out + err)
        self.assertEqual((self.app / "Rattle.lock.json").read_bytes(), lock)
        file = self.app / "Rattle.json"
        program = file.read_text(encoding="utf-8")
        write(file, program.replace("../util", "../fork"))  # of this folder the lock says nothing
        self.assertEqual(self.run_in(self.app, *self.update)[0], 1)
        write(file, program)
        (self.app / "Rattle.lock.json").unlink()  # nothing knows what it requires
        code, _, err = self.run_in(self.app, *self.update)
        self.assertEqual(code, 1, err)
        self.assertIn("util: Rattle.json in %s: " % manifest.parent.as_posix(), err)
        self.assertNotIn("archive", err)

    def test_a_workspace_does_the_same_from_its_root(self):
        write(self.work / "Rattle.json", '{"workspace": {"members": ["app"]}}')
        self.assertEqual(self.run_in(self.app, "lock")[0], 0)
        manifest = self.work / "util" / "Rattle.json"
        self.util(version="0.2.0")
        for folder in (self.work, self.app):
            self.assertIn(NOW + ADVICE, self.run_in(folder, *self.update)[2])
        manifest.unlink()
        for folder in (self.work, self.app):
            code, out, err = self.run_in(folder, *self.update)
            self.assertEqual(code, 0, out + err)

    def test_the_tree_of_one_member_says_it_too(self):
        write(self.work / "Rattle.json", '{"workspace": {"members": ["app", "util"]}}')
        self.util(version="0.2.0")
        self.assertIn(NOW, self.run_in(self.app, "tree")[1])

    def test_a_folder_with_another_package_gets_no_advice(self):
        self.util(name="other")
        for argv in (("build", "--compiler", str(self.compiler)), ("lock",), self.update):
            with self.subTest(argv=argv):
                code, _, err = self.run_in(self.app, *argv)
                self.assertEqual(code, 1, err)
                self.assertIn("its manifest says other 0.1.0, but the entry names util 0.1.0\n", err)
        # nor does an archive: `add --path` wouldn't take that one
        archive = {"version": "0.1.0", "url": "https://index.example/util-0.1.0.zip", "sha256": "0" * 64}
        self.assertEqual(cargo_rattle._another_version({"name": "util", "version": "0.2.0"}, "util", archive), NOW)

    def test_a_manifest_without_a_version_gets_no_advice_that_add_refuses(self):
        for version in (None, 2, ""):
            self.util(version=version)
            for argv in (("build", "--compiler", str(self.compiler)), ("lock",), self.update):
                with self.subTest(version=version, argv=argv):
                    code, _, err = self.run_in(self.app, *argv)
                    self.assertEqual(code, 1, err)
                    self.assertIn("its manifest has no `version`, or it is not a text\n", err)

    def test_a_manifest_that_is_no_object_is_refused(self):
        write(self.work / "util" / "Rattle.json", "[]")
        for argv in (("build", "--compiler", str(self.compiler)), self.update):
            with self.subTest(argv=argv):
                code, _, err = self.run_in(self.app, *argv)
                self.assertEqual(code, 1, err)
                self.assertIn("not a JSON object", err)
        self.assertIn("not a JSON object", self.run_in(self.app, "tree")[1])


if __name__ == "__main__":
    unittest.main()
