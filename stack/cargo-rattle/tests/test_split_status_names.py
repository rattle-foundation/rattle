# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""Split source-module names used by proof status, without a compiler."""
import json
import tempfile
import unittest
from pathlib import Path
from test_cargo_rattle import cargo_rattle

class SplitNames(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.theorem = Path(tmp.name) / "app.theorem"
        self.root = cargo_rattle._exports_of(self.theorem)
        self.root.parent.mkdir()
        self.own = self.root.stem + ".piece'"

    def use(self, name, piece=0, public=True):
        return {"spelling": name, "pub": public, "of": self.own + str(piece) + "." + name}

    def write(self, exports=(), uses=()):
        self.root.write_bytes(b"--@ interface " + json.dumps({
            "exports": [{"spelling": n} for n in exports], "uses": list(uses)}).encode() + b"\n")

    def test_dedup_and_scope(self):
        self.write(["z"], [self.use("a", 3), self.use("a", 3), self.use("z"),
                           self.use("private", public=False),
                           {"spelling": "other", "pub": True, "of": "Rattle-other-crate-src.piece'3.other"},
                           {"spelling": "malformed", "pub": True, "of": self.own + "3x.malformed"}])
        self.assertEqual(cargo_rattle._named_functions(self.theorem, pieces=True), ["a", "z"])
        self.assertEqual(cargo_rattle._named_functions(self.theorem), ["z"])

    def test_kept_root_is_name_authority(self):
        self.write(uses=[self.use("good", 7)])
        # A verified --proved record may retain only the root. Raw piece contents are not name authority.
        self.assertEqual(cargo_rattle._named_functions(self.theorem, pieces=True), ["good"])
        (self.root.parent / (self.own + "7.oantt")).write_bytes(b"corrupt")
        (self.root.parent / (self.own + "9.oantt")).write_bytes(b'--@ interface {"exports":[{"spelling":"stray"}]}\n')
        self.assertEqual(cargo_rattle._named_functions(self.theorem, pieces=True), ["good"])
        self.root.unlink()
        self.assertIsNone(cargo_rattle._named_functions(self.theorem, pieces=True))

    def test_corrupt_root(self):
        for content in (b'--@ interface {', b'--@ interface {"exports":{}}',
                        b'--@ interface {"exports":[],"uses":{}}',
                        b'--@ interface {"exports":[{"spelling":5}]}'):
            with self.subTest(content=content):
                self.root.write_bytes(content + b"\n")
                self.assertIsNone(cargo_rattle._named_functions(self.theorem, pieces=True))

    def test_test_theorem_uses_crate_name(self):
        self.assertEqual(cargo_rattle._exports_of(self.theorem.with_name("app.tests.theorem")).name, self.root.name)
