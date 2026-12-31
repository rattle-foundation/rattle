# Copyright 2026 Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle audit`: yanked versions and hash mismatches.

The index is a folder that each test fills (`FakeIndex`), with the records that the real
index has. No test opens a connection: the network functions fail the test if called.

Run: python3 -m unittest discover -s tests -p 'test_audit.py' -v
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


def sha_of(name, vers):
    return hashlib.sha256(("%s-%s example archive" % (name, vers)).encode()).hexdigest()


def url_of(name, vers):
    return "https://github.com/someone/%s/releases/download/v%s/%s-%s.zip" % (
        name, vers, name, vers)


def entry(name, vers):
    """The entry of `packages` that the index's record of NAME VERS gives."""
    return {"version": vers, "url": url_of(name, vers), "sha256": sha_of(name, vers)}


class FakeIndex:
    """A folder with package files, as the index repository has them."""

    def __init__(self, folder):
        self.folder = Path(folder)
        (self.folder / "packages").mkdir(parents=True, exist_ok=True)

    def add(self, name, versions, yanked=None):
        """`versions` is {version: sha256}, in the order they were published. `yanked`
        is a list of versions to yank (with optional reasons)."""
        lines = ['{"t":"owners","github":[{"id":1000001,"login":"someone"}]}']
        for vers, digest in versions.items():
            lines.append(json.dumps({
                "t": "version", "vers": vers, "url": url_of(name, vers), "sha256": digest,
                "size": 100, "crates": [name], "requires": {}, "license": "Apache-2.0"},
                separators=(",", ":")))
        if yanked:
            for item in yanked:
                if isinstance(item, tuple):
                    vers, reason = item
                else:
                    vers, reason = item, "broken"
                lines.append(json.dumps({"t": "yank", "vers": vers, "reason": reason},
                                        separators=(",", ":")))
        path = self.folder / "packages" / name[:2] / (name + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    def unyank(self, name, vers):
        """Remove the yank from a version."""
        path = self.folder / "packages" / name[:2] / (name + ".json")
        text = path.read_text(encoding="utf-8")
        # Split into lines, dropping the trailing empty line
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines = lines[:-1]
        # Find the last yank record for this version and insert unyank after it
        for i in range(len(lines) - 1, -1, -1):
            if lines[i]:
                record = json.loads(lines[i])
                if record.get("t") == "yank" and record.get("vers") == vers:
                    lines.insert(i + 1, json.dumps({"t": "unyank", "vers": vers},
                                                   separators=(",", ":")))
                    break
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


class AuditTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.prog = self.dir / "prog"
        self.prog.mkdir()
        self.index = FakeIndex(self.dir / "index")
        self.manifest = self.prog / "Rattle.json"

    def program(self, packages, **extra):
        self.manifest.write_text(json.dumps(dict(extra, packages=packages), indent=2) + "\n",
                                 encoding="utf-8")

    def run_audit(self, *argv, code=0, cwd=None):
        with mock.patch.object(urllib.request, "urlopen", no_network), \
                mock.patch.object(urllib.request, "urlretrieve", no_network), \
                mock.patch.object(socket, "create_connection", no_network), \
                _cwd(cwd or self.prog):
            got, out, err = run_cargo_rattle("audit", "--index", str(self.index.folder), *argv)
        self.assertEqual(got, code, out + err)
        return out, err

    def packages(self):
        return json.loads(self.manifest.read_text())["packages"]

    def test_clean_program(self):
        """A clean program with no yanked versions or mismatches exits 0."""
        self.index.add("http", {"0.1.0": sha_of("http", "0.1.0")})
        self.index.add("json", {"0.2.0": sha_of("json", "0.2.0")})
        self.program({
            "http": entry("http", "0.1.0"),
            "json": entry("json", "0.2.0"),
        })
        out, err = self.run_audit(code=0)
        self.assertIn("audit clean (2 packages checked)", out)

    def test_workspace_support(self):
        """A workspace with members is audited cleanly."""
        ws = self.dir / "ws"
        ws.mkdir()
        (ws / "Rattle.json").write_text(json.dumps({
            "workspace": {"members": ["crates/a", "crates/b"]},
        }, indent=2) + "\n", encoding="utf-8")
        member_a = ws / "crates" / "a"
        member_a.mkdir(parents=True)
        member_b = ws / "crates" / "b"
        member_b.mkdir(parents=True)

        self.index.add("alpha", {"1.0.0": sha_of("alpha", "1.0.0")})
        self.index.add("beta", {"2.0.0": sha_of("beta", "2.0.0")})

        (member_a / "Rattle.json").write_text(json.dumps({
            "name": "a",
            "packages": {"alpha": entry("alpha", "1.0.0")},
        }, indent=2) + "\n", encoding="utf-8")
        (member_b / "Rattle.json").write_text(json.dumps({
            "name": "b",
            "packages": {"beta": entry("beta", "2.0.0")},
        }, indent=2) + "\n", encoding="utf-8")

        out, err = self.run_audit(code=0, cwd=ws)
        self.assertIn("audit clean (2 packages checked)", out)

    def test_path_dependency_skipped(self):
        """A path dependency is skipped cleanly."""
        self.index.add("http", {"0.1.0": sha_of("http", "0.1.0")})
        local_dep = self.dir / "local_dep"
        local_dep.mkdir()
        (local_dep / "Rattle.json").write_text(json.dumps({
            "name": "local_dep",
            "packages": {},
        }, indent=2) + "\n", encoding="utf-8")
        self.program({
            "http": entry("http", "0.1.0"),
            "local_dep": {"path": "../local_dep", "version": "0.1.0"},
        })
        out, err = self.run_audit(code=0)
        self.assertIn("audit clean (1 package checked)", out)

    def test_yanked_package(self):
        """A yanked package prints version + yank reason and exits non-zero."""
        self.index.add("http", {"0.1.0": sha_of("http", "0.1.0")},
                       yanked=[("0.1.0", "broken contract")])
        self.program({"http": entry("http", "0.1.0")})
        out, err = self.run_audit(code=1)
        self.assertIn("YANKED: http 0.1.0", out)
        self.assertIn("broken contract", out)

    def test_a_yank_without_a_reason_names_none(self):
        self.index.add("http", {"0.1.0": sha_of("http", "0.1.0")}, yanked=[("0.1.0", "")])
        self.program({"http": entry("http", "0.1.0")})
        out, err = self.run_audit(code=1)
        self.assertIn("cargo rattle: YANKED: http 0.1.0\n", out)
        self.assertNotIn("reason", out)

    def test_unyanked_package(self):
        """An unyanked package is clean (exit 0)."""
        self.index.add("http", {"0.1.0": sha_of("http", "0.1.0")},
                       yanked=[("0.1.0", "broken")])
        self.index.unyank("http", "0.1.0")
        self.program({"http": entry("http", "0.1.0")})
        out, err = self.run_audit(code=0)
        self.assertIn("audit clean", out)

    def test_reyanked_package_uses_latest_reason(self):
        """Re-yanked package uses the latest yank reason."""
        lines = [
            '{"t":"owners","github":[{"id":1000001,"login":"someone"}]}',
            json.dumps({"t": "version", "vers": "0.1.0",
                        "url": url_of("http", "0.1.0"), "sha256": sha_of("http", "0.1.0"),
                        "size": 100, "crates": ["http"], "requires": {},
                        "license": "Apache-2.0"}, separators=(",", ":")),
            json.dumps({"t": "yank", "vers": "0.1.0", "reason": "first reason"},
                       separators=(",", ":")),
            json.dumps({"t": "unyank", "vers": "0.1.0"}, separators=(",", ":")),
            json.dumps({"t": "yank", "vers": "0.1.0", "reason": "second reason"},
                       separators=(",", ":")),
        ]
        path = self.index.folder / "packages" / "ht" / "http.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        self.program({"http": entry("http", "0.1.0")})
        out, err = self.run_audit(code=1)
        self.assertIn("YANKED: http 0.1.0", out)
        self.assertIn("second reason", out)
        self.assertNotIn("first reason", out)

    def test_hash_mismatch(self):
        """Hash mismatch between Rattle.json and index prints both hashes and exits non-zero."""
        self.index.add("http", {"0.1.0": "a" * 64})
        self.program({"http": {
            "version": "0.1.0",
            "url": url_of("http", "0.1.0"),
            "sha256": "b" * 64,
        }})
        out, err = self.run_audit(code=1)
        self.assertIn("HASH MISMATCH: http 0.1.0", out)
        self.assertIn("b" * 64, out)
        self.assertIn("a" * 64, out)

    def test_package_not_in_index(self):
        """Package not in index is handled cleanly (skipped, no crash)."""
        self.index.add("http", {"0.1.0": sha_of("http", "0.1.0")})
        self.program({"http": entry("http", "0.1.0")})
        # "json" is in the program but not in the index
        packages = self.packages()
        packages["json"] = entry("json", "0.2.0")
        self.manifest.write_text(json.dumps({"packages": packages}, indent=2) + "\n",
                                 encoding="utf-8")
        out, err = self.run_audit(code=0)
        self.assertIn("note: json 0.2.0 is not in the index (skipped)", out)
        self.assertIn("audit clean (1 package checked, 1 skipped)", out)

    def test_version_not_in_index(self):
        """Version not in index is handled cleanly (skipped, no crash)."""
        self.index.add("http", {"0.1.0": sha_of("http", "0.1.0")})
        self.program({"http": {
            "version": "0.2.0",  # not in the index
            "url": url_of("http", "0.2.0"),
            "sha256": sha_of("http", "0.2.0"),
        }})
        out, err = self.run_audit(code=0)
        self.assertIn("note: http 0.2.0 is not in the index (skipped)", out)
        self.assertIn("nothing checked (0 checked, 1 skipped)", out)

    def test_control_chars_in_yank_reason(self):
        """Untrusted control characters / ANSI escapes in yank reason are neutralized."""
        self.index.add("http", {"0.1.0": sha_of("http", "0.1.0")},
                       yanked=[("0.1.0", "broken\x07\x1b[31mcolor")])
        self.program({"http": entry("http", "0.1.0")})
        out, err = self.run_audit(code=1)
        self.assertIn("YANKED: http 0.1.0", out)
        # The output should not have raw control chars; q() encodes them as escapes
        self.assertNotIn("\x07", out)
        self.assertNotIn("\x1b", out)
        # The q() function produces JSON-escaped text, so check the visible parts
        self.assertIn("broken", out)
        self.assertIn("color", out)

    def test_multiple_findings(self):
        """Multiple yanked and mismatched packages are all reported."""
        self.index.add("http", {"0.1.0": sha_of("http", "0.1.0")},
                       yanked=[("0.1.0", "broken")])
        self.index.add("json", {"0.2.0": "c" * 64})
        self.program({
            "http": entry("http", "0.1.0"),
            "json": {
                "version": "0.2.0",
                "url": url_of("json", "0.2.0"),
                "sha256": "d" * 64,  # different from index
            },
        })
        out, err = self.run_audit(code=1)
        self.assertIn("YANKED: http 0.1.0", out)
        self.assertIn("HASH MISMATCH: json 0.2.0", out)

    def test_unyank_clears_stale_reason_before_reasonless_reyank(self):
        """Unyanking clears the previous reason so a later yank without a reason does not reuse it."""
        lines = [
            '{"t":"owners","github":[{"id":1000001,"login":"someone"}]}',
            json.dumps({"t": "version", "vers": "0.1.0",
                        "url": url_of("http", "0.1.0"), "sha256": sha_of("http", "0.1.0"),
                        "size": 100, "crates": ["http"], "requires": {},
                        "license": "Apache-2.0"}, separators=(",", ":")),
            json.dumps({"t": "yank", "vers": "0.1.0", "reason": "stale reason"},
                       separators=(",", ":")),
            json.dumps({"t": "unyank", "vers": "0.1.0"}, separators=(",", ":")),
            json.dumps({"t": "yank", "vers": "0.1.0"}, separators=(",", ":")),
        ]
        path = self.index.folder / "packages" / "ht" / "http.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        self.program({"http": entry("http", "0.1.0")})
        out, _ = self.run_audit(code=1)
        self.assertIn("YANKED: http 0.1.0", out)
        self.assertNotIn("stale reason", out)

    def test_invalid_package_name_skipped_safely(self):
        """A package name that is not a valid index name is skipped cleanly without path traversal."""
        self.program({"../evil": entry("http", "0.1.0")})
        out, _ = self.run_audit(code=0)
        self.assertIn("not in the index (skipped)", out)
        self.assertIn("nothing checked (0 checked, 1 skipped)", out)

    def test_missing_sha256_in_manifest_is_a_finding(self):
        """A manifest entry missing `sha256` fails audit with exit 1 instead of passing as clean."""
        self.index.add("http", {"0.1.0": sha_of("http", "0.1.0")})
        self.program({"http": {"version": "0.1.0", "url": url_of("http", "0.1.0")}})
        out, _ = self.run_audit(code=1)
        self.assertIn("INVALID ENTRY: http 0.1.0", out)
        self.assertIn("sha256", out)

    def test_non_string_sha256_in_manifest_is_a_finding(self):
        """A manifest entry with a non-string or malformed `sha256` fails audit with exit 1."""
        self.index.add("http", {"0.1.0": sha_of("http", "0.1.0")})
        for bad in (12345, "not-a-sha"):
            with self.subTest(bad=bad):
                self.program({"http": {"version": "0.1.0", "url": url_of("http", "0.1.0"), "sha256": bad}})
                out, _ = self.run_audit(code=1)
                self.assertIn("INVALID ENTRY: http 0.1.0", out)
                self.assertIn("sha256", out)

    def test_missing_or_malformed_version_in_manifest_is_a_finding(self):
        """A manifest entry missing or having a malformed `version` fails audit with exit 1."""
        self.index.add("http", {"0.1.0": sha_of("http", "0.1.0")})
        for ent in ({"url": url_of("http", "0.1.0"), "sha256": sha_of("http", "0.1.0")},
                    {"version": "not-a-vers", "url": url_of("http", "0.1.0"), "sha256": sha_of("http", "0.1.0")}):
            with self.subTest(ent=ent):
                self.program({"http": ent})
                out, _ = self.run_audit(code=1)
                self.assertIn("INVALID ENTRY: http", out)
                self.assertIn("version", out)

    def test_missing_or_malformed_sha256_in_index_is_refused(self):
        """An index record without a valid 64-hex `sha256` is refused as `index-invalid`, not blamed on the manifest."""
        for bad_record in (
            {"t": "version", "vers": "0.1.0", "url": url_of("http", "0.1.0"),
             "size": 100, "crates": ["http"], "requires": {}, "license": "Apache-2.0"},
            {"t": "version", "vers": "0.1.0", "url": url_of("http", "0.1.0"), "sha256": "xyz",
             "size": 100, "crates": ["http"], "requires": {}, "license": "Apache-2.0"},
        ):
            with self.subTest(sha=bad_record.get("sha256")):
                lines = ['{"t":"owners","github":[{"id":1000001,"login":"someone"}]}',
                         json.dumps(bad_record, separators=(",", ":"))]
                path = self.index.folder / "packages" / "ht" / "http.json"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
                self.program({"http": entry("http", "0.1.0")})
                _, err = self.run_audit(code=1)
                self.assertIn("index-invalid", err)

    def test_empty_packages_prints_nothing_to_check(self):
        self.program({})
        out, _ = self.run_audit(code=0)
        self.assertIn("nothing to check", out)

    def test_non_index_local_folder_is_refused(self):
        """Pointing --index at a folder with no packages/ directory is refused as index-absent."""
        empty_idx = self.dir / "not_an_index"
        empty_idx.mkdir()
        self.program({"http": entry("http", "0.1.0")})
        with mock.patch.object(urllib.request, "urlopen", no_network), \
                mock.patch.object(urllib.request, "urlretrieve", no_network), \
                mock.patch.object(socket, "create_connection", no_network), \
                _cwd(self.prog):
            got, out, err = run_cargo_rattle("audit", "--index", str(empty_idx))
        self.assertEqual(got, 1, out + err)
        self.assertIn("index-absent", err)

    def test_url_drift_with_matching_sha256_notes_and_stays_clean(self):
        """Matching sha256 with a different url prints a helpful note and still exits 0."""
        self.index.add("http", {"0.1.0": sha_of("http", "0.1.0")})
        self.program({"http": {
            "version": "0.1.0",
            "url": "https://mirror.example.org/http-0.1.0.zip",
            "sha256": sha_of("http", "0.1.0"),
        }})
        out, _ = self.run_audit(code=0)
        self.assertIn("different url than the index", out)
        self.assertIn("mirror.example.org", out)
        self.assertIn("audit clean (1 package checked)", out)

    def test_direct_reasonless_reyank_clears_previous_reason(self):
        """A yank record without a string `reason` clears an earlier yank reason."""
        lines = [
            '{"t":"owners","github":[{"id":1000001,"login":"someone"}]}',
            json.dumps({"t": "version", "vers": "0.1.0",
                        "url": url_of("http", "0.1.0"), "sha256": sha_of("http", "0.1.0"),
                        "size": 100, "crates": ["http"], "requires": {},
                        "license": "Apache-2.0"}, separators=(",", ":")),
            json.dumps({"t": "yank", "vers": "0.1.0", "reason": "old reason"},
                       separators=(",", ":")),
            json.dumps({"t": "yank", "vers": "0.1.0"}, separators=(",", ":")),
        ]
        path = self.index.folder / "packages" / "ht" / "http.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        self.program({"http": entry("http", "0.1.0")})
        out, _ = self.run_audit(code=1)
        self.assertIn("YANKED: http 0.1.0", out)
        self.assertNotIn("old reason", out)

    def test_missing_manifest_exits_nonzero(self):
        empty = self.dir / "empty"
        empty.mkdir()
        _, err = self.run_audit(code=1, cwd=empty)
        self.assertIn("Rattle.json", err)


if __name__ == "__main__":
    unittest.main()
