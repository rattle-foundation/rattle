# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""Flags before the command, and `--color`, as Cargo has them."""

import io
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from test_build import Base
from test_cargo_rattle import cargo_rattle

GREEN = "\x1b[1m\x1b[32m"


class BeforeTheCommand(Base):
    def test_quiet_before_the_command_is_quiet(self):
        folder = self.project()
        code, _, err = self.run_in(folder, "-q", "build", "--compiler", str(self.compiler))
        self.assertEqual(code, 0, err)
        self.assertNotIn("Compiling", err)

    def test_it_stands_before_a_short_name_too(self):
        folder = self.project()
        code, _, err = self.run_in(folder, "--color", "always", "b", "--compiler", str(self.compiler))
        self.assertEqual(code, 0, err)
        self.assertIn(GREEN, err)

    def test_offline_is_not_dropped_where_a_command_has_none(self):
        folder = self.project()
        code, _, err = self.run_in(folder, "--offline", "fmt")
        self.assertEqual(code, 2, err)
        self.assertIn("takes no --offline", err)

    def test_quiet_is_no_refusal_where_there_is_nothing_to_quiet(self):
        folder = self.project()
        code, _, err = self.run_in(folder, "-v", "tree")
        self.assertEqual(code, 0, err)


class Colors(Base):
    def status_lines(self, *argv, env=()):
        folder = self.project()
        with mock.patch.dict(os.environ, dict(env)):
            code, _, err = self.run_in(folder, "build", "--compiler", str(self.compiler), *argv)
        self.assertEqual(code, 0, err)
        self.assertIn("Compiling", err)
        return err

    def test_no_colors_in_what_is_not_a_terminal(self):
        self.assertNotIn("\x1b", self.status_lines())

    def test_color_always_colors_the_verbs(self):
        self.assertIn(GREEN + "   Compiling\x1b[0m hello", self.status_lines("--color", "always"))

    def test_cargo_term_color_says_it_and_the_flag_wins(self):
        self.assertIn(GREEN, self.status_lines(env={"CARGO_TERM_COLOR": "always"}))

    def test_never_wins_over_the_environment(self):
        self.assertNotIn("\x1b", self.status_lines("--color=never", env={"CARGO_TERM_COLOR": "always"}))

    def test_cargo_term_color_never_holds_on_a_terminal(self):
        class Terminal(io.StringIO):
            def isatty(self):
                return True

        with mock.patch.object(cargo_rattle.sys, "stderr", Terminal()), \
                mock.patch.object(cargo_rattle, "_enable_vt", lambda which=-11: True), \
                mock.patch.object(cargo_rattle, "_color_choice", None), \
                mock.patch.dict(os.environ, {"CARGO_TERM_COLOR": "never", "TERM": "xterm"}):
            self.assertFalse(cargo_rattle._colors())

    def test_the_tests_start_without_the_color_settings_of_their_caller(self):
        code = "import os, test_cargo_rattle; print(sorted({'CARGO_TERM_COLOR', 'NO_COLOR', 'FORCE_COLOR'} & set(os.environ)))"
        env = dict(os.environ, CARGO_TERM_COLOR="always", NO_COLOR="1", FORCE_COLOR="1")
        done = subprocess.run([sys.executable, "-B", "-c", code], cwd=Path(__file__).resolve().parent, env=env,
                              capture_output=True, text=True)
        self.assertEqual(done.stdout, "[]\n", done.stderr)

    def test_no_color_holds_on_a_terminal(self):
        class Terminal(io.StringIO):
            def isatty(self):
                return True

        with mock.patch.object(cargo_rattle.sys, "stderr", Terminal()), \
                mock.patch.object(cargo_rattle, "_enable_vt", lambda which=-11: True), \
                mock.patch.object(cargo_rattle, "_color_choice", None), \
                mock.patch.dict(os.environ, {"NO_COLOR": "", "TERM": "xterm"}):
            os.environ.pop("CARGO_TERM_COLOR", None)
            os.environ.pop("NO_COLOR")
            self.assertTrue(cargo_rattle._colors())
            os.environ["NO_COLOR"] = "1"
            self.assertFalse(cargo_rattle._colors())

    def test_no_escape_of_a_name_gets_through_the_colored_line(self):
        out = io.StringIO()
        with mock.patch.object(cargo_rattle.sys, "stderr", out), \
                mock.patch.object(cargo_rattle, "_color_choice", "always"):
            cargo_rattle.say("Compiling", "a\x1b[2Jb")
        self.assertNotIn("\x1b[2J", out.getvalue())


if __name__ == "__main__":
    unittest.main()
