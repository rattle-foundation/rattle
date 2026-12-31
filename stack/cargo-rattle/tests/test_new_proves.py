# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""A package that `new` makes proves with no change by hand, and `prove` says what to add when an
older package fails for one of the two reasons that every first proof met: no default tactic, and a
`main` that prints with no `#[unconfined]`. A last layer runs the real compiler, when
$RATTLE_COMPILER names a package that has a `prove/` folder.

Run: python3 -m unittest discover -s tests -v
"""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from test_build import Base, POSIX, write
from test_cargo_rattle import SCRIPT, cargo_rattle
from test_prove import Exec, ProveBase

TACTIC = "pub from Rattle.alloc.specs.Lemmas.Collecting use with_iterators as default_tactic"
NO_TACTIC = ("error: `double` has goals that proofs/ doesn't answer\n"
             "    to have the default tactic try every goal, put this line in proofs/Lib.antt:\n"
             "      " + TACTIC + "\n")
NO_SPEC = ("error: `specs.twice`: module `Rattle.d.specs` has no `twice` that can be named from here\n"
           " --> src/main.rt:6:24\n\n"
           "error: `specs.twice`: module `Rattle.d.specs` has no `twice` that can be named from here\n")
PRINTS = ("error: the function around this uses `std::fmt::printing::output::impl-Arguments::begin`, "
          "which may do any IO\n    mark the function `#[unconfined]`\n")


class Template(Base):
    def made(self, *argv):
        code, _, err = self.run_in(self.work, "new", *argv)
        self.assertEqual(code, 0, err)
        return self.work / argv[0]

    def test_a_program_has_the_default_tactic_and_an_unconfined_main(self):
        folder = self.made("hello")
        lines = (folder / "proofs/Lib.antt").read_text(encoding="utf-8").splitlines()
        self.assertEqual([l for l in lines if not l.startswith("--")], [TACTIC])
        self.assertEqual(len([l for l in lines if l.startswith("--")]), 1)
        main = (folder / "src/main.rt").read_text(encoding="utf-8").splitlines()
        at = main.index("fn main() {")
        self.assertEqual(main[at - 1], "#[unconfined]")
        self.assertTrue(main[at - 2].startswith("// "), main[at - 2])
        self.assertEqual(sum(l.startswith("#[unconfined]") for l in main), 1)

    def test_a_library_has_the_default_tactic_and_no_unconfined(self):
        folder = self.made("tiny", "--lib")
        self.assertIn(TACTIC, (folder / "proofs/Lib.antt").read_text(encoding="utf-8"))
        self.assertNotIn("unconfined", (folder / "src/lib.rt").read_text(encoding="utf-8"))

    def test_the_proofs_file_has_lf_line_ends(self):
        folder = self.made("hello")
        self.assertNotIn(b"\r", (folder / "proofs/Lib.antt").read_bytes())

    def test_init_next_to_code_that_is_there_adds_no_proofs(self):
        folder = self.work / "old"
        write(folder / "src/main.rs", "fn main() {}\n")
        code, _, err = self.run_in(folder, "init")
        self.assertEqual(code, 0, err)
        self.assertFalse((folder / "proofs").exists())

    def test_init_in_an_empty_folder_makes_the_same_package_as_new(self):
        folder = self.work / "fresh"
        folder.mkdir()
        code, _, err = self.run_in(folder, "init")
        self.assertEqual(code, 0, err)
        self.assertTrue((folder / "proofs/Lib.antt").is_file())

    def test_init_leaves_a_proofs_folder_that_is_there_alone(self):
        folder = self.work / "mine"
        write(folder / "proofs/Lib.antt", "-- mine\n")
        code, _, err = self.run_in(folder, "init")
        self.assertEqual(code, 0, err)
        self.assertEqual((folder / "proofs/Lib.antt").read_text(), "-- mine\n")


class Said(Exec):
    """A stand-in whose theorem step fails with the text of the compiler."""

    def __init__(self, text):
        super().__init__()
        self.text = text

    def __call__(self, command, cwd, env, what):
        if command[1] == "theorem" and "--tests" not in command:
            self.calls.append((list(command), Path(cwd)))
            return 1, "", self.text
        return super().__call__(command, cwd, env, what)


class Hints(ProveBase):
    def fails_with(self, text, *extra):
        from unittest import mock
        stand_in = Said(text)
        with mock.patch.object(cargo_rattle, "_prove_exec", stand_in):
            pkg = self.package(self.work / "p", {"app": ("bin", ["std"], {})})
            return self.prove(pkg, *extra)

    def test_a_missing_default_tactic_gets_one_line_that_says_what_to_add(self):
        status, _, err = self.fails_with(NO_TACTIC)
        self.assertNotEqual(status, 0)
        self.assertEqual(err.count("help: make proofs/Lib.antt with the line `%s`" % TACTIC), 1, err)
        self.assertNotIn("unconfined` above", err)

    def test_the_line_is_the_one_that_the_compiler_names(self):
        # Without `alloc` it names `auto`: `with_iterators` can't be imported there.
        core = "pub from Rattle.core.specs.Lemmas.Auto use auto as default_tactic"
        _, _, err = self.fails_with(NO_TACTIC.replace(TACTIC, core))
        self.assertEqual(err.count("help: make proofs/Lib.antt with the line `%s`" % core), 1, err)

    def test_a_printing_function_gets_one_line_that_says_what_to_add(self):
        status, _, err = self.fails_with(PRINTS)
        self.assertNotEqual(status, 0)
        self.assertEqual(err.count("help: put `#[unconfined]` above the function"), 1, err)
        self.assertNotIn("help: make proofs/Lib.antt", err)

    def test_both_reasons_get_both_lines(self):
        _, _, err = self.fails_with(NO_TACTIC + "\n" + PRINTS)
        self.assertIn("help: make proofs/Lib.antt", err)
        self.assertIn("help: put `#[unconfined]`", err)

    def test_a_compiler_that_does_not_know_a_flag_is_said_to_be_older_and_the_code_is_not_blamed(self):
        status, _, err = self.fails_with("error: unknown option `--then-typing`\n")
        self.assertNotEqual(status, 0)
        self.assertIn("this compiler does not know `--then-typing`", err)
        self.assertIn("the compiler is older", err)
        self.assertNotIn("help: change the code, its contract or proofs/", err)

    def test_another_failure_gets_no_help_line_of_the_three_reasons(self):
        _, _, err = self.fails_with("error: `double` has goals that its tactic doesn't prove\n")
        for word in ("make proofs/", "put `#[unconfined]`", "define `"):
            self.assertNotIn("help: " + word, err)

    def test_a_spec_that_is_not_defined_is_said_once_with_where_to_write_it(self):
        status, _, err = self.fails_with(NO_SPEC)
        self.assertNotEqual(status, 0)
        self.assertEqual(err.count("help: define `twice` in specs/Lib.antt"), 1, err)

    def test_a_failed_step_ends_with_what_to_do_next(self):
        _, _, err = self.fails_with("error: `double` has goals that its tactic doesn't prove\n")
        lines = err.strip().splitlines()
        self.assertTrue(lines[-2].endswith("so nothing is proved"), err)
        self.assertEqual(lines[-1], "help: change the code, its contract or proofs/, then run "
                                    "`cargo rattle prove` again")

    def test_a_refusal_before_any_step_has_no_next_step_line(self):
        status, _, err = self.prove(self.package(self.work / "q", {"app": ("bin", ["std"], {})}), "--release")
        self.assertNotEqual(status, 0)
        self.assertNotIn("help:", err)

    def test_json_output_stays_json(self):
        _, out, err = self.fails_with(NO_TACTIC, "--message-format", "json")
        self.assertNotIn("help:", err)
        self.assertNotIn("help:", out)


@unittest.skipUnless(os.environ.get("RATTLE_COMPILER") and POSIX and
                     (Path(os.environ.get("RATTLE_COMPILER", "")) / "prove").is_dir(),
                     "needs $RATTLE_COMPILER, a compiler package for Linux with a proof kit")
class Real(unittest.TestCase):
    def cargo(self, folder, *argv):
        return subprocess.run([sys.executable, str(SCRIPT), *argv], cwd=folder, capture_output=True,
                              text=True, encoding="utf-8")

    def test_new_then_prove_ends_in_proved_with_nothing_done_by_hand(self):
        for extra in ((), ("--lib",)):
            with tempfile.TemporaryDirectory() as tmp:
                self.assertEqual(self.cargo(tmp, "new", "hello", *extra).returncode, 0)
                done = self.cargo(Path(tmp) / "hello", "prove")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("Proved `hello`", done.stderr)


if __name__ == "__main__":
    unittest.main()
