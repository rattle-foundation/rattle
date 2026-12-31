# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""What somebody who comes from Cargo types: `b`, `c`, `r`, `t`, `rm`, `help COMMAND` and `--frozen`. No compiler is
started.

Run: python3 -m unittest discover -s tests -v
"""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from test_cargo_rattle import _cwd, cargo_rattle, run_cargo_rattle


class Habits(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.dir = Path(temporary.name).resolve()
        home = mock.patch.object(cargo_rattle, "_home", lambda: self.dir / "home")
        home.start()
        self.addCleanup(home.stop)

    def run_here(self, *argv):
        with _cwd(self.dir):
            try:
                return run_cargo_rattle(*argv)
            except SystemExit as e:  # `--help`
                return e.code, "", ""

    def usage_of(self, *argv):
        out = []
        with mock.patch("argparse.ArgumentParser.print_help", lambda self, file=None: out.append(self.prog)):
            code = self.run_here(*argv)[0]
        self.assertEqual(code, 0, argv)
        return out

    def test_the_short_names_of_cargo(self):
        for short, command in (("b", "build"), ("c", "check"), ("r", "run"), ("t", "test"), ("rm", "remove")):
            with self.subTest(short):
                self.assertEqual(self.usage_of(short, "--help"), ["cargo rattle " + command])

    def test_an_alias_of_your_own_wins_over_a_short_name(self):
        (self.dir / "home").mkdir()
        (self.dir / "home" / "config.toml").write_text('[alias]\nb = "check"\n', encoding="utf-8")
        with mock.patch.object(cargo_rattle, "read_config", lambda *_: {
                "alias": {"b": ["check"]}, "theirs": {}, "replaced": {}}):
            self.assertEqual(self.usage_of("b", "--help"), ["cargo rattle check"])

    def test_help_and_the_name_of_a_command(self):
        for argv, shown in ((("help", "build"), "cargo rattle build"), (("help", "t"), "cargo rattle test"),
                            (("help",), "cargo rattle")):
            with self.subTest(argv):
                self.assertEqual(self.usage_of(*argv), [shown])

    def test_frozen_is_locked_and_offline(self):
        (self.dir / "src").mkdir()
        (self.dir / "src" / "main.rt").write_text("fn main() {}\n", encoding="utf-8")
        (self.dir / "Rattle.json").write_text(json.dumps({
            "name": "app", "version": "0.1.0", "crates": {"app": {"path": ".", "deps": ["std"]}},
            "packages": {"dep": {"version": "0.1.0", "url": "https://example.org/dep-0.1.0.zip",
                                 "sha256": "0" * 64}}}), encoding="utf-8")
        for command in ("build", "check", "run", "test", "bench", "prove"):
            with self.subTest(command):
                seen = []
                name = "cmd_" + command

                def fake(args):
                    seen.append((args.locked, args.offline))

                with mock.patch.object(cargo_rattle, name, fake):
                    code, _, err = self.run_here(command, "--frozen")
                self.assertEqual((code, seen), (0, [(True, True)]), err)
