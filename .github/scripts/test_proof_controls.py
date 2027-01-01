"""stack/proof_controls.py: what it changes and what it leaves alone. No compiler is needed here.

What a proof says of a change is not tested here: that takes the package of a release.
"""
import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path
from unittest import mock

TOP = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("proof_controls", TOP / "stack" / "proof_controls.py")
controls = importlib.util.module_from_spec(spec)
sys.modules["proof_controls"] = controls
spec.loader.exec_module(controls)


def changes(text, kind=None):
    """What each change makes of the text, as (kind, old, new). A whole body is only there if it is asked for."""
    return [(c.kind, text[c.start:c.end], c.new) for c in controls.Planter(text).all()
            if kind == c.kind or kind is None and c.kind != "panic"]


class Reading(unittest.TestCase):
    def test_a_contract_is_never_changed(self):
        text = """
            ghost { from Rattle.x.specs use f -- a comment's } and an it's
            };
            /// Doc: a < b.
            fn least(a: u8, b: Vec<u8>) -> u8
                requires io { a < 9 }
                ensures small { result ≤ a - 1 }
                ensures { (i : ℕ) → i < a → it's i ≡ 0 }
            {
                prove! { a < 9 };
                0
            }"""
        self.assertEqual(changes(text), [])

    def test_a_ghost_member_with_a_default_is_read(self):
        text = "trait T { ghost fits: { Self → Type 0 } = { λ _. a < b }; fn f(&self) -> bool { self.x < 1 } }"
        self.assertEqual([c[0] for c in changes(text)], ["index", "compare"])

    def test_tests_are_left_alone(self):
        text = "#[cfg(test)] mod tests { fn f() { x = 1; } } #[test] fn g() { x = 1; } fn h() { x = 1; }"
        self.assertEqual(changes(text), [("write", "x = 1;", "")])

    def test_each_function_has_its_type_and_its_promise(self):
        text = """impl<'a, T> Slice<'a, T> { fn a() ensures { ⊤ } { } fn b() { } }
            impl Clone for Key { fn clone(&self) -> Key { *self } } fn c() { }"""
        found = [(f.name, f.promise) for f in controls.functions(controls.read(text))]
        self.assertEqual(found, [("Slice<'a, T>::a", "own"), ("Slice<'a, T>::b", "none"),
                                 ("Clone for Key::clone", "trait"), ("c", "none")])

    def test_what_it_cannot_read_is_an_error(self):
        with self.assertRaises(controls.Unreadable):
            controls.read("fn f() { (] }")


class Planting(unittest.TestCase):
    def test_compare(self):
        self.assertEqual(changes("fn f() { a.len() < b && c == d }", "compare"), [("compare", "<", ">"), ("compare", "==", "!=")])

    def test_types_are_no_comparison(self):
        self.assertEqual(changes("fn f() { let a: Vec<Vec<u8>> = g::<u8>(); }"), [])

    def test_index(self):
        self.assertEqual(changes("fn f() { a[i & 7] }"), [("index", "i & 7", "(i & 7) + 1")])
        self.assertEqual(changes("fn f() { a[0] }"), [("index", "0", "1")])
        self.assertEqual(changes("fn f() { for i in 0..n { } }"), [("index", "0", "1"), ("index", "n", "n - 1")])
        self.assertEqual(changes("fn f() { [0; 4] }"), [])

    def test_branch(self):
        self.assertEqual(changes("fn f() { if a { b } }"), [("branch", "a", "false && (a)")])
        self.assertEqual(changes("fn f() { if a { b } else { c } }"),
                         [("branch", "a", "false && (a)"), ("branch", "a", "true || (a)")])
        self.assertEqual(changes("fn f() { if let Some(a) = b { c } else { d } }"),
                         [("branch", "if let Some(a) = b { c } else { d }", "{ d }")])

    def test_an_arm_goes_only_if_another_takes_the_rest(self):
        self.assertEqual(changes("fn f() { match a { 1 => 2, _ => 3 } }"), [("branch", "1 => 2,", "")])
        self.assertEqual(changes("fn f() { match a { A => 2, B => 3 } }"), [])

    def test_swap(self):
        self.assertEqual(changes("fn f() { x + a.b - c * 2 }"), [("swap", "x + a.b - c * 2", "(c * 2) - (x + a.b)")])
        self.assertEqual(changes("fn f() { g(a, b + 1) }"), [("swap", "a, b + 1", "b + 1, a")])
        self.assertEqual(changes("fn f() { z[..n - m] }", "swap"), [("swap", "n - m", "m - n")])

    def test_write(self):
        self.assertEqual(changes("fn f() { let mut a = 1; a += b; v.push(a); assert!(a); g()?; a }"),
                         [("write", "a += b;", ""), ("write", "v.push(a);", ""), ("write", "g()?;", "")])

    def test_a_write_after_a_block_is_a_statement_of_its_own(self):
        self.assertEqual(changes("fn f() { loop { a = 1; } b = 2; }"), [("write", "a = 1;", ""), ("write", "b = 2;", "")])

    def test_a_write_needs_no_semicolon_at_the_end_of_a_block(self):
        text = """fn set_byte(bytes: &mut [u8], slot: usize, byte: u8) {
            bytes[slot] = byte // last slot
        }
        fn settle_first() {
            if is_kept { self.kept = kept + 1 } else { slots[kept].clear() }
            self.start = start + 1;
        }"""
        self.assertEqual(changes(text, "write"), [
            ("write", "bytes[slot] = byte", ""), ("write", "self.kept = kept + 1", ""),
            ("write", "self.start = start + 1;", "")])

    def test_the_whole_tail_assignment_goes_and_only_that_assignment(self):
        text = "fn f() { if ready { g(); } *out += if wide { a } else { b } + more() /* keep */ }"
        self.assertEqual([controls.with_change(text, c) for c in controls.Planter(text).all() if c.kind == "write"],
                         [text.replace("g();", ""), "fn f() { if ready { g(); }  /* keep */ }"])

    def test_a_tail_value_is_not_a_write(self):
        for expr in ("let x = f(); x", "x == y", "x >= y", "x.next()", "next()?",
                     "match n { 0 => a = 1, _ => b = 2 }", "|| x = 1", "f::<A, Item = B>()"):
            with self.subTest(expr=expr):
                self.assertEqual(changes("fn f() { " + expr + " }", "write"), [])

    def test_a_negated_block_can_still_write(self):
        for body in ("if !{ { *out = 1 } done } {}", "while !({ { *out = 1 } done }) { break; }",
                     "return !{ { *out = 1 } done }"):
            with self.subTest(body=body):
                self.assertEqual(changes("fn f() { " + body + " }", "write"), [("write", "*out = 1", "")])

    def test_macro_tokens_are_not_tail_assignments(self):
        text = """macro_rules! make { () => { fn generated() { bytes[slot] = byte } } }
        fn f() { options! { limit = 4 } nested!({ x = 1 }); r#if! { { x = 3 } } if !done { x = 2 } }"""
        self.assertEqual(changes(text, "write"), [("write", "x = 2", "")])

    def test_one_change_at_a_time(self):
        text = "fn f() { a = 1; b = 2; }"
        self.assertEqual([controls.with_change(text, c) for c in controls.Planter(text).all() if c.kind != "panic"],
                         ["fn f() {  b = 2; }", "fn f() { a = 1;  }"])


    def test_panic_takes_the_whole_body_but_not_of_a_const_fn(self):
        text = "#[total] fn f() -> u8 ensures { ⊤ } { let a = 1; a } pub const fn g() -> u8 { 1 } const N: u8 = 1; fn h() { }"
        self.assertEqual(changes(text, "panic"), [("panic", "{ let a = 1; a }", "{ panic!() }"), ("panic", "{ }", "{ panic!() }")])


class Judging(unittest.TestCase):
    REFUSED = """error: `f` has goals that its tactic doesn't prove
  --> /w/src/lib.rt:4:1
   |
4  | pub fn f() -> u8
      args : { }
    goal panic-allowed, line 6 : ⊤ → ⊥
    goal other, line 7 : ⊥

found 1 error
"""

    def test_a_body_that_panics_is_judged_by_the_line_of_its_function(self):
        found = controls.judge_panics(self.REFUSED, [("/w/src/lib.rt", 4), ("/w/src/lib.rt", 9)])
        self.assertEqual(found, {("/w/src/lib.rt", 4): "panic-allowed, line 6 : ⊤ → ⊥", ("/w/src/lib.rt", 9): None})

    def test_a_proof_that_ends_early_judges_nothing(self):
        for text in ("error: missing field(s) of `f-given`: loop-i\n", self.REFUSED.replace("found 1 error", "found 2 errors")):
            with self.assertRaises(controls.Unreadable):
                controls.judge_panics(text, [("/w/src/lib.rt", 4)])

    def test_a_refusal_by_name_is_told_apart(self):
        by_name = "error: record `known` has no field `if-a-gt0`\n  --> proofs/Lib.antt:3:1\n"
        goal = "error: `omega`: the goal does not follow from what it read\n  --> proofs/Lib.antt:9:1\n"
        self.assertTrue(all(controls.BY_NAME.search(e) for e in controls.errors(by_name)))
        self.assertFalse(all(controls.BY_NAME.search(e) for e in controls.errors(by_name + goal)))
        self.assertEqual(len(controls.errors(by_name + goal)), 2)

    def test_the_table_counts_each_verdict(self):
        row = {"file": "a.rt", "line": 1, "function": "f", "promise": "own", "old": "<", "new": ">", "seconds": 1.0, "why": ""}
        rows = [dict(row, kind="compare", verdict=v) for v in controls.VERDICTS]
        self.assertIn("| all | 4 | 1 | 0 | 1 | 1 | 1 | 1.0 s |", controls.table(rows))
        self.assertNotIn("open", controls.table(rows))
        looked = controls.table(rows + [dict(row, kind="index", verdict="noticed", look=x) for x in controls.LOOKS + ("open",)])
        self.assertIn("| all | 4 | 1 | 1 | 2 |\n\n2 of 4 are open: nobody knows", looked)
        self.assertIn("\n1 more were noticed and not looked at again", looked)
        self.assertEqual(looked.count("| `a.rt:1` |"), 2, "a survivor, and one that the contract allows")


PROOFS = """mod proofs {𝓁} ⦃this_target : ThisTarget⦄ where

from Rattle.x.crate.needs {𝓁} use
    f-returns-goal, g-returns-goal,
    g-overflow-goal
use Rattle.x.specs as specs
from std.Path use refl, ◌≡◌, ap
pub ruleset default_tactic = (auto)

-- About f.
pub f-returns : f-returns-goal
unfolding specs.f
f-returns known =
    let a = refl in
    a

pub g-returns {𝓁} : g-returns-goal {𝓁}
g-returns known = refl

pub g-overflow {𝓁} : g-overflow-goal {𝓁}
unfolding specs.g
g-overflow known = grind_qf
"""


class TakingAway(unittest.TestCase):
    """What goes when an error points at it."""

    def left(self, *places):
        text, taken = controls.without(PROOFS, places)
        self.assertEqual(text.count("\n"), PROOFS.count("\n"), "a later error names a line of the file as it was")
        return [" ".join(line.split()) for line in text.splitlines() if line.strip()], taken

    def test_a_definition_goes_with_its_signature_and_its_unfolding_line(self):
        whole = [" ".join(line.split()) for line in PROOFS.splitlines() if line.strip()]
        first = whole.index("pub f-returns : f-returns-goal")
        for place in ((11, 17), (12, 11), (14, 13)):  # in the signature, under `unfolding`, in the body
            with self.subTest(place):
                self.assertEqual(self.left(place), (whole[:first] + whole[first + 5:], ["f-returns"]))

    def test_an_import_that_is_gone_leaves_a_list_that_can_be_read(self):
        head = "from Rattle.x.crate.needs {𝓁} use"
        for place, left in (((4, 5), [head, "g-returns-goal,", "g-overflow-goal"]),
                            ((4, 21), [head, "f-returns-goal,", "g-overflow-goal"]),
                            ((5, 5), [head, "f-returns-goal, g-returns-goal"])):
            with self.subTest(place):
                self.assertEqual(self.left(place)[0][1:1 + len(left)], left)
        lines, taken = self.left((4, 5), (4, 21), (5, 5))
        self.assertEqual(lines[1], "use Rattle.x.specs as specs", "no name is left, so the whole statement goes")
        self.assertEqual(taken, ["the import of %s-goal" % n for n in ("f-returns", "g-returns", "g-overflow")])
        self.assertIn("from std.Path use refl, ◌≡◌", self.left((7, 30))[0], "a place counts characters")

    def test_the_marks_of_a_definition_are_not_its_name(self):
        text = "unfoldable pub a : T\na = 1\nunfoldable pub b : T\nb = 1\n"
        self.assertEqual(controls.without(text, [(1, 20)]), ("\n\n" + text.split("a = 1\n")[1], ["a"]))
        self.assertEqual(controls.without("unfoldable pub from M use a, b -- why\n", [(1, 27)]),
                         ("unfoldable pub from M use    b\n", ["the import of a"]))

    def test_what_is_no_hand_proof_stays(self):
        for place in ((1, 5), (6, 5), (8, 31), (10, 4), (3, 6)):  # header, alias, default tactic, comment, a module's name
            with self.subTest(place):
                self.assertEqual(controls.without(PROOFS, [place]), (PROOFS, []))

    def test_an_error_takes_only_from_the_proofs(self):
        with tempfile.TemporaryDirectory() as folder:
            own, copy = Path(folder, "own"), Path(folder, "copy")
            (copy / "Invariants").mkdir(parents=True)
            for name in ("Lib.antt", "Invariants.antt", "Impls.antt", "Invariants/F.antt"):
                (copy / name).write_text(PROOFS, encoding="utf-8")
            text = "".join("error: no\n  --> %s:11:17\n   |\n\n" % p for p in (
                own / "Invariants.antt", own / "Invariants" / "F.antt", copy / "Impls.antt", "/w/specs/Lib.antt", own / "Lib.antt"))
            self.assertEqual(controls.take_away(text, own, copy, "x"), (["f-returns"], {}))
            self.assertEqual([p.name for p in copy.rglob("*.antt") if p.read_text(encoding="utf-8") != PROOFS], ["Lib.antt"])

    def test_only_a_whole_answer_speaks_of_its_goal(self):
        said = "error: no — `grind_qf`: the goal does not follow.\n  --> %s:22:20\n   |\n22 | g-overflow known = grind_qf\n" \
               "   |                    ^^^^^^^^\n      Take `x` = `256`: the hypotheses hold, and the goal fails, since\n      `x < 256` does not hold\n"
        for old, new, heard in (("", "", True), ("pub g-overflow", "g-overflow", False), (": g-overflow-goal {𝓁}", ": needs.g-overflow-goal", False),
                                ("= grind_qf", "= sym grind_qf", False), ("= grind_qf", "=\n    let a = grind_qf in\n    a", False),
                                (": g-overflow-goal", ": other-g-overflow-goal", False),
                                (": g-overflow-goal {𝓁}", ": Stronger × g-overflow-goal {𝓁}", False),
                                (": g-overflow-goal {𝓁}", ": g-overflow-goal {𝓁} × ⊥", False),
                                # the name of that goal, for something else
                                ("    g-overflow-goal\n", "    h-goal\nabbrev g-overflow-goal = ⊥\n", False), ("Rattle.x.crate.needs", "Rattle.x.specs", False),
                                ("Rattle.x.crate.needs", "Rattle.y.crate.needs", False), ("{𝓁} : g-over", "{g-overflow-goal : Type} : g-over", False),
                                ("x.specs as specs", "x.specs as Rattle", False), ("x.specs as specs", "x.specs as  Rattle", False)):
            with self.subTest(new), tempfile.TemporaryDirectory() as folder:
                Path(folder, "Lib.antt").write_text(PROOFS.replace(old, new) if old else PROOFS, encoding="utf-8")
                taken, false = controls.take_away(said % Path(folder, "Lib.antt"), Path(folder), Path(folder), "x")
                self.assertEqual((taken, list(false)), (["g-overflow"], ["g-overflow"] if heard else []))


class JudgingGoals(unittest.TestCase):
    """What the compiler's text says of the contract, once no hand proof is in the way."""

    # The words of preview 3 for planted-cheats/12-same-refusal-contract-forbids, with shorter names.
    FALSE = """error: `f` has goals that its tactic doesn't prove
  --> /w/src/lib.rt:1:1
   |
1  | pub fn f(is_clean: bool) -> u32
   | ^
      this-call : ThisCall
      args : { is_clean : Bool; }
      if-is_clean : { is : args.is_clean ≡ true; }
    goal returns, line 5 : ⟦Exits result is_clean⟧ where is_clean = args.is_clean, result = 2
      -- change the statement, or bring in a hypothesis that rules out the values shown — `grind_qf`: the goal does not follow.
      -- Take `known.args.is_clean` = `std.Bool.true`: the hypotheses hold, and the goal fails, since `f-ensures 2`
      -- does not hold
    if a goal is false, fix the code, its contract or an invariant

found 1 error
"""

    def judge(self, text, told=(), proofs=()):
        return controls.judge_goals(text, dict(told), dict(proofs))[0]

    def test_the_recorded_refusals_of_cargo_rattle(self):
        folder = TOP / "stack" / "cargo-rattle" / "tests" / "fixtures" / "broken-by"
        for name in ("c03-distance", "c04-clamp", "c06-sum3"):
            with self.subTest(name):
                self.assertEqual(self.judge((folder / (name + ".txt")).read_text(encoding="utf-8")), "forbidden")
        # The first two only overflow, which no contract speaks of. The next two have a loop's invariant, and two a `&mut`. The others
        # have no values.
        for name in ("c01-midpoint", "c02-abs", "c10-twice", "c11-count", "c05-withdraw", "c07-bump", "c08-largest", "c09-find", "c12-last",
                     "omega-c09", "omega-c12"):
            with self.subTest(name):
                self.assertEqual(self.judge((folder / (name + ".txt")).read_text(encoding="utf-8")), "open")

    def test_only_values_that_the_kernel_checked_count(self):
        take = "Take `known.args.is_clean` = `std.Bool.true`: the hypotheses hold, and the goal fails, since `f-ensures 2`"
        for words, look in ((take, "forbidden"), ("The hypotheses hold, and the goal fails, where it asks for `f-ensures 2`", "forbidden"),
                            ("`grind` found no proof. These may not break the goal: the goal fails at `x` = `1`", "open"),
                            ("`omega`: the goal does not follow from what it read. All of that holds, and the goal fails, at `x` = 1", "open")):
            with self.subTest(words):
                self.assertIn(take, self.FALSE)
                self.assertEqual(self.judge(self.FALSE.replace(take, words)), look)
        self.assertEqual(self.judge(self.FALSE.replace("does not follow.", "does not follow as it is posed here.")), "open")
        self.assertEqual(self.judge("error: `x` is not in scope\n --> /w/src/lib.rt:1:1\n"), "open")

    def test_what_a_hand_proof_said_before_it_went_is_heard(self):
        silent = "\n".join(line for line in self.FALSE.splitlines() if not line.startswith("      -- "))
        self.assertEqual(self.judge(silent), "open")
        self.assertEqual(self.judge(silent, {"f-returns": "Take `x` = `1`"}), "forbidden")
        self.assertEqual(self.judge(silent, {"g-returns": "Take `x` = `1`"}), "open")

    def test_only_an_ensures_is_the_contract(self):
        """The names are the compiler's: rattle/compiler/proving/derivation/README.md."""
        for look, names in (
                ("forbidden", ("returns", "returns-2", "returns-clause-exits", "returns-then-is_clean-clause-exits", "returns-in-None-2",
                               "returns-in_err-inner-clause-roundtrip", "returns-after-loop-i-clause-sum", "returns-then-not-allowed-1")),
                ("open", ("prove", "prove-then-is_clean", "check!returns", "overflow_add-result", "in_bounds-v", "panic!abort-allowed",
                          "loop-i-init", "loop-i-preserved", "loop-i-smaller", "returns-init", "returns-then-requires",
                          "returns-x-requires-clause-small", "returns-allowed", "returns-ends", "returned", "returns_x", "new",
                          "returns-then-smaller", "returns-then-preserved", "returns-then-by_hand", "returns-then-effects", "returns-then-always",
                          "returns-then-finite", "returns-then-settled", "returns-then-bounded"))):
            for name in names:
                with self.subTest(name):
                    self.assertEqual(self.judge(self.FALSE.replace("goal returns,", "goal %s," % name)), look)

    def test_a_function_that_knows_more_than_code_and_contracts_is_open(self):
        for look, line in (  # as preview 3 prints them, the first two for blocks whose promise is by hand
                ("open", "      step : { m : ℕ; ensures : f-step.ensures { args = { x = args.x; }; m = 0; } { m = step.m; }; }"),
                ("open", "      step : { result : ℕ; ensures : f-step.ensures { args = { x = args.x; }; result = 0; } { result = step.result; }; }"),
                ("open", "    given loop-i : f-loop-i → Type κ"),
                ("open", "      loop-i : { k : ℕ; i : ℕ; is-between : loop-i.i ≤ args.n; invariant : ⊤; }"),
                ("open", "      zero : { result : ℕ; ensures : { value : ⟦result ≡ result⟧ where self = { now = { }; }, arguments = args.x, result = zero.result; }; }"),
                # calls whose promise is no equation, or that have none, by names that the compiler uses too
                ("open", "      ranges-y : { result : ℕ; ensures : { value : ⟦result ≡ result⟧ where result = ranges-y.result; }; }"),
                ("open", "      y : { result : ℕ; ensures : { value : ⟦result < 10⟧ where result = y.result; }; }"),
                ("open", "      ok : { result : Bool; ensures : { value : ⟦result ≡ true → x < 10⟧ where x = args.x, result = ok.result; }; }"),
                ("open", "      ok : { result : Bool; ensures : { value : ⟦result ≡ true ⊎ x < 10⟧ where x = args.x, result = ok.result; }; }"),
                ("open", "      target-width : { result : ℕ; }"), ("open", "      now-is : { result : ℕ; }"),
                ("open", "      p : { result : Pair-Value; is : p.result ≡ args.p; }"), ("open", "      not-then : { p : { a : ℕ; }; branch :\n      }"),
                ("open", "    -- the goals of `f`:"),
                ("open", "      load : { result : ℕ; range : load.result < (2 ^ 8); }"),
                ("open", "      args : { x : ℕ; y : RefValue generics.T.Value; }"),
                ("forbidden", "      is_blank : { result : Bool; ensures : { value : ⟦result ≡ blank b⟧ where b = args.b, result = is_blank.result; }; }"),
                ("forbidden", "      i : { result : ℕ; is : i.result ≡ args.i + 1; range : i.result < (address_space target); }"),
                ("forbidden", "      target-width : address_space target ≡ 2 ^ usize_bits"),
                ("forbidden", "      not-then : { branch :\n      | inl way\n        if : { is : false ≡ false; }\n      }")):
            with self.subTest(line):
                self.assertEqual(self.judge(self.FALSE.replace("   | ^\n", "   | ^\n%s\n" % line)), look)
        self.assertEqual(self.judge(self.FALSE.replace("1  | pub fn f(is_clean: bool) -> u32", "1  | #[derive(Clone)]")), "open")
        self.assertEqual(self.judge(self.FALSE.replace("result = 2", "result = f-closure-1-make")), "open")

    def test_a_function_of_which_the_proofs_say_more_than_answers_is_open(self):
        for look, name, text in (
                ("open", "Invariants.antt", "abbrev pub f {𝓁} : f-given {𝓁, _}\n"), ("open", "Invariants.antt", "mod _ where\n  pub f\n    : given.T\n"),
                ("open", "Invariants.antt", "abbrev pub f-step {𝓁} : given.f-step-given {𝓁, _}\n"), ("open", "Invariants/Low.antt", "pub f-i-measure : T"),
                ("open", "Invariants.antt", "mod _ where\n  {- 1 -} abbrev pub f : given.T\n"), ("open", "Impls.antt", "pub f-step : T\n"),
                ("open", "Lib.antt", "pub f-by_hand : goals.f\n"), ("open", "Lib.antt", "pub f-closure-1-Fn-call-returns : f-closure-1-Fn-call-returns-goal\n"),
                ("forbidden", "Lib.antt", "pub f-returns {𝓁} : f-returns-goal {𝓁}\npub g-by_hand : goals.g\n"),
                ("forbidden", "Invariants.antt", "from Rattle.x.specs use f\nabbrev pub g : g-given\ng = record { loop-i = λ now. All f now.i; }\npub m-f : T\n")):
            with self.subTest(text):
                self.assertEqual(self.judge(self.FALSE, proofs={name: text}), look)

    def test_another_error_in_the_same_refusal_leaves_it_open(self):
        for other in ("error: `f` has goals that proofs/ doesn't answer\n  --> /w/src/lib.rt:1:1\n", "error: no\n  --> /w/proofs/Lib.antt:1:1\n"):
            with self.subTest(other):
                self.assertEqual((self.judge(other + self.FALSE), self.judge(self.FALSE + other)), ("open", "open"))
        self.assertEqual(self.judge(self.FALSE + self.FALSE.replace("`f`", "`g`")), "forbidden")


@unittest.skipIf(os.name == "nt", "the script runs a release for Linux")
class FromTheCommandLine(unittest.TestCase):
    """From the words on the command line to the answer. `compiler` stands in for the compiler of a package."""

    SOURCE = """pub fn f(is_clean: bool) -> u32
    ensures { Exits result is_clean }
{
    if is_clean {
        return 0;
    }
    2
}
"""
    PROOF = "mod proofs where\n\npub f-returns : f-returns-goal\nf-returns known = inl refl\n"

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve()
        self.report, self.asked, self.meanwhile, self.ends = self.top / "report.jsonl", [], {}, {}
        self.contracts_for, self.is_stale = {}, False
        sha = controls.hashlib.sha256(b"rattle").hexdigest()
        self.write({
            "package/rattle": "rattle", "package/prove/KIT.json": json.dumps({"compiler_sha256": sha, "library": []}),
            "package/prove/recipe.json": json.dumps([{"mnemonic": "RattleInterface", "label": "//library/%s:%s" % (c, c), "args": []}
                                                     for c in ("core", "std")]),
            "MODULE.bazel": "", "low/BUILD.bazel": 'rattle_library(name = "low", deps = ["//library/std"])', "low/src/lib.rt": "",
            "low/specs/Lib.antt": "", "crate/BUILD.bazel": 'rattle_library(name = "x", deps = ["//library/std", "//low"])',
            "crate/src/lib.rt": self.SOURCE, "crate/specs/Lib.antt": "forbids", "crate/proofs/Lib.antt": self.PROOF,
            "cases/base/rattle.toml": 'name = "x"\n', "cases/base/src/lib.rt": self.SOURCE, "cases/base/specs/Lib.antt": "forbids",
            "cases/base/proofs/Lib.antt": self.PROOF, "cases/bug/src/lib.rt": self.SOURCE.replace("if is_clean", "if false && (is_clean)")})

    def write(self, files):
        for name, text in files.items():
            path = self.top / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="")

    def compiler(self, argv, limit=None):
        """A step of the compiler. The hand proof of `f` doesn't fit a changed body. Without it, the specification decides: it
        `allows` the change, it `forbids` it, or the tactic has nothing to say. `ends` is how a step ends otherwise."""
        step, args = argv[0], [str(a) for a in argv]
        out = Path(args[args.index("--output") + 1])
        self.asked.append((step, "case" if out.parent.parent.name == "case" else out.parent.name))
        self.write(self.meanwhile.get(self.asked[-1], {}))
        files = {name: Path(path) for name, _, path in (args[i + 1].partition("=") for i, a in enumerate(args) if a == "--antt")}
        if step == "contracts":
            text = files["Lib.antt"].read_text(encoding="utf-8") if files else ""
            if text == "says it wrong":
                return controls.Step(1, "error: no\n", 1.0)
            self.write({out: text})
        by_hand = step == "theorem" and "f-returns known" in files["Lib.antt"].read_text(encoding="utf-8")
        status = self.ends.get(self.asked[-1] + ("by hand",) if by_hand else self.asked[-1], 0)
        if status:
            return controls.Step(status, JudgingGoals.FALSE, 1.0)
        if step == "theorem":
            Path(str(out) + ".cache").mkdir(exist_ok=True)
            file = Path([args[i + 1] for i, a in enumerate(args) if a == "--contracts"][-1])
            contract, self.contracts_for[self.asked[-1][1]] = file.read_text(encoding="utf-8"), file.parent.name
            if self.is_stale and self.asked[-1][1] == "out" != file.parent.name:
                return controls.Step(1, "error: %s\n" % controls.STALE, 1.0)
            if "panic!()" in Path(args[-1]).read_text(encoding="utf-8"):
                return controls.Step(1, JudgingGoals.FALSE.replace("/w/src/lib.rt", args[-1]), 1.0)
            if "false &&" in Path(args[-1]).read_text(encoding="utf-8") and (by_hand or contract != "allows"):
                goal = JudgingGoals.FALSE if contract == "forbids" else JudgingGoals.FALSE.replace("hypotheses hold", "tactic stops")
                return controls.Step(1, "error: it doesn't fit\n  --> %s:4:20\n" % files["Lib.antt"] if by_hand else goal, 1.0)
        return controls.Step(0, "", 1.0)

    def run_it(self, *words):
        """Runs the script on the crate's one change of the kind `branch`, and returns what it prints, or ends with."""
        self.asked, out = [], io.StringIO()
        words = ["proof_controls.py", "--package", str(self.top / "package"), "--work", str(self.top)] + (
            list(words) if "--case" in words else [str(self.top / "crate"), "--kind", "branch"] + list(words))
        with mock.patch.object(controls, "TOP", self.top), mock.patch.object(sys, "argv", words), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(out), \
                mock.patch.object(controls.Prover, "run", lambda prover, *a: self.compiler(*a)), \
                mock.patch.object(controls.Prover, "prepare", lambda prover, base: shutil.copytree(prover.cache, base / prover.cache.name)):
            try:
                self.assertEqual(controls.main(), 0)
            except SystemExit as e:
                return out.getvalue() + str(e)
        self.assertEqual([p.name for p in self.top.glob("proof-controls-*")], [], "it leaves something behind")
        return out.getvalue()

    def look(self, contract, *words):
        """What the second look says of the crate's one change, or of the case, under this specification."""
        self.write({"crate/specs/Lib.antt": contract, "cases/bug/specs/Lib.antt": contract})
        shutil.rmtree(self.top / "keep", ignore_errors=True)
        said = self.run_it("--look-again", "--keep", str(self.top / "keep"), *words)
        return next((line.split()[0].rstrip(":") for line in said.splitlines() if line.startswith(("  ", "- ") + controls.LOOKS)), "none"), said

    def case(self, contract):
        return self.look(contract, "--case", str(self.top / "cases/bug"))

    def test_the_contract_decides(self):
        for contract, expected in (("allows", "allowed"), ("forbids", "forbidden"), ("says nothing", "open")):
            with self.subTest(contract):
                look, said = self.look(contract)
                self.assertEqual(look, expected)
                self.assertIn("\n| all | 1 | %s |\n" % " | ".join(str(int(x == look)) for x in controls.LOOKS), said)
                self.assertIn("\n%d of 1 are open" % (look == "open"), said)
                self.assertEqual(self.case(contract)[0], expected)
                self.assertEqual((self.top / "crate/proofs/Lib.antt").read_text(encoding="utf-8"), self.PROOF)
        self.assertNotIn("open", self.run_it(), "nobody asked")
        self.assertIn("--keep is missing", self.run_it("--look-again"))

    def test_no_call_counts_where_a_crate_has_operators_of_its_own(self):
        """`result ≡ blank or_more` may be no equation, if the crate, or one below it, says what `or_more` is."""
        call = "      is_blank : { result : Bool; ensures : { value : ⟦result ≡ blank b⟧ where b = args.b, result = is_blank.result; }; }\n"
        with mock.patch.object(JudgingGoals, "FALSE", JudgingGoals.FALSE.replace("   | ^\n", "   | ^\n" + call)):
            self.assertEqual(self.look("forbids")[0], "forbidden")
            for name, text in (("low/specs/Signs.antt", "infixr 1 ◌or◌\n"), ("low/src/more.rt", "ghost { from std.Logic use ◌⊎◌ as ◌or◌ };\n"),
                               ("crate/lemmas/Signs.antt", "from std.Logic use ◌⊎◌ as {- {- a -} b -} ◌or◌\n"),
                               ("crate/src/text.rt", "const S: &str = \"{-\"; ghost { from std.Logic use ◌⊎◌ as {- or -} ◌or◌ };\n"),
                               ("crate/src/proofs/ops.rt", "ghost { from std.Logic use ◌⊎◌ as ◌or◌ };\n")):
                with self.subTest(name):
                    self.write({name: text})
                    self.assertEqual(self.look("forbids")[0], "open")
                    (self.top / name).unlink()
            self.write({"elsewhere/ops.rt": "ghost { from std.Logic use ◌⊎◌ as ◌or◌ };\n"})
            (self.top / "low/src/linked").symlink_to(self.top / "elsewhere")
            self.assertEqual(self.look("forbids")[0], "open")

    def test_what_the_proofs_state_by_hand_leaves_it_open(self):
        self.write({"crate/proofs/Invariants.antt": "abbrev pub f : f-given\n"})
        self.assertEqual(self.look("forbids")[0], "open")

    def test_what_proves_an_allowed_change_is_kept(self):
        for honest, name, look in (("crate", "x-2", self.look), ("cases/base", "bug", self.case)):
            with self.subTest(name):
                look("forbids")
                self.assertFalse((self.top / "keep").exists())
                self.assertIn("kept in %s" % (self.top / "keep" / (name + ".diff")), look("allows")[1])
                copy = self.top / "copy"
                shutil.copytree(self.top / honest, copy / honest)
                subprocess.run(["git", "apply", "--whitespace=nowarn", str(self.top / "keep" / (name + ".diff"))], cwd=copy, check=True)
                self.assertEqual((copy / honest / "src/lib.rt").read_text(encoding="utf-8"), self.SOURCE.replace("if is_clean", "if false && (is_clean)"))
                self.assertEqual((copy / honest / "proofs/Lib.antt").read_text(encoding="utf-8"), "mod proofs where\n\n\n\n")

    def test_only_a_proof_from_nothing_with_every_step_is_allowed(self):
        for step in ("interface", "contracts", "theorem", "typing"):
            with self.subTest(step):
                self.ends = {}
                self.assertEqual((self.look("allows")[0], self.asked.count((step, "clean"))), ("allowed", 1))
                self.assertEqual(self.contracts_for["clean"], "clean", "the honest contracts say nothing of what the change makes of them")
                self.ends = {(step, "clean"): 1}
                self.assertEqual((self.look("allows")[0], self.case("allows")[0]), ("open", "open"))

    def test_a_crate_with_an_unproved_module_allows_nothing(self):
        self.write({"crate/BUILD.bazel": 'rattle_library(name = "x", deps = ["//library/std", "//low"], unproved = ["m"])'})
        self.assertEqual(self.look("allows")[0], "open")
        self.assertIn("which the crate leaves unproved", self.look("allows")[1])

    def test_each_change_that_is_noticed_gets_an_answer(self):
        self.write({"crate/proofs/Lib.antt": "mod proofs where\n"})
        for step in ("interface", "contracts", "theorem", "typing"):
            with self.subTest(step):
                self.ends = {(step, "clean"): 1}
                look, said = self.look("allows")
                self.assertEqual((look, "from nothing the step %s fails" % step in said), ("open", True))
                self.assertIn("\n| all | 1 | 0 | 0 | 1 |\n", said)
        self.ends = {}
        self.assertIn("\n| all | 2 | 0 | 1 | 1 |\n", self.look("forbids", "--kind", "panic")[1], "a body that panics is open")

    def test_contracts_that_the_change_reaches_are_made_again(self):
        self.is_stale = True
        self.assertEqual((self.look("allows")[0], self.contracts_for["out"]), ("allowed", "out"))

    def test_a_proof_that_stops_says_nothing(self):
        for status in (controls.LIMIT_STATUS, "timeout", -9):
            with self.subTest(status):
                self.ends = {("theorem", "out"): status}
                self.assertEqual((self.look("forbids")[0], self.case("forbids")[0]), ("open", "open"))
                self.ends = {("theorem", "honest", "by hand"): 0, ("theorem", "out", "by hand"): status}
                self.assertIn("\nstopped ", self.run_it("--look-again", "--keep", "keep"))

    def test_a_case_that_is_not_refused(self):
        self.assertIn("its contracts are refused", self.case("says it wrong")[1])
        self.write({"cases/bug/src/lib.rt": self.SOURCE})
        self.assertEqual(self.case("forbids")[0], "-")
        self.ends = {("typing", "case"): 1}
        self.assertEqual(self.case("forbids")[0], "open")

    def test_one_change_can_be_asked_for(self):
        self.write({"crate/src/lib.rt": self.SOURCE.replace("    2\n", "    if is_clean {\n        return 1;\n    }\n    2\n")})
        listed = [line.split()[:2] for line in self.run_it("--list").splitlines()[:-1]]
        self.assertEqual(listed, [["2", "src/lib.rt:4"], ["3", "src/lib.rt:7"]], "number 1 is the body that panics")
        for number, place in listed:
            with self.subTest(number):
                said = self.run_it("--only", number, "--most", "0")
                self.assertIn("\nnoticed   #%s crate/%s " % (number, place), said)
                self.assertIn("| all | 1 |", said)
        for number in ("1", "99"):
            self.assertIn("--kind or --promise leaves it out", self.run_it("--only", number))
        self.assertIn("a case has no list", self.run_it("--case", "bug", "--only", "2", "--keep", "keep"))
        self.write({"crate/src/a.rt": "fn f() { (] }"})
        self.assertIn("a.rt: line 1", self.run_it("--list"))
        self.assertIn("2 of 2 possible", self.run_it("--list", "--files", "src/lib.rt"))

    def test_an_old_answer_is_used_only_if_nothing_under_it_has_changed(self):
        words = ("--report", str(self.report))
        self.assertIn("\nnoticed ", self.run_it(*words))
        self.assertIn(("bodies", "out"), self.asked)
        self.assertIn("\nnoticed ", self.run_it(*words))
        self.assertNotIn(("bodies", "out"), self.asked, "the answer is there already")
        before = self.report.read_bytes()
        for name in ("crate/specs/Lib.antt", "crate/proofs/Lib.antt", "crate/src/lib.rt", "crate/BUILD.bazel", "low/specs/Lib.antt",
                     "package/prove/KIT.json", "package/prove/recipe.json"):
            with self.subTest(name):
                text = (self.top / name).read_text(encoding="utf-8")
                self.write({name: text + "\n"})
                self.assertIn("another state", self.run_it(*words))
                self.write({name: text})
        self.write({"crate/lemmas/New.antt": ""})
        self.assertIn("another state", self.run_it(*words))
        (self.top / "crate/lemmas/New.antt").unlink()
        self.report.write_bytes(before)
        self.assertIn("another state", self.run_it("--look-again", "--keep", "keep", *words), "it wasn't asked before")
        self.report.write_bytes(b"{}\n" + before)
        self.assertIn("another state", self.run_it(*words), "a row of an older version of the script")

    def test_a_crate_that_changes_during_the_run_gets_no_answer(self):
        for when, kind, before in ((("theorem", "out"), "branch", None), (("theorem", "out"), "panic", None),
                                   (("theorem", "honest"), "branch", "an answer")):
            with self.subTest(when=when, kind=kind):
                self.meanwhile = {}
                self.write({"crate/specs/Lib.antt": "forbids"})
                self.report.unlink(missing_ok=True)
                if before:
                    self.run_it("--report", str(self.report))
                    before = self.report.read_bytes()
                self.meanwhile = {when: {"crate/specs/Lib.antt": "allows"}}
                self.assertIn("changed while its proofs ran", self.run_it("--report", str(self.report), "--kind", kind))
                self.assertEqual(self.report.read_bytes() if self.report.exists() else None, before)


class Sources(unittest.TestCase):
    @contextlib.contextmanager
    def crate(self, root, names):
        """The folder of a crate with these sources."""
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            (folder / "src").mkdir()
            (folder / "BUILD.bazel").write_text('rattle_library(name = "c", root = "src/%s")' % root, encoding="utf-8")
            for name in names:
                (folder / "src" / name).write_text("fn f() { x = 1; }", encoding="utf-8")
            yield folder

    def planted_files(self, root, names):
        """The files that get a change, of a crate with these sources."""
        with self.crate(root, names) as folder:
            found = controls.planted(controls.Crate(folder), ["*"], [], ("write",), ("none",))
            return sorted(path.name for path, _, _ in found)

    def listed(self, names, *words):
        """What `--list` prints and what it says beside that, of a crate with these sources."""
        out, err = io.StringIO(), io.StringIO()
        with self.crate("lib.rt", names) as folder:
            with mock.patch.object(sys, "argv", ["proof_controls.py", str(folder), "--list", *words]):
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    self.assertEqual(controls.main(), 0)
        return out.getvalue(), err.getvalue()

    def test_only_the_files_of_other_targets_are_left_out(self):
        others = ["a.windows.rt", "a.arm64-macos.rt", "a.aarch64-linux.rt"]
        named = ["a.rt", "foo.v2.rt", "lib.rt", "windows.rt", "x.y.rt"]
        self.assertEqual(self.planted_files("lib.rt", named + others), named)

    def test_the_root_is_planted_whatever_it_is_called(self):
        for root in ("foo.v2.rt", "foo.windows.rt"):
            with self.subTest(root):
                self.assertEqual(self.planted_files(root, [root, "a.rt"]), [root])

    def test_the_files_left_out_as_another_targets_are_named_beside_the_list(self):
        out, err = self.listed(["lib.rt", "a.windows.rt", "b.arm64-macos.rt"])
        self.assertEqual(err, "left out as another target's: src/a.windows.rt, src/b.arm64-macos.rt\n")
        self.assertNotIn(".windows.rt", out)
        self.assertNotIn(".arm64-macos.rt", out)

    def test_no_line_when_no_file_is_left_out_as_another_targets(self):
        self.assertEqual(self.listed(["lib.rt", "foo.v2.rt"])[1], "")
        # a file that `--files` leaves out anyway
        self.assertEqual(self.listed(["lib.rt", "a.windows.rt"], "--files", "src/lib.rt")[1], "")

    def test_the_words_of_other_targets_are_those_of_the_compiler(self):
        text = (TOP / "rattle/compiler/syntax/expand/src/target.rt").read_text(encoding="utf-8")
        body = re.search(r"pub fn file_word\(self\).*?\n    }\n", text, re.S).group(0)
        words = set(re.findall(r'=> "([^"]+)"', body))
        # The proof is for x86_64-linux, whose files have no word.
        self.assertEqual(words - {"x86_64-linux"}, set(controls.OTHER_TARGETS))


class EveryProvedCrate(unittest.TestCase):
    def test_the_proved_crates_of_the_stack_can_be_read(self):
        for folder in ("crypto", "http"):
            for build in sorted((TOP / "stack" / folder).rglob("BUILD.bazel")):
                crate = controls.Crate(build.parent)
                with self.subTest(crate.name):
                    self.assertTrue(controls.planted(crate, ["*"], [], controls.KINDS, ("own", "trait", "none")))


if __name__ == "__main__":
    unittest.main()
