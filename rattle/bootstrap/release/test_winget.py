#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""Tests of winget.py. The hashes here are made up: no release is read."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import winget

HERE = Path(__file__).resolve().parent
TAG = "v0.1.0-preview.2"
HASH = "1" * 64
SUMS = f"{'2' * 64} *rattle-x86_64-linux.tar.xz\n{HASH} *rattle-x86_64-windows.zip\n{'3' * 64} *antt-x86_64-windows.zip\n"


class Winget(unittest.TestCase):
    def test_installer(self):
        text = winget.manifests(TAG, SUMS)["RattleFoundation.Rattle.installer.yaml"]
        for line in (
            "PackageVersion: 0.1.0-preview.2",
            "- RelativeFilePath: rattle-x86_64-windows\\cargo-rattle.exe",
            "- RelativeFilePath: rattle-x86_64-windows\\rattle.exe",
            "ArchiveBinariesDependOnPath: true",
            "  InstallerUrl: https://github.com/rattle-foundation/rattle/releases/download/v0.1.0-preview.2/rattle-x86_64-windows.zip",
            f"  InstallerSha256: {HASH}",
        ):
            self.assertIn(line, text.splitlines())

    def test_the_three_files_name_one_package_and_version(self):
        files = winget.manifests(TAG, SUMS)
        self.assertEqual(len(files), 3)
        for text in files.values():
            self.assertIn("\nPackageIdentifier: RattleFoundation.Rattle\nPackageVersion: 0.1.0-preview.2\n", text)

    def test_two_spaces_and_crlf(self):
        sums = f"{HASH}  rattle-x86_64-windows.zip\r\n"
        self.assertEqual(winget.zip_hash(sums), HASH)

    def test_bad_sums(self):
        line = f"{HASH} *rattle-x86_64-windows.zip\n"
        for sums in ("", f"{HASH} *antt-x86_64-windows.zip\n", line + line, "abc *rattle-x86_64-windows.zip\n"):
            with self.subTest(sums=sums), self.assertRaises(ValueError):
                winget.manifests(TAG, sums)

    def test_bad_tags(self):
        for tag in ("v0.1.0-preview.1", "0.1.0-preview.2", "main", "v0.1.0-preview.2/../x", "v\u0661.1.0"):
            with self.subTest(tag=tag), self.assertRaises(ValueError):
                winget.manifests(tag, SUMS)

    def test_the_names_are_those_of_the_package_layout(self):
        layout = (HERE.parents[1] / "docs" / "package-layout.md").read_text(encoding="utf-8")
        for name in (winget.ZIP, "cargo-rattle.exe", "rattle.exe", "rattle_host.dll"):
            self.assertIn(f"`{name}`", layout)
        self.assertIn(winget.ZIP, (HERE.parent / "release.sh").read_text(encoding="utf-8"))

    def test_command(self):
        with tempfile.TemporaryDirectory() as name:
            sums, out = Path(name) / "SHA256SUMS", Path(name) / "out"
            command = [sys.executable, "-B", str(HERE / "winget.py"), TAG, str(sums), str(out)]
            sums.write_text("", encoding="utf-8")
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 1)
            self.assertFalse(out.exists())
            sums.write_text(SUMS, encoding="utf-8")
            subprocess.run(command, check=True)
            written = {p.name: p.read_bytes().decode() for p in out.iterdir()}
            self.assertEqual(written, winget.manifests(TAG, SUMS))


if __name__ == "__main__":
    unittest.main()
