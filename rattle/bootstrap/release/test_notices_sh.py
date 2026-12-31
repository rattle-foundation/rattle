#!/usr/bin/env python3
# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""Runs ../notices.sh in a small tree in a temporary folder, with stand-ins for rustc and cargo. Needs bash and GNU tools."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent

RUSTC = """#!/bin/sh
[ "$1" = --print ] && echo "$TOOLCHAIN" || echo "rustc 1.0.0"
"""

CARGO = """#!/usr/bin/env bash
# The scratch package's one dependency: name = { version = "=x", .. }
line() { grep ' = {' "$SCRATCH" | head -1; }
while [ $# -gt 0 ]; do
  case $1 in
    fetch) : > Cargo.lock; exit ;;
    tree) echo "dep v1.0.0"; exit ;;
    metadata)
      while [ "$1" != --manifest-path ]; do shift; done
      SCRATCH=$2
      name=$(line | cut -d' ' -f1) version=$(line | sed -E 's/.*"=([^"]*)".*/\\1/')
      mkdir -p "$REGISTRY/$name-$version"
      echo 'license = "MIT"' > "$REGISTRY/$name-$version/Cargo.toml"
      echo "of $name" > "$REGISTRY/$name-$version/LICENSE"
      echo "{\\"manifest_path\\":\\"$REGISTRY/$name-$version/Cargo.toml\\"}"; exit ;;
  esac
  shift
done
"""


class Notices(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.root = self.tmp / "repo"
        for folder in ("rattle/bootstrap/image", "antt/third_party/one", "x86-model"):
            (self.root / folder).mkdir(parents=True)
        shutil.copy(HERE.parent / "notices.sh", self.root / "rattle/bootstrap")
        self.write(self.root / "rattle/bootstrap/notices.md", "TOOLCHAIN\n")
        self.write(self.root / "rattle/bootstrap/image/Cargo.toml", "[dependencies]\n[workspace]\n")
        for file in ("rattle/LICENSE", "antt/LICENSE", "antt/NOTICE.md", "antt/third_party/one/LICENSE", "x86-model/LICENSE"):
            self.write(self.root / file, file + "\n")
        doc = self.tmp / "toolchain/share/doc/rust"
        for file in ["COPYRIGHT-library.html"] + [f"licenses/{n}.txt" for n in
                     ("Apache-2.0", "BSD-2-Clause", "LLVM-exception", "MIT", "NCSA", "Unicode-3.0")]:
            self.write(doc / file, file)
        self.write(self.tmp / "toolchain/lib/rustlib/x86_64-unknown-linux-musl/lib/libstd.rlib", "/rust/deps/inner-2.0.0/\n")
        self.write(self.tmp / "toolchain/lib/rustlib/x86_64-unknown-linux-musl/lib/libstd.rmeta", "")
        for name, text in (("rustc", RUSTC), ("cargo", CARGO)):
            self.write(self.tmp / "bin" / name, text)
            (self.tmp / "bin" / name).chmod(0o755)

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def notices(self, **more):
        env = dict(os.environ, PATH=f"{self.tmp}/bin{os.pathsep}{os.environ['PATH']}",
                   TOOLCHAIN=str(self.tmp / "toolchain"), REGISTRY=str(self.tmp / "registry"), **more)
        done = subprocess.run(["bash", str(self.root / "rattle/bootstrap/notices.sh")], env=env, capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        out = self.root / "rattle/build/notices"
        return {str(p.relative_to(out)): p.read_text() for p in out.rglob("*") if p.is_file()}

    def test_a_path_with_blanks_stays_one_path(self):
        private = self.tmp / "private/NOTICE"
        self.write(private, "not of the checkout\n")
        # Split at the blank, the second half of this path would be the absolute path of the file above.
        inside = f"proofs /{str(private).lstrip('/')}"
        self.write(self.root / "rattle" / inside, "of the checkout\n")
        self.write(self.root / "rattle/proofs/two\nlines/LICENSE-x", "two lines\n")
        found = self.notices()
        self.assertNotIn("not of the checkout\n", found.values())
        self.assertEqual(found[f"rattle/{inside}"], "of the checkout\n")
        self.assertEqual(found["rattle/proofs/two\nlines/LICENSE-x"], "two lines\n")
        for file in ("rattle/LICENSE", "antt/LICENSE", "antt/third_party/one/LICENSE", "x86-model/LICENSE",
                     "crates/dep-1.0.0/LICENSE", "crates/inner-2.0.0/LICENSE", "toolchain/licenses/MIT.txt"):
            self.assertIn(file, found)

    def test_a_cdpath_of_the_caller_is_not_followed(self):
        self.write(self.tmp / "other/third_party/two/LICENSE", "not of the checkout\n")
        found = self.notices(CDPATH=str(self.tmp / "other"))
        self.assertNotIn("not of the checkout\n", found.values())
        self.assertIn("antt/third_party/one/LICENSE", found)


if __name__ == "__main__":
    unittest.main()
