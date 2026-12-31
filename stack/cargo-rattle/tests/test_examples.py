# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""`run --example` and `build --examples`: the programs of examples/, as Cargo has them."""

import json
import subprocess
import unittest
from unittest import mock

from test_build import Base, write

MAIN = "fn main() {}\n"


class Examples(Base):
    def package(self):
        folder = self.project("hello")
        write(folder / "src/lib.rt", "pub fn f() {}\n")
        (folder / "src/main.rt").unlink()  # a package with a library alone
        write(folder / "Rattle.json", json.dumps({"name": "hello", "version": "0.1.0", "crates": {
            "hello": {"path": ".", "deps": ["std"]}}}))
        write(folder / "examples/one.rt", MAIN)
        write(folder / "examples/two/main.rt", MAIN)
        return folder

    def programs(self):
        """(crate name, output path) of each program that the compiler was asked for."""
        return [(c[c.index("--crate-name") + 1], c[c.index("--output") + 1]) for c, _ in self.fake.calls
                if "--output" in c and "--crate-name" in c]

    def made(self, folder):
        out = folder / "target/debug/examples"
        return sorted(p.name for p in out.iterdir()) if out.is_dir() else []

    def test_build_examples_makes_each_program_in_target_examples(self):
        folder = self.package()
        code, _, err = self.build(folder, "--examples")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.made(folder), ["one", "two"], err)
        built = [name for name, out in self.programs() if "one" in out or "two" in out]
        self.assertEqual(built, ["one", "two"])
        command = next(c for c, _ in self.fake.calls if "--crate-name" in c and c[c.index("--crate-name") + 1] == "one")
        root = next(word for word in command if "one.rt" in word)
        self.assertIn("hello", root.split(",")[1:], "the example does not see the package's library: %r" % command)

    def test_a_named_example_is_the_only_one_built(self):
        folder = self.package()
        code, _, err = self.build(folder, "--example", "two")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.made(folder), ["two"], err)

    def test_a_name_that_is_not_there_says_what_is(self):
        folder = self.package()
        code, _, err = self.build(folder, "--example", "three")
        self.assertEqual(code, 1, err)
        self.assertIn("no example target named `three` in examples/ (found: one, two)", err)

    def test_an_example_and_a_program_of_the_package_do_not_share_a_name(self):
        folder = self.package()
        write(folder / "examples/hello.rt", MAIN)
        code, _, err = self.build(folder, "--example", "hello")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.made(folder), ["hello"], err)
        self.assertEqual([n for n, _ in self.programs()], ["example_hello"])

    def test_run_refuses_two_programs(self):
        folder = self.package()
        code, _, err = self.run_in(folder, "run", "--example", "one", "--bin", "hello", "--compiler",
                                   str(self.compiler))
        self.assertEqual(code, 1, err)
        self.assertIn("give one of --bin and --example", err)

    def test_run_starts_the_example(self):
        folder = self.package()
        started = []

        real = subprocess.Popen

        def popen(command, *args, **more):
            if "examples" not in str(command[0]):
                return real(command, *args, **more)
            started.append(command)
            return mock.Mock(wait=lambda: 0)

        with mock.patch.object(subprocess, "Popen", popen):
            code, _, err = self.run_in(folder, "run", "--example", "one", "--compiler", str(self.compiler),
                                       "--", "a")
        self.assertEqual(code, 0, err)
        self.assertEqual([(c[0].replace("\\", "/").rsplit("/", 3)[1:], c[1:]) for c in started],
                         [(["debug", "examples", "one"], ["a"])])


if __name__ == "__main__":
    unittest.main()
