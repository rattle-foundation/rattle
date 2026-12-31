# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""What a package that a program takes `requires`: `cargo rattle` and rattle/bazel/crates.bzl take and refuse the same."""

import argparse
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from test_cargo_rattle import cargo_rattle

FROM, OTHER = "github.com/someone/base", "github.com/other/base"
BZL = Path(__file__).resolve().parents[3] / "rattle" / "bazel" / "crates.bzl"


class Fail(Exception):
    pass


def fail(message):
    raise Fail(message)


class Anything:
    def __getattr__(self, name):
        return lambda *args, **kwargs: None


def bazel():
    """The functions of crates.bzl, run as Python: they use nothing that Python reads otherwise but `.elems()`."""
    names = {dict: "dict", list: "list", str: "string", bool: "bool", int: "int"}
    scope = {"fail": fail, "attr": Anything(), "type": lambda value: names.get(value.__class__),
             "repository_rule": lambda **kwargs: None, "module_extension": lambda **kwargs: None,
             "tag_class": lambda **kwargs: None, "Label": lambda text: text}
    exec(BZL.read_text(encoding="utf-8").replace(".elems()", ""), scope)
    return scope


def url(version="0.1.0", **more):
    return {"version": version, "url": "https://a.test/base.zip", "sha256": "1" * 64, **more}


def path(version="0.1.0", **more):
    return {"version": version, "path": "../base", **more}


ASK = "0.1.0"
BOTH = {"version": "0.1.0", "from": FROM}
# name: (what `larger` requires, what `second` requires or None, the program's entry of base or None, a part of the
# refusal of both tools, or None where both take it)
CASES = {
    "met": (ASK, None, path(), None),
    "a compatible later one": (ASK, None, path("0.1.7"), None),
    "missing": (ASK, None, None, "base"),
    "too old": (ASK, None, path("0.0.9"), "0.1.0"),
    "of another line": (ASK, None, path("0.2.0"), "0.2.0"),
    "two that do not agree": (ASK, "0.2.0", path("0.2.0"), "0.1.0"),
    "two that agree": (ASK, "0.1.1", path("0.1.1"), None),
    "two addresses": (BOTH, {"version": "0.1.0", "from": OTHER}, path(), "A program has one package of a name"),
    "an entry of another address": (BOTH, None, path(**{"from": OTHER}), OTHER),
    "a url entry without from": (BOTH, None, url(), "has it by a `url` without `from`"),
    "a url entry with it": (BOTH, None, url(**{"from": FROM}), None),
    "a path entry without from": (BOTH, None, path(), None),
    "an object without from": ({"version": "0.1.0"}, None, path(), "needs `from`"),
    "an empty object": ({}, None, path(), "needs"),
    "Cargo's form": ("^0.1", None, path(), "version of three numbers"),
    "a key that nothing reads": ({**BOTH, "url": "x"}, None, path(), "unknown key `url`"),
    "an address with a protocol": ({"version": "0.1.0", "from": "https://" + FROM}, None, path(), "protocol"),
}


def packages(larger, second, entry):
    """The manifests of the packages, and the program's `packages`."""
    manifests = {"larger": {"name": "larger", "version": "0.1.0", "crates": {"larger": {"path": "."}},
                            "requires": {"base": larger}}}
    if second is not None:
        manifests["second"] = {"name": "second", "version": "0.1.0", "crates": {"second": {"path": "."}},
                               "requires": {"base": second}}
    listed = {name: {"version": "0.1.0", "path": "../" + name} for name in manifests}
    if entry is not None:
        listed["base"] = entry
        manifests["base"] = {"name": "base", "version": entry["version"], "crates": {"base": {"path": "."}}}
    return manifests, listed


class AsBazel(unittest.TestCase):
    def bazel_says(self, manifests, listed):
        scope = bazel()
        versions = {name: entry["version"] for name, entry in listed.items()}
        froms = {name: entry["from"] for name, entry in listed.items() if "from" in entry}
        unnamed = [name for name, entry in listed.items() if "url" in entry and "from" not in entry]
        try:
            for name, manifest in sorted(manifests.items()):
                scope["_requires"](name, manifest, versions, froms, unnamed, "Rattle.json")
                others = {it: scope["_required_froms"](m) for it, m in manifests.items() if it != name}
                scope["_check_one_project"](name, scope["_required_froms"](manifest), others)
        except (Fail, KeyError) as error:  # a key that is not there stops a Starlark build too
            return str(error)

    def cargo_says(self, manifests, listed):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, manifest in manifests.items():
                (root / name / "src").mkdir(parents=True)
                (root / name / "Rattle.json").write_text(json.dumps(manifest), encoding="utf-8")
                (root / name / "src/lib.rt").write_text("pub fn f() {}\n", encoding="utf-8")
            entries = {name: {"version": e["version"], "path": "../" + name, **({"from": e["from"]} if "from" in e else {})}
                       if "path" in e else e for name, e in listed.items()}
            if "url" in entries.get("base", {}):
                entries["base"] = self.fetched(root, entries["base"])
            (root / "app/src").mkdir(parents=True)
            (root / "app/Rattle.json").write_text(json.dumps(
                {"name": "app", "version": "0.1.0", "crates": {"app": {"path": "."}}, "packages": entries}),
                encoding="utf-8")
            (root / "app/src/main.rt").write_text("fn main() {}\n", encoding="utf-8")
            args = argparse.Namespace(manifest_path=str(root / "app/Rattle.json"), features=None, all_features=False,
                                      no_default_features=False, offline=True, locked=False, quiet=True)
            said = io.StringIO()
            try:
                with contextlib.redirect_stderr(said), contextlib.redirect_stdout(said):
                    cargo_rattle.load_project(args)
            except SystemExit as error:
                return said.getvalue() + str(error.code)

    def fetched(self, root, entry):
        """The entry as one whose archive is here, as a `file:` url."""
        import hashlib
        import zipfile
        top = "base-%s" % entry["version"]
        archive = root / (top + ".zip")
        with zipfile.ZipFile(archive, "w") as z:
            for name in ("Rattle.json", "src/lib.rt"):
                z.write(root / "base" / name, top + "/" + name)
        return {**entry, "url": archive.as_uri(), "sha256": hashlib.sha256(archive.read_bytes()).hexdigest()}

    def test_each_case(self):
        for name, (larger, second, entry, part) in CASES.items():
            with self.subTest(name):
                manifests, listed = packages(larger, second, entry)
                ours, theirs = self.cargo_says(manifests, listed), self.bazel_says(manifests, listed)
                if part is None:
                    self.assertEqual((ours, theirs), (None, None))
                else:
                    self.assertIsNotNone(ours, "cargo rattle takes it, and Bazel says: %s" % theirs)
                    self.assertIsNotNone(theirs, "Bazel takes it, and cargo rattle says: %s" % ours)
                    self.assertIn(part, ours)
                    self.assertIn(part, theirs)

    def only_larger(self, requires):
        manifests = {"larger": {"name": "larger", "version": "0.1.0", "crates": {"larger": {"path": "."}},
                                "requires": requires}}
        listed = {"larger": {"version": "0.1.0", "path": "../larger"}}
        return self.bazel_says(manifests, listed), self.cargo_says(manifests, listed)

    def test_requires_that_is_null_is_refused_by_both(self):
        bazel_said, cargo_said = self.only_larger(None)
        self.assertIn("has to be an object", str(bazel_said))
        self.assertIn("has to be an object", str(cargo_said))

    def test_the_program_is_no_requirement_of_its_packages(self):
        bazel_said, cargo_said = self.only_larger({"app": "0.1.0"})
        self.assertIn("app", str(bazel_said))
        self.assertIn("the name of this program", str(cargo_said))

    def test_a_package_does_not_require_itself(self):
        manifests, listed = packages(ASK, None, path())
        manifests["larger"]["requires"] = {"larger": "0.1.0"}
        self.assertIn("has to name other packages", self.cargo_says(manifests, listed))
        self.assertIn("has to name other packages", self.bazel_says(manifests, listed))


if __name__ == "__main__":
    unittest.main()
