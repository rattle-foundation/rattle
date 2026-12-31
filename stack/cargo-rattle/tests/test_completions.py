# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0
"""`completions SHELL`: made from the parser, so that it names what is there and no more."""

import os
import re
import shutil
import subprocess
import unittest

from test_cargo_rattle import run_cargo_rattle

SHELLS = ("bash", "zsh", "fish", "powershell")


def script(shell):
    code, out, err = run_cargo_rattle("completions", shell)
    assert code == 0, err
    return out


class Completions(unittest.TestCase):
    def commands(self):
        said = run_cargo_rattle("--help")[1]
        return re.search(r"\{([a-z,-]+)\}", said).group(1).split(",")

    def test_each_script_names_each_command_and_its_options(self):
        for shell in SHELLS:
            with self.subTest(shell):
                text = script(shell)
                self.assertEqual([c for c in self.commands() if not re.search(r"(?<![\w-])%s(?![\w-])" % c, text)], [])
                self.assertIn("examples", text)
                self.assertIn("warm-up-time", text)

    def test_what_is_not_in_the_help_is_not_offered(self):
        table = re.search(r"^        'test' = '([^']*)'$", script("powershell"), re.M).group(1).split()
        self.assertIn("--no-fail-fast", table)
        self.assertNotIn("--all-targets", table)

    def test_the_commands_below_a_command_and_the_flags_before_it_are_there(self):
        text = script("powershell")
        self.assertRegex(text, r"'toolchain install' = '")
        top = re.search(r"^        '' = '([^']*)'$", text, re.M).group(1).split()
        self.assertIn("--locked", top)
        self.assertIn("'build|--color' = 'auto always never'", text)

    def test_it_is_cargo_rattle_that_is_completed(self):
        for shell, line in (("bash", "complete -o default -F _cargo_rattle cargo-rattle"), ("zsh", "#compdef cargo-rattle"),
                            ("fish", "complete -c cargo-rattle "), ("powershell", "-CommandName cargo-rattle ")):
            self.assertIn(line, script(shell))


class InBash(unittest.TestCase):
    @unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "needs bash")
    def test_bash_completes_with_it(self):
        def complete(*words):
            run = script("bash") + '\nCOMP_WORDS=(%s); COMP_CWORD=%d; _cargo_rattle; echo "${COMPREPLY[*]}"\n' % (
                " ".join("'%s'" % w for w in words), len(words) - 1)
            return subprocess.run(["bash", "-c", run], capture_output=True, text=True, check=True).stdout.split()

        self.assertEqual(complete("cargo-rattle", "bu"), ["build"])
        self.assertEqual(complete("cargo-rattle", "build", "--rel"), ["--release"])
        self.assertEqual(complete("cargo-rattle", "-q", "toolchain", "ins"), ["install"])
        self.assertEqual(complete("cargo-rattle", "build", "--color", "a"), ["auto", "always"])
        self.assertEqual(complete("cargo-rattle", "build", ""), [])  # no word of its own there: files


if __name__ == "__main__":
    unittest.main()
