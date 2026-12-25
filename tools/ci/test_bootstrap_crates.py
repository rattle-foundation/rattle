# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""`crates` of rattle/bootstrap/steps.sh walks the graph in awk and reads the build files itself. A crate that it left out
would also be left out of the compiler's hash, and nothing there would fail. So its list is compared with a plain walk
over what the shell function `dependencies` prints."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

RATTLE = Path(__file__).resolve().parents[2] / "rattle"
WINDOWS = "x86_64-windows"
WEB = "wasm64-unknown-unknown"


def functions():
    """The two functions and the pattern that they share, without the rest of steps.sh, which sets up a build."""
    text = (RATTLE / "bootstrap/steps.sh").read_text(encoding="utf-8")
    parts = [r"^crate_dep_prefix=.*$", r"^dependencies\(\) \{$.*?^\}$", r"^crates\(\) \{$.*?^\}$"]
    return "\n".join(re.search(part, text, re.M | re.S if "?" in part else re.M).group() for part in parts)


def bash(script, folder, target, *args):
    env = {**os.environ, "LC_ALL": "C", "TARGET": target}
    done = subprocess.run(["bash", "-c", functions() + "\n" + script, "bash", *args], cwd=folder, env=env,
                          capture_output=True, text=True, encoding="utf-8")
    if done.returncode or done.stderr:
        raise AssertionError(done.stderr or f"bash ended with {done.returncode}")
    return done.stdout


def plain_walk(root, folder, target):
    """Each crate after its dependencies, in the order in which `dependencies` prints them."""
    edges, order, seen = {}, [], set()
    level = [root]
    while level:
        out = bash('for c; do echo "# $c"; for d in $(dependencies "$c"); do echo "$d"; done; done', folder, target, *level)
        for line in out.splitlines():
            if line.startswith("# "):
                below = edges[line[2:]] = []
            else:
                below.append(line)
        level = sorted({d for c in level for d in edges[c]} - set(edges))

    def visit(crate):
        seen.add(crate)
        for below in edges[crate]:
            if below not in seen:
                visit(below)
        order.append(crate)

    visit(root)
    return order


@unittest.skipUnless(os.name == "posix" and shutil.which("bash") and shutil.which("awk"), "needs bash and awk")
class Crates(unittest.TestCase):
    def same(self, root, folder, target):
        got = bash('crates "$1"', folder, target, root).splitlines()
        self.assertEqual(got, plain_walk(root, folder, target))
        return got

    def test_a_small_graph_with_a_cycle_a_named_target_and_shared_crates(self):
        with tempfile.TemporaryDirectory() as tmp:
            for crate, text in {"library/core": "", "a": 'deps = ["//b"],\n', "e": "", "f": "", "g": "",
                                "b": '    deps = [\n        "//d:named",\n        "//c",\n        "//c",\n    ],\n',
                                "c": '        "//d:named",\n        "//b",\n', "d": '    x = "//no",\n'}.items():
                (Path(tmp) / crate).mkdir(parents=True)
                (Path(tmp) / crate / "BUILD.bazel").write_text(text, encoding="utf-8")
            # Blanks at the end, two names on a line, an empty line, and a last line that doesn't end.
            (Path(tmp) / "c/windows.deps").write_text("e  \n\nf\tg", encoding="utf-8")
            self.assertEqual(self.same("a", tmp, ""), ["library/core", "d:named", "c", "b", "a"])
            self.assertEqual(self.same("a", tmp, WINDOWS), ["library/core", "d:named", "e", "f", "g", "c", "b", "a"])
            # WebAssembly reads `wasm.deps`, and not `windows.deps`.
            (Path(tmp) / "c/wasm.deps").write_text("g", encoding="utf-8")
            self.assertEqual(self.same("a", tmp, WEB), ["library/core", "d:named", "g", "c", "b", "a"])

    @unittest.skipUnless((RATTLE / "compiler/cli/rattle/BUILD.bazel").exists(), "needs the compiler's sources")
    def test_the_compiler_itself(self):
        for root in ("compiler/cli/rattle", "compiler/cli/bootstrap"):
            for target in ("", WINDOWS, WEB):
                with self.subTest(root=root, target=target):
                    got = self.same(root, RATTLE, target)
                    self.assertGreater(len(got), 50)
                    self.assertEqual("compiler/backend/windows" in got, target == WINDOWS)


if __name__ == "__main__":
    unittest.main()
