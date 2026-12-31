# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle add NAME`: the entry comes from the index's record, the newest version
that is not yanked unless one is named, and a refusal writes nothing. No test opens a connection.

Run: python3 -m unittest discover -s tests -v
"""

import hashlib
import json
import socket
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle
from test_metadata import no_network
from test_update import FakeIndex, entry


class AddByNameTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.prog = self.dir / "prog"
        self.prog.mkdir()
        self.index = FakeIndex(self.dir / "index")
        self.manifest = self.prog / "Rattle.json"

    def run_add(self, *argv, code=0):
        with mock.patch.object(urllib.request, "urlopen", no_network), \
                mock.patch.object(urllib.request, "urlretrieve", no_network), \
                mock.patch.object(socket, "create_connection", no_network), \
                _cwd(self.prog):
            got, out, err = run_cargo_rattle("add", *argv, "--index", str(self.index.folder))
        self.assertEqual(got, code, out + err)
        return out, err

    def packages(self):
        return json.loads(self.manifest.read_text())["packages"]

    def test_a_name_gets_the_newest_version_that_is_not_yanked(self):
        self.index.add("tiny", {"0.1.0": {}, "0.1.1": {}, "0.1.2": {}}, yanked=["0.1.2"])
        self.run_add("tiny")
        self.assertEqual(self.packages(), {"tiny": entry("tiny", "0.1.1")})

    def required_by_mid(self):
        """`base` in two lines of versions, and `mid`, listed, that requires the older one."""
        self.index.add("base", {"0.1.0": {}, "0.1.1": {}, "0.2.0": {}})
        self.index.add("mid", {"0.1.0": {"base": "0.1.0"}})
        self.run_add("mid")

    def test_a_name_that_a_listed_package_requires_gets_the_newest_version_that_meets_it(self):
        self.required_by_mid()
        self.run_add("base")
        self.assertEqual(self.packages()["base"]["version"], "0.1.1")

    def test_a_named_version_that_breaks_what_a_listed_package_requires_is_refused(self):
        self.required_by_mid()
        before = self.manifest.read_bytes()
        _, err = self.run_add("base@0.2.0", code=1)
        self.assertIn("mid requires base 0.1.0", err)
        self.assertEqual(self.manifest.read_bytes(), before)

    def test_versions_are_compared_as_numbers_not_as_text(self):
        self.index.add("tiny", {"0.2.0": {}, "0.10.0": {}})
        self.run_add("tiny")
        self.assertEqual(self.packages()["tiny"]["version"], "0.10.0")

    def test_a_named_version_is_taken_as_it_is(self):
        self.index.add("tiny", {"0.1.0": {}, "0.1.1": {}})
        self.run_add("tiny@0.1.0")
        self.assertEqual(self.packages(), {"tiny": entry("tiny", "0.1.0")})

    def test_a_yanked_version_that_is_named_is_added_with_a_warning(self):
        self.index.add("tiny", {"0.1.0": {}, "0.1.1": {}}, yanked=["0.1.0"])
        out, _ = self.run_add("tiny@0.1.0")
        self.assertIn("yanked", out)
        self.assertEqual(self.packages()["tiny"]["version"], "0.1.0")

    def test_other_entries_stay_and_the_manifest_keeps_its_other_keys(self):
        self.index.add("tiny", {"0.1.0": {}})
        self.manifest.write_text(json.dumps({"requires": {}, "packages": {
            "other": {"version": "1.0.0", "path": "../other"}}}), encoding="utf-8")
        self.run_add("tiny")
        data = json.loads(self.manifest.read_text())
        self.assertEqual(data["packages"]["other"], {"version": "1.0.0", "path": "../other"})
        self.assertEqual(data["packages"]["tiny"], entry("tiny", "0.1.0"))
        self.assertEqual(data["requires"], {})
        self.assertNotIn(b"\r", self.manifest.read_bytes())

    def test_a_package_that_the_index_lacks_is_refused_and_nothing_is_written(self):
        self.index.add("tiny", {"0.1.0": {}})
        _, err = self.run_add("nosuch", code=1)
        self.assertIn("add-unknown", err)
        self.assertIn("nosuch", err)
        self.assertFalse(self.manifest.exists())

    def test_a_version_that_the_index_lacks_is_refused_and_names_the_versions(self):
        self.index.add("tiny", {"0.1.0": {}, "0.1.1": {}})
        _, err = self.run_add("tiny@9.9.9", code=1)
        self.assertIn("9.9.9", err)
        self.assertIn("0.1.0, 0.1.1", err)
        self.assertFalse(self.manifest.exists())

    def test_a_package_with_every_version_yanked_is_refused(self):
        self.index.add("tiny", {"0.1.0": {}}, yanked=["0.1.0"])
        _, err = self.run_add("tiny", code=1)
        self.assertIn("add-yanked", err)
        self.assertFalse(self.manifest.exists())

    def test_what_is_not_a_url_or_a_name_is_refused_and_nothing_is_written(self):
        self.index.add("tiny", {"0.1.0": {}})
        slips = {"Tiny": "cargo rattle add tiny", "tiny@1.0": "one exact version of three numbers",
                 "tiny@": "the version behind the `@` is missing", "http://example.org/t.zip": "https://example.org/t.zip"}
        for text in ("Tiny", "tiny.text", "tiny@1.0", "tiny@", "http://example.org/t.zip",
                     "../tiny", "ftp://x/y.zip", ""):
            with self.subTest(text=text):
                _, err = self.run_add(text, code=1)
                self.assertIn(slips.get(text, "add takes"), err)
                self.assertFalse(self.manifest.exists())

    def remove(self, *argv):
        with mock.patch.object(urllib.request, "urlopen", no_network), \
                mock.patch.object(socket, "create_connection", no_network), _cwd(self.prog):
            return run_cargo_rattle("remove", *argv)

    def test_remove_right_after_add_keeps_what_the_new_package_requires(self):
        self.index.add("tiny", {"0.1.0": {"ascii": "0.1.0"}})
        self.index.add("ascii", {"0.1.0": {}})
        self.run_add("tiny")
        before = self.manifest.read_bytes()
        code, out, err = self.remove("ascii")
        self.assertEqual(code, 1, out + err)
        self.assertIn("ascii is required by tiny", err)
        self.assertEqual(self.manifest.read_bytes(), before)

    def test_remove_right_after_add_takes_both_without_a_warning(self):
        self.index.add("tiny", {"0.1.0": {"ascii": "0.1.0"}})
        self.index.add("ascii", {"0.1.0": {}})
        self.run_add("tiny")
        code, out, err = self.remove("tiny", "ascii")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("warning", out + err)
        self.assertEqual(self.packages(), {})

    def test_a_note_about_another_archive_is_not_read(self):
        self.index.add("tiny", {"0.1.0": {"ascii": "0.1.0"}})
        self.index.add("ascii", {"0.1.0": {}})
        self.run_add("tiny")
        data = json.loads(self.manifest.read_text())
        data["packages"]["tiny"]["sha256"] = "0" * 64
        self.manifest.write_text(json.dumps(data), encoding="utf-8")
        code, out, err = self.remove("ascii")
        self.assertEqual(code, 0, out + err)
        self.assertIn("is not known here", out)

    def test_a_note_that_cannot_be_written_does_not_stop_add(self):
        self.index.add("tiny", {"0.1.0": {}})
        (self.prog / "target").write_text("a file, not a folder", encoding="utf-8")
        self.run_add("tiny")
        self.assertEqual(self.packages(), {"tiny": entry("tiny", "0.1.0")})

    def test_the_note_does_not_stop_clean_of_a_target_folder_of_ones_own(self):
        self.index.add("tiny", {"0.1.0": {}})
        self.run_add("tiny")
        self.assertTrue((self.prog / "target/packages/requires.json").is_file())
        cargo_rattle.refuse_foreign_target(str(self.prog / "target"), "clean")

    def test_a_requirement_is_added_too(self):
        self.index.add("tiny", {"0.1.0": {"ascii": "0.1.0"}})
        self.index.add("ascii", {"0.1.0": {}, "0.1.1": {}})
        out, _ = self.run_add("tiny")
        self.assertIn("added ascii 0.1.0, which tiny needs", out)
        self.assertEqual(self.packages(), {"tiny": entry("tiny", "0.1.0"), "ascii": entry("ascii", "0.1.0")})

    def test_a_requirement_that_the_index_lacks_is_refused_and_nothing_is_written(self):
        self.index.add("tiny", {"0.1.0": {"core": "0.1.0"}})
        _, err = self.run_add("tiny", code=1)
        self.assertIn("update-conflict", err)
        self.assertIn("core 0.1.0", err)
        self.assertFalse(self.manifest.exists())

    def rewrite(self, name, change):
        """Change the record lines of NAME in the index, as a hostile index could."""
        path = self.index.folder / "packages" / name[:2] / (name + ".json")
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        for record in records:
            if record["t"] == "version":
                change(record)
        path.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in records),
                        encoding="utf-8", newline="\n")

    def refused(self, *words):
        """`add tiny` fails with WORDS, and the manifest is as it was."""
        self.manifest.write_text('{"packages": {}}\n', encoding="utf-8")
        out, err = self.run_add("tiny", code=1)
        for word in words:
            self.assertIn(word, out + err)
        self.assertEqual(self.manifest.read_bytes().replace(b"\r", b""), b'{"packages": {}}\n')

    def test_a_package_that_requires_a_newer_one_of_the_added_package_is_refused(self):
        self.index.add("tiny", {"0.1.0": {"back": "0.1.0"}, "0.1.1": {}})
        self.index.add("back", {"0.1.0": {"tiny": "0.1.1"}})
        self.manifest.write_text('{"packages": {}}\n', encoding="utf-8")
        out, err = self.run_add("tiny@0.1.0", code=1)
        self.assertIn("tiny stays at 0.1.0", out + err)
        self.assertEqual(self.packages(), {})

    def test_packages_that_require_each_other_are_added_once(self):
        self.index.add("tiny", {"0.1.0": {"back": "0.1.0"}})
        self.index.add("back", {"0.1.0": {"tiny": "0.1.0"}})
        self.run_add("tiny")
        self.assertEqual(sorted(self.packages()), ["back", "tiny"])

    def test_a_requirement_with_the_name_of_a_library_crate_or_a_device_is_refused(self):
        for name, word in (("std", "library"), ("con", "Windows")):
            with self.subTest(name):
                self.index.add("tiny", {"0.1.0": {name: "0.1.0"}})
                self.index.add(name, {"0.1.0": {}})
                self.refused(name, word)

    def test_a_package_with_the_name_of_a_library_crate_is_refused(self):
        self.index.add("std", {"0.1.0": {}})
        out, err = self.run_add("std", code=1)
        self.assertIn("library", out + err)
        self.assertFalse(self.manifest.exists())

    def test_a_requirement_that_differs_only_by_a_dash_is_refused(self):
        self.index.add("ti-ny", {"0.1.0": {"ti_ny": "0.1.0"}})
        self.index.add("ti_ny", {"0.1.0": {}})
        out, err = self.run_add("ti-ny", code=1)
        self.assertIn("crate name `ti_ny`", out + err)
        self.assertFalse(self.manifest.exists())

    def test_a_yanked_requirement_is_not_taken(self):
        self.index.add("tiny", {"0.1.0": {"ascii": "0.1.0"}})
        self.index.add("ascii", {"0.1.0": {}}, yanked=["0.1.0"])
        self.refused("ascii 0.1.0")

    def test_a_requirement_without_a_sha256_is_refused(self):
        self.index.add("tiny", {"0.1.0": {"ascii": "0.1.0"}})
        self.index.add("ascii", {"0.1.0": {}})
        self.rewrite("ascii", lambda record: record.pop("sha256"))
        self.refused("index-invalid")

    def test_requires_of_the_wrong_type_or_form_is_refused(self):
        self.index.add("tiny", {"0.1.0": {}})
        for requires in ([], "ascii", 5, None, {"ascii": 1}, {"Ascii": "0.1.0"}, {"a\u001b[2J": "0.1.0"}):
            with self.subTest(requires=requires):
                self.rewrite("tiny", lambda record: record.update(requires=requires))
                self.refused("index-invalid")
                self.assertNotIn("\x1b", "".join(self.run_add("tiny", code=1)))

    def test_packages_of_the_wrong_type_is_refused(self):
        self.index.add("tiny", {"0.1.0": {}})
        self.manifest.write_text('{"packages": []}', encoding="utf-8")
        out, err = self.run_add("tiny", code=1)
        self.assertIn("has to be an object", out + err)
        self.assertEqual(self.manifest.read_text(), '{"packages": []}')

    def test_only_crates_named_after_the_package_go_into_deps(self):
        self.index.add("tiny", {"0.1.0": {}})
        for crates in (["std", "victim", "tiny_\u001b"], "std", [5]):
            with self.subTest(crates=crates):
                self.rewrite("tiny", lambda record: record.update(crates=crates))
                self.manifest.write_text(json.dumps({"name": "p", "crates": {"p": {"deps": ["std"]}}}),
                                         encoding="utf-8")
                self.run_add("tiny")
                self.assertEqual(json.loads(self.manifest.read_text())["crates"]["p"]["deps"], ["std"])

    def test_a_chain_of_requirements_has_an_end(self):
        self.index.add("tiny", {"0.1.0": {"p0": "0.1.0"}})
        for n in range(5):
            self.index.add("p%d" % n, {"0.1.0": {"p%d" % (n + 1): "0.1.0"}})
        self.index.add("p5", {"0.1.0": {}})
        with mock.patch.object(cargo_rattle, "_MOST_CHOSEN", 3):
            self.refused("more than 3 packages")
        self.run_add("tiny")
        self.assertEqual(len(self.packages()), 7)

    def test_the_same_add_again_changes_nothing_and_keeps_the_locked_requirement(self):
        self.index.add("tiny", {"0.1.0": {"ascii": "0.1.0"}})
        self.index.add("ascii", {"0.1.0": {}})
        self.run_add("tiny")
        before = self.manifest.read_bytes()
        self.run_add("tiny")
        self.assertEqual(self.manifest.read_bytes(), before)
        self.rewrite("ascii", lambda record: record.update(sha256="0" * 64))
        self.run_add("tiny")
        self.assertEqual(self.manifest.read_bytes(), before)

    def test_an_interrupted_add_writes_nothing(self):
        self.index.add("tiny", {"0.1.0": {"ascii": "0.1.0"}})
        self.index.add("ascii", {"0.1.0": {}})
        self.manifest.write_text('{"packages": {}}\n', encoding="utf-8")
        with mock.patch.object(cargo_rattle._Resolver, "run", side_effect=KeyboardInterrupt):
            try:
                self.run_add("tiny", code=130)
            except KeyboardInterrupt:
                pass
        self.assertEqual(self.packages(), {})


class WhatAPersonWroteIntoAnEntry(unittest.TestCase):
    """`optional`, `features` and `default_features` say how the program uses a package. Each command that puts another
    version, or another place of it, into Rattle.json dropped them without a word: `update` turned an optional package on."""

    OPTIONS = {"optional": True, "features": ["fast"], "default_features": False}
    setUp, packages = AddByNameTests.setUp, AddByNameTests.packages

    def options_after(self, command, *argv):
        """`command` on a manifest whose `tiny` 0.1.0 has the options; returns (the entry, what was said)."""
        self.manifest.write_text(json.dumps({"requires": {"tiny": {"version": "0.1.0", "optional": True}},
                                             "packages": {"tiny": dict(self.OPTIONS, **self.now)}}), encoding="utf-8")
        with mock.patch.object(urllib.request, "urlopen", no_network), \
                mock.patch.object(socket, "create_connection", no_network), _cwd(self.prog):
            code, out, err = run_cargo_rattle(command, *argv)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(json.loads(self.manifest.read_text())["requires"], {"tiny": {"version": "0.1.0", "optional": True}})
        return json.loads(out)["packages"]["tiny"] if command == "vendor" else self.packages()["tiny"], out + err

    def test_stays_whatever_replaces_the_entry(self):
        archives = self.dir / "archives"
        archives.mkdir()
        self.index.add("tiny", {"0.1.0": {}, "0.1.5": {}}, archives=archives)
        there = {}
        for vers in ("0.1.0", "0.1.5"):
            data = (archives / ("tiny-%s.zip" % vers)).read_bytes()
            there[vers] = {"version": vers, "url": (archives / ("tiny-%s.zip" % vers)).as_uri(),
                           "sha256": hashlib.sha256(data).hexdigest()}
        in_index = {vers: dict(there[vers], url=entry("tiny", vers)["url"]) for vers in there}
        folder = self.dir / "tiny"
        (folder / "src").mkdir(parents=True)
        (folder / "src/lib.rt").write_text("pub fn f() {}\n", encoding="utf-8")
        (folder / "Rattle.json").write_text(json.dumps({"name": "tiny", "version": "0.1.0", "crates": {"tiny": {"path": "."}},
                                                        "features": {"fast": []}}), encoding="utf-8")
        index = ("--index", str(self.index.folder))
        for command, argv, now, new in (
                ("update", index, in_index["0.1.0"], in_index["0.1.5"]),
                ("add", ("tiny",) + index, in_index["0.1.0"], in_index["0.1.5"]),
                ("add", (there["0.1.5"]["url"],), in_index["0.1.0"], there["0.1.5"]),
                ("add", ("--path", "../tiny"), in_index["0.1.0"], {"version": "0.1.0", "path": "../tiny"}),
                ("vendor", (), there["0.1.0"], {"version": "0.1.0", "path": "vendor/tiny"})):
            with self.subTest(command=command, argv=argv):
                self.now = now
                self.assertEqual(self.options_after(command, *argv)[0], dict(self.OPTIONS, **new))

    def test_the_same_version_again_is_no_other_sha256(self):
        """`add tiny@0.1.0` said that the index gave it another sha256, and showed the same one twice."""
        self.index.add("tiny", {"0.1.0": {}})
        self.now = entry("tiny", "0.1.0")
        now, said = self.options_after("add", "tiny@0.1.0", "--index", str(self.index.folder))
        self.assertEqual(now, dict(self.OPTIONS, **self.now))
        self.assertNotIn("sha256 than", said)
        self.assertNotIn("it replaces", said)
        self.now = dict(self.now, sha256="0" * 64)  # the control
        self.assertIn("another sha256 than the entry", self.options_after("add", "tiny@0.1.0", "--index", str(self.index.folder))[1])


if __name__ == "__main__":
    unittest.main()
