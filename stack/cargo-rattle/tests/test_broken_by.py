# Copyright 2026 Open Rattle contributors
# SPDX-License-Identifier: Apache-2.0

"""Tests for the values that `prove` says under a refused goal ("broken by", in cargo-rattle).

`tests/fixtures/broken-by/` holds what the real compiler printed for twelve small functions with a wrong
contract or a real bug (recorded on the Linux machine with preview 2's compiler, 23 December 2026), each with
its source, and the words of `omega` for two goals that the default tactic leaves with no values. So when the
compiler's wording changes, the reader fails here, and does not go silent.

What these tests keep: the values are read from the notes of a goal and named as the user names them; a
line is "ran" only when the function really was built and run on them, and says "fits" (never "counterexample")
otherwise; a run is only for the clause of the `ensures`, never for a loop; a clause that holds for the run is
said to hold. `Controls` plants each fault and shows that its test would then fail.

Run: python3 -m unittest discover -s tests -v
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from test_build import write
from test_cargo_rattle import SCRIPT, cargo_rattle
from test_prove import REAL
from test_prove_json import JsonBase, Says, lines_of

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "broken-by"
PAGE = SCRIPT.parent / "PROVE-JSON.md"


def text_of(name):
    return (FIXTURES / (name + ".txt")).read_text(encoding="utf-8")


def source_of(name):
    return (FIXTURES / (name + ".lib.rt")).read_text(encoding="utf-8")


def goals_of(name):
    """[(function, goal)] of the fixture's text, as the reader sees them."""
    out = []
    for lines in cargo_rattle._blocks_of(text_of(name))[0]:
        block = cargo_rattle._parse_block(lines)
        head = cargo_rattle._GOALS_HEAD.match(block["message"])
        if head:
            out += [(head.group(1), g) for g in cargo_rattle._parse_goals(block["body"], head.group(1))]
    return out


CASES = ["c01-midpoint", "c02-abs", "c03-distance", "c04-clamp", "c05-withdraw", "c06-sum3", "c07-bump",
         "c08-largest", "c09-find", "c10-twice", "c11-count", "c12-last"]

# What the notes of each goal give, by goal: (the user's name, the number) in the order that `say` shows them.
VALUES = {
    "c01-midpoint": {"overflow_add-result": [("a", 2147483648), ("b", 2147483648)]},
    "c02-abs": {"overflow_neg-result": [("x", -2147483648)]},
    "c03-distance": {"overflow_sub-result": [("a", 0), ("b", 1)], "returns": [("a", 0), ("b", 1)]},
    "c04-clamp": {"returns": [("x", 0), ("lo", 1), ("hi", 2), ("value", 2)]},
    "c05-withdraw": {"overflow_sub-balance": [("balance.old", 0), ("amount", 1)],
                     "returns": [("balance.old", 0), ("balance.new", 0), ("amount", 1)]},
    "c06-sum3": {"returns": [("a", 1), ("b", 0), ("c", 0)]},
    "c07-bump": {"returns": [("x.old", 0), ("x.new", 1)]},
    # no values: the default tactic printed none for these goals (the compiler's text has no such note)
    "c08-largest": {"in_bounds-v": None, "returns": None},
    "c09-find": {"loop-lo-smaller": None},
    "c10-twice": {"loop-i-preserved": [("n", 1), ("now.i", 0), ("now.s", 0), ("s", 3), ("i", 1)]},
    "c11-count": {"loop-i-preserved": [("n", 6), ("now.i", 5), ("i", 6)], "returns": [("n", 0), ("now.i", 1)]},
    "c12-last": {"overflow_sub-len": None, "in_bounds-v": None},
}


class Probe:
    """The stand-in for `_bb_exec`: the build says yes and keeps the program, the run prints what it is told."""

    def __init__(self, *outputs, build=0):
        self.outputs, self.build, self.calls, self.programs = list(outputs), build, [], []

    def __call__(self, command, seconds):
        self.calls.append(list(command))
        if Path(command[0]).name in ("rattle", "rattle.exe"):
            app = [a for a in command if a.startswith("app=")][0]
            self.programs.append(Path(app.split("=", 1)[1].split(",")[0]).read_text(encoding="utf-8"))
            return self.build, "" if self.build == 0 else "error: does not compile\n"
        return 0, self.outputs.pop(0)


class Reading(unittest.TestCase):
    def test_the_raw_witness_keeps_an_argument_or_step_the_summary_cannot_print(self):
        end = ": the hypotheses hold, and the goal fails, since `p` does not hold"
        for extra in ("`known.args.s` = `Rattle.app.types.Line 1`", "`known.loop-i.i` = `idx`",
                      "`known.if-x.value` = `opaque`", "`known.if-y.value` = `2`, `known.if-z.value` = `3`"):
            note = "Take `known.args.a` = `0`, " + extra + end
            self.assertEqual(cargo_rattle._bb_repeated([note]), set(), extra)
    def test_false_conjunct_uses_the_binding_of_result_not_a_similar_name(self):
        values = [("known.args.a", "a", "arg", 0), ("known.args.b", "b", "arg", 1),
                  ("known.if-a-b.value", "value", "step", 1)]
        goal = "⟦(a ≤ result) × (b ≤ result) × (result ≤ a)⟧ where a = args.a, b = args.b, result = if-a-b.value"
        answer = {"claim": "result ≤ a", "numbers": "1 ≤ 0"}
        self.assertEqual(cargo_rattle._bb_conjunct(goal, values), answer)
        self.assertEqual(cargo_rattle._bb_conjunct(goal, [(None, "a", "arg", 0), (None, "b", "arg", 1),
                                                          (None, "result", "step", 1)]), answer)
        for unknown in (goal.replace("if-a-b.value", "match-a.value"), goal.replace("result ≤ a", "a ≤ result"),
                        goal.replace(" × ", " ⊎ ", 1), goal.replace(" × ", " → ", 1), goal.replace("b ≤", "other ≤")):
            self.assertIsNone(cargo_rattle._bb_conjunct(unknown, values), unknown)

    def test_only_complete_repetitions_are_removed(self):
        first = "Take `known.args.a` = `0`: the hypotheses hold, and the goal fails, since `term`"
        self.assertEqual(cargo_rattle._bb_repeated([first]), set())
        self.assertEqual(cargo_rattle._bb_repeated([first, "keep this", "does not hold"]), set())
        self.assertEqual(cargo_rattle._bb_repeated([first, "does not hold", "other advice"]), {0, 1})
    def test_the_values_of_each_recorded_goal_are_read_in_the_users_names(self):
        for case in CASES:
            for function, goal in goals_of(case):
                with self.subTest(case=case, goal=goal["name"]):
                    wanted = VALUES[case][goal["name"]]
                    values, caveat, zero = cargo_rattle._bb_read(goal["notes"])
                    if wanted is None:
                        self.assertFalse(values)
                        continue
                    self.assertEqual(sorted((n, v) for _, n, _, v in values), sorted(wanted))

    def test_every_recorded_goal_is_in_the_table(self):
        for case in CASES:
            self.assertEqual(sorted(g["name"] for _, g in goals_of(case)), sorted(VALUES[case]), case)

    def test_the_words_of_omega_give_its_values_and_what_it_left_out(self):
        for case, wanted in (("omega-c12", [("v.len()", 0)]),
                             ("omega-c09", [("hi", 1), ("now.hi", 1), ("v.len()", 1), ("key", 1)])):
            note = (FIXTURES / (case + ".txt")).read_text(encoding="utf-8").strip()
            values, caveat, zero = cargo_rattle._bb_read([note])
            self.assertEqual([(n, v) for _, n, _, v in values], wanted)
            self.assertIn("did not read", caveat)

    def test_take_can_wrap_in_the_values_or_at_the_colon(self):
        # preview 3, c04-clamp and c05-withdraw. A break at the colon leaves no colon.
        for notes, wanted in [
            (["Take `known.args.lo` = `1`, `known.args.hi` = `2`",
              "`known.args.x` = `0`, `known.if-x-lo.value` = `2`: the hypotheses hold, and the goal fails, since",
              "`known.args.other` = `9` does not hold"],
             [("lo", 1), ("hi", 2), ("x", 0), ("value", 2)]),
            (["Take `known.args.balance.new` = `0`, `known.args.balance.old` = `0`, `known.args.amount` = `1`",
              "the hypotheses hold, and the goal fails, since `known.args.other` = `9` does not hold"],
             [("balance.new", 0), ("balance.old", 0), ("amount", 1)]),
        ]:
            with self.subTest(notes=notes):
                values, _, _ = cargo_rattle._bb_read(notes)
                self.assertEqual([(n, v) for _, n, _, v in values], wanted)

    def test_take_without_a_failure_is_not_evidence(self):
        take = "Take `known.args.x` = `3`"
        self.assertEqual(cargo_rattle._bb_read([take, "the hypotheses hold"]), (None, None, False))
        values, _, _ = cargo_rattle._bb_read([take, "All of that holds, and the goal fails, at `known.args.y` = 4"])
        self.assertEqual([(n, v) for _, n, _, v in values], [("y", 4)])

    def test_the_values_that_the_compiler_says_are_taken_as_they_are(self):
        start = "all that is known holds, and the goal fails, at "
        read = lambda text: cargo_rattle._bb_read([start + text, "Take `known.args.a` = `5`: the hypotheses hold, "
                                                                 "and the goal fails, since it does not hold"])
        values, caveat, zero = read("v = [7, 9], p = { x: 1, y: -2 }, o = Some((3, 4)), balance.old = 5, "
                                    "w.len() = 2, w[0] = 7, now.i = 6, if-a.value = NaN (quiet, payload 0), result = 2, usize::BITS = 32")
        self.assertEqual([(n, v, g) for _, n, g, v in values], [
            ("v", "[7, 9]", "arg"), ("p", "{ x: 1, y: -2 }", "arg"), ("o", "Some((3, 4))", "arg"),
            ("balance.old", 5, "arg"), ("w.len()", 2, "arg"), ("w[0]", 7, "arg"), ("now.i", 6, "loop"),
            ("if-a.value", "NaN (quiet, payload 0)", "step"), ("result", 2, "step"),
            ("usize::BITS", 32, "step")])
        self.assertEqual((caveat, zero), (None, False))
        # a line that is cut off or has other words is not half read: the tactic's own values are
        for broken in ("v = [7", "a is 3", "1a = 3"):
            values, _, _ = read(broken)
            self.assertEqual([(n, v) for _, n, _, v in values], [("a", 5)], broken)

    def test_the_compilers_own_line_is_read_for_lists_options_floats_and_structs(self):
        # `checked.txt` is what the compiler printed for `rattle/tests/prover/values.sh`
        read = {function: cargo_rattle._bb_read(goal["notes"])[0] for function, goal in goals_of("checked")}
        said = {function: values and [(n, v) for _, n, _, v in values] for function, values in read.items()}
        self.assertEqual(said, {
            "number": [("a", 3), ("usize::BITS", 32)],
            "option": [("o", "None"), ("result", 0)],
            "list": [("v.now", "[2, 0]"), ("result", 0), ("usize::BITS", 32)],
            "array": [("a", "[2, 0, 0]"), ("result", 0), ("usize::BITS", 32)],
            "larger": [("a", "-inf"), ("b", "inf"), ("result", "inf")],
            "below": [("a", "-inf")],
            "variant": [("s", "Line(1)"), ("result", 1)],
            "field": [("p.y", 0), ("p.x", 0)],
            "changed": [("x.new", 1), ("x.old", 0), ("p.0", 1)],
            "whole": [("p.y", 0), ("q.y", 1), ("p.x", 0), ("q.x", 0)],
            "behind": [("x.now", 4294967295)],
            "clock": [("c.now", 1), ("c.end", 0)],
            "position": [("args.now.i", 9), ("result", 10)],
            "declared": [("count!", 255)],
            "unknown": None})
        self.assertEqual([group for _, _, group, _ in read["position"]], ["arg", "step"])

    def test_a_goal_about_a_parameter_behind_a_reference_is_computed(self):
        # the goal says `args.x.now`, and so does the value
        goal = dict(goals_of("checked"))["behind"]
        values, _, _ = cargo_rattle._bb_read(goal["notes"])
        self.assertEqual(cargo_rattle._bb_claim(goal["text"], values, goal["notes"]), {
            "claim": "(x.now + 1) < (2 ^ 32)", "numbers": "(4294967295 + 1) < (2 ^ 32)"})

    def test_a_claim_about_a_parameter_that_is_said_with_its_path_is_computed(self):
        notes = ["all that is known holds, and the goal fails, at args.now.i = 255, loop-i.i = 3, a = 1",
                 "Take `known.args.now.i` = `255`, `known.loop-i.i` = `3`, `known.args.a` = `1`"]
        values, _, _ = cargo_rattle._bb_read(notes)
        self.assertEqual(cargo_rattle._bb_claim("(args.now.i + args.a) < (2 ^ 8)", values, notes), {
            "claim": "(args.now.i + a) < (2 ^ 8)", "numbers": "(255 + 1) < (2 ^ 8)"})

    def test_a_field_of_a_parameter_called_args_is_not_taken_for_another_parameter(self):
        def claim(message, said, terms):
            notes = ["all that is known holds, and the goal fails, at " + said, "Take " + terms]
            return cargo_rattle._bb_claim(message, cargo_rattle._bb_read(notes)[0], notes)
        terms = "`known.args.args.i` = `255`, `known.args.i` = `1`"
        for said in ("args.i = 255, i = 1", "i = 1, args.i = 255"):
            self.assertEqual(claim("(args.args.i + args.i) < (2 ^ 8)", said, terms), {
                "claim": "(args.i + i) < (2 ^ 8)", "numbers": "(255 + 1) < (2 ^ 8)"}, said)
        # nothing is computed for a parameter of which no value is said
        self.assertIsNone(claim("args.i < 9", "args.i = 255", "`known.args.args.i` = `255`"))

    def test_a_name_that_a_macro_gives_is_kept_with_its_mark(self):
        goal = dict(goals_of("checked"))["declared"]
        without = [note for note in goal["notes"] if not note.startswith("all that is known holds")]
        self.assertEqual(len(without), len(goal["notes"]) - 1)
        for notes in (goal["notes"], without):  # what the compiler says, and the tactic's own term
            values, _, _ = cargo_rattle._bb_read(notes)
            self.assertEqual([(n, g, v) for _, n, g, v in values], [("count!", "arg", 255)])
            self.assertEqual(cargo_rattle._bb_claim(goal["text"], values, notes), {
                "claim": "(count! + 1) < (2 ^ 8)", "numbers": "(255 + 1) < (2 ^ 8)"})
        # a second one, a loop's variable, and the length of a list
        notes = ["The hypotheses hold, and the goal fails, at `known.args.count!2` = `1`, `known.loop-i!.i!` = `2`, "
                 "`length known.args.v!.now` = `3`"]
        self.assertEqual([(n, g) for _, n, g, _ in cargo_rattle._bb_read(notes)[0]],
                         [("count!2", "arg"), ("now.i!", "loop"), ("v!.len()", "arg")])

    def test_the_group_of_a_value_goes_by_the_tactics_own_term(self):
        start = "all that is known holds, and the goal fails, at "
        read = lambda text, terms: [(n, g) for _, n, g, _ in cargo_rattle._bb_read([start + text, "Take " + ", ".join(
            "`%s` = `1`" % term for term in terms)])[0]]
        # a parameter called `now`, and parameters with a field `value` or `result`
        self.assertEqual(read("now.old = 1, now.new = 1, p.value = 1, q.result = 1, now.v.now = [1], now.i = 1, f.value = 1", [
            "known.args.now.old", "known.args.now.new", "known.args.p.value", "known.args.q.result",
            "length known.loop-i.args.now.v.now", "known.loop-i.i", "known.f.value"]), [
            ("now.old", "arg"), ("now.new", "arg"), ("p.value", "arg"), ("q.result", "arg"), ("now.v.now", "arg"),
            ("now.i", "loop"), ("f.value", "step")])
        # where a parameter and a loop's variable share a name, the compiler says their paths
        self.assertEqual(read("args.now.i = 1, loop-i.i = 1", ["known.args.now.i", "known.loop-i.i"]), [
            ("args.now.i", "arg"), ("loop-i.i", "loop")])
        self.assertEqual(read("args.now.value = 1, loop-i.args.x = 1", ["known.args.now.value", "known.loop-i.args.x"]), [
            ("args.now.value", "arg"), ("loop-i.args.x", "arg")])
        self.assertEqual(read("args.now.i = 1, loop-i.i = 1", ["known.args.a"]), [("args.now.i", "arg"), ("loop-i.i", "loop")])
        # a loop's variable has the name too, so the name decides
        self.assertEqual(read("now.old = 1", ["known.args.now.old", "known.loop-i.old"]), [("now.old", "loop")])

    def test_names_that_have_no_name_of_the_users_are_dropped(self):
        name = cargo_rattle._bb_name
        self.assertEqual(name("known.args.a"), ("arg", "a"))
        self.assertEqual(name("known.args.v.now"), ("arg", "v.now"))
        self.assertEqual(name("known.loop-i.s"), ("loop", "now.s"))
        self.assertEqual(name("known.s.result"), ("step", "s"))
        self.assertEqual(name("length_in {𝓁} ℕ known.args.v.now"), ("arg", "v.len()"))
        for term in ("known.len.result", "known.loop-i.i-initial", "address_space known.target", "2 ^ usize_bits",
                     "Prim.Native.Nat.max known.args.a known.args.b", "known.this-call", "known.args"):
            self.assertIsNone(name(term), term)

    def test_numbers_that_are_not_whole_numbers_are_dropped_and_signed_ones_are_read(self):
        value = cargo_rattle._bb_value
        self.assertEqual(value("`RattleIntegers.Integer.negsuc 2147483647`"), -2147483648)
        self.assertEqual(value("`RattleIntegers.Integer.pos 7`"), 7)
        self.assertEqual(value("-3"), -3)
        self.assertIsNone(value("`record {}`"))

    def test_no_values_are_read_where_no_tactic_said_that_the_goal_fails(self):
        self.assertEqual(cargo_rattle._bb_read(["`grind_qf` finds no proof, but `known.args.a` = `1` is a fact"])[0], None)
        self.assertEqual(cargo_rattle._bb_read([])[0], None)


class Computing(unittest.TestCase):
    def holds(self, text, **env):
        return cargo_rattle._bb_holds(text, env)

    def test_arithmetic_stops_at_zero_and_binds_as_written(self):
        self.assertIs(self.holds("a - b ≡ 0", a=1, b=3), True)
        self.assertIs(self.holds("result + min a b ≡ max a b", result=1, a=0, b=1), True)
        self.assertIs(self.holds("result + min a b ≡ max a b", result=4294967295, a=0, b=1), False)
        self.assertIs(self.holds("2 + 3 * 4 ≡ 14"), True)
        self.assertIs(self.holds("2 ^ 3 ^ 2 ≡ 512"), True)
        self.assertIs(self.holds("7 / 2 ≡ 3 × 7 % 2 ≡ 1"), True)

    def test_and_or_and_implication_are_looser_than_a_comparison(self):
        self.assertIs(self.holds("a ≤ b × b ≤ c", a=1, b=2, c=3), True)
        self.assertIs(self.holds("a ≤ b × b ≤ c", a=1, b=2, c=1), False)
        self.assertIs(self.holds("a < b ⊎ b < a", a=1, b=1), False)
        self.assertIs(self.holds("a < b → b < a", a=2, b=1), True)

    def test_what_is_not_in_the_piece_is_not_computed(self):
        for text in ("length xs ≡ 1", "x <ℤ pos 100", "a ≡ b", "result ≡ ltb a 3", "a / 0 ≡ 1", "f a ≡ 1", "a ≡"):
            self.assertIsNone(self.holds(text, a=1), text)
        self.assertIsNone(self.holds("a + 1", a=1))  # a number is no statement
        self.assertIsNone(self.holds("2 ^ 4000 ≡ 1"))

    def test_the_clause_is_what_is_inside_the_brackets(self):
        self.assertEqual(cargo_rattle._bb_clause("⟦result ≡ x + x⟧ where x = args.x, result = args.x + args.x"), "result ≡ x + x")
        self.assertIsNone(cargo_rattle._bb_clause("(args.a + args.b) < (2 ^ 32)"))


class Signatures(unittest.TestCase):
    def sig(self, text):
        return cargo_rattle._bb_signature(text.splitlines())

    def test_a_plain_function_of_numbers_and_bools_has_one(self):
        self.assertEqual(self.sig("pub fn f(a: u32, b: bool, c: &mut i8) -> u64"),
                         ("f", [("a", "u32", False), ("b", "bool", False), ("c", "i8", True)], "u64"))
        self.assertEqual(self.sig("pub fn g(x: &mut u32)\n    requires { x.old < 100 }"), ("g", [("x", "u32", True)], None))
        self.assertEqual(self.sig("pub fn h() -> bool {"), ("h", [], "bool"))

    def test_anything_else_has_none(self):
        for text in ("fn f(a: u32) -> u32 {", "pub fn f<T>(a: T) -> T {", "pub fn f(v: &[u32]) -> u32 {",
                     "pub fn f(&self) -> u32 {", "pub fn f(a: u32) -> Vec<u32> {", "pub fn f(a: f64) -> u32 {",
                     "pub fn f(a: &u32) -> u32 {"):
            self.assertIsNone(self.sig(text), text)

    def test_the_names_of_the_parameters_come_in_the_order_of_the_source(self):
        self.assertEqual(cargo_rattle._bb_param_names(["pub fn f(v: &[u32], key: u32, mut n: usize) -> usize {"]),
                         ["v", "key", "n"])


class Setup(JsonBase):
    """A package of one library crate, as `cargo rattle new --lib` makes it, with the source of a fixture."""

    FLAGS = ("--run-values",)  # a run is only for the one who asks: the tests of the run ask

    def prove(self, folder, *extra):
        return super().prove(folder, *self.FLAGS, *extra)

    def lib(self, case, text=None):
        folder = self.work / "lib"
        name = case.split("-")[0]
        write(folder / "Rattle.json", json.dumps({"name": name, "version": "0.1.0",
                                                  "crates": {name: {"path": ".", "deps": ["std"]}}}))
        write(folder / "src" / "lib.rt", source_of(case))
        self.pkg = folder
        self.says(text if text is not None else text_of(case))
        return folder

    def human(self, *extra):
        status, out, err = self.prove(self.pkg, *extra)
        self.assertEqual(status, 101, err)
        return err

    def probe(self, *outputs, build=0):
        probe = Probe(*outputs, build=build)
        patcher = mock.patch.object(cargo_rattle, "_bb_exec", probe)
        patcher.start()
        self.addCleanup(patcher.stop)
        return probe


def said(err):
    """The lines that this adds: those that start `broken by:` or `values at this goal:`."""
    return [l.strip() for l in err.splitlines() if l.strip().startswith(("broken by:", "values at this goal:"))]


@REAL
class OpenGoals(unittest.TestCase):
    def test_the_first_goal_gets_the_arrow_but_all_goals_keep_their_own_place(self):
        source = (SCRIPT.parents[2] / "rattle/tests/prover/open_goals.rt").read_text(encoding="utf-8")
        def line(fragment):
            return next(i for i, row in enumerate(source.splitlines(), 1) if fragment in row)

        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp)
            cases = FIXTURES.parent / "strength"
            shutil.copy(cases / "Rattle.json", pkg)
            shutil.copytree(cases / "proofs", pkg / "proofs")
            write(pkg / "src/lib.rt", source)
            def prove(*options):
                run = subprocess.run([sys.executable, str(SCRIPT), "prove", "--no-cache", "--compiler",
                                      os.environ["RATTLE_COMPILER"], *options], cwd=pkg, capture_output=True,
                                     text=True, encoding="utf-8", timeout=300)
                self.assertEqual(run.returncode, 101, run.stderr)
                return run

            human = prove().stderr
            self.assertIn("the claim `result ≤ a` is false", human)
            self.assertIn(f"--> src/lib.rt:{line('let sum')}:5", human)
            self.assertNotIn(f"--> src/lib.rt:{line('sum * y')}:5", human)
            self.assertIn(f"--> src/lib.rt:{line('bytes[i]')}:5", human)
            goals = [g for g in lines_of(prove("--message-format", "json").stdout) if g["reason"] == "goal"]
            both = [g for g in goals if g["declaration"] == "two"]
            self.assertEqual([g["line"] for g in both], [line("let sum"), line("sum * y")])
            self.assertEqual([g["declaration_at"]["line"] for g in both], [line("fn two")] * 2)
            self.assertTrue(both[0]["notes"])


class Lines(Setup):
    def test_first_goals_line_and_indent_but_original_declaration_in_json(self):
        self.lib("c01-midpoint")
        self.probe()
        err = self.human()
        plain = self.prove(self.pkg, "--no-values")[2]
        self.assertIn(" --> src/lib.rt:5:1", plain)
        self.assertIn("  --> src/lib.rt:10:5\n   |\n10 |     (a + b) / 2\n   |     ^\n    values at this goal:", err)
        self.assertIn("The hypotheses hold, and the goal fails", err)  # not the repeated Take report
        goal = next(row for row in lines_of(self.json()[1]) if row["reason"] == "goal")
        self.assertEqual(goal["declaration_at"], {"line": 5, "column": 1})
        self.assertEqual((goal["line"], goal["column"]), (10, 5))

    def test_default_text_for_an_overflow_and_an_index_keeps_other_notes(self):
        self.lib("c01-midpoint")
        self.probe()
        for name, message, values, what, explanation in [
                ("overflow_add-result", "(args.a + args.b) < (2 ^ 32)", "a = 4294967295, b = 1",
                 '"`+` stays in range"', ", and the claim `(a + b) < (2 ^ 32)` is false for them ((4294967295 + 1) < (2 ^ 32))"),
                ("in_bounds-v", "args.i < (length args.v.now)", "i = 3, v.len() = 3",
                 '"the index into `v` is in bounds"', "")]:
            title = "error: `f` has goals that its tactic doesn't prove\n"
            place = " --> src/lib.rt:5:1\n  |\n5 | fn f()\n  | ^\n"
            goal = f"    goal {name}, line 5 : {message}\n"
            checked = f"      -- all that is known holds, and the goal fails, at {values}\n"
            advice = "      -- change the statement, or bring in a hypothesis\n"
            args = ", ".join(f"`known.args.{k}` = `{v}`" for k, v in (s.split(" = ") for s in values.split(", ")))
            take = (f"      -- Take {args}: the hypotheses hold, and the goal fails, since `term`\n"
                    "      -- does not hold\n")
            tail = "      -- a separate note\n    answer in proofs/:\n      pub f = grind_qf\n"
            text = title + place + goal + checked + advice + take + tail
            self.says(text)
            summary = (f"    values at this goal: in `f` (src/lib.rt:5), {what} does not follow. "
                       f"{values} fit everything that is known here{explanation}. "
                       "Either the code is wrong there, or an invariant or a `requires` is missing.\n")
            def block(*flags):
                output = self.human(*flags)
                return output[output.index(title):output.index("pub f = grind_qf") + len("pub f = grind_qf\n")]
            self.assertEqual(block(), title + place + summary + goal + advice + tail)
            self.assertEqual(block("--verbose"), title + place + summary + goal + checked + advice + take + tail)
            self.assertEqual(block("--no-values"), text)

    def test_missing_source_keeps_the_declaration_and_other_goals_keep_their_notes(self):
        first = "    goal in_bounds-v, line 2000 : 1 < 0\n      -- first note\n"
        self.lib("c01-midpoint", text_of("c01-midpoint").replace("    goal overflow", first + "    goal overflow"))
        self.probe()
        output = self.human()
        self.assertIn(" --> src/lib.rt:5:1", output)
        self.assertIn(first, output)
        self.assertIn("values at this goal: in `midpoint` (src/lib.rt:10)", output)

    def test_no_values_is_the_text_as_it_was(self):
        for case in CASES:
            self.lib(case)
            self.probe()
            status, out, err = self.prove(self.pkg, "--no-values")
            self.assertEqual(said(err), [], case)
            self.assertIn(text_of(case).strip().splitlines()[0], err)

    def test_the_values_are_the_users_names_in_the_order_of_the_parameters(self):
        self.lib("c03-distance")
        self.probe("4294967295\n")
        lines = said(self.human())
        self.assertIn("a = 0, b = 1 fit everything that is known here, and the claim `b ≤ a` is false for them (1 ≤ 0)", lines[0])
        self.assertNotIn("known.", "".join(lines))

    def test_a_fits_line_never_says_counterexample_and_names_what_may_be_missing(self):
        for case in CASES:
            self.lib(case)
            self.probe(build=1)  # no run: every line is a "fits"
            for line in said(self.human()):
                self.assertNotIn("counterexample", line.lower(), case)
                self.assertTrue(line.startswith("values at this goal:"), line)
                self.assertIn("fit everything that is known here", line)
                self.assertIn("an invariant or a `requires` is missing", line)

    def test_a_goal_that_a_tactic_gave_up_on_says_nothing(self):
        text = text_of("c01-midpoint").replace("`grind_qf`: the goal does not follow.",
                                               "`grind_qf`: the goal does not follow. It ran out of steps.")
        self.lib("c01-midpoint", text)
        self.probe()
        self.assertEqual(said(self.human()), [])

    def test_what_the_tactic_left_out_is_said_in_the_line(self):
        omega = (FIXTURES / "omega-c12.txt").read_text(encoding="utf-8").strip()
        text = text_of("c12-last").replace("    goal overflow_sub-len, line 10 : 1 ≤ len.result\n",
                                           "    goal overflow_sub-len, line 10 : 1 ≤ len.result\n      -- %s\n" % omega)
        self.lib("c12-last", text)
        self.probe()
        (line,) = said(self.human())
        self.assertIn("v.len() = 0 fit everything that is known here", line)
        self.assertIn("(the tactic did not read some of the facts).", line)

    def test_a_goal_with_no_values_gets_no_line(self):
        for case in ("c08-largest", "c09-find", "c12-last"):
            self.lib(case)
            probe = self.probe()
            self.assertEqual(said(self.human()), [], case)
            self.assertEqual(probe.calls, [])

    def test_a_loop_goal_is_never_run(self):
        for case in ("c10-twice", "c11-count"):
            self.lib(case)
            probe = self.probe("0\n")
            lines = said(self.human())
            loop = [l for l in lines if "loop `i`" in l]
            self.assertEqual(len(loop), 1, lines)
            self.assertTrue(loop[0].startswith("values at this goal:"), loop[0])
            self.assertEqual(len(probe.calls), 2 if case == "c11-count" else 0)  # only the `ensures` of c11 is run


class Runs(Setup):
    def test_the_function_is_built_and_run_on_the_values_and_what_it_returns_is_said(self):
        self.lib("c04-clamp")
        probe = self.probe("2\n")
        line = said(self.human())[0]
        self.assertEqual(line, "broken by: `clamp` (src/lib.rt:9), the `ensures`: I ran clamp(0, 1, 2): it returns 2, "
                               "and the contract asks for 1.")
        self.assertEqual(probe.programs, ["#![dialect(Rust)]\nfn main() {\n    let mut x = 0u32;\n    let mut lo = 1u32;\n"
                                          "    let mut hi = 2u32;\n    let result = c04::clamp(x, lo, hi);\n"
                                          "    println!(\"{}\", result);\n}\n"])
        build = probe.calls[0]
        self.assertIn("--unproved", build)
        self.assertEqual(Path(build[0]).name, "rattle")

    def test_a_clause_that_is_false_for_the_run_is_shown_with_its_numbers(self):
        self.lib("c03-distance")
        self.probe("4294967295\n")
        line = said(self.human())[1]
        self.assertEqual(line, "broken by: `distance` (src/lib.rt:8), the `ensures`: I ran distance(0, 1): it returns "
                               "4294967295, and the clause `result + min a b ≡ max a b` is false for that "
                               "(4294967295 + min 0 1 ≡ max 0 1).")

    def test_a_mut_parameter_is_run_and_its_value_after_the_call_is_said(self):
        self.lib("c07-bump")
        probe = self.probe("1\n")
        line = said(self.human())[0]
        self.assertIn("I ran bump(0): it leaves x = 1, and the clause `x.new ≡ x.old + 2` is false for that "
                      "(1 ≡ 0 + 2)", line)
        self.assertIn("    let mut x = 0u32;\n    c07::bump(&mut x);\n    println!(\"{}\", x);\n", probe.programs[0])

    def test_a_clause_that_holds_for_the_run_says_that_the_values_are_no_run_of_the_program(self):
        self.lib("c11-count")
        self.probe("0\n")
        line = [l for l in said(self.human()) if l.startswith("broken by:")][0]
        self.assertIn("I ran count(0): it returns 0, and the clause `result ≡ n` holds for that (0 ≡ 0). "
                      "So the values are no run of this program", line)
        self.assertNotIn("is false", line)

    def test_on_windows_a_run_is_said_to_be_of_another_program_than_the_proof(self):
        """`geo.windows.rt` can return 0 where `geo.rt`, which the proof reads, returns 1."""
        self.windows = True
        self.setUp()
        self.lib("c11-count")
        self.probe("0\n")
        line = [l for l in said(self.human()) if l.startswith("broken by:")][0]
        self.assertIn("I ran count(0) as a program for Windows: it returns 0, and the clause `result ≡ n` holds for that (0 ≡ 0). The proof is "
                      "about the program for x86_64-linux. If that one does the same, the values are no run of it: something", line)
        self.assertNotIn("this program", line)

    def test_a_clause_that_cannot_be_computed_is_not_called_false(self):
        self.lib("c05-withdraw")
        self.probe("4294967295\n")
        text = text_of("c05-withdraw").replace("⟦balance.new + amount ≡ balance.old⟧", "⟦length xs ≡ balance.old⟧")
        self.lib("c05-withdraw", text)
        self.probe("4294967295\n")
        line = [l for l in said(self.human()) if l.startswith("broken by:")][0]
        self.assertIn("I ran withdraw(0, 1): it leaves balance = 4294967295, and I cannot compute the clause here", line)

    def test_a_run_that_panics_says_so(self):
        self.lib("c06-sum3")
        probe = self.probe()
        probe.__class__ = type("Dies", (Probe,), {"__call__": lambda self, c, s: (
            Probe.__call__(self, c, s) if Path(c[0]).name == "rattle" else (132, ""))})
        self.assertIn("I ran sum3(1, 0, 0), and it panics.", said(self.human())[0])

    def test_a_build_that_fails_leaves_the_fits_line(self):
        self.lib("c06-sum3")
        self.probe(build=1)
        line = said(self.human())[0]
        self.assertTrue(line.startswith("values at this goal:"), line)

    def test_nothing_is_run_where_the_requires_is_not_known_to_hold(self):
        text = text_of("c04-clamp").replace("⟦lo ≤ hi⟧", "⟦length xs ≡ 1⟧")
        self.lib("c04-clamp", text)
        probe = self.probe("2\n")
        self.assertTrue(said(self.human())[0].startswith("values at this goal:"))
        self.assertEqual(probe.calls, [])
        text = text_of("c04-clamp").replace("⟦lo ≤ hi⟧", "⟦hi ≤ lo⟧")  # false for lo = 1, hi = 2
        self.lib("c04-clamp", text)
        probe = self.probe("2\n")
        self.assertTrue(said(self.human())[0].startswith("values at this goal:"))
        self.assertEqual(probe.calls, [])

    def test_nothing_is_run_for_a_function_that_takes_a_list_or_has_a_missing_value(self):
        self.lib("c08-largest")
        text = text_of("c06-sum3").replace("known.args.c` = `0`", "known.args.d` = `0`")
        self.lib("c06-sum3", text)
        probe = self.probe("2\n")
        self.assertTrue(said(self.human())[0].startswith("values at this goal:"))
        self.assertEqual(probe.calls, [])

    def test_nothing_is_run_on_the_value_of_a_parameter_that_a_macro_names(self):
        # here the tactic says 0 for all that it leaves out, and `c` is not 0: it is `c!`
        text = text_of("c06-sum3").replace("known.args.c` = `0`", "known.args.c!` = `7`, at 0 for every atom that is left")
        self.assertIn("c!` = `7`", text)
        self.lib("c06-sum3", text)
        probe = self.probe("2\n")
        self.assertIn("c! = 7", said(self.human())[0])
        self.assertEqual(probe.calls, [])

    def test_a_value_out_of_the_range_of_its_type_is_not_run(self):
        text = text_of("c06-sum3").replace("known.args.a` = `1`", "known.args.a` = `300`")
        self.lib("c06-sum3", text)
        probe = self.probe("2\n")
        self.assertTrue(said(self.human())[0].startswith("values at this goal:"))
        self.assertEqual(probe.calls, [])

    def test_the_same_call_is_built_once(self):
        self.lib("c05-withdraw")
        probe = self.probe("4294967295\n")
        self.human()
        self.assertEqual(len([c for c in probe.calls if Path(c[0]).name == "rattle"]), 1)

    def test_only_a_few_different_calls_are_built(self):
        block = text_of("c06-sum3")
        self.lib("c06-sum3", "\n".join(block.replace("known.args.a` = `1`", "known.args.a` = `%d`" % n)
                                       for n in range(1, 8)))
        probe = self.probe(*["2\n"] * 8)
        lines = said(self.human())
        builds = [c for c in probe.calls if Path(c[0]).name == "rattle"]
        self.assertEqual(len(builds), cargo_rattle._BB_RUNS_MOST)
        self.assertEqual(len([l for l in lines if l.startswith("broken by:")]), cargo_rattle._BB_RUNS_MOST)
        self.assertEqual(len(lines), 7)


class Json(Setup):
    def goals(self, case, *extra):
        self.lib(case)
        status, out, err = self.json(*extra)
        return [g for g in lines_of(out) if g["reason"] == "goal"]

    def test_a_goal_has_its_values_by_name_and_the_line_that_human_prints(self):
        self.probe("4294967295\n")
        first, second = self.goals("c03-distance")
        entry = first["broken_by"]
        self.assertEqual(entry["how"], "fits")
        self.assertEqual([(v["name"], v["value"], v["prover"], v["group"]) for v in entry["values"]],
                         [("a", "0", "known.args.a", "arg"), ("b", "1", "known.args.b", "arg")])
        self.assertEqual(entry["claim"], {"claim": "b ≤ a", "numbers": "1 ≤ 0"})
        self.assertTrue(entry["text"].startswith("values at this goal: in `distance` (src/lib.rt:8)"))
        self.assertEqual(entry["ran"], None)

    def test_a_run_is_in_the_line_with_what_it_called_and_what_came_back(self):
        self.probe("4294967295\n")
        first, second = self.goals("c03-distance")
        ran = second["broken_by"]["ran"]
        self.assertEqual(second["broken_by"]["how"], "ran")
        self.assertEqual((ran["target"], ran["call"], ran["returned"], ran["holds"], ran["expected"]),
                         ("x86_64-linux", "distance(0, 1)", "4294967295", False, None))

    def test_a_goal_with_no_values_has_null_and_the_notes_are_as_they_were(self):
        self.probe()
        goals = self.goals("c12-last")
        self.assertEqual([g["broken_by"] for g in goals], [None, None])
        self.assertEqual(goals[0]["version"], 1)

    def test_no_values_leaves_the_field_null(self):
        self.probe()
        for goal in self.goals("c01-midpoint", "--no-values"):
            self.assertIsNone(goal["broken_by"])

    def test_the_page_names_the_field_and_each_of_its_keys(self):
        page = PAGE.read_text(encoding="utf-8")
        for key in ("broken_by", "how", "values", "prover", "group", "caveat", "ran", "claim", "call", "returned",
                    "holds", "expected", "outcome"):
            self.assertIn("`%s`" % key, page)


class Controls(Setup):
    """Each plants a fault in the reader, and shows that the test above would then fail."""

    def test_if_a_clause_always_held_a_wrong_run_would_be_called_right(self):
        self.lib("c03-distance")
        self.probe("4294967295\n")
        with mock.patch.object(cargo_rattle, "_bb_holds", lambda clause, env: True):
            line = said(self.human())[1]
        self.assertIn("holds for that", line)

    def test_if_the_names_were_not_mapped_the_provers_names_would_show(self):
        self.lib("c01-midpoint")
        self.probe()
        with mock.patch.object(cargo_rattle, "_bb_name", lambda term: ("arg", term)):
            line = said(self.human())[0]
        self.assertIn("known.args.a = 2147483648", line)

    def test_if_a_fits_line_said_counterexample_the_test_for_the_word_would_see_it(self):
        self.lib("c01-midpoint")
        self.probe()
        real = cargo_rattle.BrokenBy.say
        with mock.patch.object(cargo_rattle.BrokenBy, "say", lambda self, e: real(self, e).replace("values at", "counterexample at")):
            line = said(self.human())
        self.assertEqual(line, [])  # the line no longer starts as a line of this kind: a reader would see it gone

    def test_if_a_loop_goal_were_run_it_would_build(self):
        self.lib("c10-twice")
        probe = self.probe("0\n")
        real = cargo_rattle.BrokenBy.run

        def run_any(self, crate, function, declaration_at, goal, file, values, zero):
            return real(self, crate, function, declaration_at, dict(goal, name="returns"), file, values, zero)
        with mock.patch.object(cargo_rattle.BrokenBy, "run", run_any):
            self.human()
        self.assertNotEqual(probe.calls, [])


if __name__ == "__main__":
    unittest.main()


class TheCodeOfAPackageIsNotStartedByProve(Setup):
    """`prove` on a package that came from somewhere must not start its functions: only --run-values does."""

    FLAGS = ()

    def test_without_the_flag_nothing_is_built_or_run_and_the_values_are_still_said(self):
        self.lib("c04-clamp")
        probe = self.probe("2\n")
        line = said(self.human())[0]
        self.assertEqual(probe.calls, [])
        self.assertTrue(line.startswith("values at this goal:"), line)
        self.assertNotIn("I ran", line)

    def test_the_flag_is_what_starts_the_function(self):
        self.lib("c04-clamp")
        probe = self.probe("2\n")
        line = said(self.human("--run-values"))[0]
        self.assertTrue(line.startswith("broken by:"), line)
        self.assertEqual(len(probe.calls), 2)

    def test_a_target_that_is_a_link_gets_no_probe_folder(self):
        folder = self.work / "linked"
        (folder / "src").mkdir(parents=True)
        elsewhere = self.work / "elsewhere"
        elsewhere.mkdir()
        try:
            os.symlink(elsewhere, folder / "target", target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("no links here")
        compiler = self.work / "compiler"
        (compiler / "std").mkdir(parents=True)
        (compiler / "rattle").write_bytes(b"")
        by = cargo_rattle.BrokenBy(folder, compiler, lambda file, n: None, exec_=lambda command, seconds: (1, ""),
                                   may_run=True)
        made = []
        real = tempfile.mkdtemp
        sig = ("f", [("a", "u32", False)], "u32")
        with mock.patch.object(cargo_rattle, "doc_crates", lambda f: [("c", folder / "src" / "lib.rt", [])]), \
                mock.patch.object(tempfile, "mkdtemp", lambda *a, **k: made.append(k.get("dir")) or real(*a, **k)):
            by.build_and_run("c", sig, {"a": 1})
        self.assertEqual(len(made), 1)
        self.assertNotEqual(str(made[0]), str(folder / "target"))
        self.assertEqual(list(elsewhere.iterdir()), [])


class TheCompilerOfTheProbe(unittest.TestCase):
    def test_it_is_found_by_the_name_that_it_has_in_the_package(self):
        for windows, exe in ((True, "rattle.exe"), (False, "rattle")):
            with self.subTest(exe), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(cargo_rattle, "IS_WINDOWS", windows), \
                    mock.patch.object(cargo_rattle, "doc_crates", lambda f: [("c", f / "src/lib.rt", [])]):
                compiler, calls = Path(tmp) / "compiler", []
                (compiler / "std").mkdir(parents=True)
                (compiler / exe).write_bytes(b"")
                by = cargo_rattle.BrokenBy(tmp, compiler, lambda file, n: None, may_run=True,
                                           exec_=lambda command, seconds: calls.append(command[0]) or (1, ""))
                by.build_and_run("c", ("f", [("a", "u32", False)], "u32"), {"a": 1})
                self.assertEqual(len(calls), 1)  # it was found, so the probe is built


class TheProbeIsHeldInCheck(unittest.TestCase):
    def what_it_started_ends(self, sleeps, seconds, wait=40):
        """The status of a probe that starts another program and then sleeps, once that program has ended too."""
        with tempfile.TemporaryDirectory() as folder:
            pid_file = Path(folder) / "pid"
            code = ("import subprocess, sys, time\n"
                    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
                    "open(sys.argv[1], 'w').write(str(child.pid))\n"
                    "time.sleep(%d)\n" % sleeps)
            status, text = cargo_rattle._bb_exec([sys.executable, "-c", code, str(pid_file)], seconds)
            pid = int(pid_file.read_text())
            for tenth in range(wait + 1):
                time.sleep(0.1 if tenth else 0)
                if not cargo_rattle._process_runs(pid):
                    return status
            os.kill(pid, signal.SIGKILL if os.name == "posix" else signal.SIGTERM)
            self.fail("the program that the probe started was still running")

    def test_what_the_program_started_ends_with_it_when_time_is_up(self):
        self.assertIsNone(self.what_it_started_ends(60, 2))

    def test_what_it_prints_is_cut_at_a_size_and_never_held_in_memory_whole(self):
        status, text = cargo_rattle._bb_exec(
            [sys.executable, "-c", "import sys\nwhile True: sys.stdout.write('x' * 65536); sys.stdout.flush()"], 20)
        self.assertLessEqual(len(text), 1 << 20)
        self.assertNotEqual(status, 0)  # the limit on what it writes stopped it

    @unittest.skipUnless(os.name == "nt", "the other systems have limits for this")
    def test_on_windows_somebody_looks_at_how_much_it_prints(self):
        endless = "import sys\nwhile True: sys.stdout.write('x' * 65536)"
        self.assertEqual(cargo_rattle._bb_exec([sys.executable, "-c", endless], 20), (None, "stopped by a limit"))
        with tempfile.TemporaryFile() as out:  # one that has printed a byte too much and ended before anybody looked
            program = subprocess.Popen([sys.executable, "-c", "print('x' * ((1 << 20) + 1), end='')"], stdout=out)
            program.wait()
            self.assertIsNone(cargo_rattle._bb_wait(program, out, 20))
        self.assertEqual(cargo_rattle._bb_exec([sys.executable, "-c", "print('x' * (1 << 20), end='')"], 20), (0, "x" * (1 << 20)))

    @unittest.skipUnless(os.name == "nt" and sys.maxsize > 1 << 32, "the other systems have limits for this, and 32 bits are one")
    def test_on_windows_its_memory_has_a_limit(self):
        for gigabytes, ended_well in ((3, True), (5, False)):
            with self.subTest(gigabytes):
                self.assertEqual(cargo_rattle._bb_exec([sys.executable, "-c", "x = bytearray(%d << 30)" % gigabytes], 20)[0] == 0, ended_well)

    @unittest.skipUnless(os.name == "nt", "the jobs of Windows")
    def test_on_windows_what_the_program_left_behind_has_ended_and_holds_no_folder(self):
        for sleeps, seconds, status in ((0, 20, 0), (60, 1, None)):
            with self.subTest(sleeps=sleeps):
                self.assertEqual(self.what_it_started_ends(sleeps, seconds, wait=0), status)
                folder = Path(tempfile.mkdtemp())
                self.addCleanup(shutil.rmtree, folder, True)
                code = ("import subprocess, sys, time\n"
                        "for _ in range(12):\n"
                        "    subprocess.Popen([sys.executable, '-S', '-c', 'import time; time.sleep(60)'], cwd=sys.argv[1])\n"
                        "time.sleep(%d)\n" % sleeps)
                cargo_rattle._bb_exec([sys.executable, "-c", code, str(folder)], seconds)
                folder.rmdir()  # Windows refuses while a process has it for its folder

    @unittest.skipUnless(os.name == "nt", "the jobs of Windows")
    def test_on_windows_a_program_that_windows_refuses_a_step_for_does_not_run(self):
        """The steps: make the job, set its limits, put the program in, let it run."""
        import ctypes
        cargo_rattle._children_end_with_us()  # its own job is made once, and not from the answers below
        real, windll = cargo_rattle._WindowsJob.done, ctypes.WinDLL
        for refused in range(4):
            steps = iter(range(4))

            def done(answer):
                if next(steps) == refused:
                    time.sleep(0.5)  # a program that runs already would have made its file by now
                    raise OSError("refused")
                return real(answer)

            def load(name, **how):  # the last step has its own way to say no
                return mock.Mock(**{"NtResumeProcess.return_value": -1}) if refused == 3 and name == "ntdll" else windll(name, **how)
            with self.subTest(refused), tempfile.TemporaryDirectory() as folder, mock.patch.object(ctypes, "WinDLL", load), \
                    mock.patch.object(cargo_rattle._WindowsJob, "done", staticmethod(done)):
                ran = Path(folder) / "ran"
                status, why = cargo_rattle._bb_exec([sys.executable, "-c", "import sys; open(sys.argv[1], 'w')", str(ran)], 3)
                self.assertEqual((status, why), (None, "refused" if refused < 3 else "Windows does not let the program run: status 0xFFFFFFFF"))
                self.assertFalse(ran.exists())

    @unittest.skipUnless(os.name == "nt", "the jobs of Windows")
    def test_on_windows_what_is_left_behind_prints_nothing_over_the_answer(self):
        code = ("import subprocess, sys\n"
                "print('answer', flush=True)\n"
                "subprocess.Popen([sys.executable, '-c', 'while True: print(1, flush=True)'])\n"
                "import time; time.sleep(0.2)\n")
        for _ in range(5):
            status, text = cargo_rattle._bb_exec([sys.executable, "-c", code], 20)
            self.assertEqual((status, text[:6]), (0, "answer"))

    @unittest.skipUnless(os.name == "nt", "the jobs of Windows")
    def test_on_windows_a_job_knows_each_process_in_it(self):
        cargo_rattle._children_end_with_us()  # else they would stay, suspended, if this test fails
        with cargo_rattle._WindowsJob() as job:
            self.assertEqual(job.numbers(), [])
            programs = [subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], creationflags=cargo_rattle._CREATE_SUSPENDED) for _ in range(12)]
            for program in programs:
                job.start(program)
            self.assertEqual(set(job.numbers()) & {p.pid for p in programs}, {p.pid for p in programs})
        self.assertEqual([p.wait(0) for p in programs], [1] * 12)  # they have ended, by the job

    @unittest.skipUnless(os.name == "nt", "the jobs of Windows")
    def test_on_windows_a_job_looks_again_for_what_was_started_while_it_ended(self):
        cargo_rattle._children_end_with_us()
        real, looks, programs = cargo_rattle._WindowsJob.numbers, [], []

        def start(job):
            programs.append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], creationflags=cargo_rattle._CREATE_SUSPENDED))
            job.start(programs[-1])

        def numbers(job, room=1):
            looks.append(real(job, 64))
            if len(looks) == 1:
                start(job)  # nobody has seen this one
            return looks[-1]
        with mock.patch.object(cargo_rattle._WindowsJob, "numbers", numbers), cargo_rattle._WindowsJob() as job:
            start(job)
        self.assertEqual(looks[-1], [])
        self.assertEqual([p.wait(0) for p in programs], [1, 1])

    @unittest.skipUnless(os.name == "nt", "the jobs of Windows")
    def test_on_windows_a_job_that_does_not_get_empty_gives_no_answer(self):
        cargo_rattle._children_end_with_us()
        with mock.patch.object(cargo_rattle._WindowsJob, "numbers", lambda self: [0]), \
                mock.patch.object(cargo_rattle._WindowsJob, "patience", 0.1):
            self.assertEqual(cargo_rattle._bb_exec([sys.executable, "-c", "print(7)"], 20), (None, "what the program started does not end"))
            with self.assertRaises(KeyboardInterrupt), cargo_rattle._WindowsJob():
                raise KeyboardInterrupt  # and hides no other error

    @unittest.skipUnless(os.name == "nt", "the other systems have limits for this")
    def test_on_windows_what_was_printed_after_the_last_look_counts_too(self):
        with mock.patch.object(cargo_rattle, "_bb_wait", lambda proc, out, seconds: proc.wait()):
            for more, answer in ((0, (0, "x" * (1 << 20))), (1, (None, "stopped by a limit"))):
                with self.subTest(more):
                    code = "print('x' * ((1 << 20) + %d), end='')" % more
                    self.assertEqual(cargo_rattle._bb_exec([sys.executable, "-c", code], 20), answer)

    @unittest.skipUnless(os.name == "nt", "the jobs of Windows")
    def test_on_windows_a_program_that_is_not_put_into_the_job_ends_too(self):
        import ctypes
        cargo_rattle._children_end_with_us()
        windll, popen, programs = ctypes.WinDLL, subprocess.Popen, []

        def load(name, **how):
            dll = windll(name, **how)
            if name == "kernel32":
                dll.AssignProcessToJobObject = lambda *_: 0
            return dll
        with mock.patch.object(ctypes, "WinDLL", load), \
                mock.patch.object(subprocess, "Popen", lambda *a, **k: programs.append(popen(*a, **k)) or programs[-1]):
            status, _ = cargo_rattle._bb_exec([sys.executable, "-c", "import time; time.sleep(60)"], 3)
        self.assertEqual((status, len(programs)), (None, 1))
        self.assertIsNotNone(programs[0].poll())  # it has ended, though the job doesn't have it

    @unittest.skipUnless(os.name == "nt", "the handles of Windows")
    def test_on_windows_no_handle_stays_open(self):
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32")
        kernel.GetCurrentProcess.restype = wintypes.HANDLE

        def handles():
            number = wintypes.DWORD()
            kernel.GetProcessHandleCount(wintypes.HANDLE(kernel.GetCurrentProcess()), ctypes.byref(number))
            return number.value
        code = "import subprocess, sys; subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])"
        for turn in range(12):
            if turn == 2:  # the first ones load what stays loaded
                before = handles()
            self.assertEqual(cargo_rattle._bb_exec([sys.executable, "-c", code], 20), (0, ""))
        self.assertLess(handles() - before, 10)

    def test_a_normal_program_gives_its_status_and_its_text(self):
        self.assertEqual(cargo_rattle._bb_exec([sys.executable, "-c", "print(7)"], 20), (0, "7" + os.linesep))
