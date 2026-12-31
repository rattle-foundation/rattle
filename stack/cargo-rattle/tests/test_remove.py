# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for `cargo rattle remove`: what it takes out of Rattle.json, and that a
refusal leaves the file byte for byte as it was. No test opens a connection.

Run: python3 -m unittest discover -s tests -v
"""

import json
import socket
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, run_cargo_rattle
from test_metadata import entry, no_network, write_archive, write_program


class RemoveTests(unittest.TestCase):
    OPTIONAL = {"tiny": {"version": "0.1.0", "optional": True}}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name).resolve()
        self.prog = self.dir / "prog"
        self.prog.mkdir()
        self.cache = self.dir / "cache"
        self.cache.mkdir()

    def run_in(self, folder, *argv):
        with mock.patch.object(urllib.request, "urlopen", no_network), \
                mock.patch.object(urllib.request, "urlretrieve", no_network), \
                mock.patch.object(socket, "create_connection", no_network), _cwd(folder):
            return run_cargo_rattle(*argv)

    def remove(self, *argv, folder=None):
        return self.run_in(folder or self.prog, "remove", *argv)

    def data(self, folder=None):
        return json.loads(((folder or self.prog) / "Rattle.json").read_text(encoding="utf-8"))

    def refused(self, *argv, folder=None, file=None):
        """The words of a refusal, after checking that nothing was written."""
        file = file or self.prog / "Rattle.json"
        before = file.read_bytes()
        code, out, err = self.remove(*argv, folder=folder)
        self.assertEqual(code, 1, out)
        self.assertEqual(file.read_bytes(), before)
        return err

    def packed(self, name, requires=None):
        """The entry of a package whose archive is in the cache."""
        _, digest = write_archive(self.cache, name, "0.1.0", requires=requires)
        return entry("0.1.0", digest, name)

    def chain(self, **extra):
        """A program with http, which requires ascii."""
        write_program(self.prog, {"ascii": self.packed("ascii"),
                                  "http": self.packed("http", {"ascii": "0.1.0"})}, **extra)

    def test_an_entry_goes_and_every_other_key_stays(self):
        write_program(self.prog, {"a": entry("0.1.0", "ab" * 32, "a"),
                                  "b": entry("0.2.0", "cd" * 32, "b")},
                      name="app", version="1.0.0")
        code, out, err = self.remove("a")
        self.assertEqual(code, 0, err)
        self.assertIn("removing a from `packages`", out)
        self.assertEqual(self.data(), {"name": "app", "version": "1.0.0", "packages": {
            "b": entry("0.2.0", "cd" * 32, "b")}})

    def test_the_file_is_written_as_add_writes_it(self):
        write_program(self.prog, {"a": entry("0.1.0", "ab" * 32, "a")})
        self.remove("a")
        self.assertEqual((self.prog / "Rattle.json").read_bytes(), b'{\n  "packages": {}\n}\n')

    def test_a_crate_that_is_not_named_after_its_package_goes_with_it(self):
        for name, crate in (("a", "other"), ("b", "a_b")):
            folder = self.prog / name
            folder.mkdir()
            (folder / "Rattle.json").write_text(json.dumps(
                {"name": name, "version": "0.1.0", "crates": {crate: {"path": "."}}}), encoding="utf-8")
        write_program(self.prog, {name: {"version": "0.1.0", "path": name} for name in ("a", "b")},
                      name="app", version="0.1.0", crates={"app": {"deps": ["other", "a_b"]}})
        code, out, err = self.remove("a")
        self.assertEqual(code, 0, err)
        # `a_b` is named after `a` and is the crate of `b`, which stays.
        self.assertEqual(self.data()["crates"]["app"]["deps"], ["a_b"])

    def test_the_requires_of_the_program_goes_too(self):
        write_program(self.prog, {"a": self.packed("a")}, requires={"a": "0.1.0"})
        code, out, err = self.remove("a")
        self.assertEqual(code, 0, err)
        self.assertIn("from `packages` and `requires`", out)
        self.assertEqual(self.data(), {"requires": {}, "packages": {}})

    def test_a_name_that_only_requires_has(self):
        write_program(self.prog, {}, requires={"a": "0.1.0"})
        self.assertEqual(self.remove("a")[0], 0)
        self.assertEqual(self.data()["requires"], {})

    def test_an_unknown_name_is_refused_and_a_known_one_beside_it_stays(self):
        write_program(self.prog, {"a": entry("0.1.0", "ab" * 32, "a")})
        err = self.refused("a", "zlib")
        self.assertIn('no dependency "zlib"; it lists a.', err)

    def test_a_package_that_another_one_requires_is_refused(self):
        self.chain()
        err = self.refused("ascii", "--archives", str(self.cache))
        self.assertIn("ascii is required by http", err)

    def test_both_together_are_removed(self):
        self.chain()
        code, _, err = self.remove("ascii", "http", "--archives", str(self.cache))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.data()["packages"], {})

    def test_an_optional_requirement_holds_nothing_back(self):
        """`b` builds without `tiny` as long as no feature asks for it, and "is required by" was not true."""
        write_program(self.prog, {"tiny": self.packed("tiny"), "b": self.packed("b", self.OPTIONAL)})
        code, out, err = self.remove("tiny", "--archives", str(self.cache))
        self.assertEqual(code, 0, err)
        self.assertIn("note: tiny is an optional requirement of b: a build with a feature", out)
        self.assertEqual(list(self.data()["packages"]), ["b"])

    def test_a_requirement_with_no_version_holds_a_package_back(self):
        """A lock file has no place for one, and the next build stopped."""
        for value in ({}, {"features": ["x"]}, {"optional": False}):
            with self.subTest(value):
                write_program(self.prog, {"tiny": self.packed("tiny"), "b": self.packed("b", {"tiny": value})})
                self.assertIn("tiny is required by b", self.refused("tiny", "--archives", str(self.cache)))

    def with_features(self, up="../", **others):
        """The entries of `b`, `tiny` and OTHERS, UP from the program: the feature `y` of `b` turns on `x`, which needs `tiny`."""
        packages = dict(others, tiny={}, b={"requires": self.OPTIONAL, "features": {"x": ["dep:tiny"], "y": ["x"]}})
        for name, more in packages.items():
            (self.dir / name / "src").mkdir(parents=True)
            (self.dir / name / "src/lib.rt").write_text("pub fn f() {}\n", encoding="utf-8")
            write_program(self.dir / name, {}, name=name, version="0.1.0", crates={name: {"path": ".", "deps": []}}, **more)
        return {name: {"version": "0.1.0", "path": up + name} for name in packages}

    def test_a_feature_that_is_on_in_every_build_holds_its_package(self):
        """An optional requirement is needed where the program asks for a feature that uses it: the package went with
        a note, `lock` said yes to what was left, and every build stopped."""
        crates = {"path": ".", "deps": []}
        listed = self.with_features()
        (self.prog / "src").mkdir()
        (self.prog / "src/lib.rt").write_text("pub fn f() {}\n", encoding="utf-8")
        plain, asks = {"b": "0.1.0"}, {"b": {"version": "0.1.0", "features": ["y"]}}
        for requires, features, holds in ((plain, {}, False), (asks, {}, True), (plain, {"default": ["b/x"]}, True),
                                          (plain, {"more": ["b/x"]}, False)):
            with self.subTest(requires=requires, features=features):
                about = {"name": "prog", "version": "0.1.0", "crates": {"prog": crates}, "features": features}
                write_program(self.prog, listed, requires, **about)
                self.assertEqual(self.run_in(self.prog, "lock")[0], 0)
                if holds:
                    self.assertIn("the package `b` needs package `tiny`", self.refused("tiny"))
                else:
                    self.assertEqual(self.remove("tiny")[0], 0)
                write_program(self.prog, {"b": listed["b"]}, requires, **about)
                for argv in (("lock",), ("lock", "--locked")):
                    code, _, err = self.run_in(self.prog, *argv)
                    self.assertEqual((code, "needs package `tiny`" in err), (1, True) if holds else (0, False), err)

    def test_what_a_default_feature_names_is_not_removed(self):
        about = {"name": "prog", "version": "0.1.0", "crates": {"prog": {"path": "."}}}
        for default in (["b/x"], ["dep:b"]):
            with self.subTest(default):
                write_program(self.prog, {"b": self.packed("b")}, {"b": {"version": "0.1.0", "optional": default[0] == "dep:b"}},
                              features={"default": default}, **about)
                self.assertIn("feature `default` of package `prog` names `%s`" % default[0],
                              self.refused("b", "--archives", str(self.cache)))

    def test_what_a_package_may_use_is_not_called_unused(self):
        for more, unused in (({}, True), ({"c": self.packed("c", self.OPTIONAL)}, False)):
            with self.subTest(unused=unused):
                write_program(self.prog, dict(more, tiny=self.packed("tiny"), b=self.packed("b", self.OPTIONAL)))
                code, out, err = self.remove("b", "--archives", str(self.cache))
                self.assertEqual(code, 0, err)
                self.assertEqual("no listed package requires tiny any more" in out, unused, out)

    def test_two_packages_that_require_each_other_are_removed_together(self):
        write_program(self.prog, {"a": self.packed("a", {"b": "0.1.0"}),
                                  "b": self.packed("b", {"a": "0.1.0"})})
        self.assertIn("a is required by b", self.refused("a", "--archives", str(self.cache)))
        self.assertEqual(self.remove("a", "b", "--archives", str(self.cache))[0], 0)
        self.assertEqual(self.data()["packages"], {})

    def test_a_kept_package_keeps_what_it_requires(self):
        # top (stays) requires mid, and mid requires low: neither of the two can go.
        write_program(self.prog, {"low": self.packed("low"),
                                  "mid": self.packed("mid", {"low": "0.1.0"}),
                                  "top": self.packed("top", {"mid": "0.1.0"})})
        err = self.refused("low", "mid", "--archives", str(self.cache))
        self.assertIn("low is required by mid", err)
        self.assertIn("mid is required by top", err)

    def test_a_needed_package_in_requires_loses_only_that_line(self):
        self.chain(requires={"ascii": "0.1.0", "http": "0.1.0"})
        code, out, err = self.remove("ascii", "--archives", str(self.cache))
        self.assertEqual(code, 0, err)
        self.assertIn("it stays in `packages`: http requires it", out)
        self.assertEqual(self.data()["requires"], {"http": "0.1.0"})
        self.assertEqual(sorted(self.data()["packages"]), ["ascii", "http"])

    def test_what_nothing_requires_any_more_is_named_and_kept(self):
        self.chain()
        code, out, err = self.remove("http", "--archives", str(self.cache))
        self.assertEqual(code, 0, err)
        self.assertIn("no listed package requires ascii any more", out)
        self.assertEqual(list(self.data()["packages"]), ["ascii"])

    def test_the_lock_file_says_what_an_absent_archive_requires(self):
        self.chain()
        self.assertEqual(self.run_in(self.prog, "lock", "--offline", "--archives",
                                     str(self.cache))[0], 0)
        lock = (self.prog / "Rattle.lock.json").read_bytes()
        self.assertIn("ascii is required by http", self.refused("ascii"))
        code, out, err = self.remove("http")
        self.assertEqual(code, 0, err)
        self.assertIn("run `cargo rattle lock`", out)
        self.assertEqual((self.prog / "Rattle.lock.json").read_bytes(), lock)

    def test_a_lock_about_another_archive_is_not_believed(self):
        self.chain()
        self.run_in(self.prog, "lock", "--offline", "--archives", str(self.cache))
        data = self.data()
        data["packages"]["http"]["sha256"] = "ef" * 32
        write_program(self.prog, data["packages"])
        code, out, err = self.remove("ascii")
        self.assertEqual(code, 0, err)
        self.assertIn("warning: what http requires is not known here", out)

    def test_a_path_package_is_read_from_its_folder(self):
        lib = self.dir / "lib"
        lib.mkdir()
        (lib / "Rattle.json").write_text(json.dumps(
            {"name": "lib", "version": "0.1.0", "crates": {"lib": {"path": "."}},
             "requires": {"ascii": "0.1.0"}}), encoding="utf-8")
        write_program(self.prog, {"ascii": entry("0.1.0", "ab" * 32, "ascii"),
                                  "lib": {"version": "0.1.0", "path": "../lib"}})
        self.assertIn("ascii is required by lib", self.refused("ascii"))

    def test_the_own_packages_of_a_path_package_count_as_in_a_build(self):
        """`add --path` puts what a folder's own `packages` lists into the program's, and the folder's Rattle.json
        need not have `requires`. `remove` took it out again, and then every build stopped."""
        for name in ("tiny", "lib"):
            (self.dir / name).mkdir()
            write_program(self.dir / name, {} if name == "tiny" else {"tiny": {"version": "0.1.0", "path": "../tiny"}},
                          name=name, version="0.1.0", crates={name: {"path": "."}})
        write_program(self.prog, {}, name="prog", version="0.1.0", crates={"prog": {"path": "."}})
        code, _, err = self.run_in(self.prog, "add", "--path", "../lib")
        self.assertEqual((code, sorted(self.data()["packages"])), (0, ["lib", "tiny"]), err)
        self.assertIn("tiny is required by lib", self.refused("tiny"))
        self.assertEqual(self.remove("tiny", "lib")[0], 0)

    def test_dry_run_writes_nothing(self):
        write_program(self.prog, {"a": entry("0.1.0", "ab" * 32, "a")})
        before = (self.prog / "Rattle.json").read_bytes()
        code, out, _ = self.remove("a", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("removing a", out)
        self.assertIn("because of --dry-run", out)
        self.assertEqual((self.prog / "Rattle.json").read_bytes(), before)

    def test_no_manifest_and_no_name(self):
        code, _, err = self.remove("a")
        self.assertEqual(code, 1)
        self.assertIn("could not find `Rattle.json` in %s or any parent folder. " % self.prog.resolve(), err)
        self.assertIn("`cargo rattle new NAME` starts a package", err)
        self.assertEqual(list(self.prog.iterdir()), [])
        self.assertEqual(self.remove()[0], 2)

    def test_package_outside_a_workspace_has_to_be_this_one(self):
        write_program(self.prog, {"a": entry("0.1.0", "ab" * 32, "a")},
                      name="app", version="1.0.0")
        self.assertIn("is not in a workspace", self.refused("a", "-p", "other"))
        self.assertEqual(self.remove("a", "-p", "app")[0], 0)

    def workspace(self):
        root = self.dir / "ws"
        for member in ("one", "two"):
            (root / member).mkdir(parents=True)
            write_program(root / member, {"a": entry("0.1.0", "ab" * 32, "a")})
        (root / "Rattle.json").write_text('{"workspace": {"members": ["*"]}}', encoding="utf-8")
        return root

    def test_the_member_that_you_are_in_changes_and_no_other(self):
        root = self.workspace()
        code, _, err = self.remove("a", folder=root / "one")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.data(root / "one")["packages"], {})
        self.assertEqual(list(self.data(root / "two")["packages"]), ["a"])

    def two_members(self, one, two):
        """A workspace of two members with these `packages`; `two` requires tiny too."""
        root = self.dir / "ws"
        for member, packages, more in (("one", one, {}), ("two", two, {"requires": {"tiny": "0.1.0"}})):
            (root / member).mkdir(parents=True)
            write_program(root / member, packages, name=member, version="0.1.0", crates={}, **more)
        (root / "Rattle.json").write_text('{"workspace": {"members": ["one", "two"]}}', encoding="utf-8")
        return root

    def test_an_optional_requirement_of_another_member_holds_nothing_back(self):
        root = self.two_members({"tiny": self.packed("tiny")}, {})
        for value, code, words in ((self.OPTIONAL["tiny"], 0, 'tiny is an optional requirement of the member "two"'),
                                   ({}, 1, 'tiny is required by the member "two"')):
            with self.subTest(value):
                write_program(root / "two", {}, name="two", version="0.1.0", crates={}, requires={"tiny": value})
                got, out, err = self.remove("tiny", "--dry-run", folder=root / "one")
                self.assertEqual(got, code, out + err)
                self.assertIn(words, out + err)

    def lock_works(self, root):
        code, _, err = self.run_in(root, "lock", "--offline", "--archives", str(self.cache))
        self.assertEqual(code, 0, err)

    def test_an_entry_that_another_member_requires_stays(self):
        root = self.two_members({"tiny": self.packed("tiny")}, {})
        self.lock_works(root)
        for folder, argv in ((root, ("-p", "one")), (root / "one", ())):
            err = self.refused("tiny", *argv, folder=folder, file=root / "one" / "Rattle.json")
            self.assertIn('tiny is required by the member "two"', err)
        self.lock_works(root)
        write_program(root / "two", {}, name="two", version="0.1.0", crates={}, requires={})
        self.assertEqual(self.remove("tiny", "-p", "one", folder=root)[0], 0)
        self.assertEqual(self.data(root / "one")["packages"], {})
        self.lock_works(root)

    def test_an_entry_that_a_package_of_another_member_requires_stays(self):
        root = self.two_members({"ascii": self.packed("ascii"), "tiny": self.packed("tiny")},
                                {"http": self.packed("http", {"ascii": "0.1.0"})})
        self.lock_works(root)
        file = root / "one" / "Rattle.json"
        words = 'ascii is required by http (which the member "two" lists)'
        self.assertIn(words, self.refused("ascii", "--archives", str(self.cache), folder=root / "one", file=file))
        self.assertIn(words, self.refused("ascii", folder=root / "one", file=file))  # from the lock
        self.lock_works(root)

    def test_a_package_that_goes_here_and_stays_in_another_member_still_needs_its_own(self):
        http = self.packed("http", {"ascii": "0.1.0"})
        root = self.two_members({"http": http, "ascii": self.packed("ascii"), "tiny": self.packed("tiny")},
                                {"http": http})
        self.lock_works(root)
        err = self.refused("http", "ascii", folder=root / "one", file=root / "one" / "Rattle.json")
        self.assertIn('ascii is required by http (which the member "two" lists)', err)
        self.assertEqual(self.remove("http", folder=root / "one")[0], 0)
        self.lock_works(root)

    def test_a_feature_holds_what_a_member_lists_and_what_the_lock_needs(self):
        """All members have one lock, but the build of a member takes the `packages` of that member alone."""
        broken = {"features": {"default": ["gone"]}}
        listed = self.with_features("../../", a={"requires": {"z": "0.1.0"}}, c={}, z=broken)
        root = self.two_members({}, {})
        asks, tiny = {"b": {"version": "0.1.0", "features": ["y"]}}, "the package `b` needs package `tiny`"
        for one, two, removes, holds in (
                ((["b", "tiny"], asks), (["tiny"], {}), ("one", "tiny"), tiny),
                ((["b", "tiny"], asks), (["tiny"], {}), ("two", "tiny"), None),
                ((["b"], asks), (["tiny"], {}), ("two", "tiny"), tiny),
                # no build takes `one` before either, for another reason, but `lock` takes both
                ((["b", "tiny"], dict(asks, c="0.1.0")), (["c"], {}), ("one", "tiny"), tiny),
                # `two` stops for this already; `one` does not, as long as only the optional `a` needs `z`
                ((["a", "z"], {"a": {"version": "0.1.0", "optional": True}}), (["z"], {"z": "0.1.0"}), ("one", "a"), "`gone`")):
            with self.subTest(one=one, two=two, removes=removes):
                for name, (names, requires) in (("one", one), ("two", two)):
                    write_program(root / name, {n: listed[n] for n in names}, requires, name=name, version="0.1.0",
                                  crates={name: {"path": "."}})
                self.assertEqual(self.run_in(root, "lock")[0], 1 if holds == "`gone`" else 0)
                if holds:
                    self.assertIn(holds, self.refused("-p", *removes, folder=root, file=root / removes[0] / "Rattle.json"))
                else:
                    self.assertEqual(self.remove("-p", *removes, folder=root)[0], 0)

    def test_what_a_member_lacks_already_hides_nothing_and_holds_nothing(self):
        """A member may require what only another one lists: `lock` takes that, and its own build stops. That build says one
        reason, which hid what `remove` broke, and once it was gone the next one was held against `remove`."""
        listed = self.with_features("../../")
        (self.dir / "c").mkdir()
        write_program(self.dir / "c", {}, {"tiny": "0.1.0"}, name="c", version="0.1.0", crates={"c": {"path": ".", "deps": []}})
        listed["c"] = {"version": "0.1.0", "path": "../../c"}
        root = self.two_members({}, {})
        asks = {"b": {"version": "0.1.0", "features": ["y"]}}
        for one, requires, features, two, name, holds in (
                (["tiny"], {"b": "0.1.0", **self.OPTIONAL}, {"default": ["dep:tiny"]}, ["b"], "tiny", True),
                (["b", "c"], asks, {}, ["tiny"], "b", False), (["b", "c"], asks, {}, ["tiny"], "c", False)):
            with self.subTest(one=one, name=name):
                for member, names, more in (("one", one, {"requires": requires, "features": features}), ("two", two, {})):
                    write_program(root / member, {n: listed[n] for n in names}, name=member, version="0.1.0",
                                  crates={member: {"path": "."}}, **more)
                self.assertEqual(self.run_in(root, "lock")[0], 0)
                if holds:
                    self.assertIn("names `dep:tiny`", self.refused("-p", "one", name, folder=root, file=root / "one/Rattle.json"))
                else:
                    self.assertEqual(self.remove("-p", "one", name, folder=root)[0], 0)
                    self.assertEqual(self.run_in(root, "lock")[0], 0)

    def test_an_entry_that_the_other_member_lists_itself_goes(self):
        tiny = self.packed("tiny")
        root = self.two_members({"tiny": tiny}, {"tiny": tiny})
        code, out, err = self.remove("tiny", "-p", "one", folder=root)
        self.assertEqual(code, 0, err)
        self.assertNotIn("warning", out)
        self.assertEqual(self.data(root / "one")["packages"], {})
        self.lock_works(root)

    def test_what_another_member_needs_loses_only_the_requires_line(self):
        root = self.two_members({"tiny": self.packed("tiny")}, {})
        write_program(root / "one", self.data(root / "one")["packages"], name="one", version="0.1.0",
                      crates={}, requires={"tiny": "0.1.0"})
        code, out, err = self.remove("tiny", folder=root / "one")
        self.assertEqual(code, 0, err)
        self.assertIn('it stays in `packages`: the member "two" requires it', out)
        self.assertEqual((self.data(root / "one")["requires"], list(self.data(root / "one")["packages"])),
                         ({}, ["tiny"]))
        self.lock_works(root)

    def test_what_another_member_needs_is_not_suggested_for_removal(self):
        root = self.two_members({"tiny": self.packed("tiny"), "ascii": self.packed("ascii"),
                                 "http": self.packed("http", {"tiny": "0.1.0", "ascii": "0.1.0"})}, {})
        code, out, err = self.remove("http", "--archives", str(self.cache), folder=root / "one")
        self.assertEqual(code, 0, err)
        self.assertIn("no listed package requires ascii any more", out)
        self.lock_works(root)

    def test_a_package_of_another_member_that_is_not_here_is_named(self):
        root = self.two_members({"ascii": self.packed("ascii"), "tiny": self.packed("tiny")},
                                {"csv": entry("0.1.0", "ab" * 32, "csv")})
        code, out, err = self.remove("ascii", "--archives", str(self.cache), folder=root / "one")
        self.assertEqual(code, 0, err)
        self.assertIn("warning: what csv requires is not known here", out)

    def test_the_root_needs_a_member(self):
        root = self.workspace()
        file = root / "one" / "Rattle.json"
        self.assertIn("name the member", self.refused("a", folder=root, file=file))
        self.assertIn('no member "three"', self.refused("a", "-p", "three", folder=root, file=file))
        code, out, err = self.remove("a", "-p", "two", folder=root)
        self.assertEqual(code, 0, err)
        self.assertIn("wrote two/Rattle.json", out)
        self.assertEqual(self.data(root / "two")["packages"], {})
        self.assertEqual(list(self.data(root / "one")["packages"]), ["a"])


if __name__ == "__main__":
    unittest.main()
