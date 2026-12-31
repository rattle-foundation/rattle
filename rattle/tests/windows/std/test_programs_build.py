# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""Run with python3 test_programs_build.py: what ../programs/build.py builds again when it runs a second time in the same folder.
The compiler and the linker are stand-ins that copy sources into the files they are asked for, so no Windows host or compiler is needed."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

BUILD = Path(__file__).resolve().parent.parent / "programs" / "build.py"

# As the compiler: `object` writes the text of the root file (its last word). As the linker: `link` writes the objects in a row.
# A source with `BROKEN` in it does not build, and one with `UNLINKABLE` does not link; both leave a half file behind.
STAND_IN = """#!%s
import sys
words = sys.argv[1:]
output = words[words.index("--output") + 1]
if words[0] == "link":
    text = "".join(open(word).read() for word in words if word.endswith(".object") and word != output)
else:
    text = open(words[-1]).read()
open(output, "w").write(text)
if "BROKEN" in text or words[0] == "link" and "UNLINKABLE" in text:
    sys.exit("error: broken")
""" % sys.executable


@unittest.skipUnless(os.name == "posix", "the stand-in compiler is a script, which only Unix runs by its name")
class Rebuild(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.write("rattle/library/core/BUILD.bazel", 'rattle_library(name = "core", uses_core = False)\n')
        self.write("rattle/library/core/src/lib.rt", "core one\n")
        self.write("rattle/tests/programs/BUILD.bazel", 'program_test(name = "p", root = "p.rt", status = 0)\n')
        self.write("rattle/tests/programs/p.rt", "program one\n")
        self.write("rattle/tests/programs/module.rt", "module one\n")
        self.write("compiler", STAND_IN)
        self.write("linker", STAND_IN)
        for tool in ("compiler", "linker"):
            (self.root / tool).chmod(0o755)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def build(self, **variables):
        """Runs build.py, and returns it with the crates that it built and with the text of the program, if there is one."""
        environment = {key: value for key, value in os.environ.items() if key != "REBUILD"}
        run = subprocess.run([sys.executable, "-B", BUILD, "compiler", "linker", "rattle", "out"], cwd=self.root,
                             env=dict(environment, **variables), capture_output=True, text=True)
        exe = self.root / "out/exe/programs__p.exe"
        crates = [line.split()[-1] for line in run.stdout.splitlines() if line.startswith("built crate ")]
        return run, crates, exe.read_text() if exe.exists() else None

    def test_nothing_changed(self):
        self.assertEqual(self.build()[1:], (["//library/core"], "program one\ncore one\n"))
        exe = self.root / "out/exe/programs__p.exe"
        exe.write_text("the file of the first run")
        self.assertEqual(self.build()[1:], ([], "the file of the first run"))
        self.assertEqual(self.build(REBUILD="1")[1:], (["//library/core"], "program one\ncore one\n"))

    def test_the_program_changed(self):
        self.build()
        self.write("rattle/tests/programs/p.rt", "program two\n")
        self.assertEqual(self.build()[2], "program two\ncore one\n")

    def test_a_file_beside_the_root_changed(self):
        self.build()
        (self.root / "out/exe/programs__p.exe").write_text("the file of the first run")
        self.write("rattle/tests/programs/module.rt", "module two\n")
        self.assertEqual(self.build()[2], "program one\ncore one\n")

    def test_a_crate_below_changed(self):
        self.build()
        self.write("rattle/library/core/src/lib.rt", "core two\n")
        self.assertEqual(self.build()[1:], (["//library/core"], "program one\ncore two\n"))

    def test_the_linker_changed(self):
        self.build()
        (self.root / "out/exe/programs__p.exe").write_text("the file of the first run")
        self.write("linker", STAND_IN + "# another one\n")
        self.assertEqual(self.build()[1:], (["//library/core"], "program one\ncore one\n"))

    def test_a_program_that_no_longer_builds_leaves_no_file(self):
        self.build()
        self.write("rattle/tests/programs/p.rt", "BROKEN\n")
        self.assertIsNone(self.build()[2])
        manifest = json.loads((self.root / "out/manifest.json").read_text())
        self.assertEqual([p.get("build_failed") for p in manifest], ["build_failed"])
        self.write("rattle/tests/programs/p.rt", "program one\n")
        self.assertEqual(self.build()[2], "program one\ncore one\n")

    def test_a_program_that_no_longer_links_leaves_no_file(self):
        self.write("rattle/tests/programs/p.rt", "UNLINKABLE\n")
        self.assertIsNone(self.build()[2])

    def test_a_crate_that_no_longer_builds_leaves_no_manifest(self):
        self.build()
        self.write("rattle/library/core/src/lib.rt", "BROKEN\n")
        self.assertEqual(self.build()[0].returncode, 1)
        self.assertFalse((self.root / "out/manifest.json").exists())
        self.assertFalse((self.root / "out/crates/library_core.object").exists())


if __name__ == "__main__":
    unittest.main()
