#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Every part of the Rust toolchain that Bazel downloads for a Linux, Mac or Windows host is checked by its
sha256: python3 -B rattle/bazel/test_toolchain_sums.py"""

import re
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "MODULE.bazel"
PARTS = ("cargo", "clippy", "llvm-tools", "rust-std", "rustc", "rustfmt")
HOSTS = ("aarch64-unknown-linux-gnu", "x86_64-unknown-linux-gnu", "aarch64-apple-darwin", "x86_64-apple-darwin",
         "aarch64-pc-windows-msvc", "x86_64-pc-windows-msvc")


class Sums(unittest.TestCase):
    def test_every_part_has_its_sum_for_every_host(self):
        text = MODULE.read_text(encoding="utf-8")
        date, = re.findall(r'versions = \["nightly/([0-9-]+)"\]', text)
        sums = dict(re.findall(r'"([^"\s]+\.tar\.gz)": "([0-9a-f]{64})"', text))
        missing = [name for host in HOSTS for part in PARTS
                   if (name := f"{date}/{part}-nightly-{host}.tar.gz") not in sums]
        self.assertEqual(missing, [])
        self.assertEqual(len(set(sums.values())), len(sums), "one sum stands for two files")


if __name__ == "__main__":
    unittest.main()
