# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle owners`: the entry point to manage package owners.

Each rule of the index that the owners change could break has a test that a package
which breaks it is refused with its code and words, and a good change gives the exact
line. The index is a copy of tests/fixtures/index (see NOTE.txt there). No test opens
a network connection and none calls the real `gh`: `fetch` and `run_gh` are replaced
by fakes that record what they were asked.

Run: python3 -m unittest test_owners -v
"""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import test_cargo_rattle as base
from test_cargo_rattle import _cwd, run_cargo_rattle
from test_publish import FakeGh

cargo_rattle = base.cargo_rattle
FIXTURES = Path(__file__).resolve().parent / "fixtures"
REPO = Path(__file__).resolve().parents[3]
SOMEONE = "1000001=someone"  # the owner of http in the fixture index
ME = "1000002=me"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.index = self.root / "index"
        shutil.copytree(FIXTURES / "index", self.index)
        self.gh = FakeGh()
        self.fetched = []
        self._run_gh, self._fetch = cargo_rattle.run_gh, cargo_rattle.fetch
        cargo_rattle.run_gh = self.gh
        cargo_rattle.fetch = self.fake_fetch
        self.addCleanup(self.restore)
        self.addCleanup(self.tmp.cleanup)

    def restore(self):
        cargo_rattle.run_gh, cargo_rattle.fetch = self._run_gh, self._fetch

    def fake_fetch(self, url, most, missing_ok=False):
        self.fetched.append(url)
        return None

    def snapshot(self, folder):
        return {str(p.relative_to(folder)): p.read_bytes()
                for p in sorted(Path(folder).rglob("*")) if p.is_file()}

    def owners(self, name="http", *argv, owner=SOMEONE, index=None, registry=None):
        """Run `cargo rattle owners` with the given arguments."""
        args = ["owners", name, "--index", str(index or self.index)]
        if owner:
            args += ["--owner", owner]
        if registry:
            args += ["--registry", registry]
        args += list(argv)
        with _cwd(self.root):
            return run_cargo_rattle(*args)

    def refused(self, result, code, *words):
        status, out, err = result
        self.assertEqual(status, 1, out + err)
        self.assertIn("refused (%s)" % code, err)
        for word in words:
            self.assertIn(word, err)
        return err

    def validate(self, plan_path, new_bytes, author, login, new_name=False):
        """Validate the index change with crate_index.py."""
        new = self.root / "new-index"
        shutil.copytree(self.index, new, dirs_exist_ok=True)
        target = new / plan_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(new_bytes)
        command = [sys.executable, "-B", str(REPO / ".github/scripts/crate_index.py"), "check",
                   str(self.index), str(new), "--author", str(author), "--author-login", login]
        if new_name:
            command += ["--recent-new-names", "0"]
        done = subprocess.run(command, capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr

    def entry(self, out):
        """Extract the JSON record(s) from the output."""
        return "".join(l + "\n" for l in out.splitlines() if l.startswith("{")).encode()


class OwnersList(Case):
    """List mode: owners NAME with no --add or --remove."""

    def test_a_local_folder_index_shows_current_owners(self):
        status, out, err = self.owners("http")
        self.assertEqual(status, 0, err)
        self.assertIn("cargo rattle: owners of http", out)
        self.assertIn("1000001  someone", out)

    def test_a_remote_index_shows_current_owners(self):
        pkg_bytes = (self.index / "packages" / "ht" / "http.json").read_bytes()
        cargo_rattle.fetch = lambda url, most, missing_ok=False: pkg_bytes if url.endswith("/packages/ht/http.json") else None
        status, out, err = self.owners("http", index="https://index.example.org/index/", owner=None)
        self.assertEqual(status, 0, err)
        self.assertIn("cargo rattle: owners of http", out)
        self.assertIn("1000001  someone", out)

    def test_unknown_package_is_refused(self):
        err = self.refused(self.owners("nothere"), "owners-unknown", "no package")
        self.assertIn("nothere", err)

    def test_bad_name_is_refused(self):
        self.refused(self.owners("A"), "name-form", "package name")

    def test_submit_without_add_or_remove_is_refused(self):
        status, out, err = self.owners("http", "--submit")
        self.assertEqual(status, 1)
        self.assertIn("--submit needs --add or --remove", err)


class OwnersAdd(Case):
    """Add owner: --add ID=LOGIN."""

    def test_add_one_owner_emits_approval_note(self):
        status, out, err = self.owners("http", "--add", "1000003=alice", owner=SOMEONE)
        self.assertEqual(status, 0, out + err)
        self.assertIn("cargo rattle: owners http", out)
        self.assertIn("must approve the pull request", out)
        self.assertIn("alice", out)
        lines = [l for l in out.splitlines() if l.startswith("{")]
        self.assertTrue(len(lines) >= 1)
        # The record should include the existing owners plus alice.
        self.assertIn('"id":1000003', lines[0])
        self.assertIn('"login":"alice"', lines[0])

    def test_add_multiple_owners(self):
        status, out, err = self.owners("http", "--add", "1000003=alice", "--add", "1000004=bob",
                                        owner=SOMEONE)
        self.assertEqual(status, 0, out + err)
        self.assertIn("alice", out)
        self.assertIn("bob", out)
        self.assertIn("1000003", out)
        self.assertIn("1000004", out)

    def test_add_to_a_new_owner_emits_approval_note(self):
        status, out, err = self.owners("ascii", "--add", "1000003=alice", owner=SOMEONE)
        self.assertEqual(status, 0, out + err)
        self.assertIn('"alice"', out)
        self.assertIn("must approve", out)

    def test_add_and_remove_the_same_id_is_refused(self):
        self.refused(self.owners("http", "--add", "1000003=alice", "--remove", "1000003",
                                owner=SOMEONE), "owners-form", "both added and removed")

    def test_add_duplicate_id_is_refused(self):
        self.refused(self.owners("http", "--add", "1000003=bob", "--add", "1000003=alice",
                                owner=SOMEONE), "owners-form", "already")

    def test_add_duplicate_case_insensitive_login_among_new_owners_is_refused(self):
        self.refused(self.owners("http", "--add", "1000003=Alice", "--add", "1000004=alice",
                                owner=SOMEONE), "owners-form", "already")

    def test_add_case_insensitive_duplicate_login_is_refused(self):
        self.refused(self.owners("http", "--add", "1000003=Someone", "--add", "1000004=OTHER",
                                owner=SOMEONE), "owners-form")

    def test_add_with_bad_spec_is_refused(self):
        self.refused(self.owners("http", "--add", "notanid=login", owner=SOMEONE),
                     "owners-form", "ID=LOGIN")
        self.refused(self.owners("http", "--add", "1000003=", owner=SOMEONE),
                     "owners-form")


class OwnersRemove(Case):
    """Remove owner: --remove ID."""

    def setUp(self):
        super().setUp()
        # Add a second owner to http so that remove tests can work.
        http_path = self.index / "packages" / "ht" / "http.json"
        lines = http_path.read_text(encoding="utf-8").split("\n")
        owners_line = lines[0]
        # Add me as a second owner.
        owners_line = owners_line.replace(
            '{"t":"owners","github":[{"id":1000001,"login":"someone"}]}',
            '{"t":"owners","github":[{"id":1000001,"login":"someone"},{"id":1000002,"login":"me"}]}')
        lines[0] = owners_line
        http_path.write_text("\n".join(lines), encoding="utf-8", newline="")

    def test_remove_self_has_no_maintainer_note(self):
        # someone (1000001) removes themselves; me is still an owner.
        status, out, err = self.owners("http", "--remove", "1000001", owner=SOMEONE)
        self.assertEqual(status, 0, out + err)
        self.assertIn("cargo rattle: owners http", out)
        # No maintainer-hold note since the author is removing themselves.
        self.assertNotIn("only the author may remove themselves", out)

    def test_remove_another_owner_has_maintainer_note(self):
        # me (1000002) removes someone (1000001).
        status, out, err = self.owners("http", "--remove", "1000001", owner=ME)
        self.assertEqual(status, 0, out + err)
        self.assertIn("only the author may remove themselves", out)
        self.assertIn("maintainer", out)

    def test_remove_non_owner_is_refused(self):
        self.refused(self.owners("http", "--remove", "9999", owner=SOMEONE),
                     "owners-unknown", "not an owner")

    def test_remove_with_bad_id_is_refused(self):
        self.refused(self.owners("http", "--remove", "notanid", owner=SOMEONE),
                     "owners-form", "numeric")
        self.refused(self.owners("http", "--remove", "0", owner=SOMEONE),
                     "owners-form", "from 1")


class OwnersValidatorCompat(Case):
    """What `cargo rattle owners` prints is accepted by the validator
    (`crate_index.py check`)."""

    def setUp(self):
        super().setUp()
        # Add a second owner to http so that remove tests can work.
        http_path = self.index / "packages" / "ht" / "http.json"
        lines = http_path.read_text(encoding="utf-8").split("\n")
        owners_line = lines[0]
        # Add me as a second owner.
        owners_line = owners_line.replace(
            '{"t":"owners","github":[{"id":1000001,"login":"someone"}]}',
            '{"t":"owners","github":[{"id":1000001,"login":"someone"},{"id":1000002,"login":"me"}]}')
        lines[0] = owners_line
        http_path.write_text("\n".join(lines), encoding="utf-8", newline="")

    def test_add_owner_is_accepted(self):
        status, out, err = self.owners("http", "--add", "1000003=alice", owner=SOMEONE)
        self.assertEqual(status, 0, err)
        # Validate the change.
        new = self.root / "new-index"
        shutil.copytree(self.index, new)
        target = new / "packages/ht/http.json"
        old_data = target.read_bytes()
        new_data = old_data + self.entry(out)
        target.write_bytes(new_data)
        command = [sys.executable, "-B", str(REPO / ".github/scripts/crate_index.py"), "check",
                   str(self.index), str(new), "--author", "1000001", "--author-login", "someone",
                   "--approved", "1000003", "--approved-login", "1000003=alice"]
        done = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("ok", done.stdout)

    def test_remove_self_is_accepted(self):
        # someone (1000001) removes themselves; me is still an owner.
        status, out, err = self.owners("http", "--remove", "1000001", owner=SOMEONE)
        self.assertEqual(status, 0, err)
        new = self.root / "new-index"
        shutil.copytree(self.index, new)
        target = new / "packages/ht/http.json"
        old_data = target.read_bytes()
        new_data = old_data + self.entry(out)
        target.write_bytes(new_data)
        command = [sys.executable, "-B", str(REPO / ".github/scripts/crate_index.py"), "check",
                   str(self.index), str(new), "--author", "1000001", "--author-login", "someone"]
        done = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("ok", done.stdout)

    def test_remove_other_owner_holds_for_maintainer(self):
        # me (1000002) removes someone (1000001).
        status, out, err = self.owners("http", "--remove", "1000001", owner=ME)
        self.assertEqual(status, 0, err)
        new = self.root / "new-index"
        shutil.copytree(self.index, new)
        target = new / "packages/ht/http.json"
        old_data = target.read_bytes()
        new_data = old_data + self.entry(out)
        target.write_bytes(new_data)
        command = [sys.executable, "-B", str(REPO / ".github/scripts/crate_index.py"), "check",
                   str(self.index), str(new), "--author", "1000002", "--author-login", "me"]
        done = subprocess.run(command, capture_output=True, text=True)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("hold", done.stdout)
        self.assertIn("owners-remove", done.stdout)


class OwnersRefusals(Case):
    """The refusals of `plan_owners` and its helpers."""

    def test_leaving_zero_owners_is_refused(self):
        # http has only one owner (someone); removing them should leave zero.
        self.refused(self.owners("http", "--remove", "1000001", owner=SOMEONE),
                     "owners-empty")

    def test_removing_non_owner_is_refused(self):
        self.refused(self.owners("http", "--remove", "9999", owner=SOMEONE),
                     "owners-unknown", "not an owner")

    def test_adding_duplicate_id_is_refused(self):
        self.refused(self.owners("http", "--add", "1000001=bob", owner=SOMEONE),
                     "owners-form", "already")

    def test_adding_duplicate_case_insensitive_login_is_refused(self):
        self.refused(self.owners("http", "--add", "1000003=SOMEONE", "--add", "1000004=OTHER",
                                owner=SOMEONE), "owners-form")

    def test_adding_and_removing_the_same_id_is_refused(self):
        self.refused(self.owners("http", "--add", "1000003=alice", "--remove", "1000003",
                                owner=SOMEONE), "owners-form", "both added and removed")

    def test_bad_add_spec_is_refused(self):
        self.refused(self.owners("http", "--add", "notanid=login", owner=SOMEONE),
                     "owners-form")
        self.refused(self.owners("http", "--add", "1000003=", owner=SOMEONE),
                     "owners-form")
        self.refused(self.owners("http", "--add", "=login", owner=SOMEONE),
                     "owners-form")
        self.refused(self.owners("http", "--add", ("9" * 5000) + "=alice", owner=SOMEONE),
                     "owners-form")

    def test_bad_remove_spec_is_refused(self):
        self.refused(self.owners("http", "--remove", "notanid", owner=SOMEONE),
                     "owners-form")
        self.refused(self.owners("http", "--remove", "0", owner=SOMEONE),
                     "owners-form", "from 1")
        self.refused(self.owners("http", "--remove", "9" * 5000, owner=SOMEONE),
                     "owners-form")

    def test_non_owner_attempting_change_is_refused(self):
        self.refused(self.owners("http", "--add", "1000003=alice", owner=ME, index=self.index),
                     "owner-author", "not an owner")


class OwnersSends(unittest.TestCase):
    """`_SENDS` includes `"owners"` so that the project's `.rattle/config.toml`
    protects `--submit` identically to `publish`/`yank`/`unyank`."""

    def test_sends_includes_owners(self):
        self.assertIn("owners", cargo_rattle._SENDS)


class OwnersRefuseSubmitElsewhere(Case):
    """`--submit` on another registry is refused before any mutation."""

    def test_submit_on_another_registry_is_refused(self):
        # Write a config that defines a registry pointing at the private index.
        private = self.root / "private-index"
        private.mkdir()
        (private / "packages").mkdir()
        (private / "packages" / "ht").mkdir()
        shutil.copytree(FIXTURES / "index" / "packages" / "ht", private / "packages" / "ht",
                        dirs_exist_ok=True)
        shutil.copy(FIXTURES / "index" / "config.json", private / "config.json")
        shutil.copy(FIXTURES / "index" / "hosts.txt", private / "hosts.txt")
        shutil.copy(FIXTURES / "index" / "reserved.txt", private / "reserved.txt")
        (self.root / ".rattle").mkdir(exist_ok=True)
        (self.root / ".rattle" / "config.toml").write_text(
            '[registries.private]\nindex = "%s"\n' % private.as_posix(), encoding="utf-8")
        args = ["owners", "http", "--add", "1000003=alice", "--submit",
                "--registry", "private", "--owner", SOMEONE]
        with _cwd(self.root):
            status, out, err = run_cargo_rattle(*args)
        # --submit on another registry: refused.
        self.assertEqual(status, 1)
        self.assertIn("--submit opens a pull request", err)
        self.assertIn("private", err)


if __name__ == "__main__":
    unittest.main()
