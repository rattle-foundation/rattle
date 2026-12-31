# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Moving a Bazel project to cargo rattle must not silently change what is to be proved."""

import json
import os
import tempfile
import unittest
from pathlib import Path

from test_cargo_rattle import _cwd, run_cargo_rattle

LOAD = 'load("@rattle//bazel:rules.bzl", "rattle_library", "rattle_binary")\n'


class ImportBazel(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "my-drawing"
        self.manifest = self.root / "Rattle.json"

    def put(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def library(self, folder, rule):
        self.put(folder + "/src/lib.rt", "pub fn f() {}\n")
        self.put(folder + "/BUILD.bazel", LOAD + rule)

    def preview(self):
        with _cwd(self.root):
            code, out, err = run_cargo_rattle("import-bazel", "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertFalse(self.manifest.exists())
        return json.loads(out)["crates"], err

    def test_a_keyword_also_excludes_its_clients_but_not_its_neighbours(self):
        self.library("word", 'rattle_library(name="match")')
        self.library("draw", 'rattle_library(name="draw", deps=["//word:match"])')
        self.library("keep", 'rattle_library(name="matches")')
        crates, err = self.preview()
        self.assertEqual(set(crates), {"matches"}, err)
        self.assertIn("//word:match: `match` is a keyword of the language", err)
        self.assertIn("//draw:draw: //word:match is not an imported library", err)

    def test_program_library_and_proofs_stay_where_they_are(self):
        self.put("BUILD.bazel", LOAD + '''
# rattle_binary(name = "comment")
rattle_binary(name = "draw", deps = [
    "//shape", "//crates/point:coord", "@rattle//library/std:std",
])
''')
        self.put("src/main.rt", "fn main() {}\n")
        self.put("proofs/Lib.antt", "-- keep my proof\n")
        self.library("shape", 'rattle_library(name="shape", deps=["//crates/point:coord"], proved=True)')
        self.put("crates/point/BUILD", '''load("@rattle//bazel:rules.bzl", lib = "rattle_library")
lib("coord", deps = ["@rattle//library/std"], root = "src/lib.rs", const_eval = True, threads = 2)
''')
        self.put("crates/point/src/lib.rs", "pub fn f() {}\n")
        self.library("other", 'rattle_library(name="shape")')
        self.put("other/MODULE.bazel", 'module(name="other")')

        def files():
            return {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

        before = files()
        expected = {"draw": {"path": ".", "deps": ["shape", "coord", "std"]},
                    "shape": {"path": "shape", "deps": ["coord"]},
                    "coord": {"path": "crates/point", "deps": ["std"], "const_eval": True, "threads": 2}}
        crates, err = self.preview()
        self.assertEqual(crates, expected)
        self.assertEqual([line.strip() for line in err.splitlines()],
                         ["Skipping %s: another Bazel project starts here" % (self.root / "other")])
        code, _, err = run_cargo_rattle("import-bazel", str(self.root))
        self.assertEqual(code, 0, err)
        self.assertEqual(files(), {**before, self.manifest: self.manifest.read_bytes()})
        self.assertEqual(json.loads(self.manifest.read_bytes()),
                         {"name": "my-drawing", "version": "0.1.0", "crates": expected})
        self.put("Rattle.json", "my own changes")
        code, _, err = run_cargo_rattle("import-bazel", str(self.root))
        self.assertEqual(code, 1, err)
        self.assertEqual(self.manifest.read_bytes(), b"my own changes")

    def test_no_weaker_contract_and_no_missing_edge_even_through_another_crate(self):
        self.library("safe", 'rattle_library(name="safe")')
        self.library("mid", 'rattle_library(name="mid", deps=["//base"])')
        self.library("top", 'rattle_library(name="top", deps=["//mid"])')
        for attr in ('unproved=["io"]', 'axioms=["Prim.Axiom.lem"]', 'crate_features=["serde"]',
                     'proved=False', 'srcs=[":generated"]', 'proofs=[]', 'specs=[]', 'root=":other.rt"',
                     'test_deps=["//safe"]', 'deps=select({"//conditions:default": []})',
                     'deps=["@rattle//compiler/driver"]', 'deps=["//elsewhere:safe"]',
                     'deps=["@rattle//library/std:other"]', 'deps=[":safe"]', 'threads=True'):
            with self.subTest(attr=attr):
                self.library("base", 'rattle_library(name="base", %s)' % attr)
                crates, err = self.preview()
                self.assertEqual(set(crates), {"safe"}, err)
                for target in ("base", "mid", "top"):
                    self.assertIn("//%s:%s:" % (target, target), err)
                self.assertIn(attr.split("=")[0] if not attr.startswith("deps=[") else attr[7:-2], err)

    def test_a_cycle_two_crates_of_one_name_and_a_program_are_not_libraries(self):
        for folder in ("a", "b"):
            self.library(folder, 'rattle_library(name="clash")')
        self.library("left", 'rattle_library(name="left", deps=["//right"])')
        self.library("right", 'rattle_library(name="right", deps=["//left"])')
        self.library("uses", 'rattle_library(name="uses", deps=["//a:clash"])')
        self.library("needs", 'rattle_library(name="needs", deps=["//:app"])')
        self.put("BUILD", LOAD + 'rattle_binary(name="app")')
        self.put("src/main.rt", "fn main() {}")
        crates, err = self.preview()
        self.assertEqual(set(crates), {"app"})
        self.assertIn("cycle", err)
        self.assertIn("//a:clash", err)
        self.assertIn("//b:clash", err)
        self.assertIn("//:app is not an imported library", err)

    def test_custom_rules_are_not_run_or_mistaken_for_rattles_own(self):
        self.put("BUILD.bazel", '''load(":custom.bzl", "rattle_library")
rattle_library(name="custom")
open("touched", "w").close()
''')
        self.put("src/lib.rt", "pub fn f() {}")
        self.library("ambiguous", 'rattle_library(name="both")')
        self.put("ambiguous/src/main.rt", "fn main() {}")
        self.put("bad/BUILD.bazel", LOAD + "rattle_binary(")
        with _cwd(self.root):
            code, _, err = run_cargo_rattle("import-bazel")
        self.assertEqual(code, 1, err)
        for text in ("//:custom", "//ambiguous:both", str(self.root / "bad" / "BUILD.bazel")):
            self.assertIn(text, err)
        self.assertFalse((self.root / "touched").exists())
        self.assertFalse(self.manifest.exists())

    def test_a_target_with_a_reserved_crate_name_is_skipped(self):
        self.library("valid", 'rattle_library(name="use_tools")')
        self.library("other", 'rattle_library(name="use")')
        crates, err = self.preview()
        self.assertEqual(set(crates), {"use_tools"})
        self.assertIn("//other:use", err)

    def test_a_package_in_a_folder_called_target_is_named(self):
        self.library("real", 'rattle_library(name="real")')
        self.library("tools/target", 'rattle_library(name="hidden")')
        self.library("target/sub", 'rattle_library(name="deeper")')
        crates, err = self.preview()
        self.assertEqual(set(crates), {"real"})
        self.assertIn(str(self.root / "tools" / "target" / "BUILD.bazel"), err)
        self.assertIn(str(self.root / "target" / "sub" / "BUILD.bazel"), err)

    def test_only_what_bazel_builds_from_this_root_is_imported(self):
        self.library("real", 'rattle_library(name="real")')
        self.library("ignored/inner", 'rattle_library(name="vendored")')
        self.put(".bazelignore", "# vendored\nignored/\n")
        self.library("repo", 'rattle_library(name="elsewhere")')
        self.put("repo/REPO.bazel", "")
        self.assertEqual(set(self.preview()[0]), {"real"})
        self.put("MODULE.bazel", 'module(name="m")')
        code, _, err = run_cargo_rattle("import-bazel", "--dry-run", str(self.root / "real"))
        self.assertEqual(code, 1, err)
        self.assertIn("is inside the Bazel project at %s" % self.root, err)

    @unittest.skipIf(os.name == "nt", "making a link needs a privilege on Windows")
    def test_no_links_out_of_the_project_even_for_a_missing_destination(self):
        self.library("real", 'rattle_library(name="real")')
        (self.root / "other").symlink_to(self.root / "real", target_is_directory=True)
        crates, err = self.preview()
        self.assertEqual(set(crates), {"real"})
        self.assertIn("%s: a link to a folder is not followed" % (self.root / "other"), err)
        outside = self.root.parent / "outside"
        self.manifest.symlink_to(outside)
        code, _, err = run_cargo_rattle("import-bazel", str(self.root))
        self.assertEqual(code, 1, err)
        self.assertFalse(outside.exists())
        self.assertTrue(self.manifest.is_symlink())
