# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""`build_image dev-image` of rattle/bootstrap/steps.sh makes the image for work on the compiler: a profile
and a folder of its own, and a mark inside that every compiler linked with it carries. A stand-in for Cargo
writes down what it was given, so the tests see the profile and the mark, that the release image stays the
release image, and that no cache is made.

The development image is never what bootstrap.sh takes, and release.sh refuses a compiler that carries the mark."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

RATTLE = Path(__file__).resolve().parents[2] / "rattle"
BOOTSTRAP = RATTLE / "bootstrap"
MUSL = "x86_64-unknown-linux-musl"
IMAGE = f"build/cargo/{MUSL}/release/image"
DEV_IMAGE = f"build/cargo/{MUSL}/dev-image/image"
CACHE = "build/cargo/image-cache"
MARK = "AnTT's development image"

# It writes the image of the sources it knows of, and a line for every run it is given. Like the real Cargo it is
# given the flags and the wrapper, and none of the caller's variables (env -i takes them, and STRAY says so).
CARGO = f"""#!{sys.executable}
import hashlib, os, pathlib, sys
arguments = sys.argv[1:]
after = lambda name: arguments[arguments.index(name) + 1]
workspace = pathlib.Path(after("--manifest-path")).parent
profile = after("--profile") if "--profile" in arguments else "release"
out = pathlib.Path(after("--target-dir"), after("--target"), profile)
out.mkdir(parents=True, exist_ok=True)
if os.environ.get("RUSTFLAGS") is None or "STRAY" in os.environ:
    sys.exit("the caller's variables")
sources = [workspace / it for it in ("main.rs", "allocator.rs", "memory.rs", "antt.shims")]
(out / "image").write_text(" ".join(hashlib.sha256(it.read_bytes()).hexdigest() for it in sources))
# The record of the runs lives beside the workspace, which build_image removes at the start of every build.
runs = workspace.parent / profile
runs.mkdir(parents=True, exist_ok=True)
with open(runs / "links", "a") as links:
    print(*arguments, file=links)
"""


def functions(script):
    return ["bash", "-euo", "pipefail", "-c", "source bootstrap/steps.sh\n" + script]


@unittest.skipUnless(sys.platform == "linux" and shutil.which("bash"), "needs bash and the tools of Linux")
class Image(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="image-")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.rattle = self.root / "rattle"
        for name in ("bootstrap/steps.sh", "bootstrap/for-musl.sh", "bootstrap/image/Cargo.toml", "bootstrap/image/main.rs", "bazel/rust.bzl"):
            (self.rattle / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(RATTLE / name, self.rattle / name)
        for name in ("allocator.rs", "memory.rs"):
            self.write("bootstrap/image/" + name, "// " + name)
        self.write("build/stage2/antt.shims", "shims")
        self.write("build/stage2/rattle.imports", "imports")
        self.write("../antt/Cargo.lock", 'source = "a"\n')
        self.write("compiler/antt-facade/src/lib.rs", "// facade\n")
        self.tools = self.root / "tools"
        self.tool("cargo", CARGO)

    def write(self, name, text):
        path = self.rattle / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def tool(self, name, text):
        self.tools.mkdir(exist_ok=True)
        (self.tools / name).write_text(text, encoding="utf-8")
        (self.tools / name).chmod(0o755)

    def build(self, script="build_image"):
        env = {**os.environ, "PATH": f"{self.tools}:{os.environ['PATH']}", "STRAY": "1",
               "GIT_CEILING_DIRECTORIES": str(self.root.parent)}
        return subprocess.run(functions(script), cwd=self.rattle, env=env, capture_output=True, text=True)

    def links(self, profile="release"):
        path = self.rattle / "build" / "stage2" / profile / "links"
        return path.read_text().splitlines() if path.exists() else []

    def runs(self, profile="release"):
        return len(self.links(profile))

    def built(self, *arguments):
        done = self.build(" ".join(["build_image", *arguments]))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_without_an_argument_it_is_the_image_of_a_release(self):
        self.built()
        self.assertEqual(self.runs(), 1)
        self.assertTrue((self.rattle / IMAGE).exists())
        self.assertFalse((self.rattle / DEV_IMAGE).exists())
        line = self.links("release")[0]
        self.assertIn("--profile release", line)
        self.assertNotIn("--cfg dev_image", line)

    def test_the_development_image_is_marked_and_has_a_place_of_its_own(self):
        self.built("release")
        release = (self.rattle / IMAGE).read_bytes()
        self.built("dev-image")
        self.assertTrue((self.rattle / DEV_IMAGE).exists())
        self.assertEqual((self.rattle / IMAGE).read_bytes(), release)
        line = self.links("dev-image")[0]
        self.assertIn("--profile dev-image", line)
        self.assertTrue(line.endswith(" --cfg dev_image"))
        # No cache is made: the development image stands in its own folder, and nothing is kept beside it.
        self.assertFalse((self.rattle / CACHE).exists())
        self.assertNotEqual(self.build("build_image nonsense").returncode, 0)


class Settings(unittest.TestCase):
    def test_the_two_profiles(self):
        profiles = tomllib.loads((BOOTSTRAP / "image/Cargo.toml").read_text(encoding="utf-8"))["profile"]
        self.assertEqual(profiles["release"], {"lto": "fat", "codegen-units": 1, "trim-paths": "all", "overflow-checks": True,
                                               "package": {"antt-appendvec": {"debug-assertions": True}}})
        self.assertEqual(profiles["dev-image"]["inherits"], "release")
        self.assertEqual(set(profiles["dev-image"]) - {"inherits", "lto", "codegen-units", "incremental"}, set())

    def test_the_mark_is_in_no_other_image_and_release_sh_looks_for_it(self):
        main = (BOOTSTRAP / "image/main.rs").read_text(encoding="utf-8")
        self.assertRegex(main, r"#\[cfg\(dev_image\)\]\n#\[used\]\n#\[unsafe\(no_mangle\)\]\nstatic MARK: \[u8; %d\] = \*b\"%s\";" % (len(MARK), MARK))
        self.assertEqual(main.count(MARK), 1)
        self.assertIn(f'grep -qF "{MARK}" "$compiler"', (BOOTSTRAP / "release.sh").read_text(encoding="utf-8"))

    def test_the_bootstrap_takes_the_image_of_a_release_alone(self):
        text = (RATTLE / "bootstrap.sh").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"build_image.*", text), ["build_image"])
        self.assertEqual(set(re.findall(r"--image (\S+)", text)), {"$image"})
        self.assertNotRegex(text, r"dev.image|\bimage=")


if __name__ == "__main__":
    unittest.main()