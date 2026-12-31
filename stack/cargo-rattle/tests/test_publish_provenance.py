# Copyright 2026 Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests for RFC 0000 provenance fields in the publish flow: --from, --commit,
--folder, --repository-id.

Run: python3 -B -m unittest discover -s tests -p 'test_publish_provenance.py'
"""

import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

import test_cargo_rattle as base
from test_cargo_rattle import _cwd, make_package, run_cargo_rattle

cargo_rattle = base.cargo_rattle

# Load the reference crate_index.py for byte-for-byte comparison
crate_index_path = Path(__file__).resolve().parents[3] / ".github" / "scripts" / "crate_index.py"
spec = importlib.util.spec_from_file_location("crate_index", crate_index_path)
crate_index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(crate_index)

ME = "1000002=me"
SOMEONE = "1000001=someone"
FIXTURES = TESTS_DIR / "fixtures"


def url_of(name, vers):
    return "https://github.com/someone/%s/releases/download/v%s/%s-%s.zip" % (name, vers, name, vers)


def write_file(index, name, lines):
    target = index / "packages" / name[:2]
    target.mkdir(parents=True, exist_ok=True)
    (target / (name + ".json")).write_text("\n".join(lines) + "\n", encoding="utf-8")


def version_line(name, vers, from_addr=None, requires=None, sha=None, repository_id=None, commit=None, folder=None):
    record = {"t": "version", "vers": vers}
    if from_addr is not None:
        record["from"] = from_addr
    if commit is not None:
        record["commit"] = commit
    if folder is not None:
        record["folder"] = folder
    if repository_id is not None:
        record["repository_id"] = repository_id
    record["url"] = url_of(name, vers)
    record["sha256"] = sha or ("a" * 64)
    record["size"] = 1000
    record["crates"] = [name]
    record["requires"] = requires or {}
    record["license"] = "Apache-2.0"
    return json.dumps(record, separators=(",", ":"))


def owners_line():
    return json.dumps({"t": "owners", "github": [{"id": 1000001, "login": "someone"}]})

def owners_line_with_me():
    return json.dumps({"t": "owners", "github": [
        {"id": 1000001, "login": "someone"},
        {"id": 1000002, "login": "me"}
    ]})


class TestCommitValidation(unittest.TestCase):
    """Test the commit field: 40 or 64 lowercase hex, requires from."""

    def test_valid_40_char_hex(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/someone/http", "commit": "a" * 40,
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        cargo_rattle.check_version_record(record, "http")  # should not raise

    def test_valid_64_char_hex(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/someone/http", "commit": "a" * 64,
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        cargo_rattle.check_version_record(record, "http")  # should not raise

    def test_bad_length(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/someone/http", "commit": "abc",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "commit-form")

    def test_uppercase_hex(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/someone/http", "commit": "A" * 40,
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "commit-form")

    def test_non_hex(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/someone/http", "commit": "z" * 40,
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "commit-form")

    def test_commit_without_from(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "commit": "a" * 40,
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "commit-form")


class TestFolderValidation(unittest.TestCase):
    """Test the folder field: 1-200 chars, safe path, must be suffix of from."""

    def test_valid_single_folder(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo/sub",
            "commit": "a" * 40, "folder": "sub",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        cargo_rattle.check_version_record(record, "http")  # should not raise

    def test_valid_nested_folder(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo/a/b/c",
            "commit": "a" * 40, "folder": "a/b/c",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        cargo_rattle.check_version_record(record, "http")  # should not raise

    def test_case_insensitive_match(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo/sub/dir",
            "commit": "a" * 40, "folder": "Sub/Dir",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        cargo_rattle.check_version_record(record, "http")  # should not raise

    def test_leading_slash(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo/sub",
            "commit": "a" * 40, "folder": "/sub",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "folder-form")

    def test_trailing_slash(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo/sub",
            "commit": "a" * 40, "folder": "sub/",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "folder-form")

    def test_backslash(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo/sub",
            "commit": "a" * 40, "folder": "sub\\dir",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "folder-form")

    def test_empty_segment(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo/a/b",
            "commit": "a" * 40, "folder": "a//b",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "folder-form")

    def test_dot_segment(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo/x",
            "commit": "a" * 40, "folder": ".",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "folder-form")

    def test_dotdot_segment(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo/x",
            "commit": "a" * 40, "folder": "..",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "folder-form")

    def test_too_long(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo/x",
            "commit": "a" * 40, "folder": "x" * 201,
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "folder-form")

    def test_invalid_char_space(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo/x",
            "commit": "a" * 40, "folder": "a b",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "folder-form")

    def test_invalid_char_percent(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo/x",
            "commit": "a" * 40, "folder": "a%b",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "folder-form")

    def test_folder_without_from(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "folder": "sub",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "folder-form")

    def test_folder_without_commit(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo/sub", "folder": "sub",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "folder-form")

    def test_folder_not_suffix(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo/other",
            "commit": "a" * 40, "folder": "sub",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "folder-form")

    def test_github_min_slashes_3(self):
        # github.com: folder="pkg" swallows the repo, only 2 slashes remain, needs 3
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/pkg",
            "commit": "a" * 40, "folder": "pkg",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "folder-form")

    def test_non_github_min_slashes_2(self):
        # codeberg.org: folder="sub" is fine, only host and repo remain (2 slashes)
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "codeberg.org/repo/sub",
            "commit": "a" * 40, "folder": "sub",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        cargo_rattle.check_version_record(record, "http")  # should not raise


class TestRepositoryIdValidation(unittest.TestCase):
    """Test the repository_id field: 1..MOST_ID, not bool, requires from."""

    def test_valid_one(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo", "repository_id": 1,
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        cargo_rattle.check_version_record(record, "http")  # should not raise

    def test_valid_most_id(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo", "repository_id": cargo_rattle.MOST_ID,
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        cargo_rattle.check_version_record(record, "http")  # should not raise

    def test_zero(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo", "repository_id": 0,
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "repository-id-form")

    def test_negative(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo", "repository_id": -1,
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "repository-id-form")

    def test_most_id_plus_one(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo", "repository_id": cargo_rattle.MOST_ID + 1,
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "repository-id-form")

    def test_bool_true(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo", "repository_id": True,
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "repository-id-form")

    def test_string(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "from": "github.com/owner/repo", "repository_id": "123",
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "repository-id-form")

    def test_without_from(self):
        record = {
            "t": "version", "vers": "1.0.0", "crates": ["http"], "requires": {},
            "repository_id": 1,
            "url": "https://example.com/a.zip", "sha256": "b" * 64, "size": 1000,
            "license": "MIT"
        }
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.check_version_record(record, "http")
        self.assertEqual(ctx.exception.code, "repository-id-form")


class TestBuildVersionKeyOrder(unittest.TestCase):
    """Test that build_version produces keys in the exact RFC 0000 order."""

    def test_exact_key_order_all_fields(self):
        manifest = {
            "name": "http", "version": "1.0.0",
            "requires": {}, "crates": {"http": "1.0.0"}
        }
        record = cargo_rattle.build_version(
            manifest,
            url="https://example.com/a.zip",
            sha256="b" * 64,
            size=1000,
            license="MIT",
            from_address="github.com/someone/http/sub",
            commit="a" * 40,
            folder="sub",
            repository_id=123
        )
        keys = list(record.keys())
        expected = [
            "t", "vers", "from", "commit", "folder", "repository_id",
            "url", "sha256", "size", "crates", "requires", "license"
        ]
        self.assertEqual(keys, expected)

    def test_minimal_key_order(self):
        manifest = {
            "name": "http", "version": "1.0.0",
            "requires": {}, "crates": {"http": "1.0.0"}
        }
        record = cargo_rattle.build_version(
            manifest,
            url="https://example.com/a.zip",
            sha256="b" * 64,
            size=1000,
            license="MIT"
        )
        keys = list(record.keys())
        expected = ["t", "vers", "url", "sha256", "size", "crates", "requires", "license"]
        self.assertEqual(keys, expected)

    def test_matches_crate_index_build_version(self):
        """cargo_rattle.build_version produces the exact same bytes and key order as crate_index.build_version."""
        manifest = {
            "name": "http", "version": "1.0.0",
            "rattle": "c" * 40,
            "requires": {}, "crates": {"http": {"path": "."}},
        }
        kwargs = {
            "url": "https://example.com/a.zip",
            "sha256": "b" * 64,
            "size": 1000,
            "license": "MIT",
            "description": "HTTP helpers",
            "repository": "https://github.com/someone/http",
            "from_address": "github.com/someone/http/sub",
            "commit": "a" * 40,
            "folder": "sub",
            "repository_id": 123,
        }
        rattle_record = cargo_rattle.build_version(manifest, **kwargs)
        rattle_line = (json.dumps(rattle_record, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
        index_line = crate_index.build_version(manifest, **kwargs)
        self.assertEqual(rattle_line, index_line)
        self.assertEqual(list(rattle_record), list(json.loads(index_line.decode("utf-8"))))


class TestPackageFileRepositoryId(unittest.TestCase):
    """Test that PackageFile tracks repository_id and resets on moved."""

    def test_tracks_repository_id(self):
        lines = [
            owners_line(),
            version_line("http", "1.0.0", from_addr="github.com/someone/http", repository_id=1),
        ]
        package = cargo_rattle.PackageFile("\n".join(lines).encode() + b"\n", "http")
        self.assertEqual(package.repository_id, 1)

    def test_ignores_bool_and_out_of_range_repository_id(self):
        for bad in (True, 0, -1, cargo_rattle.MOST_ID + 1):
            rec = json.loads(version_line("http", "1.0.0", from_addr="github.com/someone/http"))
            rec["repository_id"] = bad
            lines = [owners_line(), json.dumps(rec, separators=(",", ":"))]
            package = cargo_rattle.PackageFile("\n".join(lines).encode() + b"\n", "http")
            self.assertIsNone(package.repository_id)

    def test_resets_on_moved(self):
        lines = [
            owners_line(),
            version_line("http", "1.0.0", from_addr="github.com/someone/http", repository_id=1),
            json.dumps({"t": "moved", "from": "github.com/someone/http", "to": "github.com/other/http"}),
        ]
        package = cargo_rattle.PackageFile("\n".join(lines).encode() + b"\n", "http")
        self.assertIsNone(package.repository_id)


class TestPlanPublishProvenance(unittest.TestCase):
    """Test plan_publish provenance validation and notes using an isolated copy of the index."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.index_folder = Path(self.tmp.name) / "index"
        shutil.copytree(FIXTURES / "index", self.index_folder)
        self.archive = {"sha256": "b" * 64, "size": 1000}
        self.manifest = {"name": "net", "version": "0.1.0", "requires": {}, "crates": {"net": {"path": "."}}}
        self.url = "https://github.com/someone/net/releases/download/v0.1.0/net-0.1.0.zip"

    def tearDown(self):
        self.tmp.cleanup()

    def test_first_version_with_all_provenance(self):
        plan = cargo_rattle.plan_publish(
            cargo_rattle.IndexSource(str(self.index_folder)),
            self.archive,
            self.manifest,
            url=self.url,
            license="MIT",
            description=None,
            repository=None,
            who=cargo_rattle.identity(ME),
            from_address="github.com/someone/net/sub",
            commit="a" * 40,
            folder="sub",
            repository_id=42,
        )
        # First publish adds owners line (lines[0]) and version line (lines[1]).
        record = json.loads(plan.lines[-1])
        self.assertEqual(record["from"], "github.com/someone/net/sub")
        self.assertEqual(record["commit"], "a" * 40)
        self.assertEqual(record["folder"], "sub")
        self.assertEqual(record["repository_id"], 42)

    def test_second_version_matching_from_and_repository_id(self):
        write_file(self.index_folder, "net", [
            owners_line_with_me(),
            version_line("net", "0.1.0", from_addr="github.com/someone/net/sub",
                         commit="a" * 40, folder="sub", repository_id=42),
        ])
        manifest = {"name": "net", "version": "0.2.0", "requires": {}, "crates": {"net": {"path": "."}}}
        plan = cargo_rattle.plan_publish(
            cargo_rattle.IndexSource(str(self.index_folder)),
            self.archive,
            manifest,
            url=url_of("net", "0.2.0"),
            license="MIT",
            description=None,
            repository=None,
            who=cargo_rattle.identity(ME),
            from_address="github.com/someone/net/sub",
            commit="d" * 40,
            folder="sub",
            repository_id=42,
        )
        record = json.loads(plan.lines[0])
        self.assertEqual(record["from"], "github.com/someone/net/sub")
        self.assertEqual(record["repository_id"], 42)
        self.assertFalse(any("repository_id" in note and "hold" in note for note in plan.notes))

    def test_second_version_omitting_from(self):
        write_file(self.index_folder, "net", [
            owners_line_with_me(),
            version_line("net", "0.1.0", from_addr="github.com/someone/net/sub"),
        ])
        manifest = {"name": "net", "version": "0.2.0", "requires": {}, "crates": {"net": {"path": "."}}}
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.plan_publish(
                cargo_rattle.IndexSource(str(self.index_folder)),
                self.archive,
                manifest,
                url=url_of("net", "0.2.0"),
                license="MIT",
                description=None,
                repository=None,
                who=cargo_rattle.identity(ME),
                from_address=None,
                commit=None,
                folder=None,
                repository_id=None,
            )
        self.assertEqual(ctx.exception.code, "from-mismatch")
        self.assertIn("publish again with --from", ctx.exception.detail)
        self.assertIn("github.com/someone/net/sub", ctx.exception.detail)

    def test_second_version_changing_from(self):
        write_file(self.index_folder, "net", [
            owners_line_with_me(),
            version_line("net", "0.1.0", from_addr="github.com/someone/net/sub"),
        ])
        manifest = {"name": "net", "version": "0.2.0", "requires": {}, "crates": {"net": {"path": "."}}}
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.plan_publish(
                cargo_rattle.IndexSource(str(self.index_folder)),
                self.archive,
                manifest,
                url=url_of("net", "0.2.0"),
                license="MIT",
                description=None,
                repository=None,
                who=cargo_rattle.identity(ME),
                from_address="github.com/other/net",
                commit=None,
                folder=None,
                repository_id=None,
            )
        self.assertEqual(ctx.exception.code, "from-mismatch")
        self.assertIn("moved", ctx.exception.detail)

    def test_second_version_omitting_repository_id(self):
        write_file(self.index_folder, "net", [
            owners_line_with_me(),
            version_line("net", "0.1.0", from_addr="github.com/someone/net/sub",
                         commit="a" * 40, folder="sub", repository_id=42),
        ])
        manifest = {"name": "net", "version": "0.2.0", "requires": {}, "crates": {"net": {"path": "."}}}
        plan = cargo_rattle.plan_publish(
            cargo_rattle.IndexSource(str(self.index_folder)),
            self.archive,
            manifest,
            url=url_of("net", "0.2.0"),
            license="MIT",
            description=None,
            repository=None,
            who=cargo_rattle.identity(ME),
            from_address="github.com/someone/net/sub",
            commit="d" * 40,
            folder="sub",
            repository_id=None,
        )
        self.assertTrue(any("repository_id" in note and "hold" in note for note in plan.notes))

    def test_second_version_changing_repository_id(self):
        write_file(self.index_folder, "net", [
            owners_line_with_me(),
            version_line("net", "0.1.0", from_addr="github.com/someone/net/sub",
                         commit="a" * 40, folder="sub", repository_id=42),
        ])
        manifest = {"name": "net", "version": "0.2.0", "requires": {}, "crates": {"net": {"path": "."}}}
        plan = cargo_rattle.plan_publish(
            cargo_rattle.IndexSource(str(self.index_folder)),
            self.archive,
            manifest,
            url=url_of("net", "0.2.0"),
            license="MIT",
            description=None,
            repository=None,
            who=cargo_rattle.identity(ME),
            from_address="github.com/someone/net/sub",
            commit="d" * 40,
            folder="sub",
            repository_id=99,
        )
        self.assertTrue(any("repository_id" in note and "hold" in note for note in plan.notes))

    def test_after_moved_no_hold_note(self):
        write_file(self.index_folder, "net", [
            owners_line_with_me(),
            version_line("net", "0.1.0", from_addr="github.com/someone/net/sub",
                         commit="a" * 40, folder="sub", repository_id=42),
            json.dumps({"t": "moved", "from": "github.com/someone/net/sub", "to": "github.com/other/net/sub"}),
        ])
        manifest = {"name": "net", "version": "0.2.0", "requires": {}, "crates": {"net": {"path": "."}}}
        plan = cargo_rattle.plan_publish(
            cargo_rattle.IndexSource(str(self.index_folder)),
            self.archive,
            manifest,
            url=url_of("net", "0.2.0"),
            license="MIT",
            description=None,
            repository=None,
            who=cargo_rattle.identity(ME),
            from_address="github.com/other/net/sub",
            commit="d" * 40,
            folder="sub",
            repository_id=99,
        )
        self.assertFalse(any("repository_id" in note and "hold" in note for note in plan.notes))


class TestPublishCLI(unittest.TestCase):
    """End-to-end test of the CLI publish provenance flags."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.index_folder = self.root / "index"
        shutil.copytree(FIXTURES / "index", self.index_folder)
        self.pkg_folder = self.root / "pkg"
        make_package(self.pkg_folder, name="pkg", version="0.1.0")

    def tearDown(self):
        self.tmp.cleanup()

    def test_publish_with_all_flags(self):
        with _cwd(self.root):
            code, out, err = run_cargo_rattle(
                "publish",
                str(self.pkg_folder),
                "--index", str(self.index_folder),
                "--url", "https://github.com/someone/repo/releases/download/v0.1.0/pkg-0.1.0.zip",
                "--license", "MIT",
                "--from", "github.com/someone/repo/sub",
                "--commit", "a" * 40,
                "--folder", "sub",
                "--repository-id", "42",
                "--owner", ME,
            )
            self.assertEqual(code, 0, err)
            self.assertIn('"from":"github.com/someone/repo/sub"', out)
            self.assertIn('"commit":"' + ("a" * 40) + '"', out)
            self.assertIn('"folder":"sub"', out)
            self.assertIn('"repository_id":42', out)

    def test_invalid_repository_id(self):
        for bad in ("not-a-number", "0", "-1", "+5", str(cargo_rattle.MOST_ID + 1), "9" * 5000):
            with _cwd(self.root):
                code, out, err = run_cargo_rattle(
                    "publish",
                    str(self.pkg_folder),
                    "--index", str(self.index_folder),
                    "--url", "https://github.com/someone/repo/releases/download/v0.1.0/pkg-0.1.0.zip",
                    "--license", "MIT",
                    "--from", "github.com/someone/repo",
                    "--repository-id", bad,
                    "--owner", ME,
                )
                self.assertNotEqual(code, 0, bad)
                self.assertIn("repository-id", err)


if __name__ == "__main__":
    unittest.main()
