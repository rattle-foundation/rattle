# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""`rattle_macos_package.py pack` with stand-ins for the compiler and the library: the same input gives the same bytes, and
the archive unpacked somewhere else is a compiler folder that `cargo rattle` takes. It runs on any system; the list of
Rust crates (`cargo metadata`) is stood in for. That the real compiler runs from the archive only a Mac can show.

Run: python3 -m unittest test_rattle_macos_package"""

import hashlib
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

import rattle_macos_package as p

REPO = Path(__file__).resolve().parents[2]
COMMIT = "0123456789" * 4


def fake_root(root):
    for name in ("LICENSE", "NOTICE", "rattle/NOTICE", "antt/NOTICE.md"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(name + "\n", encoding="utf-8")
    for lib in p.LIBRARIES:
        (root / "rattle/library" / lib / "src").mkdir(parents=True)
        (root / "rattle/library" / lib / "src/lib.rt").write_text("// %s\n" % lib, encoding="utf-8")
    (root / "stack/cargo-rattle").mkdir(parents=True)
    shutil.copy2(REPO / "stack/cargo-rattle/cargo-rattle", root / "stack/cargo-rattle/cargo-rattle")
    text = root / "text"  # the texts that go into the package: stand-ins, they are not what is tested
    for name in ("README.md", "build.sh", "examples/hello.rt", "expected/hello.out"):
        (text / name).parent.mkdir(parents=True, exist_ok=True)
        (text / name).write_text("@VERSION@ @SIZE@\n", encoding="utf-8")


class Rounds(unittest.TestCase):
    """What `stage` and `optimize` hand to build_rattle.py: the same version and commit for both."""

    def test_both_put_the_version_and_the_commit_into_the_compiler(self):
        build = mock.Mock()
        build.build_rattle_stage.return_value = (Path(__file__), None)
        run_step = build.run_step
        with mock.patch.object(p, "build_module", return_value=build), mock.patch("builtins.print"), \
                mock.patch.dict(os.environ, VERSION="0.1.0", COMMIT=COMMIT):
            p.main(["optimize", "a/rattle", "b", "-j", "2"])
            p.main(["stage", "a/rattle", "b", "-j", "2", "--dylib", "c"])
            build.run_step("a", "b", "compiler/cli", "mir", [])
        (compiler, out, jobs, variables), _ = build.build_optimized.call_args
        self.assertEqual((compiler, out, jobs), (Path("a/rattle").resolve(), Path("b").resolve(), 2))
        self.assertEqual(variables, ["RATTLE_VERSION=0.1.0", "RATTLE_COMMIT=" + COMMIT])
        self.assertEqual(run_step.call_args[0][4], ["--env", "cli/RATTLE_VERSION=0.1.0", "--env", "cli/RATTLE_COMMIT=" + COMMIT])

    def test_only_stage_takes_a_library(self):
        with mock.patch.object(p, "build_module", return_value=mock.Mock()):
            for wrong in (["optimize", "a", "b", "--dylib", "c"], ["stage", "a", "b"]):
                with self.assertRaises(SystemExit):
                    p.main(wrong)


class Pack(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        root, self.bin = self.tmp / "root", self.tmp / "bin"
        fake_root(root)
        self.bin.mkdir()
        (self.bin / "rattle").write_bytes(b"compiler stand-in\n")
        (self.bin / "libantt_facade.dylib").write_bytes(b"library stand-in\n")
        notes = self.tmp / "notes.txt"
        notes.write_text("made by a test\n", encoding="utf-8")

        def crates(stage_dir):
            (stage_dir / "licenses/rust-crates").mkdir(parents=True)
            (stage_dir / "licenses/rust-crates/README.md").write_text("none\n", encoding="utf-8")
            return 0

        for patch in (mock.patch.object(p, "ROOT", root), mock.patch.object(p, "TEXT", root / "text"), mock.patch.object(p, "facade_licenses", crates),
                      mock.patch.dict(os.environ, COMMIT=COMMIT, VERSION="0.1.0-preview.9", NOTES=str(notes),
                                      SOURCE_DATE_EPOCH="1700000000")):
            patch.start()
            self.addCleanup(patch.stop)

    def archive(self, out):
        with mock.patch("builtins.print"):
            p.pack(self.bin, self.tmp / out)
        return (self.tmp / out / (p.NAME + ".tar.gz")).read_bytes()

    def test_twice_is_the_same_bytes_also_after_the_files_were_touched(self):
        first = self.archive("one")
        for f in self.bin.iterdir():
            os.utime(f, (1, 1))
        self.assertEqual(first, self.archive("two"))
        self.assertEqual((self.tmp / "one" / (p.NAME + ".tar.gz.sha256")).read_text(encoding="utf-8"),
                         "%s *%s.tar.gz\n" % (hashlib.sha256(first).hexdigest(), p.NAME))

    def test_version_names_the_release_commit_when_base_is_there(self):
        (p.TEXT / "BASE").write_text("b" * 40 + "\n", encoding="utf-8")
        self.archive("one")
        version = (self.tmp / "one" / p.NAME / "VERSION").read_text(encoding="utf-8")
        self.assertTrue(version.endswith("\nbase %s\n" % ("b" * 40)), version)

    def test_unpacked_elsewhere_the_sums_hold_and_it_is_a_compiler_folder_for_cargo_rattle(self):
        self.archive("one")
        away = self.tmp / "away with a space"
        with tarfile.open(self.tmp / "one" / (p.NAME + ".tar.gz")) as tar:
            modes = {m.name: m.mode for m in tar.getmembers()}
            tar.extractall(away, filter="data")
        for name in ("rattle", "build.sh", "cargo-rattle"):
            self.assertEqual(modes["%s/%s" % (p.NAME, name)], 0o755, name)
        folder = away / p.NAME
        listed = (folder / "SHA256SUMS").read_text(encoding="utf-8").splitlines()
        for line in listed:
            digest, name = line.split(" *", 1)
            self.assertEqual(hashlib.sha256((folder / name).read_bytes()).hexdigest(), digest, name)
        files = {f.relative_to(folder).as_posix() for f in folder.rglob("*") if f.is_file()}
        self.assertEqual(files - {"SHA256SUMS"}, {line.split(" *", 1)[1] for line in listed})
        self.assertIn("libantt_facade.dylib", files)
        code = ("import runpy,sys,urllib.request; sys.platform='darwin'; sys.argv=['cargo-rattle','new','hello'];"
                "runpy.run_path(%r, run_name='__main__')" % str(folder / "cargo-rattle"))
        done = subprocess.run([sys.executable, "-B", "-c", code], cwd=away, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue((away / "hello/Rattle.json").is_file())
        for lib in p.LIBRARIES:
            self.assertTrue((folder / "library" / lib / "src/lib.rt").is_file(), lib)


class Workflow(unittest.TestCase):
    """The parts of the tests take the facade library and antt from one job: building them in each part cost
    some twenty minutes of a Mac a part."""

    def test_the_parts_of_the_tests_build_neither_the_facade_nor_antt(self):
        text = (REPO / ".github/workflows/rattle-macos-ci.yml").read_text(encoding="utf-8")
        programs = text.split("\n  programs:\n")[1].split("\n  archive:\n")[0]
        self.assertIn("    needs: [cross, facade]\n", programs)
        self.assertNotIn("rattle_macos_package.py facade", programs)
        self.assertNotIn("cargo build", programs)
        self.assertIn("name: facade-and-antt", programs)
        facade = text.split("\n  facade:\n")[1].split("\n  programs:\n")[0]
        self.assertIn("rattle_macos_package.py facade", facade)
        self.assertIn("cargo build --release --locked -p antt ", facade)


if __name__ == "__main__":
    unittest.main()
