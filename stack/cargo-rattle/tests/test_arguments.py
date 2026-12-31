# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0
"""What the options of the command line are stored as. `args.NAME` is read by functions that many commands share, so
an option that takes a name of theirs changes what they do: `strength --examples` once chose the programs of
examples/ and asked nothing."""
import argparse
import sys
import unittest
from unittest import mock

from test_cargo_rattle import cargo_rattle


def _commands():
    """(name, parser) for the command line and every command and subcommand of it."""
    class Built(Exception):
        pass

    def grab(parser, *args, **kwargs):
        raise Built(parser)

    with mock.patch.object(cargo_rattle._Parser, "parse_known_args", grab), \
            mock.patch.object(sys, "argv", ["cargo-rattle", "build"]):
        try:
            cargo_rattle.main()
        except Built as built:
            todo = [("", built.args[0])]
    seen = set()
    while todo:
        name, parser = todo.pop()
        yield name, parser
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                for word, sub in action.choices.items():
                    if id(sub) not in seen:  # an alias has the parser of its command
                        seen.add(id(sub))
                        todo.append(((name + " " + word).strip(), sub))


class Arguments(unittest.TestCase):
    def test_no_command_stores_two_options_in_one_name(self):
        twice = []
        for name, parser in _commands():
            stored = {}
            for action in parser._actions:
                if action.dest != argparse.SUPPRESS:
                    stored.setdefault(action.dest, []).append(action.option_strings or [action.dest])
            twice += [(name, dest, options) for dest, options in stored.items() if len(options) > 1]
        self.assertEqual(twice, [])

    def test_the_names_that_choose_targets_are_stored_only_where_they_choose_them(self):
        # `pick_targets` reads these from every command that builds: a command that stores something else under one
        # of them has to give its option another `dest`.
        stores = {"example": set(), "examples": set()}
        for name, parser in _commands():
            for action in parser._actions:
                if action.dest in stores:
                    stores[action.dest].add(name)
        self.assertEqual(stores, {"example": {"build", "run", "test"}, "examples": {"build", "test"}})


if __name__ == "__main__":
    unittest.main()
