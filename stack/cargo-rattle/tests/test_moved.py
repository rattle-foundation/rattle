# Copyright 2026 Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests for the `moved` record of rfcs/0000-package-index.md: a package file that
says `to` continues `from`, the versions before the record staying as they are, and
`add` and `update` working across such a move. No test opens a connection.

Run: python3 -B -m unittest discover -s tests -p 'test_*.py'
"""

import json
import tempfile
import unittest
from pathlib import Path

from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle
from test_update import FakeIndex, entry, sha_of, url_of

OLD = "github.com/someone/http"
NEW = "github.com/neworg/http"


def version_line(name, vers, from_addr=None, requires=None, sha=None):
    """One `version` record as the index writes it, with `from` only when asked for."""
    record = {
        "t": "version", "vers": vers, "url": url_of(name, vers),
        "sha256": sha if sha is not None else sha_of(name, vers),
        "size": 100, "crates": [name], "requires": requires or {}, "license": "Apache-2.0",
    }
    if from_addr is not None:
        record["from"] = from_addr
    return json.dumps(record, separators=(",", ":"))


def moved_line(from_addr, to_addr):
    return json.dumps({"t": "moved", "from": from_addr, "to": to_addr}, separators=(",", ":"))


def owners_line():
    return '{"t":"owners","github":[{"id":1000001,"login":"someone"}]}'


def write_file(index, name, lines):
    """A package file of the index at `index`, from raw JSON lines."""
    path = index.folder / "packages" / name[:2] / (name + ".json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="")
    return path


class MovedRecordTests(unittest.TestCase):
    """`PackageFile` reads a `moved` record: the versions before it stay as they
    are, later versions carry `to`, and a malformed record is refused cleanly."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.index = FakeIndex(self.dir / "index")

    def parse(self, *lines):
        data = ("\n".join(lines) + "\n").encode("utf-8")
        return cargo_rattle.PackageFile(data, "http")

    def test_a_move_between_versions_moves_the_current_address(self):
        file = self.parse(
            owners_line(),
            version_line("http", "0.1.0", OLD),
            moved_line(OLD, NEW),
            version_line("http", "0.2.0", NEW),
        )
        self.assertEqual(file.address, NEW)
        self.assertIn(OLD, file.moved_from)
        self.assertIn("0.1.0", file.versions)
        self.assertIn("0.2.0", file.versions)

    def test_the_version_before_a_move_keeps_its_old_from(self):
        file = self.parse(
            owners_line(),
            version_line("http", "0.1.0", OLD),
            moved_line(OLD, NEW),
            version_line("http", "0.2.0", NEW),
        )
        self.assertEqual(file.versions["0.1.0"]["from"], OLD)

    def test_a_move_before_any_version_is_refused(self):
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            self.parse(
                owners_line(),
                moved_line(OLD, NEW),
                version_line("http", "0.1.0", NEW),
            )
        self.assertIn("before any version set `from`", ctx.exception.detail)

    def test_a_move_after_legacy_version_without_from_is_refused(self):
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            self.parse(
                owners_line(),
                version_line("http", "0.1.0"),
                moved_line(OLD, NEW),
            )
        self.assertIn("before any version set `from`", ctx.exception.detail)

    def test_two_moves_in_order_are_tracked(self):
        third = "github.com/thirdorg/http"
        file = self.parse(
            owners_line(),
            version_line("http", "0.1.0", OLD),
            moved_line(OLD, NEW),
            version_line("http", "0.1.1", NEW),
            moved_line(NEW, third),
            version_line("http", "0.2.0", third),
        )
        self.assertEqual(file.address, third)
        self.assertEqual(file.moved_from, {OLD, NEW})

    def test_a_version_after_a_move_with_the_old_address_is_refused(self):
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            self.parse(
                owners_line(),
                version_line("http", "0.1.0", OLD),
                moved_line(OLD, NEW),
                version_line("http", "0.2.0", OLD),  # wrong: should be NEW now
            )
        self.assertIn("one name in an index belongs to one address", ctx.exception.detail)

    def test_a_move_whose_from_is_not_the_current_address_is_refused(self):
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            self.parse(
                owners_line(),
                version_line("http", "0.1.0", OLD),
                moved_line("github.com/other/http", NEW),  # OLD is current, not this
            )
        self.assertIn("moved", ctx.exception.detail)

    def test_an_address_change_without_a_moved_record_is_still_refused(self):
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            self.parse(
                owners_line(),
                version_line("http", "0.1.0", OLD),
                version_line("http", "0.2.0", NEW),
            )
        self.assertIn("one name in an index belongs to one address", ctx.exception.detail)

    def test_a_move_that_moves_to_its_own_address_is_refused(self):
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            self.parse(
                owners_line(),
                version_line("http", "0.1.0", OLD),
                moved_line(OLD, OLD),
            )
        self.assertIn("does not move to its own address", ctx.exception.detail)

    def test_a_move_with_a_bad_from_is_refused(self):
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            self.parse(owners_line(), version_line("http", "0.1.0", OLD), moved_line("not an address", NEW))
        self.assertIn("`from`", ctx.exception.detail)

    def test_a_move_with_a_bad_to_is_refused(self):
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            self.parse(owners_line(), version_line("http", "0.1.0", OLD), moved_line(OLD, "https://github.com/neworg/http"))
        self.assertIn("`to`", ctx.exception.detail)

    def test_moving_away_from_an_address_twice_is_refused(self):
        third = "github.com/thirdorg/http"
        with self.assertRaises(cargo_rattle.Refusal) as ctx:
            self.parse(
                owners_line(),
                version_line("http", "0.1.0", OLD),
                moved_line(OLD, NEW),
                moved_line(OLD, third),  # OLD already left
            )
        self.assertIn("is the address of http until then", ctx.exception.detail)

    def test_a_package_may_move_back_to_an_earlier_address(self):
        file = self.parse(
            owners_line(),
            version_line("http", "0.1.0", OLD),
            moved_line(OLD, NEW),
            version_line("http", "0.2.0", NEW),
            moved_line(NEW, OLD),
            version_line("http", "0.3.0", OLD),
        )
        self.assertEqual(file.address, OLD)
        self.assertEqual(file.moved_from, {OLD, NEW})
        self.assertIn("0.3.0", file.versions)

    def test_a_moved_record_with_an_unknown_key_still_moves(self):
        """Readers ignore unknown keys, so a `moved` with an extra key is read."""
        line = json.dumps({"t": "moved", "from": OLD, "to": NEW, "extra": "ignored"})
        file = self.parse(
            owners_line(),
            version_line("http", "0.1.0", OLD),
            line,
            version_line("http", "0.2.0", NEW),
        )
        self.assertEqual(file.address, NEW)


class MovedCommandTests(unittest.TestCase):
    """`add`, `update` and the lock work across a `moved` record."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name)
        self.index = FakeIndex(self.dir / "index")
        self.prog = self.dir / "prog"
        self.prog.mkdir()
        self.manifest = self.prog / "Rattle.json"
        self.lock_path = self.prog / "Rattle.lock.json"

    def write_index_file(self, name, lines):
        return write_file(self.index, name, lines)

    def program(self, packages, **extra):
        self.manifest.write_text(json.dumps(dict(extra, packages=packages), indent=2) + "\n",
                                 encoding="utf-8")

    def run_command(self, *argv, code=0):
        with _cwd(self.prog):
            got, out, err = run_cargo_rattle(*argv)
        self.assertEqual(got, code, out + err)
        return out, err

    def packages(self):
        return json.loads(self.manifest.read_text())["packages"]

    def lock(self):
        return json.loads(self.lock_path.read_text())

    # --- add across a move

    def test_add_takes_the_newest_version_after_a_move(self):
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD),
            moved_line(OLD, NEW),
            version_line("http", "0.2.0", NEW),
        ])
        out, _ = self.run_command("add", "http", "--index", str(self.index.folder))
        self.assertIn("added http 0.2.0", out)
        self.assertEqual(self.packages()["http"]["version"], "0.2.0")
        self.assertEqual(self.packages()["http"]["sha256"], sha_of("http", "0.2.0"))

    def test_add_warns_about_the_crates_at_the_address_update_selects(self):
        index = str(self.index.folder)
        for shared in ("0.1.0", "0.1.1"):
            def release(vers, addr):
                record = json.loads(version_line("http", vers, addr))
                if vers == shared:
                    record["crates"].append("keys")
                return json.dumps(record)

            self.write_index_file("http", [
                owners_line(), release("0.1.0", OLD), moved_line(OLD, NEW), release("0.1.1", NEW),
            ])
            for addr, chosen in ((OLD, "0.1.0"), (NEW, "0.1.1")):
                with self.subTest(shared=shared, addr=addr):
                    self.write_index_file("keys", [
                        owners_line(), version_line("keys", "0.1.0", requires={
                            "http": {"version": "0.1.0", "from": addr}}),
                    ])
                    self.program({})
                    out, _ = self.run_command("add", "keys", "--index", index)
                    self.assertEqual(self.packages()["http"]["version"], chosen)  # `add` adds what keys needs
                    self.run_command("update", "--index", index)
                    self.assertEqual(self.packages()["http"]["version"], chosen)
                    self.assertEqual("both provide the crate `keys`" in out, shared == chosen, out)

    def test_a_later_address_at_the_same_floor_brings_in_another_dependency(self):
        # http is visited before wrapper. Only its second release needs keys.
        self.write_index_file("http", [
            owners_line(), version_line("http", "0.1.0", OLD), moved_line(OLD, NEW),
            version_line("http", "0.1.1", NEW, requires={"keys": "0.1.0"}),
        ])
        self.index.add("keys", {"0.1.0": {}})
        self.index.add("wrapper", {"0.1.0": {"http": {"version": "0.1.0", "from": NEW}}})
        local = self.dir / "client"
        local.mkdir()
        (local / "Rattle.json").write_text(json.dumps({
            "name": "client", "version": "0.1.0", "crates": {"keys": {"path": "."}},
            "requires": {"http": "0.1.0", "wrapper": "0.1.0"},
        }), encoding="utf-8")
        out, _ = self.run_command("add", "--path", str(local), "--index", str(self.index.folder))
        self.assertIn("both provide the crate `keys`", out)
        self.assertIn("keys: required by http", out)

    def test_add_does_not_predict_a_clash_for_an_unavailable_address(self):
        self.write_index_file("http", [owners_line(), version_line("http", "0.1.0", OLD)])
        local = self.dir / "client"
        local.mkdir()
        (local / "Rattle.json").write_text(json.dumps({
            "name": "client", "version": "0.1.0", "crates": {"http": {"path": "."}},
            "requires": {"http": {"version": "0.1.0", "from": NEW}},
        }), encoding="utf-8")
        out, _ = self.run_command("add", "--path", str(local), "--index", str(self.index.folder))
        self.assertNotIn("both provide the crate `http`", out)
        self.assertIn("client", self.packages())

    def test_add_by_version_before_a_move_still_works(self):
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD),
            moved_line(OLD, NEW),
            version_line("http", "0.2.0", NEW),
        ])
        out, _ = self.run_command("add", "http@0.1.0", "--index", str(self.index.folder))
        self.assertIn("added http 0.1.0", out)
        self.assertEqual(self.packages()["http"]["version"], "0.1.0")
        self.assertEqual(self.packages()["http"]["url"], url_of("http", "0.1.0"))

    def test_add_after_moving_back_to_earlier_address_works(self):
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD),
            moved_line(OLD, NEW),
            version_line("http", "0.2.0", NEW),
            moved_line(NEW, OLD),
            version_line("http", "0.3.0", OLD),
        ])
        out, _ = self.run_command("add", "http", "--index", str(self.index.folder))
        self.assertIn("added http 0.3.0", out)
        self.assertEqual(self.packages()["http"]["version"], "0.3.0")

    def test_add_refuses_an_address_change_without_a_moved_record(self):
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD),
            version_line("http", "0.2.0", NEW),
        ])
        _, err = self.run_command("add", "http", "--index", str(self.index.folder), code=1)
        self.assertIn("index-invalid", err)
        self.assertIn("one name in an index belongs to one address", err)

    # --- update across a move

    def test_update_moves_a_package_across_a_moved_record(self):
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD),
            moved_line(OLD, NEW),
            version_line("http", "0.1.1", NEW),
        ])
        self.program({"http": entry("http", "0.1.0")})
        out, _ = self.run_command("update", "--index", str(self.index.folder))
        self.assertIn("updating http 0.1.0 -> 0.1.1", out)
        self.assertEqual(self.packages()["http"]["version"], "0.1.1")
        self.assertEqual(self.packages()["http"]["url"], url_of("http", "0.1.1"))
        self.assertEqual(self.packages()["http"]["sha256"], sha_of("http", "0.1.1"))

    def test_the_lock_after_a_move_holds_the_new_url_and_sha(self):
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD),
            moved_line(OLD, NEW),
            version_line("http", "0.1.1", NEW),
        ])
        self.program({"http": entry("http", "0.1.0")})
        self.run_command("update", "--index", str(self.index.folder))
        lock = self.lock()
        http_pkg = next(p for p in lock["packages"] if p["name"] == "http")
        self.assertEqual(http_pkg["version"], "0.1.1")
        self.assertEqual(http_pkg["source"]["url"], url_of("http", "0.1.1"))
        self.assertEqual(http_pkg["source"]["sha256"], sha_of("http", "0.1.1"))

    def test_update_with_no_newer_version_after_a_move_says_nothing_to_update(self):
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD),
            moved_line(OLD, NEW),
        ])
        self.program({"http": entry("http", "0.1.0")})
        out, _ = self.run_command("update", "--index", str(self.index.folder))
        self.assertIn("nothing to update", out)
        self.assertEqual(self.packages()["http"]["version"], "0.1.0")

    def test_a_bad_move_in_the_index_is_refused_by_update_and_nothing_is_written(self):
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD),
            moved_line(OLD, OLD),  # moves to itself: invalid
            version_line("http", "0.2.0", NEW),
        ])
        self.program({"http": entry("http", "0.1.0")})
        before = self.manifest.read_text()
        _, err = self.run_command("update", "--index", str(self.index.folder), code=1)
        self.assertIn("index-invalid", err)
        self.assertIn("moved", err)
        self.assertEqual(self.manifest.read_text(), before)

    def test_a_version_after_a_move_with_the_wrong_from_is_refused_by_update(self):
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD),
            moved_line(OLD, NEW),
            version_line("http", "0.2.0", OLD),  # wrong: should be NEW after the move
        ])
        self.program({"http": entry("http", "0.1.0")})
        _, err = self.run_command("update", "--index", str(self.index.folder), code=1)
        self.assertIn("index-invalid", err)

    # --- requires across a move

    def test_a_dependency_moves_across_and_its_from_is_honoured(self):
        """`update` follows a package whose dependency itself moved: the
        addressed `requires` names the post-move address and resolves to it."""
        ascii_old = "github.com/someone/ascii"
        ascii_new = "github.com/neworg/ascii"
        self.write_index_file("ascii", [
            owners_line(),
            version_line("ascii", "0.1.0", ascii_old),
            moved_line(ascii_old, ascii_new),
            version_line("ascii", "0.2.0", ascii_new),
        ])
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD),
            moved_line(OLD, NEW),
            version_line("http", "0.1.1", NEW, requires={
                "ascii": {"version": "0.2.0", "from": ascii_new}}),
        ])
        self.program({"http": entry("http", "0.1.0")})
        out, _ = self.run_command("update", "--index", str(self.index.folder))
        self.assertIn("updating http 0.1.0 -> 0.1.1", out)
        self.assertIn("ascii", self.packages())
        self.assertEqual(self.packages()["ascii"]["version"], "0.2.0")

    def test_an_addressed_requires_naming_the_old_address_is_refused_after_a_move(self):
        """Open question 10 of the RFC: a `requires` that names the address a
        package had before its `moved` record is refused with both addresses
        named (an older release would have skipped the record)."""
        ascii_old = "github.com/someone/ascii"
        ascii_new = "github.com/neworg/ascii"
        self.write_index_file("ascii", [
            owners_line(),
            version_line("ascii", "0.1.0", ascii_old),
            moved_line(ascii_old, ascii_new),
            version_line("ascii", "0.2.0", ascii_new),
        ])
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD, requires={
                "ascii": {"version": "0.2.0", "from": ascii_old}}),
        ])
        self.program({"http": entry("http", "0.1.0")})
        _, err = self.run_command("update", "--index", str(self.index.folder), code=1)
        self.assertIn(ascii_old, err)
        self.assertIn(ascii_new, err)

    def test_update_prints_a_note_when_crossing_a_move(self):
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD),
            moved_line(OLD, NEW),
            version_line("http", "0.1.1", NEW),
        ])
        self.program({"http": entry("http", "0.1.0")})
        out, _ = self.run_command("update", "--index", str(self.index.folder))
        self.assertIn("updating http 0.1.0 -> 0.1.1", out)
        self.assertIn("note: http moved from", out)
        self.assertIn(OLD, out)
        self.assertIn(NEW, out)

    def test_update_keeps_a_moved_dep_at_old_address_and_updates_unrelated_packages(self):
        """When http 0.1.0 still requires ascii from its old address and ascii moved to a
        new address with 0.1.1, `update` keeps ascii at 0.1.0, explains why, and still
        updates unrelated json."""
        ascii_old = "github.com/someone/ascii"
        ascii_new = "github.com/neworg/ascii"
        json_addr = "github.com/someone/json"
        self.write_index_file("ascii", [
            owners_line(),
            version_line("ascii", "0.1.0", ascii_old),
            moved_line(ascii_old, ascii_new),
            version_line("ascii", "0.1.1", ascii_new),
        ])
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD, requires={
                "ascii": {"version": "0.1.0", "from": ascii_old}}),
        ])
        self.write_index_file("json", [
            owners_line(),
            version_line("json", "0.1.0", json_addr),
            version_line("json", "0.1.1", json_addr),
        ])
        self.program({
            "http": entry("http", "0.1.0"),
            "ascii": entry("ascii", "0.1.0"),
            "json": entry("json", "0.1.0"),
        })
        out, _ = self.run_command("update", "--index", str(self.index.folder))
        self.assertEqual(self.packages()["json"]["version"], "0.1.1")
        self.assertEqual(self.packages()["ascii"]["version"], "0.1.0")
        self.assertIn("updating json 0.1.0 -> 0.1.1", out)
        self.assertIn("ascii stays at 0.1.0", out)
        self.assertIn("http 0.1.0 requires it from", out)
        self.assertIn(ascii_old, out)
        self.assertIn(ascii_new, out)
        self.assertNotIn("not within bounds", out)

    def test_update_raises_a_moved_dep_to_newest_version_under_old_address(self):
        """If ascii had 0.1.1 under the old address before moving to 0.1.2 at the new
        address, `update` still raises ascii to 0.1.1 and explains why 0.1.2 was skipped."""
        ascii_old = "github.com/someone/ascii"
        ascii_new = "github.com/neworg/ascii"
        self.write_index_file("ascii", [
            owners_line(),
            version_line("ascii", "0.1.0", ascii_old),
            version_line("ascii", "0.1.1", ascii_old),
            moved_line(ascii_old, ascii_new),
            version_line("ascii", "0.1.2", ascii_new),
        ])
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD, requires={
                "ascii": {"version": "0.1.0", "from": ascii_old}}),
        ])
        self.program({
            "http": entry("http", "0.1.0"),
            "ascii": entry("ascii", "0.1.0"),
        })
        out, _ = self.run_command("update", "--index", str(self.index.folder))
        self.assertEqual(self.packages()["ascii"]["version"], "0.1.1")
        self.assertIn("updating ascii 0.1.0 -> 0.1.1", out)
        self.assertNotIn("note: ascii moved from", out)
        self.assertIn("ascii stays at 0.1.1", out)
        self.assertIn("latest: 0.1.2", out)

    def test_update_precise_across_a_move_still_refuses_when_holder_names_old_address(self):
        ascii_old = "github.com/someone/ascii"
        ascii_new = "github.com/neworg/ascii"
        self.write_index_file("ascii", [
            owners_line(),
            version_line("ascii", "0.1.0", ascii_old),
            moved_line(ascii_old, ascii_new),
            version_line("ascii", "0.1.1", ascii_new),
        ])
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD, requires={
                "ascii": {"version": "0.1.0", "from": ascii_old}}),
        ])
        self.program({
            "http": entry("http", "0.1.0"),
            "ascii": entry("ascii", "0.1.0"),
        })
        _, err = self.run_command("update", "ascii", "--precise", "0.1.1",
                                  "--index", str(self.index.folder), code=1)
        self.assertIn("update-conflict", err)
        self.assertIn(ascii_old, err)
        self.assertIn(ascii_new, err)

    def test_update_crosses_a_move_when_holder_also_updates_to_new_address(self):
        """When http 0.1.1 switches its `requires` to ascii's new address, both update
        together and the move note is printed."""
        ascii_old = "github.com/someone/ascii"
        ascii_new = "github.com/neworg/ascii"
        self.write_index_file("ascii", [
            owners_line(),
            version_line("ascii", "0.1.0", ascii_old),
            moved_line(ascii_old, ascii_new),
            version_line("ascii", "0.1.1", ascii_new),
        ])
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD, requires={
                "ascii": {"version": "0.1.0", "from": ascii_old}}),
            version_line("http", "0.1.1", OLD, requires={
                "ascii": {"version": "0.1.1", "from": ascii_new}}),
        ])
        self.program({
            "http": entry("http", "0.1.0"),
            "ascii": entry("ascii", "0.1.0"),
        })
        out, _ = self.run_command("update", "--index", str(self.index.folder))
        self.assertEqual(self.packages()["http"]["version"], "0.1.1")
        self.assertEqual(self.packages()["ascii"]["version"], "0.1.1")
        self.assertIn("note: ascii moved from", out)

    def test_update_keeps_a_moved_dep_when_program_itself_names_old_address(self):
        ascii_old = "github.com/someone/ascii"
        ascii_new = "github.com/neworg/ascii"
        json_addr = "github.com/someone/json"
        self.write_index_file("ascii", [
            owners_line(),
            version_line("ascii", "0.1.0", ascii_old),
            moved_line(ascii_old, ascii_new),
            version_line("ascii", "0.1.1", ascii_new),
        ])
        self.write_index_file("json", [
            owners_line(),
            version_line("json", "0.1.0", json_addr),
            version_line("json", "0.1.1", json_addr),
        ])
        self.program(
            {"ascii": entry("ascii", "0.1.0"), "json": entry("json", "0.1.0")},
            requires={"ascii": {"version": "0.1.0", "from": ascii_old}},
        )
        out, _ = self.run_command("update", "--index", str(self.index.folder))
        self.assertEqual(self.packages()["json"]["version"], "0.1.1")
        self.assertEqual(self.packages()["ascii"]["version"], "0.1.0")
        self.assertIn("the program requires it from", out)

    def test_update_reports_both_move_hold_and_out_of_bounds_latest(self):
        ascii_old = "github.com/someone/ascii"
        ascii_new = "github.com/neworg/ascii"
        self.write_index_file("ascii", [
            owners_line(),
            version_line("ascii", "0.1.0", ascii_old),
            moved_line(ascii_old, ascii_new),
            version_line("ascii", "0.1.1", ascii_new),
            version_line("ascii", "0.2.0", ascii_new),
        ])
        self.write_index_file("http", [
            owners_line(),
            version_line("http", "0.1.0", OLD, requires={
                "ascii": {"version": "0.1.0", "from": ascii_old}}),
        ])
        self.program({
            "http": entry("http", "0.1.0"),
            "ascii": entry("ascii", "0.1.0"),
        })
        out, _ = self.run_command("update", "--index", str(self.index.folder))
        self.assertIn("latest: 0.1.1", out)
        self.assertIn("latest: 0.2.0, which is not within bounds", out)


if __name__ == "__main__":
    unittest.main()
