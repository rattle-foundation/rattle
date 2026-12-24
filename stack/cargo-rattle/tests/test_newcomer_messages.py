# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for the messages that a newcomer meets in the first hour, and that each need one more sentence:
a program without `fn main()` (explained after the compiler's refusal), a package name with letters that are not ASCII, `new` in a package, a
command that does not exist, and the refusal of a program that starts another program.

Run: python3 -m unittest discover -s tests -v
"""

import unittest
from pathlib import Path
from unittest import mock

from test_build import Base, write
from test_cargo_rattle import cargo_rattle
from test_prove import ProveBase

NO_MAIN = "#[total]\nfn double(x: u8) -> u8\n    ensures { result \u2261 x + x }\n{\n    x + x\n}\n"


class NoMain(ProveBase):
    """The compiler decides whether a program has a `main`; when it refuses one for lacking it, two lines
    below its sentence say what to do. cargo-rattle refuses nothing itself."""

    BUILD_SAYS = ("error: `hello::main` must be defined in the crate's root, with no parameters and no "
                  "`async`\n")
    PROVE_SAYS = ("error: in `Program`: `Rattle.hello.contracts` doesn't export `main-claim`\n\n"
                  "found 1 error\n")
    IS = "error: `hello` is a program (src/main.rt) but has no `fn main()`"
    HELP = ("help: add `fn main() { ... }` to src/main.rt, or make it a library: "
            "rename src/main.rt to src/lib.rt")

    def program(self, text=NO_MAIN, name="hello", root="main.rt"):
        folder = self.work / name
        code, _, err = self.run_in(self.work, "new", name)
        self.assertEqual(code, 0, err)
        if root != "main.rt":
            (folder / "src" / "main.rt").rename(folder / "src" / root)
        write(folder / "src" / root, text)
        return folder

    def ask(self, command, folder, refused=True, says=None):
        """Run `command` with a compiler that says what the real one says about a missing `main`
        (or, with `refused` false, accepts everything)."""
        says = says or (self.PROVE_SAYS if command == "prove" else self.BUILD_SAYS)

        def compiler(cmd, cwd, *rest):
            if refused and cmd[1] in ("bodies", "build", "interface"):
                return 1, "", says
            return self.fake(cmd, cwd, *rest)

        def proof(cmd, cwd, env, what):
            if refused and cmd[1] == "verdict":
                return 1, "", says
            return self.exec(cmd, cwd, env, what)

        with mock.patch.object(cargo_rattle, "run_compiler", compiler), \
                mock.patch.object(cargo_rattle, "_prove_exec", proof):
            return self.run_in(folder, command, "--compiler", str(self.compiler))

    def test_build_run_and_prove_say_it_is_missing_and_what_to_do(self):
        folder = self.program()
        for command in ("build", "run", "prove"):
            with self.subTest(command=command):
                code, _, err = self.ask(command, folder)
                self.assertEqual(code, 101, err)
                self.assertIn(self.IS, err)
                self.assertIn(self.HELP, err)
                said = self.PROVE_SAYS if command == "prove" else self.BUILD_SAYS
                self.assertIn(said.splitlines()[0], err)
                # below the compiler's own sentence, not instead of it
                self.assertGreater(err.index(self.IS), err.index(said.splitlines()[0]))

    def test_nothing_is_refused_before_the_compiler_has_spoken(self):
        folder = self.program()
        for command in ("build", "prove"):
            with self.subTest(command=command):
                code, _, err = self.ask(command, folder, refused=False)
                self.assertEqual(code, 0, err)
                self.assertNotIn("has no `fn main()`", err)

    def test_a_main_that_the_text_does_not_show_is_left_to_the_compiler(self):
        for text in ("app::entry!(run);\n", 'include!("main_impl.rs");\n', "use inner::main;\n",
                     'const U: &str = "http://x"; fn main() {}\n'):
            with self.subTest(text=text):
                folder = self.program(text, name="again")
                for command in ("build", "prove"):
                    code, _, err = self.ask(command, folder, refused=False)
                    self.assertEqual(code, 0, err)
                cargo_rattle.shutil.rmtree(folder)

    def test_a_refusal_for_another_reason_gets_no_such_line(self):
        folder = self.program()
        code, _, err = self.ask("build", folder, says="error: expected `u8`, found `&str`\n")
        self.assertEqual(code, 101)
        self.assertNotIn("has no `fn main()`", err)

    def test_a_program_with_a_main_that_the_compiler_refuses_gets_no_such_line(self):
        folder = self.program("mod inner { pub fn main() {} }\nuse inner::main;\n")
        for command in ("build", "prove"):
            with self.subTest(command=command):
                code, _, err = self.ask(command, folder)
                self.assertEqual(code, 101)
                self.assertNotIn("has no `fn main()`", err)

    def test_a_dialect_program_names_its_own_file(self):
        folder = self.program(NO_MAIN, root="main.rs")
        _, _, err = self.ask("build", folder)
        self.assertIn("is a program (src/main.rs) but has no `fn main()`", err)
        self.assertIn("rename src/main.rs to src/lib.rs", err)

    def test_prove_json_output_is_not_changed(self):
        folder = self.program()

        def proof(cmd, cwd, env, what):
            return (1, "", self.PROVE_SAYS) if cmd[1] == "verdict" else self.exec(cmd, cwd, env, what)
        with mock.patch.object(cargo_rattle, "_prove_exec", proof):
            _, out, err = self.run_in(folder, "prove", "--compiler", str(self.compiler),
                                      "--message-format", "json")
        self.assertNotIn("has no `fn main()`", out + err)

    def test_a_library_needs_no_main(self):
        code, _, err = self.run_in(self.work, "new", "tiny", "--lib")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.ask("build", self.work / "tiny", refused=False)[0], 0)


class NameHint(Base):
    def test_a_name_with_other_letters_gets_one_that_keeps_them(self):
        for given, hint in (("mein Pr\u00fcfstand", "mein-prufstand"), ("Caf\u00e9", "cafe"),
                            ("gro\u00dfe-zahl", "grosse-zahl"), ("\u00c5ngstr\u00f6m", "angstrom")):
            with self.subTest(given=given):
                code, _, err = self.run_in(self.work, "new", given)
                self.assertEqual(code, 1)
                self.assertIn("try `%s`" % hint, err)
                self.assertFalse((self.work / given).exists())

    def test_the_hint_is_a_name_that_new_takes(self):
        code, _, err = self.run_in(self.work, "new", "mein Pr\u00fcfstand", "--name", "mein-prufstand")
        self.assertEqual(code, 0, err)

    def test_a_name_with_nothing_left_has_no_hint(self):
        code, _, err = self.run_in(self.work, "new", "\u65e5\u672c")
        self.assertEqual(code, 1)
        self.assertNotIn("try `", err)


class NewInAPackage(Base):
    def test_a_folder_that_is_a_package_says_so_and_does_not_send_to_init(self):
        self.run_in(self.work, "new", "hello")
        code, _, err = self.run_in(self.work, "new", "hello")
        self.assertEqual(code, 1)
        self.assertIn("`hello` is a package already (it has a Rattle.json)", err)
        self.assertNotIn("cargo rattle init", err)
        self.assertIn("another name", err)

    def test_the_folder_you_are_in_is_that_package_too(self):
        self.run_in(self.work, "new", "hello")
        code, _, err = self.run_in(self.work / "hello", "new", ".")
        self.assertEqual(code, 1)
        self.assertIn("is a package already", err)
        self.assertNotIn("cargo rattle init", err)

    def test_a_folder_without_a_package_still_gets_init(self):
        (self.work / "plain").mkdir()
        code, _, err = self.run_in(self.work, "new", "plain")
        self.assertEqual(code, 1)
        self.assertIn("use `cargo rattle init` to make a package in it", err)

    def test_a_file_of_that_name_is_called_a_file(self):
        write(self.work / "thing", "x")
        code, _, err = self.run_in(self.work, "new", "thing")
        self.assertEqual(code, 1)
        self.assertIn("is a file", err)
        self.assertNotIn("cargo rattle init", err)


class UnknownCommand(Base):
    def test_the_nearest_command_is_named_before_the_list(self):
        for given, near in (("prov", "prove"), ("biuld", "build"), ("statsu", "status"), ("ruin", "run")):
            with self.subTest(given=given):
                code, _, err = self.run_in(self.work, given)
                self.assertEqual(code, 2)
                first = err.index("did you mean `%s`?" % near)
                self.assertLess(first, err.index("usage:"))
                self.assertLess(first, err.index("choose from"))
                self.assertIn("`%s`" % given, err.splitlines()[0])

    def test_a_word_that_is_near_nothing_names_nothing(self):
        code, _, err = self.run_in(self.work, "zzzzzz")
        self.assertEqual(code, 2)
        self.assertNotIn("did you mean", err)
        self.assertIn("invalid choice", err)

    def test_a_command_that_exists_is_not_touched(self):
        code, out, err = self.run_in(self.work, "--version")
        self.assertEqual(code, 0)
        self.assertNotIn("did you mean", err)


class StartsAnotherProgram(ProveBase):
    LINES = ("error: the program needs `std::process::launch::impl-Command::output`, which is foreign "
             "or which its crate's theorem leaves out\n"
             "    `Command` starts another program, which no proof covers yet, so only `rattle build "
             "--unproved` can build a program that does it (issue 91)\n")

    def lib(self):
        return self.package(self.work / "p", {"sift": ("lib", ["std"], {})})

    def refused(self, text):
        def fail(command, cwd, env, what):
            if command[1] == "theorem":
                return 1, "", text
            self.exec(command, cwd, env, what)
            return 0, "", ""
        with mock.patch.object(cargo_rattle, "_prove_exec", fail):
            return self.prove(self.lib())

    def test_prove_adds_what_works_below_the_compilers_own_lines(self):
        code, _, err = self.refused(self.LINES)
        self.assertEqual(code, 101, err)
        self.assertIn("`Command` starts another program", err)
        self.assertIn("help: `cargo-rattle run` and `cargo-rattle build` work; `prove` can't cover it yet", err)
        self.assertGreater(err.index("help: `cargo-rattle run`"), err.index("`Command` starts another program"))

    def test_another_refusal_gets_no_such_line(self):
        code, _, err = self.refused("error: `small` has goals that its tactic doesn't prove\n")
        self.assertEqual(code, 101)
        self.assertNotIn("`cargo-rattle run` and `cargo-rattle build` work", err)

    def test_json_output_is_not_changed(self):
        code, out, err = self.refused_json()
        self.assertNotIn("`cargo-rattle run` and `cargo-rattle build` work", out + err)

    def refused_json(self):
        def fail(command, cwd, env, what):
            return (1, "", self.LINES) if command[1] == "theorem" else (self.exec(command, cwd, env, what) or (0, "", ""))
        with mock.patch.object(cargo_rattle, "_prove_exec", fail):
            return self.prove(self.lib(), "--message-format", "json")


if __name__ == "__main__":
    unittest.main()
