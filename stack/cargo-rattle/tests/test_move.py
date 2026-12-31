# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle move`: the entry that adds a `moved` record to a
package so its project continues at a new canonical `from` address.

Each rule of the index that a move could break has a test that a move which
breaks it is refused with its code and words, and a good move gives the exact
`moved` line and holds the pull request for a maintainer. The index is a copy
of tests/fixtures/index (see NOTE.txt there). No test opens a network
connection and none calls the real `gh`: `fetch` and `run_gh` are replaced by
fakes that record what they were asked.

Run: python3 -m unittest test_move -v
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
SOMEONE = "1000001=someone"  # the owner of http and ascii in the fixture index
ME = "1000002=me"

OLD = "github.com/someone/http"
NEW = "github.com/neworg/http"
THIRD = "github.com/thirdorg/http"


def version_line(name, vers, from_addr=None):
    """One `version` record as the index writes it, with `from` only when asked
    for. Kept tiny so tests do not depend on the exact bytes of a fixture.
    `crate_index.py` requires the RFC's key order: `t`, `vers`, `from`, `url`,
    ... so `from` is inserted right after `vers` when present."""
    owner = from_addr.split("/", 1)[1].rsplit("/", 1)[0] if from_addr else "someone"
    url = "https://github.com/%s/%s/releases/download/v%s/%s-%s.zip" % (
        owner, name, vers, name, vers)
    if from_addr is not None:
        return ('{"t":"version","vers":"%s","from":"%s","url":"%s","sha256":"%s",'
                '"size":100,"crates":["%s"],"requires":{},"license":"Apache-2.0"}') % (
            vers, from_addr, url, "a" * 64, name)
    return ('{"t":"version","vers":"%s","url":"%s","sha256":"%s","size":100,'
            '"crates":["%s"],"requires":{},"license":"Apache-2.0"}') % (
        vers, url, "a" * 64, name)


def write_package(index, name, lines):
    """A package file of the index at `index`, from raw JSON lines. The file is
    always written UTF-8, no newline translation, since the index reads bytes."""
    path = index / "packages" / name[:2] / (name + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="")
    return path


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

    def make_http_from(self, from_addr=OLD):
        """Rewrite the http fixture so it has a `from` address: `moved` needs
        one before it can move a package."""
        write_package(self.index, "http", [
            '{"t":"owners","github":[{"id":1000001,"login":"someone"}]}',
            version_line("http", "0.1.0", from_addr),
        ])

    def make_ascii_from(self, from_addr):
        write_package(self.index, "ascii", [
            '{"t":"owners","github":[{"id":1000001,"login":"someone"}]}',
            version_line("ascii", "0.2.0", from_addr),
        ])

    def move(self, name="http", to=NEW, *argv, owner=SOMEONE, index=None, registry=None):
        """Run `cargo rattle move` with the given arguments."""
        args = ["move", name, to, "--index", str(index or self.index)]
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

    def validate(self, new_bytes, author=1000001, login="someone", path="packages/ht/http.json"):
        """Write `new_bytes` into a copy of the index and run `crate_index.py check`
        against the pre-move index."""
        new = self.root / "new-index"
        shutil.copytree(self.index, new)
        target = new / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(new_bytes)
        command = [sys.executable, "-B", str(REPO / ".github/scripts/crate_index.py"), "check",
                   str(self.index), str(new),
                   "--author", str(author), "--author-login", login,
                   "--recent-new-names", "0"]
        done = subprocess.run(command, capture_output=True, text=True)
        return done.returncode, done.stdout + done.stderr

    def entry(self, out):
        """Extract the JSON record(s) from the output."""
        return "".join(l + "\n" for l in out.splitlines() if l.startswith("{")).encode()


class BuildMoved(unittest.TestCase):
    """`build_moved` produces the exact record and refuses `moved-same`."""

    def test_build_moved_returns_exact_keys_in_rfc_order(self):
        record = cargo_rattle.build_moved(OLD, NEW)
        self.assertEqual(record, {"t": "moved", "from": OLD, "to": NEW})
        self.assertEqual(list(record), ["t", "from", "to"])

    def test_build_moved_same_address_is_refused(self):
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.build_moved(OLD, OLD)
        self.assertEqual(ctx.exception.code, "moved-same")
        self.assertIn("same address", ctx.exception.detail)

    def test_build_moved_bad_from_is_refused(self):
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.build_moved("not an address", NEW)
        self.assertEqual(ctx.exception.code, "address-form")

    def test_build_moved_bad_to_is_refused(self):
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            cargo_rattle.build_moved(OLD, "https://github.com/x/y")
        self.assertEqual(ctx.exception.code, "address-form")


class MoveSends(unittest.TestCase):
    """`_SENDS` includes `"move"` so that a project's `.rattle/config.toml`
    protects `--submit` identically to publish/yank/unyank/owners."""

    def test_sends_includes_move(self):
        self.assertIn("move", cargo_rattle._SENDS)


class MoveValid(Case):
    """A good move gives the exact `moved` line and holds for a maintainer."""

    def test_a_valid_move_emits_the_exact_line_and_holds(self):
        self.make_http_from(OLD)
        status, out, err = self.move("http", NEW, owner=SOMEONE)
        self.assertEqual(status, 0, out + err)
        self.assertIn("cargo rattle: move http %s" % NEW, out)
        # The record line is exactly what crate_index.py builds.
        lines = [l for l in out.splitlines() if l.startswith("{")]
        self.assertEqual(len(lines), 1)
        self.assertEqual(
            lines[0],
            '{"t":"moved","from":"%s","to":"%s"}' % (OLD, NEW))
        # Notes: maintainer hold, older rattle release warning.
        self.assertIn("waits for a maintainer", out)
        self.assertIn("moved-needs-human", out)
        self.assertIn("older `cargo rattle` releases do not read `moved`", out)
        # Checked line names both addresses.
        self.assertIn("the `moved` record is valid (%s -> %s)" % (OLD, NEW), out)

    def test_a_valid_move_is_accepted_by_the_validator_and_held(self):
        """crate_index.py check exits 2 (hold) with moved-needs-human."""
        self.make_http_from(OLD)
        status, out, err = self.move("http", NEW, owner=SOMEONE)
        self.assertEqual(status, 0, out + err)
        new_bytes = (self.index / "packages" / "ht" / "http.json").read_bytes() + self.entry(out)
        code, text = self.validate(new_bytes, author=1000001, login="someone")
        self.assertEqual(code, 2, text)
        self.assertIn("hold", text)
        self.assertIn("moved-needs-human", text)

    def test_moving_back_to_an_earlier_address_is_allowed(self):
        """A -> B -> A on the SAME package (a move-back) is accepted, since the
        exclusivity loop skips the package being moved."""
        write_package(self.index, "http", [
            '{"t":"owners","github":[{"id":1000001,"login":"someone"}]}',
            version_line("http", "0.1.0", OLD),
            json.dumps({"t": "moved", "from": OLD, "to": NEW}, separators=(",", ":")),
            version_line("http", "0.2.0", NEW),
        ])
        status, out, err = self.move("http", OLD, owner=SOMEONE)
        self.assertEqual(status, 0, out + err)
        self.assertIn("cargo rattle: move http %s" % OLD, out)
        lines = [l for l in out.splitlines() if l.startswith("{")]
        self.assertEqual(len(lines), 1)
        self.assertEqual(
            lines[0],
            '{"t":"moved","from":"%s","to":"%s"}' % (NEW, OLD))
        # Validator still holds (every moved waits for a maintainer).
        new_bytes = (self.index / "packages" / "ht" / "http.json").read_bytes() + self.entry(out)
        code, text = self.validate(new_bytes, author=1000001, login="someone")
        self.assertEqual(code, 2, text)
        self.assertIn("hold", text)
        self.assertIn("moved-needs-human", text)


class MoveRemote(Case):
    """On a remote (https) index, the exclusivity check is left to the bot, and
    the plan says so."""

    def test_remote_index_move_notes_bot_check(self):
        pkg_bytes = ("\n".join([
            '{"t":"owners","github":[{"id":1000001,"login":"someone"}]}',
            version_line("http", "0.1.0", OLD),
        ]) + "\n").encode("utf-8")

        def fetch(url, most, missing_ok=False):
            self.fetched.append(url)
            if url.endswith("/packages/ht/http.json"):
                return pkg_bytes
            return None

        cargo_rattle.fetch = fetch
        status, out, err = self.move("http", NEW, owner=SOMEONE,
                                     index="https://index.example.org/index/")
        self.assertEqual(status, 0, out + err)
        self.assertIn("cargo rattle: move http %s" % NEW, out)
        # The record line is the exact one.
        lines = [l for l in out.splitlines() if l.startswith("{")]
        self.assertEqual(len(lines), 1)
        self.assertIn('{"t":"moved","from":"%s","to":"%s"}' % (OLD, NEW), out)
        # Notes: remote check (names both left and target addresses) + maintainer hold + older rattle.
        self.assertIn("left to the bot to check", out)
        self.assertIn(OLD, out)
        self.assertIn(NEW, out)
        self.assertIn("waits for a maintainer", out)
        self.assertIn("moved-needs-human", out)


class MoveRefusals(Case):
    """Each guard of `plan_move` and its helpers has a test, so that deleting
    the guard fails a test."""

    def test_bad_package_name_is_refused(self):
        self.make_http_from(OLD)
        self.refused(self.move("HTTP", NEW), "name-form", "package name")

    def test_bad_to_address_is_refused(self):
        self.make_http_from(OLD)
        # A URL is not a valid address form (has `https://` scheme).
        self.refused(self.move("http", "https://github.com/neworg/http"),
                     "address-form", "`to`")

    def test_unknown_package_is_refused(self):
        self.refused(self.move("nothere", NEW), "move-unknown", "no package")

    def test_non_owner_attempting_move_is_refused(self):
        self.make_http_from(OLD)
        self.refused(self.move("http", NEW, owner=ME), "owner-author", "not an owner")

    def test_no_from_address_yet_is_refused(self):
        """The fixture's http has no `from` yet; a `moved` record has to come
        after a version that carries `from`."""
        # http fixture is untouched: no `from` set on any version.
        self.refused(self.move("http", NEW), "from-mismatch",
                     "has no `from` address")

    def test_moving_to_the_same_address_is_refused(self):
        self.make_http_from(OLD)
        self.refused(self.move("http", OLD), "moved-same", "same address")

    def test_leaving_an_address_owned_by_another_package_is_refused(self):
        """`moved-claimed`: another package currently holds `package.address` (the address
        being left). Both `cargo rattle move` and `crate_index.py check` refuse it."""
        self.make_http_from(OLD)
        self.make_ascii_from(OLD)
        self.refused(self.move("http", NEW), "moved-claimed", "left address")
        # Confirm crate_index.py check refuses the same move with moved-claimed.
        moved = ('{"t":"moved","from":"%s","to":"%s"}\n' % (OLD, NEW)).encode("utf-8")
        new_bytes = (self.index / "packages" / "ht" / "http.json").read_bytes() + moved
        code, text = self.validate(new_bytes, author=1000001, login="someone")
        self.assertEqual(code, 1, text)
        self.assertIn("moved-claimed", text)

    def test_leaving_an_address_in_another_packages_moved_from_is_refused(self):
        """`moved-claimed`: another package left `package.address` in its `moved_from`."""
        self.make_http_from(OLD)
        write_package(self.index, "ascii", [
            '{"t":"owners","github":[{"id":1000001,"login":"someone"}]}',
            version_line("ascii", "0.1.0", OLD),
            json.dumps({"t": "moved", "from": OLD, "to": THIRD},
                       separators=(",", ":")),
        ])
        self.refused(self.move("http", NEW), "moved-claimed", "left address")

    def test_moving_to_an_address_owned_by_another_package_notes_and_holds(self):
        """Another package currently holds `to`: `cargo rattle move` emits a note and
        succeeds, matching `crate_index.py check` which holds (`moved-needs-human`)."""
        self.make_http_from(OLD)
        self.make_ascii_from(NEW)
        status, out, err = self.move("http", NEW, owner=SOMEONE)
        self.assertEqual(status, 0, out + err)
        self.assertIn("also currently listed under", out)
        self.assertIn("ascii", out)
        new_bytes = (self.index / "packages" / "ht" / "http.json").read_bytes() + self.entry(out)
        code, text = self.validate(new_bytes, author=1000001, login="someone")
        self.assertEqual(code, 2, text)
        self.assertIn("hold", text)
        self.assertIn("moved-needs-human", text)

    def test_moving_to_an_address_left_by_another_packages_moved_is_refused(self):
        """`moved-claimed`: another package's `moved_from` holds `to` (not its current address).
        Both `cargo rattle move` and `crate_index.py check` refuse it."""
        self.make_http_from(OLD)
        # ascii moved away from LEFT to NEW, so LEFT is in ascii.moved_from (and ascii.address == NEW).
        left = "github.com/someone/ascii"
        write_package(self.index, "ascii", [
            '{"t":"owners","github":[{"id":1000001,"login":"someone"}]}',
            version_line("ascii", "0.1.0", left),
            json.dumps({"t": "moved", "from": left, "to": NEW},
                       separators=(",", ":")),
        ])
        self.refused(self.move("http", left), "moved-claimed", "left by a `moved` record")
        moved = ('{"t":"moved","from":"%s","to":"%s"}\n' % (OLD, left)).encode("utf-8")
        new_bytes = (self.index / "packages" / "ht" / "http.json").read_bytes() + moved
        code, text = self.validate(new_bytes, author=1000001, login="someone")
        self.assertEqual(code, 1, text)
        self.assertIn("moved-claimed", text)

    def test_submit_on_another_registry_is_refused(self):
        """`refuse_submit_elsewhere` fires before any read: `--submit` on a
        private registry refuses."""
        self.make_http_from(OLD)
        private = self.root / "private-index"
        shutil.copytree(FIXTURES / "index", private)
        (self.root / ".rattle").mkdir(exist_ok=True)
        (self.root / ".rattle" / "config.toml").write_text(
            '[registries.private]\nindex = "%s"\n' % private.as_posix(), encoding="utf-8")
        with _cwd(self.root):
            status, out, err = run_cargo_rattle(
                "move", "http", NEW, "--submit", "--registry", "private",
                "--owner", SOMEONE)
        self.assertEqual(status, 1)
        self.assertIn("--submit opens a pull request", err)
        self.assertIn("private", err)


if __name__ == "__main__":
    unittest.main()
