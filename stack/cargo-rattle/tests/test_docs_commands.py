# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""GUIDE.md has a table of what is not there yet. A command that has been added since has to leave it.

Run: python3 -m unittest discover -s tests -v
"""

import re
import unittest

from test_cargo_rattle import SCRIPT, run_cargo_rattle


def missing_commands():
    """The names in the table's first column, of the rows that hold nothing but names."""
    text = (SCRIPT.parent / "GUIDE.md").read_text(encoding="utf-8")
    table = text.split("## What is not there yet\n", 1)[1].split("\n## ", 1)[0]
    cells = [line.split("|")[1].strip() for line in table.splitlines() if line.startswith("| ")]
    return [name for cell in cells if re.fullmatch(r"`[^`]+`(, `[^`]+`)*", cell) for name in re.findall(r"`([^`]+)`", cell)]


class DocsCommands(unittest.TestCase):
    def test_no_command_is_in_the_table_of_what_is_not_there_yet(self):
        names = missing_commands()
        self.assertIn("review", names)  # the table was found and read
        for name in names:
            with self.subTest(name):
                code, _, err = run_cargo_rattle(name, "--help")
                self.assertNotEqual(code, 0, "`cargo rattle %s` exists" % name)
                self.assertIn("invalid choice", err)


if __name__ == "__main__":
    unittest.main()
