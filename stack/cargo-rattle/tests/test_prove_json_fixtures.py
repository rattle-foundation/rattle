# Copyright 2026 Rattle Foundation contributors
# SPDX-License-Identifier: Apache-2.0

"""The two packages in fixtures/prove-json, one proved and one refused, each with the whole output of
`prove --message-format json`, for a reader of the format to test against. made-by.json names the compiler.

`Replayed` needs no compiler: a stand-in says what the compiler said (the folder `compiler/` of each), and the
lines have to be those of output.jsonl. `Real` runs where $RATTLE_COMPILER names a compiler package, so that a
compiler that says something else is noticed too. `Checked` keeps the list `checked` of the last line honest.

To make output.jsonl again, run `prove --no-cache --message-format json` in a copy of `package/`, and keep what
the compiler said in `compiler/`.

Run: python3 -m unittest discover -s tests -v
"""

import json
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

from test_build import Base
from test_cargo_rattle import cargo_rattle
from test_prove import Exec, ProveBase

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "prove-json"
COMPILER = os.environ.get("RATTLE_COMPILER")  # read here: a test's set-up clears it


def lines_of(text):
    return [json.loads(line) for line in text.splitlines()]


def output_of(name):
    return lines_of((FIXTURES / name / "output.jsonl").read_text(encoding="utf-8"))


class Replayed(ProveBase):
    """The stand-in writes the lists of functions, and fails where the compiler did, with its text."""

    def replay(self, name, *extra, lists=None, exports=None, used_from=None):
        said, plain = FIXTURES / name / "compiler", Exec()
        folder = self.work / name
        shutil.copytree(FIXTURES / name / "package", folder)

        def run(command, cwd, env, what):
            step = command[1]
            crate = command[command.index("--crate-name") + 1]
            kind = crate + (".tests" if "--tests" in command else "")
            out = Path(command[command.index("--output") + 1])
            if step == "contract-list":
                text = (said / (kind + ".contract-list.jsonl")).read_text(encoding="utf-8")
                out.write_text(lists(kind, text) if lists else text, encoding="utf-8")
                return 0, "", ""
            refusal = said / (kind + "." + step + ".stderr.txt")
            if refusal.is_file():
                return 1, "", refusal.read_text(encoding="utf-8")
            result = plain(command, cwd, env, what)
            names = said / (kind + ".exports.json")
            if step == "theorem" and names.is_file():
                spelled = json.loads(names.read_text(encoding="utf-8"))
                spelled = exports(kind, spelled) if exports else spelled
                module = Path(str(out) + ".cache") / ("Rattle-%s-crate-src.oantt" % crate)
                module.parent.mkdir(parents=True, exist_ok=True)
                said_by = {"exports": [{"spelling": s} for s in spelled], "uses": []}
                if used_from:  # as for a large crate: the module has the names from other modules
                    said_by = {"exports": [], "uses": [
                        {"spelling": s, "pub": True, "of": "%s.%s" % (used_from % crate, s)} for s in spelled]}
                module.write_text("--@ interface %s\n" % json.dumps(said_by), encoding="utf-8")
            return result

        with mock.patch.object(cargo_rattle, "_prove_exec", run):
            status, out, err = self.prove(folder, "--message-format", "json", *extra)
        return status, lines_of(out), err

    def test_the_proved_package_gives_its_output(self):
        status, lines, err = self.replay("proved")
        self.assertEqual(status, 0, err)
        self.assertEqual(lines, output_of("proved"))

    def test_the_refused_package_gives_its_output(self):
        status, lines, err = self.replay("refused")
        self.assertEqual(status, 101, err)
        self.assertEqual(lines, output_of("refused"))

    def test_the_outputs_say_what_the_page_says_of_them(self):
        goal, end = output_of("refused")
        self.assertEqual((goal["reason"], goal["exact_to"]), ("goal", "line"))
        self.assertNotIn("checked", end)
        (end,) = output_of("proved")
        self.assertNotIn("checked_may_lack", end)
        self.assertEqual([f["declaration"] for f in end["checked"]],
                         ["midpoint", "impl-Counter-left", "main", "tests-halfway"])


class Checked(Replayed):
    """A function that was not checked is never in `checked`."""

    # not the tests of the class above once more
    test_the_proved_package_gives_its_output = None
    test_the_refused_package_gives_its_output = None
    test_the_outputs_say_what_the_page_says_of_them = None

    def declarations(self, **changes):
        status, (end,), err = self.replay("proved", **changes)
        self.assertEqual(status, 0, err)
        return [f["declaration"] for f in end["checked"]], end.get("checked_may_lack", False)

    def test_a_foreign_function_is_not_in_it_though_the_theorem_names_it(self):
        names = json.loads((FIXTURES / "proved" / "compiler" / "proved.exports.json").read_text(encoding="utf-8"))
        self.assertIn("getpid", names)
        found, may_lack = self.declarations()
        self.assertNotIn("getpid", found)
        self.assertFalse(may_lack)  # its contract is taken on trust: `assumed` names it

    def test_a_function_that_the_theorem_does_not_name_is_not_in_it(self):
        def planted(kind, text):
            lines = lines_of(text)
            one = next(x for x in lines if x.get("path") == "proved::midpoint")
            lines.insert(0, dict(one, path="proved::never_checked", name="never_checked"))
            return "".join(json.dumps(x) + "\n" for x in lines)
        found, may_lack = self.declarations(lists=planted)
        self.assertNotIn("never_checked", found)
        self.assertIn("midpoint", found)
        self.assertTrue(may_lack)

    def test_a_test_counts_only_by_the_theorem_with_the_tests(self):
        def moved(kind, names):
            return [n for n in names if n != "tests-halfway"] if kind.endswith(".tests") else names + ["tests-halfway"]
        found, may_lack = self.declarations(exports=moved)
        self.assertNotIn("tests-halfway", found)
        self.assertTrue(may_lack)

    def test_two_functions_with_one_spelling_are_both_left_out(self):
        def twice(kind, text):
            lines = lines_of(text)
            one = next((x for x in lines if x.get("path") == "proved::impl-Counter::left"), None)
            if one:
                lines.insert(0, dict(one, path="proved::impl::Counter::left"))
            return "".join(json.dumps(x) + "\n" for x in lines)
        found, may_lack = self.declarations(lists=twice)
        self.assertNotIn("impl-Counter-left", found)
        self.assertTrue(may_lack)

    def test_a_large_crates_names_are_those_that_it_uses_from_its_pieces(self):
        found, may_lack = self.declarations(used_from="Rattle-%s-crate-src.piece'3")
        self.assertEqual(found, [f["declaration"] for f in output_of("proved")[0]["checked"]])
        self.assertFalse(may_lack)

    def test_a_name_used_from_another_module_is_no_function_of_the_crate(self):
        self.assertEqual(self.declarations(used_from="Rattle-%s-contracts"), ([], True))

    def test_without_a_whole_list_it_says_that_it_may_lack_some(self):
        found, may_lack = self.declarations(lists=lambda kind, text: "")
        self.assertEqual((found, may_lack), ([], True))

    def test_without_the_theorems_list_of_names_it_is_empty_and_says_so(self):
        with mock.patch.object(cargo_rattle, "_named_functions", lambda theorem, pieces=False: None):
            self.assertEqual(self.declarations(), ([], True))

    def test_control_a_list_that_took_contract_list_alone_would_hold_the_planted_one(self):
        with mock.patch.object(cargo_rattle, "_named_functions", lambda theorem, pieces=False: Everything()):
            with self.assertRaises(AssertionError):
                self.test_a_function_that_the_theorem_does_not_name_is_not_in_it()


class Everything(list):
    """A theorem's list of names that has every name. `prove` writes the list into its record, so it is a list."""

    def __init__(self):
        super().__init__([""])

    def __contains__(self, name):
        return True


# the Windows package comes without the kit: it is a second download
HAS_KIT = bool(COMPILER) and (sys.platform.startswith("linux")
                              or (sys.platform == "win32" and (Path(COMPILER) / "prove" / "KIT.json").is_file()))


@unittest.skipUnless(HAS_KIT,
                     "needs a compiler package with a proof kit in $RATTLE_COMPILER")
class Real(Base):  # not ProveBase, which puts a stand-in in the place of the compiler
    """The outputs were made on Linux. Windows has to give the same: also there the proof is about the program for Linux."""
    windows = os.name == "nt"

    def test_the_compiler_gives_the_outputs(self):
        for name, wanted in (("proved", 0), ("refused", 101)):
            folder = self.work / ("real-" + name)
            shutil.copytree(FIXTURES / name / "package", folder)
            status, out, err = self.run_in(folder, "prove", "--message-format", "json", "--no-cache",
                                           "--compiler", COMPILER)
            self.assertEqual(status, wanted, err)
            self.assertEqual(lines_of(out), output_of(name), name)


if __name__ == "__main__":
    unittest.main()
