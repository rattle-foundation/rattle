# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""A few seeds of the comparison with Cargo (compare_features.py, compare_versions.py), where `cargo` is found. Nothing is
compiled and no connection is opened.

Run: python3 -m unittest discover -s tests -p test_against_cargo.py -v
"""
import shutil
import tempfile
import unittest
from pathlib import Path

import compare_features
import compare_versions
import test_cargo_rattle  # noqa: F401 (it takes the color settings of the caller away, for cargo too)


@unittest.skipUnless(shutil.which("cargo"), "needs cargo")
class AgainstCargo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name).resolve()

    def features(self, seeds, *how):
        for seed in seeds:
            for kind, _seed, flags, cargo, rattle in compare_features.one((self.out, seed, how)):
                self.assertNotEqual(kind, "differ", "seed %d %s %s: cargo %s, rattle %s" % (seed, how, flags, cargo, rattle))

    def test_the_same_packages_and_features_are_on(self):
        self.features(range(1, 9))
        self.features(range(1, 5), "--listed")
        self.features([19, 29, 37], "--workspace")
        self.features(range(1, 5), "--dev")

    def test_the_same_versions_are_chosen(self):
        for seed in [*range(1, 9), 11, 65]:
            for found in compare_versions.one((self.out, seed)):
                said = found.get("text", "")
                on_purpose = found["kind"] in ("older than cargo", "other than cargo") \
                    and "within bounds" in said
                self.assertTrue(on_purpose, found)


if __name__ == "__main__":
    unittest.main()
