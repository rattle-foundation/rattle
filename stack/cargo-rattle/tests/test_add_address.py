# Copyright 2026 Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests for `cargo rattle add ADDRESS` (rfcs/0000-package-index.md, line 70): an argument
that is neither a URL nor a name, but has a `/`, is looked up by its package address in the
index, and the package is added under its short name -- if the record itself carries that
`from`. No test opens a connection: a local folder index is a `FakeIndex`, and a remote one
serves a mocked `fetch` (search.json) with no package files.

Run: python3 -B -m unittest discover -s tests -p 'test_add_address.py' -v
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
from test_update import FakeIndex

ADDR = "github.com/someone/http"
OTHER_ADDR = "github.com/someone/other"


def sha_of(name, vers):
    return hashlib.sha256(("%s-%s example archive" % (name, vers)).encode()).hexdigest()


def url_of(name, vers):
    return "https://github.com/someone/%s/releases/download/v%s/%s-%s.zip" % (
        name, vers, name, vers)


def entry(name, vers, from_addr=None):
    """The `packages` entry that the index's record of NAME VERS gives."""
    return {"version": vers, **({"from": from_addr} if from_addr else {}), "url": url_of(name, vers),
            "sha256": sha_of(name, vers)}


def write_index(index, name, versions, from_addr=None, yanked=(), moved=None):
    """A package file with one `from` for the whole name (every version record carries it),
    or no `from` at all when `from_addr` is None. `moved` is a (from, to) address pair that a
    `moved` record continues, written after the version before it."""
    lines = ['{"t":"owners","github":[{"id":1000001,"login":"someone"}]}']
    for vers in versions:
        record = {"t": "version", "vers": vers, "url": url_of(name, vers),
                  "sha256": sha_of(name, vers), "size": 100, "crates": [name],
                  "requires": {}, "license": "Apache-2.0"}
        if from_addr is not None:
            record["from"] = from_addr
        lines.append(json.dumps(record, separators=(",", ":")))
    for vers in yanked:
        lines.append(json.dumps({"t": "yank", "vers": vers, "reason": "broken"},
                                separators=(",", ":")))
    if moved is not None:
        frm, to = moved
        lines.append(json.dumps({"t": "moved", "from": frm, "to": to}, separators=(",", ":")))
    path = index.folder / "packages" / name[:2] / (name + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="")
    return path


class AddByAddressTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.prog = self.dir / "prog"
        self.prog.mkdir()
        self.index = FakeIndex(self.dir / "index")
        self.manifest = self.prog / "Rattle.json"

    def packages(self):
        return json.loads(self.manifest.read_text())["packages"] if self.manifest.exists() else {}

    def run_add(self, *argv, code=0, index=None):
        with mock.patch.object(urllib.request, "urlopen", no_network), \
                mock.patch.object(urllib.request, "urlretrieve", no_network), \
                mock.patch.object(socket, "create_connection", no_network), \
                _cwd(self.prog):
            got, out, err = run_cargo_rattle(
                "add", *argv, "--index", index or str(self.index.folder))
        self.assertEqual(got, code, out + err)
        return out, err

    # --- a local folder index ---

    def test_a_name_is_added_by_its_address(self):
        write_index(self.index, "http", ["0.1.0"], from_addr=ADDR)
        self.run_add(ADDR)
        self.assertEqual(self.packages(), {"http": entry("http", "0.1.0", ADDR)})

    def test_a_version_is_named_with_an_at_suffix(self):
        write_index(self.index, "http", ["0.1.0", "0.2.0"], from_addr=ADDR)
        # A second package with the same version number at another address must not collide.
        write_index(self.index, "other", ["0.1.0"], from_addr=OTHER_ADDR)
        self.run_add(ADDR + "@0.1.0")
        self.assertEqual(self.packages(), {"http": entry("http", "0.1.0", ADDR)})

    def test_an_address_no_package_keeps_is_refused_and_nothing_is_written(self):
        write_index(self.index, "http", ["0.1.0"], from_addr=ADDR)
        _, err = self.run_add(OTHER_ADDR, code=1)
        self.assertIn("add-unknown", err)
        self.assertIn(OTHER_ADDR, err)
        self.assertFalse(self.manifest.exists())

    def test_two_names_at_one_address_are_listed_and_none_is_added(self):
        write_index(self.index, "zeta", ["0.1.0"], from_addr=ADDR)
        write_index(self.index, "alpha", ["0.1.0"], from_addr=ADDR)
        _, err = self.run_add(ADDR, code=1)
        self.assertIn("add-ambiguous", err)
        self.assertIn("alpha", err)
        self.assertIn("zeta", err)
        # the names are listed in sorted order
        self.assertLess(err.index("alpha"), err.index("zeta"))
        self.assertFalse(self.manifest.exists())

    def test_a_moved_package_is_added_by_its_new_address(self):
        write_index(self.index, "http", ["0.2.0"], from_addr="github.com/neworg/http")
        self.run_add("github.com/neworg/http")
        self.assertEqual(self.packages(), {"http": entry("http", "0.2.0", "github.com/neworg/http")})

    def test_a_moved_package_is_added_by_an_older_address_with_a_version(self):
        """A package that moved: the newest version's `from` is the new address, but the
        version before the `moved` record still carries the old one, so `add OLD@0.1.0`
        resolves to that older version (whose record's `from` is OLD)."""
        old = "github.com/someone/http"
        new = "github.com/neworg/http"
        path = write_index(self.index, "http", ["0.1.0"], from_addr=old)
        # append the move and a newer version that carries the new address
        lines = path.read_text(encoding="utf-8").splitlines()
        lines.append(json.dumps({"t": "moved", "from": old, "to": new}, separators=(",", ":")))
        record = {"t": "version", "vers": "0.2.0", "url": url_of("http", "0.2.0"),
                  "sha256": sha_of("http", "0.2.0"), "size": 100, "crates": ["http"],
                  "requires": {}, "license": "Apache-2.0", "from": new}
        lines.append(json.dumps(record, separators=(",", ":")))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="")
        # the current address is now the new one
        self.run_add(old + "@0.1.0")
        self.assertEqual(self.packages(), {"http": entry("http", "0.1.0", ADDR)})

    def test_an_older_address_with_no_version_after_a_move_is_refused(self):
        """The same moved package, but asked for by its old address with no `@VERSION`: the
        newest version's `from` is the new address, so the old address matches nothing."""
        old = "github.com/someone/http"
        new = "github.com/neworg/http"
        path = write_index(self.index, "http", ["0.1.0"], from_addr=old)
        lines = path.read_text(encoding="utf-8").splitlines()
        lines.append(json.dumps({"t": "moved", "from": old, "to": new}, separators=(",", ":")))
        record = {"t": "version", "vers": "0.2.0", "url": url_of("http", "0.2.0"),
                  "sha256": sha_of("http", "0.2.0"), "size": 100, "crates": ["http"],
                  "requires": {}, "license": "Apache-2.0", "from": new}
        lines.append(json.dumps(record, separators=(",", ":")))
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="")
        _, err = self.run_add(old, code=1)
        self.assertIn("add-unknown", err)
        self.assertFalse(self.manifest.exists())

    def test_a_local_index_needs_no_search_json(self):
        """A folder index has no search.json; `add ADDRESS` reads the package files instead."""
        write_index(self.index, "http", ["0.1.0"], from_addr=ADDR)
        self.assertFalse((self.index.folder / "search.json").exists())
        self.run_add(ADDR)
        self.assertEqual(self.packages(), {"http": entry("http", "0.1.0", ADDR)})


class AddByAddressRemoteTests(unittest.TestCase):
    """A remote index: `fetch` is mocked to serve search.json, and there are no package files
    (a served index has its files fetched by name only)."""

    INDEX = "https://index.example.org/index/"

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.prog = self.dir / "prog"
        self.prog.mkdir()
        self.manifest = self.prog / "Rattle.json"

    def packages(self):
        return json.loads(self.manifest.read_text())["packages"] if self.manifest.exists() else {}

    def fetch_for(self, search_entries, record_by_name):
        """A fake `fetch`: search.json is `search_entries` (None = not served), and a package
        file is the JSON-lines bytes of `record_by_name[name]` (a list of records)."""
        asked = []

        def fake(url, most, missing_ok=False):
            asked.append(url)
            if url.endswith("search.json"):
                return None if search_entries is None else json.dumps(search_entries).encode()
            if url.endswith("config.json"):
                return b'{"schema": 1}'
            # packages/xx/name.json
            name = url.rsplit("/", 1)[-1].removesuffix(".json")
            records = record_by_name.get(name)
            if records is None:
                return None
            return ("\n".join(json.dumps(r, separators=(",", ":")) for r in records) + "\n").encode()

        return fake, asked

    def run_add(self, search_entries, record_by_name, *argv, code=0):
        fake, asked = self.fetch_for(search_entries, record_by_name)
        with mock.patch.object(cargo_rattle, "fetch", fake), \
                mock.patch.object(urllib.request, "urlopen", no_network), \
                mock.patch.object(urllib.request, "urlretrieve", no_network), \
                mock.patch.object(socket, "create_connection", no_network), \
                _cwd(self.prog):
            got, out, err = run_cargo_rattle(
                "add", *argv, "--index", self.INDEX)
        self.assertEqual(got, code, out + err)
        return out, err, asked

    def record(self, name, vers, from_addr=None):
        record = {"t": "version", "vers": vers, "url": url_of(name, vers),
                  "sha256": sha_of(name, vers), "size": 100, "crates": [name],
                  "requires": {}, "license": "Apache-2.0"}
        if from_addr is not None:
            record["from"] = from_addr
        return record

    def owners(self):
        return {"t": "owners", "github": [{"id": 1000001, "login": "someone"}]}

    def test_a_name_is_found_through_search_json_and_the_record_is_verified(self):
        entries = [{"name": "http", "version": "0.1.0", "description": "", "yanked": False,
                    "from": ADDR}]
        records = {"http": [self.owners(), self.record("http", "0.1.0", from_addr=ADDR)]}
        out, _, asked = self.run_add(entries, records, ADDR)
        self.assertEqual(self.packages(), {"http": entry("http", "0.1.0", ADDR)})
        self.assertIn("added http 0.1.0", out)
        self.assertIn("https://index.example.org/search.json", asked)

    def test_a_lying_search_json_is_refused_when_the_record_has_another_from(self):
        """search.json says `from: A`, but the package record's `from` is B: refused, nothing
        written (search.json is not trusted)."""
        entries = [{"name": "http", "version": "0.1.0", "description": "", "yanked": False,
                    "from": ADDR}]
        records = {"http": [self.owners(),
                            self.record("http", "0.1.0", from_addr=OTHER_ADDR)]}
        _, err, _ = self.run_add(entries, records, ADDR, code=1)
        self.assertIn("add-unknown", err)
        self.assertFalse(self.manifest.exists())

    def test_a_lying_search_json_is_refused_when_the_record_has_no_from(self):
        entries = [{"name": "http", "version": "0.1.0", "description": "", "yanked": False,
                    "from": ADDR}]
        records = {"http": [self.owners(), self.record("http", "0.1.0")]}
        _, err, _ = self.run_add(entries, records, ADDR, code=1)
        self.assertIn("add-unknown", err)
        self.assertFalse(self.manifest.exists())

    def test_a_missing_search_json_is_refused_cleanly(self):
        _, err, _ = self.run_add(None, {}, ADDR, code=1)
        self.assertIn("search-missing", err)
        self.assertFalse(self.manifest.exists())

    def test_an_ambiguous_search_json_is_refused_and_lists_names(self):
        entries = [
            {"name": "zeta", "version": "0.1.0", "description": "", "yanked": False,
             "from": ADDR},
            {"name": "alpha", "version": "0.1.0", "description": "", "yanked": False,
             "from": ADDR},
        ]
        records = {"zeta": [self.owners(), self.record("zeta", "0.1.0", ADDR)],
                   "alpha": [self.owners(), self.record("alpha", "0.1.0", ADDR)]}
        _, err, _ = self.run_add(entries, records, ADDR, code=1)
        self.assertIn("add-ambiguous", err)
        self.assertIn("alpha", err)
        self.assertIn("zeta", err)
        self.assertLess(err.index("alpha"), err.index("zeta"))
        self.assertFalse(self.manifest.exists())

    def test_an_address_search_json_does_not_list_is_refused(self):
        entries = [{"name": "http", "version": "0.1.0", "description": "", "yanked": False,
                    "from": OTHER_ADDR}]
        records = {"http": [self.owners(), self.record("http", "0.1.0", OTHER_ADDR)]}
        _, err, _ = self.run_add(entries, records, ADDR, code=1)
        self.assertIn("add-unknown", err)
        self.assertFalse(self.manifest.exists())

    def test_an_invalid_from_in_search_json_is_dropped_by_listing_entry(self):
        """An entry in search.json with an invalid `from` is still listed by `search`,
        without carrying the invalid `from` field."""
        entries = [
            {"name": "bad", "version": "0.1.0", "description": "bad addr", "yanked": False,
             "from": "https://github.com/someone/bad"},
            {"name": "http", "version": "0.1.0", "description": "good addr", "yanked": False,
             "from": ADDR},
        ]
        fake, _ = self.fetch_for(entries, {})
        with mock.patch.object(cargo_rattle, "fetch", fake):
            listing = cargo_rattle.read_listing(cargo_rattle.IndexSource(self.INDEX))
        by_name = {item["name"]: item for item in listing}
        self.assertNotIn("from", by_name["bad"])
        self.assertEqual(by_name["http"]["from"], ADDR)


class AddAddressFormTests(unittest.TestCase):
    """The address itself: an argument with a `/` that is not a valid address is refused
    cleanly, as before this change."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.prog = self.dir / "prog"
        self.prog.mkdir()
        self.index = FakeIndex(self.dir / "index")
        write_index(self.index, "http", ["0.1.0"], from_addr=ADDR)
        self.manifest = self.prog / "Rattle.json"

    def run_add(self, text, code=1):
        with mock.patch.object(urllib.request, "urlopen", no_network), \
                mock.patch.object(urllib.request, "urlretrieve", no_network), \
                mock.patch.object(socket, "create_connection", no_network), \
                _cwd(self.prog):
            got, out, err = run_cargo_rattle(
                "add", text, "--index", str(self.index.folder))
        self.assertEqual(got, code, out + err)
        return out, err

    def test_an_uppercase_address_is_refused(self):
        _, err = self.run_add("GitHub.com/someone/http")
        self.assertIn("add takes", err)
        self.assertFalse(self.manifest.exists())

    def test_an_address_with_bad_characters_is_refused(self):
        for text in ("github.com/some one/http", "github.com/someone/http/",
                     "github.com/someone/../http", "github.com/x.git/y",
                     "github.com/someone/http@notaversion"):
            with self.subTest(text=text):
                _, err = self.run_add(text)
                self.assertIn("add takes", err)
                self.assertFalse(self.manifest.exists())


if __name__ == "__main__":
    unittest.main()