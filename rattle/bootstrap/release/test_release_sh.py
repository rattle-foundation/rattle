#!/usr/bin/env python3
# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""release.sh packs only a compiler that says it is of the commit that BUILD-INFO.md names.

It runs in a small Git repository in a temporary folder, with stand-ins for the compiler and for make-std.sh. Needs bash and git."""

import hashlib
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
OTHER = "1" * 40


class Release(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="release-sh-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        scripts = self.root / "rattle" / "bootstrap"
        (scripts / "release").mkdir(parents=True)
        shutil.copy(HERE.parent / "release.sh", scripts)
        for name in ("build.sh", "hello-linux.rt", "README-linux.md", "pack.py"):
            shutil.copy(HERE / name, scripts / "release")
        (scripts / "release" / "make-std.sh").write_text('mkdir -p "$2" && echo stand-in > "$2/std.rti"\n')
        (self.root / "LICENSE").write_text("license\n")
        (self.root / "NOTICE").write_text("notice\n")
        (self.root / "rattle" / ".gitignore").write_text("/build\n")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "commit", "-q", "-m", "t")
        self.commit = self.git("rev-parse", "HEAD").strip()
        (self.root / "rattle" / "build" / "notices").mkdir(parents=True)
        self.out = self.root / "out"

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True, text=True).stdout

    def release(self, compiler_commit, holds="", **env):
        compiler = self.root / "rattle" / "build" / "rattle"
        compiler.write_text(f"#!/bin/sh\necho 'rattle 0.0.0 (commit {compiler_commit}, target x86_64-unknown-linux-gnu)'\n{holds}")
        compiler.chmod(0o755)
        env = {"PATH": os.environ["PATH"], "HOME": str(self.root), "ROUNDS": "1"} | env
        return subprocess.run(["bash", str(self.root / "rattle/bootstrap/release.sh"), "--out", str(self.out)], env=env, capture_output=True, text=True)

    def info(self):
        with tarfile.open(self.out / "rattle-x86_64-linux.tar.gz") as packed:
            return packed.extractfile("rattle-x86_64-linux/BUILD-INFO.md").read().decode()

    def test_the_compiler_of_this_commit_is_packed(self):
        done = self.release(self.commit)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"commit `{self.commit}`", self.info())
        self.assertIn("with no patch", self.info())

    def test_license_paths_are_kept_literal_in_the_archive_and_checksums(self):
        name = "proofs/chapter\nnotes/LICENSE-example"
        content = b"example license\n"
        license_file = self.root / name
        license_file.parent.mkdir(parents=True)
        license_file.write_bytes(content)
        (self.root / "LICENSE-link").symlink_to("LICENSE")
        work = self.root / "rattle/build/test-release"
        done = self.release(self.commit, WORK=str(work), ROUNDS="2")
        self.assertEqual(done.returncode, 0, done.stderr)
        package = "rattle-x86_64-linux"
        with tarfile.open(self.out / f"{package}.tar.gz") as packed:
            self.assertEqual(packed.extractfile(f"{package}/licenses/{name}").read(), content)
            # Links were never taken: this holds the selection to that.
            self.assertNotIn(f"{package}/licenses/LICENSE-link", packed.getnames())
            escaped = name.replace("\n", r"\n")
            entry = f"\\{hashlib.sha256(content).hexdigest()} *licenses/{escaped}"
            for manifest in ("SHA256SUMS", "BUILD-INFO.md"):
                self.assertIn(entry, packed.extractfile(f"{package}/{manifest}").read().decode().splitlines())

    def test_a_top_level_notice_symlink_is_refused(self):
        notice = self.root / "NOTICE"
        notice.unlink()
        notice.symlink_to("LICENSE")
        done = self.release(self.commit, COMMIT=self.commit)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("NOTICE must be a regular file in the checkout", done.stderr)
        self.assertEqual(list(self.out.glob("*")), [])

    def test_a_compiler_of_another_tree_is_refused(self):
        for says in (OTHER, self.commit + "-dirty", self.commit[:12], "unknown"):
            with self.subTest(says=says):
                done = self.release(says)
                self.assertNotEqual(done.returncode, 0, done.stdout)
                self.assertIn(says, done.stderr)
                self.assertEqual(list(self.out.glob("*")), [])

    def test_a_compiler_with_the_development_image_is_refused(self):
        done = self.release(self.commit, holds="# AnTT's development image\n")
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn("AnTT's development image", done.stderr)
        self.assertEqual(list(self.out.glob("*")), [])

    def test_a_commit_that_was_only_named_is_not_said_to_have_no_patch(self):
        with (self.root / "NOTICE").open("a") as file:
            file.write("a change that is not committed\n")
        self.assertNotEqual(self.release(self.commit).returncode, 0)
        done = self.release(self.commit, COMMIT=self.commit)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("with no patch", self.info())
        self.assertNotEqual(self.release(self.commit, COMMIT=OTHER).returncode, 0)

    def test_the_scripts_that_build_info_names_exist(self):
        named = set(re.findall(r"\brattle/bootstrap[\w/.-]*\.sh", (HERE.parent / "release.sh").read_text(encoding="utf-8")))
        self.assertTrue(named)
        self.assertEqual([name for name in sorted(named) if not (ROOT / name).is_file()], [])


if __name__ == "__main__":
    unittest.main()
